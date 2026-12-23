"""What moves each kind of mission: an event, or a number that the snapshot shows.

``missions.py`` owns the rows, the periods and the claims. A kind that no table
here names cannot move on this server, and its missions stay hidden. So do
those whose event no feature sends yet, or whose quests no feature opens.
"""
from __future__ import annotations

from collections import Counter
from enum import IntEnum
from functools import cached_property
from typing import NamedTuple


class Kind(IntEnum):
    """MissionType numbers of the client that something here can move."""

    LOGIN_DAYS = 2
    MISSION_CLEARS = 3
    CONDITION = 4
    MAIN_CLEARS = 5
    CONTEST_CLEARS = 6
    DAILY_CLEARS = 7
    PVP_WINS = 8
    LIVE_CLEARS = 11
    CARD_LEVEL_UPS = 12
    CARD_LEVEL = 13
    SKILL_LEVEL_UPS = 14
    STAR_UPS = 21
    JOB_LEVEL = 22
    PHOTO_LEVEL_UPS = 23
    PHOTO_LEVEL = 24
    PHOTO_REROLLS = 25
    CONTEST_SCORES = 26
    ACCESSORY_FUSIONS = 28
    ACCESSORY_RARITY = 29
    PHOTO_SHOTS = 33
    PHOTO_TOTAL = 34
    GOLD = 35
    GOLD_TOTAL = 36
    STAFF_TOTAL = 39
    PROFILE = 40
    PVP_PLAYS = 45
    CHECK_INS = 46
    CHECK_IN_TOTAL = 47
    MANAGER_LEVEL = 48
    RELIABILITY = 49
    ACCESSORY_PHASE = 51
    RETOUCH_TOTAL = 54
    ITEM_USED = 62
    IDOL_LIVES = 66
    IDOL_PVP_PLAYS = 67
    IDOL_PHOTOS = 68
    IDOL_FAN_EVENTS = 69
    IDOL_REFRESHES = 71
    IDOL_TALKS = 76
    IDOL_CARD_LEVELS = 77
    IDOL_CARD_STARS = 78
    IDOL_SKILL_LEVELS = 79
    IDOL_CONTEST_SCORE = 80
    IDOL_PVP_SCORE = 81
    ALL_MAIN_CLEARS = 82
    ALL_TOWER_CLEARS = 83
    ONE_TOWER_CLEARS = 84
    DREAM_AREAS = 1601
    DREAM_CLEARS = 1603
    DREAM_LEVEL = 1605
    DREAM_SEASON_LEVEL = 1606
    IDOL_PRESENTS = 2301
    PRESENTS = 2302


MAIN, CONTEST, DAILY, TOWER, SUB_TOWER = range(1, 6)  # AreaType


class Source(NamedTuple):
    """Which events count: the field with the number, the field that names whose they are, and one kind of area."""

    event: str
    field: str = ""  # Empty counts each event once.
    owner: str = ""
    area: int = 0


