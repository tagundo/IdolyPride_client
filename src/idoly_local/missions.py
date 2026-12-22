"""Mission list, progress, claims and the beginner missions of the ordinary account.

``settle`` runs at the end of every FeatureContext.mutate. It judges a mission
from the snapshot wherever the snapshot shows it, and adds ``tx.events`` for the
other actions, so the reply of an action already carries its mission rows. The
rules and their sources are in docs/missions-login-bonus.md.
"""
from __future__ import annotations

from collections import Counter
from types import MappingProxyType
from typing import NamedTuple

from .conditions import jst_day, jst_week
from .feature_context import Feature
from .grants import write_results
from .rpc import RpcCode, RpcFailure

_LIST, _RECEIVE, _EVENT = "/api.Mission/List", "/api.Mission/Receive", "/api.Mission/Event"
_BEGINNER = "event-beginner-mission"
_DOCUMENT = "missions"

_DAILY, _WEEKLY, _NORMAL = 1, 2, 3
_ORDER = {_NORMAL: 0, _DAILY: 1, _WEEKLY: 2}
_PROGRESS, _CLEAR, _NOT_RECEIVED, _RECEIVED = 1, 2, 3, 4
_CLAIMABLE = (_CLEAR, _NOT_RECEIVED)

# MissionType numbers of the client. An event adds to the first group.
_COUNTED = {11: ("live_clear", "count"), 12: ("card_level_up", "levels"),
            14: ("skill_level_up", "levels"), 21: ("card_rarity_up", "levels"),
            28: ("accessory_fusion", "count"), 33: ("photo_shoot", "count")}
# The snapshot shows these.
_LOGIN_DAYS, _CONDITION, _MAIN_CLEARS, _CARD_LEVEL, _ACCESSORY_RARITY = 2, 4, 5, 13, 29
_GOLD_TOTAL, _PROFILE, _MANAGER_LEVEL, _RELIABILITY = 36, 40, 48, 49
_PHOTO_LEVEL, _PHOTO_TOTAL = 24, 34
_SHOWN = (_LOGIN_DAYS, _CONDITION, _MAIN_CLEARS, _CARD_LEVEL, _ACCESSORY_RARITY, _GOLD_TOTAL, _PROFILE,
          _MANAGER_LEVEL, _RELIABILITY, _PHOTO_LEVEL, _PHOTO_TOTAL)
# These stay hidden, as nothing could move them, until a feature names the event in ``emits``.
_NEEDS = {28: "accessory_fusion", 33: "photo_shoot", _PHOTO_LEVEL: "photo_shoot", _PHOTO_TOTAL: "photo_shoot"}
# Counts tiers cleared by the missions it names.
_MISSION_CLEARS = 3


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local mission: " + reason)


def check_missions(document):
    """Accept only the document that this version writes."""
    numbers = ("version", "day", "dailyLevel", "week", "weeklyLevel")
    if (set(document) != {*numbers, "profileSet"} or type(document["profileSet"]) is not bool
            or any(type(document[name]) is not int or document[name] < 0 for name in numbers)
            or document["version"] != 1):
        raise ValueError("unknown mission document")


def _empty():
    return {"version": 1, "day": 0, "dailyLevel": 0, "week": 0, "weeklyLevel": 0, "profileSet": False}


class _Mission(NamedTuple):
    """One original mission; ``rewards`` maps each threshold, ascending, to its reward."""

    id: str
    category: int
    kind: int
    targets: tuple[str, ...]
    view: str
    event: str
    rewards: MappingProxyType

    @property
    def first(self) -> int:
        return next(iter(self.rewards))

    @property
    def last(self) -> int:
        return max(self.rewards)


class _Index(NamedTuple):
    """The masters in the orders this module needs, built once."""

    missions: dict[str, _Mission]
    listed: tuple[_Mission, ...]
    judged: tuple[_Mission, ...]
    parents: dict[str, list[str]]
    supported: frozenset[str]  # What some action or state of this server can move.


