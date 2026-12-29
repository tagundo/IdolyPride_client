"""Characters without a card on the 3D stage, as characters of the viewing account.

Satomi, Lemon, Lime and Kohei have original 3D models, but no card, so the game offers
them in no cast. A Costume row names the body and a Hair row names hair and face, and the
stage builds a performer from these three names alone. This module gives each of them a
Character with outfits, and one CharacterGroup, from which the photography screen makes a
row of tiles. The client (guest_tiles.hpp) keeps them out of every other list.

The game reads the tables from encrypted packs and the server reads them from JSON, so
both get the same rows. The installed files are never changed: the packs are copied under
new names, and the rows for the server exist in memory only. When a pack cannot be copied
completely, the game keeps the original tag and no guest is offered. The account itself
never holds a guest, so that an older app can open it. Outfits and hairs that the mod editor
added beside the originals (added_outfits.py) go the same way.
docs/guest-performers.md explains the choices.
"""
from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import replace
from functools import partial
import json
from pathlib import Path
import threading
from typing import NamedTuple

from google.protobuf import message_factory

from .added_outfits import MARK as _MARK, NOTHING, added_rows, fit_rows, fitted
from .client_master_patch import _read, _replace
from .gameplay import _Catalog
from .master_pack_copy import changed_tag, insert_rows
from .state import FeatureChange, State

TABLES = ("Costume", "Hair", "Character", "CharacterGroup")
TAG_NAME = "active-guest-master-tag.json"
_PREFIX = "guest-performers-"
_MAX_TAG = 512 * 1024


class Outfit(NamedTuple):
    body: str  # mdl_chr_<body>_body
    names: tuple[str, str, str]  # ja, ko, en


class Guest(NamedTuple):
    key: str
    names: tuple[str, str, str]
    tile: tuple[str, str, str]  # Short name on the tile.
    figure: str  # Picture in the outfit list and small figure; the game stops at a figure that does not exist.
    face: str  # mdl_chr_<face>_face
    hairs: tuple[str, ...]  # mdl_chr_<hair>_hair; the first one belongs to every outfit.
    outfits: tuple[Outfit, ...]


_STAGE = ("ステージ衣装", "무대 의상", "Stage outfit")
_CASUAL = ("普段着", "평상복", "Casual clothes")
# Every model is original. The names are those of the masters and of the story scripts. The outfit list shows only
# pictures. Satomi has one of her own; Lemon and Lime have neither picture nor figure and borrow two that no idol
# of the list wears, a blue and a red waistcoat; Kohei has a figure and an empty picture.
GUESTS = (
    Guest("stm", ("橋本さとみ", "하시모토 사토미", "Satomi Hashimoto"), ("さとみ", "사토미", "Satomi"), "stm-casl-00", "stm-base-00",
          ("stm-base-00", "stm-hair-00", "stm-hair-01", "stm-hair-02", "stm-hair-03"),
          (Outfit("stm-idol-02", _STAGE), Outfit("stm-casl-00", _CASUAL))),
    Guest("lmn", ("大須賀れもん", "오스가 레몬", "Lemon Osuga"), ("れもん", "레몬", "Lemon"), "chn-goch-00", "lmn-base-00", ("lmn-base-00",),
          (Outfit("lmn-idol-00", _STAGE), Outfit("lmn-casl-00", _CASUAL))),
    Guest("lim", ("小南来夢", "코미나미 라임", "Lime Kominami"), ("来夢", "라임", "Lime"), "cca-goch-00", "lim-base-00", ("lim-base-00",),
          (Outfit("lim-idol-00", _STAGE), Outfit("lim-casl-00", _CASUAL))),
    Guest("koh", ("牧野航平", "마키노 코헤이", "Kohei Makino"), ("航平", "코헤이", "Kohei"), "koh-casl-00", "koh-base-00", ("koh-base-00", "koh-schl-00"),
          (Outfit("koh-casl-00", ("スーツ", "정장", "Suit")),
           Outfit("koh-schl-00", ("制服", "교복", "School uniform")))),
)
_LANGUAGES = ("ja", "ko", "en")
_WEARERS = frozenset((1, 3))  # Character types: the twenty idols and Mana.


def is_guest(identity: str) -> bool:
    """Whether an outfit or hair identity was made here."""
    return _MARK in identity


def costume_id(idol, body):
    return "cos-" + idol.removeprefix("char-") + _MARK + body


def hair_id(idol, hair):
    return "hair-" + idol.removeprefix("char-") + _MARK + hair


GROUP = "character_group" + _MARK + "performers"
_NPC = 2  # CharacterType: no list of playable characters shows it, but a group shows every character it names.
_BASE = "char-stm"  # Satomi is in the masters, with fields that Lemon and Lime lack.


def character_id(guest):
    return "char" + _MARK + guest.key


