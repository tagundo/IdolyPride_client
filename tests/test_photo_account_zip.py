"""Pictures travel with their account: ZIP, clone, import, restore point and size rule."""
import hashlib
import io
import json
import shutil
import zlib
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from idoly_local import account_manager as accounts, feature_routes, photo_create
from idoly_local.account_manager import AccountError, AccountManager
from idoly_local.photo_create import MAX_PHOTOS
from idoly_local.photo_store import PictureFiles, PictureFolder
from idoly_local.state import State

from feature_kit import Kit, schema
from photo_kit import jpeg
from test_photo_store import Keeper

PHOTOS = {"one": jpeg(fill=b"1"), "one_t": jpeg(8, 8, b"1"), "two": jpeg(fill=b"2"), "two_t": jpeg(8, 8, b"2")}
OLD_MANIFEST = {"kind", "schema", "mode", "profile", "schema_sha256", "account_bytes", "account_sha256", "revision",
                "created_at"}


def album(snapshot):
    snapshot.user.nextPhotoImageIds.append("next")
    for name, kind in (("one", 2), ("two", 2), ("official", 2), ("generated", 3)):
        snapshot.photos.add(photoId="photo-" + name, assetId=name, imageType=kind)


class Device:
    """One installation with the account manager and its files."""

    def __init__(self, root):
        root.mkdir(exist_ok=True)
        self.root, self.manager = root, AccountManager(root, schema=schema())

    def folder(self, profile, media=False):
        return PictureFolder(self.root, media, profile)

    def revision(self, profile, mode="normal"):
        return next(row["revision"] for row in self.manager.command("accounts_status", {})["status"]["accounts"]
                    if (row["mode"], row["profile"]) == (mode, profile))

    def run(self, action, profile="player", **payload):
        return self.manager.command("accounts_" + action, {"mode": "normal", "profile": profile, **payload})

    def export(self, profile="player"):
        return self.run("export", profile, expected_revision=self.revision(profile))["path"]

    def bring(self, path, profile, *, replace=False):
        source = self.root / "incoming.zip"
        shutil.copyfile(path, source)
        token = self.manager.command("accounts_preview", {"path": str(source)})["token"]
        expected = {"expected_revision": self.revision(profile)} if replace else {}
        return self.run("import", profile, token=token, replace=replace, **expected)

    def photos(self, profile):
        raw = State(self.root / "state.db").snapshot(profile)[0]
        return [row.assetId for row in schema().response_type("/api.User/Get").FromString(raw).photos]


@pytest.fixture
def device(tmp_path):
    Kit(tmp_path / "phone", edit=album)
    phone = Device(tmp_path / "phone")
    folder = phone.folder("player")
    for name, raw in PHOTOS.items():
        folder.put(name, raw)
    folder.finish(["one"])  # The other one waits, as after an interrupted move.
    folder.put("next", jpeg())
    return phone


def kept(folder):
    return {name: folder.read(name) for name in PHOTOS}


def test_a_zip_brings_every_picture_to_another_device(device, tmp_path):
    path = device.export()
    with ZipFile(path) as archive:
        members = {row.filename: row for row in archive.infolist()}
        assert set(members) == {"manifest.json", "account.json", "pictures.json",
                                *(f"pictures/{name}.jpg" for name in PHOTOS)}
        assert json.loads(archive.read("pictures.json")) == [
            [name, len(raw), hashlib.sha256(raw).hexdigest()] for name, raw in sorted(PHOTOS.items())]
        assert set(json.loads(archive.read("manifest.json"))) == OLD_MANIFEST | {"pictures_sha256"}
        assert all(members[f"pictures/{name}.jpg"].compress_type == ZIP_STORED for name in PHOTOS)
    other = Device(tmp_path / "tablet")
    result = other.bring(path, "moved")
    folder = other.folder("moved")
    assert result["restart_required"] and kept(folder) == PHOTOS and not folder.waiting()
    assert all(folder.saved(name) for name in PHOTOS)
    assert not folder.find("official") and not folder.find("next")
    assert other.photos("moved") == device.photos("player")
    assert ZipFile(other.export("moved")).read("account.json") != b""


