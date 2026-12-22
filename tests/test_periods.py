"""Periods follow the calendar in Japan, and a used chance never comes back early."""
import pytest

from feature_kit import DAY, HOUR, NOON
from idoly_local.conditions import jst_week
from idoly_local.periods import Period, check_counters, jst_date, jst_time, next_start, number, use, used
from idoly_local.state import decode_feature, encode_feature

MIDNIGHT = NOON + 12 * HOUR  # Sunday 2027-01-17 00:00 JST


def test_the_calendar_of_japan():
    assert jst_date(NOON) == (2027, 1, 16) and jst_date(MIDNIGHT - 1) == (2027, 1, 16)
    assert jst_date(MIDNIGHT) == (2027, 1, 17) and jst_time(2027, 1, 16, 12) == NOON
    assert jst_time(2026, 13) == jst_time(2027, 1) and jst_time(2027, 0) == jst_time(2026, 12)
    assert jst_date(jst_time(2028, 3) - 1) == (2028, 2, 29)


@pytest.mark.parametrize("period,end", [
    (Period.HALF_DAY, NOON + 12 * HOUR), (Period.DAY, MIDNIGHT), (Period.WEEK, MIDNIGHT),
    (Period.MONTH, jst_time(2027, 2)), (Period.NEVER, 0)])
def test_a_period_ends_where_the_next_one_starts(period, end):
    assert next_start(period, NOON) == end
    if end:
        assert number(period, end - 1) == number(period, NOON) == number(period, end) - 1
        assert next_start(period, end) > end
    else:
        assert number(period, NOON) == number(period, NOON + 9999 * DAY) == 0


def test_shop_weeks_start_on_sunday_and_mission_weeks_on_monday():
    assert number(Period.WEEK, MIDNIGHT) == number(Period.WEEK, MIDNIGHT + 7 * DAY - 1)
    assert jst_week(MIDNIGHT) == jst_week(MIDNIGHT - 1) and next_start(Period.WEEK, MIDNIGHT) == MIDNIGHT + 7 * DAY


def test_december_ends_in_the_next_year():
    december = jst_time(2026, 12, 31, 23)
    assert next_start(Period.MONTH, december) == december + HOUR == jst_time(2027, 1)


def test_a_counter_starts_again_only_in_a_later_period():
    counters = {}
    assert used(counters, "gift", Period.DAY, NOON) == 0
    use(counters, "gift", Period.DAY, NOON)
    use(counters, "gift", Period.DAY, NOON, 2)
    assert used(counters, "gift", Period.DAY, NOON) == 3 == used(counters, "gift", Period.DAY, NOON - 5 * DAY)
    use(counters, "gift", Period.DAY, NOON - DAY)  # The clock went back: still today's count.
    assert used(counters, "gift", Period.DAY, NOON) == 4 and used(counters, "gift", Period.DAY, MIDNIGHT) == 0
    use(counters, "gift", Period.DAY, MIDNIGHT)
    assert used(counters, "gift", Period.DAY, MIDNIGHT) == 1
    use(counters, "once", Period.NEVER, NOON)
    assert used(counters, "once", Period.NEVER, NOON + 9999 * DAY) == 1
    check_counters(counters)
    check_counters(decode_feature(encode_feature({"counters": counters}))["counters"])
    for count in (0, -1, True, "1"):
        with pytest.raises(ValueError):
            use(counters, "gift", Period.DAY, NOON, count)


@pytest.mark.parametrize("counters", [None, [], {"": [1, 1]}, {"a": 1}, {"a": [1]}, {"a": [1, 0]}, {"a": [-1, 1]},
                                      {"a": [1, True]}, {"a": [1, "1"]}, {"a": [1, 1 << 31]}, {"a": [1, 1, 1]}])
def test_unknown_counters_are_refused(counters):
    with pytest.raises(ValueError):
        check_counters(counters)
