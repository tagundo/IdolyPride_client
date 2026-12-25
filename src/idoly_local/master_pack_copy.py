"""Changed copies of the master packs that the game reads.

A pack is an SQLCipher 4 database with a raw key. The phone has no SQLCipher, but it has
SQLite and AES, so a copy is decrypted, changed and encrypted again page by page. The
installed files are never changed. The same rows always give the same file, so the game
downloads a copy only once.
"""
from __future__ import annotations

from contextlib import closing, suppress
import hashlib
import hmac
from pathlib import Path
import sqlite3

from google.protobuf import message_factory

from . import codec
from .client_master_patch import _read, _replace

_MAX_PACK = 4 * 1024 * 1024


def changed_tag(schema, tag, pack_dir, changes, prefix, version_prefix, aes_cbc=None):
    """The tag with a changed copy of the pack of each table in ``changes``.

    A change is called with the open database, the table and its message class.
    Older copies of the same ``prefix`` are removed.
    """
    packs, versions, names = [*tag["masterTagPacks"]], [], set()
    for table, change in changes.items():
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
        message = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table))
        raw = _changed_pack(original, bytes.fromhex(entry["cryptoKey"]), pack_dir / f".{prefix}{table}.plain",
                            lambda database: change(database, table, message), aes_cbc or _aes_cbc)
        # The game names its downloads by URL and compares only sizes: other contents need another name.
        digest = hashlib.sha256(raw).hexdigest()
        copy = pack_dir / f"{prefix}{table}-{digest[:24]}.db"
        try:
            current = _read(copy, _MAX_PACK) == raw
        except (OSError, ValueError):
            current = False
        if not current:
            _replace(copy, raw)
        names.add(copy.name)
        versions.append(digest)
        packs[found[0]] = {**entry, "fileName": copy.name, "fileSize": len(raw), "downloadUrl": ""}
    for older in pack_dir.glob(prefix + "*.db"):
        if older.name not in names:
            with suppress(OSError):
                older.unlink()
    version = hashlib.sha256("\0".join((tag["version"], *versions)).encode("utf-8")).hexdigest()
    return {**tag, "version": version_prefix + version, "masterTagPacks": packs}


def insert_rows(database, table, message, rows):
    """Add rows in the form of the public master JSON; the key columns are named after their fields."""
    keys = [column[1] for column in database.execute(f'PRAGMA table_info("{table}")') if column[1] != "data"]
    names, marks = ", ".join(f'"{key}"' for key in keys), "?, " * len(keys)
    database.executemany(f'INSERT INTO "{table}" ({names}, "data") VALUES ({marks}?)', [
        (*(row[key[0].lower() + key[1:]] for key in keys), _message(message, row).SerializeToString(deterministic=True))
        for row in rows])


def _changed_pack(original, key, plain, change, aes_cbc):
    """The pack after ``change``, encrypted again with the same key."""
    _replace(plain, _decrypt(original, key, aes_cbc))
    try:
        with closing(sqlite3.connect(plain, isolation_level=None)) as database:
            database.execute("PRAGMA journal_mode = MEMORY")
            database.execute("BEGIN")
            change(database)
            database.execute("COMMIT")
            if database.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("The changed master pack is damaged")
        raw = _encrypt(_read(plain, _MAX_PACK), key, original[:_SALT], aes_cbc)
    finally:
        plain.unlink(missing_ok=True)
    if len(raw) > _MAX_PACK:
        raise ValueError("The changed master pack is too large")
    return raw


def _message(message, row):
    result = message()
    _fill(result, row)
    return result


def _fill(result, row):
    for name, value in row.items():
        field = result.DESCRIPTOR.fields_by_name[name]
        if type(value) is list and field.message_type is not None:
            for entry in value:
                _fill(getattr(result, name).add(), entry)
        elif type(value) is list:
            getattr(result, name).extend(value)
        else:
            setattr(result, name, int(value) if field.cpp_type == field.CPPTYPE_INT64 else value)


# ---- SQLCipher 4 pages with a raw key: a salt, then for each page AES-256-CBC, its IV and an HMAC-SHA512 ----

_PAGE, _SALT, _IV, _MAC = 4096, 16, 16, 64
_HEAD = b"SQLite format 3\0"


def _aes_cbc(encrypt, key, iv, data):
    if codec.AES is None:
        raise ValueError("No AES backend")
    cipher = codec.AES.new(key, codec.AES.MODE_CBC, iv)
    return cipher.encrypt(data) if encrypt else cipher.decrypt(data)


def _mac_key(key, salt):
    """PBKDF2-HMAC-SHA512 with two rounds, spelled out because some Python builds lack hashlib.pbkdf2_hmac."""
    first = hmac.digest(key, bytes(byte ^ 0x3A for byte in salt) + b"\0\0\0\1", "sha512")
    second = hmac.digest(key, first, "sha512")
    return bytes(a ^ b for a, b in zip(first, second))[:32]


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
