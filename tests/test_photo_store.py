"""The picture route and the picture files follow the account, never the caller."""
import errno
import os
import socket
import sqlite3
import threading
import time

import pytest

from idoly_local import feature_routes, photo_store
from idoly_local.feature_context import Feature
from idoly_local.photo_store import MAX_IMAGE, MAX_THUMBNAIL, PictureFiles, PictureFolder, check_jpeg

from feature_kit import Kit
from photo_kit import JPEG, jpeg, pictures, server


def account(snapshot):
    snapshot.user.nextPhotoImageIds.extend(("next-1", "next-2"))
    snapshot.photos.add(photoId="p1", assetId="mine", imageType=2)
    snapshot.photos.add(photoId="p2", assetId="generated", imageType=3)
    snapshot.photos.add(photoId="p3", assetId="stock", imageType=1)


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path / "server", edit=account)


@pytest.fixture
def files(kit):
    return pictures(kit)


def stored(files):
    return {path.relative_to(files.folder.base).as_posix(): path.read_bytes()
            for path in files.folder.base.rglob("*") if path.is_file()}


# The route agreed with the game client.

def test_the_address_is_the_one_that_the_client_accepts():
    assert photo_store.picture_urls("a~B_1.c-2") == (
        "http://127.0.0.1:8080/client/photo-images/a~B_1.c-2", "http://127.0.0.1:8080/client/photo-images/a~B_1.c-2_t")
    for name in ("", "a/b", "a%20", "x" * 127, "사진", "a\n"):
        assert photo_store.picture_urls(name) is None


def test_the_client_asks_once_and_is_remembered_for_a_restart_of_the_server_alone(kit, files, tmp_path):
    log = []
    files = pictures(kit, log=log.append)
    assert not files.asked and not files.ready
    with server(files, tmp_path) as send:
        for path in ("/", "?a=1", "x", "/../photo-images"):
            assert send("GET", path)[0] == 404
        assert send("HEAD")[0] == 404 and not files.ready
        status, body, headers = send("GET")
        assert status == 200 and headers["Content-Type"].startswith("application/json")
        assert body == b'{"schema":1,"max_image_bytes":8388608,"max_thumbnail_bytes":1048576}'
        assert send("GET")[0] == 200
    assert files.asked and files.ready and len(log) == 1
    later = pictures(kit)
    assert later.ready and not later.asked, "The tutorials wait until the running client has asked"


def test_the_answer_of_an_upload_depends_on_the_account(files, tmp_path):
    with server(files, tmp_path) as send:
        for name in ("next-1", "next-1_t"):
            status, body, _ = send("POST", "/" + name, jpeg(), JPEG)
            assert status == 200 and body
        assert send("POST", "/next-1", jpeg(fill=b"b"), JPEG)[0] == 200, "A later upload replaces the first"
        assert files.folder.read("next-1") == jpeg(fill=b"b")
        for name in ("next-3", "p1", "generated", "stock", "next-1_t_t", "NEXT-1"):
            status, body, _ = send("POST", "/" + name, jpeg(), JPEG)
            assert status == 404 and body, name
        assert send("POST", "/mine", jpeg(), JPEG)[0] == 409, "The picture of an imported photo is not here"
        assert send("GET", "/next-1")[0] == 404, "The game must not cache a picture that may still change"
    assert files.ready, "Only a client with the photo hooks uploads"


def test_a_used_picture_is_served_and_never_changes(kit, files, tmp_path):
    upload_pair = {"next-1": jpeg(), "next-1_t": jpeg(8, 8)}
    for name, raw in upload_pair.items():
        assert files.receive(name, raw)[0] == 200

    def use(tx):
        del tx.snapshot.user.nextPhotoImageIds[0]
        tx.snapshot.photos.add(photoId="new", assetId="next-1", imageType=2)

    kit.mutate(use)
    with server(files, tmp_path) as send:
        assert send("GET", "/next-1")[1] == jpeg(), "Also before the file has moved"
        files.finish(["next-1"])
        assert not files.folder.waiting()
        for name, raw in upload_pair.items():
            status, body, headers = send("GET", "/" + name)
            assert (status, body, headers["Content-Type"]) == (200, raw, "image/jpeg")
            assert send("POST", "/" + name, raw, JPEG)[0] == 200, "A repeated upload after a lost reply"
            assert send("POST", "/" + name, jpeg(fill=b"x"), JPEG)[0] == 409
        status, body, headers = send("GET", "/next-1", headers={"Range": "bytes=2-5"})
        assert (status, body) == (206, jpeg()[2:6])
        assert send("GET", "/next-1", headers={"Range": "bytes=9999-"})[0] == 416
        for name in ("mine", "generated", "p1", "next-1%5ft", "..%2fslot", "next-1.jpg"):
            assert send("GET", "/" + name)[0] == 404, name


