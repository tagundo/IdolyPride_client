"""Home.Login changes the day once, and each login bonus pays one day at a time."""
import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local.login_bonus import check_login_bonus
from idoly_local.rpc import RpcCode

LOGIN, LIST, RECEIVE = "/api.Home/Login", "/api.LoginBonus/List", "/api.LoginBonus/Receive"
CYCLE, FIRST, SECOND = "login_bonus-normal-01", "login_bonus-campaign-21-0624-01", "login_bonus-campaign-21-0624-02"
MIDNIGHT = NOON + 12 * HOUR


def _bonus(identity, kind, priority, rewards, condition=""):
    return {"id": identity, "type": kind, "priority": priority, "rewardIds": rewards,
            "openConditionId": condition, "receiveConditionId": condition}


def tables(**extra):
    return {
        "LoginBonus": [
            _bonus("info-news-login-ended", 2, 99, ["rd_auto;stone;;9999"]),
            _bonus(FIRST, 2, 10, ["rd_auto;gold;;1000", "rd_auto;item;item-gacha_ticket-r5;1", "rd_auto;stone;;300"]),
            _bonus(SECOND, 2, 9, [f"rd_auto;item;item-card_enhance;{day}" for day in range(1, 8)], "cd-day-4"),
            _bonus(CYCLE, 1, 1, [f"rd_auto;stone;;{day}" for day in range(1, 21)])],
        "LoginBonusText": [{"id": "text-a", "costumeId": "cos-a-day", "text": ""},
                           {"id": "text-star", "costumeId": "cos-a-star", "text": ""},
                           {"id": "text-b", "costumeId": "cos-b-live", "text": ""}],
        "Condition": masters()["Condition"] + [
            {"id": "cd-day-4", "settings": [{"accumulationLoginDays": {"daysGte": 4}}]}], **extra}


