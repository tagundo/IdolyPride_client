"""The gift box pays each gift once, and earned titles arrive in it by themselves."""
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters
from idoly_local import gifts
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gifts import HISTORY_KEPT, check_gifts
from idoly_local.grants import Resource
from idoly_local.rpc import RpcCode
from idoly_local.state import State

LIST, RECEIVE, HISTORY, LOGIN = "/api.Gift/List", "/api.Gift/Receive", "/api.Gift/ListHistory", "/api.Home/Login"
STARTER = {"id": "initial_user_gift", "resources": [
    {"resourceType": 15, "resourceId": "", "amount": 3000},
    {"resourceType": 1, "resourceId": "item-week", "amount": 10},
    {"resourceType": 1, "resourceId": "item-gacha_ticket-r5", "amount": 1}]}


def with_starter(tmp_path, **options):
    return Kit(tmp_path, tables={"Reward": [*masters()["Reward"], STARTER]}, **options)


def gift(identity, kind=15, resource="", amount=1, posted=NOON, limit=0):
    return {"id": identity, "kind": kind, "resource": resource, "amount": amount, "posted": posted, "limit": limit}


def fill(kit, *rows, history=()):
    kit.mutate(lambda tx: tx.store("gifts", {"version": 1, "starter": True, "list": list(rows),
                                             "history": list(history)}))


def shown(reply):
    return [(row.resourceType, row.resourceId, row.amount) for row in reply.gifts]


def badge(kit):
    """The Home flag and the saved notification, which must always agree."""
    home = kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b""))
    saved = [row.valid for row in kit.snapshot().notifications if row.notificationType == 3]
    assert saved in ([], [home.hasReceivableGift])
    return home.hasReceivableGift


def fans(amount):
    def change(tx):
        idol = tx.snapshot.characters[0]
        idol.lightFanAmount, idol.middleFanAmount, idol.heavyFanAmount = amount - 30, 20, 10
        tx.touch(idol)
    return change


def test_a_local_starter_gets_the_original_gift_exactly_once(tmp_path):
    kit = with_starter(tmp_path)
    reply = kit.rpc(LOGIN)
    # The same login lights the login-bonus badge, type 2.
    assert [(row.notificationType, row.valid) for row in reply.commonResponse.updatedData.notifications] == [
        (2, True), (3, True)]
    listed = kit.rpc(LIST, desc=True)
    assert shown(listed) == [(15, "", 3000), (1, "item-week", 10), (1, "item-gacha_ticket-r5", 1)]
    assert {(row.postedTime, row.limitTime, row.message) for row in listed.gifts} == {(NOON, 0, "")}
    assert badge(kit) and listed.count == 3 and not listed.hasNext
    before, wanted = kit.snapshot(), [row.giftId for row in reversed(listed.gifts)]
    reply = kit.rpc(RECEIVE, request_id="1", giftIds=wanted)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [(row.resourceId, row.beforeAmount, row.afterAmount) for row in reply.results] == [
        ("", 0, 3000), ("item-week", 0, 10), ("item-gacha_ticket-r5", 0, 1)]
    assert sorted(reply.receivedGiftIds) == sorted(wanted) and not reply.unreceivedGiftIds
    assert not reply.hasUnreceivedGift and not badge(kit)
    kit.now += 3 * DAY
    kit.reopen()
    kit.rpc(LOGIN)
    assert not kit.rpc(LIST).gifts and kit.snapshot().balance.freeBalance == 3000


@pytest.mark.parametrize("version", [0, None])
def test_an_imported_account_never_gets_the_starter_gift(tmp_path, version):
    kit = with_starter(tmp_path, starter_version=version)
    kit.rpc(LOGIN)
    assert kit.context.document("gifts") is None and not badge(kit)
    assert [row.notificationType for row in kit.snapshot().notifications] == [2]  # Only the login bonus.


