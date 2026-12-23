"""Characters without a card on the 3D stage, as outfits of the idols of the viewing account.

Satomi, Lemon, Lime and Kohei have original 3D models, but no card, so the game offers
them in no cast. A Costume row names the body and a Hair row names hair and face, and the
stage builds a performer from these three names alone. This module therefore gives every
idol of the viewing account one more outfit for each guest body. Whoever wears it looks
like the guest from head to foot and keeps the place, dance and voice of the idol. The
heads of the three women also fit the idol's own outfits.

A cast holds every idol once, but the stage accepts equal performers. The first favourite
idol of the profile is therefore offered in the same way, with the whole wardrobe: the
others wear her complete models, and she can stand in every place of a song.

The game reads both tables from encrypted packs and the server reads them from JSON, so
both get the same rows. The installed files are never changed: the packs are copied under
new names, and the rows for the server exist in memory only. When a pack cannot be copied
completely, the game keeps the original tag and no guest is offered. The account itself
never holds a guest, so that an older app can open it.
docs/guest-performers.md explains the choices.
"""
from __future__ import annotations

from contextlib import closing, contextmanager, suppress
from dataclasses import replace
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import threading
from typing import NamedTuple

from google.protobuf import message_factory

from . import codec
from .client_master_patch import _read, _replace
from .gameplay import _Catalog
from .media_outfit_policy import ADMIN_COSTUME_IDS, ADMIN_HAIR_IDS, COSTUME_IDS
from .state import FeatureChange, State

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
    figure: str  # Picture in the outfit list and small figure; the game stops at a figure that does not exist.
    face: str  # mdl_chr_<face>_face
    hairs: tuple[str, ...]  # mdl_chr_<hair>_hair; the first one belongs to every outfit.
    outfits: tuple[Outfit, ...]
    any_outfit: bool = True  # Head and neck also fit the outfits of the idols.


