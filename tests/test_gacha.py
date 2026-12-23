"""Every gacha charges once, draws what it announces and remembers it."""
import os
import random
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local import gacha
from idoly_local.client_errors import ClientError, ClientRefusal
from idoly_local.client_master_patch import REOPENED
from idoly_local.conditions import jst_day_end
from idoly_local.gacha import RATES, WHOLE, WORK, Gacha, check_gacha, check_items
from idoly_local.rpc import RpcCode
from idoly_local.runtime_facts import RuntimeFacts

LIST, DRAW, HISTORY, PROBABILITY = (
    "/api.Gacha/" + name for name in ("List", "Draw", "History", "Probability"))
PIECE, PIECE5, TICKET = TICKETS = [name for name in RATES if "ticket" in name]
BEGINNER, *MEMORIAL = [name for name in RATES if "ticket" not in name]
PIECE_BUTTON, PIECE5_BUTTON, TICKET_BUTTON = "piece-01-" + PIECE, "piece-01-" + PIECE5, "ticket-01-" + TICKET
ITEMS = {PIECE: "item-gacha_ticket_piece", PIECE5: "item-gacha_ticket_piece-r5", TICKET: "item-gacha_ticket-r5"}
VIEWS = {PIECE: "cd-gacha_ticket_piece", PIECE5: "cd-gacha_ticket_piece-r5", TICKET: "cd-gacha-ticket-r5-0816"}
COSTS = {PIECE: ("con-item-gacha_ticket_piece-30", 30), PIECE5: ("con-item-gacha_ticket_piece-r5-30", 30),
         TICKET: ("con-item-gacha_ticket-r5", 1)}
SERIES = ((3, "03-schl-00"), (4, "04-casl-00"), (5, "05-idol-00"))


def tables():
    rows = masters()
    sample = rows["Card"][0]
    rows["Card"] += [{**sample, "id": f"card-{name}-{series}", "characterId": "char-" + name, "initialRarity": rarity}
                     for name in ("b", "a") for rarity, series in SERIES]
    # A later idol has a card of the same series but is not one of the base idols.
    rows["Card"].append({**rows["Card"][-1], "id": "card-new-05-idol-00", "characterId": "char-new"})
    rows["Card"][-2].update(rewardCostumeId="cos-a-star", stories=[{"storyId": "st-card-a-1"}])
    rows["Item"] += [{**rows["Item"][0], "id": ITEMS[name], "description": ""} for name in (PIECE, PIECE5)]
    rows["Condition"] += [{"id": VIEWS[name], "settings": [{"itemAmount": {"itemId": ITEMS[name], "amountGte": "1"}}]}
                          for name in TICKETS]
    rows["Consumption"] += [{"id": identity, "resources": [{"resourceType": 1, "resourceIds": [ITEMS[name]],
                                                            "amount": amount, "subResourceIds": []}]}
                            for name, (identity, amount) in COSTS.items()]
    return rows


def with_items(tmp_path, *, edit=None, **amounts):
    def fill(snapshot):
        for name, amount in amounts.items():
            snapshot.items.add(itemId=ITEMS[globals()[name]], amount=amount)
        if edit is not None:
            edit(snapshot)
    return Kit(tmp_path, tables=tables(), edit=fill)


def feature(kit):
    return next(row for row in kit.context.features if isinstance(row, Gacha))


def listed(kit):
    """The open banners, which Home must repeat exactly."""
    home = kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b""))
    gachas = kit.rpc(LIST).gachas
    assert list(home.gachaInfos) == list(gachas)
    return {row.id: row for row in gachas}


def owned(kit, item):
    return sum(row.amount for row in kit.snapshot().items if row.itemId == item)


def card(kit, identity):
    return next(row for row in kit.snapshot().cards if row.cardId == identity)


class Loaded:
    """A die that shows what it was asked and always falls on one rarity."""

    def __init__(self, rarity):
        self.rarity = rarity

    def choices(self, groups, weights, k):
        self.weights = {}
        for group, weight in zip(groups, weights):
            self.weights[group.rarity] = self.weights.get(group.rarity, 0) + weight
        return [next(group for group in groups if group.rarity == self.rarity)] * k

    def choice(self, cards):
        self.cards = cards
        return cards[0]


@pytest.mark.parametrize("held", [{}, {"PIECE": 0, "PIECE5": 0, "TICKET": 0}])
def test_no_banner_is_listed_without_its_ticket(tmp_path, held):
    assert not listed(with_items(tmp_path, **held))


def test_every_open_banner_shows_its_buttons_and_pool(tmp_path):
    kit = with_items(tmp_path, PIECE=1, PIECE5=30, TICKET=1)
    rows = listed(kit)
    assert list(rows) == [PIECE, PIECE5, TICKET] and all(row.unlocked for row in rows.values())
    assert [[button.id for button in row.buttons] for row in rows.values()] == [
        [PIECE_BUTTON], [PIECE5_BUTTON], [TICKET_BUTTON]]
    assert {(button.todayCount, button.totalCount, button.drawTime)
            for row in rows.values() for button in row.buttons} == {(0, 0, NOON)}
    assert [row.resourceId for row in rows[PIECE].itemGachaRewards] == [
        f"card-{name}-{series}" for name in "ab" for _rarity, series in SERIES]
    assert [row.resourceId for row in rows[PIECE5].itemGachaRewards] == ["card-a-05-idol-00", "card-b-05-idol-00"]
    assert {(row.resourceType, row.amount) for row in rows[PIECE].itemGachaRewards} == {(2, 1)}
    assert not rows[TICKET].itemGachaRewards and not rows[TICKET].HasField("noticeInfo")