class Missions(Feature):
    """Stays off, like an older server, when the schema or payload lacks missions."""

    documents = {_DOCUMENT: check_missions}
    # Any edit counts; which one the original counts is not known.
    observes = frozenset("/api.Profile/Update" + name for name in (
        "Background", "Birthday", "BuddyCard", "Decoration", "Emblem", "FavoriteCharacters", "Layout",
        "Message", "Name"))

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None

    @property
    def _index(self) -> _Index:
        if self._loaded is None:
            self._loaded = self._load()
        return self._loaded

    def _load(self) -> _Index:
        context, missions = self.context, {}
        if _RECEIVE not in context.schema.methods or not context.catalog.available(
                "Mission", "Condition", "EventMission"):
            return _Index({}, (), (), {}, frozenset())
        for row in context.catalog.rows("Mission"):
            if (row["categoryType"] not in _ORDER or row["eventMissionId"] not in ("", _BEGINNER)
                    or row["companyEnjoyCharacterId"] or row["companyEnjoyCharacterMissionCategoryType"]
                    or row["companyTrustMissionCategoryType"]):
                continue
            tiers = sorted((int(tier["threshold"]), tier["rewardSetId"]) for tier in row["progresses"])
            missions[row["id"]] = _Mission(
                row["id"], row["categoryType"], row["missionType"], tuple(row["targetIds"]),
                row["viewConditionId"], row["eventMissionId"], MappingProxyType(dict(tiers)))

        emitted = {None}.union(*(feature.emits for feature in context.features))

        def supported(mission):
            if _NEEDS.get(mission.kind) not in emitted:
                return False
            if mission.kind == _MISSION_CLEARS:
                return any(child in missions and supported(missions[child]) for child in mission.targets)
            if mission.kind == _CONDITION:
                return not any(context.conditions.unsupported(target) for target in mission.targets)
            return mission.kind in _COUNTED or mission.kind in _SHOWN

        listed = sorted(missions.values(), key=lambda mission: (_ORDER[mission.category], mission.id))
        known = [mission for mission in listed if supported(mission)]
        parents = {}
        for mission in known:
            for child in mission.targets if mission.kind == _MISSION_CLEARS else ():
                parents.setdefault(child, []).append(mission.id)
        # A condition may read the missions before it, so conditions come last.
        judged = sorted((mission for mission in known if mission.kind != _MISSION_CLEARS),
                        key=lambda mission: mission.kind == _CONDITION)
        return _Index(missions, tuple(listed), tuple(judged), parents, frozenset(mission.id for mission in known))

    # Requests

    def handle(self, path, plain, request_id):
        if path not in (_LIST, _RECEIVE, _EVENT) or not self._index.missions:
            return None
        if path == _LIST:
            return self.context.mutate(path, plain, self._list)
        if path == _EVENT:
            return self.context.mutate(path, plain, self._event)
        return self.context.mutate(path, plain, self._receive, request_id=request_id, receipt=True)

    def _list(self, tx):
        self.settle(tx)
        self._fill(tx, [mission for mission in self._index.listed if not mission.event], tx.response.userMissions)

    def _event(self, tx):
        if tx.request.eventMissionId != _BEGINNER:
            _fail("this mission event is not supported", RpcCode.UNIMPLEMENTED)
        event = self._beginner(tx.snapshot, tx.now_ms)
        if event is None:
            _fail("this mission event is not open")
        self.settle(tx)
        tx.response.info.id, tx.response.info.unlocked = event.id, event.unlocked
        self._fill(tx, [self._index.missions[identity] for identity in event.missions], tx.response.info.userMissions)

    def _fill(self, tx, missions, target):
        """Append the visible missions; a row without progress is not saved yet."""
        document, rows = tx.load(_DOCUMENT), _rows(tx.snapshot)
        for mission in missions:
            row = rows.get(mission.id)
            if not self._visible(tx, document, mission, row):
                continue
            if row is not None:
                target.add().CopyFrom(row)
            else:
                target.add(missionId=mission.id, currentThreshold=mission.first, statusType=_PROGRESS,
                           lastUpdateTime=tx.now_ms)

    def _receive(self, tx):
        identities = list(tx.request.missionIds)
        if not identities or len(set(identities)) != len(identities):
            _fail("different mission identities are required", RpcCode.INVALID_ARGUMENT)
        if any(identity not in self._index.missions for identity in identities):
            _fail("unknown mission", RpcCode.INVALID_ARGUMENT)
        self.settle(tx)
        document, rows = tx.load(_DOCUMENT), _rows(tx.snapshot)
        accepted, claims, failure = [], [], None
        for identity in identities:
            mission, row = self._index.missions[identity], rows.get(identity)
            try:
                if (row is None or row.statusType not in _CLAIMABLE
                        or not self._visible(tx, document, mission, row)):
                    _fail("there is no reward to receive")
                reward = self.context.grants.resources(mission.rewards[row.currentThreshold])
                self.context.grants.check(tx, [*accepted, *reward])
            except RpcFailure as refused:
                # The others may still be paid; this one stays unclaimed.
                failure = failure or refused
                continue
            accepted.extend(reward)
            claims.append((mission, row))
        if not claims:
            raise failure
        write_results(self.context.grants.grant(tx, accepted), tx.response.results)
        self._count_clears(tx, document, rows, [mission.id for mission, row in claims if self._claim(tx, mission, row)])

    @staticmethod
    def _claim(tx, mission, row) -> bool:
        """Finish one tier and show the next one; True when that is cleared already."""
        following = next((tier for tier in mission.rewards if tier > row.currentThreshold), None)
        if following is None:
            row.statusType = _RECEIVED
        else:
            row.currentThreshold = following
            row.statusType = _CLEAR if row.progress >= following else _PROGRESS
        tx.touch(row)
        return row.statusType == _CLEAR

    # Home

    def on_login(self, tx, login):
        # Before any other feature can raise the level that selects the missions.
        if self._index.missions:
            self._levels(tx)

    def fill_home(self, home, snapshot):
        event = self._beginner(snapshot, self.context.now_ms()) if self._index.missions else None
        if event is not None and all(info.id != event.id for info in home.eventInfo.eventMissionInfos):
            home.eventInfo.eventMissionInfos.add(id=event.id, unlocked=event.unlocked, order=event.order)

    def _beginner(self, snapshot, now_ms):
        """The beginner event while its original condition shows it, else None."""
        conditions = self.context.conditions
        row = self.context.catalog.ids("EventMission").get(_BEGINNER)
        if row is None or not conditions.satisfied(row["viewConditionId"], snapshot, now_ms):
            return None
        return _Event(row["id"], conditions.satisfied(row["unlockConditionId"], snapshot, now_ms), row["order"],
                      tuple(identity for identity in row["missionIds"] if identity in self._index.missions))

    # Progress

    def observe(self, path):
        if not self._index.missions:
            return
        document = self.context.document(_DOCUMENT)
        if document is None or not document["profileSet"]:
            self.context.note(_DOCUMENT, lambda saved: {**(saved or _empty()), "profileSet": True})

    def settle(self, tx):
        if not self._index.missions:
            return
        document = self._levels(tx)
        rows = _rows(tx.snapshot)
        self._reset(tx, rows)
        counted = {kind: sum(event.values[field] for event in tx.events if event.name == name)
                   for kind, (name, field) in _COUNTED.items()}
        shown = self._shown(tx.snapshot, document)
        cleared = []
        for mission in self._index.judged:
            saved = rows[mission.id].progress if mission.id in rows else 0
            if mission.kind in _COUNTED:
                if not counted[mission.kind]:
                    continue
                value = saved + counted[mission.kind]
            else:
                value = self._value(tx, mission, shown)
                if value <= saved:
                    continue
            if self._active(tx, document, mission) and self._advance(tx, mission, rows, value):
                cleared.append(mission.id)
        self._count_clears(tx, document, rows, cleared)

    def _levels(self, tx) -> dict:
        """Keep the manager level of the first visit of this day and this week."""
        document = tx.load(_DOCUMENT)
        now = dict(document or _empty())
        for period, number, level in (("day", jst_day(tx.now_ms), "dailyLevel"),
                                      ("week", jst_week(tx.now_ms), "weeklyLevel")):
            if now[period] < number:
                now[period], now[level] = number, tx.snapshot.user.managerLevel
        if now != document:
            tx.store(_DOCUMENT, now)
        return now

    def _reset(self, tx, rows):
        """Start expired daily and weekly missions again; an unclaimed reward is lost."""
        for row in rows.values():
            mission = self._index.missions.get(row.missionId)
            if mission is None or mission.category == _NORMAL:
                continue
            period = jst_day if mission.category == _DAILY else jst_week
            fresh = (mission.first, 0, _PROGRESS)
            if period(row.lastUpdateTime) < period(tx.now_ms) and (
                    row.currentThreshold, row.progress, row.statusType) != fresh:
                row.currentThreshold, row.progress, row.statusType = fresh
                row.lastUpdateTime = tx.now_ms
                tx.touch(row)

    def _shown(self, snapshot, document) -> dict:
        """Everything that missions read from the snapshot, collected once."""
        accessories = self.context.catalog.ids("Accessory")
        return {
            _LOGIN_DAYS: snapshot.totalCount.loginCount,
            _GOLD_TOTAL: snapshot.totalCount.pointGoldAmount,
            _MANAGER_LEVEL: snapshot.user.managerLevel,
            _CARD_LEVEL: max((card.level for card in snapshot.cards), default=0),
            _ACCESSORY_RARITY: max((accessories[row.accessoryId]["rarity"] for row in snapshot.accessories
                                    if row.accessoryId in accessories), default=0),
            _PROFILE: int(document["profileSet"]),
            _PHOTO_LEVEL: max((photo.level for photo in snapshot.photos), default=0),
            _PHOTO_TOTAL: snapshot.totalCount.photoShootCount,
            _MAIN_CLEARS: {row.questId for row in snapshot.quests if row.lastClearedTime > 0},
            _RELIABILITY: {row.characterId: row.reliability for row in snapshot.characters},
        }

    def _value(self, tx, mission, shown) -> int:
        if mission.kind == _CONDITION:
            return int(all(self.context.conditions.satisfied(target, tx.snapshot, tx.now_ms)
                           for target in mission.targets))
        if mission.kind == _MAIN_CLEARS:
            return sum(target in shown[_MAIN_CLEARS] for target in mission.targets)
        if mission.kind == _RELIABILITY:
            return max((shown[_RELIABILITY].get(target, 0) for target in mission.targets), default=0)
        return shown[mission.kind]

    def _active(self, tx, document, mission) -> bool:
        level = {_DAILY: document["dailyLevel"], _WEEKLY: document["weeklyLevel"]}.get(mission.category)
        return (self.context.conditions.satisfied(mission.view, tx.snapshot, tx.now_ms, manager_level=level)
                and (not mission.event or self._beginner(tx.snapshot, tx.now_ms) is not None))

    def _visible(self, tx, document, mission, row) -> bool:
        """Listed and claimable: open now, and moved by this server or by the account's past."""
        if row is None:
            return mission.id in self._index.supported and self._active(tx, document, mission)
        if not _readable(mission, row):
            return False
        # An imported account may still hold today's reward of another level band.
        return (self._active(tx, document, mission)
                or mission.category != _NORMAL and row.statusType in _CLAIMABLE)

    @staticmethod
    def _advance(tx, mission, rows, value) -> bool:
        """Raise a mission to ``value``; True when that clears the tier it shows."""
        row = rows.get(mission.id)
        if row is None:
            row = rows[mission.id] = tx.snapshot.missions.add(
                missionId=mission.id, currentThreshold=mission.first, statusType=_PROGRESS)
        elif not _readable(mission, row) or row.statusType == _RECEIVED and row.currentThreshold == mission.last:
            return False
        before = (row.currentThreshold, row.progress, row.statusType)
        row.progress = max(row.progress, min(value, mission.last))
        if row.statusType == _RECEIVED:
            row.currentThreshold = next(tier for tier in mission.rewards if tier > row.currentThreshold)
            row.statusType = _PROGRESS
        if row.statusType == _CLEAR:
            row.statusType = _NOT_RECEIVED
        elif row.statusType == _PROGRESS and row.progress >= row.currentThreshold:
            row.statusType = _CLEAR
        if (row.currentThreshold, row.progress, row.statusType) != before:
            row.lastUpdateTime = max(row.lastUpdateTime, tx.now_ms)
            tx.touch(row)
        return row.statusType == _CLEAR

    def _count_clears(self, tx, document, rows, cleared):
        """Add cleared tiers to the missions that count them, up to the last parent."""
        while cleared:
            totals = Counter(parent for child in cleared for parent in self._index.parents.get(child, ()))
            cleared = []
            for identity, amount in totals.items():
                mission = self._index.missions[identity]
                saved = rows[identity].progress if identity in rows else 0
                if self._active(tx, document, mission) and self._advance(tx, mission, rows, saved + amount):
                    cleared.append(identity)


class _Event(NamedTuple):
    id: str
    unlocked: bool
    order: int
    missions: tuple[str, ...]


def _rows(snapshot) -> dict:
    return {row.missionId: row for row in snapshot.missions}


def _readable(mission, row) -> bool:
    """False for a saved row that does not fit these masters; it is left alone."""
    return row.currentThreshold in mission.rewards and _PROGRESS <= row.statusType <= _RECEIVED and row.progress >= 0
