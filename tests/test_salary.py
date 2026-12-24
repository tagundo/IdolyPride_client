"""One payslip for each month with a login, paid once from noon of the month's last day."""
import copy
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.periods import jst_time
from idoly_local.rpc import RpcCode
from idoly_local.salary import Salaries, check_salary
from idoly_local.state import State

LOGIN, LIST, PAY = "/api.Home/Login", "/api.Salary/GetPayslip", "/api.Salary/Pay"
LAST_DAY = jst_time(2027, 1, 31)  # NOON is January 16.
PAYDAY = LAST_DAY + 12 * HOUR
JANUARY, FEBRUARY = {"year": 2027, "month": 1}, {"year": 2027, "month": 2}


def tables(**extra):
    steps = {1: ((0, 0), (10, 5), (20, 11)), 4: ((0, 0), (5, 51)), 5: ((0, 0), (100, 61), (200, 63)),
             8: ((0, 0), (1000, 71)), 9: ((0, 0), (100, 81))}
    return {
        "Salary": [{"type": kind, "threshold": str(value), "amount": amount}
                   for kind, rows in steps.items() for value, amount in rows],
        "CompanySalarySetting": [{"id": "s", "functionUnlockConditionId": "cd-office", "pointCoefficientPermil": 500}],
        "Area": masters()["Area"] + [{"id": "area-contest", "type": 2, "questIds": ["q-high-1", "q-high-2"]}],
        "Condition": masters()["Condition"] + [
            {"id": "cd-office", "settings": [{"clearArea": {"areaId": "area-main-002"}}]},
            {"id": "cd-paid", "settings": [{"highestSalary": {"highestSalaryGte": "1"}}]}], **extra}


def rich(snapshot):
    """Level 12, 150 fans, 1,500 points in high-score lives and 130 VENUS points."""
    snapshot.user.managerLevel = 12
    snapshot.characters[0].lightFanAmount, snapshot.characters[0].middleFanAmount = 100, 30
    snapshot.characters[1].heavyFanAmount = 20
    for quest, score in (("q-high-1", 900), ("q-high-2", 600), ("q-1", 99999)):
        snapshot.quests.add(questId=quest, highestScore=score)
    snapshot.hierarchy.currentFixedPoint, snapshot.hierarchy.currentVariablePoint = 100, 30
    snapshot.hierarchy.bestDetailGradeId = "high"


def new_kit(tmp_path, edit=rich, extra=None, **options):
    return Kit(tmp_path, tables=tables(**(extra or {})), edit=edit, **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def slips(kit, *months):
    return list(kit.rpc(LIST, yearMonths=months or (202702, 202701, 202612)).payslips)


def home(kit):
    """The month of the payday overlay, or None."""
    message = kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b""))
    return (message.payslip.year, message.payslip.month) if message.HasField("payslip") else None


def at(kit, now, path=LOGIN):
    kit.now = now
    return kit.rpc(path)


def free(kit):
    return kit.snapshot().balance.freeBalance


def test_the_first_login_begins_a_payslip_with_every_known_value(kit):
    assert not slips(kit)  # Nothing is invented for the time before.
    at(kit, NOON)
    slip, = slips(kit)
    assert (slip.year, slip.month, list(slip.loginTimes), slip.loginDays, slip.absenceDays) == (2027, 1, [NOON], 1, 15)
    assert (slip.managerLevel, slip.basicSalary) == (12, 5)
    assert (slip.totalCardLevel, slip.cardLevelBonus) == (5, 51)
    assert (slip.totalFanAmount, slip.fanAmountBonus) == (150, 61)
    assert (slip.totalContestScore, slip.contestScoreBonus) == (1500, 71)
    assert (slip.hierarchyPoint, slip.hierarchyGradeBonus, slip.hierarchyDetailGradeId) == (130, 81, "high")
    # No source knows these, and the client chooses an idol by itself.
    for name in ("activityHours", "activityBonus", "gvgHighestPoint", "gvgHighestPointBonus", "totalFanEventScore",
                 "fanEventScoreBonus", "mostGrownCharacterId", "hierarchyRank", "archiveCompanyPoint",
                 "archiveCompanyPointCoefficientPermil"):
        assert not getattr(slip, name), name
    assert kit.state.feature_state("other", "salary", kit.schema.fingerprint) is None


def test_basic_pay_counts_japanese_days_and_keeps_the_first_login_of_each(kit):
    midnight = NOON + 12 * HOUR
    at(kit, NOON)
    saved = kit.dump()
    at(kit, midnight - 1)
    assert kit.dump() == saved  # The second login of a day changes nothing.
    at(kit, midnight)
    at(kit, midnight + HOUR)
    at(kit, NOON + 3 * DAY)
    slip, = slips(kit)
    assert list(slip.loginTimes) == [NOON, midnight, NOON + 3 * DAY]
    assert (slip.loginDays, slip.absenceDays, slip.basicSalary) == (3, 16, 15)