def test_an_expired_ticket_hides_the_banner_and_cannot_be_drawn(tmp_path):
    kit = with_items(tmp_path, edit=lambda snapshot: snapshot.items.add(
        itemId=ITEMS[TICKET], amount=1, expiredTime=NOON + DAY))
    assert list(listed(kit)) == [TICKET]
    kit.now += DAY
    assert not listed(kit)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1", gachaButtonId=TICKET_BUTTON, execCount=1)


def test_the_ticket_gacha_gives_one_new_card_with_everything_it_brings(tmp_path):
    kit = with_items(tmp_path, TICKET=1)
    feature(kit).rng = random.Random(1)  # Chooses card-a.
    before = kit.snapshot()
    reply = kit.rpc(DRAW, request_id="1", gachaButtonId=TICKET_BUTTON, execCount=1)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [(row.resourceType, row.resourceId, row.amount) for row in reply.rewards] == [(2, "card-a-05-idol-00", 1)]
    assert [(row.resourceType, row.resourceId, row.isNew) for row in reply.rewardResults] == [
        (2, "card-a-05-idol-00", True), (5, "cos-a-star", True), (28, "hair-a-star", True), (10, "st-card-a-1", True)]
    paid = reply.consumptionResults[0]
    assert (paid.resourceId, paid.amount, paid.beforeAmount, paid.afterAmount) == (ITEMS[TICKET], 1, 1, 0)
    assert (reply.button.id, reply.button.todayCount, reply.button.totalCount, reply.button.drawTime) == (
        TICKET_BUTTON, 1, 1, NOON)
    assert not reply.HasField("gachaMovie") and not reply.pickupRewards and not reply.drawRewardResults
    assert card(kit, "card-a-05-idol-00").rarity == 5 and owned(kit, ITEMS[TICKET]) == 0 and not listed(kit)
    assert UNKNOWN in kit.state.snapshot("player")[0]


def test_a_retry_repeats_the_cards_and_charges_once(tmp_path):
    kit = with_items(tmp_path, PIECE=600)
    first = kit.rpc(DRAW, request_id="1", gachaButtonId=PIECE_BUTTON, execCount=10)
    assert len(first.rewards) == 10 and owned(kit, ITEMS[PIECE]) == 300
    kit.now += DAY
    kit.reopen()
    before = kit.dump()
    assert kit.rpc(DRAW, request_id="1", gachaButtonId=PIECE_BUTTON, execCount=10) == first and kit.dump() == before
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, DRAW, request_id="1", gachaButtonId=PIECE_BUTTON, execCount=1)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, DRAW, gachaButtonId=PIECE_BUTTON, execCount=1)
    kit.rpc(DRAW, request_id="2", gachaButtonId=PIECE_BUTTON, execCount=1)
    button = listed(kit)[PIECE].buttons[0]
    assert (button.todayCount, button.totalCount, button.drawTime) == (1, 11, NOON + DAY)
    kit.now += DAY
    button = listed(kit)[PIECE].buttons[0]
    assert (button.todayCount, button.totalCount, button.drawTime) == (0, 11, NOON + DAY)


@pytest.mark.parametrize("button,count,code", [
    (PIECE_BUTTON, 0, 3), (PIECE_BUTTON, 11, 3), (PIECE_BUTTON, -1, 3), (PIECE_BUTTON, 2, 9), (PIECE5_BUTTON, 1, 9),
    (TICKET_BUTTON, 1, 9), ("btn-10-gacha-normal-26-0718", 1, 12), ("", 1, 12)])
def test_an_impossible_draw_changes_nothing(tmp_path, button, count, code):
    # 59 pieces pay one draw, and the 29 five-star pieces open a banner that they cannot pay.
    kit = with_items(tmp_path, PIECE=59, PIECE5=29)
    assert list(listed(kit)) == [PIECE, PIECE5]
    kit.refused(RpcCode(code), kit.rpc, DRAW, request_id="1", gachaButtonId=button, execCount=count)


def test_a_draw_that_the_account_cannot_hold_keeps_its_ticket(tmp_path):
    kit = with_items(tmp_path, TICKET=2, edit=lambda snapshot: snapshot.items.add(
        itemId="item-gacha_medal", amount=1_000_000))
    feature(kit).rng = Loaded(5)
    kit.rpc(DRAW, request_id="1", gachaButtonId=TICKET_BUTTON, execCount=1)
    # The same card again would pay medals above their limit.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="2", gachaButtonId=TICKET_BUTTON, execCount=1)
    assert owned(kit, ITEMS[TICKET]) == 1 and len(kit.rpc(HISTORY).histories) == 1