def test_broken_uploads_have_their_own_answers_and_store_nothing(files, tmp_path):
    before = stored(files)
    with server(files, tmp_path) as send:
        for body in (b"", b"\xff\xd8", jpeg()[:-2], b"GIF89a" + jpeg(), jpeg().replace(b"\xff\xc0", b"\xff\xc4"),
                     jpeg(0, 5), jpeg(5, 9000), b"\xff\xd8\xff\xd9"):
            status, reply, _ = send("POST", "/next-1", body, JPEG)
            assert status == 400 and reply, body[:8]
        assert send("POST", "/next-1", None, JPEG)[0] == 411
        assert send("POST", "/next-1", jpeg(), {**JPEG, "Content-Length": "x"})[0] == 411
        assert send("POST", "/next-1", None, {**JPEG, "Transfer-Encoding": "chunked"})[0] == 411
        assert send("POST", "/next-1", jpeg(), {**JPEG, "Transfer-Encoding": "chunked"})[0] == 411
        assert send("POST", "/next-1", None, {**JPEG, "Content-Length": str(MAX_IMAGE + 1)})[0] == 413
        assert send("POST", "/next-1_t", None, {**JPEG, "Content-Length": str(MAX_THUMBNAIL + 1)})[0] == 413
        for kind in (None, "image/png", "application/octet-stream"):
            assert send("POST", "/next-1", jpeg(), {"Content-Type": kind})[0] == 415
        assert send("POST", "", jpeg(), JPEG)[0] == 404
    assert stored(files) == before == {}


def test_an_upload_that_stops_early_is_a_broken_body(files, tmp_path, monkeypatch):
    with server(files, tmp_path) as send:
        started = time.monotonic()
        status, _body, _ = send("POST", "/next-1", jpeg(), {**JPEG, "Content-Length": str(len(jpeg()) + 5)})
        assert status == 400 and time.monotonic() - started < 5
        with socket.create_connection(send.address, timeout=5) as connection:
            head = f"POST {photo_store.ROUTE}/next-1 HTTP/1.0\r\nContent-Type: image/jpeg\r\nContent-Length: 999\r\n\r\n"
            connection.sendall(head.encode() + jpeg())  # A complete picture, but not the announced one.
            connection.shutdown(socket.SHUT_WR)
            assert b" 400 " in connection.recv(200)
    assert not files.folder.waiting()


def test_a_picture_of_the_largest_size_passes(files, tmp_path):
    raw = jpeg()[:-2] + b"\x00" * (MAX_IMAGE - len(jpeg())) + b"\xff\xd9"
    assert len(raw) == MAX_IMAGE
    with server(files, tmp_path) as send:
        assert send("POST", "/next-1", raw, JPEG)[0] == 200


def test_a_remote_address_is_refused(files, tmp_path, monkeypatch):
    import ipaddress
    real = ipaddress.ip_address
    monkeypatch.setattr("idoly_local.assets.ipaddress.ip_address", lambda _value: real("192.0.2.7"))
    with server(files, tmp_path) as send:
        assert send("GET")[0] == 403 and send("POST", "/next-1", jpeg(), JPEG)[0] == 403
        assert send("GET", "/mine")[0] == 403
    assert not files.ready and not files.folder.waiting()


def test_without_picture_files_the_route_does_not_exist(tmp_path):
    with server(None, tmp_path) as send:
        assert send("GET")[0] == 404 and send("POST", "/next-1", jpeg(), JPEG)[0] == 404


@pytest.mark.parametrize("number,status", ((errno.ENOSPC, 507), (errno.EIO, 500)))
def test_a_storage_failure_is_a_failed_upload(files, monkeypatch, number, status):
    def fail(_name, _raw):
        raise OSError(number, "storage")
    monkeypatch.setattr(files.folder, "put", fail)
    code, answer = files.receive("next-1", jpeg())
    assert code == status and answer["error"].startswith("photo_storage_")


def test_the_padding_of_a_picture_and_restart_markers_are_accepted():
    check_jpeg(jpeg() + b"\0\0")
    check_jpeg(jpeg().replace(b"\xff\xc0", b"\xff\xff\xc2"))


# What the account says.

