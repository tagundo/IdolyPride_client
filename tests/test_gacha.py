"""The three ticket gachas charge once, draw what they announce and remember it."""
import os
import random
from pathlib import Path

import pytest

from feature_kit import DAY, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local import gacha
from idoly_local.conditions import jst_day_end
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gacha import RATES, WHOLE, Gacha, check_gacha
from idoly_local.rpc import RpcCode

LIST, DRAW, HISTORY, PROBABILITY = (
    "/api.Gacha/" + name for name in ("List", "Draw", "History", "Probability"))
PIECE, PIECE5, TICKET = RATES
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
                          for name in RATES]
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

    def choices(self, population, weights, k):
        self.weights = dict(zip(population, weights))
        return [self.rarity] * k

    def choice(self, cards):
        self.cards = list(cards)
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


@pytest.mark.parametrize("banner", RATES)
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
        assert die.cards == [entry.resourceId for entry in row.probabilityInfos]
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


def test_the_original_masters_give_the_captured_pools(tmp_path):
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original pools")
    kit = Kit(tmp_path)
    routes = FeatureRoutes(kit.schema, kit.state, "player", Path(folder), clock=lambda: NOON)
    pool = next(row for row in routes.context.features if isinstance(row, Gacha))._pool
    names = "ai aoi chs hrk kkr ktn mei ngs rei rio rui ski skr smr suz szk yu".split()
    assert {banner: pool(banner) for banner in RATES} == {
        banner: {rarity: [f"card-{name}-{dict(SERIES)[rarity]}" for name in names] for rarity in rates}
        for banner, rates in RATES.items()}
