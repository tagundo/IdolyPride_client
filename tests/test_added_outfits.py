"""Mods that stand beside the original outfits: their files, their rows, and the account."""
import json
import os
from pathlib import Path
import re
import shutil

import pytest

from idoly_local import guest_performers as guests
from idoly_local.added_outfits import added_rows, fitted
from idoly_local.gameplay import _Catalog
from idoly_local.mods import ModError, ModLayer, ModStore, original_name, plain_bundle
from idoly_local.octo_live import LiveManifest
from idoly_local.octo_manifest import _UPSTREAM_FORMAT, Database, OctoManifest
from idoly_local.state import State
from test_guest_performers import Client, rows_of, schema  # noqa: F401  (a fixture)
from test_mods import RAW, catalog

MASTERS = os.environ.get("IDOLY_TEST_MASTER_DIR")
needs_data = pytest.mark.skipif(not MASTERS, reason="IDOLY_TEST_MASTER_DIR names the installed master-json directory")
OWN, ASSET = "-m1a2b3c4d", "ktn-idol-02-m1a2b3c4d"
BODY, NEW = "mdl_chr_ktn-idol-02_body", f"mdl_chr_{ASSET}_body"
PICTURES = ["img_cos_thumb_ktn-idol-02", *("spi_sd_chr_cos_ktn-idol-02" + end for end in ("", ".atlas", ".skl"))]
beside = lambda name: re.sub(r"(ktn-[a-z]+-\d\d)", r"\1" + OWN, name)
COSTUME, HAIR = "cos-ktn-guest-" + ASSET, "hair-ktn-guest-ktn-hair-21" + OWN


def files(*names):
    return [(name, RAW + name.encode()) for name in names]


def listing(*names):
    """A list in the form that the game's own has."""
    database = Database.FromString(catalog(*names))
    database.urlFormat = _UPSTREAM_FORMAT
    row = database.resourceList.add()
    row.CopyFrom(type(row).FromString(database.assetBundleList[0].SerializeToString()))
    return database.SerializeToString(deterministic=True)


def manifest(raw):
    revisions = []
    base = OctoManifest(raw, aes_key=b"k" * 32, client_key="c", base_url="http://127.0.0.1:1", aes_cbc=lambda *_: b"",
                        allow_previous_revisions=True)
    return LiveManifest(base, lambda revision: revisions.append(revision + 1) or revision + 1)


def test_names_of_files_beside_an_original():
    assert original_name(NEW) == BODY and original_name(BODY) is None
    assert [original_name(beside(name)) for name in PICTURES] == PICTURES
    assert original_name("mdl_chr_ktn-hair-21-m00000000_hair") == "mdl_chr_ktn-hair-21_hair"
    assert original_name("mdl_chr_ktn-base-00-m00000000_face") == "mdl_chr_ktn-base-00_face"
    assert not any(map(original_name, ("mdl_chr_ktn-idol-02-m1a2b3c4_body", "mdl_chr_ktn-idol-02-M1A2B3C4D_body", "mst_x-m1a2b3c4d")))


def test_a_mod_is_either_beside_the_original_or_in_its_place(tmp_path):
    store = ModStore(tmp_path)
    for names in ((NEW, PICTURES[0]), (NEW, beside(PICTURES[0]).replace("4d", "4e")), (beside(PICTURES[0]),)):
        with pytest.raises(ModError, match="mod_invalid"):
            store.add("a", "android", files(*names))
    assert store.add("a", "android", files(NEW, *map(beside, PICTURES)))["enabled"]


def test_the_list_gets_a_row_for_each_file_and_keeps_the_originals(tmp_path):
    raw, store = listing(BODY, *PICTURES, "actor-shader"), ModStore(tmp_path)
    source = Database.FromString(raw)
    source.assetBundleList[0].dependencie.append(6)
    raw = source.SerializeToString(deterministic=True)
    store.add("새 옷", "android", files(NEW, *map(beside, PICTURES)))
    store.add("없는 옷", "android", files("mdl_chr_xx-idol-99-m1a2b3c4d_body"))
    layer = ModLayer(store, "android")
    changed = Database.FromString(layer.apply(raw))
    assert list(changed.assetBundleList)[:6] == list(source.assetBundleList) and changed.revision == source.revision + 1
    added = {row.name: row for row in changed.assetBundleList[6:]}
    assert set(added) == {NEW, *map(beside, PICTURES)} == set(layer.active) == set(layer.added)
    assert layer.skipped == ["mdl_chr_xx-idol-99-m1a2b3c4d_body"] and not layer.outdated
    row = added[NEW]
    assert list(row.dependencie) == [6] and row.id >= 10_000_000 and re.fullmatch("[A-Za-z0-9]{6}", row.objectName)
    assert len({item.id for item in changed.assetBundleList}) == len({item.objectName for item in changed.assetBundleList}) == 11
    # The same start again gives the same list.
    assert ModLayer(store, "android").apply(raw) == changed.SerializeToString(deterministic=True)
    live = manifest(changed.SerializeToString(deterministic=True))
    record = next(record for record in live.objects.values() if record.name == NEW)
    with layer.open_source(record) as stream:
        assert plain_bundle(stream.read(), NEW) == RAW + NEW.encode()


