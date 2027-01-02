"""Mods of 3D files: the store, the changed list of files, and the page's requests."""
import hashlib
import http.client
import io
import json
from pathlib import Path
import threading
import zipfile

import pytest

from idoly_local import mod_service
from idoly_local.assets import create_asset_server
from idoly_local.mod_service import ModService, read_zip, write_zip
from idoly_local.mods import ModError, ModLayer, ModStore, masked_bundle, plain_bundle
from idoly_local.octo_manifest import Database
from idoly_local.resource_translation_runtime import select_resource_translation

BODY, HAIR = "mdl_chr_ktn-idol-02_body", "mdl_chr_ktn-base-00_hair"
REST = "mot_all_chr_ktn_idle-001_pose"
RAW = b"UnityFS\0" + bytes(range(256)) * 3


def catalog(*names, revision=7):
    database = Database(revision=revision, urlFormat="x")
    for index, name in enumerate(names, 1):
        row = database.assetBundleList.add()
        row.id, row.name, row.size, row.crc, row.state = index, name, 100 + index, 5, 2
        row.md5, row.objectName, row.generation, row.uploadVersionId = "%032x" % index, "obj%03d" % index, 1000 + index, 9
    return database.SerializeToString(deterministic=True)


def code(call, *args, **kwargs):
    with pytest.raises(ModError) as error:
        call(*args, **kwargs)
    return error.value.code


def test_store_keeps_changes_and_deletes_whole_mods(tmp_path):
    store = ModStore(tmp_path)
    assert store.rows() == []
    first = store.add("분홍", "android", [(BODY, RAW)], {"kind": "body"}, now=1)
    second = store.add("머리", "android", [(HAIR, RAW + b"x")], now=2)
    assert [row["name"] for row in ModStore(tmp_path).rows()] == ["분홍", "머리"]
    assert store.read(first["id"], BODY) == RAW and not store.enable(first["id"], False)["enabled"]
    assert [row["enabled"] for row in store.rows()] == [False, True]
    store.remove(second["id"])
    assert [path.name for path in (tmp_path / "mods").iterdir()] == [first["id"]]
    assert code(store.remove, second["id"]) == code(store.read, first["id"], HAIR) == "mod_unknown"


@pytest.mark.parametrize("name", ["mst_quest", "sud_music_liz-005", "../" + BODY, BODY + "\n", "mdl_chr_x_other", 3])
def test_only_character_files_can_be_changed(tmp_path, name):
    assert code(ModStore(tmp_path).add, "a", "android", [(name, RAW)]) == "mod_object_unsupported"


def test_store_refuses_broken_input_and_leaves_nothing(tmp_path):
    store = ModStore(tmp_path)
    assert code(store.add, "a", "android", [(BODY, b"PK\x03\x04")]) == "mod_bundle_invalid"
    assert code(store.add, " ", "android", [(BODY, RAW)]) == code(store.add, "a\nb", "ios", [(BODY, RAW)]) == "mod_name_invalid"
    assert code(store.add, "a", "windows", [(BODY, RAW)]) == code(store.add, "a", "ios", []) == code(store.add, "a", "ios", [(BODY, RAW)] * 2) == "mod_invalid"
    assert not (tmp_path / "mods").exists()


def test_damaged_mod_is_left_out(tmp_path):
    store = ModStore(tmp_path)
    good, cut = store.add("good", "ios", [(BODY, RAW)], now=1), store.add("cut", "ios", [(HAIR, RAW)], now=2)
    next((tmp_path / "mods" / cut["id"]).glob("*.bundle")).write_bytes(RAW[:-1])
    (tmp_path / "mods" / ("0" * 16)).mkdir()
    assert [row["id"] for row in store.rows()] == [good["id"]]


def test_layer_changes_only_its_rows_and_serves_the_copy(tmp_path):
    store, original = ModStore(tmp_path), catalog(BODY, HAIR, "env_live")
    store.add("old", "android", [(BODY, RAW)], now=1)
    newest = store.add("new", "android", [(BODY, RAW + b"new"), ("mdl_chr_none-01_hair", RAW)], now=2)
    store.add("other device", "ios", [(HAIR, RAW)], now=3)
    layer = ModLayer(store, "android")
    before, after = Database.FromString(original), Database.FromString(layer.apply(original))
    row = after.assetBundleList[0]
    assert (row.size, row.md5, row.crc, row.objectName) == (len(RAW) + 3, hashlib.md5(masked_bundle(RAW + b"new", BODY)).hexdigest(), 0, "obj001")
    assert row.generation != 1001 and list(after.assetBundleList[1:]) == list(before.assetBundleList[1:])
    assert layer.active == [BODY] and layer.skipped == ["mdl_chr_none-01_hair"]
    record = layer.originals[BODY]
    assert (record.size, record.generation) == (101, 1001) and layer.open_source(record) is None
    with layer.open_source(next(record for record, *_ in layer._files.values())) as stream:
        assert stream.read() == masked_bundle(RAW + b"new", BODY)
    store.enable(newest["id"], False)
    assert Database.FromString(ModLayer(store, "android").apply(original)).assetBundleList[0].size == len(RAW)


