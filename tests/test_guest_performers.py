"""Guests on the 3D stage: the packs of the game, the tables of the server and the stored account."""
import json
import os
from pathlib import Path
import shutil

import pytest

from idoly_local import guest_performers as guests
from idoly_local.application import Application
from idoly_local.gameplay import _Catalog
from idoly_local.media_runtime import prepare_media_profile
from idoly_local.schema import Schema
from idoly_local.state import State

MASTERS = os.environ.get("IDOLY_TEST_MASTER_DIR")
needs_data = pytest.mark.skipif(not MASTERS, reason="IDOLY_TEST_MASTER_DIR names the installed master-json directory")
SINGERS = {"char-kor": ("stm-idol-02", "stm-base-00"), "char-kan": ("lmn-idol-00", "lmn-base-00"),
           "char-mhk": ("lim-idol-00", "lim-base-00")}


@pytest.fixture(scope="module")
def schema():
    path = Path(MASTERS or ".").parent / "protocol/idolypride-6.1.1.pb"
    return Schema.from_descriptor_set(path)


@pytest.fixture
def opened(tmp_path, schema):
    """A copy of both packs with guests, for the Korean game."""
    directory = Path(MASTERS)
    source = directory.parent / "original-master"
    tag = tmp_path / "media-master-tag.json"
    shutil.copy(source / "languages/ko/media-master-tag.json", tag)
    for pack in json.loads(tag.read_text())["masterTagPacks"]:
        if pack["type"] in guests.TABLES:
            shutil.copy(source / "assets/master" / pack["fileName"], tmp_path)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    served = guests.open_guests(schema, tag, tmp_path, directory, "ko")
    yield directory, tag, served, before
    guests.close_guests(directory)


def rows_of(directory, tag, table, schema):
    dbapi2 = pytest.importorskip("sqlcipher3").dbapi2
    from google.protobuf import message_factory
    pack = next(row for row in json.loads(tag.read_text())["masterTagPacks"] if row["type"] == table)
    message = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table))
    database = dbapi2.connect(str(directory / pack["fileName"]))
    try:
        database.execute(f"PRAGMA key = \"x'{pack['cryptoKey']}'\"")
        database.execute("PRAGMA cipher_compatibility = 4")
        assert database.execute("PRAGMA cipher_integrity_check").fetchall() == []
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return {row[0]: message.FromString(row[1]) for row in database.execute(f'SELECT "Id", "data" FROM "{table}"')}
    finally:
        database.close()


@needs_data
def test_the_game_gets_the_guests_and_every_original_row(opened, tmp_path, schema):
    directory, tag, served, before = opened
    assert served != tag and {name: (tmp_path / name).read_bytes() for name in before} == before
    old, new = (rows_of(tmp_path, path, "Costume", schema) for path in (tag, served))
    added = {key: new[key] for key in new.keys() - old.keys()}
    assert len(added) == 21 * 8 and all(new[key] == row for key, row in old.items())
    satomi = added["cos-ktn-guest-stm-idol-02"]
    assert (satomi.name, satomi.bodyAssetId, satomi.characterId) == ("하시모토 사토미 (무대 의상)", "stm-idol-02", "char-ktn")
    old, new = (rows_of(tmp_path, path, "Hair", schema) for path in (tag, served))
    added = {key: new[key] for key in new.keys() - old.keys()}
    assert len(added) == 21 * 9
    head = added["hair-ktn-guest-lmn-base-00"]
    assert (head.hairAssetId, head.faceAssetId) == ("lmn-base-00", "lmn-base-00")
    for key, row in old.items():
        extra = [name for name in new[key].notWearableCostumeIds if name not in row.notWearableCostumeIds]
        assert all(map(guests.is_guest, extra)) and bool(extra) == (not row.wearableCostumeIds and row.characterId in {
            value.characterId for value in added.values()})
        del new[key].notWearableCostumeIds[len(row.notWearableCostumeIds):]
        assert new[key] == row