def test_a_duplicate_pays_by_the_rarity_before_it_and_raises_the_card(tmp_path):
    kit = with_items(tmp_path, PIECE=60)

    def own(tx):
        row = tx.snapshot.cards.add(cardId="card-a-04-casl-00", rarityTotalExp=85, obtainedTime=1)
        tx.context.cards.apply(row, 0)
    kit.mutate(own)
    old = card(kit, "card-a-04-casl-00")
    feature(kit).rng = Loaded(4)
    before = kit.snapshot()
    reply = kit.rpc(DRAW, request_id="1", gachaButtonId=PIECE_BUTTON, execCount=1)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    new = card(kit, "card-a-04-casl-00")
    # 85 EXP plus 25 reaches five stars, but the small master pays 44 medals for four stars.
    assert (old.rarity, new.rarity, new.rarityTotalExp) == (4, 5, 110) and owned(kit, "item-gacha_medal") == 44
    assert [(row.resourceId, row.amountI64) for row in reply.rewardResults] == [
        ("card-a-04-casl-00", 1), ("item-gacha_medal", 44)]
    assert reply.rewardResults[0].duplicateRewardResults[0].amountI64 == 44 and not reply.rewardResults[0].isNew
    assert not kit.context.cards.differences(new, 0) and new.vocal > old.vocal


@pytest.mark.parametrize("banner", TICKETS)
def test_the_announced_odds_are_the_ones_that_are_drawn(tmp_path, banner):
    kit = with_items(tmp_path, **{name: 300 for name in ("PIECE", "PIECE5", "TICKET")})
    before = kit.dump()
    reply = kit.rpc(PROBABILITY, gachaId=banner)
    assert kit.dump() == before and not reply.fixProbabilityInfos and not reply.probabilityInfos
    groups = {row.rarity: row for row in reply.rarityProbabilityInfos}
    assert sum(row.probability for row in groups.values()) == WHOLE == 100_000
    assert list(groups) == sorted(groups, reverse=True)
    button = listed(kit)[banner].buttons[0].id
    for number, (rarity, row) in enumerate(groups.items(), 1):
        feature(kit).rng = die = Loaded(rarity)
        kit.rpc(DRAW, request_id=str(number), gachaButtonId=button, execCount=1)
        assert die.weights == {key: value.probability for key, value in groups.items()}
        assert list(die.cards) == [entry.resourceId for entry in row.probabilityInfos]
        assert {(entry.resourceType, entry.amount, entry.probability, entry.isRatioUp)
                for entry in row.probabilityInfos} == {(2, 1, row.probability // 2, False)}


def test_card_odds_are_rounded_down_so_they_never_exceed_their_rarity(tmp_path):
    rows = tables()
    third = [{**row, "id": row["id"].replace("card-b-", "card-c-"), "characterId": "char-c"}
             for row in rows["Card"] if row["id"] in {f"card-b-{series}" for _rarity, series in SERIES}]
    kit = Kit(tmp_path, tables={**rows, "Card": rows["Card"] + third})
    groups = kit.rpc(PROBABILITY, gachaId=PIECE).rarityProbabilityInfos
    # A third of 3,500 and of 81,500 is not whole; rounding to nearest would show 3,501 and 81,501.
    assert [[entry.probability for entry in row.probabilityInfos] for row in groups] == [
        [1_166] * 3, [5_000] * 3, [27_166] * 3]
    assert all(sum(entry.probability for entry in row.probabilityInfos) <= row.probability for row in groups)


def test_the_local_odds_and_an_unknown_banner(tmp_path):
    kit = with_items(tmp_path)
    rows = kit.rpc(PROBABILITY, gachaId=PIECE).rarityProbabilityInfos
    assert [(row.rarity, row.probability) for row in rows] == [(5, 3_500), (4, 15_000), (3, 81_500)]
    for name in ("", "gacha-normal-26-0718"):
        kit.refused(RpcCode.UNIMPLEMENTED, kit.rpc, PROBABILITY, gachaId=name)


def test_the_history_is_what_the_client_announces(tmp_path):
    kit = with_items(tmp_path, PIECE=3300, TICKET=1)
    assert not kit.rpc(HISTORY).histories
    ticket = kit.rpc(DRAW, request_id="1", gachaButtonId=TICKET_BUTTON, execCount=1)
    for number in range(11):
        kit.now += 1
        last = kit.rpc(DRAW, request_id=str(number + 2), gachaButtonId=PIECE_BUTTON, execCount=10)
    rows = kit.rpc(HISTORY, gachaType=2).histories
    assert len(rows) == gacha.HISTORY_KEPT == 100
    assert [row.resourceId for row in rows[:10]] == [row.resourceId for row in last.rewards]
    assert [row.drawTime for row in rows[::10]] == [NOON + number for number in range(11, 1, -1)]
    assert {(row.gachaType, row.gachaId, row.resourceType, row.amount) for row in rows} == {(2, PIECE, 2, 1)}
    # Each sheet asks for its own kind, so many piece draws never push out a ticket draw.
    row, = kit.rpc(HISTORY, gachaType=1).histories
    assert (row.gachaId, row.resourceId, row.drawTime) == (TICKET, ticket.rewards[0].resourceId, NOON)
    assert len(kit.rpc(HISTORY).histories) == 101 and not kit.rpc(HISTORY, gachaType=3).histories
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, HISTORY, gachaType=7)
    kit.now = NOON + 30 * DAY
    assert not kit.rpc(HISTORY, gachaType=1).histories and len(kit.rpc(HISTORY).histories) == 100
    kit.now += DAY
    assert not kit.rpc(HISTORY).histories


def test_an_older_payload_keeps_the_gachas_closed(tmp_path):
    kit = with_items(tmp_path, TICKET=1)
    (kit.master / "!version.txt").write_text("0" * 64)
    kit.reopen()
    for path in (LIST, DRAW, HISTORY, PROBABILITY):
        assert kit.routes.handle(path, b"", "1") is None
    assert not kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b"")).gachaInfos