def test_a_running_game_keeps_its_outfits_and_gets_new_ones_at_the_next_start(tmp_path):
    raw, store = listing(BODY), ModStore(tmp_path)
    first = store.add("가", "android", files(NEW))
    layer = ModLayer(store, "android")
    live = manifest(layer.apply(raw))
    record = lambda: next(record for record in reversed(live.objects.values()) if record.name == NEW)
    known = record()
    # Another version of the same outfit is served at once.
    second = store.add("가", "android", [(NEW, RAW + b"second")])
    store.remove(first["id"])
    assert layer.refresh(live) and not layer.outdated and record() != known and record().object_name == known.object_name
    with layer.open_source(record()) as stream:
        assert plain_bundle(stream.read(), NEW) == RAW + b"second"
    # Its tables still name it when it is deleted, and do not know one that came later.
    store.remove(second["id"])
    assert not layer.refresh(live) and layer.outdated
    with layer.open_source(record()) as stream:
        assert plain_bundle(stream.read(), NEW) == RAW + b"second"
    store.add("나", "android", files(NEW.replace("4d", "4e")))
    assert not layer.refresh(live) and layer.outdated
    after = Database.FromString(ModLayer(store, "android").apply(raw))
    assert [row.name for row in after.assetBundleList] == [BODY, NEW.replace("4d", "4e")]


@pytest.fixture
def opened(tmp_path, schema):  # noqa: F811
    """The packs of the Korean game with a new outfit and a new hair."""
    directory, store = Path(MASTERS), ModStore(tmp_path)
    source, tag = directory.parent / "original-master", tmp_path / "media-master-tag.json"
    shutil.copy(source / "languages/ko/media-master-tag.json", tag)
    for pack in json.loads(tag.read_text())["masterTagPacks"]:
        if pack["type"] in guests.TABLES:
            shutil.copy(source / "assets/master" / pack["fileName"], tmp_path)
    store.add("분홍 무대", "android", files(NEW, *map(beside, PICTURES)))
    store.add("짧은 머리", "android", files("mdl_chr_ktn-hair-21-m1a2b3c4d_hair"))
    store.add("다른 기기", "ios", files(NEW.replace("4d", "4e")))
    store.add("꺼진 옷", "android", files(NEW.replace("4d", "4f")), enabled=False)
    served = guests.open_guests(schema, tag, tmp_path, directory, "ko", mods=(tmp_path, "android"))
    yield directory, tag, served
    guests.close_guests(directory)


@needs_data
def test_the_game_and_the_server_get_the_same_rows(opened, tmp_path, schema):  # noqa: F811
    directory, tag, served = opened
    assert served != tag
    costumes, hairs = rows_of(tmp_path, served, "Costume", schema), rows_of(tmp_path, served, "Hair", schema)
    before = rows_of(tmp_path, tag, "Hair", schema)
    row, model = costumes[COSTUME], costumes["cos-ktn-idol-02"]
    assert (row.name, row.bodyAssetId, row.sdAssetId, row.characterId) == ("분홍 무대", ASSET, ASSET, "char-ktn")
    assert (row.costumeTypeId, row.defaultHairId, row.motifAssetId) == (model.costumeTypeId, model.defaultHairId, model.motifAssetId)
    assert hairs[HAIR].hairAssetId == "ktn-hair-21" + OWN and hairs[HAIR].name == "짧은 머리" and not hairs[HAIR].wearableCostumeIds
    assert not [name for name in (*costumes, *hairs) if "4e" in name[-3:] or "4f" in name[-3:]]
    changed = {name for name in before if before[name] != hairs[name]}
    assert changed == {name for name, hair in before.items() if model.id in (*hair.wearableCostumeIds, *hair.notWearableCostumeIds)} and changed
    assert list(hairs[model.defaultHairId].wearableCostumeIds) == [model.id, COSTUME]
    own = _Catalog(directory)
    for name in changed:
        for field in ("wearableCostumeIds", "notWearableCostumeIds"):
            assert list(getattr(hairs[name], field)) == own.ids("Hair")[name][field]
    assert own.ids("Costume")[COSTUME]["bodyAssetId"] == ASSET
    guests.close_guests(directory)
    assert COSTUME not in _Catalog(directory).ids("Costume")