def test_the_wire_reader_agrees_with_protobuf(kit, files):
    def edit(tx):
        tx.snapshot.user.nextPhotoImageIds.append("mine")  # Reserved and used at once: used wins.
        for number in range(30):
            photo = tx.snapshot.photos.add(photoId=str(number), assetId=f"asset-{number}", imageType=number % 4,
                                           shootingTime=1 << 40, name="사진")
            photo.abilities.add(photoAbilityId="pab", effectValue=-1, grade=3)
        for number in range(4):  # Every second one has a preview; an id of a photo stays the photo's.
            tx.snapshot.showcases.add(number=number, name="ケース", thumbnailAssetId=f"case-{number}" if number % 2 else "")
        tx.snapshot.showcases.add(number=9, thumbnailAssetId="mine")

    kit.mutate(edit)
    snapshot = kit.snapshot()
    used = {row.assetId for row in snapshot.photos if row.imageType == 2}
    assert len(used) > 5
    cases = {"case-1", "case-3"}
    assert files._account() == (set(snapshot.user.nextPhotoImageIds) - used - cases, used, cases)
    seen = files._seen
    assert files._account() == seen[1:] and files._seen is seen, "The same account is read once"
    same = photo_store.album(snapshot, lambda name: None)
    assert (same.photos, same.kept, same.cases) == (used, set(), cases)
    assert photo_store.stored_names(kit.schema, snapshot.SerializeToString(), lambda name: None) == same.names


@pytest.mark.parametrize("raw", (b"\x0a", b"\x0a\x05abc", b"\x0b", b"\x80" * 11, b"\x0d\x00"))
def test_a_malformed_account_accepts_no_upload(kit, files, raw):
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, lambda _old: raw)
    assert files.receive("next-1", jpeg())[0] == 503
    assert files.picture("next-1") is None and not files.folder.waiting()


def test_another_schema_or_a_missing_account_accepts_no_upload(kit, files):
    kit.state.save_snapshot("player", kit.state.snapshot("player")[0], "0" * 64)
    assert files.receive("next-1", jpeg())[0] == 503
    lonely = PictureFiles(kit.master.parent, kit.state, kit.schema, "nobody")
    assert lonely.receive("next-1", jpeg())[0] == 503


def test_an_account_that_cannot_be_read_still_gives_an_answer(kit, files, tmp_path, monkeypatch):
    """A full disk is enough: the upload fails, and the client learns it instead of losing the connection."""
    assert files.receive("next-1", jpeg())[0] == 200
    before, log = stored(files), []

    def unreadable(_profile):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(kit.state, "snapshot", unreadable)
    with server(files, tmp_path) as send:
        status, body, _ = send("POST", "/next-2", jpeg(), JPEG)
        assert (status, body) == (503, b'{"error":"photo_account_unavailable"}')
        assert send("GET", "/next-1")[0] == 404
    assert pictures(kit, log=log.append) and log, "The next start leaves the uploads alone"
    assert stored(files) == before


def test_accounts_and_modes_do_not_share_pictures(kit, files):
    assert files.receive("next-1", jpeg())[0] == 200
    root = kit.master.parent
    assert PictureFolder(root, False, "player").find("next-1")
    assert not PictureFolder(root, True, "player").find("next-1")
    assert not PictureFolder(root, False, "other").find("next-1")
    assert PictureFolder(root, False, "../a/사용자").path.parent == PictureFolder(root, False, "b").path.parent


# The files.

def test_a_start_finishes_moves_and_drops_what_nothing_can_want(kit, files):
    folder = files.folder
    for name in ("next-1", "next-2", "mine", "gone"):
        for part in photo_store.names(name):
            folder.put(part, jpeg(fill=b"%d" % len(part)))
    (folder.incoming / "abc.tmp").write_bytes(b"half")
    old = time.time() - 25 * 60 * 60
    for part in photo_store.names("next-2"):
        os.utime(folder.incoming / (part + ".jpg"), (old, old))
    pictures(kit)
    assert sorted(name for name, _path in folder.waiting()) == ["next-1", "next-1_t"]
    assert folder.saved("mine") and folder.saved("mine_t") and not folder.find("gone")


def test_a_final_picture_wins_over_an_upload_of_the_same_name(files):
    folder = files.folder
    folder.put("mine", jpeg())
    folder.finish(["mine"])
    folder.put("mine", jpeg(fill=b"z"))
    folder.finish(["mine"])
    assert folder.read("mine") == jpeg() and not folder.waiting()
    # An older state of the account was restored: the id is reserved again, but its picture is cached.
    (folder.path / "next-1.jpg").write_bytes(jpeg())
    assert files.receive("next-1", jpeg(fill=b"z"))[0] == 409