def test_a_deleted_mod_serves_the_running_game_until_the_next_start(tmp_path):
    store, original = ModStore(tmp_path), catalog(BODY, HAIR)
    used, unused = store.add("used", "android", [(BODY, RAW)], now=1), store.add("off", "android", [(HAIR, RAW)], enabled=False, now=2)
    layer = ModLayer(store, "android")
    layer.apply(original)
    record = next(record for record, *_ in layer._files.values())
    for row in (used, unused):
        store.remove(row["id"])
    assert store.rows() == [] and code(store.remove, used["id"]) == "mod_unknown"
    assert [path.name for path in store.root.iterdir() if path.is_dir()] == [".gone-" + used["id"]]
    with layer.open_source(record) as stream:
        assert stream.read() == masked_bundle(RAW, BODY)
    again = ModLayer(ModStore(tmp_path), "android")
    assert again.rows == [] and again.apply(original) == original and not [path for path in store.root.iterdir() if path.is_dir()]
    with pytest.raises(FileNotFoundError):
        layer.open_source(record)


def test_no_mod_keeps_the_same_list_and_every_change_raises_the_revision(tmp_path):
    def select(change):
        return select_resource_translation(original, tmp_path, tmp_path, language="ja", platform="android", change=change)
    store, original = ModStore(tmp_path), catalog(BODY, HAIR)
    assert select(ModLayer(store, "android").apply) == (original, None, False)
    row = store.add("a", "android", [(BODY, RAW)])
    first, _, older = select(ModLayer(store, "android").apply)
    store.remove(row["id"])
    second, _, still_older = select(ModLayer(store, "android").apply)
    first, second = Database.FromString(first), Database.FromString(second)
    assert older and still_older and 7 < first.revision < second.revision
    assert first.assetBundleList[0].size == len(RAW) and second.assetBundleList[0].size == 101


def test_copies_of_former_mods_leave_the_cache(tmp_path):
    store, original, cache = ModStore(tmp_path), catalog(BODY, HAIR), tmp_path / "cache"
    row = store.add("a", "android", [(BODY, RAW)])
    layer = ModLayer(store, "android")
    layer.apply(original)
    layer.tidy(cache)
    copy, other = (cache / key[:2] / (key + ".bin") for key in (*layer._files, "ab" * 32))
    for path in (copy, other):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    layer.tidy(cache)
    assert copy.exists()
    store.remove(row["id"])
    assert store.rows() == []
    ModLayer(store, "android").tidy(cache)
    assert not copy.exists() and other.exists()


def test_masked_file_is_opened_by_its_name():
    masked = masked_bundle(RAW, BODY)
    assert masked[:8] != RAW[:8] and masked[256:] == RAW[256:]
    assert plain_bundle(masked, BODY) == RAW == plain_bundle(RAW, BODY) != plain_bundle(masked, HAIR)


def test_zip_round_trip_and_refusals():
    row = {"name": "a", "platform": "ios", "objects": [{"name": BODY}], "note": {"v": 1}}
    raw = write_zip(row, lambda name: RAW)
    assert read_zip(raw) == ({"format": "idoly-mod", "version": 1, "name": "a", "platform": "ios", "objects": [BODY], "note": {"v": 1}}, [(BODY, RAW)])
    assert code(read_zip, b"nothing") == code(read_zip, raw[:-30]) == "mod_invalid"
    buffer = io.BytesIO(raw)
    with zipfile.ZipFile(buffer, "a") as archive:
        archive.writestr("run.py", "print(1)")
    assert code(read_zip, buffer.getvalue()) == "mod_invalid"


