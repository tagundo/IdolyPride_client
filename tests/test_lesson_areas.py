"""Lessons follow the main area, and the two-hour boost keeps its daily limits."""
import os

import pytest

from feature_kit import HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters
from idoly_local import lessons
from idoly_local.lessons import OrdinaryLessons, area_rates, check_lessons
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode

HOME, LOGIN = "/api.Home/Enter", "/api.Home/Login"
RECEIVE, PROMOTE = "/api.Activity/ReceiveLessonReward", "/api.Activity/PromoteLesson"
DRINK = "item-act_lesson-boost"
PIECES = "item-card_enhance"
FIRST, SECOND = "area-main-001", "area-main-002"


def tables(**setting):
    rows = masters()
    rows["Setting"][0].update({
        "secondsPerActivityLessonStep": 10, "activityLessonPromoteFreeLimitCount": 1,
        "activityLessonPromoteLimitCount": 5, "activityLessonPromoteRequiredStoneAmount": 50,
        "activityLessonPromoteEffectHours": 2, "homeTalkDrawTimesPerDay": 2} | setting)
    rows["Item"] += [{"id": DRINK, "type": 1007, "value": 120, "description": ""},
                     {"id": "item-short", "type": 1007, "value": 60, "description": ""}]
    return {name: rows[name] for name in ("Setting", "Item")}


def wallet(snapshot):
    snapshot.balance.freeBalance, snapshot.balance.paidBalance = 1000, 500
    snapshot.items.add(itemId=DRINK, amount=2)
    snapshot.points.add(pointType=1, amount=7)


@pytest.fixture
def kit(tmp_path):
    result = Kit(tmp_path, tables=tables(), edit=wallet)
    result.app = result.application()
    return result


def call(kit, path, request_id=None, **fields):
    """Ask the lesson handler itself, so that no login touches the database."""
    raw = kit.app.lessons.handle(path, kit.schema.request_type(path)(**fields).SerializeToString(), request_id)
    return kit.schema.response_type(path).FromString(raw)


def promote(kit, request_id, **fields):
    return call(kit, PROMOTE, str(request_id), **fields)


def clear(kit, area=FIRST, count=2):
    """Clear a whole area in one feature transaction, as a live does."""
    return kit.mutate(lambda tx: tx.touch(
        tx.snapshot.areas.add(areaId=area, clearQuestCount=count, lastClearedTime=tx.now_ms)), path="/api.Quest/Start")


def clock(kit):
    return OrdinaryLessons(kit.schema, kit.state, "player", kit.master)._progress_type().FromString(
        kit.state.lesson_progress("player")[0])


def rates(progress):
    return tuple(getattr(progress, name) for name in lessons._RATE_FIELDS)


def amounts(response):
    return [(row.resourceType, row.amount) for row in response.rewards]


def test_home_opens_at_every_clear_count_of_the_first_area_and_after_it(tmp_path):
    for count, area in ((0, FIRST), (1, FIRST), (2, SECOND)):
        (tmp_path / str(count)).mkdir()
        kit = Kit(tmp_path / str(count), tables=tables(),
                  edit=lambda snapshot: snapshot.areas.add(areaId=FIRST, clearQuestCount=count))
        home = kit.send(kit.application(), HOME)
        assert home.currentMainAreaId == home.lessonProgress.currentAreaId == area
        # An imported account starts now and gets no back pay.
        assert home.lessonProgress.lastReceiveTime == NOON and home.lessonProgress.rewardGoldAmount == 0
        assert rates(home.lessonProgress) == ((10, 11, 5) if area == SECOND else (5, 8, 3))


def test_an_area_clear_pays_the_waiting_time_at_the_old_rate_and_restarts_the_clock(kit):
    kit.send(kit.app, HOME)
    kit.now += HOUR + 9000
    before = kit.snapshot()
    reply = clear(kit)
    after, saved = kit.snapshot(), clock(kit)
    assert_reply_covers_changes(before, after, reply)
    assert (after.points[0].amount, after.totalCount.pointGoldAmount) == (7 + 360 * 5, 360 * 5)
    assert (after.user.managerExp, after.user.managerLevel) == (360 * 8, 3)
    assert next(row.amount for row in after.items if row.itemId == PIECES) == 360 * 3
    assert (saved.currentAreaId, saved.lastReceiveTime, rates(saved)) == (SECOND, kit.now, (10, 11, 5))
    home = kit.send(kit.app, HOME)
    assert home.currentMainAreaId == home.lessonProgress.currentAreaId == SECOND
    kit.now += 10000
    assert amounts(call(kit, RECEIVE)) == [(8, 10), (14, 11), (1, 5)]
    # The next actions find nothing left to settle.
    stored = kit.dump()
    kit.mutate(lambda tx: tx.touch(tx.snapshot.user))
    assert kit.dump() == stored


