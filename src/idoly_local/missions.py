"""Mission list, progress, claims and the beginner missions of the ordinary account.

``settle`` runs at the end of every FeatureContext.mutate. It judges a mission
from the snapshot wherever the snapshot shows it, and adds ``tx.events`` for the
other actions, so the reply of an action already carries its mission rows. The
rules and their sources are in docs/missions-login-bonus.md; which event or
number moves which kind of mission is in mission_progress.py.

The missions of the VENUS office share the table and the claims, but have their
own screens. They stay asleep until a feature marks itself as the ``office``,
and ``Mission.List`` never shows them.
"""
from __future__ import annotations

from collections import Counter
from types import MappingProxyType
from typing import NamedTuple

from .conditions import jst_day, jst_week
from .feature_context import Feature, MissionPeriod
from .grants import write_results
from .mission_progress import COUNTED, NEEDS_AREA, NEEDS_EVENT, REACHED, SHOWN, Kind, Moves, Shown
from .rpc import RpcCode, RpcFailure

_LIST, _RECEIVE, _EVENT = "/api.Mission/List", "/api.Mission/Receive", "/api.Mission/Event"
_BEGINNER = "event-beginner-mission"
_DOCUMENT = "missions"

_DAILY, _WEEKLY, _NORMAL = 1, 2, 3
_ORDER = {_NORMAL: 0, _DAILY: 1, _WEEKLY: 2}
_PROGRESS, _CLEAR, _NOT_RECEIVED, _RECEIVED = 1, 2, 3, 4
_CLAIMABLE = (_CLEAR, _NOT_RECEIVED)