def test_a_title_is_posted_when_its_condition_first_holds(tmp_path):
    kit = Kit(tmp_path)
    assert not kit.mutate(fans(99)).commonResponse.updatedData.notifications
    assert kit.context.document("gifts") is None
    assert kit.mutate(fans(100)).commonResponse.updatedData.notifications[0].valid
    kit.now += HOUR
    kit.mutate(fans(101))
    kit.rpc(LOGIN)
    listed = kit.rpc(LIST)
    assert shown(listed) == [(17, "emb-fan", 1)] and listed.gifts[0].postedTime == NOON
    assert not listed.gifts[0].limitTime and badge(kit)
    reply = kit.rpc(RECEIVE, request_id="1", giftIds=[listed.gifts[0].giftId])
    assert [row.emblemId for row in reply.commonResponse.updatedData.emblems] == ["emb-fan"]
    assert reply.results[0].isNew and [row.valid for row in reply.commonResponse.updatedData.notifications] == [False]
    kit.mutate(fans(200))
    kit.rpc(LOGIN)
    assert not kit.rpc(LIST).gifts and not badge(kit)


def test_a_login_and_a_clear_post_the_titles_that_they_complete(tmp_path):
    rows = masters()
    conditions = {"emb-days": {"accumulationLoginDays": {"daysGte": 4}},
                  "emb-area": {"clearArea": {"areaId": "area-main-001"}}}
    kit = Kit(tmp_path, tables={
        "Emblem": rows["Emblem"] + [{"id": name, "autoProvideConditionId": "cd-" + name} for name in conditions],
        "Condition": rows["Condition"] + [{"id": "cd-" + name, "settings": [row]} for name, row in conditions.items()]})
    kit.rpc(LOGIN)  # The fourth login day of the small account.
    assert shown(kit.rpc(LIST)) == [(17, "emb-days", 1)]
    kit.now += 1
    kit.mutate(lambda tx: tx.touch(tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2)))
    assert shown(kit.rpc(LIST)) == [(17, "emb-days", 1), (17, "emb-area", 1)]


def test_an_owned_title_is_not_posted_again(tmp_path):
    kit = Kit(tmp_path, edit=lambda snapshot: snapshot.emblems.add(emblemId="emb-fan"))
    kit.mutate(fans(100))
    assert kit.context.document("gifts") is None


def test_a_payload_without_conditions_or_the_starter_reward_still_logs_in(tmp_path):
    kit = Kit(tmp_path, tables={"Condition": None})
    kit.rpc(LOGIN)
    assert kit.context.document("gifts") is None and not kit.rpc(LIST).gifts


def test_the_list_sorts_filters_and_hides_expired_gifts(tmp_path):
    kit = Kit(tmp_path)
    fill(kit, gift("c", posted=5, limit=NOON + DAY), gift("a", 17, "emb-1", posted=9),
         gift("b", 2, "card-a-3", posted=9), gift("d", 8, posted=7, limit=NOON + HOUR),
         gift("e", 3, "ac-1", posted=6), gift("late", posted=1, limit=NOON + 1))
    kit.now += 1

    def order(**fields):
        reply = kit.rpc(LIST, **fields)
        assert reply.count == len(reply.gifts)
        return "".join(row.giftId for row in reply.gifts)
    assert order() == order(sortType=1) == "cedab"
    assert order(desc=True) == order(sortType=1, desc=True) == "abdec"
    assert order(sortType=2) == "dcabe" and order(sortType=2, desc=True) == "abecd"
    filters = {(1,): "c", (2,): "b", (3,): "", (4,): "e", (5,): "d", (999,): "a", (1, 999, 1): "ca", (0,): "cedab"}
    assert {names: order(filters=names) for names in filters} == filters
    kit.now = NOON + 2 * DAY
    assert order() == "eab"


