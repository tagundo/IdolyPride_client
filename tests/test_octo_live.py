"""Rows of the resource list that change while the server and the game run."""
import hashlib
import json

import pytest

from idoly_local.mods import ModLayer, ModStore
from idoly_local.octo_live import LiveManifest
from idoly_local.octo_manifest import _UPSTREAM_FORMAT, Database, OctoManifest, OctoRequestError
from idoly_local.resource_translation_runtime import advance_revision, select_resource_translation
from tests.test_mods import BODY, HAIR, RAW

LIST = "/v2/pub/a/212/v/205051/list/%d"
HEADERS = {"X-Octo-Key": "key", "Accept": "application/x-protobuf,x-octo-app/212"}


def aes(encrypt, key, iv, data):
    return data  # The envelope is tested with the list itself.


def catalog(*names, revision=7):
    database = Database(revision=revision, urlFormat=_UPSTREAM_FORMAT, tagname=["first", "두 번째"])
    for index, name in enumerate(names, 1):
        rows = database.resourceList if name == "adv" else database.assetBundleList
        rows.add(id=index, name=name, size=100 + index, crc=5, state=1, md5="%032x" % index, objectName="obj%03d" % index,
                 generation=1000 + index, uploadVersionId=9, tagid=[1], dependencie=[2] if index == 1 else [])
    return database.SerializeToString(deterministic=True)


class Game:
    """What the game does with an answer: a list of another revision goes over the rows it has, by name."""

    def __init__(self):
        self.revision, self.rows, self.tags = 0, {}, []

    def update(self, manifest):
        answer = manifest.manifest_response(LIST % self.revision, HEADERS)
        body = answer[16:]
        database = Database.FromString(body[:-body[-1]])
        if database.revision != self.revision:
            self.tags = list(database.tagname)
            for row in (*database.assetBundleList, *database.resourceList):
                assert row.name not in self.rows or row.state == 2
                self.rows[row.name] = row
            self.revision = database.revision
        return len(database.assetBundleList)

    def file(self, name):
        row = self.rows[name]
        return row.uploadVersionId, row.objectName, row.generation, row.size, row.md5


def start(root, original=None):
    original = original or catalog(BODY, HAIR, "env_live", BODY + "2", "adv")
    store = ModStore(root)
    layer = ModLayer(store, "android")
    raw, _, older = select_resource_translation(original, root, root, language="ja", platform="android", change=layer.apply)
    base = OctoManifest(raw, aes_key=bytes(32), client_key="key", base_url="http://127.0.0.1:8080", aes_cbc=aes, allow_previous_revisions=older)
    return store, layer, LiveManifest(base, lambda revision: advance_revision(root / "client-resource-revision-android.json", revision))


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    monkeypatch.setattr("idoly_local.octo_live._crypt", lambda call, encrypt, key, iv, data: data)
    monkeypatch.setattr("idoly_local.octo_manifest._crypt", lambda call, encrypt, key, iv, data: data)


def test_a_running_game_gets_only_the_changed_row_and_the_original_back(tmp_path):
    store, layer, manifest = start(tmp_path)
    game = Game()
    assert game.update(manifest) == 4 and not manifest.changed and manifest.delivered == game.revision == 7
    before = {name: game.file(name) for name in game.rows}
    mod = store.add("pink", "android", [(BODY, RAW)], now=1)
    assert layer.refresh(manifest) and manifest.changed and manifest.delivered != manifest.revision
    assert game.update(manifest) == 1 and manifest.delivered == manifest.revision == game.revision == 8
    assert game.rows[BODY].md5 == mod["objects"][0]["md5"] and list(game.rows[BODY].dependencie) == [2]
    assert game.tags == ["first", "두 번째"]  # The game takes the table of tags from every answer.
    assert {name for name in before if game.file(name) != before[name]} == {BODY}
    row = game.rows[BODY]
    record = manifest.lookup_object(f"/octo/{row.uploadVersionId}/assetbundle/{row.objectName}/{row.generation}")
    with layer.open_source(record) as stream:
        assert hashlib.md5(stream.read(), usedforsecurity=False).hexdigest() == row.md5
    # A download that began before the change goes on, and nothing new is sent without a change.
    assert manifest.lookup_object("/octo/9/assetbundle/obj001/1001").size == 101
    assert not layer.refresh(manifest) and game.update(manifest) == 0
    store.enable(mod["id"], False)
    assert layer.refresh(manifest) and layer.active == [] and game.update(manifest) == 1
    assert {name: game.file(name) for name in game.rows} == before and game.revision == 9