# Every event adds to these, for the targets of the mission when the source has an owner,
COUNTED = {
    Kind.CONTEST_CLEARS: Source("live_clear", "count", area=CONTEST),
    Kind.DAILY_CLEARS: Source("live_clear", "count", area=DAILY),
    Kind.PVP_WINS: Source("pvp_win", "count"),
    Kind.LIVE_CLEARS: Source("live_clear", "count"),
    Kind.CARD_LEVEL_UPS: Source("card_level_up", "levels"),
    Kind.SKILL_LEVEL_UPS: Source("skill_level_up", "levels"),
    Kind.STAR_UPS: Source("card_rarity_up", "levels"),
    Kind.PHOTO_LEVEL_UPS: Source("photo_level_up", "count"),
    Kind.PHOTO_REROLLS: Source("photo_reroll", "count"),
    Kind.ACCESSORY_FUSIONS: Source("accessory_fusion", "count"),
    Kind.PHOTO_SHOTS: Source("photo_shoot", "count"),
    Kind.GOLD: Source("gold_gain", "count"),
    Kind.PVP_PLAYS: Source("pvp_play", "count"),
    Kind.CHECK_INS: Source("guild_check_in", "count"),
    Kind.ITEM_USED: Source("item_used", "count", "item_id"),
    Kind.IDOL_LIVES: Source("live_clear", "count", "character_ids"),
    Kind.IDOL_PVP_PLAYS: Source("pvp_play", "count", "character_ids"),
    Kind.IDOL_PHOTOS: Source("photo_shoot", "count", "character_ids"),
    Kind.IDOL_FAN_EVENTS: Source("fan_event_start", "", "character_ids"),
    Kind.IDOL_REFRESHES: Source("refresh_start", "", "character_ids"),
    Kind.DREAM_AREAS: Source("dream_generate", "count"),
    Kind.DREAM_CLEARS: Source("dream_clear", "count"),
    Kind.IDOL_PRESENTS: Source("company_present", "count", "character_id"),
    Kind.PRESENTS: Source("company_present", "count"),
}
# and the best event counts for these.
REACHED = {
    Kind.IDOL_CONTEST_SCORE: Source("live_clear", "score", "character_ids", CONTEST),
    Kind.IDOL_PVP_SCORE: Source("pvp_play", "score", "character_ids"),
    Kind.DREAM_LEVEL: Source("dream_clear", "level"),
    Kind.DREAM_SEASON_LEVEL: Source("dream_clear", "level"),
}
_ALWAYS_SENT = ("live_clear", "card_level_up", "card_rarity_up", "skill_level_up", "gold_gain")
# Hidden until a feature names the event in ``emits``,
NEEDS_EVENT = {
    **{kind: source.event for table in (COUNTED, REACHED) for kind, source in table.items()
       if source.event not in _ALWAYS_SENT},
    Kind.PHOTO_LEVEL: "photo_shoot", Kind.PHOTO_TOTAL: "photo_shoot", Kind.JOB_LEVEL: "job_finish",
    Kind.RETOUCH_TOTAL: "photo_retouch", Kind.STAFF_TOTAL: "staff_train", Kind.CHECK_IN_TOTAL: "guild_check_in",
}
# or opens these quests with ``areas``.
NEEDS_AREA = {
    Kind.CONTEST_CLEARS: CONTEST, Kind.CONTEST_SCORES: CONTEST, Kind.IDOL_CONTEST_SCORE: CONTEST,
    Kind.DAILY_CLEARS: DAILY, Kind.ALL_TOWER_CLEARS: TOWER, Kind.ONE_TOWER_CLEARS: SUB_TOWER,
}
# The snapshot has one number for each target of these, and one number at all for the other ones.
_BY_TARGET = frozenset((Kind.RELIABILITY, Kind.IDOL_TALKS, Kind.IDOL_CARD_LEVELS, Kind.IDOL_CARD_STARS,
                        Kind.IDOL_SKILL_LEVELS, Kind.ONE_TOWER_CLEARS))
SHOWN = _BY_TARGET | {
    Kind.LOGIN_DAYS, Kind.MAIN_CLEARS, Kind.CARD_LEVEL, Kind.JOB_LEVEL, Kind.PHOTO_LEVEL, Kind.CONTEST_SCORES,
    Kind.ACCESSORY_RARITY, Kind.PHOTO_TOTAL, Kind.GOLD_TOTAL, Kind.STAFF_TOTAL, Kind.PROFILE, Kind.CHECK_IN_TOTAL,
    Kind.MANAGER_LEVEL, Kind.ACCESSORY_PHASE, Kind.RETOUCH_TOTAL, Kind.ALL_MAIN_CLEARS, Kind.ALL_TOWER_CLEARS}


def quests_of(catalog, kind: int) -> set[str]:
    """Every quest in the areas of one AreaType."""
    return {quest for area in catalog.rows("Area") if area["type"] == kind for quest in area["questIds"]}


class Moves:
    """What the events of an action since the last count bring, by mission kind and target."""

    def __init__(self, tx):
        catalog, self._sums, self._best = tx.context.catalog, Counter(), {}
        events, tx.counted = tx.events[tx.counted:], len(tx.events)
        for event in events:
            for table in (COUNTED, REACHED):
                for kind, source in table.items():
                    if source.event == event.name and (not source.area or source.area == self._place(catalog, event)):
                        self._add(table, kind, source, event.values)

    @staticmethod
    def _place(catalog, event) -> int:
        """AreaType of the quest of a live, or 0 for one that no master holds."""
        area = catalog.ids("Quest").get(event.values["quest_id"], {}).get("areaId")
        return catalog.ids("Area").get(area, {}).get("type", 0)

    def _add(self, table, kind, source, values):
        owners = values[source.owner] if source.owner else ""
        amount = values[source.field] if source.field else 1
        for owner in owners if type(owners) is tuple else (owners,):
            if table is COUNTED:
                self._sums[kind, owner] += amount
            else:
                self._best[kind, owner] = max(amount, self._best.get((kind, owner), 0))

    @property
    def kinds(self) -> set[int]:
        """The only kinds that these events can move."""
        return {kind for table in (self._sums, self._best) for kind, _owner in table}

    def value(self, kind: int, targets, saved: int) -> int:
        """The progress of a mission after these events, at least ``saved``."""
        table = COUNTED if kind in COUNTED else REACHED
        keys = [(kind, owner) for owner in (targets if table[kind].owner else ("",))]
        if table is COUNTED:
            return saved + sum(self._sums.get(key, 0) for key in keys)
        return max((saved, *(self._best.get(key, 0) for key in keys)))