def test_the_list_has_pages_of_the_original_size(tmp_path):
    kit = Kit(tmp_path)
    fill(kit, *(gift(f"g{number:03}", posted=number + 1) for number in range(101)))
    first, last = kit.rpc(LIST), kit.rpc(LIST, offset=100)
    assert (len(first.gifts), first.count, first.hasNext) == (100, 101, True)
    assert ([row.giftId for row in last.gifts], last.count, last.hasNext) == (["g100"], 101, False)
    assert not kit.rpc(LIST, offset=(1 << 31) - 1).gifts
    names = [f"g{number:03}" for number in range(101)]
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RECEIVE, request_id="1", giftIds=names)
    reply = kit.rpc(RECEIVE, request_id="1", giftIds=names[1:])
    assert (reply.results[0].amountI64, len(reply.results), len(reply.receivedGiftIds)) == (100, 1, 100)
    assert badge(kit) and [row.giftId for row in kit.rpc(LIST).gifts] == ["g000"]


@pytest.mark.parametrize("fields", [{"offset": -1}, {"sortType": 3}, {"filters": [6]}])
def test_an_invalid_list_request_is_refused(tmp_path, fields):
    kit = Kit(tmp_path)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LIST, **fields)
    for path in (LIST, HISTORY):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.routes.handle, path, b"\xff", None)


def test_a_gift_over_a_limit_stays_in_the_box(tmp_path):
    kit = Kit(tmp_path)  # The small master allows 100,000 free stones.
    fill(kit, gift("new", amount=50_000, posted=3), gift("old", amount=60_000, posted=1),
         gift("item", 1, "item-week", 2, 2), gift("rest", amount=40_000, posted=4),
         gift("gone", posted=1, limit=NOON + 1))
    kit.now += 1
    reply = kit.rpc(RECEIVE, request_id="7", giftIds=["new", "unknown", "item", "gone", "rest", "old"])
    # The oldest gifts are taken first, as in the captured claim.
    assert list(reply.receivedGiftIds) == ["old", "item", "rest"] and reply.hasUnreceivedGift
    assert list(reply.unreceivedGiftIds) == ["new", "unknown", "gone"]
    assert [(row.resourceType, row.afterAmount) for row in reply.results] == [(15, 100_000), (1, 2)]
    assert [row.giftId for row in kit.rpc(LIST).gifts] == ["new"] and badge(kit)
    assert [row["id"] for row in kit.context.document("gifts")["list"]] == ["new"]
    before = kit.snapshot()
    reply = kit.rpc(RECEIVE, request_id="8", giftIds=["new"])
    assert not reply.receivedGiftIds and not reply.results and reply.hasUnreceivedGift and kit.snapshot() == before


def test_expired_and_unknown_gifts_are_not_reported_as_a_limit(tmp_path):
    kit = Kit(tmp_path)
    fill(kit, gift("gone", limit=NOON + HOUR))
    assert badge(kit)
    kit.now += HOUR
    before = kit.snapshot().balance
    reply = kit.rpc(RECEIVE, request_id="1", giftIds=["gone", "unknown"])
    assert list(reply.unreceivedGiftIds) == ["gone", "unknown"] and not reply.hasUnreceivedGift
    assert not reply.receivedGiftIds and not reply.results and kit.snapshot().balance == before
    assert not badge(kit) and kit.context.document("gifts")["list"] == []
    assert not kit.rpc(HISTORY).gifts


def test_a_claim_is_paid_once_and_its_retry_repeats_the_reply(tmp_path):
    kit = Kit(tmp_path)
    fill(kit, gift("a", amount=10), gift("b", amount=5))
    first = kit.rpc(RECEIVE, request_id="1", giftIds=["a"])
    kit.reopen()
    assert kit.rpc(RECEIVE, request_id="1", giftIds=["a"]) == first
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RECEIVE, request_id="1", giftIds=["b"])
    assert list(kit.rpc(RECEIVE, request_id="2", giftIds=["a"]).unreceivedGiftIds) == ["a"]
    assert kit.snapshot().balance.freeBalance == 10
    for request_id, names in (("3", []), ("3", ["b", "b"]), ("3", ["b", ""]), (None, ["b"])):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RECEIVE, request_id=request_id, giftIds=names)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.routes.handle, RECEIVE, b"\xff", "3")
    assert UNKNOWN in kit.state.snapshot("player")[0]
    assert not kit.schema.response_type(USER).FromString(kit.state.snapshot("other")[0]).balance.freeBalance


