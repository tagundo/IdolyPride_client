"""Characters without a card on the 3D stage, as outfits of the idols of the viewing account.

Satomi, Lemon, Lime and Kohei have original 3D models, but no card, so the game offers
them in no cast. A Costume row names the body and a Hair row names hair and face, and the
stage builds a performer from these three names alone. This module therefore gives every
idol of the viewing account one more outfit for each guest body. Whoever wears it looks
like the guest from head to foot and keeps the place, dance and voice of the idol.

The game reads both tables from encrypted packs and the server reads them from JSON, so
both get the same rows. The installed files are never changed: the packs are copied under
new names, and the rows for the server exist in memory only. When a pack cannot be copied
completely, the game keeps the original tag, and no guest is offered or left on an idol.
docs/guest-performers.md explains the choices.
"""
from __future__ import annotations

from contextlib import closing, suppress
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
from typing import NamedTuple

from google.protobuf import message_factory

from . import codec
from .client_master_patch import _read, _replace
from .gameplay import _Catalog

TABLES = ("Costume", "Hair")
TAG_NAME = "active-guest-master-tag.json"
_PREFIX = "guest-performers-"
_MAX_TAG, _MAX_PACK = 512 * 1024, 4 * 1024 * 1024


class Outfit(NamedTuple):
    body: str  # mdl_chr_<body>_body
    names: tuple[str, str, str]  # ja, ko, en


class Guest(NamedTuple):
    key: str
    names: tuple[str, str, str]
    face: str  # mdl_chr_<face>_face
    hairs: tuple[str, ...]  # mdl_chr_<hair>_hair; the first one belongs to every outfit.
    outfits: tuple[Outfit, ...]


_STAGE = ("ステージ衣装", "무대 의상", "Stage outfit")
_CASUAL = ("普段着", "평상복", "Casual clothes")
# Every model is original. The names are those of the masters and of the story scripts.
GUESTS = (
    Guest("stm", ("橋本さとみ", "하시모토 사토미", "Satomi Hashimoto"), "stm-base-00",
          ("stm-base-00", "stm-hair-00", "stm-hair-01", "stm-hair-02", "stm-hair-03"),
          (Outfit("stm-idol-02", _STAGE), Outfit("stm-casl-00", _CASUAL))),
    Guest("lmn", ("大須賀れもん", "오스가 레몬", "Lemon Osuga"), "lmn-base-00", ("lmn-base-00",),
          (Outfit("lmn-idol-00", _STAGE), Outfit("lmn-casl-00", _CASUAL))),
    Guest("lim", ("小南来夢", "코미나미 라임", "Lime Kominami"), "lim-base-00", ("lim-base-00",),
          (Outfit("lim-idol-00", _STAGE), Outfit("lim-casl-00", _CASUAL))),
    Guest("koh", ("牧野航平", "마키노 코헤이", "Kohei Makino"), "koh-base-00", ("koh-base-00", "koh-schl-00"),
          (Outfit("koh-casl-00", ("スーツ", "정장", "Suit")),
           Outfit("koh-schl-00", ("制服", "교복", "School uniform")))),
)
_LANGUAGES = ("ja", "ko", "en")
_WEARERS = frozenset((1, 3))  # Character types: the twenty idols and Mana.
_MARK = "-guest-"


def is_guest(identity: str) -> bool:
    """Whether an outfit or hair identity was made here."""
    return _MARK in identity


def costume_id(idol, body):
    return "cos-" + idol.removeprefix("char-") + _MARK + body


def hair_id(idol, hair):
    return "hair-" + idol.removeprefix("char-") + _MARK + hair


def guest_rows(characters, costumes, language="ja"):
    """The new Costume and Hair rows, in the form of the public master JSON."""
    at, new_costumes, new_hairs = _LANGUAGES.index(language), [], []
    for character in sorted(characters, key=lambda row: row["id"]):
        if character.get("type") not in _WEARERS:
            continue
        idol = character["id"]
        usual = costumes[character.get("defaultLiveCostumeId") or character["defaultCostumeId"]]
        order = 0
        for guest in GUESTS:
            bodies = [costume_id(idol, outfit.body) for outfit in guest.outfits]
            for outfit, identity in zip(guest.outfits, bodies):
                order += 1
                new_costumes.append({
                    "id": identity, "bodyAssetId": outfit.body, "characterId": idol, "order": order,
                    "name": f"{guest.names[at]} ({outfit.names[at]})", "releaseDate": usual["releaseDate"],
                    # The stage type is the one that every 3D scene accepts.
                    "costumeTypeId": "idol", "sdAssetId": usual["sdAssetId"], "motifAssetId": usual["motifAssetId"],
                    "isUserUnavailable": False, "defaultHairId": hair_id(idol, guest.hairs[0]),
                    "impossiblePhotoPoseTypes": [3], "isDisableAdmin": False})
            for number, hair in enumerate(guest.hairs, 1):
                new_hairs.append({
                    "id": hair_id(idol, hair), "hairAssetId": hair, "faceAssetId": guest.face,
                    "sdHairAssetId": usual["sdAssetId"], "characterId": idol, "wearableCostumeIds": bodies,
                    "fittingCostumeId": bodies[0], "order": order * 10 + number,
                    "name": guest.names[at] + (f" {number}" if number > 1 else ""),
                    "releaseTime": usual["releaseDate"], "impossiblePhotoPoseTypes": [3],
                    "notWearableCostumeIds": [], "isDisableAdmin": False})
    return new_costumes, new_hairs