def test_a_pool_that_the_masters_do_not_hold_is_refused(tmp_path):
    rows = tables()
    rows["Card"] = [row for row in rows["Card"] if row["id"] != "card-b-05-idol-00"]
    kit = Kit(tmp_path, tables=rows, edit=lambda snapshot: snapshot.items.add(itemId=ITEMS[TICKET], amount=1))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1", gachaButtonId=TICKET_BUTTON, execCount=1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PROBABILITY, gachaId=TICKET)


def test_the_whole_server_draws_from_the_starter_ticket(tmp_path):
    starter = {"id": "initial_user_gift", "resources": [{"resourceType": 1, "resourceId": ITEMS[TICKET], "amount": 1}]}
    kit = Kit(tmp_path, tables={**tables(), "Reward": [starter]})
    app = kit.application()
    kit.send(app, "/api.Home/Login")
    gift, = kit.send(app, "/api.Gift/List").gifts
    received = kit.send(app, "/api.Gift/Receive", giftIds=[gift.giftId])
    assert received.commonResponse.updatedData.items[0].expiredTime == jst_day_end(NOON, 180)
    button = kit.send(app, LIST).gachas[0].buttons[0].id
    drawn = kit.send(app, DRAW, request_id="2", gachaButtonId=button, execCount=1)
    assert drawn.rewardResults[0].isNew and not kit.send(app, LIST).gachas
    assert kit.send(app, HISTORY, gachaType=1).histories[0].resourceId == drawn.rewards[0].resourceId


ROW = {"type": 1, "gacha": TICKET, "card": "card-a-05-idol-00", "time": NOON}
SAVED = {"version": 1, "history": [ROW]}


@pytest.mark.parametrize("damage", [
    {"version": 2}, {"extra": 1}, {"history": {}}, *({"history": [row]} for row in (
        1, {}, {**ROW, "x": 1}, {**ROW, "card": ""}, {**ROW, "gacha": 1}, {**ROW, "time": "1"}, {**ROW, "type": True},
        {**ROW, "time": 0}, {**ROW, "type": 3}, {**ROW, "type": 1 << 40}))])
def test_an_unreadable_history_is_refused(damage):
    check_gacha(SAVED)
    with pytest.raises(ValueError):
        check_gacha({**SAVED, **damage})
    for key in SAVED:
        with pytest.raises(ValueError):
            check_gacha({name: value for name, value in SAVED.items() if name != key})


BUTTONS = ("btn-01-", "btn-10-", "ticket-01-")


def stone_tables():
    """The two idols of ``tables`` with cards for the birthday and beginner banners."""
    rows = tables()
    sample = next(row for row in rows["Card"] if row["id"] == "card-b-05-idol-00")
    rows["Card"] += [{**sample, "id": f"card-{name}-00", "characterId": "char-b"}
                     for name in ("a-05-birt", "b-05-birt", "chs-05-seik", "kkr-05-seik")]
    rows["Item"].append({**rows["Item"][0], "id": "item-gacha_ticket", "description": ""})
    rows["Consumption"] += [{"id": f"con-stone-{amount}", "resources": [
        {"resourceType": 15, "resourceIds": [], "amount": amount, "subResourceIds": []}]} for amount in (300, 2700)]
    rows["Consumption"].append({"id": "con-item-gacha-ticket-normal-1", "resources": [
        {"resourceType": 1, "resourceIds": ["item-gacha_ticket"], "amount": 1, "subResourceIds": []}]})
    rows["Condition"].append({"id": "cd-time-" + BEGINNER, "settings": [
        {"startHours": {"hoursLte": 72}, "term": {"nowAfter": "1637895600000", "nowBefore": "0"}}]})
    rows["Condition"] += [{"id": "cd-time-" + name, "settings": [
        {"term": {"nowAfter": "1793350800000", "nowBefore": "1796050799000"}}]} for name in MEMORIAL]
    return rows


def with_stones(tmp_path, free, paid=0, tickets=0, reopened=REOPENED, new=False):
    def fill(snapshot):
        snapshot.balance.freeBalance, snapshot.balance.paidBalance = free, paid
        if tickets:
            snapshot.items.add(itemId="item-gacha_ticket", amount=tickets)
        if new:
            snapshot.user.tutorialClearedTime = NOON
    return Kit(tmp_path, tables=stone_tables(), edit=fill, runtime=RuntimeFacts(reopened_conditions=reopened))


