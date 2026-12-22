"""Picture files of saved photos, one folder for each account.

The game client uploads each shot as a JPEG and a thumbnail named ``<id>_t``
before it asks for the photo, and reads both back by the same names. The
account decides what a name means: an id of ``user.nextPhotoImageIds`` waits for
its photo, and the ``assetId`` of a photo is final, because the game caches a
picture by its address. See docs/photo-saving.md.
"""
from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import threading
import time

ROUTE = "/client/photo-images"
ADDRESS = "http://127.0.0.1:8080" + ROUTE  # The one address that the game client accepts for a picture.
MAX_IMAGE, MAX_THUMBNAIL = 8 * 1024 * 1024, 1024 * 1024
# All pictures of one account. An account ZIP has room for them beside the account itself, and an album that
# grew past it could never be backed up again. About 0.5 MB for a photo, so some 1,700 of them.
MAX_PICTURES = 896 * 1024 * 1024
SHOOTING_RESERVE = 40 * 1024 * 1024  # Kept free for the shots of the next scene: 2 MiB for each of the twenty.
THUMBNAIL = "_t"
USER_IMAGE = 2  # PhotoImageType: a picture that the player took.
_USER = "/api.User/Get"
_NAME = re.compile(r"[A-Za-z0-9_.~-]{1,128}")
_SLOT = re.compile(rb"[0-9a-f]{32}")
_DAY_SECONDS = 24 * 60 * 60
_MAX_SIDE = 8192


def valid_name(name) -> bool:
    return type(name) is str and _NAME.fullmatch(name) is not None


def names(identity: str) -> tuple[str, str]:
    """The names of a picture and of its thumbnail."""
    return identity, identity + THUMBNAIL


def picture_names(photos) -> set[str]:
    """The names of all pictures that belong to these photos of an account."""
    taken = {photo.assetId for photo in photos if photo.imageType == USER_IMAGE}
    return {name for identity in taken for name in names(identity) if valid_name(name)}


def limit(name: str) -> int:
    return MAX_THUMBNAIL if name.endswith(THUMBNAIL) else MAX_IMAGE


def picture_urls(identity: str) -> tuple[str, str] | None:
    """Addresses of a picture and its thumbnail, or None for a name that the route cannot carry."""
    pair = names(identity)
    return tuple(ADDRESS + "/" + name for name in pair) if all(map(valid_name, pair)) else None


def check_jpeg(raw: bytes) -> None:
    """Raise ValueError unless this is one complete JPEG with a plausible size."""
    if raw[:2] != b"\xff\xd8" or not raw.rstrip(b"\0").endswith(b"\xff\xd9"):
        raise ValueError("photo_image_broken")
    at = 2
    while at + 9 <= len(raw) and raw[at] == 0xFF:
        kind = raw[at + 1]
        if kind == 0xFF:  # A fill byte.
            at += 1
            continue
        size = int.from_bytes(raw[at + 2:at + 4], "big")
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):  # The frame header.
            height, width = (int.from_bytes(raw[at + start:at + start + 2], "big") for start in (5, 7))
            if 0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE:
                return
            break
        if size < 2 or kind == 0xDA:
            break
        at += 2 + size
    raise ValueError("photo_image_broken")