def test_an_account_without_pictures_keeps_the_older_zip_format(tmp_path):
    Kit(tmp_path / "phone", edit=album)
    phone = Device(tmp_path / "phone")
    path = phone.export()
    with ZipFile(path) as archive:
        assert set(archive.namelist()) == {"manifest.json", "account.json"}
        assert set(json.loads(archive.read("manifest.json"))) == OLD_MANIFEST
    phone.bring(path, "again")
    assert phone.photos("again") == phone.photos("player")


def test_a_clone_has_its_own_files_and_another_slot(device):
    device.run("clone", "copy", source_profile="player", expected_revision=device.revision("player"))
    mine, theirs = device.folder("player"), device.folder("copy")
    assert kept(theirs) == kept(mine) == PHOTOS and theirs.path != mine.path and theirs.slot() != mine.slot()
    assert not theirs.find("next"), "An upload belongs to the account that sent it"
    theirs.saved("one").unlink()
    assert mine.read("one") == PHOTOS["one"]


def test_a_replaced_account_keeps_its_pictures_for_the_restore_point(device):
    folder = device.folder("player")
    path = device.export()
    Kit(device.root / "other-kit")  # A second account without photos.
    empty = Device(device.root / "other-kit").export()
    slot = folder.slot()
    point = device.bring(empty, "player", replace=True)["restore_point"]["id"]
    assert device.photos("player") == [] and folder.slot() != slot
    assert kept(folder) == PHOTOS
    slot = folder.slot()
    device.run("restore", id=point, expected_revision=device.revision("player"))
    assert device.photos("player") == ["one", "two", "official", "generated"] and kept(folder) == PHOTOS
    assert folder.slot() != slot, "Ids that were used after the restore point must not come back"
    device.bring(path, "player", replace=True)
    assert kept(folder) == PHOTOS


@pytest.mark.parametrize("failing", (False, True))
def test_pictures_that_still_wait_for_their_move_survive_a_replacement(device, monkeypatch, failing):
    """The app ended right after photo "two" was saved, and the account is replaced before the next start."""
    folder = device.folder("player")
    assert folder.saved("two") is None and folder.find("two")
    own = device.export()
    if failing:  # An import of the same account must not take the waiting files with it when it fails.
        def full(self, *_args, **_options):
            raise ValueError("account_state_rejected")
        with monkeypatch.context() as patched:
            patched.setattr(State, "replace_account", full)
            with pytest.raises(ValueError, match="^account_state_rejected$"):
                device.bring(own, "player", replace=True)
        assert kept(folder) == PHOTOS
    Kit(device.root / "other-kit")
    empty = Device(device.root / "other-kit").export()
    point = device.bring(empty, "player", replace=True)["restore_point"]["id"]
    assert all(folder.saved(name) for name in PHOTOS)
    state = State(device.root / "state.db")
    PictureFiles(device.root, state, schema(), "player")  # The server starts with the other account.
    device.run("restore", id=point, expected_revision=device.revision("player"))
    PictureFiles(device.root, state, schema(), "player")
    assert device.photos("player") == ["one", "two", "official", "generated"] and kept(folder) == PHOTOS


def test_a_different_picture_under_the_same_name_stops_the_import(device):
    path = device.export()
    folder = device.folder("player")
    folder.saved("one").write_bytes(jpeg(fill=b"other"))
    before = device.revision("player")
    with pytest.raises(AccountError, match="^account_picture_conflict$"):
        device.bring(path, "player", replace=True)
    assert device.revision("player") == before and folder.read("one") == jpeg(fill=b"other")
    folder.saved("one").write_bytes(b"\xff\xd8 half")  # Damaged on this device: the ZIP repairs it.
    device.bring(path, "player", replace=True)
    assert kept(folder) == PHOTOS


@pytest.fixture
def collector(tmp_path, monkeypatch):
    """An account with the preview of a goods case and with a photo that a feature document keeps."""
    monkeypatch.setattr(feature_routes, "FEATURES", (*feature_routes.FEATURES, Keeper))

    def edit(snapshot):
        snapshot.showcases.add(number=1, thumbnailAssetId="one")
    kit = Kit(tmp_path / "phone", edit=edit)
    kit.mutate(lambda tx: tx.store("keeper", {"ids": ["two"]}))
    phone = Device(tmp_path / "phone")
    for name, raw in PHOTOS.items():
        phone.folder("player").put(name, raw)
    PictureFiles(phone.root, kit.state, kit.schema, "player")  # The next start.
    return phone