def test_an_area_clear_pays_at_most_the_twelve_hour_window(kit):
    kit.send(kit.app, HOME)
    kit.now += 30 * HOUR
    clear(kit)
    assert kit.snapshot().points[0].amount == 7 + 4320 * 5


def test_a_full_inventory_loses_the_overflow_but_never_refuses_the_area_clear(tmp_path):
    kit = Kit(tmp_path, tables=tables(goldLimit="100"), edit=wallet)
    kit.app = kit.application()
    kit.send(kit.app, HOME)
    kit.now += HOUR
    clear(kit)
    after = kit.snapshot()
    assert after.points[0].amount == 7 and after.totalCount.pointGoldAmount == 0
    assert after.user.managerExp == 360 * 8 and clock(kit).currentAreaId == SECOND
    # A claim is the player's own action, so it reports the limit and keeps the time.
    kit.now += HOUR
    kit.refused(RpcCode.FAILED_PRECONDITION, call, kit, RECEIVE)


def test_an_account_already_past_an_area_opens_home_and_the_next_login_moves_its_clock(kit):
    kit.send(kit.app, HOME)
    kit.now += HOUR

    def older_live(raw):
        snapshot = kit.schema.response_type(USER).FromString(raw)
        snapshot.areas.add(areaId=FIRST, clearQuestCount=2)
        return snapshot.SerializeToString()
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, older_live)
    home = kit.send(kit.app, HOME)
    assert home.currentMainAreaId == SECOND and home.lessonProgress.currentAreaId == FIRST
    assert home.lessonProgress.rewardGoldAmount == 1800 and rates(home.lessonProgress) == (5, 8, 3)
    kit.reopen()
    updated = kit.rpc(LOGIN).commonResponse.updatedData
    assert updated.points[0].amount == 1807 and clock(kit).currentAreaId == SECOND
    assert kit.send(kit.app, HOME).lessonProgress.rewardGoldAmount == 0


def test_a_clock_set_back_never_pays_the_same_time_twice(kit):
    kit.send(kit.app, HOME)
    kit.now += HOUR
    call(kit, RECEIVE)
    anchor, kit.now = kit.now, NOON
    clear(kit)
    assert clock(kit).lastReceiveTime == anchor and kit.snapshot().points[0].amount == 1807


def test_an_unreadable_clock_stays_visible_without_blocking_other_actions(kit):
    kit.send(kit.app, HOME)
    broken = [b"clock", b""]
    for field, value in (("stepRewardGold", 0), ("stepRewardGold", 1 << 30), ("maxRewardTime", 1),
                         ("currentAreaId", ""), ("rewardGoldAmount", 1), ("dailyPromoteCount", 1)):
        saved = clock(kit)
        setattr(saved, field, value)
        broken.append(saved.SerializeToString())
    clear(kit)
    for raw in broken:
        kit.state.mutate_lesson_snapshot("player", kit.schema.fingerprint, lambda snapshot, _clock: (snapshot, raw))
        kit.rpc(LOGIN)
        assert kit.state.lesson_progress("player")[0] == raw
        kit.refused(RpcCode.FAILED_PRECONDITION, call, kit, RECEIVE)
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.app.lessons.progress, SECOND)


def test_rates_meet_both_captured_areas_and_rise_between_them(tmp_path):
    areas = [{"id": f"area-{number:03}", "type": 1, "order": number, "questIds": []} for number in range(1, 13)]
    kit = Kit(tmp_path, tables=tables() | {"Area": areas})
    values = [area_rates(kit.context.catalog, row["id"]) for row in areas]
    assert values[0] == (5, 8, 3) and values[9] == values[10] == values[11] == (51, 35, 29)
    assert values[1:9] == [(10, 11, 5), (15, 14, 8), (20, 17, 11), (25, 20, 14), (30, 23, 17), (35, 26, 20),
                           (40, 29, 23), (45, 32, 26)]


def test_every_original_main_area_has_rates_and_the_captured_ones_match():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original areas")
    catalog = MasterCatalog(directory)
    found = {row["id"]: area_rates(catalog, row["id"]) for row in catalog.main_areas()}
    assert len(found) == 125 and list(found.values()) == sorted(found.values())
    assert found[FIRST] == (5, 8, 3) and found["area-main-010"] == found["area-main-125"] == (51, 35, 29)


