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
STM, LMN, LIM, KOH = ("char-guest-" + key for key in ("stm", "lmn", "lim", "koh"))
SINGERS = {STM: ("stm-casl-00", "stm-hair-02"), LMN: ("lmn-casl-00", "lmn-base-00"), LIM: ("lim-casl-00", "lim-base-00")}
STAGE = {"actionType": 3, "photoMusicId": "music-thrx-006", "photoStageId": "stage-live-dome-00-00"}


def cast(*members):
    return {"characterIds": [name for name, _, _ in members],
            "costumeIds": [guests.costume_id(name, body) for name, body, _ in members],
            "hairIds": [guests.hair_id(name, hair) for name, _, hair in members]}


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
    added = {}
    for table in guests.TABLES:
        old, new = (rows_of(tmp_path, path, table, schema) for path in (tag, served))
        assert all(new[key] == row for key, row in old.items())
        added[table] = {key: new[key] for key in new.keys() - old.keys()}
    assert set(added["Character"]) == {STM, LMN, LIM, KOH} and set(added["CharacterGroup"]) == {guests.GROUP}
    assert [row.characterId for row in added["CharacterGroup"][guests.GROUP].mappings] == [STM, LMN, LIM, KOH]
    assert {row.characterGroupId for row in added["Character"].values()} == {guests.GROUP}
    # Type 2 keeps them out of the favourites, jobs, card filters and home talks of the game.
    assert {row.type for row in added["Character"].values()} == {added["CharacterGroup"][guests.GROUP].characterType} == {2}
    assert [added["Character"][name].firstName for name in (STM, LMN, LIM, KOH)] == ["사토미", "레몬", "라임", "코헤이"]
    satomi = added["Costume"]["cos-guest-stm-guest-stm-idol-02"]
    assert (satomi.name, satomi.bodyAssetId, satomi.characterId) == ("하시모토 사토미 (무대 의상)", "stm-idol-02", STM)
    assert {row.characterId for table in ("Costume", "Hair") for row in added[table].values()} == {STM, LMN, LIM, KOH}
    assert (len(added["Hair"]), sum(row.characterId == KOH for row in added["Costume"].values())) == (9, 2)
    head = added["Hair"]["hair-guest-lmn-guest-lmn-base-00"]
    assert (head.hairAssetId, head.faceAssetId) == ("lmn-base-00", "lmn-base-00")
    # The server and the game know the same rows, and every reference between them is closed.
    catalog = _Catalog(directory)
    for table in guests.TABLES[:3]:
        assert {name for name in catalog.ids(table) if guests.is_guest(name)} == set(added[table])
    for person in added["Character"].values():
        assert {person.defaultCostumeId, person.defaultLiveCostumeId} <= set(person.costumeIds) <= set(added["Costume"])
    assert {row.defaultHairId for row in added["Costume"].values()} <= set(added["Hair"])


@needs_data
def test_guests_and_idols_wear_only_their_own_clothes(opened):
    """A body comes with its outfit: the clothes of an idol would bring her physique."""
    costumes, hairs = (_Catalog(opened[0]).ids(table) for table in guests.TABLES[:2])
    for guest in guests.GUESTS:
        name, own = guests.character_id(guest), {outfit.body for outfit in guest.outfits}
        assert {row["bodyAssetId"] for row in costumes.values() if row["characterId"] == name} == own
        assert all(body.startswith(guest.key + "-") for body in own) and len(own) == 2
        worn = {guests.costume_id(name, body) for body in own}
        assert all(set(row["wearableCostumeIds"]) == worn for row in hairs.values() if row["characterId"] == name)
    # The idols have only their own as well: 33 to 52 outfits, none of a guest or of another idol.
    idols = {row["id"]: row["assetId"] for row in _Catalog(opened[0]).rows("Character") if row["type"] in (1, 3)}
    rows = [row for row in costumes.values() if row["characterId"] in idols]
    assert len(idols) == 21 and {row["characterId"] for row in rows} == set(idols)
    assert all(row["bodyAssetId"].split("-")[0] == idols[row["characterId"]] for row in rows)


@needs_data
def test_hairs_name_only_outfits_that_the_game_has(opened, tmp_path, schema):
    """Hair.IsWearableCostume looks every named outfit up. At a missing one the game never leaves the loading of Home."""
    directory, tag, served, _ = opened
    tables = [{name: _Catalog(directory).ids(name) for name in guests.TABLES[:2]},
              {name: rows_of(tmp_path, served, name, schema) for name in guests.TABLES[:2]}]
    for table in tables:  # Those of the server and those of the game.
        for name, row in table["Hair"].items():
            read = row.get if isinstance(row, dict) else lambda field, row=row: getattr(row, field)
            named = {*read("wearableCostumeIds"), *read("notWearableCostumeIds"), read("fittingCostumeId")} - {""}
            assert named <= set(table["Costume"]), name