def test_links_in_the_picture_storage_are_not_followed(files, tmp_path):
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(jpeg())
    files.folder.put("next-1", jpeg())
    (files.folder.path / "mine.jpg").symlink_to(outside)
    assert files.picture("mine") is None and files.folder.read("mine") is None
    link = PictureFolder(tmp_path / "linked", False, "player")
    link.base.parent.mkdir()
    link.base.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        link.put("next-1", jpeg())


def test_the_preview_of_a_goods_case_is_replaced_by_every_save(kit, files, tmp_path):
    """The first save uses a reserved id. Later ones upload under the same id, partly without any request after it."""
    assert files.receive("next-1", jpeg())[0] == 200

    def save(tx):
        del tx.snapshot.user.nextPhotoImageIds[0]
        tx.snapshot.showcases.add(number=1, thumbnailAssetId="next-1")
    kit.mutate(save)
    assert pictures(kit).folder.saved("next-1"), "The next start makes up for an interrupted move"
    with server(files, tmp_path) as send:
        for fill in (b"b", b"c", b"c"):
            assert send("POST", "/next-1", jpeg(fill=fill), JPEG)[0] == 200
            assert send("GET", "/next-1")[1] == jpeg(fill=fill)
    assert not files.folder.waiting()
    # An upload that waited since before the replacement must not come back.
    files.folder.put("next-1", jpeg(fill=b"old"))
    assert files.receive("next-1", jpeg(fill=b"new"))[0] == 200 and not files.folder.waiting()


def test_an_upload_that_was_left_behind_never_replaces_the_preview_of_a_goods_case(kit, files):
    """An import can end before its commit, and its pictures belong to an account that never came."""
    kit.mutate(lambda tx: tx.snapshot.showcases.add(number=1, thumbnailAssetId="case"))
    files.folder.replace("case", jpeg())
    files.folder.put("case", jpeg(fill=b"left"))
    folder = pictures(kit).folder
    assert folder.read("case") == jpeg() and not folder.waiting()


def check_keeper(document):
    if set(document) != {"ids"}:
        raise ValueError("unknown keeper")


class Keeper(Feature):
    """Holds photos in its document, as image training does with the material."""

    documents = {"keeper": check_keeper}
    pictures = {"keeper": lambda document: document["ids"]}


def test_a_photo_that_a_document_keeps_still_owns_its_picture(kit, files, monkeypatch):
    monkeypatch.setattr(feature_routes, "FEATURES", (*feature_routes.FEATURES, Keeper))
    files.folder.put("mine", jpeg())

    def hold(tx):
        tx.delete("photos", next(row for row in tx.snapshot.photos if row.assetId == "mine"))
        tx.store("keeper", {"ids": ["mine"]})
    kit.mutate(hold, path="/api.Photo/Delete")
    assert files._account()[1] == {"mine"}
    assert pictures(kit).folder.saved("mine"), "An interrupted move is finished, not cleaned away"
    assert files.receive("mine", jpeg(fill=b"x"))[0] == 409
    owned = photo_store.album(kit.snapshot(), kit.context.document)
    assert (owned.photos, owned.kept, owned.names) == (set(), {"mine"}, {"mine", "mine_t"})
    kit.mutate(lambda tx: tx.store("keeper", {"other": 1}))  # Written by a newer version.
    assert photo_store.album(kit.snapshot(), kit.context.document).kept == set()


def test_a_slot_identity_stays_until_it_is_renewed(files):
    first = files.folder.slot()
    assert files.folder.slot() == first
    assert files.folder.renew() != first and files.folder.slot() != first
    (files.folder.path / "slot").write_bytes(b"broken")
    assert len(files.folder.slot()) == 32


def test_a_storage_that_cannot_be_read_does_not_stop_the_server(kit, tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(PictureFolder, "waiting", lambda _self: (_ for _ in ()).throw(OSError("no")))
    assert pictures(kit, log=log.append) and log


def test_an_upload_waits_for_a_running_create(files):
    """A picture must not change between the check of its files and the new photo."""
    results = []
    with files.lock:
        thread = threading.Thread(target=lambda: results.append(files.receive("next-1", jpeg())))
        thread.start()
        thread.join(0.2)
        assert thread.is_alive() and not files.folder.waiting()
    thread.join(5)
    assert results[0][0] == 200


def test_the_account_is_untouched_by_uploads(kit, files):
    before = kit.dump()
    assert [files.receive(name, jpeg())[0] for name in ("next-1", "next-1_t", "zzz")] == [200, 200, 404]
    assert kit.dump() == before