@needs_data
def test_every_model_and_small_figure_exists_on_both_platforms(opened):
    directory, *_ = opened
    costumes, hairs = (_Catalog(directory).ids(table) for table in guests.TABLES)
    for platform in ("public-octo", "public-octo-ios"):
        names = (directory.parent / platform / "manifest.pb").read_bytes()
        for row in filter(lambda row: guests.is_guest(row["id"]), costumes.values()):
            assert f"mdl_chr_{row['bodyAssetId']}_body".encode() in names
            assert f"spi_sd_chr_cos_{row['sdAssetId']}".encode() in names
        for row in filter(lambda row: guests.is_guest(row["id"]), hairs.values()):
            assert f"mdl_chr_{row['hairAssetId']}_hair".encode() in names
            assert f"mdl_chr_{row['faceAssetId']}_face".encode() in names


@needs_data
def test_heads_and_bodies_are_only_mixed_where_the_models_fit(opened):
    from idoly_local.live_assets import _wearable
    costumes, hairs = (_Catalog(opened[0]).ids(table) for table in guests.TABLES)
    own = next(row for row in hairs.values() if row["characterId"] == "char-ktn" and not row["wearableCostumeIds"]
               and not guests.is_guest(row["id"]))
    stage = "cos-ktn-idol-00" if "cos-ktn-idol-00" in costumes else next(
        key for key, row in costumes.items() if row["characterId"] == "char-ktn" and row["costumeTypeId"] == "idol"
        and not guests.is_guest(key))
    satomi, kohei = hairs["hair-ktn-guest-stm-base-00"], hairs["hair-ktn-guest-koh-base-00"]
    assert _wearable(satomi, stage) and _wearable(satomi, "cos-ktn-guest-stm-casl-00")
    assert not _wearable(satomi, "cos-ktn-guest-lmn-idol-00") and not _wearable(satomi, "cos-ktn-guest-koh-casl-00")
    assert _wearable(kohei, "cos-ktn-guest-koh-schl-00") and not _wearable(kohei, stage)
    assert _wearable(own, stage) and not any(_wearable(own, key) for key in costumes if guests.is_guest(key)
                                             and costumes[key]["characterId"] == "char-ktn")


@needs_data
def test_the_same_installation_always_makes_the_same_files(opened, tmp_path, schema):
    directory, tag, served, _before = opened
    first = {path.name: path.read_bytes() for path in tmp_path.glob("guest-performers-*.db")}
    text = served.read_bytes()
    (tmp_path / "guest-performers-Hair-0123.db").write_bytes(b"from another version")
    guests.open_guests(schema, tag, tmp_path, directory, "ko")
    assert {path.name: path.read_bytes() for path in tmp_path.glob("guest-performers-*.db")} == first
    assert served.read_bytes() == text and not list(tmp_path.glob(".*"))


@needs_data
@pytest.mark.parametrize("fault", ["key", "page", "size", "missing", "tag"])
def test_nothing_is_offered_without_complete_copies(opened, tmp_path, schema, fault):
    directory, tag, _served, _before = opened
    value = json.loads(tag.read_text())
    pack = next(row for row in value["masterTagPacks"] if row["type"] == "Hair")
    path = tmp_path / pack["fileName"]
    if fault == "key":
        pack["cryptoKey"] = "0" * 64
    elif fault == "page":
        raw = bytearray(path.read_bytes())
        raw[9000] ^= 1
        path.write_bytes(raw)
    elif fault == "size":
        pack["fileSize"] += 4096
    elif fault == "missing":
        path.unlink()
    else:
        value["masterTagPacks"].remove(pack)
    tag.write_text(json.dumps(value))
    assert guests.open_guests(schema, tag, tmp_path, directory, "ko") == tag
    assert not any(map(guests.is_guest, _Catalog(directory).ids("Costume")))