TABLES = {
    "Character": [{"id": "char-ktn", "assetId": "ktn", "name": "琴乃", "color": "5C88DA", "order": 1, "personalityType": 4}],
    "Hair": [{"id": "h", "hairAssetId": "ktn-base-00", "faceAssetId": "ktn-base-00", "characterId": "char-ktn", "name": "髪", "order": 1}],
    "Costume": [{"id": "c", "bodyAssetId": "ktn-idol-02", "characterId": "char-ktn", "defaultHairId": "h", "name": "衣装", "order": 1},
                {"id": "gone", "bodyAssetId": "ktn-none-00", "characterId": "char-ktn", "defaultHairId": "h", "name": "x", "order": 2}],
    "Music": [{"id": "m-hsm-2", "assetId": "hsm-002", "name": "曲", "order": 3}, {"id": "m-sun", "assetId": "sun-001", "name": "歌", "order": 1},
              {"id": "m-sun-solo", "assetId": "sun-001", "name": "歌(ソロ)", "order": 2}, {"id": "m-none", "assetId": "tri-009", "name": "動画だけ", "order": 4}, {"id": "m-x", "assetId": "", "name": "x", "order": 5}],
}
DANCES = [f"mot_live_chr_cmn_{key}_in" for key in ("sun-001_01", "sun-001_00", "sun-001-360_00", "hsm-002_00", "hsm-998_00", "result-success-a")] + ["mot_live_chr_koh_start-003_01_in"]


class Gateway:
    """The two parts of the real gateway that the service uses."""
    def __init__(self, raw):
        self.cache, self.manifest, self.root = self, self, "none"
        self.objects = {row.name: type("Record", (), {"kind": "assetbundle", "name": row.name, "size": len(RAW)})() for row in Database.FromString(raw).assetBundleList}

    def open_verified(self, record):
        return io.BytesIO(RAW)

    def handles(self, target):
        return False

    def close(self):
        pass


@pytest.fixture
def server(tmp_path):
    service = ModService(tmp_path, "android", tables=TABLES.__getitem__, names=lambda table: {"Costume": {"c": "의상"}, "Music": {"m-sun": "노래"}}.get(table, {}))
    service.attach(Gateway(catalog(BODY, HAIR, "mdl_chr_ktn-base-00_face", REST, *DANCES)), "ko")
    http_server = create_asset_server("127.0.0.1", 0, tmp_path)
    http_server.mods = service
    threading.Thread(target=http_server.serve_forever, daemon=True).start()

    def ask(path, body=None, headers=(), method=None):
        connection = http.client.HTTPConnection("127.0.0.1", http_server.server_port, timeout=5)
        connection.request(method or ("GET" if body is None else "POST"), mod_service.ROUTE + path, body, dict(headers))
        reply = connection.getresponse()
        raw = reply.read()
        connection.close()
        return reply.status, json.loads(raw) if reply.getheader("Content-Type").startswith("application/json") else raw, reply
    yield ask
    http_server.shutdown()
    http_server.server_close()


OWN = {"X-Idoly-Mods": "1"}


def test_page_adds_turns_off_exports_and_removes(server):
    status, state, _ = server("")
    assert status == 200 and state["platform"] == "android" and state["mods"] == [] and not state["restart"]
    assert server("/catalog")[1] == {
        "characters": [{"id": "ktn", "name": "琴乃", "color": "5C88DA", "face": "ktn-base-00", "order": 1, "motion": "d", "rest": True}],
        "bodies": [{"asset": "ktn-idol-02", "character": "ktn", "name": "의상", "hair": "ktn-base-00", "thumb": False}],
        "hairs": [{"asset": "ktn-base-00", "character": "ktn", "name": "髪", "thumb": False}],
        "faces": [{"asset": "ktn-base-00", "character": "ktn", "name": "髪", "hair": "ktn-base-00", "thumb": False}],
        "dances": [{"id": "sun-001", "name": "노래", "round": False, "places": ["00", "01"]}, {"id": "sun-001-360", "name": "노래", "round": True, "places": ["00"]},
                   {"id": "hsm-002", "name": "曲", "round": False, "places": ["00"]}]}
    assert server("/original/" + BODY)[1] == RAW == server("/original/" + DANCES[0])[1]
    assert server("/original/" + DANCES[-1])[1]["error"] == server("/original/" + DANCES[-2])[1]["error"] == "mod_object_unsupported"
    raw = write_zip({"name": "분홍/옷", "platform": "android", "objects": [{"name": BODY}], "note": {}}, lambda name: RAW + b"!")
    status, state, _ = server("/add", raw, OWN)
    identity = state["id"]
    assert status == 200 and state["restart"] and state["mods"][0]["name"] == "분홍/옷"
    status, body, reply = server("/export/" + identity)
    assert read_zip(body)[1] == [(BODY, RAW + b"!")] and "%EB%B6%84%ED%99%8D_" in reply.getheader("Content-Disposition")
    assert server("/item/" + identity + "/" + BODY)[1] == RAW + b"!"
    assert not server("/enable", json.dumps({"id": identity, "enabled": False}), OWN)[1]["restart"]
    assert server("/remove", json.dumps({"id": identity}), OWN)[1]["mods"] == []
    assert server("/remove", json.dumps({"id": identity}), OWN)[0] == 404