class PictureFolder:
    """The files of one account slot, without knowledge of the account.

        photo-images/<normal or media>/<sha256 of the profile>/<name>.jpg  a picture of a photo; never changed
                                                      .../incoming/<name>.jpg  an upload that waits for its photo
                                                      .../slot  an identity, renewed when another account moves in
    """

    def __init__(self, root, media_mode: bool, profile: str):
        self.base = Path(root) / "photo-images"
        self.path = (self.base / ("media" if media_mode else "normal")
                     / hashlib.sha256(profile.encode("utf-8")).hexdigest())
        self.incoming = self.path / "incoming"

    def _make(self):
        for directory in (self.base, self.path.parent, self.path, self.incoming):
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError("photo_storage_invalid")

    def _write(self, path, raw):
        self._make()
        temporary = self.incoming / (secrets.token_hex(16) + ".tmp")
        try:
            with temporary.open("xb") as stream:
                os.chmod(temporary, 0o600)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def put(self, name: str, raw: bytes) -> None:
        """Store an upload. It replaces an earlier one, never the picture of a photo."""
        self._write(self.incoming / (name + ".jpg"), raw)

    @staticmethod
    def _regular(path):
        try:
            return stat.S_ISREG(path.lstat().st_mode)
        except OSError:
            return False

    def saved(self, name: str) -> Path | None:
        """The file of a picture that belongs to a photo."""
        path = self.path / (name + ".jpg")
        return path if self._regular(path) else None

    def find(self, name: str) -> Path | None:
        """The file of a picture, also while it still waits for its photo."""
        waiting = self.incoming / (name + ".jpg")
        return self.saved(name) or (waiting if self._regular(waiting) else None)

    def read(self, name: str) -> bytes | None:
        path = self.find(name)
        try:
            raw = path.read_bytes() if path is not None else None
        except FileNotFoundError:
            return None
        return raw if raw is None or len(raw) <= limit(name) else None

    def size(self, wanted) -> int:
        """How many bytes the pictures with these names take, as far as they are on this device."""
        return sum(path.stat().st_size for path in map(self.find, wanted) if path is not None)

    def finish(self, identities) -> None:
        """Move the uploads of these photos to their final place; safe to repeat."""
        moved = False
        for identity in identities:
            for name in names(identity):
                waiting = self.incoming / (name + ".jpg")
                if not self._regular(waiting):
                    continue
                if self.saved(name) is not None:
                    waiting.unlink()
                else:
                    os.replace(waiting, self.path / waiting.name)
                    moved = True
        if moved:
            self._sync()

    def _sync(self):
        """Make the moves survive a power loss. Not every system can open a directory."""
        try:
            descriptor = os.open(self.path, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(descriptor)
        except OSError:
            pass
        finally:
            os.close(descriptor)

    def waiting(self) -> list[tuple[str, Path]]:
        """Names and files of all uploads; an empty name marks the rest of a broken write."""
        if self.incoming.is_symlink() or not self.incoming.is_dir():
            return []
        return [(path.name[:-4] if path.name.endswith(".jpg") else "", path) for path in self.incoming.iterdir()]

    def discard(self, uploads) -> None:
        for name in uploads:
            (self.incoming / (name + ".jpg")).unlink(missing_ok=True)

    def slot(self) -> str:
        """An identity of this folder. It changes when another account is installed over the old one."""
        path = self.path / "slot"
        try:
            raw = path.read_bytes() if self._regular(path) else b""
        except OSError:
            raw = b""
        return raw.decode("ascii") if _SLOT.fullmatch(raw) else self.renew()

    def renew(self) -> str:
        value = secrets.token_hex(16)
        self._write(self.path / "slot", value.encode("ascii"))
        return value


def field_numbers(schema) -> tuple[int, ...] | None:
    """Where ``User.Get`` keeps the picture ids, or None for a schema without them."""
    fields = schema.response_type(_USER).DESCRIPTOR.fields_by_name
    if "photos" not in fields or "user" not in fields:
        return None
    user, photo = (fields[name].message_type.fields_by_name for name in ("user", "photos"))
    if "nextPhotoImageIds" not in user or not {"assetId", "imageType"} <= set(photo.keys()):
        return None
    return (fields["user"].number, user["nextPhotoImageIds"].number, fields["photos"].number,
            photo["assetId"].number, photo["imageType"].number)


def _fields(raw):
    """Yield (number, value) of one protobuf message: bytes for a length, an integer for a varint."""
    at, end = 0, len(raw)

    def varint():
        nonlocal at
        value = shift = 0
        while True:
            byte = raw[at]
            at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7
            if shift > 63:
                raise ValueError("photo_account_malformed")

    try:
        while at < end:
            tag = varint()
            kind = tag & 7
            if kind == 0:
                yield tag >> 3, varint()
            elif kind == 2:
                size = varint()
                if at + size > end:
                    raise ValueError("photo_account_malformed")
                yield tag >> 3, raw[at:at + size]
                at += size
            elif kind in (1, 5):
                at += 8 if kind == 1 else 4
            else:
                raise ValueError("photo_account_malformed")
    except IndexError:
        raise ValueError("photo_account_malformed") from None
    if at != end:
        raise ValueError("photo_account_malformed")


class PictureFiles:
    """What the asset server receives and serves, and what ``photo_create`` needs to know.

    ``lock`` keeps an upload from changing a picture while its photo is created.
    Take it before a database transaction, never inside one.
    """

    def __init__(self, root, state, schema, profile, media_mode=False, *, log=None):
        self.folder = PictureFolder(root, media_mode, profile)
        self.lock = threading.RLock()
        self.asked = False  # The running game client has both photo hooks.
        self._state, self._schema, self._profile = state, schema, profile
        self._log = log if log is not None else lambda message: None
        self._seen = None
        self._numbers = field_numbers(schema)
        try:
            self.clean()
        except (OSError, ValueError):
            self._log("Photo picture storage could not be cleaned")

    # The game client.

    def ask(self) -> dict:
        """The client asks once, after both of its photo hooks are installed."""
        if not self.asked:
            self.asked = True
            self._log("게임이 사진 저장 기능을 준비했습니다.")
            self._remember()
        return {"schema": 1, "max_image_bytes": MAX_IMAGE, "max_thumbnail_bytes": MAX_THUMBNAIL}

    def _remember(self):
        try:
            self.folder._make()
            (self.folder.base / "client-can-save").touch(mode=0o600)
        except (OSError, ValueError):
            pass  # Only a server restart under a running game would miss it.

    @property
    def ready(self) -> bool:
        """True when the game client of this device can save, also after a restart of the server alone."""
        return self.asked or (self.folder.base / "client-can-save").is_file()

    def _account(self):
        """The reserved ids and the pictures of the account's photos.

        Read from the wire: the pure-Python protobuf of the phone apps needs too
        long for a whole account between two uploads.
        """
        try:
            saved = self._state.snapshot(self._profile)
        except sqlite3.Error:  # For example a full disk. The upload still needs an answer.
            raise ValueError("photo_account_unavailable") from None
        if saved is None or saved[1] != self._schema.fingerprint or self._numbers is None:
            raise ValueError("photo_account_unavailable")
        raw = saved[0]
        if self._seen is None or self._seen[0] != raw:
            user, reserved_ids, photos, asset, kind = self._numbers
            reserved, used = set(), set()
            for number, value in _fields(raw):
                if number == user:
                    reserved |= {entry.decode("utf-8") for key, entry in _fields(value) if key == reserved_ids}
                elif number == photos:
                    photo = dict(_fields(value))
                    if photo.get(kind) == USER_IMAGE and photo.get(asset):
                        used.add(photo[asset].decode("utf-8"))
            self._seen = raw, frozenset(reserved - used), frozenset(used)
        return self._seen[1:]

    @staticmethod
    def _identity(name, known):
        if name in known:
            return name
        shorter = name[:-len(THUMBNAIL)]
        return shorter if name.endswith(THUMBNAIL) and shorter in known else None

    def receive(self, name: str, raw: bytes) -> tuple[int, dict]:
        """Store one upload and return the HTTP status and a small answer."""
        with self.lock:
            try:
                reserved, used = self._account()
            except (ValueError, UnicodeError):
                return 503, {"error": "photo_account_unavailable"}
            identity = self._identity(name, reserved | used)
            if identity is None:
                return 404, {"error": "photo_image_unknown"}
            try:
                check_jpeg(raw)
            except ValueError:
                return 400, {"error": "photo_image_broken"}
            try:
                if identity in used or self.folder.saved(name) is not None:
                    if self.folder.read(name) != raw:
                        return 409, {"error": "photo_image_exists"}
                else:
                    self.folder.put(name, raw)
            except (OSError, ValueError) as error:
                full = getattr(error, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
                return (507, {"error": "photo_storage_full"}) if full else (500, {"error": "photo_storage_failed"})
            if not self.ready:
                self._remember()
            return 200, {"saved": True, "bytes": len(raw)}

    def picture(self, name: str) -> Path | None:
        """The file behind an address. An upload has none before its photo exists."""
        if not valid_name(name):
            return None
        path = self.folder.saved(name)
        if path is None and self.folder.find(name) is not None:
            try:
                used = self._account()[1]
            except (ValueError, UnicodeError):
                return None
            path = self.folder.find(name) if self._identity(name, used) is not None else None
        return path

    # The account.

    def complete(self, identity: str) -> bool:
        """True when both files of a shot have arrived."""
        return all(self.folder.find(name) is not None for name in names(identity))

    def finish(self, identities) -> None:
        """After the photos are saved. An interrupted move is made up for at the next start."""
        try:
            self.folder.finish(identities)
        except OSError:
            self._log("Photo pictures stay in the upload folder until the next start")

    def clean(self) -> None:
        """Finish interrupted moves and drop uploads that never became a photo.

        A failed save leaves uploads behind. Their ids stay reserved and the next
        save replaces them, so only a day later nothing can want them any more.
        """
        uploads = self.folder.waiting()
        if not uploads:
            return
        with self.lock:
            reserved, used = self._account()
            oldest = time.time() - _DAY_SECONDS
            for name, path in uploads:
                identity = self._identity(name, reserved | used) if name else None
                if identity in used:
                    self.folder.finish([identity])
                elif identity is None or path.lstat().st_mtime < oldest:
                    path.unlink(missing_ok=True)