class Client:
    """Requests of the game to the viewing account."""

    def __init__(self, tmp_path, schema, directory, state):
        self.schema, self.state = schema, state
        scenes = prepare_media_profile(state, schema, "sandbox", directory)
        from idoly_local.catalog import FixtureStore
        self.app = Application(schema, state, FixtureStore(tmp_path / "fixtures", schema), "sandbox",
                               master_dir=directory, media_mode=True, photo_scene_access=scenes)

    def __call__(self, path, **fields):
        from idoly_local import codec
        token, _ = self.state.login("sandbox")

        class Context:
            def invocation_metadata(self):
                return [("x-auth-token", token)]

            def set_trailing_metadata(self, _metadata):
                pass

            def abort(self, code, details):
                raise PermissionError(details)

        plain = self.schema.request_type(path)(**fields).SerializeToString()
        return self.schema.response_type(path).FromString(self.app.handle(path, codec.encode(plain), Context()))

    def worn(self, idol):
        row = next(row for row in self("/api.User/Get").characters if row.characterId == idol)
        return row.liveCostumeId, row.liveHairId


@needs_data
def test_an_idol_wears_a_guest_while_the_stored_account_never_holds_one(opened, tmp_path, schema):
    directory, choices = opened[0], tmp_path / guests.CHOICES_NAME
    state = guests.GuestState(tmp_path / "media-state.db", schema, directory, choices)
    client = Client(tmp_path, schema, directory, state)
    account = client("/api.User/Get")
    assert sum(guests.is_guest(row.costumeId) for row in account.costumes) == 21 * 8
    assert len({row.costumeId for row in account.costumes}) == len(account.costumes)
    usual = client.worn("char-kor")
    for idol, (body, hair) in SINGERS.items():
        reply = client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id(idol, body), hairId=guests.hair_id(idol, hair))
        assert reply.commonResponse.updatedData.characters[0].liveCostumeId == guests.costume_id(idol, body)
    assert client.worn("char-kor") == (guests.costume_id("char-kor", "stm-idol-02"), guests.hair_id("char-kor", "stm-base-00"))
    stored = State(tmp_path / "media-state.db").snapshot("sandbox")[0]
    assert b"-guest-" not in stored  # What an older app reads.
    # Another start remembers the guests, a start without them shows what was worn before.
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory, choices))
    assert client.worn("char-kan")[0] == guests.costume_id("char-kan", "lmn-idol-00")
    client("/api.Costume/SetLiveCostume", costumeId=usual[0], hairId=usual[1])
    assert client.worn("char-kor") == usual and client.worn("char-mhk")[0] == guests.costume_id("char-mhk", "lim-idol-00")
    assert "char-kor" not in json.loads(choices.read_text())["profiles"]["sandbox"]


@needs_data
def test_a_song_accepts_a_cast_of_guests(opened, tmp_path, schema):
    directory = opened[0]
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory,
                                                                    tmp_path / guests.CHOICES_NAME))
    cast = dict(characterIds=list(SINGERS), costumeIds=[guests.costume_id(idol, body) for idol, (body, _) in SINGERS.items()],
                hairIds=[guests.hair_id(idol, hair) for idol, (_, hair) in SINGERS.items()])
    path = "/api.Photo/CheckShooting"
    fields = schema.request_type(path).DESCRIPTOR.fields_by_name
    names = {"actionType": 3, "photoMusicId": "music-thrx-006", "photoStageId": "stage-live-dome-00-00"}
    client(path, **{name: value for name, value in {**cast, **names}.items() if name in fields})
    mixed = {**cast, "hairIds": [guests.hair_id("char-kor", "koh-base-00"), *cast["hairIds"][1:]]}
    with pytest.raises(PermissionError):
        client(path, **{name: value for name, value in {**mixed, **names}.items() if name in fields})


@needs_data
@pytest.mark.parametrize("text", ["", "{", "[]", '{"profiles": {"sandbox": {"char-kor": {"live": ["cos-x", "hair-x"]}}}}'])
def test_a_damaged_memory_of_outfits_is_harmless(opened, tmp_path, schema, text):
    directory, choices = opened[0], tmp_path / guests.CHOICES_NAME
    choices.write_text(text)
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory, choices))
    assert client.worn("char-kor")[0].startswith("cos-kor-") and not guests.is_guest(client.worn("char-kor")[0])