def character_rows(characters, language="ja"):
    """A Character for each guest, and the CharacterGroup that puts the four in one row of tiles."""
    at, known, rows = _LANGUAGES.index(language), {row["id"]: row for row in characters}, []
    for number, guest in enumerate(GUESTS, 1):
        own, identity = known.get("char-" + guest.key), character_id(guest)
        bodies = [costume_id(identity, outfit.body) for outfit in guest.outfits]
        rows.append({
            **(own or {**known[_BASE], "heightCorrectionPermil": 0}), "id": identity, "assetId": guest.key,
            "characterGroupId": GROUP, "type": _NPC, "order": 2000 + number, "name": guest.names[at],
            "firstName": guest.tile[at], "enName": guest.names[2].upper(), "gachaMovieName": guest.tile[2].upper(),
            "costumeIds": bodies, "defaultCostumeId": bodies[0], "defaultLiveCostumeId": bodies[0],
            "viewConditionId": "", "unlockConditionId": "", "color": "888888", "altCharacters": [], "cv": ""})
    return rows, [{
        "id": GROUP, "assetId": "mna", "order": 90, "name": ("ゲスト", "게스트", "Guests")[at], "viewConditionId": "",
        "color": "888888", "characterType": _NPC, "backgroundColor": "", "textColor": "", "nameColor": "",
        "mappings": [{"characterId": row["id"], "description": "", "order": row["order"]} for row in rows]}]


def guest_rows(characters, costumes, hairs, language="ja"):
    """The new Costume, Hair, Character and CharacterGroup rows, in the form of the public master JSON.

    A body comes with its outfit, so each guest wears only their own: another outfit is another physique.
    """
    at, new_costumes, new_hairs = _LANGUAGES.index(language), [], []
    persons, groups = character_rows(characters, language)
    idols = {row["id"] for row in characters if row.get("type") in _WEARERS}
    free = sorted((row for row in hairs if row["characterId"] in idols and not row["wearableCostumeIds"]),
                  key=lambda row: (row["order"], row["id"]))
    # The game stops at a small head that does not exist, and the guests have none.
    head = next(row["sdHairAssetId"] for row in free if not row["sdHairAssetId"].startswith("ornament_"))
    usual = costumes[next(row["defaultCostumeId"] for row in characters if row["id"] in idols)]
    for person, guest in zip(persons, GUESTS):
        name, worn = person["id"], []
        for order, outfit in enumerate(guest.outfits, -100):  # The lists count upwards.
            worn.append(costume_id(name, outfit.body))
            new_costumes.append({
                **usual, "id": worn[-1], "bodyAssetId": outfit.body, "characterId": name, "order": order,
                "name": f"{guest.names[at]} ({outfit.names[at]})", "costumeTypeId": "idol",  # Every 3D scene accepts it.
                "sdAssetId": guest.figure, "isUserUnavailable": False, "defaultHairId": hair_id(name, guest.hairs[0]),
                "impossiblePhotoPoseTypes": [3], "isDisableAdmin": False})
        for order, hair in enumerate(guest.hairs, 1):
            new_hairs.append({
                "id": hair_id(name, hair), "hairAssetId": hair, "faceAssetId": guest.face, "sdHairAssetId": head,
                "characterId": name, "wearableCostumeIds": worn, "notWearableCostumeIds": [],
                "fittingCostumeId": worn[0], "order": order, "name": guest.names[at] + (f" {order}" if order > 1 else ""),
                "releaseTime": usual["releaseDate"], "impossiblePhotoPoseTypes": [3], "isDisableAdmin": False})
    return new_costumes, new_hairs, persons, groups


# ---- The server's own tables ----

_open_directories: dict[Path, tuple[tuple[list, ...], dict]] = {}  # The new rows of each table, and the hairs of new outfits.
_installed_only = threading.local()
_original_rows = _Catalog.rows


def _rows(self, table, *, required=False):
    """_Catalog.rows with the guests of an open directory."""
    guests = _open_directories.get(self.directory) if table in TABLES else None
    if guests is None or table in self.loaded or getattr(_installed_only, "on", False):
        return _original_rows(self, table, required=required)
    rows = _original_rows(self, table, required=required)
    if rows:
        new, fitting = guests
        rows = self.loaded[table] = [*(fitted(rows, fitting) if table == "Hair" else rows), *new[TABLES.index(table)]]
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

def open_guests(schema, master_tag, pack_dir, master_dir, language, *, aes_cbc=None, mods=None) -> Path:
    """The tag to serve: with both packs copied and the server's tables extended, or ``master_tag`` itself.

    ``mods`` names the directory and the platform of the outfits that the editor added. When their rows
    do not fit, the guests come without them.
    """
    for source in ((mods, None) if mods else (None,)):
        served = _open(schema, Path(master_tag), Path(pack_dir), Path(master_dir), language, aes_cbc, source)
        if served != Path(master_tag):
            break
    return served


