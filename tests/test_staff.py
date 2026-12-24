"""Staff training, limit breaks and the monthly reset, with the original tables."""
import pytest

from feature_kit import DAY, NOON, UNKNOWN, assert_reply_covers_changes, quiet
from idoly_local.card_support import function_open
from idoly_local.client_errors import ClientError
from idoly_local.grants import GOLD, GUILD_MEDAL, ITEM, STONE, Resource
from idoly_local.periods import jst_time
from idoly_local.rpc import RpcCode
from idoly_local.staff import Staffs, check_staff
from office_kit import CLEAR, GOLD_POINT, LOGIN, PROGRESS, item, mission, new_kit, open_union, point

TRAIN, BREAK, RESET = "/api.Staff/Train", "/api.Staff/LevelLimitBreak", "/api.Staff/Reset"
RISER = "item-staff-limit-break"
FEBRUARY = jst_time(2027, 2)
DANCE, VOCAL, MENTAL = 1, 2, 5


def give(kit, *rows):
    kit.mutate(lambda tx: tx.context.grants.grant(tx, [Resource(*row) for row in rows]))


def levels(kit):
    return {row.parameterType: (row.level, row.levelLimitBreakRank) for row in kit.snapshot().staffs}


def required(kit, parameter, first, last):
    """Medals for every level after ``first`` up to ``last``."""
    return sum(row["requiredMedalAmount"] for row in kit.context.catalog.rows("StaffLevel")
               if row["parameterType"] == parameter and first < row["level"] <= last)


@pytest.fixture
def kit(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union)
    kit.mutate(lambda tx: None, path=LOGIN)
    return kit


def test_an_account_gets_its_six_members_with_the_union_and_not_before(tmp_path):
    kit = new_kit(tmp_path, unlock=lambda snapshot: None)
    kit.mutate(lambda tx: None, path=LOGIN)
    assert not kit.snapshot().staffs
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TRAIN, "1", parameterType=DANCE, trainCount=1)
    before = kit.snapshot()
    reply = kit.mutate(lambda tx: tx.touch(tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)))
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert levels(kit) == {parameter: (1, 0) for parameter in range(1, 7)}
    assert not kit.mutate(lambda tx: None, path=LOGIN).commonResponse.updatedData.staffs


def test_an_imported_staff_is_only_completed(tmp_path):
    kit = new_kit(tmp_path, unlock=open_union, edit=lambda snapshot: snapshot.staffs.add(parameterType=3, level=44))
    reply = kit.mutate(lambda tx: None, path=LOGIN)
    assert levels(kit) == {**{parameter: (1, 0) for parameter in range(1, 7)}, 3: (44, 0)}
    assert {row.parameterType for row in reply.commonResponse.updatedData.staffs} == {1, 2, 4, 5, 6}


def test_training_costs_the_medals_of_every_new_level(kit):
    price = required(kit, VOCAL, 1, 4)
    assert price == 20 + 22 + 26
    give(kit, (GUILD_MEDAL, "", price + 5))
    before = kit.snapshot()
    reply = kit.rpc(TRAIN, "1", parameterType=VOCAL, trainCount=3)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert (levels(kit)[VOCAL], point(after), after.totalCount.staffTrainCount) == ((4, 0), 5, 3)
    before = kit.dump()
    kit.reopen()
    assert kit.rpc(TRAIN, "1", parameterType=VOCAL, trainCount=3) == reply and kit.dump() == before
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, TRAIN, "1", parameterType=VOCAL, trainCount=2)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TRAIN, "2", parameterType=VOCAL, trainCount=1)  # Too few medals.
    assert UNKNOWN in kit.state.snapshot("player")[0]


@pytest.mark.parametrize("fields,code", [
    ({"parameterType": DANCE, "trainCount": 0}, RpcCode.INVALID_ARGUMENT),
    ({"parameterType": DANCE, "trainCount": -1}, RpcCode.INVALID_ARGUMENT),
    ({"parameterType": 0, "trainCount": 1}, RpcCode.INVALID_ARGUMENT),
    ({"parameterType": 7, "trainCount": 1}, RpcCode.INVALID_ARGUMENT),
    ({"parameterType": DANCE, "trainCount": 60}, RpcCode.FAILED_PRECONDITION),
    ({"parameterType": DANCE, "trainCount": 1 << 40}, RpcCode.FAILED_PRECONDITION)])