def _kept_apart(hair, costumes_of):
    """The outfits that a hair of the idol itself must refuse, or None while it already refuses all.

    A hair with a list of allowed outfits never fits a guest. The others fit everything that they do not name.
    """
    return None if hair["wearableCostumeIds"] else costumes_of.get(hair["characterId"])


# ---- The server's own tables ----

_open_directories: dict[Path, tuple[list, list]] = {}
_original_rows = _Catalog.rows


def _rows(self, table, *, required=False):
    """_Catalog.rows with the guests of an open directory."""
    guests = _open_directories.get(self.directory) if table in TABLES else None
    if guests is None or table in self.loaded:
        return _original_rows(self, table, required=required)
    rows = _original_rows(self, table, required=required)
    if rows:
        costumes, hairs = guests
        if table == "Costume":
            rows = [*rows, *costumes]
        else:
            costumes_of = {}
            for row in costumes:
                costumes_of.setdefault(row["characterId"], []).append(row["id"])
            rows = [row if (extra := _kept_apart(row, costumes_of)) is None else
                    {**row, "notWearableCostumeIds": [*row["notWearableCostumeIds"], *extra]} for row in rows]
            rows += hairs
        self.loaded[table] = rows
    return rows


_Catalog.rows = _rows


def close_guests(master_dir):
    """Give the server the installed tables alone, as at the start of an ordinary account."""
    _open_directories.pop(Path(master_dir), None)


# ---- The packs that the game reads ----

def open_guests(schema, master_tag, pack_dir, master_dir, language, *, aes_cbc=None) -> Path:
    """The tag to serve: with both packs copied and the server's tables extended, or ``master_tag`` itself."""
    path, master_dir = Path(master_tag), Path(master_dir)
    close_guests(master_dir)
    try:
        catalog = _Catalog(master_dir)
        costumes = catalog.ids("Costume", required=True)
        rows = {name: guest_rows(catalog.rows("Character", required=True), costumes, name)
                for name in {language, "ja"}}
        tag = json.loads(_read(path, _MAX_TAG).decode("utf-8"))
        patched = _patched_tag(schema, tag, Path(pack_dir), rows[language], aes_cbc or _aes_cbc)
        destination = path.with_name(TAG_NAME)
        _replace(destination, json.dumps(patched, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError, IndexError, sqlite3.Error):
        return path
    _open_directories[master_dir] = rows["ja"]
    return destination


def _patched_tag(schema, tag, pack_dir, rows, aes_cbc):
    packs, versions, names = [*tag["masterTagPacks"]], [], set()
    for table, new in zip(TABLES, rows):
        found = [index for index, pack in enumerate(packs) if pack["type"] == table]
        if len(found) != 1 or type(tag["version"]) is not str or not tag["version"]:
            raise ValueError("Unexpected master tag")
        entry = packs[found[0]]
        name = entry["fileName"]
        if type(name) is not str or Path(name).name != name:
            raise ValueError("Unexpected master pack")
        original = _read(pack_dir / name, _MAX_PACK)
        if len(original) != entry["fileSize"]:
            raise ValueError("Unexpected master pack")
        raw = _extended_pack(schema, table, original, bytes.fromhex(entry["cryptoKey"]), new, rows[0], pack_dir, aes_cbc)
        # The game names its downloads by URL and compares only sizes: other contents need another name.
        digest = hashlib.sha256(raw).hexdigest()
        copy = pack_dir / f"{_PREFIX}{table}-{digest[:24]}.db"
        try:
            current = _read(copy, _MAX_PACK) == raw
        except (OSError, ValueError):
            current = False
        if not current:
            _replace(copy, raw)
        names.add(copy.name)
        versions.append(digest)
        packs[found[0]] = {**entry, "fileName": copy.name, "fileSize": len(raw), "downloadUrl": ""}
    for older in pack_dir.glob(_PREFIX + "*.db"):
        if older.name not in names:
            with suppress(OSError):
                older.unlink()
    version = hashlib.sha256("\0".join((tag["version"], *versions)).encode("utf-8")).hexdigest()
    return {**tag, "version": "guest-performers-v1-" + version, "masterTagPacks": packs}


def _extended_pack(schema, table, original, key, new, costumes, work_dir, aes_cbc):
    """The pack with the new rows, encrypted again with the same key."""
    message = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table))
    plain = work_dir / f".{_PREFIX}{table}.plain"
    _replace(plain, _decrypt(original, key, aes_cbc))
    try:
        with closing(sqlite3.connect(plain, isolation_level=None)) as database:
            database.execute("PRAGMA journal_mode = MEMORY")
            database.execute("BEGIN")
            if table == "Hair":
                costumes_of = {}
                for row in costumes:
                    costumes_of.setdefault(row["characterId"], []).append(row["id"])
                changed = []
                for identity, blob in database.execute('SELECT "Id", "data" FROM "Hair"'):
                    hair = message.FromString(blob)
                    if not hair.wearableCostumeIds and hair.characterId in costumes_of:
                        hair.notWearableCostumeIds.extend(costumes_of[hair.characterId])
                        changed.append((hair.SerializeToString(deterministic=True), identity))
                database.executemany('UPDATE "Hair" SET "data" = ? WHERE "Id" = ?', changed)
            database.executemany(f'INSERT INTO "{table}" ("Id", "data") VALUES (?, ?)', [
                (row["id"], _message(message, row).SerializeToString(deterministic=True)) for row in new])
            database.execute("COMMIT")
            if database.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("The extended master pack is damaged")
        raw = _encrypt(_read(plain, _MAX_PACK), key, original[:_SALT], aes_cbc)
    finally:
        plain.unlink(missing_ok=True)
    if len(raw) > _MAX_PACK:
        raise ValueError("The extended master pack is too large")
    return raw