BIRTHDAY = "gacha-birthday-26-1030-01"


def test_the_memorial_banners_exist_only_while_the_game_shows_them_too(tmp_path):
    kit = with_stones(tmp_path, 3000, reopened=frozenset())
    assert set(MEMORIAL) == {condition.removeprefix("cd-time-") for condition in REOPENED} and not listed(kit)
    draw = {"gachaButtonId": "btn-01-" + BIRTHDAY, "execCount": 1}
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1", **draw)
    kit.runtime.reopened_conditions = frozenset(("cd-time-" + BIRTHDAY,))
    assert list(listed(kit)) == [BIRTHDAY]
    kit.runtime.reopened_conditions = REOPENED
    rows = listed(kit)
    assert list(rows) == MEMORIAL and all(row.unlocked and not row.itemGachaRewards for row in rows.values())
    assert [button.id for button in rows[BIRTHDAY].buttons] == [name + BIRTHDAY for name in BUTTONS]
    assert kit.rpc(DRAW, request_id="1", **draw).button.totalCount == 1
    # During the original period the game needs no patch.
    kit.runtime.reopened_conditions, kit.now = frozenset(), 1_794_000_000_000
    assert list(listed(kit)) == MEMORIAL


def test_the_beginner_banner_is_open_for_72_hours_after_the_tutorial(tmp_path):
    kit = with_stones(tmp_path, 600, reopened=frozenset(), new=True)
    assert list(listed(kit)) == [BEGINNER]
    kit.now = NOON + 72 * HOUR
    assert list(listed(kit)) == [BEGINNER]
    kit.now += 1
    assert not listed(kit)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1", gachaButtonId="btn-01-" + BEGINNER,
                execCount=1)


def test_stones_pay_one_or_ten_cards_and_a_retry_pays_nothing(tmp_path):
    kit = with_stones(tmp_path, 3300, paid=700, tickets=12)
    button = "btn-10-" + BIRTHDAY
    before = kit.snapshot()
    reply = kit.rpc(DRAW, request_id="1", gachaButtonId=button, execCount=1)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    paid, = reply.consumptionResults
    assert (paid.resourceType, paid.resourceId, paid.amount, paid.beforeAmount, paid.afterAmount) == (
        15, "", 2700, 3300, 600)
    assert len(reply.rewards) == 10 and (reply.button.todayCount, reply.button.totalCount) == (1, 1)
    kit.reopen()
    after = kit.dump()
    assert kit.rpc(DRAW, request_id="1", gachaButtonId=button, execCount=1) == reply and kit.dump() == after
    assert len(kit.rpc(DRAW, request_id="2", gachaButtonId="btn-01-" + BIRTHDAY, execCount=1).rewards) == 1
    # The game asks for one execution of a stone button and for up to ten tickets.
    for count in (0, 2, 10):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, DRAW, request_id="3", gachaButtonId=button, execCount=count)
    ticket = "ticket-01-" + BIRTHDAY
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, DRAW, request_id="3", gachaButtonId=ticket, execCount=11)
    assert len(kit.rpc(DRAW, request_id="3", gachaButtonId=ticket, execCount=10).rewards) == 10
    assert owned(kit, "item-gacha_ticket") == 2
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="4", gachaButtonId=ticket, execCount=3)
    balance = kit.snapshot().balance
    assert (balance.freeBalance, balance.paidBalance) == (300, 700)
    rows = kit.rpc(HISTORY, gachaType=1).histories
    assert len(rows) == 21 and {row.gachaId for row in rows} == {BIRTHDAY}


@pytest.mark.parametrize("language,message", [
    ("ja", "ブルーダイヤが足りません。"), ("ko", "무료 다이아가 부족합니다."), ("en", "Not enough free gems.")])
def test_paid_stones_are_never_spent_and_the_game_says_why(tmp_path, language, message):
    kit = with_stones(tmp_path, 299, paid=5000)
    kit.context.runtime.language = language
    refusal = kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1",
                          gachaButtonId="btn-01-" + BIRTHDAY, execCount=1)
    # Only "continue_dialog" shows a text and stays on the screen (0x47720e8 in the client).
    assert isinstance(refusal, ClientRefusal) and refusal.error == ClientError.RESOURCE_NOT_ENOUGH
    assert refusal.action == "continue_dialog" and refusal.message == message