def test_values_follow_the_account_until_the_last_day_begins(kit):
    def fans(tx):
        tx.snapshot.characters[2].lightFanAmount += 60
        tx.snapshot.user.managerLevel = 20
    at(kit, NOON)
    kit.now = LAST_DAY - 1
    kit.mutate(fans)
    slip, = slips(kit)
    assert (slip.totalFanAmount, slip.fanAmountBonus, slip.basicSalary) == (210, 63, 11)
    for now in (LAST_DAY, PAYDAY, LAST_DAY + 20 * HOUR):
        at(kit, now)  # The last day counts neither as a login nor in any value.
        kit.mutate(fans)
        assert slips(kit) == [slip] and slip.loginDays == 1


def test_only_an_action_with_a_login_begins_a_month(kit):
    kit.mutate(lambda tx: None)
    assert not slips(kit)
    at(kit, LAST_DAY + HOUR)
    assert not slips(kit) and home(kit) is None
    at(kit, jst_time(2027, 3, 1))
    assert [slip.month for slip in slips(kit, 202703, 202702, 202701)] == [3]


def test_home_offers_the_salary_from_noon_until_it_is_paid(kit):
    at(kit, NOON)
    for now, expected in ((LAST_DAY - 1, None), (PAYDAY - 1, None), (PAYDAY, (2027, 1)), (PAYDAY + 50 * DAY, (2027, 1))):
        kit.now = now
        assert home(kit) == expected
        if expected is None:
            kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PAY, **JANUARY)
    kit.now, slip, before = PAYDAY, slips(kit, 202701)[0], kit.snapshot()
    reply = kit.rpc(PAY, **JANUARY)
    after = kit.snapshot()
    assert reply.payslip == slip
    assert after.balance.freeBalance - before.balance.freeBalance == 5 + 51 + 61 + 71 + 81 == after.user.highestSalary
    assert after.balance.paidBalance == before.balance.paidBalance
    assert reply.commonResponse.updatedData.user == after.user and reply.commonResponse.updatedData.balance == after.balance
    assert_reply_covers_changes(before, after, reply)
    assert home(kit) is None and slips(kit, 202701) == [slip]
    assert UNKNOWN in kit.state.snapshot("player")[0]


def test_a_repeated_request_gets_the_same_answer_and_no_second_payment(kit):
    at(kit, NOON)
    kit.now = PAYDAY
    first = kit.rpc(PAY, request_id="1", **JANUARY)
    saved = kit.dump()
    kit.reopen()
    for identity in ("1", "2", None):  # The request names the month, so its identity does not matter.
        assert kit.rpc(PAY, request_id=identity, **JANUARY) == first and kit.dump() == saved


@pytest.mark.parametrize("values", [{}, {"year": 2027}, {"year": 2026, "month": 12}, {"year": 2027, "month": 13},
                                    {"year": 202, "month": 701}, {"year": -2027, "month": 1}, {"year": 2027, "month": -1}])
def test_a_month_without_a_payslip_is_refused(kit, values):
    at(kit, NOON)
    kit.now = PAYDAY
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, PAY, **values)
    assert not slips(kit, 0, 1, -202701, 2027010)


def test_unpaid_months_wait_and_the_oldest_comes_first(kit):
    at(kit, NOON)
    at(kit, jst_time(2027, 2, 1))
    assert home(kit) == (2027, 1)
    at(kit, jst_time(2027, 2, 27, 23))
    at(kit, jst_time(2027, 4, 2))  # Nobody logged in during March.
    assert [(slip.month, slip.loginDays, slip.absenceDays) for slip in slips(kit, 202704, 202703, 202702, 202701)] == [
        (1, 1, 29), (2, 2, 25), (4, 1, 1)]
    assert home(kit) == (2027, 1)
    kit.rpc(PAY, **JANUARY)
    assert home(kit) == (2027, 2)
    kit.rpc(PAY, **FEBRUARY)
    assert home(kit) is None
    assert kit.snapshot().user.highestSalary == 2 * 5 + 51 + 61 + 71 + 81


