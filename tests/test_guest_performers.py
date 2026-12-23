"""Guests on the 3D stage: the packs of the game, the tables of the server and the stored account."""
import json
import os
from pathlib import Path
import re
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
@pytest.mark.parametrize("double", [None, "char-ktn", "char-mei", "char-ai", "char-mna", "char-smr"])
def test_hairs_name_only_outfits_that_the_game_has(opened, tmp_path, schema, double):
    """Hair.IsWearableCostume looks every named outfit up. At a missing one the game never leaves the loading of Home."""
    directory, tag, served, _ = opened
    if double is not None:
        served = guests.open_guests(schema, tag, tmp_path, directory, "ko", double=double)
    tables = [{name: _Catalog(directory).ids(name) for name in guests.TABLES},
              {name: rows_of(tmp_path, served, name, schema) for name in guests.TABLES}]
    for table in tables:  # Those of the server and those of the game.
        for name, row in table["Hair"].items():
            read = row.get if isinstance(row, dict) else lambda field, row=row: getattr(row, field)
            named = {*read("wearableCostumeIds"), *read("notWearableCostumeIds"), read("fittingCostumeId")} - {""}
            assert named <= set(table["Costume"]), name


@needs_data
@pytest.mark.parametrize("double", [None, "char-ktn", "char-mei", "char-ai", "char-mna"])
def test_every_model_and_small_figure_exists_on_both_platforms(opened, tmp_path, schema, double):
    directory, tag, *_ = opened
    if double is not None:
        guests.open_guests(schema, tag, tmp_path, directory, "ko", double=double)
    costumes, hairs = (_Catalog(directory).ids(table) for table in guests.TABLES)
    for platform in ("public-octo", "public-octo-ios"):
        names = (directory.parent / platform / "manifest.pb").read_bytes()
        for row in filter(lambda row: guests.is_guest(row["id"]), costumes.values()):
            assert f"mdl_chr_{row['bodyAssetId']}_body".encode() in names
            assert f"spi_sd_chr_cos_{row['sdAssetId']}".encode() in names
        for row in filter(lambda row: guests.is_guest(row["id"]), hairs.values()):
            assert f"mdl_chr_{row['hairAssetId']}_hair".encode() in names
            assert f"mdl_chr_{row['faceAssetId']}_face".encode() in names
        # The usual hair of an outfit is part of the small body, every other hair needs a small head.
        heads = {name.decode() for name in re.findall(rb"spi_sd_chr_hair_([a-z0-9_-]+)", names)}
        for row in hairs.values():
            others = [name for name, costume in costumes.items() if costume["characterId"] == row["characterId"]
                      and costume["defaultHairId"] != row["id"] and name not in row["notWearableCostumeIds"]
                      and (not row["wearableCostumeIds"] or name in row["wearableCostumeIds"])]
            assert not others or not guests.is_guest(row["id"]) or row["sdHairAssetId"] in heads, row["id"]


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


@needs_data
def test_a_failing_platform_cipher_leaves_the_guests_out(opened, tmp_path, schema):
    directory, tag, *_ = opened
    class JavaError(Exception):
        pass
    def cipher(*_):
        raise JavaError
    assert guests.open_guests(schema, tag, tmp_path, directory, "ko", aes_cbc=cipher) == tag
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
    assert "char-kor" not in json.loads(choices.read_text())["profiles"]["sandbox"]["idols"]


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
@pytest.mark.parametrize("text", [
    "", "{", "[]", "[" * 5000, '{"profiles": []}', '{"profiles": {"sandbox": 1}}',
    '{"profiles": {"sandbox": {"account": 1, "idols": {}}}}', '{"profiles": {"sandbox": {"account": "x", "idols": 1}}}',
    '{"profiles": {"sandbox": {"account": "x", "idols": {"char-kor": 1}}}}',
    '{"profiles": {"sandbox": {"account": "x", "idols": {"char-kor": {"live": 1, "favorite": ["a", 2]}}}}}',
    '{"profiles": {"sandbox": {"char-kor": {"live": ["cos-x", "hair-x"]}}}}'])
def test_a_damaged_memory_of_outfits_is_harmless(opened, tmp_path, schema, text):
    directory, choices = opened[0], tmp_path / guests.CHOICES_NAME
    choices.write_text(text)
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory, choices))
    assert client.worn("char-kor")[0].startswith("cos-kor-") and not guests.is_guest(client.worn("char-kor")[0])