_STAGE = ("ステージ衣装", "무대 의상", "Stage outfit")
_CASUAL = ("普段着", "평상복", "Casual clothes")
# Every model is original. The names are those of the masters and of the story scripts. The outfit list shows only
# pictures. Satomi has one of her own; Lemon and Lime have neither picture nor figure and borrow two that no idol
# of the list wears, a blue and a red waistcoat; Kohei has a figure and an empty picture.
GUESTS = (
    Guest("stm", ("橋本さとみ", "하시모토 사토미", "Satomi Hashimoto"), "stm-casl-00", "stm-base-00",
          ("stm-base-00", "stm-hair-00", "stm-hair-01", "stm-hair-02", "stm-hair-03"),
          (Outfit("stm-idol-02", _STAGE), Outfit("stm-casl-00", _CASUAL))),
    Guest("lmn", ("大須賀れもん", "오스가 레몬", "Lemon Osuga"), "chn-goch-00", "lmn-base-00", ("lmn-base-00",),
          (Outfit("lmn-idol-00", _STAGE), Outfit("lmn-casl-00", _CASUAL))),
    Guest("lim", ("小南来夢", "코미나미 라임", "Lime Kominami"), "cca-goch-00", "lim-base-00", ("lim-base-00",),
          (Outfit("lim-idol-00", _STAGE), Outfit("lim-casl-00", _CASUAL))),
    Guest("koh", ("牧野航平", "마키노 코헤이", "Kohei Makino"), "koh-casl-00", "koh-base-00", ("koh-base-00", "koh-schl-00"),
          (Outfit("koh-casl-00", ("スーツ", "정장", "Suit")),
           Outfit("koh-schl-00", ("制服", "교복", "School uniform"))), any_outfit=False),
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


def copy_id(idol, identity):
    """The identity of an outfit or hair of the double for another idol."""
    kind, name = identity.split("-", 1)
    return f"{kind}-{idol.removeprefix('char-')}{_MARK}{name}"


def double_rows(double, idol, costumes, hairs):
    """The wardrobe of one idol for another one: every outfit with the hairs that belong to it."""
    def renamed(identity):
        return copy_id(idol, identity)

    # The viewing account owns these outfits and hairs, some of them only after media_outfit_policy.
    outfits = [row for row in costumes if row["characterId"] == double
               and (not row["isDisableAdmin"] or row["id"] in ADMIN_COSTUME_IDS)
               and (not row["isUserUnavailable"] or row["id"] in COSTUME_IDS)]
    usable, new_hairs, small_heads = {row["id"] for row in outfits}, [], {row["id"]: row["sdHairAssetId"] for row in hairs}
    for row in hairs:
        if row["characterId"] != double or (row["isDisableAdmin"] and row["id"] not in ADMIN_HAIR_IDS):
            continue
        head = row["sdHairAssetId"]
        if head.startswith("ornament_"):
            # The game knows the plain hair of these from another table, by an identity that a copy does not have.
            head = small_heads[row["id"][:-1] + "0"]
        allowed = row["wearableCostumeIds"] or [outfit["id"] for outfit in outfits]
        worn = [renamed(name) for name in allowed if name in usable and name not in row["notWearableCostumeIds"]]
        if worn:  # An empty list would fit every outfit of the wearer.
            fitting = renamed(row["fittingCostumeId"])
            new_hairs.append({**row, "id": renamed(row["id"]), "characterId": idol, "wearableCostumeIds": worn,
                              "notWearableCostumeIds": [], "sdHairAssetId": head, "isDisableAdmin": False,
                              "fittingCostumeId": fitting if fitting in worn else worn[0]})
    known = {row["id"] for row in new_hairs}
    new_costumes = [{**row, "id": renamed(row["id"]), "characterId": idol, "isDisableAdmin": False,
                     "isUserUnavailable": False, "defaultHairId": renamed(row["defaultHairId"])} for row in outfits]
    if any(row["defaultHairId"] not in known for row in new_costumes):
        raise ValueError("An outfit of the double has no hair")
    return new_costumes, new_hairs


def guest_rows(characters, costumes, hairs, language="ja", double=None):
    """The new Costume and Hair rows, in the form of the public master JSON."""
    at, new_costumes, new_hairs = _LANGUAGES.index(language), [], []
    refused = {}  # What every free hair of an idol refuses: outfits of the small figures.
    heads = {}  # The game stops at a small head that does not exist. That of the first free hair always does.
    for hair in sorted(hairs, key=lambda row: (row["order"], row["id"])):
        if not hair["wearableCostumeIds"]:
            refused.setdefault(hair["characterId"], {}).update(dict.fromkeys(hair["notWearableCostumeIds"]))
            if not hair["sdHairAssetId"].startswith("ornament_"):
                heads.setdefault(hair["characterId"], hair["sdHairAssetId"])
    for character in sorted(characters, key=lambda row: row["id"]):
        if character.get("type") not in _WEARERS:
            continue
        idol = character["id"]
        usual = costumes[character.get("defaultLiveCostumeId") or character["defaultCostumeId"]]
        every = [costume_id(idol, outfit.body) for guest in GUESTS for outfit in guest.outfits]
        order = -100  # The lists count upwards.
        for guest in GUESTS:
            bodies = [costume_id(idol, outfit.body) for outfit in guest.outfits]
            for outfit, identity in zip(guest.outfits, bodies):
                order += 1
                new_costumes.append({
                    "id": identity, "bodyAssetId": outfit.body, "characterId": idol, "order": order,
                    "name": f"{guest.names[at]} ({outfit.names[at]})", "releaseDate": usual["releaseDate"],
                    # The stage type is the one that every 3D scene accepts.
                    "costumeTypeId": "idol", "sdAssetId": guest.figure, "motifAssetId": usual["motifAssetId"],
                    "isUserUnavailable": False, "defaultHairId": hair_id(idol, guest.hairs[0]),
                    "impossiblePhotoPoseTypes": [3], "isDisableAdmin": False})
            for number, hair in enumerate(guest.hairs, 1):
                order += 1
                new_hairs.append({
                    "id": hair_id(idol, hair), "hairAssetId": hair, "faceAssetId": guest.face,
                    "sdHairAssetId": heads[idol], "characterId": idol,
                    "wearableCostumeIds": [] if guest.any_outfit else bodies,
                    "notWearableCostumeIds": [*refused.get(idol, ()), *(body for body in every if body not in bodies)]
                    if guest.any_outfit else [],
                    "fittingCostumeId": bodies[0], "order": order,
                    "name": guest.names[at] + (f" {number}" if number > 1 else ""),
                    "releaseTime": usual["releaseDate"], "impossiblePhotoPoseTypes": [3], "isDisableAdmin": False})
        if double is not None and double != idol:
            more_costumes, more_hairs = double_rows(double, idol, costumes.values(), hairs)
            # The guests refuse the copied outfits that the free hairs of the double refuse. Only copied ones: the
            # game looks every named outfit up and never leaves the loading of Home when one is missing.
            copied = {row["id"] for row in more_costumes}
            kept_out = [name for name in (copy_id(idol, name) for name in refused.get(double, ())) if name in copied]
            for hair in new_hairs:
                if hair["characterId"] == idol and not hair["wearableCostumeIds"]:
                    hair["notWearableCostumeIds"] += kept_out
            new_costumes += more_costumes
            new_hairs += more_hairs
    return new_costumes, new_hairs


def _kept_apart(hair, costumes_of):
    """The guest bodies that a hair of the idol itself must refuse, or None when it refuses them already.

    A hair with a list of allowed outfits never fits a guest. The others fit everything that they do not name.
    """
    return None if hair["wearableCostumeIds"] else costumes_of.get(hair["characterId"])


# ---- The server's own tables ----

_open_directories: dict[Path, tuple[list, list]] = {}
_installed_only = threading.local()
_original_rows = _Catalog.rows


def _rows(self, table, *, required=False):
    """_Catalog.rows with the guests of an open directory."""
    guests = _open_directories.get(self.directory) if table in TABLES else None
    if guests is None or table in self.loaded or getattr(_installed_only, "on", False):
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


@contextmanager
def installed_tables():
    """Read the installed tables alone in this thread: a new account is made from them."""
    before, _installed_only.on = getattr(_installed_only, "on", False), True
    try:
        yield
    finally:
        _installed_only.on = before


def close_guests(master_dir):
    """Give the server the installed tables alone, as at the start of an ordinary account."""
    _open_directories.pop(Path(master_dir), None)


# ---- The packs that the game reads ----

def favorite_idol(schema, path, profile, master_dir):
    """The first favourite of the profile, when it is an idol who can perform."""
    stored, catalog = State(path).snapshot(profile) if path.exists() else None, _Catalog(master_dir)
    if stored is None:  # The account is about to be made, with these favourites.
        chosen = [name for row in catalog.rows("Setting") for name in row.get("tutorialPhotoShootingCharacterIds", ())]
    else:
        chosen = schema.response_type("/api.User/Get").FromString(stored[0]).profile.favoriteCharacterIds
    characters = catalog.ids("Character")
    return next((name for name in chosen if characters.get(name, {}).get("type") in _WEARERS), None)


def open_guests(schema, master_tag, pack_dir, master_dir, language, *, double=None, aes_cbc=None) -> Path:
    """The tag to serve: with both packs copied and the server's tables extended, or ``master_tag`` itself."""
    path, master_dir = Path(master_tag), Path(master_dir)
    close_guests(master_dir)
    try:
        catalog = _Catalog(master_dir)
        costumes = catalog.ids("Costume", required=True)
        rows = {name: guest_rows(catalog.rows("Character", required=True), costumes,
                                 catalog.rows("Hair", required=True), name, double) for name in {language, "ja"}}
        tag = json.loads(_read(path, _MAX_TAG).decode("utf-8"))
        patched = _patched_tag(schema, tag, Path(pack_dir), rows[language], aes_cbc or _aes_cbc)
        destination = path.with_name(TAG_NAME)
        _replace(destination, json.dumps(patched, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except Exception:  # Also those of a platform's AES. The viewing account must open without guests, too.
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


# ---- The account ----

CHOICES_NAME = "guest-performers.json"
# The outfit list shows the newest first: guests lead it, in the order of GUESTS, and the wardrobe of the double ends it.
_NEWEST = 4_102_444_800_000
# The outfit and the hair of an idol in everyday scenes and on the stage.
_WORN = {"favorite": ("favoriteCostumeId", "favoriteHairId"), "live": ("liveCostumeId", "liveHairId")}


def _is_character(row):
    """Whether the outfit belongs to one of GUESTS, not to the double."""
    return any(row["bodyAssetId"] == outfit.body for guest in GUESTS for outfit in guest.outfits)


class GuestState(State):
    """The viewing account as everybody sees it: with the guests, which are never stored in it.

    An older app stops at the login when the account holds an outfit that its tables lack. The stored account
    therefore stays as it was. Every reading adds the guests, every change takes them out again, and the guest
    outfit that an idol wears is remembered beside the account, over the stored one.
    """

    def __init__(self, path, schema, master_dir, choices):
        super().__init__(path)
        costumes, hairs = _open_directories[Path(master_dir)]
        self._message = schema.response_type("/api.User/Get")
        self._rows = self._message(
            costumes=[{"costumeId": row["id"], "checked": True, "obtainedTime": _NEWEST - at if _is_character(row) else 1}
                      for at, row in enumerate(costumes)],
            hairs=[{"hairId": row["id"], "checked": True} for row in hairs]).SerializeToString()
        self._outfits = {row["id"]: row for row in [*_Catalog(master_dir).rows("Costume"),
                                                    *_Catalog(master_dir).rows("Hair")]}
        self._choices_path = Path(choices)
        self._choices = _read_choices(self._choices_path)
        # Requests come in parallel, and the choices belong to the account of the same moment.
        self._lock = threading.RLock()
        self._seen: dict[str, tuple] = {}

    def snapshot(self, profile):
        with self._lock:
            stored = super().snapshot(profile)
            return None if stored is None else (self._with_guests(stored[0], profile), stored[1])

    def mutate_snapshot(self, profile, schema_sha256, callback, *, setting_info=None):
        result, choices = None, _UNCHANGED

        def change(raw):
            nonlocal result, choices
            seen = self._with_guests(raw, profile)
            result = callback(seen)
            if result == seen or not isinstance(result, bytes):
                return raw if result == seen else result
            clean, choices = self._without_guests(result, raw)
            return clean

        with self._lock:
            super().mutate_snapshot(profile, schema_sha256, change, setting_info=setting_info)
            self._remember(profile, choices)
        return result

    def mutate_feature(self, profile, schema_sha256, callback, *, receipt=None):
        choices = _UNCHANGED

        def act(view):
            nonlocal choices
            raw = view.snapshot
            view.snapshot = seen = self._with_guests(raw, profile)
            change = callback(view)
            if not isinstance(change, FeatureChange) or change.snapshot is None:
                return change
            if change.snapshot == seen:
                return replace(change, snapshot=None)
            clean, choices = self._without_guests(change.snapshot, raw)
            return replace(change, snapshot=clean)

        with self._lock:
            response = super().mutate_feature(profile, schema_sha256, act, receipt=receipt)
            self._remember(profile, choices)
        return response

    def _with_guests(self, raw, profile):
        entry = self._choices.get(profile)
        if entry is None:
            return raw + self._rows  # Joined messages read as one with all rows.
        known = self._seen.get(profile)
        if known is None or known[0] != raw or known[1] is not entry:
            snapshot = self._message.FromString(raw)
            if snapshot.userPublic.publicUserId == entry["account"]:  # Not another account of the same name.
                for row in snapshot.characters:
                    for kind, (outfit, hair) in _WORN.items():
                        choice = entry["idols"].get(row.characterId, {}).get(kind)
                        if choice is not None and self._fits(row.characterId, *choice):
                            setattr(row, outfit, choice[0])
                            setattr(row, hair, choice[1])
            # Most requests read the account several times.
            self._seen[profile] = known = (raw, entry, snapshot.SerializeToString() + self._rows)
        return known[2]

    def _fits(self, idol, *identities):
        return all(self._outfits.get(identity, {}).get("characterId") == idol for identity in identities)

    def _without_guests(self, payload, raw):
        """The account to store, and what its idols wear of the guests."""
        snapshot, stored, idols = self._message.FromString(payload), None, {}
        _drop_rows(snapshot)
        for row in snapshot.characters:
            for kind, (outfit, hair) in _WORN.items():
                if is_guest(getattr(row, outfit)) or is_guest(getattr(row, hair)):
                    if stored is None:
                        stored = {old.characterId: old for old in self._message.FromString(raw).characters}
                    idols.setdefault(row.characterId, {})[kind] = [getattr(row, outfit), getattr(row, hair)]
                    setattr(row, outfit, getattr(stored[row.characterId], outfit))
                    setattr(row, hair, getattr(stored[row.characterId], hair))
        for row in (*snapshot.deckPositions, *snapshot.leagueDeckPositions):
            if is_guest(row.costumeId) or is_guest(row.hairId):  # Without its own outfit a unit wears that of the idol.
                row.costumeId = row.hairId = ""
        clean = snapshot.SerializeToString()
        if _MARK.encode() in clean:
            raise ValueError("The account would keep a guest")
        return clean, {"account": snapshot.userPublic.publicUserId, "idols": idols} if idols else None

    def _remember(self, profile, choices):
        if choices is _UNCHANGED or choices == self._choices.get(profile):
            return
        others = {name: entry for name, entry in self._choices.items() if name != profile}
        self._choices = others if choices is None else {**others, profile: choices}
        # A full disk loses the outfit of a guest at the next start, never the account.
        with suppress(OSError, ValueError):
            _replace(self._choices_path, json.dumps({"schema": 1, "profiles": self._choices}, sort_keys=True).encode())


_MAX_CHOICES = 256 * 1024
_UNCHANGED = object()


def _read_choices(path):
    """The remembered outfits, without anything that does not look like one."""
    result = {}
    try:
        for profile, entry in json.loads(_read(path, _MAX_CHOICES).decode("utf-8"))["profiles"].items():
            idols = {idol: {kind: pair for kind, pair in worn.items() if kind in _WORN and type(pair) is list
                            and len(pair) == 2 and all(type(name) is str for name in pair)}
                     for idol, worn in entry["idols"].items()}
            if type(entry["account"]) is str:
                result[profile] = {"account": entry["account"], "idols": idols}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}
    return result


def _drop_rows(snapshot):
    for rows, field in ((snapshot.costumes, "costumeId"), (snapshot.hairs, "hairId")):
        for index in reversed(range(len(rows))):
            if is_guest(getattr(rows[index], field)):
                del rows[index]
