"""Idle lessons of the ordinary account: the clock, claims and the two-hour boost.

Official captures fix the rewards of ten seconds for two main areas, the
twelve-hour window and the boost counter. No master table holds the rates of the
other areas, so ``area_rates`` is a local policy; see docs/lesson-area-rates.md.
The clock carries its own area and rates. It pays at those rates until ``_follow``
restarts it for the area that the account has reached. Campaign bonuses, drops and
level-assist points are not reproduced. Tutorial.ReceiveLessonReward is a separate
fixed one-time transaction.
"""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

from google.protobuf import message_factory
from google.protobuf.message import DecodeError

from .conditions import jst_day
from .feature_context import Feature, FeatureContext
from .gameplay import Gameplay
from .grants import GOLD, ITEM, MANAGER_EXP, STONE, Resource
from .home_talk import draw_talks
from .rpc import RpcCode, RpcFailure
from .tutorial_progression import _number


_RECEIVE = "/api.Activity/ReceiveLessonReward"
_PROMOTE = "/api.Activity/PromoteLesson"
_PIECES = "item-card_enhance"
_BOOST_ITEM = 1007
_WINDOW_MS = 12 * 60 * 60 * 1000
_STEP_MS = 10000
_MAX_RATE = ((1 << 31) - 1) // (_WINDOW_MS // _STEP_MS)
_FIRST_AREA, _TENTH_AREA = (5, 8, 3), (51, 35, 29)
_KINDS = ((GOLD, ""), (MANAGER_EXP, ""), (ITEM, _PIECES))
_RATE_FIELDS = ("stepRewardGold", "stepRewardManagerExp", "stepRewardCardEnhanceItem")
_AMOUNT_FIELDS = ("rewardGoldAmount", "rewardManagerExpAmount", "rewardCardEnhanceItemAmount")


def _fail(message, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, message)