class Shown:
    """The numbers that missions read from the snapshot, each collected when the first mission asks."""

    def __init__(self, snapshot, catalog, profile_set: bool):
        self._snapshot, self._catalog, self._profile_set, self._known = snapshot, catalog, profile_set, {}

    def value(self, kind: int, targets) -> int:
        if kind == Kind.MAIN_CLEARS:
            return sum(target in self._cleared for target in targets)
        if kind not in self._known:
            self._known[kind] = self._collect(kind)
        number = self._known[kind]
        return max((number.get(target, 0) for target in targets), default=0) if kind in _BY_TARGET else number

    @cached_property
    def _cleared(self) -> set[str]:
        return {row.questId for row in self._snapshot.quests if row.lastClearedTime > 0}

    def _owned(self, rows, name, table, key="id"):
        """Pairs of a saved row and its master row."""
        masters = self._catalog.ids(table) if key == "id" else {row[key]: row for row in self._catalog.rows(table)}
        return [(row, masters[getattr(row, name)]) for row in rows if getattr(row, name) in masters]

    def _collect(self, kind):
        snapshot, totals = self._snapshot, self._snapshot.totalCount
        match kind:
            case Kind.LOGIN_DAYS:
                return totals.loginCount
            case Kind.PHOTO_TOTAL:
                return totals.photoShootCount
            case Kind.GOLD_TOTAL:
                return totals.pointGoldAmount
            case Kind.STAFF_TOTAL:
                return totals.staffTrainCount
            case Kind.CHECK_IN_TOTAL:
                return totals.guildCheckInCount
            case Kind.RETOUCH_TOTAL:
                return totals.photoRetouchCount
            case Kind.PROFILE:
                return int(self._profile_set)
            case Kind.MANAGER_LEVEL:
                return snapshot.user.managerLevel
            case Kind.CARD_LEVEL:
                return max((card.level for card in snapshot.cards), default=0)
            case Kind.JOB_LEVEL:
                return max((row.activityLevel for row in snapshot.characters), default=0)
            case Kind.PHOTO_LEVEL:
                return max((photo.level for photo in snapshot.photos), default=0)
            case Kind.ACCESSORY_RARITY | Kind.ACCESSORY_PHASE:
                name = "rarity" if kind == Kind.ACCESSORY_RARITY else "limitBreakPhase"
                return max((master[name] for _row, master in self._owned(snapshot.accessories, "accessoryId", "Accessory")),
                           default=0)
            case Kind.CONTEST_SCORES:
                contests = quests_of(self._catalog, CONTEST)
                return sum(row.highestScore for row in snapshot.quests if row.questId in contests)
            case Kind.ALL_MAIN_CLEARS | Kind.ALL_TOWER_CLEARS:
                return len(self._cleared & quests_of(self._catalog, MAIN if kind == Kind.ALL_MAIN_CLEARS else TOWER))
            case Kind.ONE_TOWER_CLEARS:
                return {area["id"]: len(self._cleared.intersection(area["questIds"]))
                        for area in self._catalog.rows("Area") if area["type"] == SUB_TOWER}
            case Kind.RELIABILITY:
                return {row.characterId: row.reliability for row in snapshot.characters}
            case Kind.IDOL_TALKS:
                talks = self._owned(snapshot.homeTalks, "homeTalkId", "HomeTalk", "homeTalkId")
                return Counter(master["characterId"] for _row, master in talks)
            case Kind.IDOL_CARD_LEVELS | Kind.IDOL_CARD_STARS | Kind.IDOL_SKILL_LEVELS:
                return self._cards(kind)

    def _cards(self, kind) -> Counter:
        """Levels, stars or levels of the open skills of all cards of each idol, as the card screens show them."""
        result = Counter()
        for card, master in self._owned(self._snapshot.cards, "cardId", "Card"):
            result[master["characterId"]] += (
                card.level if kind == Kind.IDOL_CARD_LEVELS else card.rarity if kind == Kind.IDOL_CARD_STARS
                else sum(getattr(card, f"skillLevel{slot}") for slot in range(1, 5) if getattr(card, f"skillId{slot}")))
        return result