def new_kit(tmp_path, edit=None, extra=None, **options):
    def prepare(snapshot):
        snapshot.totalCount.loginCount = 0
        snapshot.user.lastLoginTime = 0
        if edit is not None:
            edit(snapshot)
    return Kit(tmp_path, tables=tables(**(extra or {})), edit=prepare, **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def infos(kit):
    return {row.userLoginBonus.loginBonusId: (row.userLoginBonus.loginCount, row.userLoginBonus.receiveCount)
            for row in kit.rpc(LIST).infos}


def receive(kit, identity, request_id="1"):
    return kit.rpc(RECEIVE, request_id=request_id, loginBonusId=identity)


def next_day(kit):
    kit.now += DAY
    return kit.rpc(LOGIN)


def badge(source):
    return [row.valid for row in source.notifications if row.notificationType == 2]


def test_the_first_login_of_a_day_counts_it_and_the_second_changes_nothing(kit):
    before = kit.snapshot()
    reply = kit.rpc(LOGIN)
    updated = reply.commonResponse.updatedData
    assert updated.user.lastLoginTime == NOON and updated.totalCount.loginCount == 1
    assert reply.HasField("paidJpy") and badge(updated) == [True]
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    saved = kit.dump()
    kit.now = MIDNIGHT - 1
    again = kit.rpc(LOGIN)
    assert not again.commonResponse.updatedData.ListFields() and again.HasField("paidJpy")
    assert kit.dump() == saved
    kit.now = MIDNIGHT
    assert kit.rpc(LOGIN).commonResponse.updatedData.totalCount.loginCount == 2
    assert kit.snapshot().user.lastLoginTime == MIDNIGHT


def test_a_lost_reply_of_a_login_is_repeated(kit):
    """The game names every login. Only the first one of a day carries the new day."""
    first = kit.rpc(LOGIN, request_id="5")
    saved = kit.dump()
    kit.reopen()
    assert kit.rpc(LOGIN, request_id="5") == first and kit.dump() == saved
    assert not kit.rpc(LOGIN, request_id="6").commonResponse.updatedData.ListFields()
    kit.now += DAY
    assert kit.rpc(LOGIN, request_id="7").commonResponse.updatedData.totalCount.loginCount == 2
    assert not kit.rpc(LOGIN).commonResponse.updatedData.ListFields(), "Without a name nothing is stored"


def test_a_clock_moved_backwards_counts_no_day(kit):
    kit.rpc(LOGIN)
    saved = kit.dump()
    for back in (HOUR, 13 * HOUR, 40 * DAY):
        kit.now = NOON - back
        kit.rpc(LOGIN)
        assert kit.dump() == saved
    kit.now = NOON + DAY
    kit.rpc(LOGIN)
    assert infos(kit) == {FIRST: (2, 0), CYCLE: (2, 0)}


def test_login_saves_settings_and_a_missing_start_time(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: snapshot.user.ClearField("gameStartTime"))
    kit.rpc(LOGIN)
    assert kit.snapshot().user.gameStartTime == NOON
    kit.now += HOUR
    kit.rpc(LOGIN, settingInfo={"soundBgm": 40})
    request = kit.schema.request_type(LOGIN)(settingInfo={"soundBgm": 40})
    assert kit.state.settings("player")[0] == request.settingInfo.SerializeToString()
    assert kit.snapshot().user.gameStartTime == NOON and UNKNOWN in kit.state.snapshot("player")[0]


def test_the_list_shows_campaigns_first_and_greets_with_an_owned_outfit(kit):
    assert not kit.rpc(LIST).infos
    kit.rpc(LOGIN)
    saved, reply = kit.dump(), kit.rpc(LIST)
    assert [row.userLoginBonus.loginBonusId for row in reply.infos] == [FIRST, CYCLE]
    campaign, cycle = (row.userLoginBonus for row in reply.infos)
    assert (cycle.loginCount, cycle.receiveCount, cycle.lastLoginTime) == (1, 0, NOON)
    assert campaign.loginBonusTextId == "" and not any(row.HasField("noticeInfo") for row in reply.infos)
    seen = {cycle.loginBonusTextId}
    assert kit.dump() == saved
    for _day in range(3):
        next_day(kit)
        seen.add(kit.rpc(LIST).infos[-1].userLoginBonus.loginBonusTextId)
    assert seen == {"text-a", "text-b"}


def test_no_greeting_without_its_outfit(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: snapshot.ClearField("costumes"))
    kit.rpc(LOGIN)
    assert kit.rpc(LIST).infos[-1].userLoginBonus.loginBonusTextId == ""


def test_each_claim_pays_the_next_day_and_the_last_one_clears_the_badge(kit):
    kit.rpc(LOGIN)
    next_day(kit)
    before = kit.snapshot()
    reply = receive(kit, FIRST)
    assert (reply.userLoginBonus.loginCount, reply.userLoginBonus.receiveCount) == (2, 1)
    assert [(row.resourceType, row.amountI64) for row in reply.rewards] == [(8, 1000)]
    assert not badge(reply.commonResponse.updatedData)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    before = kit.snapshot()
    reply = receive(kit, FIRST, "2")
    # 180 days until 23:59:59.999 JST, as the item text states.
    assert reply.commonResponse.updatedData.items[0].expiredTime == NOON + 181 * DAY + 12 * HOUR - 1
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, FIRST, "3")
    assert [row.amountI64 for request in "45" for row in receive(kit, CYCLE, request).rewards] == [1, 2]
    assert badge(kit.snapshot()) == [False]
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, CYCLE, "6")
    assert badge(next_day(kit).commonResponse.updatedData) == [True]


def test_the_cycle_restarts_after_day_twenty_and_never_passes_its_last_cell(kit):
    kit.rpc(LOGIN)
    for day in range(1, 20):
        receive(kit, CYCLE, str(day))
        next_day(kit)
    assert infos(kit)[CYCLE] == (20, 19)
    next_day(kit)  # Day 20 is still waiting, so the cycle waits as well.
    assert infos(kit)[CYCLE] == (20, 19)
    reply = receive(kit, CYCLE, "20")
    assert reply.rewards[0].amountI64 == 20
    assert (reply.userLoginBonus.loginCount, reply.userLoginBonus.receiveCount) == (20, 20)
    kit.now += HOUR
    kit.rpc(LOGIN)
    assert infos(kit)[CYCLE] == (20, 20)
    next_day(kit)
    assert infos(kit)[CYCLE] == (1, 0)
    assert receive(kit, CYCLE, "21").rewards[0].amountI64 == 1


def test_the_campaigns_follow_each_other_and_disappear(kit):
    kit.rpc(LOGIN)
    shown = [infos(kit)]
    for day in range(1, 12):
        for identity in (FIRST, SECOND):
            if identity in shown[-1]:
                receive(kit, identity, f"{day}{identity[-1]}")
        next_day(kit)
        shown.append(infos(kit))
    counts = [(row.get(FIRST), row.get(SECOND)) for row in shown]
    assert counts == [((1, 0), None), ((2, 1), None), ((3, 2), None), (None, (1, 0)), (None, (2, 1)), (None, (3, 2)),
                      (None, (4, 3)), (None, (5, 4)), (None, (6, 5)), (None, (7, 6)), (None, None), (None, None)]
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, FIRST, "99")
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, SECOND, "99")