def test_changes_that_a_game_has_missed_come_together_and_an_empty_one_gets_the_whole_list(tmp_path):
    store, layer, manifest = start(tmp_path)
    late, fresh = Game(), Game()
    late.update(manifest)
    body = store.add("body", "android", [(BODY, RAW)], now=1)
    layer.refresh(manifest)
    hair = store.add("hair", "android", [(HAIR, RAW + b"1"), ("mdl_chr_unknown_body", RAW)], now=2)
    layer.refresh(manifest)
    assert layer.active == [HAIR, BODY] and layer.skipped == ["mdl_chr_unknown_body"]
    assert late.update(manifest) == 2 and fresh.update(manifest) == 4
    assert late.revision == fresh.revision == 9 and fresh.tags == late.tags
    assert {name: late.file(name) for name in late.rows} == {name: fresh.file(name) for name in fresh.rows}
    assert fresh.rows[BODY].md5 == body["objects"][0]["md5"] and fresh.rows[HAIR].md5 == hair["objects"][0]["md5"]
    # A newer mod of the same file wins, and the older one comes back with it off.
    newer = store.add("newer", "android", [(BODY, RAW + b"2")], now=3)
    layer.refresh(manifest); late.update(manifest)
    assert late.rows[BODY].md5 == newer["objects"][0]["md5"]
    store.remove(newer["id"])
    layer.refresh(manifest); late.update(manifest)
    assert late.rows[BODY].md5 == body["objects"][0]["md5"]
    with pytest.raises(OctoRequestError):
        manifest.manifest_response(LIST % 99, HEADERS)
    with pytest.raises(OctoRequestError):
        manifest.manifest_response(LIST % late.revision, {**HEADERS, "X-Octo-Key": "other"})
    assert manifest.delivered == late.revision


def test_a_mod_of_the_start_can_be_turned_off_and_the_next_start_goes_on_from_there(tmp_path):
    store, game = ModStore(tmp_path), Game()
    mod = store.add("body", "android", [(BODY, RAW)], now=1)
    store, layer, manifest = start(tmp_path)
    game.update(manifest)
    assert game.rows[BODY].md5 == mod["objects"][0]["md5"]
    store.remove(mod["id"])
    assert layer.refresh(manifest) and game.update(manifest) == 1
    assert game.file(BODY) == (9, "obj001", 1001, 101, "%032x" % 1) and game.rows[BODY].crc == 5
    key = next(iter(layer._files))
    with layer.open_source(layer._files[key][0]) as stream:  # The deleted copy stays for the game of this run.
        assert stream.read()
    first = game.revision
    _, _, manifest = start(tmp_path)
    assert manifest.revision > first and game.update(manifest) == 4 and game.file(BODY)[4] == "%032x" % 1
    later = Game(); later.update(manifest)
    assert {name: game.file(name) for name in game.rows} == {name: later.file(name) for name in later.rows}


def test_a_change_that_cannot_be_written_down_waits(tmp_path):
    store, layer, manifest = start(tmp_path)
    store.add("body", "android", [(BODY, RAW)], now=1)
    manifest._advance = lambda revision: (_ for _ in ()).throw(OSError("full"))
    with pytest.raises(OSError):
        layer.refresh(manifest)
    assert not manifest.changed and layer.rows == [] and layer.active == []
    manifest._advance = lambda revision: revision + 1
    assert layer.refresh(manifest) and layer.active == [BODY]


def test_the_next_revision_is_newer_than_every_former_one(tmp_path):
    path = tmp_path / "state.json"
    assert advance_revision(path, 7) == 8 and advance_revision(path, 7) == 9 and advance_revision(path, 20) == 21
    assert json.loads(path.read_text())["revision"] == 21


