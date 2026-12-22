"""Periods that limit how often something can be done, and counters for them.

A period has a number that only grows. A counter keeps the number it was used in,
so a clock that is moved back never gives a used chance back. ``NEVER`` is a limit
for good. Everything changes at 00:00 JST, twice a day for ``HALF_DAY``.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import IntEnum

from .conditions import DAY_MS, HOUR_MS, JST_MS, jst_day

_JST = timezone(timedelta(milliseconds=JST_MS))
_HALF_DAY_MS = 12 * HOUR_MS
_LIMIT = 1 << 31


class Period(IntEnum):
    """ResetTimingType of the client, and the market's own half day."""

    HALF_DAY = 0
    DAY = 1
    WEEK = 2  # From Sunday, as shops count it. Weekly missions start on Monday: see jst_week.
    MONTH = 3
    NEVER = 4


def jst_date(now_ms: int) -> tuple[int, int, int]:
    """Calendar year, month and day in Japan."""
    now = datetime.fromtimestamp(now_ms // 1000, _JST)
    return now.year, now.month, now.day


def jst_time(year: int, month: int, day: int = 1, hour: int = 0) -> int:
    """Unix milliseconds of a time in Japan. ``month`` may be 0 or 13 for a neighbouring year."""
    year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
    return int(datetime(year, month, day, hour, tzinfo=_JST).timestamp()) * 1000


def number(period: Period, now_ms: int) -> int:
    """Which period of this kind it is; a later one has a higher number."""
    if period == Period.HALF_DAY:
        return (now_ms + JST_MS) // _HALF_DAY_MS
    if period == Period.DAY:
        return jst_day(now_ms)
    if period == Period.WEEK:
        return (jst_day(now_ms) + 4) // 7
    if period == Period.MONTH:
        year, month, _day = jst_date(now_ms)
        return year * 12 + month - 1
    return 0


def next_start(period: Period, now_ms: int) -> int:
    """When the next period starts, as the client's ``nextResetTime``; 0 for NEVER hides the timer."""
    following = number(period, now_ms) + 1
    if period == Period.HALF_DAY:
        return following * _HALF_DAY_MS - JST_MS
    if period == Period.DAY:
        return following * DAY_MS - JST_MS
    if period == Period.WEEK:
        return (following * 7 - 4) * DAY_MS - JST_MS
    if period == Period.MONTH:
        return jst_time(following // 12, following % 12 + 1)
    return 0


def used(counters: dict, identity: str, period: Period, now_ms: int) -> int:
    """How often ``identity`` was used in the current period."""
    saved, count = counters.get(identity, (0, 0))
    return count if saved >= number(period, now_ms) else 0


def use(counters: dict, identity: str, period: Period, now_ms: int, count: int = 1) -> None:
    """Count ``count`` more uses. The caller compares ``used`` with its limit first."""
    if type(count) is not int or count < 1:
        raise ValueError("A positive count is required")
    saved, before = counters.get(identity, (0, 0))[0], used(counters, identity, period, now_ms)
    counters[identity] = [max(saved, number(period, now_ms)), before + count]


def check_counters(counters) -> None:
    """Raise ValueError for anything ``use`` did not write; for the check of a feature document."""
    if type(counters) is not dict or any(
            not identity or type(row) is not list or len(row) != 2
            or any(type(value) is not int or not low <= value < _LIMIT for value, low in zip(row, (0, 1)))
            for identity, row in counters.items()):
        raise ValueError("unknown usage counters")