def test_kept_photos_and_goods_cases_travel_with_the_account(collector, tmp_path):
    assert kept(collector.folder("player")) == PHOTOS and not collector.folder("player").waiting()
    Kit(tmp_path / "tablet")
    tablet = Device(tmp_path / "tablet")
    tablet.bring(collector.export(), "moved")
    assert kept(tablet.folder("moved")) == PHOTOS
    collector.run("clone", "copy", source_profile="player", expected_revision=collector.revision("player"))
    assert kept(collector.folder("copy")) == PHOTOS


def test_the_preview_of_a_goods_case_may_differ_when_the_account_is_imported_over_itself(collector, monkeypatch):
    path, folder, newer = collector.export(), collector.folder("player"), jpeg(fill=b"newer")
    folder.replace("one", newer)

    def full(self, *_args, **_options):
        raise ValueError("account_state_rejected")
    with monkeypatch.context() as patched:
        patched.setattr(State, "replace_account", full)
        with pytest.raises(ValueError, match="^account_state_rejected$"):
            collector.bring(path, "player", replace=True)
    assert folder.read("one") == newer and not folder.waiting()
    collector.bring(path, "player", replace=True)
    assert kept(folder) == PHOTOS and not folder.waiting()
    folder.saved("two").write_bytes(newer)  # The picture of a kept photo is as final as any other.
    with pytest.raises(AccountError, match="^account_picture_conflict$"):
        collector.bring(path, "player", replace=True)


def test_an_import_that_dies_before_its_commit_leaves_the_preview_of_the_account_that_stays(collector, monkeypatch):
    path, folder, newer = collector.export(), collector.folder("player"), jpeg(fill=b"newer")
    folder.replace("one", newer)

    def die(self, *_args, **_options):
        raise ValueError("died")

    def dying():
        with monkeypatch.context() as patched:
            patched.setattr(State, "replace_account", die)
            patched.setattr(PictureFolder, "discard", lambda _self, _uploads: None)  # A dead app tidies nothing up.
            with pytest.raises(ValueError, match="^died$"):
                collector.bring(path, "player", replace=True)
        assert [name for name, _path in folder.waiting()] == ["one"] and folder.saved("one").read_bytes() == newer
    dying()
    PictureFiles(collector.root, State(collector.root / "state.db"), schema(), "player")  # The next start.
    assert folder.read("one") == newer and not folder.waiting()
    dying()
    dying()  # The next import begins with what the last one left.
    collector.bring(path, "player", replace=True)
    assert kept(folder) == PHOTOS and not folder.waiting()


def test_a_failed_import_leaves_no_pictures_and_can_be_tried_again(device, tmp_path, monkeypatch):
    path = device.export()
    other = Device(tmp_path / "tablet")
    source = other.root / "in.zip"
    shutil.copyfile(path, source)
    token = other.manager.command("accounts_preview", {"path": str(source)})["token"]

    def full(self, *_args, **_options):
        raise ValueError("account_state_rejected")
    with monkeypatch.context() as patched:
        patched.setattr(State, "replace_account", full)
        with pytest.raises(ValueError):
            other.run("import", "moved", token=token, replace=False)
    folder = other.folder("moved")
    assert not folder.waiting() and not any(folder.find(name) for name in PHOTOS)
    put, written = PictureFolder.put, []

    def limited(self, name, raw):
        if len(written) == 2:
            raise OSError(28, "No space left on device")
        written.append(name)
        put(self, name, raw)
    with monkeypatch.context() as patched:
        patched.setattr(PictureFolder, "put", limited)
        with pytest.raises(OSError):
            other.run("import", "moved", token=token, replace=False)
    assert written and not folder.waiting()
    other.run("import", "moved", token=token, replace=False)
    assert kept(folder) == PHOTOS


def test_damaged_pictures_are_left_out_of_a_zip(device):
    folder = device.folder("player")
    folder.saved("one").write_bytes(b"broken")
    folder.saved("one_t").unlink()
    with ZipFile(device.export()) as archive:
        assert {name for name in archive.namelist() if name.startswith("pictures/")} == {
            "pictures/two.jpg", "pictures/two_t.jpg"}