def dressed(tmp_path, schema, directory, name="media-state.db"):
    state = guests.GuestState(tmp_path / name, schema, directory, tmp_path / guests.CHOICES_NAME)
    client = Client(tmp_path, schema, directory, state)
    client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id("char-kor", "stm-idol-02"),
           hairId=guests.hair_id("char-kor", "stm-base-00"))
    return state, client


@needs_data
def test_a_new_account_is_made_without_guests_while_they_are_offered(opened, tmp_path, schema):
    directory = opened[0]
    new = State(tmp_path / "new.db")
    with guests.installed_tables():
        from idoly_local.gameplay import seed_starter_profile
        seed_starter_profile(new, schema, "sandbox", directory)
        prepare_media_profile(new, schema, "sandbox", directory)
    assert b"-guest-" not in new.snapshot("sandbox")[0]
    assert any(guests.is_guest(name) for name in _Catalog(directory).ids("Costume"))


@needs_data
def test_the_account_menu_makes_a_new_account_without_guests(opened, tmp_path, schema):
    from types import SimpleNamespace
    from idoly_local.account_manager import AccountManager
    directory, new = opened[0], State(tmp_path / "new.db")
    if directory.name != "master-json":
        pytest.skip("The account menu reads a directory with this name")
    assert any(map(guests.is_guest, _Catalog(directory).ids("Costume")))
    AccountManager._seed(SimpleNamespace(root=directory.parent), new, schema, "sandbox", "media", "Manager")
    assert b"-guest-" not in new.snapshot("sandbox")[0]


@needs_data
def test_a_unit_does_not_store_a_guest(opened, tmp_path, schema):
    directory = opened[0]
    state, client = dressed(tmp_path, schema, directory)
    account = client("/api.User/Get")
    card = next(row.cardId for row in account.cards if row.cardId.startswith("card-kor-"))
    reply = client("/api.Deck/Save", number=1, name="unit", deckEditType=1, userDeckPositions=[dict(
        position=1, cardId=card, costumeId=guests.costume_id("char-kor", "stm-idol-02"),
        hairId=guests.hair_id("char-kor", "stm-base-00"))])
    assert guests.is_guest(reply.commonResponse.updatedData.deckPositions[0].costumeId)
    assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0]
    assert client.worn("char-kor")[0] == guests.costume_id("char-kor", "stm-idol-02")


@needs_data
def test_a_replaced_account_does_not_inherit_guests(opened, tmp_path, schema):
    directory = opened[0]
    state, client = dressed(tmp_path, schema, directory)
    raw, fingerprint = State(tmp_path / "media-state.db").snapshot("sandbox")
    other = schema.response_type("/api.User/Get").FromString(raw)
    other.userPublic.publicUserId = "another"
    State(tmp_path / "media-state.db").save_snapshot("sandbox", other.SerializeToString(), fingerprint)
    row = next(row for row in state._message.FromString(state.snapshot("sandbox")[0]).characters
               if row.characterId == "char-kor")
    assert not guests.is_guest(row.liveCostumeId)


@needs_data
def test_parallel_requests_keep_every_choice(opened, tmp_path, schema):
    from concurrent.futures import ThreadPoolExecutor
    directory = opened[0]
    _, client = dressed(tmp_path, schema, directory)
    idols = [row.characterId for row in client("/api.User/Get").characters][:12]
    def wear(idol):
        client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id(idol, "lim-idol-00"),
               hairId=guests.hair_id(idol, "lim-base-00"))
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(wear, idols))
    assert all(client.worn(idol)[0] == guests.costume_id(idol, "lim-idol-00") for idol in idols)


@needs_data
def test_an_outing_ends_with_the_head_of_a_guest(opened, tmp_path, schema):
    directory = opened[0]
    _, client = dressed(tmp_path, schema, directory)
    place = client("/api.Excursion/List", characterId="char-kor").excursionPlaceIds[0]
    refused = client.app.excursions._prepare().places[place]
    head = _Catalog(directory).ids("Hair")[guests.hair_id("char-kor", "stm-base-00")]["notWearableCostumeIds"]
    casual = next(row["id"] for row in _Catalog(directory).rows("Costume") if row["characterId"] == "char-kor"
                  and row["costumeTypeId"] not in refused and row["id"] not in head)
    client("/api.Excursion/Start", characterId="char-kor", excursionPlaceId=place)
    client("/api.Excursion/Finish", costumeId=casual, hairId=guests.hair_id("char-kor", "stm-base-00"))
    assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0]


# ---- One idol in several places ----