def test_the_beginner_banner_announces_and_draws_its_two_cards_more_often(tmp_path, monkeypatch):
    monkeypatch.setattr(gacha, "_PERMANENT", {"a": "idol-00", "b": "idol-00"})
    kit = with_stones(tmp_path, 3000, new=True)
    first, *others = kit.rpc(PROBABILITY, gachaId=BEGINNER).rarityProbabilityInfos
    assert [(row.rarity, row.probability) for row in (first, *others)] == [(5, 3_500), (4, 15_000), (3, 81_500)]
    assert [(row.resourceId, row.probability, row.isRatioUp) for row in first.probabilityInfos] == [
        ("card-chs-05-seik-00", 750, True), ("card-kkr-05-seik-00", 750, True),
        ("card-a-05-idol-00", 1_000, False), ("card-b-05-idol-00", 1_000, False)]
    assert not any(entry.isRatioUp for row in others for entry in row.probabilityInfos)
    asked = []

    class Die:
        def choices(self, groups, weights, k):
            asked.extend((group.cards, weight) for group, weight in zip(groups, weights))
            return [groups[0]] * k

        def choice(self, cards):
            return cards[-1]
    feature(kit).rng = Die()
    reply = kit.rpc(DRAW, request_id="1", gachaButtonId="btn-01-" + BEGINNER, execCount=1)
    assert [row.resourceId for row in reply.rewards] == ["card-kkr-05-seik-00"]
    assert asked[:2] == [
        (("card-chs-05-seik-00", "card-kkr-05-seik-00"), 1_500), (("card-a-05-idol-00", "card-b-05-idol-00"), 2_000)]
    assert sum(weight for _cards, weight in asked) == WHOLE


@pytest.mark.parametrize("banner", ["gacha-fes-26-1030-01", "gacha-limited-26-1030-02", "gacha-link-26-1030-01",
                                    "gacha-normal-26-1030-01"])
def test_a_stone_banner_without_its_cards_never_falls_back_to_others(tmp_path, banner):
    rows = stone_tables()
    rows["Character"] = [{**row, "characterGroupId": "character_group_1"} for row in rows["Character"]]
    kit = Kit(tmp_path, tables=rows, runtime=RuntimeFacts(reopened_conditions=REOPENED),
              edit=lambda snapshot: setattr(snapshot.balance, "freeBalance", 3000))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="1", gachaButtonId="btn-01-" + banner,
                execCount=1)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PROBABILITY, gachaId=banner)


def original(tmp_path):
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original pools")
    kit = Kit(tmp_path)
    kit.master, kit.runtime = Path(folder), RuntimeFacts(reopened_conditions=REOPENED)
    kit.reopen()
    return kit


def test_the_original_masters_give_the_captured_pools(tmp_path):
    groups = feature(original(tmp_path))._groups
    names = "ai aoi chs hrk kkr ktn mei ngs rei rio rui ski skr smr suz szk yu".split()
    base = {rarity: tuple(f"card-{name}-{series}" for name in names) for rarity, series in SERIES}
    for banner, rates in RATES.items():
        rows = groups(banner)
        assert sum(row.chance for row in rows) == WHOLE
        assert {row.rarity: row.cards for row in rows if row.rarity < 5 or banner in TICKETS} == {
            rarity: base[rarity] for rarity in rates if rarity < 5 or banner in TICKETS}
    assert {banner: [len(row.cards) for row in groups(banner) if row.rarity == 5] for banner in RATES
            if banner not in TICKETS} == {
        BEGINNER: [2, 102], "gacha-birthday-26-1030-01": [69], "gacha-fes-26-1030-01": [47],
        "gacha-limited-26-1030-01": [84], "gacha-limited-26-1030-02": [64], "gacha-link-26-1030-01": [9],
        "gacha-normal-26-1030-01": [102]}


def test_the_five_star_pools_follow_the_original_banner_history(tmp_path):
    archive = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not archive:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    pytest.importorskip("sqlcipher3")
    from tools import build_restored_masters as tool
    kit = original(tmp_path)
    catalog, groups = kit.context.catalog, feature(kit)._groups
    history = {}
    for row in tool.decode(Path(archive))[0]["Gacha"]:
        for identity in (*row["pickupCardIds"], *row["selectCardIds"]):
            history.setdefault(identity, []).append(row["id"])

    def offered(identity, *kinds):
        return any(banner.startswith(tuple(f"gacha-{kind}-" for kind in kinds)) for banner in history.get(identity, ()))
    five = {identity for identity, row in catalog.ids("Card").items() if row["initialRarity"] == 5}
    pools = {banner: set(groups(banner)[-3].cards) for banner in (BEGINNER, *MEMORIAL)}
    birthday, fes, first, second, link, normal = (pools[banner] for banner in MEMORIAL)
    # Birthday and fes pools are the pickups of those banners. Reruns of permanent and link cards stay out.
    assert birthday == {identity for identity in five if offered(identity, "birthday")}
    assert link == {identity for identity in five if "-link-" in identity} and all(map(history.get, link))
    assert fes == {identity for identity in five
                   if offered(identity, "fs-set-bloom", "fs-select", "fes")} - normal - link
    # Permanent cards were offered as such, or belong to the first cards of every idol.
    assert normal == pools[BEGINNER] == {
        identity for identity in five if offered(identity, "normal", "pick-set-bloom", "pickup")
        or identity.endswith("-05-idol-00")}
    # What is left was offered in limited banners, except for guests, whom the banners do not name.
    limited = {identity for identity in five if offered(identity, "limited", "rev-limited", "lm-set-bloom",
               "rev-lm-set-bloom", "all-star-01", "excursion-01", "excursion-02")} - normal - link - birthday
    owners, idols = catalog.ids("Card"), catalog.ids("Character")
    unit = {identity: idols[owners[identity]["characterId"]]["characterGroupId"][-1] for identity in five}
    guests = {identity for identity in limited if not unit[identity].isdigit()}
    assert (first, second) == ({identity for identity in limited - guests if unit[identity] in "146"},
                               {identity for identity in limited - guests if unit[identity] in "235"})
    left = five - birthday - fes - first - second - link - normal - guests
    assert {identity for identity in left if "-prem-" not in identity} == {"card-ktn-05-add-00", "card-mna-05-casl-04"}
    assert not any(map(history.get, {"card-ktn-05-add-00", "card-mna-05-casl-04"}))
    # Every banner shows only pictures of cards that it really holds.
    for banner in (BEGINNER, *MEMORIAL):
        cards = {card for group in groups(banner) for card in group.cards}
        assert set(catalog.ids("Gacha")[banner]["pickupCardIds"]) <= cards