# The office counts its events at once, but looks at the snapshot only here: at the login and on its own
# screens. A thousand rows with their conditions would take too long for every action on a phone.
_REPORTS = ("/api.Home/Login", "/api.Company/", _RECEIVE)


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
    """One original mission; ``rewards`` maps each threshold, ascending, to its reward.

    ``office`` is None, or the idol it belongs to and its category on the screens of the office.
    """

    id: str
    category: int
    kind: int
    targets: tuple[str, ...]
    view: str
    event: str
    rewards: MappingProxyType
    office: tuple[str, int] | None = None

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
    office: dict[tuple[str, int], list[_Mission]]
    judged: tuple[_Mission, ...]
    reported: tuple[_Mission, ...]  # The part of ``judged`` that waits for ``_REPORTS``.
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
            return _Index({}, (), {}, (), (), {}, frozenset())
        features = context.features
        events = {"", _BEGINNER}.union(*(feature.mission_events for feature in features))
        has_office = any(feature.office for feature in features)
        for row in context.catalog.rows("Mission"):
            office = (row["companyEnjoyCharacterId"], row["companyEnjoyCharacterMissionCategoryType"]
                      or row["companyTrustMissionCategoryType"])
            if (row["categoryType"] not in _ORDER or row["eventMissionId"] not in events
                    or any(office) and not has_office):
                continue
            tiers = sorted((int(tier["threshold"]), tier["rewardSetId"]) for tier in row["progresses"])
            missions[row["id"]] = _Mission(
                row["id"], row["categoryType"], row["missionType"], tuple(row["targetIds"]), row["viewConditionId"],
                row["eventMissionId"], MappingProxyType(dict(tiers)), office if any(office) else None)

        emitted = {None}.union(*(feature.emits for feature in features))
        areas = {None}.union(*(feature.areas for feature in features))

        def supported(mission):
            if NEEDS_EVENT.get(mission.kind) not in emitted or NEEDS_AREA.get(mission.kind) not in areas:
                return False
            if mission.kind == Kind.MISSION_CLEARS:
                return any(child in missions and supported(missions[child]) for child in mission.targets)
            if mission.kind == Kind.CONDITION:
                return not any(context.conditions.unsupported(target) for target in mission.targets)
            return mission.kind in COUNTED or mission.kind in REACHED or mission.kind in SHOWN

        ordered = sorted(missions.values(), key=lambda mission: (_ORDER[mission.category], mission.id))
        known = [mission for mission in ordered if supported(mission)]
        parents, offices = {}, {}
        for mission in known:
            for child in mission.targets if mission.kind == Kind.MISSION_CLEARS else ():
                parents.setdefault(child, []).append(mission.id)
            if mission.office is not None:
                offices.setdefault(mission.office, []).append(mission)
        # A condition may read the missions before it, so conditions come last.
        judged = sorted((mission for mission in known if mission.kind != Kind.MISSION_CLEARS),
                        key=lambda mission: mission.kind == Kind.CONDITION)
        waits = [mission.office is not None and mission.kind in SHOWN for mission in judged]
        return _Index(missions, tuple(mission for mission in ordered if mission.office is None), offices,
                      tuple(mission for mission, wait in zip(judged, waits) if not wait),
                      tuple(mission for mission, wait in zip(judged, waits) if wait),
                      parents, frozenset(mission.id for mission in known))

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
        identity = tx.request.eventMissionId
        if identity != _BEGINNER and self._runner(identity) is None:
            _fail("this mission event is not supported", RpcCode.UNIMPLEMENTED)
        event = self._open_event(identity, tx.snapshot, tx.now_ms)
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

    def fill_office(self, tx, idol: str, category: int, target) -> None:
        """Append the visible office missions of one category: of an idol, or of the office for an empty ``idol``."""
        self._fill(tx, self._index.office.get((idol, category), ()), target)

    def _receive(self, tx):
        write_results(self.claim(tx, list(tx.request.missionIds)), tx.response.results)

    def claim(self, tx, identities: list[str]) -> list:
        """Pay these missions, office ones too, and return what was granted.

        One that does not fit into the account stays unclaimed; it is refused when none can be paid.
        """
        if not identities or len(set(identities)) != len(identities):
            _fail("different mission identities are required", RpcCode.INVALID_ARGUMENT)
        if any(identity not in self._index.missions for identity in identities):
            _fail("unknown mission", RpcCode.INVALID_ARGUMENT)
        document, rows = self._levels(tx), _rows(tx.snapshot)
        self._reset(tx, rows)
        if any(identity not in rows or rows[identity].statusType not in _CLAIMABLE for identity in identities):
            # The game claims what its rows show. Only otherwise is it worth judging everything before the reward too.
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
        results = self.context.grants.grant(tx, accepted)
        self._count_clears(tx, document, rows, [mission.id for mission, row in claims if self._claim(tx, mission, row)])
        return results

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
        event = self._open_event(_BEGINNER, snapshot, self.context.now_ms()) if self._index.missions else None
        if event is not None and all(info.id != event.id for info in home.eventInfo.eventMissionInfos):
            home.eventInfo.eventMissionInfos.add(id=event.id, unlocked=event.unlocked, order=event.order)

    def _runner(self, identity):
        """The feature that runs a mission event, or None for the beginner missions and unknown ones."""
        return next((feature for feature in self.context.features if identity in feature.mission_events), None)

    def _open_event(self, identity, snapshot, now_ms):
        """A mission event while its feature, or else its original condition, shows it; None otherwise."""
        row, runner = self.context.catalog.ids("EventMission").get(identity), self._runner(identity)
        if row is None:
            return None
        if runner is not None:
            period = runner.mission_period(identity, snapshot, now_ms)
        else:
            satisfied = self.context.conditions.satisfied
            period = (MissionPeriod(0, satisfied(row["unlockConditionId"], snapshot, now_ms))
                      if satisfied(row["viewConditionId"], snapshot, now_ms) else None)
        if period is None:
            return None
        # The feature has decided the period, which the condition of the masters may call over.
        return _Event(identity, period.unlocked, row["order"],
                      tuple(name for name in row["missionIds"] if name in self._index.missions),
                      period.start_ms, row["viewConditionId"] if runner is not None else None)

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
        moves, shown = Moves(tx), Shown(tx.snapshot, self.context.catalog, document["profileSet"])
        idols, moved = {"", *(row.characterId for row in tx.snapshot.characters)}, moves.kinds | SHOWN | {Kind.CONDITION}
        cleared = []
        for mission in (*self._index.judged, *(self._index.reported if tx.path.startswith(_REPORTS) else ())):
            if mission.kind not in moved:
                continue
            row = rows.get(mission.id)
            saved = row.progress if row is not None else 0
            if mission.office is not None and mission.office[0] not in idols or row is not None and _finished(mission, row):
                continue
            if mission.kind == Kind.CONDITION:
                value = int(all(self.context.conditions.satisfied(target, tx.snapshot, tx.now_ms)
                                for target in mission.targets))
            elif mission.kind in SHOWN:
                value = shown.value(mission.kind, mission.targets)
            else:
                value = moves.value(mission.kind, mission.targets, saved)
            if value > saved and self._active(tx, document, mission) and self._advance(tx, mission, rows, value):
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
        """Start the missions of an earlier day, week or event period again; an unclaimed reward is lost."""
        for row in rows.values():
            mission = self._index.missions.get(row.missionId)
            if mission is None or mission.category == _NORMAL and (
                    not mission.event or self._runner(mission.event) is None):
                continue
            if mission.event:
                event = self._open_event(mission.event, tx.snapshot, tx.now_ms)
                expired = event is not None and row.lastUpdateTime < event.start_ms
            else:
                period = jst_day if mission.category == _DAILY else jst_week
                expired = period(row.lastUpdateTime) < period(tx.now_ms)
            fresh = (mission.first, 0, _PROGRESS)
            if expired and (row.currentThreshold, row.progress, row.statusType) != fresh:
                row.currentThreshold, row.progress, row.statusType = fresh
                row.lastUpdateTime = tx.now_ms
                tx.touch(row)

    def _active(self, tx, document, mission) -> bool:
        level = {_DAILY: document["dailyLevel"], _WEEKLY: document["weeklyLevel"]}.get(mission.category)
        if mission.event:
            event = self._open_event(mission.event, tx.snapshot, tx.now_ms)
            if event is None or mission.view == event.view:
                return event is not None
        return self.context.conditions.satisfied(mission.view, tx.snapshot, tx.now_ms, manager_level=level)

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
    start_ms: int
    view: str | None  # The view condition that a running feature replaces.


def _rows(snapshot) -> dict:
    return {row.missionId: row for row in snapshot.missions}


def _finished(mission, row) -> bool:
    """True when no further progress could change the row."""
    return row.progress >= mission.last and (row.statusType == _NOT_RECEIVED or row.statusType == _RECEIVED
                                             and row.currentThreshold == mission.last)


def _readable(mission, row) -> bool:
    """False for a saved row that does not fit these masters; it is left alone."""
    return row.currentThreshold in mission.rewards and _PROGRESS <= row.statusType <= _RECEIVED and row.progress >= 0