@pytest.fixture
def doubled(opened, tmp_path, schema):
    directory, tag, *_ = opened
    yield directory, guests.open_guests(schema, tag, tmp_path, directory, "ko", double="char-kor")


def fits(hair, costume):
    return costume not in hair["notWearableCostumeIds"] and (
        not hair["wearableCostumeIds"] or costume in hair["wearableCostumeIds"])


@needs_data
def test_every_other_idol_gets_the_whole_wardrobe_of_the_double(doubled, tmp_path, schema):
    directory, tag = doubled
    costumes, hairs = (_Catalog(directory).ids(table) for table in guests.TABLES)
    own = {row["bodyAssetId"]: row for row in costumes.values() if row["characterId"] == "char-kor"
           and not guests.is_guest(row["id"]) and (not row["isUserUnavailable"] or row["id"] in guests.COSTUME_IDS)
           and (not row["isDisableAdmin"] or row["id"] in guests.ADMIN_COSTUME_IDS)}
    for idol in {row["characterId"] for row in costumes.values() if guests.is_guest(row["id"])}:
        copies = [row for row in costumes.values() if row["characterId"] == idol and "-guest-kor-" in row["id"]]
        assert len(copies) == (0 if idol == "char-kor" else len(own))
        for copy in copies:
            original, usual = own[copy["bodyAssetId"]], hairs[copy["defaultHairId"]]
            assert copy["sdAssetId"] == original["sdAssetId"] and fits(usual, copy["id"])
            assert (usual["hairAssetId"], usual["faceAssetId"]) == tuple(
                hairs[original["defaultHairId"]][name] for name in ("hairAssetId", "faceAssetId"))
        worn = {hair["id"] for hair in hairs.values() if hair["characterId"] == idol
                and any(fits(hair, copy["id"]) for copy in copies)}
        assert all(map(guests.is_guest, worn))  # No own head on the body of the double.
        for hair in worn:
            if "-guest-kor-" in hair:
                assert all("-guest-kor-" in name for name in hairs[hair]["wearableCostumeIds"])
    for table, rows in zip(guests.TABLES, (costumes, hairs)):  # The game reads the same rows.
        packed = rows_of(tmp_path, tag, table, schema)
        assert set(packed) >= {name for name in rows if guests.is_guest(name)}


@needs_data
def test_one_idol_stands_in_every_place_and_the_account_stays_clean(doubled, tmp_path, schema):
    directory = doubled[0]
    state = guests.GuestState(tmp_path / "media-state.db", schema, directory, tmp_path / guests.CHOICES_NAME)
    client = Client(tmp_path, schema, directory, state)
    idols, outfits = ["char-kan", "char-mhk", "char-rio"], ["kor-idol-00", "kor-trng-00", "kor-idol-02"]
    costumes = [guests.costume_id(idol, body) for idol, body in zip(idols, outfits)]
    table = _Catalog(directory).ids("Costume")
    worn = [table[name]["defaultHairId"] for name in costumes]
    for costume, hair in zip(costumes, worn):
        client("/api.Costume/SetLiveCostume", costumeId=costume, hairId=hair)
    path = "/api.Photo/CheckShooting"
    known = schema.request_type(path).DESCRIPTOR.fields_by_name
    client(path, **{name: value for name, value in dict(
        characterIds=idols, costumeIds=costumes, hairIds=worn, actionType=3, photoMusicId="music-thrx-006",
        photoStageId="stage-live-dome-00-00").items() if name in known})
    account = client("/api.User/Get")
    times = {row.costumeId: row.obtainedTime for row in account.costumes}
    assert max(times[name] for name in costumes) < min(times[name] for name in times if not guests.is_guest(name))
    assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0]


@needs_data
def test_the_double_is_the_first_favourite(opened, tmp_path, schema):
    directory, path = opened[0], tmp_path / "media-state.db"
    assert guests.favorite_idol(schema, path, "sandbox", directory) == "char-ktn"
    client = Client(tmp_path, schema, directory, State(path))
    assert guests.favorite_idol(schema, path, "sandbox", directory) == "char-ktn"
    client("/api.Profile/UpdateFavoriteCharacters", favoriteCharacterIds=["char-smr", "char-kor"])
    assert guests.favorite_idol(schema, path, "sandbox", directory) == "char-smr"
    client("/api.Profile/UpdateFavoriteCharacters", favoriteCharacterIds=[])
    assert guests.favorite_idol(schema, path, "sandbox", directory) is None