def test_a_backup_holds_the_zip_of_every_mod_that_is_asked_for(server):
    """Several mods at once: one ZIP that the page reads back mod by mod."""
    names = ["분홍/옷", "second"]
    chosen = [server("/add", write_zip({"name": name, "platform": "android", "objects": [{"name": BODY}], "note": {}},
                                       lambda name, i=i: RAW + bytes([i])), OWN)[1]["id"] for i, name in enumerate(names)]
    status, body, reply = server("/backup/" + ",".join(chosen + [chosen[0]]))  # The same mod twice goes in once.
    assert status == 200 and reply.getheader("Content-Type") == "application/zip"
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        assert archive.namelist() == ["01 분홍_옷.zip", "02 second.zip"]
        assert [read_zip(archive.read(name))[1] for name in archive.namelist()] == [[(BODY, RAW + b"\x00")], [(BODY, RAW + b"\x01")]]
    assert server("/backup/" + chosen[0] + ",missing")[1]["error"] == "mod_unknown"
    assert server("/backup/")[0] == 404 and server("/backup/,")[1]["error"] == "mod_unknown"


def test_other_sites_and_wrong_files_are_refused(server):
    raw = write_zip({"name": "a", "platform": "android", "objects": [{"name": BODY}], "note": {}}, lambda name: RAW)
    assert server("/add", raw)[0] == 403 and server("", headers={"Host": "evil.example"})[0] == 403
    assert server("/add", raw.replace(b'"android"', b'"ios"    '), OWN)[1]["error"] == "mod_invalid"  # The checksum of the ZIP.
    ios = write_zip({"name": "a", "platform": "ios", "objects": [{"name": BODY}], "note": {}}, lambda name: RAW)
    assert server("/add", ios, OWN)[1]["error"] == "mod_platform_differs"
    unknown = write_zip({"name": "a", "platform": "android", "objects": [{"name": "mdl_chr_zzz-00_body"}], "note": {}}, lambda name: RAW)
    assert server("/add", unknown, OWN)[1]["error"] == "mod_original_unknown"
    assert server("/original/actor-shader")[1] == RAW  # Only for the 3D view of the page:
    shader = write_zip({"name": "a", "platform": "android", "objects": [{"name": "actor-shader"}], "note": {}}, lambda name: RAW)
    assert server("/add", shader, OWN)[1]["error"] == "mod_object_unsupported"
    assert server("/original/" + REST)[1] == RAW and server("/original/mot_live_chr_ktn_sun-001_in")[0] == 400  # So are the motions.
    assert server("/add", write_zip({"name": "a", "platform": "android", "objects": [{"name": REST}], "note": {}}, lambda name: RAW), OWN)[1]["error"] == "mod_object_unsupported"
    assert server("/original/mst_quest")[0] == 400 and server("/nothing")[0] == 404 and server("/app/../mods.py")[0] == 404
    assert server("/share", b"text", OWN)[0] == 400
    picture = b"\x89PNG\r\n\x1a\n123"
    assert server("/" + server("/share", picture, OWN)[1]["path"])[1] == picture and server("/share/0")[0] == 404
    for model, kind in ((b"PK\x03\x04" + b"123", "application/zip"), (b"glTF\x02\0\0\0" + b"123", "model/gltf-binary"), (b"Kaydara FBX Binary  \0\x1a\0" + b"123", "application/octet-stream")):
        _, body, reply = server("/" + server("/share", model, OWN)[1]["path"])
        assert body == model and reply.getheader("Content-Type") == kind


def test_page_is_the_built_one(server):
    status, body, reply = server("/app/")
    assert status == 200 and b"editor.js" in body and "default-src 'none'" in reply.getheader("Content-Security-Policy")
    assert server("/app/bundle.js")[2].getheader("Content-Type").startswith("text/javascript")
    import importlib.util
    path = Path(__file__).resolve().parents[1] / "tools/build_mod_editor.py"
    spec = importlib.util.spec_from_file_location("build_mod_editor", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    assert tool.TARGET.read_text(encoding="utf-8") == tool.build(), "Run tools/build_mod_editor.py"