def test_every_card_of_every_pool_can_be_received_twice(tmp_path):
    kit, turn = original(tmp_path), []

    class InTurn:
        def choices(self, groups, weights, k):
            self.cards = iter(turn[:k])
            groups = [next(group for group in groups if card in group.cards) for card in turn[:k]]
            del turn[:k]
            return groups

        def choice(self, _cards):
            return next(self.cards)
    feature(kit).rng = InTurn()
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 5_000_000))
    pools, draws = [[card for group in feature(kit)._groups(banner) for card in group.cards] for banner in MEMORIAL], 0
    for banner, cards in zip(MEMORIAL, pools):
        wanted = 2 * (cards + cards[:-len(cards) % 10])
        turn[:], got = wanted, []
        while turn:
            draws += 1
            reply = kit.rpc(DRAW, request_id=str(draws), gachaButtonId="btn-10-" + banner, execCount=1)
            got += [row.resourceId for row in reply.rewards]
        assert got == wanted
    snapshot, original_cards = kit.snapshot(), kit.context.catalog.ids("Card")
    rows = {row.cardId: row for row in snapshot.cards if row.cardId in original_cards}
    assert set(sum(pools, [])) <= set(rows) and snapshot.balance.freeBalance == 5_000_000 - 2_700 * draws
    assert not any(kit.context.cards.differences(row, snapshot.user.cardSupportLevel) for row in rows.values())


FAN, PROMOTION = ([name for name in WORK if kind in name] for kind in ("fan", "promotion"))
WORK_PIECES = {FAN[0]: "item-gacha_ticket_piece-area-02", PROMOTION[0]: "item-gacha_ticket_piece-area-01"}


def with_work_pieces(tmp_path, pieces=600, level=1):
    """The first of the four fan event banners, with what the masters say about it."""
    rows = tables()
    rows["Item"] += [{**rows["Item"][0], "id": identity, "description": ""} for identity in (
        "item-gacha_ticket_piece-area-02", "item-daily_quest_ticket_01")]
    rows["Condition"].append({"id": "cd-manager_level_gte-1-69-24-0701", "settings": [
        {"managerLevel": {"levelGte": 1, "levelLte": 69}}]})
    rows["Consumption"].append({"id": "con-gacha_ticket_piece-area-02", "resources": [
        {"resourceType": 1, "resourceIds": ["item-gacha_ticket_piece-area-02"], "amount": 30, "subResourceIds": []}]})
    rows["Reward"].append({"id": "rd-" + FAN[0].replace("gacha-", "gacha-ratio-", 1), "resources": [
        {"resourceType": kind, "resourceId": identity, "amount": 0} for kind, identity in (
            (1, "item-daily_quest_ticket_01"), (2, "card-a-03-schl-00"), (1, "item-card_skill"))]})

    def fill(snapshot):
        snapshot.user.managerLevel = level
        snapshot.items.add(itemId="item-gacha_ticket_piece-area-02", amount=pieces)
    return Kit(tmp_path, tables=rows, edit=fill)


def test_the_pieces_of_fan_events_draw_items_and_cards(tmp_path):
    kit, button = with_work_pieces(tmp_path), "ticket-01-" + FAN[0]
    pool = [(1, "item-card_skill", amount) for amount in (60, 100, 180, 520, 870)] + [
        (1, "item-daily_quest_ticket_01", 1), (1, "item-daily_quest_ticket_01", 5), (2, "card-a-03-schl-00", 1)]
    plain = lambda rows: [(row.resourceType, row.resourceId, row.amount) for row in rows]
    banner = listed(kit)[FAN[0]]
    assert plain(banner.itemGachaRewards) == pool and [row.id for row in banner.buttons] == [button]
    odds = kit.rpc(PROBABILITY, gachaId=FAN[0])
    assert plain(odds.probabilityInfos) == pool and not odds.rarityProbabilityInfos
    assert {row.probability for row in odds.probabilityInfos} == {WHOLE // 8}
    turn = iter(range(8))
    feature(kit).rng = type("Die", (), {"choice": lambda self, rows: rows[next(turn)]})()
    before = kit.snapshot()
    reply = kit.rpc(DRAW, request_id="1", gachaButtonId=button, execCount=8)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert plain(reply.rewards) == pool and reply.button.totalCount == 8
    # The game looks for the result of every reward by its identity (0x7e2c5d8).
    assert {row.resourceId for row in reply.rewards} <= {row.resourceId for row in reply.rewardResults}
    assert (owned(kit, "item-card_skill"), owned(kit, "item-daily_quest_ticket_01")) == (1730, 6)
    assert owned(kit, "item-gacha_ticket_piece-area-02") == 600 - 8 * 30 and card(kit, "card-a-03-schl-00")
    kit.reopen()
    assert kit.rpc(DRAW, request_id="1", gachaButtonId=button, execCount=8) == reply and kit.snapshot() == after
    # The banner of higher managers, and that of the promotions, whose reward these masters lack.
    for banner in (FAN[1], PROMOTION[0]):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, DRAW, request_id="2", gachaButtonId="ticket-01-" + banner, execCount=1)
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, PROBABILITY, gachaId=banner)