def _message(message, row):
    result = message()
    for name, value in row.items():
        field = result.DESCRIPTOR.fields_by_name[name]
        if type(value) is list:
            getattr(result, name).extend(value)
        else:
            setattr(result, name, int(value) if field.cpp_type == field.CPPTYPE_INT64 else value)
    return result


# ---- SQLCipher 4 pages with a raw key: a salt, then for each page AES-256-CBC, its IV and an HMAC-SHA512 ----

_PAGE, _SALT, _IV, _MAC = 4096, 16, 16, 64
_HEAD = b"SQLite format 3\0"


def _aes_cbc(encrypt, key, iv, data):
    if codec.AES is None:
        raise ValueError("No AES backend")
    cipher = codec.AES.new(key, codec.AES.MODE_CBC, iv)
    return cipher.encrypt(data) if encrypt else cipher.decrypt(data)


def _mac_key(key, salt):
    return hashlib.pbkdf2_hmac("sha512", key, bytes(byte ^ 0x3A for byte in salt), 2, 32)


def _pages(raw):
    if not raw or len(raw) % _PAGE:
        raise ValueError("Unexpected master pack size")
    for offset in range(0, len(raw), _PAGE):
        yield offset // _PAGE + 1, raw[offset + (0 if offset else _SALT):offset + _PAGE]


def _decrypt(raw, key, aes_cbc):
    mac_key, result = _mac_key(key, raw[:_SALT]), bytearray()
    for number, page in _pages(raw):
        body, mac = page[:-_MAC], page[-_MAC:]
        if not hmac.compare_digest(mac, hmac.digest(mac_key, body + number.to_bytes(4, "little"), "sha512")):
            raise ValueError("The key does not fit the master pack")
        plain = bytes(aes_cbc(False, key, body[-_IV:], body[:-_IV]))
        result += (_HEAD if number == 1 else b"") + plain + bytes(_IV + _MAC)
    return bytes(result)


def _encrypt(plain, key, salt, aes_cbc):
    if plain[:_SALT] != _HEAD or plain[20] != _IV + _MAC:
        raise ValueError("Unexpected master database")
    mac_key, result = _mac_key(key, salt), bytearray(salt)
    for number, page in _pages(plain):
        body = page[:-(_IV + _MAC)]
        # The same rows always give the same file, so the game does not download it again.
        iv = hmac.digest(mac_key, b"guest-iv" + number.to_bytes(4, "little") + body, "sha256")[:_IV]
        body = bytes(aes_cbc(True, key, iv, body)) + iv
        result += body + hmac.digest(mac_key, body + number.to_bytes(4, "little"), "sha512")
    return bytes(result)


# ---- The account ----

def remove_guests(state, schema, profile, master_dir):
    """Take guests off an account that can no longer show them. True when something changed."""
    saved = state.snapshot(profile)
    if saved is None or _MARK.encode() not in saved[0]:
        return False
    characters = _Catalog(master_dir).ids("Character", required=True)
    costumes = _Catalog(master_dir).ids("Costume", required=True)

    def change(payload):
        snapshot = schema.response_type("/api.User/Get").FromString(payload)
        for rows, field in ((snapshot.costumes, "costumeId"), (snapshot.hairs, "hairId")):
            for index in reversed(range(len(rows))):
                if is_guest(getattr(rows[index], field)):
                    del rows[index]
        for row in snapshot.characters:
            master = characters.get(row.characterId)
            for outfit, hair, usual in (("favoriteCostumeId", "favoriteHairId", "defaultCostumeId"),
                                        ("liveCostumeId", "liveHairId", "defaultLiveCostumeId")):
                if master is not None and (is_guest(getattr(row, outfit)) or is_guest(getattr(row, hair))):
                    identity = master.get(usual) or master["defaultCostumeId"]
                    setattr(row, outfit, identity)
                    setattr(row, hair, costumes[identity]["defaultHairId"])
        return snapshot.SerializeToString()

    state.mutate_snapshot(profile, schema.fingerprint, change)
    return True