def test_too_many_picture_bytes_are_refused_clearly_and_leave_no_file(device, monkeypatch):
    total = sum(map(len, PHOTOS.values()))
    monkeypatch.setattr(accounts, "MAX_PICTURES", total)
    assert device.export()
    monkeypatch.setattr(accounts, "MAX_PICTURES", total - 1)
    exports = device.root / "account-management/exports"
    before = sorted(exports.iterdir())
    with pytest.raises(AccountError, match="^account_pictures_too_large$"):
        device.export()
    assert sorted(exports.iterdir()) == before


def test_the_size_rules_fit_into_one_zip_and_the_apps_agree():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    # The account JSON may have more, but it is compressed and its data are bounded by 64 MiB.
    assert accounts.MAX_PICTURES + accounts.MAX_ACCOUNT_JSON < accounts.MAX_ARCHIVE
    assert accounts._PICTURES_KEPT == 2 * (MAX_PHOTOS + 10), "A full album and the goods cases must fit into the list of a ZIP"
    assert photo_create.MAX_PICTURES == accounts.MAX_PICTURES, "Shooting stops at the size that a ZIP can hold"
    value = str(accounts.MAX_ARCHIVE // 1024 // 1024)
    java = root / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/AccountTransfers.java"
    assert f"MAX_ARCHIVE_BYTES = {value}L * 1024 * 1024;" in java.read_text()
    assert f"<= {value} * 1024 * 1024):" in (root / "android-server/app/src/main/python/android_server_runtime.py").read_text()
    assert f"_ACCOUNT_ARCHIVE_LIMIT = {value} * 1024 * 1024" in (root / "macos-server/engine.py").read_text()
    assert f"accountImport ? {value}ULL * 1024ULL * 1024ULL" in (root / "ios-unified/native/IdolySettings.m").read_text()
    for folder, size in (("values", "1GiB"), ("values-ko", "1GiB"), ("values-ja", "1GiB"), ("values-en", "1 GiB")):
        texts = (root / "android-server/app/src/main/res" / folder / "strings.xml").read_text(encoding="utf-8")
        assert value == "1024" and size in next(line for line in texts.splitlines() if '"accounts_too_large"' in line)


def rebuilt(path, target, change, *, compression=ZIP_STORED, seal=True):
    """Write the ZIP again after ``change(members)``; ``seal`` renews the hash of the picture list."""
    with ZipFile(path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    change(members)
    if seal and "pictures.json" in members:
        manifest = json.loads(members["manifest.json"])
        manifest["pictures_sha256"] = hashlib.sha256(members["pictures.json"]).hexdigest()
        members["manifest.json"] = json.dumps(manifest).encode()
    with ZipFile(target, "w") as archive:
        for name, raw in members.items():
            archive.writestr(name, raw, compress_type=compression if name.startswith("pictures/") else ZIP_DEFLATED)
    return target


def listed(change):
    def edit(members):
        rows = json.loads(members["pictures.json"])
        change(rows, members)
        members["pictures.json"] = json.dumps(rows, separators=(",", ":")).encode()
    return edit


def rename(rows, members, name="foreign"):
    members[f"pictures/{name}.jpg"] = members.pop("pictures/one.jpg")
    rows[0][0] = name
    rows.sort()


def swap(rows, members):
    members["pictures/one.jpg"] = raw = b"not a jpeg"
    rows[0][1:] = len(raw), hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("change,options", (
    (lambda members: members.update({"pictures/one.jpg": jpeg(fill=b"9")}), {}),
    (lambda members: members.pop("pictures/one.jpg"), {}),
    (lambda members: members.pop("pictures.json"), {}),
    (lambda members: members.update({"pictures/extra.jpg": jpeg()}), {}),
    (lambda members: members.update({"notes.txt": b"x"}), {}),
    (listed(lambda rows, _members: rows.pop()), {}),
    (listed(lambda rows, _members: rows.clear()), {}),
    (listed(lambda rows, _members: rows.reverse()), {}),
    (listed(lambda rows, _members: rows.append(rows[-1])), {}),
    (listed(lambda rows, _members: rows[0].__setitem__(1, rows[0][1] + 1)), {}),
    (listed(lambda rows, _members: rows[0].__setitem__(1, True)), {}),
    (listed(lambda rows, _members: rows[0].append(1)), {}),
    (listed(rename), {}), (listed(lambda rows, members: rename(rows, members, "generated")), {}),
    (listed(lambda rows, members: rename(rows, members, "../../escape")), {}), (listed(swap), {}),
    (lambda members: None, {"compression": ZIP_DEFLATED}),
    (lambda members: members.update({"pictures.json": members["pictures.json"] + b" "}), {"seal": False})))
def test_a_changed_zip_is_refused_before_anything_is_written(device, tmp_path, change, options):
    path = rebuilt(device.export(), tmp_path / "changed.zip", change, **options)
    other = Device(tmp_path / "tablet")
    with pytest.raises(AccountError):
        other.bring(path, "moved")
    assert not (other.root / "photo-images").exists() and not (tmp_path / "escape.jpg").exists()
    assert not list((other.root / "account-management/imports").glob("*.zip"))


def test_damaged_deflate_data_is_a_damaged_zip(device, tmp_path):
    """Some damage makes zlib itself fail. The owner must still learn that the ZIP is damaged."""
    raw = bytearray(open(device.export(), "rb").read())
    with ZipFile(io.BytesIO(raw)) as archive:
        member = archive.getinfo("account.json")
        assert member.compress_type == ZIP_DEFLATED
    start = member.header_offset + 30 + len(member.filename)
    raw[start] |= 0b110  # The reserved block type.
    with pytest.raises(zlib.error):
        ZipFile(io.BytesIO(raw)).read("account.json")
    damaged = tmp_path / "damaged.zip"
    damaged.write_bytes(raw)
    other = Device(tmp_path / "tablet")
    with pytest.raises(AccountError, match="^account_archive_invalid$"):
        other.bring(damaged, "moved")
    assert not list((other.root / "account-management/imports").glob("*.zip"))


def test_an_older_zip_with_unknown_members_is_refused(tmp_path):
    Kit(tmp_path / "phone")
    phone = Device(tmp_path / "phone")
    path = rebuilt(phone.export(), tmp_path / "more.zip", lambda members: members.update({"a": b"1", "b": b"2"}))
    with pytest.raises(AccountError, match="^account_archive_kind_invalid$"):
        phone.bring(path, "again")


def test_an_import_applies_the_same_size_rule(device, tmp_path, monkeypatch):
    path = device.export()
    monkeypatch.setattr(accounts, "MAX_PICTURES", sum(map(len, PHOTOS.values())) - 1)
    with pytest.raises(AccountError, match="^account_archive_pictures_invalid$"):
        Device(tmp_path / "tablet").bring(path, "moved")


def test_an_unchanged_copy_of_the_zip_is_accepted(device, tmp_path):
    path = rebuilt(device.export(), tmp_path / "same.zip", lambda members: None)
    other = Device(tmp_path / "tablet")
    other.bring(path, "moved")
    assert kept(other.folder("moved")) == PHOTOS


def test_temporary_copies_also_have_a_limit_in_bytes(device, monkeypatch):
    first = device.export()
    size = __import__("os").path.getsize(first)
    monkeypatch.setattr(accounts, "MAX_ARCHIVE", 2 * size + size // 2)
    paths = [first] + [device.export() for _ in range(3)]
    left = sorted(path.name for path in (device.root / "account-management/exports").iterdir())
    # The two newest older copies fit, and the new one comes on top.
    assert left == sorted(path.rsplit("/", 1)[1] for path in paths[-3:])


def test_the_media_account_has_its_own_pictures(tmp_path):
    kit = Kit(tmp_path / "phone", edit=album, media_mode=True)
    root = tmp_path / "phone"
    shutil.copyfile(kit.state.path, root / "media-state.db")
    device = Device(root)
    device.folder("player", media=True).put("one", PHOTOS["one"])
    result = device.manager.command("accounts_export", {"mode": "media", "profile": "player",
                                                        "expected_revision": device.revision("player", "media")})
    with ZipFile(result["path"]) as archive:
        assert "pictures/one.jpg" in archive.namelist()
    with ZipFile(device.export()) as archive:
        assert "pictures.json" not in archive.namelist()