def test_the_history_shows_draws_of_both_kinds_of_item_gachas_in_their_order(tmp_path):
    kit = with_work_pieces(tmp_path)
    kit.mutate(lambda tx: tx.snapshot.items.add(itemId=ITEMS[PIECE], amount=60) and None)
    for number, button in enumerate((PIECE_BUTTON, "ticket-01-" + FAN[0], PIECE_BUTTON), 1):
        kit.now += HOUR
        kit.rpc(DRAW, request_id=str(number), gachaButtonId=button, execCount=1)
    rows = kit.rpc(HISTORY, gachaType=2).histories
    assert [row.gachaId for row in rows] == [PIECE, FAN[0], PIECE] and all(row.resourceId and row.amount for row in rows)
    assert list(kit.rpc(HISTORY).histories) == list(rows) and not kit.rpc(HISTORY, gachaType=1).histories
    # An older app knows only cards, and must be able to read what it finds.
    assert len(kit.context.document("gacha")["history"]) == 2
    saved = kit.context.document("gacha_items")
    check_items(saved)
    for damage in ({"kind": 0}, {"amount": "1"}, {"id": ""}, {"extra": 1}):
        with pytest.raises(ValueError):
            check_items({**saved, "history": [{**saved["history"][0], **damage}]})


def test_the_original_masters_hold_the_captured_pools_of_both_work_banners(tmp_path):
    kit = original(tmp_path)
    found, catalog = feature(kit)._prizes, kit.context.catalog
    accessories = lambda low, high, *more: sorted(
        f"ac-{kind}-{rarity:02}" for kind in ("1-dance", "1-vocal", "1-visual", "2-stamina", "2-mental", "2-technique")
        for rarity in (*range(low, high + 1), *more))
    for banner, rarities in zip(PROMOTION, ((2, 9), (6, 13), (11, 18), (12, 19, 21))):
        rows = [(row.kind, row.id, row.amount) for row in found(banner)]
        assert rows[:7] == [
            (1, "item-act_cheer_point_up", 1), (1, "item-act_speed_up", 1), (1, "item-act_super_mode", 1),
            (1, "item-daily_quest_ticket_02", 1), (1, "item-daily_quest_ticket_02", 5),
            (2, "card-ktn-02-casl-00", 1), (2, "card-rui-01-casl-00", 1)]
        assert rows[7:] == [(3, identity, 1) for identity in accessories(*rarities)]
    for banner in FAN:
        rows = [(row.kind, row.id, row.amount) for row in found(banner)]
        assert rows[:2] == [(1, "item-act_promotion_shorten", 1), (1, "item-act_promotion_shorten-sp", 1)]
        assert [identity for _kind, identity, _amount in rows[2:]] == ["item-card_skill"] * 5 + [
            "item-daily_quest_ticket_01"] * 2 + ["card-rio-01-casl-00", "card-skr-02-casl-00"]
    # Every manager level has exactly one banner of each kind, without an end.
    for level in (1, 69, 70, 129, 130, 179, 180, 230):
        kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", level))
        assert [len(set(names) & set(listed(kit))) for names in (FAN, PROMOTION)] == [1, 1]
    # Everything can be received, the two cards also a second time.
    prizes = iter([])
    feature(kit).rng = type("Die", (), {"choice": lambda self, rows: next(prizes)})()
    kit.mutate(lambda tx: [tx.snapshot.items.add(itemId=identity, amount=9_000) for identity in WORK_PIECES.values()] and None)
    number = 0
    for names, level in ((FAN, 180), (PROMOTION, 180), (PROMOTION, 1)):
        banner = names[3 if level == 180 else 0]
        kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", level))
        rows = found(banner)
        rows += rows[:-len(rows) % 10]
        for start in range(0, len(rows), 10):
            prizes, number = iter(rows[start:start + 10]), number + 1
            reply = kit.rpc(DRAW, request_id=str(number), gachaButtonId="ticket-01-" + banner, execCount=10)
            assert [row.resourceId for row in reply.rewards] == [row.id for row in rows[start:start + 10]]
    assert all(card in {row.cardId for row in kit.snapshot().cards} for card in ("card-rui-01-casl-00", "card-skr-02-casl-00"))
    assert catalog.ids("Gacha").keys() >= WORK.keys()