def test_an_impossible_training_is_refused(kit, fields, code):
    give(kit, (GUILD_MEDAL, "", 10**9))
    kit.refused(code, kit.rpc, TRAIN, "1", **fields)


def test_a_limit_break_needs_the_limit_the_riser_and_the_coins(kit):
    kit.context.catalog.setting()["goldLimit"] = str(10**10)
    give(kit, (GUILD_MEDAL, "", 10**9), (GOLD, "", 20_000_001))
    kit.rpc(TRAIN, "1", parameterType=MENTAL, trainCount=58)
    give(kit, (ITEM, RISER, 1))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BREAK, "2", parameterType=MENTAL)
    kit.rpc(TRAIN, "3", parameterType=MENTAL, trainCount=1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TRAIN, "4", parameterType=MENTAL, trainCount=1)
    before = kit.snapshot()
    reply = kit.rpc(BREAK, "5", parameterType=MENTAL)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert (levels(kit)[MENTAL], item(after, RISER), point(after, GOLD_POINT)) == ((60, 1), 0, 1)
    assert kit.rpc(BREAK, "5", parameterType=MENTAL) == reply and levels(kit)[MENTAL] == (60, 1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TRAIN, "6", parameterType=MENTAL, trainCount=2)
    kit.rpc(TRAIN, "7", parameterType=MENTAL, trainCount=1)
    assert levels(kit)[MENTAL] == (61, 1)


def test_the_last_limit_break_is_the_tenth(kit):
    kit.mutate(lambda tx: [setattr(row, "level", 70) or setattr(row, "levelLimitBreakRank", 10) for row in tx.snapshot.staffs])
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BREAK, "1", parameterType=DANCE)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TRAIN, "2", parameterType=DANCE, trainCount=1)


def test_a_reset_returns_exactly_what_was_paid_and_counts_no_coin_twice(kit):
    kit.context.catalog.setting()["goldLimit"] = str(10**11)
    give(kit, (GUILD_MEDAL, "", 10**6), (GOLD, "", 10**8), (ITEM, RISER, 5))
    start, earned = kit.snapshot(), kit.snapshot().totalCount.pointGoldAmount
    kit.rpc(TRAIN, "1", parameterType=DANCE, trainCount=59)
    for number in (2, 3):
        kit.rpc(BREAK, f"1{number}", parameterType=DANCE)
        kit.rpc(TRAIN, f"2{number}", parameterType=DANCE, trainCount=1)
    kit.rpc(TRAIN, "4", parameterType=VOCAL, trainCount=7)
    assert point(kit.snapshot()) == 10**6 - required(kit, DANCE, 1, 62) - required(kit, VOCAL, 1, 8)
    before = kit.snapshot()
    reply = kit.rpc(RESET, "5")
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert [(point(row), point(row, GOLD_POINT), item(row, RISER)) for row in (start, after)] == [(10**6, 10**8, 5)] * 2
    assert after.totalCount.pointGoldAmount == earned
    assert [(row.resourceType, row.resourceId, row.amountI64, row.afterAmount) for row in reply.rewardResults] == [
        (GUILD_MEDAL, "", 10**6 - point(before), 10**6), (ITEM, RISER, 2, 5), (GOLD, "", 60_000_000, 10**8)]
    assert levels(kit) == {parameter: (1, 0) for parameter in range(1, 7)}
    assert kit.rpc(RESET, "5") == reply and kit.snapshot() == after
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, "6")  # Nothing is left to return.


