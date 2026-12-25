"""Songs that are newer than the payload: the packs of the game, the tables of the server and the file lists."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil

import pytest

from idoly_local import new_song_catalog, new_song_data, new_songs
from idoly_local.gameplay import _Catalog
from idoly_local.octo_manifest import Database
from idoly_local.octo_runtime import (installed_resource_archive_pin, latest_resource_archive_pin,
                                      load_octo_archive)
from idoly_local.restored_masters import MasterCatalog
from idoly_local.schema import Schema

MASTERS = os.environ.get("IDOLY_TEST_MASTER_DIR")
needs_data = pytest.mark.skipif(not MASTERS, reason="IDOLY_TEST_MASTER_DIR names the installed master-json directory")
SONGS = ("music-hsm-019", "music-moon-012", "music-sun-010")
FILMS = ("music-mv-027", "music-mv-028", "music-mv-029")
CATALOGS = {"android": ("public-octo", 1097, 1102), "ios": ("public-octo-ios", 1169, 1174)}


@pytest.fixture(scope="module")
def schema():
    return Schema.from_descriptor_set(Path(MASTERS or ".").parent / "protocol/idolypride-6.1.1.pb")


@pytest.fixture
def opened(tmp_path, schema):
    """open_songs in a copy of the packs, for a language, a mode and a sort order of the photography list."""
    directory = Path(MASTERS)
    source = directory.parent / "original-master"

    def start(language="ko", media_mode=True, mv_sort="recent", **options):
        name = ("media-" if media_mode else "") + "master-tag.json"
        folder = source if language == "ja" else source / "languages" / language
        value = json.loads((folder / name).read_text())
        chosen = json.loads((folder / name.replace("-tag", "-sort")).read_text())["variants"]["PhotoQuestMusic"][mv_sort]
        value["masterTagPacks"] = [chosen["pack"] if pack["type"] == "PhotoQuestMusic" else pack
                                   for pack in value["masterTagPacks"]]
        tag = tmp_path / name
        tag.write_text(json.dumps(value))
        for pack in value["masterTagPacks"]:
            if pack["type"] in new_songs.TABLES:
                shutil.copy(source / "assets/master" / pack["fileName"], tmp_path)
        return tag, new_songs.open_songs(schema, tag, tmp_path, directory, language,
                                         media_mode=media_mode, mv_sort=mv_sort, **options)
    yield start
    new_songs.close_songs(directory)


def pack_rows(directory, tag, table, schema):
    dbapi2 = pytest.importorskip("sqlcipher3").dbapi2
    from google.protobuf import message_factory
    pack = next(row for row in json.loads(tag.read_text())["masterTagPacks"] if row["type"] == table)
    message = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table))
    assert (directory / pack["fileName"]).stat().st_size == pack["fileSize"]
    database = dbapi2.connect(str(directory / pack["fileName"]))
    try:
        database.execute(f"PRAGMA key = \"x'{pack['cryptoKey']}'\"")
        database.execute("PRAGMA cipher_compatibility = 4")
        assert database.execute("PRAGMA cipher_integrity_check").fetchall() == []
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        rows = {row[:-1]: message.FromString(row[-1]) for row in database.execute(f'SELECT * FROM "{table}"')}
        for key, row in rows.items():  # The key columns are those of the row.
            assert key == ((row.id,) if hasattr(row, "id") else
                           (row.musicId, row.characterId) if table == "MusicMasteryReward" else (row.musicId,))
        return rows
    finally:
        database.close()


@needs_data
@pytest.mark.parametrize("media_mode", [False, True])
def test_the_game_gets_the_songs_and_every_original_row(opened, tmp_path, schema, media_mode):
    tag, served = opened(media_mode=media_mode)
    assert served == tag.with_name(new_songs.TAG_NAME)
    before = {pack["type"]: pack for pack in json.loads(tag.read_text())["masterTagPacks"]}
    after = {pack["type"]: pack for pack in json.loads(served.read_text())["masterTagPacks"]}
    assert {table for table in before if before[table] != after[table]} == set(new_songs.TABLES)
    assert json.loads(served.read_text())["version"].startswith("new-songs-v1-")
    for table, added in (("Music", 6), ("PhotoQuestMusic", 3), ("ShowcaseMusic", 3), ("MusicMasteryReward", 84)):
        old, new = (pack_rows(tmp_path, path, table, schema) for path in (tag, served))
        assert len(new) == len(old) + added
        for key, row in old.items():
            if table == "PhotoQuestMusic":
                new[key].order = row.order
            assert new[key] == row
    musics = pack_rows(tmp_path, served, "Music", schema)
    assert [musics[song,].name for song in SONGS] == ["星降る軌跡", "Let’s shoot for the stars!", "出会えた奇跡が"]
    assert [musics[song,].singer for song in SONGS] == ["호시미 프로덕션", "달의 템페스트", "서니 피스"]
    assert [musics[film,].mvAssetId for film in FILMS] == ["mov_mv_mv-027", "mov_mv_mv-028", "mov_mv_mv-029"]
    assert all(row.releaseTime > 0 and len(row.volumePermyriads) > 100 for row in (musics[song,] for song in SONGS))
    conditions = _Catalog(Path(MASTERS)).ids("Condition")
    for film in FILMS:
        row = pack_rows(tmp_path, served, "PhotoQuestMusic", schema)[film,]
        if media_mode:
            assert row.viewConditionId == row.unlockConditionId == ""
        else:
            assert row.viewConditionId == "cd-clear-area-main-007" and row.unlockConditionId in conditions


@needs_data
@pytest.mark.parametrize("language", ["ja", "ko", "en"])
@pytest.mark.parametrize("mv_sort", ["recent", "old", "title", "id"])
def test_the_photography_list_keeps_the_chosen_order(opened, tmp_path, schema, language, mv_sort):
    tag, served = opened(language, mv_sort=mv_sort)
    old, new = (pack_rows(tmp_path, path, "PhotoQuestMusic", schema) for path in (tag, served))
    rank = {key[0]: row.order for key, row in new.items()}
    assert sorted(rank.values()) == list(range(1, len(rank) + 1))
    kept = sorted(old.values(), key=lambda row: row.order)
    assert [row.id for row in kept] == sorted((row.id for row in kept), key=rank.get)
    listed = sorted(new.values(), key=lambda row: row.order)
    if mv_sort == "recent":
        assert [row.id for row in listed[:3]] == list(FILMS)
    elif mv_sort == "old":
        assert [row.id for row in listed[-3:]] == list(FILMS)
    else:
        keys = [row.name.casefold() if mv_sort == "title" else row.id for row in listed]
        assert keys == sorted(keys)


@needs_data
def test_no_installed_song_is_newer():
    newest = max(int(row["releaseTime"]) for row in json.loads((Path(MASTERS) / "Music.json").read_text()))
    assert all(int(row["releaseTime"]) > newest for row in new_songs.song_rows()["Music"])


@needs_data
@pytest.mark.parametrize("catalog", [_Catalog, MasterCatalog])
def test_the_server_knows_the_songs_only_while_the_game_does(opened, catalog):
    directory = Path(MASTERS)
    tables = [table for table in new_songs.TABLES if (directory / (table + ".json")).exists() or catalog is MasterCatalog]
    before = {table: list(catalog(directory).rows(table)) for table in tables}
    opened("ko")
    fresh = catalog(directory)
    for table in tables:
        rows = fresh.rows(table, required=True)
        assert rows[:len(before[table])] == before[table] and rows[len(before[table]):] == new_songs.song_rows()[table]
        assert fresh.rows(table) is rows  # Added once.
    assert {*SONGS, *FILMS} <= fresh.ids("Music").keys() and set(FILMS) <= fresh.ids("PhotoQuestMusic").keys()
    new_songs.close_songs(directory)
    assert {table: catalog(directory).rows(table) for table in tables} == before


@needs_data
def test_a_second_start_reuses_the_same_files(opened, tmp_path):
    _tag, served = opened()
    files = {path.name: (path.stat().st_mtime_ns, path.read_bytes()) for path in tmp_path.glob("new-songs-*.db")}
    value = served.read_bytes()
    _tag, served = opened()
    assert len(files) == 4 and served.read_bytes() == value
    assert {path.name: (path.stat().st_mtime_ns, path.read_bytes()) for path in tmp_path.glob("new-songs-*.db")} == files
    opened(mv_sort="old")
    assert len(list(tmp_path.glob("new-songs-*.db"))) == 4 and not list(tmp_path.glob(".new-songs-*"))


@needs_data
def test_a_failure_leaves_the_game_and_the_server_as_they_were(opened, tmp_path, monkeypatch):
    def broken(*_args):
        raise RuntimeError("AES")
    tag, served = opened(aes_cbc=broken)
    assert served == tag and "music-mv-027" not in _Catalog(Path(MASTERS)).ids("Music")
    monkeypatch.setattr(new_songs, "MASTER_VERSION", "0" * 64)  # Another payload.
    tag, served = opened()
    assert served == tag and "music-mv-027" not in _Catalog(Path(MASTERS)).ids("Music")


@needs_data
@pytest.mark.parametrize("platform", ["android", "ios"])
def test_the_file_list_gains_only_the_files_of_the_songs(platform):
    folder, installed, newer = CATALOGS[platform]
    directory = Path(MASTERS).parent / folder
    settings, raw = load_octo_archive(directory, platform=platform)
    _plain, old = load_octo_archive(directory, platform=platform, with_new_songs=False)
    assert old == (directory / "manifest.pb").read_bytes() and _plain["revision"] == installed
    assert installed_resource_archive_pin(platform)["revision"] == installed
    pin = latest_resource_archive_pin(platform)
    assert pin["revision"] == settings["revision"] == newer
    assert pin["manifest_sha256"] == settings["manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    assert new_song_catalog.is_newer_catalog(platform, raw) and not new_song_catalog.is_newer_catalog(platform, old)
    before, after = Database.FromString(old), Database.FromString(raw)
    assert after.revision == newer
    for name in ("assetBundleList", "resourceList"):
        known = {row.id: row for row in getattr(before, name)}
        added = {row.name for row in getattr(after, name) if row.id not in known}
        assert all(known[row.id] == row for row in getattr(after, name) if row.id in known)
        if name == "resourceList":
            assert added == {f"mov_mv_mv-0{number}{size}.mp4" for number in (27, 28, 29) for size in ("", "_1080p")}
        else:
            assert added == {kind + song.removeprefix("music-") for song in SONGS for kind in
                             ("sud_music_toy_", "sud_music_select_", "sud_music_short_", "img_music_jacket_")}
    assert len(after.assetBundleList) == len(before.assetBundleList) + 12


@needs_data
@pytest.mark.parametrize("platform", ["android", "ios"])
def test_a_japanese_game_with_the_installed_list_gets_the_newer_one(tmp_path, platform):
    from idoly_local.octo_runtime import create_octo_gateway
    folder, installed, newer = CATALOGS[platform]
    shutil.copytree(Path(MASTERS).parent / folder, tmp_path / folder)
    gateway, _tracker = create_octo_gateway(tmp_path, "http://127.0.0.1:8080", platform=platform,
                                            allow_downloads=False, language="ja")
    settings = json.loads((tmp_path / folder / "settings.json").read_text())
    headers = {"X-OCTO-KEY": settings["client_key"], "Accept": "application/x-protobuf,x-octo-app/212"}
    try:
        assert gateway.manifest.revision == newer
        path = f"/v2/pub/a/212/v/{settings['application_version']}/list/"
        sizes = [len(gateway.manifest.manifest_response(path + str(revision), headers)) for revision in (0, installed, newer)]
        assert sizes[0] == sizes[1] > 5_000_000 and sizes[2] < 200
    finally:
        gateway.close()


@needs_data
def test_a_damaged_addition_stops_the_list(monkeypatch):
    entry = {**new_song_data.CATALOGS["android"], "changes": new_song_data.CATALOGS["android"]["changes"][:-1]}
    monkeypatch.setitem(new_song_catalog.CATALOGS, "android", entry)
    with pytest.raises(ValueError, match="damaged"):
        load_octo_archive(Path(MASTERS).parent / "public-octo")


@needs_data
def test_a_resource_archive_of_the_installed_list_can_still_be_imported(tmp_path, monkeypatch):
    from idoly_local import resource_archive
    from idoly_local.resource_library import ResourceLibrary, ResourceLibraryError
    shutil.copytree(Path(MASTERS).parent / "public-octo", tmp_path / "public-octo")
    opened = []

    class Archive:
        def __init__(self, _source, *, platform, manifest_bytes, records):
            self.manifest = manifest_bytes

        def __enter__(self):
            opened.append(Database.FromString(self.manifest).revision)
            if opened[-1] != wanted:
                raise resource_archive.ResourceArchiveError("archive_manifest")
            return self

        def __exit__(self, *_args):
            pass

        def matching_objects(self, records, *, kind):
            return ()

        def fetch(self, *_args, **_options):
            raise AssertionError("nothing to read")
    monkeypatch.setattr(resource_archive, "VerifiedResourceArchive", Archive)
    library = ResourceLibrary.from_data_dir(tmp_path)
    try:
        for wanted, tried in ((1102, [1102]), (1097, [1102, 1097]), (1087, [1102, 1097, 1087])):
            opened.clear()
            assert library.import_from(io.BytesIO(b""), "android")["failed_files"] == 0 and opened == tried
        wanted = 1
        with pytest.raises(ResourceLibraryError):
            library.import_from(io.BytesIO(b""), "android")
    finally:
        library.close()


@needs_data
def test_the_ios_smoke_probe_expects_the_newer_list(tmp_path):
    import importlib.util
    from zipfile import ZipFile
    path = Path(__file__).resolve().parents[1] / "ios-unified/probe/smoke_probe.py"
    spec = importlib.util.spec_from_file_location("new_song_smoke_probe", path)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    (tmp_path / "LocalServer").mkdir()
    with ZipFile(tmp_path / "LocalServer/ServerData.zip", "w") as archive:
        for name in ("settings.json", "manifest.pb"):
            archive.write(Path(MASTERS).parent / "public-octo-ios" / name, "data/public-octo-ios/" + name)
    settings, original = probe._sdk_source(tmp_path)
    assert settings["revision"] == 1169 and original.revision == 1174