def test_the_page_and_the_client_of_the_game_follow_a_change(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from idoly_local import mod_service
    clock = [1000.0]
    monkeypatch.setattr(mod_service.time, "monotonic", lambda: clock[0])
    service = mod_service.ModService(tmp_path, "android", tables={}.__getitem__)
    original = catalog(BODY, HAIR, "env_live", "adv")
    raw, _, older = select_resource_translation(original, tmp_path, tmp_path, language="ja", platform="android", change=service.layer.apply)
    base = OctoManifest(raw, aes_key=bytes(32), client_key="key", base_url="http://127.0.0.1:8080", aes_cbc=aes, allow_previous_revisions=older)
    manifest = LiveManifest(base, lambda revision: revision + 1)
    service.attach(SimpleNamespace(manifest=manifest, cache=SimpleNamespace(root=tmp_path)), "ko")
    state = lambda: (service.status()["live"], service.status()["restart"])
    assert state() == ("idle", False) and service.revision() == 0
    service.store.add("a", "android", [(BODY, RAW)], now=1)
    assert state() == ("idle", True)
    service.apply()
    assert state() == ("waiting", False) and service.revision() == 0  # The game starts and reads its list by itself.
    game = Game(); game.update(manifest)
    assert state() == ("done", False) and service.revision() == game.revision  # The client compares it with what the game holds.
    clock[0] += mod_service.AGAIN
    assert service.revision() == 0
    service.store.add("b", "android", [(BODY, RAW + b"b")], now=2); service.apply()
    assert state() == ("sent", False) and service.revision() == manifest.revision
    clock[0] += mod_service.PRESENT + 1
    assert state() == ("waiting", False)  # No game has asked lately.
    assert service.revision() == manifest.revision
    manifest.manifest_response(LIST % game.revision, HEADERS)  # The connection breaks: the game still has the list from before.
    assert state() == ("done", False) and service.revision() == manifest.revision != game.revision
    clock[0] += 12
    assert service.revision() == manifest.revision
    game.update(manifest)
    assert game.revision == manifest.revision
    clock[0] += mod_service.AGAIN
    assert state() == ("done", False) and service.revision() == 0
    # After a restart of the server alone, the game does not read its list again by itself.
    manifest.delivered = None
    service.store.add("c", "android", [(BODY, RAW + b"c")], now=3); service.apply()
    clock[0] += 100
    seen = []
    for _ in range(40):
        clock[0] += 2; seen.append(service.revision())
    assert seen[0] == 0 and seen[-1] == manifest.revision and seen.index(manifest.revision) == 31
    # A failure leaves the change to the next start.
    monkeypatch.setattr(manifest, "_advance", lambda revision: (_ for _ in ()).throw(OSError("full")))
    service.store.add("d", "android", [(BODY, RAW + b"d")], now=4); service.apply()
    assert service.status()["restart"]


def test_the_shared_files_know_the_changed_rows_and_no_others(tmp_path):
    from types import MappingProxyType
    from idoly_local.octo_cache import OctoCache
    from idoly_local.octo_manifest import OctoObject
    from idoly_local.shared_resource_store import SharedResourceError, SharedResourceStore
    mods, layer, manifest = start(tmp_path)
    cache = OctoCache(tmp_path / "cache", allow_download=False, local_source=layer.open_source)
    store = SharedResourceStore(manifest, cache)
    route = lambda row: f"/octo/{row.upload_version}/{row.kind}/{row.object_name}/{row.generation}"
    try:
        mods.add("pink", "android", [(BODY, RAW)], now=1)
        layer.refresh(manifest)
        (record,) = manifest.added.values()
        receipt = store.prepare(route(record), expected_size=record.size, expected_md5=record.md5)
        assert receipt.md5 == record.md5
        other = OctoObject(record.kind, record.upload_version, "NEW999", record.generation, record.size, record.md5, "untrusted")
        manifest.objects = MappingProxyType({**manifest.objects, other.identity: other})
        with pytest.raises(SharedResourceError) as refused:
            store.prepare(route(other))
        assert refused.value.code == "not_found"
    finally:
        store.close(); cache.close()