def area_rates(catalog, area_id):
    """Gold, manager EXP and lesson pieces of ten seconds in one main area.

    Areas 1 and 10 are captured. Local policy: areas 2 to 9 lie on the line
    between them, and later areas keep the rates of area 10.
    """
    numbers = {row["id"]: number for number, row in enumerate(catalog.main_areas(), 1)}
    if area_id not in numbers:
        _fail("Local lesson catalog has no such main area")
    if catalog.setting().get("secondsPerActivityLessonStep") != _STEP_MS // 1000:
        _fail("Local ordinary lesson step duration is unsupported")
    passed = min(numbers[area_id], 10) - 1
    return tuple(low + (high - low) * passed // 9 for low, high in zip(_FIRST_AREA, _TENTH_AREA))


def _start(clock, now, area, rates):
    clock.lastReceiveTime = _number(now, "lesson timestamp", positive=True)
    clock.maxRewardTime = _number(now + _WINDOW_MS, "lesson window", positive=True)
    clock.currentAreaId = area
    for name, rate in zip(_RATE_FIELDS, rates):
        setattr(clock, name, rate)
    return clock


def _rates(clock):
    return tuple(getattr(clock, name) for name in _RATE_FIELDS)


def _read(kind, raw):
    """Parse a stored clock. Its area and rates may differ from today's."""
    try:
        clock = kind.FromString(raw)
    except DecodeError:
        _fail("Stored local lesson clock is malformed")
    anchor = _number(clock.lastReceiveTime, "lesson timestamp", positive=True)
    if (not clock.currentAreaId or clock.maxRewardTime != anchor + _WINDOW_MS
            or any(not 0 < rate <= _MAX_RATE for rate in _rates(clock)) or clock.dailyPromoteCount
            or any(getattr(clock, name) for name in _AMOUNT_FIELDS)):
        _fail("Stored local lesson clock uses an unsupported policy")
    return clock


def _pending(clock, now):
    """A copy of the clock with the rewards that wait for a claim, and their steps."""
    # A wall-clock rollback never moves the anchor backwards or creates rewards.
    steps = max(0, min(now, clock.maxRewardTime) - clock.lastReceiveTime) // _STEP_MS
    result = type(clock)()
    result.CopyFrom(clock)
    for name, rate in zip(_AMOUNT_FIELDS, _rates(clock)):
        setattr(result, name, steps * rate)
    return result, steps


def _rewards(rates, steps):
    return [Resource(kind, identity, rate * steps) for (kind, identity), rate in zip(_KINDS, rates)]


def _follow(tx, clock):
    """Pay a clock of another area at its own rates and restart it for this one."""
    area = Gameplay._current_area(tx.context, tx.snapshot)
    rates = area_rates(tx.context.catalog, area)
    if clock.currentAreaId == area and _rates(clock) == rates:
        return clock
    steps = _pending(clock, tx.now_ms)[1]
    accepted = []
    for reward in _rewards(_rates(clock), steps) if steps else ():
        try:
            tx.context.grants.check(tx, [*accepted, reward])
        except RpcFailure:
            continue  # A full inventory must never refuse an area clear or a login.
        accepted.append(reward)
    if accepted:
        tx.context.grants.grant(tx, accepted)
    _start(clock, max(tx.now_ms, clock.lastReceiveTime), area, rates)
    tx.lesson = clock.SerializeToString()
    return clock


def check_lessons(document):
    """The lesson boosts used on one JST day; the clock itself has its own row."""
    if set(document) != {"version", "day", "boosts"} or document["version"] != 1:
        raise ValueError("Unknown lesson document")
    if any(type(document[name]) is not int or document[name] < 0 for name in ("day", "boosts")):
        raise ValueError("Invalid lesson document")


def _boosts_today(document, now):
    # A clock set back to an earlier day must not bring back the free boost.
    return document["boosts"] if document is not None and document["day"] >= jst_day(now) else 0


class LessonClock(Feature):
    """Follows main-area changes in the transaction that commits them."""

    documents = MappingProxyType({"lessons": check_lessons})

    def on_login(self, tx, login):
        # HomeTalks is no feature object, so its login step runs here.
        draw_talks(tx)

    def settle(self, tx):
        raw = tx.lesson
        if raw is None:
            return
        try:
            clock = _read(OrdinaryLessons.clock_type(tx.context.schema), raw)
        except RpcFailure:
            return  # Home and the lesson RPCs report it; other actions still work.
        _follow(tx, clock)


class _TutorialPreview(Exception):
    """Roll back the State transaction before returning an unsaved preview."""


class OrdinaryLessons:
    """Keep Home previews, claims and boosts on one atomic clock per profile."""

    def __init__(self, schema, state, profile, master_dir: Path | None = None, *, features=None):
        self.schema, self.state, self.profile = schema, state, profile
        self.master_dir = Path(master_dir) if master_dir is not None else None
        self.features = features if features is not None else FeatureContext(schema, state, profile, self.master_dir)
        self.catalog = self.features.catalog

    @staticmethod
    def clock_type(schema):
        field = schema.response_type(_RECEIVE).DESCRIPTOR.fields_by_name["progress"]
        return message_factory.GetMessageClass(field.message_type)

    def _progress_type(self):
        return self.clock_type(self.schema)

    @staticmethod
    def _finished(snapshot):
        rows = [row for row in snapshot.tutorials if row.tutorialType == 1]
        if len(rows) > 1:
            _fail("Local opening tutorial state is ambiguous")
        return len(rows) == 1 and rows[0].step >= 150

    def _new(self, now, area):
        return _start(self._progress_type()(), now, area, area_rates(self.catalog, area))

    def progress(self, current_area_id):
        """Return pending rewards for Home.Enter without granting them.

        Before the opening tutorial finishes, the displayed zero-reward clock
        is not saved. The first post-tutorial access starts at local now, so an
        upgrade or imported last-login timestamp never creates a backfill. A
        clock that still belongs to an earlier area is shown as it is: Home
        always opens, and the next action or claim pays it and moves it on.
        """
        now = _number(self.features.now_ms(), "lesson timestamp", positive=True)
        result = None

        def update(snapshot_raw, lesson_raw):
            nonlocal result
            snapshot = self.features.glance(snapshot_raw)
            if not self._finished(snapshot):
                raise _TutorialPreview()
            clock = (self._new(now, Gameplay._current_area(self, snapshot)) if lesson_raw is None
                     else _read(self._progress_type(), lesson_raw))
            result, _ = _pending(clock, now)
            return snapshot_raw, clock.SerializeToString()

        try:
            self.state.mutate_lesson_snapshot(self.profile, self.schema.fingerprint, update)
        except _TutorialPreview:
            return self._new(now, current_area_id)
        except ValueError:
            _fail("Local lesson state cannot be updated with this schema")
        result.dailyPromoteCount = _boosts_today(self.features.document("lessons"), now)
        return result

    def _open(self, tx):
        """The stored clock, or one that starts now; only after the tutorial."""
        if not self._finished(tx.snapshot):
            _fail("Finish the opening tutorial before receiving ordinary lesson rewards")
        _number(tx.now_ms, "lesson timestamp", positive=True)
        raw = tx.lesson
        if raw is not None:
            return _read(self._progress_type(), raw)
        clock = self._new(tx.now_ms, Gameplay._current_area(tx.context, tx.snapshot))
        tx.lesson = clock.SerializeToString()
        return clock

    @staticmethod
    def _answer(tx, rewards, clock):
        for row in rewards:
            tx.response.rewards.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)
        tx.response.progress.CopyFrom(_pending(clock, tx.now_ms)[0])
        tx.response.progress.dailyPromoteCount = _boosts_today(tx.load("lessons"), tx.now_ms)
        # Retry replies echo today's authoritative values, not the first claim's
        # totals. This also repairs a client that lost that first reply.
        tx.touch(tx.snapshot.user, tx.snapshot.totalCount,
                 *(row for row in tx.snapshot.points if row.pointType == 1),
                 *(row for row in tx.snapshot.items if row.itemId == _PIECES and row.expiredTime == 0))

    def _receive(self, tx):
        clock = self._open(tx)
        steps = _pending(clock, tx.now_ms)[1]
        rewards = _rewards(_rates(clock), steps) if steps else ()
        if rewards:
            tx.context.grants.grant(tx, rewards)
            # Advance against all elapsed time, not only the paid window. Excess
            # idle time is discarded; only the sub-step remainder survives, which
            # keeps repeated claims from bypassing the cap.
            elapsed = (tx.now_ms - clock.lastReceiveTime) // _STEP_MS * _STEP_MS
            _start(clock, clock.lastReceiveTime + elapsed, clock.currentAreaId, _rates(clock))
            tx.lesson = clock.SerializeToString()
        self._answer(tx, rewards, _follow(tx, clock))

    def _promote(self, tx):
        clock = _follow(tx, self._open(tx))
        setting = self.catalog.setting()
        free, limit, stones, hours = (
            _number(setting.get("activityLessonPromote" + name), "lesson boost", positive=True)
            for name in ("FreeLimitCount", "LimitCount", "RequiredStoneAmount", "EffectHours"))
        document = tx.load("lessons")
        used, item = _boosts_today(document, tx.now_ms), tx.request.useItemId
        if tx.request.isFree and item:
            _fail("A free lesson boost uses no item", RpcCode.INVALID_ARGUMENT)
        if tx.request.isFree and used >= free:
            _fail("The free lesson boost of today is already used")
        if not tx.request.isFree and used < free:
            _fail("The free lesson boost of today comes first")
        if item:
            # Original help text: the drink does not count towards the daily limit.
            master = self.catalog.ids("Item", required=True).get(item)
            if master is None or master.get("type") != _BOOST_ITEM or master.get("value") != hours * 60:
                _fail("Unknown lesson boost item", RpcCode.INVALID_ARGUMENT)
            tx.context.grants.consume(tx, [Resource(ITEM, item, 1)])
        else:
            if used >= limit:
                _fail("No lesson boost is left for today")
            if not tx.request.isFree:
                tx.context.grants.consume(tx, [Resource(STONE, "", stones)])
            day = max(jst_day(tx.now_ms), document["day"] if document else 0)
            tx.store("lessons", {"version": 1, "day": day, "boosts": used + 1})
        rewards = _rewards(_rates(clock), hours * 3_600_000 // _STEP_MS)
        tx.context.grants.grant(tx, rewards)
        self._answer(tx, rewards, clock)

    def handle(self, path, plain, request_id=None):
        if path not in (_RECEIVE, _PROMOTE) or self.master_dir is None or path not in self.schema.methods:
            return None
        if self.features.media_mode:
            _fail("The media account has no lesson rewards")
        if path == _RECEIVE:
            # Repeating a claim is safe: it finds an empty clock.
            return self.features.mutate(path, plain, self._receive)
        return self.features.mutate(path, plain, self._promote, request_id=request_id, receipt=True)