def test_the_highest_salary_never_falls_and_the_first_one_brings_its_title(tmp_path):
    kit = new_kit(tmp_path, extra={"Emblem": [{"id": "emb-pay", "autoProvideConditionId": "cd-paid"}]})
    at(kit, NOON)
    kit.now = PAYDAY
    reply = kit.rpc(PAY, **JANUARY)
    assert [row.notificationType for row in reply.commonResponse.updatedData.notifications] == [3]
    assert [row.resourceId for row in kit.rpc("/api.Gift/List").gifts] == ["emb-pay"]
    best = kit.snapshot().user.highestSalary
    at(kit, jst_time(2027, 2, 1))
    kit.mutate(lambda tx: tx.snapshot.characters[0].ClearField("lightFanAmount"))
    kit.now = jst_time(2027, 2, 28, 12)
    paid = free(kit)
    kit.rpc(PAY, **FEBRUARY)
    assert free(kit) - paid == best - 61 and kit.snapshot().user.highestSalary == best


def test_a_month_that_earned_nothing_never_opens_the_overlay(tmp_path):
    kit = new_kit(tmp_path, edit=lambda snapshot: snapshot.ClearField("cards"))
    at(kit, NOON)
    kit.now = PAYDAY
    assert home(kit) is None and slips(kit)[0].loginDays == 1
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PAY, **JANUARY)


def test_a_clock_that_is_moved_back_reopens_nothing(kit):
    at(kit, NOON)
    kit.now = PAYDAY
    kit.rpc(PAY, **JANUARY)
    saved, paid = slips(kit), free(kit)
    for now in (NOON, NOON + DAY, NOON - 5 * DAY):
        at(kit, now)
        kit.rpc(PAY, **JANUARY)
        assert free(kit) == paid and home(kit) is None
    kit.now = PAYDAY
    assert slips(kit) == saved


def test_an_earlier_login_begins_no_month_and_pays_no_forgotten_one_again(kit):
    """Only the newest twelve paid months are kept, so nothing remembers the first one here."""
    months = [(2027 + number // 12, number % 12 + 1) for number in range(1, 15)]
    for year, month in months:
        at(kit, jst_time(year, month, 5))
        kit.now = jst_time(year, month + 1) - 12 * HOUR
        kit.rpc(PAY, year=year, month=month)
    assert not slips(kit, 202702) and slips(kit, 202704)
    at(kit, jst_time(2028, 4, 1))
    saved, paid = kit.context.document("salary"), free(kit)
    for login, visit in ((jst_time(2027, 2, 5), jst_time(2027, 2, 28, 14)), (jst_time(1970, 1, 2), jst_time(2028, 4, 1)),
                         (jst_time(2026, 6, 2), jst_time(2028, 4, 1))):
        at(kit, login)
        kit.now = visit
        assert home(kit) is None
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, PAY, **FEBRUARY)
        assert kit.context.document("salary") == saved and free(kit) == paid


def test_an_open_office_also_receives_half_of_every_part_rounded_down(tmp_path):
    def office(snapshot):
        rich(snapshot)
        snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)
        snapshot.company.salaryPoint = 7
    kit = new_kit(tmp_path, edit=office)
    month = kit.context.feature(Salaries).office_points
    assert month() == 0
    at(kit, NOON)
    points = 5 // 2 + 51 // 2 + 61 // 2 + 71 // 2 + 81 // 2
    assert month() == points
    kit.now, before = PAYDAY, kit.snapshot()
    reply = kit.rpc(PAY, **JANUARY)
    assert (reply.payslip.archiveCompanyPoint, reply.payslip.archiveCompanyPointCoefficientPermil) == (points, 500)
    assert kit.snapshot().company.salaryPoint == 7 + points == reply.commonResponse.updatedData.company.salaryPoint
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert kit.rpc(PAY, **JANUARY) == reply and kit.snapshot().company.salaryPoint == 7 + points
    assert month() == points  # The month is the same until it ends.
    kit.now = LAST_DAY + DAY
    assert month() == 0


def test_a_full_balance_takes_what_fits_and_does_not_block_home(tmp_path):
    def full(snapshot):
        rich(snapshot)
        snapshot.balance.freeBalance = 100_000 - 20
    kit = new_kit(tmp_path, edit=full)
    at(kit, NOON)
    kit.now = PAYDAY
    kit.rpc(PAY, **JANUARY)
    assert free(kit) == 100_000 and home(kit) is None and kit.snapshot().user.highestSalary == 269