def test_another_feature_may_give_a_gift_days_or_an_exact_end(tmp_path):
    kit = Kit(tmp_path)
    end = NOON + 5 * HOUR + 999
    kit.mutate(lambda tx: (gifts.post(tx, [Resource(15, "", 1)], 2), gifts.post(tx, [Resource(15, "", 2)], until_ms=end)))
    assert {row.amount: row.limitTime for row in kit.rpc(LIST).gifts} == {1: NOON + 2 * DAY, 2: end}
    kit.now = end
    assert [row.amount for row in kit.rpc(LIST).gifts] == [1]


def test_the_history_keeps_the_newest_claims(tmp_path):
    kit = Kit(tmp_path)
    old = [{**gift(f"h{number}"), "received": NOON - number - 1} for number in range(HISTORY_KEPT)]
    fill(kit, gift("a", 1, "item-week", 3, posted=NOON - DAY),
         history=[{key: value for key, value in row.items() if key != "limit"} for row in old])
    kit.rpc(RECEIVE, request_id="1", giftIds=["a"])
    rows = kit.rpc(HISTORY).gifts
    assert [row.giftId for row in rows] == ["a", *(f"h{number}" for number in range(HISTORY_KEPT - 1))]
    assert (rows[0].resourceType, rows[0].resourceId, rows[0].amount, rows[0].postedTime, rows[0].ReceivedTime) == (
        1, "item-week", 3, NOON - DAY, NOON)


def test_the_whole_server_shows_the_box_and_the_media_account_passes_it_on(tmp_path):
    kit = Kit(tmp_path)
    fill(kit, gift("a"))
    assert [row.giftId for row in kit.send(kit.application(), LIST).gifts] == ["a"]
    kit.media_mode = True
    kit.reopen()
    assert all(kit.routes.handle(path, b"", "1") is None for path in (LIST, HISTORY, RECEIVE))


BOX = {"version": 1, "starter": True, "list": [gift("a")], "history": []}


@pytest.mark.parametrize("damage", [
    {"version": 2}, {"starter": 1}, {"extra": 1}, {"list": {}}, {"history": None}, {"history": [gift("a")]},
    *({"list": rows} for rows in ([1], [{"id": "a"}], [gift("")], [gift("a", amount=0)], [gift("a", kind=True)],
                                  [gift("a", resource=1)], [gift("a", limit=-1)], [gift("a", posted=1 << 63)],
                                  [gift("a", 7)], [gift("a", 1 << 40)],
                                  [gift("a"), gift("a")]))])
def test_an_unreadable_box_is_refused(damage):
    check_gifts(BOX)
    with pytest.raises(ValueError):
        check_gifts({**BOX, **damage})
    for key in BOX:
        with pytest.raises(ValueError):
            check_gifts({name: value for name, value in BOX.items() if name != key})


def test_no_title_is_due_in_locally_provided_official_accounts(tmp_path):
    """The official server had already posted every title that our conditions find."""
    folder, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official titles")
    kit, files = Kit(tmp_path), sorted(Path(captures).glob("*.bin"))
    assert files
    for number, file in enumerate(files):
        snapshot = kit.schema.response_type(USER).FromString(file.read_bytes())
        state = State(tmp_path / f"official-{number}.db")
        state.save_snapshot("player", file.read_bytes(), kit.schema.fingerprint)
        routes = FeatureRoutes(kit.schema, state, "player", Path(folder), clock=lambda: snapshot.user.lastLoginTime)
        routes.handle(LOGIN, b"", None)
        assert routes.context.document("gifts") is None, file.name