def test_the_boost_pays_two_hours_free_once_and_then_for_stones_up_to_five(kit):
    kit.send(kit.app, HOME)
    kit.now += 25000
    before = kit.snapshot()
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 1, isFree=False)
    reply = promote(kit, 1, isFree=True)
    assert amounts(reply) == [(8, 3600), (14, 5760), (1, 2160)]
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    # The clock itself keeps running: 25 seconds still wait for their claim.
    assert (reply.progress.dailyPromoteCount, reply.progress.lastReceiveTime) == (1, NOON)
    assert reply.progress.rewardGoldAmount == 10 and kit.snapshot().balance == before.balance
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 2, isFree=True)
    for count in (2, 3, 4, 5):
        reply = promote(kit, count, isFree=False)
        balance = reply.commonResponse.updatedData.balance
        assert (reply.progress.dailyPromoteCount, balance.freeBalance) == (count, 1000 - 50 * (count - 1))
        assert balance.paidBalance == 500
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 6, isFree=False)
    assert promote(kit, 7, useItemId=DRINK).progress.dailyPromoteCount == 5
    assert kit.send(kit.app, HOME).lessonProgress.dailyPromoteCount == 5
    assert kit.snapshot().points[0].amount == 7 + 6 * 3600
    assert call(kit, RECEIVE).progress.dailyPromoteCount == 5


def test_the_drink_works_after_the_free_boost_and_outside_the_five(kit):
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 1, useItemId=DRINK)
    promote(kit, 1, isFree=True)
    kit.refused(RpcCode.INVALID_ARGUMENT, promote, kit, 2, isFree=True, useItemId=DRINK)
    for wrong in (PIECES, "item-short", "missing"):
        kit.refused(RpcCode.INVALID_ARGUMENT, promote, kit, 2, useItemId=wrong)
    before = kit.snapshot()
    reply = promote(kit, 2, useItemId=DRINK)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert reply.progress.dailyPromoteCount == 1 and kit.snapshot().balance.freeBalance == 1000
    promote(kit, 3, useItemId=DRINK)
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 4, useItemId=DRINK)
    assert kit.snapshot().points[0].amount == 7 + 3 * 3600


def test_a_resent_boost_pays_once_and_a_reused_identity_is_refused(kit):
    other = kit.state.snapshot("other")
    promote(kit, 1, isFree=True)
    reply = promote(kit, 2, isFree=False)
    stored = kit.dump()
    kit.reopen()
    kit.app = kit.application()
    assert promote(kit, 2, isFree=False) == reply and kit.dump() == stored
    kit.refused(RpcCode.INVALID_ARGUMENT, promote, kit, 2, useItemId=DRINK)
    kit.refused(RpcCode.INVALID_ARGUMENT, call, kit, PROMOTE, None, isFree=False)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.app.lessons.handle, PROMOTE, b"\x08", "9")
    assert kit.state.snapshot("other") == other and UNKNOWN in kit.state.snapshot("player")[0]


def test_the_daily_count_ends_at_midnight_in_japan_and_never_comes_back(kit):
    kit.now = NOON + 12 * HOUR - 1
    promote(kit, 1, isFree=True)
    kit.now += 1
    assert kit.send(kit.app, HOME).lessonProgress.dailyPromoteCount == 0
    assert promote(kit, 2, isFree=True).progress.dailyPromoteCount == 1
    kit.now -= 1
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 3, isFree=True)
    assert promote(kit, 3, isFree=False).progress.dailyPromoteCount == 2


def test_a_boost_that_does_not_fit_or_cannot_be_paid_changes_nothing(tmp_path):
    kit = Kit(tmp_path, tables=tables(itemLimit="3000"), edit=lambda snapshot: wallet(snapshot))
    kit.app = kit.application()
    promote(kit, 1, isFree=True)
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 2, isFree=False)
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 2, useItemId=DRINK)
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 49))
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 2, isFree=False)


def test_a_boost_in_a_new_area_pays_the_new_rate(kit):
    kit.send(kit.app, HOME)
    kit.now += HOUR
    clear(kit)
    assert amounts(promote(kit, 1, isFree=True)) == [(8, 7200), (14, 7920), (1, 3600)]


def test_lessons_need_a_finished_tutorial_and_an_ordinary_account(tmp_path):
    (tmp_path / "a").mkdir()
    kit = Kit(tmp_path / "a", tables=tables(), edit=lambda snapshot: setattr(snapshot.tutorials[0], "step", 140))
    kit.app = kit.application()
    kit.refused(RpcCode.FAILED_PRECONDITION, promote, kit, 1, isFree=True)
    (tmp_path / "b").mkdir()
    media = Kit(tmp_path / "b", tables=tables(), edit=wallet, media_mode=True)
    provider = OrdinaryLessons(media.schema, media.state, "player", media.master, features=media.context)
    for path in (RECEIVE, PROMOTE):
        media.refused(RpcCode.FAILED_PRECONDITION, provider.handle, path, b"", "1")


@pytest.mark.parametrize("document", [
    {}, {"version": 2, "day": 1, "boosts": 1}, {"version": 1, "day": 1}, {"version": 1, "day": "1", "boosts": 1},
    {"version": 1, "day": 1, "boosts": -1}, {"version": 1, "day": True, "boosts": 1},
    {"version": 1, "day": 1, "boosts": 1, "extra": 0}])
def test_a_document_of_another_version_is_refused(kit, document):
    with pytest.raises(ValueError):
        check_lessons(document)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: tx.store("lessons", document))