def test_two_resets_a_month_the_second_for_free_stones_only(kit):
    give(kit, (GUILD_MEDAL, "", 1000))
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "paidBalance", 5000))
    count = lambda: kit.snapshot().staffTrainingReset.staffTrainingResetCount
    kit.rpc(TRAIN, "11", parameterType=DANCE, trainCount=1)
    kit.rpc(RESET, "21")
    assert count() == 1 and kit.snapshot().balance.freeBalance == 0
    kit.rpc(TRAIN, "12", parameterType=DANCE, trainCount=1)
    refusal = kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, "22")  # Paid stones are never used.
    assert refusal.error == ClientError.CONDITION_INVALID and "無償ダイヤ" in refusal.message and not refusal.action
    give(kit, (STONE, "", 60))
    kit.rpc(RESET, "23")
    assert (count(), kit.snapshot().balance.freeBalance, kit.snapshot().balance.paidBalance) == (2, 10, 5000)
    kit.rpc(TRAIN, "14", parameterType=DANCE, trainCount=1)
    give(kit, (STONE, "", 100))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, "24")
    kit.now = NOON - 60 * DAY  # An earlier month gives no reset back.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, "25")
    kit.now = FEBRUARY - 1
    kit.mutate(lambda tx: None, path=LOGIN)
    assert count() == 2
    kit.now = FEBRUARY
    before = kit.snapshot()
    reply = kit.mutate(lambda tx: None, path=LOGIN)  # The game knows no month: it must hear of the new count.
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert reply.commonResponse.updatedData.HasField("staffTrainingReset") and count() == 0
    kit.rpc(RESET, "26")
    assert (count(), kit.snapshot().balance.freeBalance) == (1, 110)


@pytest.mark.parametrize("last_login,left", [(jst_time(2027, 1, 2), 2), (jst_time(2026, 12, 31), 0)])
def test_the_resets_of_an_imported_account_belong_to_its_last_official_month(tmp_path, last_login, left):
    def official(snapshot):
        snapshot.staffTrainingReset.staffTrainingResetCount = 2
        snapshot.user.lastLoginTime = last_login
    kit = new_kit(tmp_path, unlock=open_union, edit=official, starter_version=None)
    kit.rpc(LOGIN, "1")
    assert kit.snapshot().staffTrainingReset.staffTrainingResetCount == left
    kit.now = FEBRUARY
    kit.rpc(LOGIN, "2")
    assert kit.snapshot().staffTrainingReset.staffTrainingResetCount == 0


def test_no_reset_after_the_original_table_ends(kit):
    give(kit, (GUILD_MEDAL, "", 100))
    kit.rpc(TRAIN, "1", parameterType=DANCE, trainCount=1)
    kit.now = jst_time(2028, 1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, "2")
    kit.now -= 1000
    kit.rpc(RESET, "3")


def test_missions_about_upgrades_stand_still_until_the_staff_is_better_than_before(tmp_path, monkeypatch):
    quiet(monkeypatch, Staffs)
    kit = new_kit(tmp_path, mission("ms-staff", 39, [(4, "rd_auto;gold;;10")]), unlock=open_union)
    give(kit, (GUILD_MEDAL, "", 1000))

    def train(identity, count, parameter=DANCE):
        kit.rpc(TRAIN, identity, parameterType=parameter, trainCount=count)
        row, = kit.snapshot().missions
        return kit.snapshot().totalCount.staffTrainCount, row.progress, row.statusType
    assert train("1", 3) == (3, 3, PROGRESS)
    kit.rpc(RESET, "2")
    assert train("3", 2) == (3, 3, PROGRESS) and train("4", 1, VOCAL) == (3, 3, PROGRESS)
    assert train("5", 1, VOCAL) == (4, 4, CLEAR)


def test_the_original_table_agrees_with_the_locks(kit):
    kit.mutate(lambda tx: [function_open(tx, lock) for lock in (12, 42)] == [True, True] or pytest.fail("locked"))
    assert {row["levelLimit"] for row in kit.context.catalog.rows("StaffLevelLimitBreakRank")} == set(range(60, 71))


@pytest.mark.parametrize("document", [
    {}, {"version": 2, "counters": {}}, {"version": True, "counters": {}}, {"version": 1}, {"version": 1, "counters": []},
    {"version": 1, "counters": {"reset": [1]}}, {"version": 1, "counters": {"reset": [-1, 1]}},
    {"version": 1, "counters": {"other": [1, 1]}}, {"version": 1, "counters": {}, "more": 1}])
def test_an_unknown_document_is_refused(document):
    check_staff({"version": 1, "counters": {}})
    check_staff({"version": 1, "counters": {"reset": [24323, 2]}})
    with pytest.raises(ValueError):
        check_staff(document)