@needs_data
def test_every_model_and_small_figure_exists_on_both_platforms(opened, tmp_path, schema):
    directory, tag, *_ = opened
    costumes, hairs = (_Catalog(directory).ids(table) for table in guests.TABLES[:2])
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
def test_guests_dress_themselves_while_the_stored_account_never_holds_one(opened, tmp_path, schema):
    directory, choices = opened[0], tmp_path / guests.CHOICES_NAME
    state = guests.GuestState(tmp_path / "media-state.db", schema, directory, choices)
    client = Client(tmp_path, schema, directory, state)
    account = client("/api.User/Get")
    names = [row.characterId for row in account.characters]
    assert len(names) == len(set(names)) and set(names) >= {STM, LMN, LIM, KOH}
    assert len({row.costumeId for row in account.costumes}) == len(account.costumes)
    usual = client.worn(STM)
    assert usual == (guests.costume_id(STM, "stm-idol-02"), guests.hair_id(STM, "stm-base-00"))
    for name, (body, hair) in SINGERS.items():
        reply = client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id(name, body), hairId=guests.hair_id(name, hair))
        assert reply.commonResponse.updatedData.characters[0].liveCostumeId == guests.costume_id(name, body)
    changed = guests.costume_id(STM, "stm-casl-00"), guests.hair_id(STM, "stm-hair-02")
    client("/api.Costume/SetLiveCostume", costumeId=changed[0], hairId=changed[1])
    assert client.worn(STM) == changed
    assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0]  # What an older app reads.
    # Another start remembers the outfits.
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory, choices))
    assert client.worn(STM) == changed and client.worn(LMN)[0] == guests.costume_id(LMN, "lmn-casl-00")
    client("/api.Costume/SetLiveCostume", costumeId=usual[0], hairId=usual[1])
    assert client.worn(STM) == usual and client.worn(LIM)[0] == guests.costume_id(LIM, "lim-casl-00")
    assert STM not in json.loads(choices.read_text())["profiles"]["sandbox"]["idols"]
    for costume, hair in ((guests.costume_id(STM, "stm-idol-02"), guests.hair_id(KOH, "koh-base-00")),
                          (guests.costume_id(KOH, "koh-casl-00"), guests.hair_id(STM, "stm-base-00")),
                          (guests.costume_id(STM, "ktn-idol-00"), guests.hair_id(STM, "stm-base-00"))):
        with pytest.raises(PermissionError):
            client("/api.Costume/SetLiveCostume", costumeId=costume, hairId=hair)


@needs_data
def test_an_older_client_gets_the_account_without_the_guests(opened, tmp_path, schema):
    offered = []
    state = guests.GuestState(tmp_path / "media-state.db", schema, opened[0], tmp_path / guests.CHOICES_NAME, lambda: bool(offered))
    client = Client(tmp_path, schema, opened[0], state)
    assert b"-guest-" not in client("/api.User/Get").SerializeToString()
    offered.append(True)  # It asked for GUEST_TILES_ROUTE.
    assert STM in {row.characterId for row in client("/api.User/Get").characters}


@needs_data
def test_an_outfit_from_the_older_way_is_forgotten(opened, tmp_path, schema):
    """2026.12.23.2 dressed the idols as guests and wrote that in the same file."""
    choices = tmp_path / guests.CHOICES_NAME
    client = Client(tmp_path, schema, opened[0], State(tmp_path / "media-state.db"))
    account, usual = client("/api.User/Get").userPublic.publicUserId, client.worn("char-kor")
    choices.write_text(json.dumps({"version": 1, "profiles": {"sandbox": {"account": account, "idols": {
        "char-kor": {"live": ["cos-kor-guest-stm-idol-02", "hair-kor-guest-stm-base-00"]}}}}}))
    client = Client(tmp_path, schema, opened[0], guests.GuestState(tmp_path / "media-state.db", schema, opened[0], choices))
    assert client.worn("char-kor") == usual


@needs_data
def test_a_song_accepts_guests_beside_idols_and_twice(opened, tmp_path, schema):
    client = Client(tmp_path, schema, opened[0], guests.GuestState(tmp_path / "media-state.db", schema, opened[0],
                                                                    tmp_path / guests.CHOICES_NAME))
    four = cast((STM, "stm-idol-02", "stm-base-00"), (LMN, "lmn-idol-00", "lmn-base-00"), (LIM, "lim-casl-00", "lim-base-00"),
                (KOH, "koh-casl-00", "koh-base-00"), (STM, "stm-casl-00", "stm-hair-02"))
    client("/api.Photo/CheckShooting", **four, **STAGE)
    idol = next(row for row in client("/api.User/Get").characters if row.characterId == "char-ktn")
    mixed = {key: [*values[:4], extra] for (key, values), extra in zip(
        four.items(), ("char-ktn", idol.liveCostumeId, idol.liveHairId))}
    client("/api.Photo/CheckShooting", **mixed, **STAGE)
    client("/api.PhotoPanorama/CheckShooting", photoMusicId="music-hsm-003", **mixed)
    with pytest.raises(PermissionError):  # The clothes of another.
        client("/api.Photo/CheckShooting", **{**four, "characterIds": [KOH, LMN, LIM, STM, STM]}, **STAGE)
    assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0]