def test_twelve_months_stay_readable_and_an_unpaid_one_is_never_dropped(kit):
    months = [(2027 + number // 12, number % 12 + 1) for number in range(1, 16)]
    for number, (year, month) in enumerate(months):
        at(kit, jst_time(year, month, 2))
        if number > 1:
            kit.now = jst_time(year, month + 1) - 12 * HOUR
            kit.rpc(PAY, year=year, month=month)
    kept = {year * 100 + month for year, month in months[:2] + months[3:]}
    everything = [year * 100 + month for year, month in months]
    assert {slip.year * 100 + slip.month for slip in slips(kit, *everything)} == kept
    assert home(kit) == (2027, 2)


def test_an_unknown_grade_does_not_refuse_the_login(tmp_path):
    kit = new_kit(tmp_path, edit=lambda snapshot: setattr(snapshot.hierarchy, "bestDetailGradeId", "gone"))
    at(kit, NOON)
    assert [slip.hierarchyDetailGradeId for slip in slips(kit)] == [""]


def test_the_salary_stays_off_without_its_masters(tmp_path):
    kit = new_kit(tmp_path, extra={"Area": masters()["Area"]})  # No high-score lives, so not the original table.
    at(kit, NOON)
    kit.now = PAYDAY
    assert home(kit) is None and kit.state.feature_state("player", "salary", kit.schema.fingerprint) is None
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIST, yearMonths=[202701])
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PAY, **JANUARY)


def test_the_media_account_has_no_salary(tmp_path):
    kit = new_kit(tmp_path, media_mode=True, now=PAYDAY)
    assert kit.routes.handle(LIST, b"", "1") is None and kit.routes.handle(PAY, b"", "1") is None
    assert home(kit) is None


def test_the_whole_server_answers_the_payday(kit):
    app = kit.application()
    kit.send(app, LOGIN)
    kit.now = PAYDAY
    assert kit.send(app, PAY, **JANUARY).payslip.loginDays == 1
    assert [slip.month for slip in kit.send(app, LIST, yearMonths=[202701]).payslips] == [1]


def good():
    numbers = ("managerLevel", "basicSalary", "totalCardLevel", "cardLevelBonus", "totalFanAmount", "fanAmountBonus",
               "totalContestScore", "contestScoreBonus", "hierarchyPoint", "hierarchyGradeBonus", "archiveCompanyPoint",
               "archiveCompanyPointCoefficientPermil")
    return {"version": 1, "months": {"202701": {"paid": False, "slip": {
        "loginTimes": [NOON], "hierarchyDetailGradeId": "", **dict.fromkeys(numbers, 1)}}}}


@pytest.mark.parametrize("path,value", [
    (("version",), 2), (("version",), True), (("extra",), 1), (("months",), []), (("months", "202713"), {}),
    (("months", "202701"), []), (("months", "202701", "paid"), 0), (("months", "202701", "slip"), None),
    (("months", "202701", "more"), 1), (("months", "202701", "slip", "more"), 1),
    (("months", "202701", "slip", "loginTimes"), NOON), (("months", "202701", "slip", "loginTimes"), [LAST_DAY]),
    (("months", "202701", "slip", "loginTimes"), [NOON - 40 * DAY]), (("months", "202701", "slip", "basicSalary"), -1),
    (("months", "202701", "slip", "basicSalary"), 1 << 31), (("months", "202701", "slip", "totalFanAmount"), 1 << 63),
    (("months", "202701", "slip", "managerLevel"), "1"), (("months", "202701", "slip", "hierarchyDetailGradeId"), 1)])
def test_an_unreadable_document_is_refused(path, value):
    document = good()
    check_salary(document)
    target = document
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        check_salary(document)


@pytest.mark.parametrize("path", [("version",), ("months",), ("months", "202701", "paid"), ("months", "202701", "slip"),
                                  ("months", "202701", "slip", "loginTimes")])
def test_a_document_with_a_missing_key_is_refused(path):
    document = copy.deepcopy(good())
    target = document
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(ValueError):
        check_salary(document)


def test_official_accounts_are_paid_by_the_original_table(tmp_path):
    """Two public accounts of the original server, whose rows the original table turns into these amounts."""
    masters_dir, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters_dir or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official accounts")
    expected = {40: (20, 60, 65, 125, 80), 38: (15, 60, 0, 125, 80), 1: (0, 0, 0, 0, 0)}
    files = sorted(Path(captures).glob("*.bin"))
    assert files
    for path in files:
        store, raw = State(tmp_path / (path.stem + ".db")), path.read_bytes()
        store.save_snapshot("player", raw, schema().fingerprint, starter_version=0)
        routes = FeatureRoutes(schema(), store, "player", Path(masters_dir), clock=lambda: NOON)
        routes.handle(LOGIN, b"", "1")
        request = schema().request_type(LIST)(yearMonths=[202701]).SerializeToString()
        slip, = schema().response_type(LIST).FromString(routes.handle(LIST, request, "1")).payslips
        assert (slip.basicSalary, slip.cardLevelBonus, slip.fanAmountBonus, slip.contestScoreBonus,
                slip.hierarchyGradeBonus) == expected[schema().response_type(USER).FromString(raw).user.managerLevel]