def _open(schema, path, pack_dir, master_dir, language, aes_cbc, mods):
    close_guests(master_dir)
    try:
        catalog = _Catalog(master_dir)
        costumes = catalog.ids("Costume", required=True)
        rows = {name: guest_rows(catalog.rows("Character", required=True), costumes,
                                 catalog.rows("Hair", required=True), name) for name in {language, "ja"}}
        added = added_rows(*mods, catalog.rows("Costume"), catalog.rows("Hair")) if mods else NOTHING
        rows = {name: ([*costumes, *added.costumes], [*hairs, *added.hairs], *others) for name, (costumes, hairs, *others) in rows.items()}
        tag = json.loads(_read(path, _MAX_TAG).decode("utf-8"))
        changes = {table: partial(insert_rows, rows=new) for table, new in zip(TABLES, rows[language])}
        if added.fitting:
            insert = changes["Hair"]
            changes["Hair"] = lambda *database: (insert(*database), fit_rows(*database, added.fitting))
        patched = changed_tag(schema, tag, pack_dir, changes, _PREFIX, "guest-performers-v2-", aes_cbc)
        destination = path.with_name(TAG_NAME)
        _replace(destination, json.dumps(patched, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except Exception:  # Also those of a platform's AES. The viewing account must open without guests, too.
        return path
    _open_directories[master_dir] = rows["ja"], added.fitting
    return destination


# ---- The account ----

CHOICES_NAME = "guest-performers.json"
# The outfit list shows the newest first: guests lead it, in the order of GUESTS.
_NEWEST = 4_102_444_800_000
# The outfit and the hair of an idol in everyday scenes and on the stage.
_WORN = {"favorite": ("favoriteCostumeId", "favoriteHairId"), "live": ("liveCostumeId", "liveHairId")}


class GuestState(State):
    """The viewing account as everybody sees it: with the guests, which are never stored in it.

    An older app stops at the login when the account holds an outfit that its tables lack. The stored account
    therefore stays as it was. Every reading adds the guests, every change takes them out again, and the guest
    outfit that an idol wears is remembered beside the account, over the stored one.
    """

    def __init__(self, path, schema, master_dir, choices, offered=lambda: True):
        super().__init__(path)
        (costumes, hairs, persons, _groups), _fitting = _open_directories[Path(master_dir)]
        self._message = schema.response_type("/api.User/Get")
        worn = {row["id"]: (row["id"], row["defaultHairId"]) for row in costumes}
        self._persons = {row["id"]: dict(
            characterId=row["id"], activityLevel=1, audienceCandidateAmount=_AUDIENCE,
            **dict(zip(_WORN["favorite"], worn[row["defaultCostumeId"]])),
            **dict(zip(_WORN["live"], worn[row["defaultLiveCostumeId"]]))) for row in persons}
        self._rows = self._message(
            costumes=[{"costumeId": row["id"], "checked": True, "obtainedTime": _NEWEST - at}
                      for at, row in enumerate(costumes)],
            hairs=[{"hairId": row["id"], "checked": True} for row in hairs]).SerializeToString()
        self._usual = self._rows + self._message(characters=list(self._persons.values())).SerializeToString()
        self._offered = offered  # Whether the client can show them; an older one gets the account as it is.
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
        if not self._offered():
            return raw
        entry = self._choices.get(profile)
        if entry is None:
            return raw + self._usual  # Joined messages read as one with all rows.
        known = self._seen.get(profile)
        if known is None or known[0] != raw or known[1] is not entry:
            snapshot = self._message.FromString(raw)
            for row in self._persons.values():
                snapshot.characters.add(**row)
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
        for index in reversed(range(len(snapshot.characters))):  # The guests themselves.
            row = snapshot.characters[index]
            if is_guest(row.characterId):
                usual = self._persons[row.characterId]
                for kind, fields in _WORN.items():
                    if [getattr(row, field) for field in fields] != [usual[field] for field in fields]:
                        idols.setdefault(row.characterId, {})[kind] = [getattr(row, field) for field in fields]
                del snapshot.characters[index]
        _forget_guests(snapshot, self._message.FromString(raw))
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


_AUDIENCE = 1000  # media_profile.MEDIA_AUDIENCE_CANDIDATES


def _forget_guests(snapshot, stored):
    """Other places of an account that can name a character. A photo of a guest is kept without its name."""
    for photo in snapshot.photos:
        if is_guest(photo.focusCharacterId):
            photo.focusCharacterId = ""
        if any(map(is_guest, photo.characterIds)):
            photo.characterIds[:] = [name for name in photo.characterIds if not is_guest(name)]
    homes = {row.homePositionType: row for row in stored.homePositions}
    for row in snapshot.homePositions:
        if is_guest(row.characterId):
            row.CopyFrom(homes[row.homePositionType])
    names = snapshot.profile.favoriteCharacterIds
    if any(map(is_guest, names)):
        names[:] = [name for name in names if not is_guest(name)]