def test_missed_days_stay_claimable_until_the_campaign_is_complete(kit):
    kit.rpc(LOGIN)
    for _day in range(6):
        next_day(kit)
    assert infos(kit) == {FIRST: (3, 0), SECOND: (4, 0), CYCLE: (7, 0)}
    assert [receive(kit, FIRST, str(day)).rewards[0].amountI64 for day in range(1, 4)] == [1000, 1, 300]
    assert infos(kit) == {SECOND: (4, 0), CYCLE: (7, 0)}


def test_existing_accounts_start_at_day_one_on_the_day_of_the_update(tmp_path):
    def edit(snapshot):
        snapshot.totalCount.loginCount = 200
        snapshot.user.lastLoginTime = NOON - HOUR
        snapshot.notifications.add(notificationType=2)
        snapshot.notifications.add(notificationType=3, valid=True)
    kit = new_kit(tmp_path, edit, starter_version=0)
    updated = kit.rpc(LOGIN).commonResponse.updatedData
    assert [field.name for field, _value in updated.ListFields()] == ["notifications"] and badge(updated) == [True]
    assert infos(kit) == {FIRST: (1, 0), SECOND: (1, 0), CYCLE: (1, 0)}
    assert kit.snapshot().user.lastLoginTime == NOON - HOUR and kit.snapshot().totalCount.loginCount == 200


def test_a_retry_returns_the_same_reply_and_pays_once(kit):
    kit.rpc(LOGIN)
    next_day(kit)
    body = kit.schema.request_type(RECEIVE)(loginBonusId=CYCLE).SerializeToString()
    first = kit.routes.handle(RECEIVE, body, "5")
    saved = kit.dump()
    kit.reopen()
    kit.now += DAY
    assert kit.routes.handle(RECEIVE, body, "5") == first and kit.dump() == saved
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, FIRST, "5")
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, CYCLE, None)
    assert infos(kit)[CYCLE] == (2, 1)


@pytest.mark.parametrize("identity", ["", "login_bonus-nowhere", "info-news-login-ended"])
def test_a_bonus_that_is_not_offered_is_refused(kit, identity):
    kit.rpc(LOGIN)
    kit.refused(RpcCode.INVALID_ARGUMENT, receive, kit, identity)


def test_nothing_is_paid_before_a_login_or_beyond_a_limit(tmp_path):
    kit = new_kit(tmp_path, lambda snapshot: setattr(snapshot.balance, "freeBalance", 100_000))
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, CYCLE)
    kit.rpc(LOGIN)
    kit.refused(RpcCode.FAILED_PRECONDITION, receive, kit, CYCLE)
    assert infos(kit)[CYCLE] == (1, 0) and badge(kit.snapshot()) == [True]


def test_the_other_account_is_never_touched(kit):
    before = kit.state.snapshot("other")
    kit.rpc(LOGIN)
    receive(kit, CYCLE)
    assert kit.state.snapshot("other") == before and kit.state.feature_state(
        "other", "login_bonus", kit.schema.fingerprint) is None


@pytest.mark.parametrize("missing", ["LoginBonus", "Condition"])
def test_bonuses_stay_off_without_their_masters(tmp_path, missing):
    kit = Kit(tmp_path, tables=tables(**{missing: None} if missing == "Condition" else {missing: []}))
    reply = kit.rpc(LOGIN)
    assert reply.commonResponse.updatedData.totalCount.loginCount == 4 and not badge(kit.snapshot())
    for path in (LIST, RECEIVE):
        assert kit.routes.handle(path, b"", "1") is None


@pytest.mark.parametrize("change", [
    {"version": 2}, {"version": True}, {"extra": 1}, {"bonuses": []}, {"bonuses": {CYCLE: None}}] + [
    {"bonuses": {CYCLE: {"lastLoginTime": 1, "loginCount": 2, "receiveCount": 1, "loginBonusTextId": "", **wrong}}}
    for wrong in ({"receiveCount": 3}, {"loginCount": -1}, {"loginCount": 1 << 31}, {"lastLoginTime": "1"},
                  {"loginBonusTextId": None}, {"receiveCount": True}, {"other": 1})])
def test_an_unknown_document_is_refused(change):
    valid = {"version": 1, "bonuses": {CYCLE: {"lastLoginTime": 1, "loginCount": 2, "receiveCount": 1,
                                               "loginBonusTextId": ""}}}
    check_login_bonus(valid)
    for broken in ({**valid, **change}, {"version": 1}, {"bonuses": {}}):
        with pytest.raises(ValueError):
            check_login_bonus(broken)