@needs_data
def test_an_idol_wears_the_new_outfit_and_the_account_never_stores_it(opened, tmp_path, schema):  # noqa: F811
    directory, choices, base = opened[0], tmp_path / guests.CHOICES_NAME, tmp_path / "media-state.db"
    client = Client(tmp_path, schema, directory, guests.GuestState(base, schema, directory, choices))
    account, usual = client("/api.User/Get"), client.worn("char-ktn")
    assert COSTUME in {row.costumeId for row in account.costumes} and HAIR in {row.hairId for row in account.hairs}
    own = _Catalog(directory).ids("Costume")[COSTUME]["defaultHairId"]
    for pair in ((COSTUME, own), (COSTUME, HAIR), ("cos-ktn-idol-02", HAIR)):
        client("/api.Costume/SetLiveCostume", costumeId=pair[0], hairId=pair[1])
        assert client.worn("char-ktn") == pair
        assert b"-guest-" not in State(base).snapshot("sandbox")[0]
    client("/api.Costume/SetLiveCostume", costumeId=COSTUME, hairId=HAIR)
    # Without the mod, the next start gives back what the account holds.
    shutil.rmtree(tmp_path / "mods")
    guests.open_guests(schema, opened[1], tmp_path, directory, "ko", mods=(tmp_path, "android"))
    client = Client(tmp_path, schema, directory, guests.GuestState(base, schema, directory, choices))
    assert client.worn("char-ktn") == usual and COSTUME not in {row.costumeId for row in client("/api.User/Get").costumes}


@needs_data
def test_rows_that_do_not_fit_leave_the_guests(opened, tmp_path, schema, monkeypatch):  # noqa: F811
    def broken(*_args):
        raise KeyError("a mod of another game version")
    monkeypatch.setattr(guests, "added_rows", broken)
    served = guests.open_guests(schema, opened[1], tmp_path, opened[0], "ko", mods=(tmp_path, "android"))
    names = rows_of(tmp_path, served, "Costume", schema)
    assert COSTUME not in names and guests.costume_id("char-guest-stm", "stm-casl-00") in names


def hair(name, asset, face, character="char-ktn", order=1):
    return {"id": name, "hairAssetId": asset, "faceAssetId": face, "characterId": character, "order": order, "name": asset,
            "wearableCostumeIds": ["cos-x"], "notWearableCostumeIds": ["cos-y"]}


def test_a_new_face_comes_as_a_hair_with_it(tmp_path):
    """The game knows a face by its hair only, so the hair that the mod names is there once more, with the new face."""
    store, face = ModStore(tmp_path), "ktn-base-00-m1a2b3c4d"
    hairs = [hair("hair-ktn-base-00", "ktn-base-00", "ktn-base-00", order=5), hair("hair-ktn-hair-21", "ktn-hair-21", "ktn-base-00"),
             hair("hair-other", "ai-base-00", "ktn-base-00", "char-ai", 0)]
    rows = lambda: added_rows(tmp_path, "android", [], hairs).hairs
    add = lambda name, note, asset=face: store.add(name, "android", files(f"mdl_chr_{asset}_face"), note)
    first = add("홍조", {"hair": "ktn-hair-21"})
    assert rows() == [{**hairs[1], "id": "hair-ktn-guest-" + face, "faceAssetId": face, "name": "홍조", "wearableCostumeIds": [], "notWearableCostumeIds": []}]
    store.remove(first["id"])
    for note in ({}, {"hair": "nobody-has-it"}, {"hair": 3}, {"hair": "ai-base-00"}):  # The hair of the same name, and never that of another idol.
        row = add("얼굴", note)
        assert [(new["hairAssetId"], new["faceAssetId"], new["characterId"]) for new in rows()] == [("ktn-base-00", face, "char-ktn")]
        store.remove(row["id"])
    # It can go with a new hair; the order of the mods does not matter.
    add("얼굴", {"hair": "ktn-hair-21-m0000000a"})
    store.add("짧은 머리", "android", files("mdl_chr_ktn-hair-21-m0000000a_hair"))
    made = {row["name"]: (row["hairAssetId"], row["faceAssetId"]) for row in rows()}
    assert made == {"짧은 머리": ("ktn-hair-21-m0000000a", "ktn-base-00"), "얼굴": ("ktn-hair-21-m0000000a", face)}
    assert added_rows(tmp_path, "android", [], [hairs[2]]).hairs == [{**hairs[2], "id": "hair-ai-guest-" + face, "faceAssetId": face, "name": "얼굴",
                                                                       "wearableCostumeIds": [], "notWearableCostumeIds": []}]


@needs_data
def test_a_borrowed_model_belongs_to_its_owner(tmp_path):
    """Nineteen characters without a model name the casual clothes of one idol."""
    store, own = ModStore(tmp_path), _Catalog(MASTERS)
    store.add("평상복", "android", files("mdl_chr_ai-casl-00-m1a2b3c4d_body"))
    costumes, hairs = own.rows("Costume", required=True), own.rows("Hair", required=True)
    rows = added_rows(tmp_path, "android", costumes, hairs)
    (row,) = rows.costumes
    assert row["characterId"] == "char-ai" and row["sdAssetId"] == "ai-casl-00"  # Without pictures of its own it borrows those.
    assert rows.fitting and [hair for hair in fitted(hairs, rows.fitting) if row["id"] in hair["wearableCostumeIds"]]