@needs_data
def test_other_places_of_an_account_never_keep_a_guest(opened, tmp_path, schema):
    client = Client(tmp_path, schema, opened[0], guests.GuestState(tmp_path / "media-state.db", schema, opened[0],
                                                                    tmp_path / guests.CHOICES_NAME))
    for path, fields in (("/api.Profile/UpdateFavoriteCharacters", dict(favoriteCharacterIds=[STM, "char-ktn"])),
                         ("/api.Home/SetCharacterPosition", dict(positions=[dict(type=1, characterId=STM)]))):
        try:
            client(path, **fields)
        except PermissionError:
            pass
        assert b"-guest-" not in State(tmp_path / "media-state.db").snapshot("sandbox")[0], path


@needs_data
def test_a_photo_of_a_guest_belongs_to_nobody(opened, tmp_path, schema):
    from idoly_local.feature_routes import FeatureRoutes
    from idoly_local.photo_store import PictureFiles
    from idoly_local.runtime_facts import RuntimeFacts
    from idoly_local.state import unpack_response
    from photo_kit import jpeg
    directory = opened[0]
    client = Client(tmp_path, schema, directory, guests.GuestState(tmp_path / "media-state.db", schema, directory,
                                                                    tmp_path / guests.CHOICES_NAME))
    files = PictureFiles(tmp_path, client.state, schema, "sandbox", True)
    files.ask()
    routes = FeatureRoutes(schema, client.state, "sandbox", directory, media_mode=True, runtime=RuntimeFacts(photo_pictures=files))
    number = iter(range(1, 9))

    def rpc(path, **fields):
        return schema.response_type(path).FromString(routes.handle(
            path, schema.request_type(path)(**fields).SerializeToString(), str(next(number))))
    members = cast(*((STM, "stm-idol-02", "stm-base-00"),) * 5)
    image = rpc("/api.Photo/CheckShooting", **members, **STAGE).commonResponse.updatedData.user.nextPhotoImageIds[0]
    for name in (image, image + "_t"):
        assert files.receive(name, jpeg())[0] == 200
    photo, = rpc("/api.Photo/CreateShootings", **members, **STAGE, createShootingParams=[
        {"photoImageId": image, "itemId": "item-photo_shooting-01", "mainCharacterId": STM}]).photos
    assert photo.focusCharacterId == "" and photo.photoId in {row.photoId for row in client("/api.User/Get").photos}
    for rows in State(tmp_path / "media-state.db").account_snapshot("sandbox")[0]["tables"].values():
        for value in (value for row in rows for value in row.values()):
            assert b"-guest-" not in (unpack_response(value) if isinstance(value, bytes) else str(value).encode())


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
    client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id(STM, "stm-casl-00"),
           hairId=guests.hair_id(STM, "stm-base-00"))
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
def test_a_replaced_account_does_not_inherit_guests(opened, tmp_path, schema):
    directory = opened[0]
    state, client = dressed(tmp_path, schema, directory)
    raw, fingerprint = State(tmp_path / "media-state.db").snapshot("sandbox")
    other = schema.response_type("/api.User/Get").FromString(raw)
    other.userPublic.publicUserId = "another"
    State(tmp_path / "media-state.db").save_snapshot("sandbox", other.SerializeToString(), fingerprint)
    row = next(row for row in state._message.FromString(state.snapshot("sandbox")[0]).characters
               if row.characterId == STM)
    assert row.liveCostumeId == guests.costume_id(STM, "stm-idol-02")


@needs_data
def test_parallel_requests_keep_every_choice(opened, tmp_path, schema):
    from concurrent.futures import ThreadPoolExecutor
    directory = opened[0]
    _, client = dressed(tmp_path, schema, directory)
    worn = {STM: "stm-idol-02", LMN: "lmn-casl-00", LIM: "lim-casl-00", KOH: "koh-schl-00"}
    hairs = {STM: "stm-hair-03", LMN: "lmn-base-00", LIM: "lim-base-00", KOH: "koh-base-00"}

    def wear(name):
        client("/api.Costume/SetLiveCostume", costumeId=guests.costume_id(name, worn[name]), hairId=guests.hair_id(name, hairs[name]))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(wear, worn))
    assert all(client.worn(name)[0] == guests.costume_id(name, body) for name, body in worn.items())
