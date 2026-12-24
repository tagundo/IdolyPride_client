"""The shop, the coin market and the booths: limits, prices, stale screens and what stays closed."""
from collections import Counter
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters, schema
from idoly_local import shop_catalog as catalog
from idoly_local.conditions import Conditions
from idoly_local.feature_context import Feature, check_document
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gameplay import seed_starter_profile
from idoly_local.grants import CARD, GOLD, ITEM, PVP_MEDAL, Resource
from idoly_local.periods import Period, jst_time
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.shops import CoinMarket, ExchangeBooths, Shops
from idoly_local.state import State

LIST, ITEMS, BUY = ("/api.Shop/" + name for name in ("List", "ListItem", "Purchase"))
STOCK, MARKET_BUY, RESET = ("/api.Market/" + name for name in ("ListItem", "Purchase", "Reset"))
BOOTHS, EXCHANGE = "/api.Exchange/List", "/api.Exchange/Execute"
PRESENT, PACK = (row.id for row in catalog.SHOP_ITEMS)
PIECE = "item-gacha_ticket_piece"
IDLE, SPIRIT, TOUR, VENUS = "exchange-idle_medal", "exchange-acc-limit-001", "exchange-mini-tour_medal-22-0408", \
    "exchange-pvp_medal"
INK = "exchange-photo-ink-basic-03"
KINDS = ("1-dance", "1-visual", "1-vocal", "2-mental", "2-stamina", "2-technique")
EVENT_CARD = "card-szk-02-mizg-01"  # The first card of the event booth.


def tables(*missing):
    """The small masters with everything the three features name, except ``missing`` identities."""
    rows = masters()
    lines = [line for booth in catalog.BOOTHS for line in booth.exchanges]
    items = {identity for row in catalog.SHOP_ITEMS for identity in row.contents}
    items |= {booth.resource for booth in catalog.BOOTHS if booth.resource}
    items |= {"item-act_promotion_shorten", *("item-daily_quest_ticket_0" + kind for kind in "123")}
    items |= {line.reward.split(";")[1] for line in lines if line.reward.startswith("item;")}
    known = {row["id"] for row in rows["Item"]}
    rows["Item"] += [{**rows["Item"][0], "id": item, "description": ""} for item in sorted(items - known)]
    rows["Accessory"] = [{"id": f"ac-{kind}-{rarity:02}", "categoryType": int(kind[0]), "rarity": rarity}
                         for rarity in range(1, 22) for kind in KINDS]
    rows["Accessory"] += [{"id": "ac-1-personal", "categoryType": 1, "rarity": 1, "characterId": "char-a"},
                          {"id": "ac-1-group", "categoryType": 1, "rarity": 1, "characterGroupId": "group"}]
    rows["PhotoPose"] = [{"id": line.reward.split(";")[1]} for line in lines if line.reward.startswith("photo_pose")]
    rows["Card"].append({**rows["Card"][0], "id": EVENT_CARD})
    rows["Reward"] += [
        {"id": "rd-shop_item_gacha_ticket_piece-010", "resources": [
            {"resourceType": 1, "resourceId": PIECE, "amount": 10}]},
        {"id": "rd-shop_item_normal-monthly-stone-08", "resources": [
            {"resourceType": 1, "resourceId": item, "amount": amount}
            for item, amount in zip(catalog.SHOP_ITEMS[1].contents, (3, 2, 2))]}]
    rows["Consumption"].append({"id": "con-stone-500", "resources": [
        {"resourceType": 15, "amount": 500, "resourceIds": [], "subResourceIds": []}]})
    rows["Setting"][0].update(itemLimit="99999999999", goldLimit="99999999999", accessoryLimit="99999999",
                              PhotoRecipeLimit="400")
    settings = {line.view: {"term": {"nowAfter": "1", "nowBefore": "0"}} for line in lines if line.view}
    settings |= {booth.view: {"term": {"nowAfter": "1", "nowBefore": "0"}} for booth in catalog.BOOTHS if booth.view}
    settings |= {name: {"managerLevel": {"levelGte": int(name.rpartition("-")[2]), "levelLte": 0}}
                 for line in lines for name in (line.view, line.unlock) if name.startswith("cd-manager_level")}
    settings |= {
        "cd-exchange-photo-medal-22-0624": {"term": {"nowAfter": str(NOON - DAY), "nowBefore": "0"}},
        "cd-exchange-acc-limit-001": {"itemAmount": {"itemId": "item-exchange-acc-limit-001", "amountGte": "1"}},
        **{name: {"clearArea": {"areaId": "area-main-002"}} for name in (
            "cd-time-exchange-pvp-open", "cd-time-exchange-league-open",
            "cd-function_lock-accessory-limit-break-exchange", "cd-function_lock-photo_retouch-exchange")},
        **{line.view: {"cardRarity": {"cardId": line.reward.split(";")[1], "rarityGte": 0, "rarityLte": 5}}
           for line in lines if line.reward.startswith("card_rarity_exp")}}
    rows["Condition"] += [{"id": name, "settings": [setting]} for name, setting in settings.items()]
    for table in ("Item", "Accessory", "PhotoPose"):
        rows[table] = [row for row in rows[table] if row["id"] not in missing]
    return rows


def rich(tmp_path, *, missing=(), edit=None, level=1, free=10_000, gold=10_000_000, items=(), **options):
    def fill(snapshot):
        snapshot.user.managerLevel, snapshot.user.managerExp = level, (level - 1) * 1000
        snapshot.balance.freeBalance = free
        snapshot.points.add(pointType=1, amount=gold)
        for identity, amount in dict(items).items():
            snapshot.items.add(itemId=identity, amount=amount)
        if edit is not None:
            edit(snapshot)
    return Kit(tmp_path, tables=tables(*missing), edit=fill, **options)


def with_paid_stones(snapshot):
    snapshot.balance.paidBalance = 9_999


def owned(kit, item):
    return sum(row.amount for row in kit.snapshot().items if row.itemId == item)


def gold(kit):
    return next(row.amount for row in kit.snapshot().points if row.pointType == 1)


def home(kit):
    return kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b""))


def shop(kit):
    return {row.id: row for row in kit.rpc(ITEMS, shopId=catalog.SHOP).shopItems}


# --- Shop -------------------------------------------------------------------------------------------------------------

def test_the_shop_page_gets_exactly_the_two_tiles_that_it_looks_up(tmp_path):
    shops = rich(tmp_path).rpc(LIST).shops
    assert [(row.id, row.type, row.name) for row in shops] == [
        ("shop_top_dia", 1001, "ダイヤショップ"), ("shop_top_shop", 1002, "ショップ")]
    assert [row.thumbnailAssetId for row in shops] == ["default-dia", "default-normal"]
    assert not any(row.HasField("noticeInfo") for row in shops)


def test_nothing_in_the_shop_costs_money_or_paid_stones(tmp_path):
    kit = rich(tmp_path)
    rows = shop(kit)
    assert list(rows) == [PRESENT, PACK] and not any(row.productId for row in rows.values())
    assert [row.consumptionId for row in rows.values()] == ["", "con-stone-500"]
    assert all(row.unlocked and row.purchaseLimit == row.leftCount for row in rows.values())
    assert [(row.order, row.thumbnailAssetId, row.colorCode, row.backgroundColorCode) for row in rows.values()] == [
        (1, "img_shop_item_thumb_normal-pack-01", "FEC440", "FD9125"),
        (13, "img_shop_item_thumb_normal-monthly-stone-08", "FEC440", "FD9125")]
    assert [row.nextResetTime for row in rows.values()] == [jst_time(2027, 1, 17), jst_time(2027, 2)]
    for closed in ("shop_top_dia", "", "shop_other"):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ITEMS, shopId=closed)


def test_the_present_comes_once_a_day(tmp_path):
    kit = rich(tmp_path)
    before = kit.snapshot()
    reply = kit.rpc(BUY, request_id="1", shopItemId=PRESENT)
    assert [(row.resourceId, row.amountI64, row.afterAmount) for row in reply.rewards] == [(PIECE, 10, 10)]
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert kit.snapshot().balance.freeBalance == before.balance.freeBalance and owned(kit, PIECE) == 10
    assert kit.state.snapshot("player")[0].endswith(UNKNOWN)
    kit.reopen()
    row = shop(kit)[PRESENT]
    assert (row.leftCount, row.purchaseLimit) == (0, 1)  # A sold-out row stays; the page needs at least one.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BUY, request_id="2", shopItemId=PRESENT)
    kit.now += 12 * HOUR
    kit.rpc(BUY, request_id="3", shopItemId=PRESENT)
    kit.now -= 12 * HOUR  # A clock that is moved back brings no second present.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BUY, request_id="4", shopItemId=PRESENT)
    assert owned(kit, PIECE) == 20


def test_a_resent_purchase_repeats_its_reply_and_nothing_else(tmp_path):
    kit = rich(tmp_path)
    reply = kit.rpc(BUY, request_id="1", shopItemId=PACK)
    after = kit.dump()
    kit.now += 40 * DAY
    kit.reopen()
    assert kit.rpc(BUY, request_id="1", shopItemId=PACK) == reply and kit.dump() == after
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, BUY, request_id="1", shopItemId=PRESENT)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, BUY, shopItemId=PRESENT)


def test_the_pack_costs_free_stones_and_ends_after_five_a_month(tmp_path):
    kit = rich(tmp_path)
    before = kit.snapshot()
    reply = kit.rpc(BUY, request_id="1", shopItemId=PACK)
    assert [(row.resourceId, row.amountI64) for row in reply.rewards] == list(
        zip(catalog.SHOP_ITEMS[1].contents, (3, 2, 2)))
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    for number in range(2, 6):
        kit.rpc(BUY, request_id=str(number), shopItemId=PACK)
    assert kit.snapshot().balance.freeBalance == 7_500 and shop(kit)[PACK].leftCount == 0
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BUY, request_id="6", shopItemId=PACK)
    kit.now = jst_time(2027, 2)
    kit.rpc(BUY, request_id="7", shopItemId=PACK)
    other = kit.schema.response_type("/api.User/Get").FromString(kit.state.snapshot("other")[0])
    assert other.balance.freeBalance == 10_000 and not other.items


def test_paid_stones_are_never_spent(tmp_path):
    kit = rich(tmp_path, free=499, edit=with_paid_stones)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, BUY, request_id="1", shopItemId=PACK)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, BUY, request_id="1", shopItemId="shop_item_normal-stone-120")
    assert kit.snapshot().balance.paidBalance == 9_999


def test_home_names_the_open_shop_and_lights_the_badge_of_the_present(tmp_path):
    kit = rich(tmp_path)
    reply = home(kit)
    # The closed shop is not named: its badge would stay lit, because nobody can look at its items.
    assert list(reply.shopIds) == [reply.notiNormalShopItem.shopId] == [catalog.SHOP]
    assert list(reply.notiNormalShopItem.shopItemIds) == [PRESENT, PACK]
    assert reply.isDefaultNormalShopFreeItemStockExist
    kit.rpc(BUY, request_id="1", shopItemId=PRESENT)
    assert not home(kit).isDefaultNormalShopFreeItemStockExist
    kit.now += 12 * HOUR
    assert home(kit).isDefaultNormalShopFreeItemStockExist


def test_only_what_the_masters_know_is_sold(tmp_path):
    kit = rich(tmp_path / "pack", missing=["item-act_lesson-boost"])
    assert list(shop(kit)) == [PRESENT]
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, BUY, request_id="1", shopItemId=PACK)
    kit = Kit(tmp_path / "older")
    for path in (LIST, ITEMS, BUY):  # The page would fail on an empty list.
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, request_id="1")
    reply = home(kit)
    assert not reply.shopIds and not reply.HasField("notiNormalShopItem")


def test_the_media_account_has_no_shop(tmp_path):
    kit = Kit(tmp_path, tables=tables(), media_mode=True)
    for path in (LIST, STOCK, BOOTHS):
        assert kit.routes.handle(path, b"", "1") is None


@pytest.mark.parametrize("language,names", [
    ("ko", ("상점", "캐스팅 피스×10", "아이돌 메달 교환소")), ("ja", ("ショップ", "ガチャ補助券×10", "アイドルメダル交換"))])
def test_names_follow_the_language_of_the_running_server(tmp_path, language, names):
    kit = rich(tmp_path, runtime=RuntimeFacts(language=language))
    booth = next(row for row in kit.rpc(BOOTHS).booths if row.id == IDLE)
    assert (kit.rpc(LIST).shops[1].name, shop(kit)[PRESENT].name, booth.name) == names
    # The client writes these itself, from the reward and in its own language.
    assert not any(row.name or row.description for row in booth.exchanges)


# --- Market -----------------------------------------------------------------------------------------------------------

def market(kit):
    return kit.rpc(STOCK)


def feature(kit, kind):
    return next(row for row in kit.context.features if isinstance(row, kind))


def turned_away(kit, app, error, path, **fields):
    """What the game reads from a refused reply; the account stays as it was."""
    before = kit.snapshot(), kit.context.document("market")
    with pytest.raises(RpcFailure) as failure:
        kit.send(app, path, request_id="99", **fields)
    assert failure.value.code == RpcCode.FAILED_PRECONDITION
    assert (kit.snapshot(), kit.context.document("market")) == before
    # The screen goes on only with an action and a text. The number makes it skip the missing reply.
    code, action, message = kit.error_metadata
    assert (code, action) == (("x-error-code", error), ("x-error-action", "continue_toast"))
    assert message[0] == "x-error-message-bin" and "商品" in message[1].decode()


def loaded(kit, discount=0):
    """No chance in the discounts, and always the first reward."""
    feature(kit, CoinMarket).rng = SimpleNamespace(choice=lambda rows: rows[0], choices=lambda *_rows: [discount])
    return kit


def accessories(rarity):
    return [f"ac-{kind}-{rarity:02}" for kind in KINDS]


@pytest.mark.parametrize("level,pieces,powder,rarity,price,stones", [
    (38, (79_000, 64_000), (100, 20_000), 10, 900_000, [8]),
    (40, (99_000, 80_000), (100, 20_000), 11, 1_440_000, [8, 9])])
def test_the_stock_repeats_both_official_levels(level, pieces, powder, rarity, price, stones):
    rows = {slot: (kind, cost, rewards) for slot, kind, cost, rewards in catalog.market_stock(level, accessories)}
    assert rows[1] == (8, pieces[1], (f"rd_auto;item;item-card_enhance;{pieces[0]}",))
    assert rows[2] == (8, powder[1], (f"rd_auto;item;item-card_skill;{powder[0]}",))
    assert all(rows[slot] == (8, price, tuple(f"rd_auto;accessory;ac-{kind}-{rarity:02};1" for kind in KINDS))
               for slot in (3, 4, 5, 6))
    assert [slot for slot, (kind, *_rest) in rows.items() if kind == 15] == stones
    assert rows[8] == (15, 50, ("rd_auto;item;item-act_promotion_shorten;1",))


@pytest.mark.parametrize("opened", [(), ("cd-clear-area-main-011",), ("cd-is_pvp_open",),
                                    ("cd-clear-area-main-011", "cd-is_pvp_open")])
def test_a_battle_pass_is_sold_while_the_account_can_battle(tmp_path, opened):
    rows = tables()
    rows["Item"].append({**rows["Item"][0], "id": "item-pvp_ticket", "description": "有効期限：入手後180日"})
    rows["Condition"] += [{"id": name, "settings": [{"managerLevel": {"levelGte": 1, "levelLte": 0}}]} for name in opened]
    kit = loaded(Kit(tmp_path, tables=rows, edit=lambda snapshot: setattr(snapshot.balance, "freeBalance", 1_000)))
    slots = {row.number % 100: row for row in market(kit).marketItems}
    assert (7 in slots) is (len(opened) == 2)
    if 7 in slots:
        assert (slots[7].consumptionResourceType, slots[7].baseAmount, slots[7].rewardId) == (
            15, 120, "rd_auto;item;item-pvp_ticket;1")
        kit.rpc(MARKET_BUY, request_id="1", number=slots[7].number)
        ticket, = (row for row in kit.snapshot().items if row.itemId == "item-pvp_ticket")
        assert ticket.amount == 1 and ticket.expiredTime > NOON + 179 * DAY and kit.snapshot().balance.freeBalance == 880


def test_prices_and_amounts_only_grow_with_the_level():
    stocks = [catalog.market_stock(level, accessories) for level in range(1, 231)]
    assert [len(rows) for rows in (stocks[0], stocks[29], stocks[39], stocks[55])] == [6, 7, 8, 9]
    for low, high in zip(stocks, stocks[1:]):
        low, high = ({row[0]: row for row in rows} for rows in (low, high))
        for slot, row in low.items():
            assert high[slot][2] >= row[2]
            if slot < 3:
                assert int(high[slot][3][0].split(";")[3]) >= int(row[3][0].split(";")[3])
    assert stocks[179][0][2:] == (1_088_000, ("rd_auto;item;item-card_enhance;1360000",)) and stocks[179] == stocks[-1]


def test_a_stock_stays_until_noon_and_midnight(tmp_path):
    kit = rich(tmp_path, now=NOON - HOUR)
    first = market(kit)
    assert (first.freeResetRemainCount, first.resetRemainCount, first.requiredResetStoneAmount) == (1, 9, 50)
    assert first.nextResetTime == NOON and {row.number // 100 for row in first.marketItems} == {1}
    assert {row.rewardId.split(";")[2] for row in first.marketItems if ";accessory;" in row.rewardId} <= set(
        accessories(1))  # Never one that belongs to an idol or a group.
    kit.reopen()
    saved = kit.dump()
    kit.now = NOON - 1
    assert market(kit).marketItems == first.marketItems and kit.dump() == saved
    kit.context.document = lambda name: None  # Another request has saved the stock in the meantime.
    assert market(kit).marketItems == first.marketItems and kit.dump() == saved
    kit.reopen()
    kit.now = NOON
    second = market(kit)
    assert {row.number // 100 for row in second.marketItems} == {2} and second.nextResetTime == NOON + 12 * HOUR


@pytest.mark.parametrize("slot,discount,paid", [(3, 0, 12_600), (3, 500, 6_300), (8, 300, 35)])
def test_a_purchase_pays_the_shown_price_once(tmp_path, slot, discount, paid):
    kit = loaded(rich(tmp_path), discount)
    item = next(row for row in market(kit).marketItems if row.number % 100 == slot)
    assert (item.discountAmount, item.discountRatePermil) == (paid, discount)
    before = kit.snapshot()
    reply = kit.rpc(MARKET_BUY, request_id="1", number=item.number)
    assert [row.number for row in reply.marketItems if row.soldOut] == [item.number]
    assert reply.marketItems == market(kit).marketItems
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    after = kit.snapshot()
    assert after.totalCount.marketExchangeCount == 1
    if slot == 3:
        assert gold(kit) == 10_000_000 - paid and after.accessories[0].accessoryId == "ac-1-dance-01"
    else:
        assert after.balance.freeBalance == 10_000 - paid and owned(kit, "item-act_promotion_shorten") == 1
    saved = kit.dump()
    kit.now += DAY
    assert kit.rpc(MARKET_BUY, request_id="1", number=item.number) == reply and kit.dump() == saved
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, MARKET_BUY, request_id="1", number=item.number + 1)


def test_an_old_screen_cannot_buy_from_a_new_stock(tmp_path):
    kit = loaded(rich(tmp_path))
    app = kit.application()
    old = kit.send(app, STOCK).marketItems[0].number
    kit.send(app, MARKET_BUY, request_id="2", number=old)
    turned_away(kit, app, "3013", MARKET_BUY, number=old)  # Sold already.
    kit.send(app, RESET, request_id="3", isFree=True)
    current = kit.send(app, STOCK).marketItems[0].number
    assert current == old + 100
    for number in (old, old + 1, current + 50, 0, -1):
        turned_away(kit, app, "3013", MARKET_BUY, number=number)
    kit.now += 12 * HOUR
    turned_away(kit, app, "3013", MARKET_BUY, number=current)


def test_ten_resets_in_half_a_day_the_first_for_free(tmp_path):
    kit = rich(tmp_path)
    app = kit.application()
    turned_away(kit, app, "3014", RESET, isFree=True)  # No screen without a stock.
    kit.send(app, STOCK)
    before = kit.snapshot()
    left = []
    for number in range(10):
        turned_away(kit, app, "3014", RESET, isFree=number > 0)
        reply = kit.send(app, RESET, request_id=str(100 + number), isFree=not number)
        left.append((reply.freeResetRemainCount, reply.resetRemainCount, reply.requiredResetStoneAmount))
        assert {row.number // 100 for row in reply.marketItems} == {number + 2}
    assert left == [(0, count, 50) for count in range(9, -1, -1)]
    assert kit.snapshot().balance.freeBalance == before.balance.freeBalance - 450
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    for free in (False, True):
        turned_away(kit, app, "3014", RESET, isFree=free)
    saved = kit.snapshot()
    assert kit.send(app, RESET, request_id="109", isFree=False) == reply and kit.snapshot() == saved
    kit.now -= DAY  # A clock that is moved back returns no reset.
    earlier = kit.send(app, STOCK)
    assert (earlier.freeResetRemainCount, earlier.resetRemainCount) == (0, 0)
    assert earlier.marketItems == reply.marketItems
    kit.now += DAY + 12 * HOUR
    turned_away(kit, app, "3014", RESET, isFree=True)  # An old screen would use up the new free reset.
    later = kit.send(app, STOCK)
    assert (later.freeResetRemainCount, later.resetRemainCount) == (1, 9)


def test_a_clock_that_is_moved_back_brings_no_new_stock(tmp_path):
    kit = loaded(rich(tmp_path))
    item = next(row for row in market(kit).marketItems if row.number % 100 == 1)
    kit.rpc(MARKET_BUY, request_id="1", number=item.number)
    stock = market(kit).marketItems
    kit.now += 12 * HOUR
    later = market(kit)
    assert later.marketItems[0].number == stock[0].number + 100
    number = later.marketItems[0].number
    kit.rpc(MARKET_BUY, request_id="2", number=number)
    later = market(kit).marketItems
    for back in (12 * HOUR, 40 * DAY):
        kit.now -= back
        assert market(kit).marketItems == later
        assert kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, MARKET_BUY, request_id="3", number=number).error == 3013
        kit.now += back
        assert market(kit).marketItems == later
    kit.now -= 12 * HOUR
    changed = kit.rpc(RESET, request_id="4", isFree=True).marketItems  # A real reset counts for the saved half day.
    kit.now += 12 * HOUR
    assert market(kit).marketItems == changed
    kit.now += 12 * HOUR
    assert market(kit).marketItems[0].number == changed[0].number + 100


def test_a_reset_needs_free_stones(tmp_path):
    kit = rich(tmp_path, free=49, edit=with_paid_stones)
    market(kit)
    kit.rpc(RESET, request_id="1", isFree=True)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RESET, request_id="2", isFree=False)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RESET, isFree=False)


@pytest.mark.parametrize("day,rates", [(16, {0}), (10, {500}), (20, {500}), (30, {500})])
def test_everything_is_half_price_on_the_days_with_a_ten(tmp_path, day, rates):
    kit = loaded(rich(tmp_path, now=jst_time(2027, 1, day, 13)))
    assert {row.discountRatePermil for row in market(kit).marketItems} == rates


def test_random_discounts_have_the_documented_odds(tmp_path):
    kit = rich(tmp_path)
    assert sum(catalog.DISCOUNTS.values()) == 100
    seen, rng = [], feature(kit, CoinMarket).rng
    feature(kit, CoinMarket).rng = SimpleNamespace(
        choice=rng.choice, choices=lambda *rows: seen.append(rows) or rng.choices(*rows))
    assert {row.discountRatePermil for row in market(kit).marketItems} <= set(catalog.DISCOUNTS)
    assert seen == [([0, 300, 500], [90, 5, 5])] * 6


def test_the_market_leaves_out_unknown_items_and_needs_at_least_one(tmp_path):
    kit = rich(tmp_path / "old", missing=["item-act_promotion_shorten", *accessories(1)])
    assert [row.number % 100 for row in market(kit).marketItems] == [1]
    kit = rich(tmp_path / "none", missing=["item-act_promotion_shorten", "item-card_enhance", *accessories(1)])
    assert "the market sells" in kit.refused(RpcCode.FAILED_PRECONDITION, market, kit).details


def test_a_payload_without_the_tables_answers_nothing(tmp_path):
    kit = Kit(tmp_path, tables={"Item": None, "PhotoPose": None})
    for path in (LIST, STOCK, BOOTHS):
        assert kit.routes.handle(path, b"", "1") is None
    assert not home(kit).exchangeBoothIds


def test_unreadable_documents_are_refused(tmp_path):
    kit = loaded(rich(tmp_path))
    market(kit)
    kit.rpc(RESET, request_id="1", isFree=True)
    good = kit.context.document("market")
    item = good["items"][0]
    broken = [{}, {**good, "version": 2}, {**good, "stock": 0}, {**good, "half_day": "1"}, {**good, "items": []},
              {**good, "resets": {"reset": [1]}}, {**good, "more": 1}, {**good, "items": [item, item]}]
    broken += [{**good, "items": [{**item, **change}]} for change in (
        {"slot": 100}, {"kind": 16}, {"price": 0}, {"price": True}, {"discount": 1000}, {"reward": ""}, {"sold": 1})]
    for document in broken:
        with pytest.raises(ValueError):
            check_document(kit.context.features, "market", document)
    for name in ("shops", "exchange"):
        check_document(kit.context.features, name, {"version": 1, "counters": {"row": [20_000, 1]}})
        for document in ({}, {"version": 2, "counters": {}}, {"version": 1, "counters": {"row": [1, 0]}}):
            with pytest.raises(ValueError):
                check_document(kit.context.features, name, document)
    assert all(kind.on_login is Feature.on_login and kind.settle is Feature.settle
               for kind in (Shops, CoinMarket, ExchangeBooths))


# --- Exchange booths --------------------------------------------------------------------------------------------------

def booths(kit):
    """The listed booths, which Home must name as well."""
    rows = {row.id: row for row in kit.rpc(BOOTHS).booths}
    assert list(home(kit).exchangeBoothIds) == sorted(rows)
    assert all(row.unlocked and not row.limited and row.exchanges for row in rows.values())
    return rows


def clear_second_area(snapshot):
    snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)


def test_booths_appear_with_their_conditions(tmp_path):
    kit = rich(tmp_path / "new")
    standing = {IDLE, TOUR, "exchange-gacha_point", "exchange-friend-medal-23-0926", "exchange-photo-medal",
                "exchange-rarity_exp_medal-21-1228", INK}
    assert set(booths(kit)) == standing
    kit = rich(tmp_path / "later", edit=clear_second_area, items={"item-exchange-acc-limit-001": 1})
    rows = booths(kit)
    assert set(rows) == standing | {SPIRIT, VENUS, "exchange-league_medal"} == {row.id for row in catalog.BOOTHS}
    assert (rows[VENUS].requiredResourceType, rows[VENUS].requiredResourceId) == (9, "")
    assert set(booths(rich(tmp_path / "early", now=NOON - 2 * DAY))) == standing - {"exchange-photo-medal"}


def test_a_monthly_booth_shows_its_next_reset_and_the_others_no_timer(tmp_path):
    rows = booths(rich(tmp_path))
    assert (rows[IDLE].resetTimingType, rows[IDLE].nextResetTime) == (3, jst_time(2027, 2))
    assert (rows[TOUR].resetTimingType, rows[TOUR].nextResetTime) == (4, 0)
    assert [(row.order, row.resetTimingType, row.exchangeLimit, row.leftCount, row.requiredResourceAmount, row.rewardId)
            for row in rows[IDLE].exchanges] == [
                (1, 3, 20, 20, 200, "rd_auto;item;item-card_limit_break;10"),
                (2, 3, 9, 9, 200, "rd_auto;item;item-gacha_ticket_piece-r5;5"),
                (3, 3, 8, 8, 50, "rd_auto;item;item-photo_enhance;5"),
                (4, 4, 0, 0, 125, "rd_auto;item;item-photo_enhance;5")]


def test_an_exchange_pays_for_all_at_once(tmp_path):
    kit = rich(tmp_path, items={"item-gacha_medal": 5_000})
    line = catalog.BOOTHS[0].exchanges[0].id
    before = kit.snapshot()
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=line, count=3)
    assert [(row.resourceId, row.amountI64, row.afterAmount) for row in reply.results] == [
        ("item-card_limit_break", 30, 30)]
    assert owned(kit, "item-gacha_medal") == 4_400
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert (reply.afterExchangeItem.id, reply.afterExchangeItem.leftCount) == (line, 17)
    assert reply.booth == booths(kit)[IDLE] and reply.booth.unlocked
    saved = kit.dump()
    kit.now += 40 * DAY
    assert kit.rpc(EXCHANGE, request_id="1", exchangeId=line, count=3) == reply and kit.dump() == saved
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, EXCHANGE, request_id="1", exchangeId=line, count=4)


def test_exchange_limits_start_again_on_the_first(tmp_path):
    kit = rich(tmp_path, items={"item-gacha_medal": 1_000_000})
    limited, free = catalog.BOOTHS[0].exchanges[1].id, catalog.BOOTHS[0].exchanges[3].id
    kit.rpc(EXCHANGE, request_id="1", exchangeId=limited, count=8)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="2", exchangeId=limited, count=2)
    kit.rpc(EXCHANGE, request_id="3", exchangeId=limited, count=1)
    kit.reopen()
    assert [row.leftCount for row in booths(kit)[IDLE].exchanges] == [20, 0, 8, 0]
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="4", exchangeId=limited, count=1)
    kit.rpc(EXCHANGE, request_id="5", exchangeId=free, count=2_000)
    assert owned(kit, "item-photo_enhance") == 10_000
    kit.now = jst_time(2027, 2) - 1
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="6", exchangeId=limited, count=1)
    kit.now += 1
    kit.rpc(EXCHANGE, request_id="7", exchangeId=limited, count=9)


@pytest.mark.parametrize("count", [0, -1, 10_000])
def test_impossible_exchanges_change_nothing(tmp_path, count):
    kit = rich(tmp_path, items={"item-gacha_medal": 199})
    line = catalog.BOOTHS[0].exchanges[0].id
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, EXCHANGE, request_id="1", exchangeId=line, count=count)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="1", exchangeId=line, count=1)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, EXCHANGE, request_id="1", exchangeId="exchange-other", count=1)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, EXCHANGE, exchangeId=line, count=1)
    # A line of a booth that is still closed.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="1",
                exchangeId="exchange-pvp_medal-item-11", count=1)


def test_a_locked_line_shows_its_condition_and_cannot_be_bought(tmp_path):
    kit = rich(tmp_path, edit=clear_second_area, items={"item-league_medal": 9_999})
    row = booths(kit)["exchange-league_medal"].exchanges[0]
    assert (row.id, row.unlocked, row.unlockConditionId) == (
        "exchange-league_medal-item-01", False, "cd-manager_level_gte-100")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="1", exchangeId=row.id, count=1)


def test_venus_medals_pay_and_a_hidden_line_stays_hidden(tmp_path):
    def edit(snapshot):
        clear_second_area(snapshot)
        snapshot.points.add(pointType=6, amount=1_000)
    kit = rich(tmp_path, edit=edit)
    names = [row.id.removeprefix(VENUS + "-item-") for row in booths(kit)[VENUS].exchanges]
    assert "17" not in names and "18" not in names and len(names) == 14
    before = kit.snapshot()
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=VENUS + "-item-11", count=2)
    assert next(row.amount for row in kit.snapshot().points if row.pointType == 6) == 760 and owned(kit, PIECE) == 20
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="2", exchangeId=VENUS + "-item-17", count=1)


def test_the_last_ticket_closes_its_booth(tmp_path):
    kit = rich(tmp_path, items={"item-exchange-acc-limit-001": 2})
    line = SPIRIT + "-item-1"
    assert kit.rpc(EXCHANGE, request_id="1", exchangeId=line, count=1).HasField("booth")
    reply = kit.rpc(EXCHANGE, request_id="2", exchangeId=line, count=1)
    # The client reads the first result and the line, and leaves the screen without a booth.
    assert reply.results[0].resourceId == "ac-1-dance-21" and reply.afterExchangeItem.id == line
    assert not reply.HasField("booth") and SPIRIT not in booths(kit)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="3", exchangeId=line, count=1)


def test_a_pose_can_be_bought_once_and_never_when_it_is_owned(tmp_path):
    kit = rich(tmp_path, items={"item-mini-tour_medal-tour-21-0721": 1_000},
               edit=lambda snapshot: snapshot.photoPoses.add(photoPoseId="photo-pose-25-0206-liz"))
    first, second = (f"{TOUR}-item-{number}" for number in (161, 162))
    before = {row.id: row.unlocked for row in booths(kit)[TOUR].exchanges}
    assert before[first] and not before[second]
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=first, count=1)
    assert (reply.afterExchangeItem.unlocked, reply.afterExchangeItem.leftCount) == (False, 0)
    for line in (first, second):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="2", exchangeId=line, count=1)


def test_bloom_points_need_the_card_and_end_with_its_last_star(tmp_path):
    line, medals = TOUR + "-item-57", {"item-mini-tour_medal-tour-21-0721": 10_000}
    kit = rich(tmp_path / "without", items=medals)
    assert line not in {row.id for row in booths(kit)[TOUR].exchanges}
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="1", exchangeId=line, count=1)
    kit = rich(tmp_path / "with", items=medals,
               edit=lambda snapshot: snapshot.cards.add(cardId=EVENT_CARD, rarityTotalExp=110, obtainedTime=1))

    def finish(tx):
        tx.context.cards.apply(next(row for row in tx.snapshot.cards if row.cardId == EVENT_CARD), 0)
    kit.mutate(finish)
    assert line in {row.id for row in booths(kit)[TOUR].exchanges}
    before = kit.snapshot()
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=line, count=5)
    card = next(row for row in kit.snapshot().cards if row.cardId == EVENT_CARD)
    assert (card.rarityTotalExp, card.rarity) == (210, 6) and reply.results[0].resourceType == 24
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert line not in {row.id for row in reply.booth.exchanges} and reply.afterExchangeItem.id == line


def test_rainbow_ink_buys_each_recipe_once_a_month(tmp_path):
    kit = rich(tmp_path, items={"item-photo_ink-basic-03": 5})
    booth = booths(kit)[INK]
    assert (booth.iconAssetId, booth.resetTimingType, len(booth.exchanges)) == ("photo-ink-basic-03", Period.NEVER, 18)
    line = booth.exchanges[9]
    assert (line.rewardId, line.requiredResourceAmount, line.leftCount, line.resetTimingType) == (
        "rd_auto;photo_recipe;photo-recipe-5-rare-3-019;1", 2, 1, Period.MONTH)
    assert line.assetId == "img_item_thumb_photo-recipe-exchange-r5-125-145" and not line.name
    before = kit.snapshot()
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=line.id, count=1)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [(row.photoRecipeId, row.amount) for row in kit.snapshot().photoRecipes] == [("photo-recipe-5-rare-3-019", 1)]
    assert reply.results[0].resourceType == 27 and owned(kit, "item-photo_ink-basic-03") == 3
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="2", exchangeId=line.id, count=1)
    assert kit.context.catalog._recipes is not None
    kit.reopen()
    booths(kit)
    assert kit.context.catalog._recipes is None, "The list and Home do not read 10,248 recipes"


def test_event_medals_buy_one_story_ticket_a_month(tmp_path):
    kit = rich(tmp_path, items={"item-mini-tour_medal-tour-21-0721": 500})
    line = next(row for row in booths(kit)[TOUR].exchanges if "story_ticket" in row.rewardId)
    reply = kit.rpc(EXCHANGE, request_id="1", exchangeId=line.id, count=1)
    assert [(row.pointType, row.amount) for row in kit.snapshot().points] == [(1, 10_000_000), (7, 1)]
    assert (reply.results[0].resourceType, reply.afterExchangeItem.leftCount) == (29, 0)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXCHANGE, request_id="2", exchangeId=line.id, count=1)


def test_a_booth_hides_what_the_masters_do_not_know(tmp_path):
    kit = rich(tmp_path / "line", missing=["item-photo_enhance"])
    assert [row.order for row in booths(kit)[IDLE].exchanges] == [1, 2] and "exchange-photo-medal" in booths(kit)
    kit = rich(tmp_path / "medal", missing=["item-gacha_medal"])
    assert IDLE not in booths(kit)


# --- The catalogue against the original masters -----------------------------------------------------------------------

def test_every_row_has_its_own_identity_and_place():
    lines = [line for booth in catalog.BOOTHS for line in booth.exchanges]
    assert len({line.id for line in lines}) == len(lines) == 170
    assert len({booth.id for booth in catalog.BOOTHS}) == len({booth.order for booth in catalog.BOOTHS}) == 10
    assert all((line.period == Period.NEVER) or line.limit for line in lines)
    # Money, paid stones and everything that grants.py cannot pay stay out.
    assert {line.reward.split(";")[0] for line in lines} == {
        "item", "accessory", "card_rarity_exp", "photo_pose", "gold", "photo_recipe",
        "activate_photo_shooting_story_ticket"}
    assert {booth.kind for booth in catalog.BOOTHS} == {1, 9}


@pytest.fixture
def originals():
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the rows against the original masters")
    return Path(folder)


def test_the_original_masters_know_every_row_and_condition(originals):
    masters = MasterCatalog(originals)
    known, conditions = masters.ids("Condition"), Conditions(masters)
    unknown = Counter()
    for booth in catalog.BOOTHS:
        assert not booth.resource or booth.resource in masters.ids("Item")
        for name in {name for row in (booth, *booth.exchanges) for name in (row.view, row.unlock) if name}:
            assert name in known, name
            unknown[booth.id] += bool(conditions.unsupported(name))
    assert +unknown == {TOUR: 14}  # The poses, whose original condition is empty; see ExchangeBooths._unlocked.
    # shops.py does not look up a recipe, because reading all of them would slow every Home.
    recipes = [line.reward.split(";")[1] for booth in catalog.BOOTHS for line in booth.exchanges
               if line.reward.startswith("photo_recipe")]
    assert len(recipes) == 21 and all(masters.photo_recipe(recipe) for recipe in recipes)
    for row in catalog.SHOP_ITEMS:
        assert tuple(identity for _kind, identity, _amount in masters.rewards()[row.reward]) == row.contents
        assert not row.consumption or [entry["resourceType"] for entry in masters.ids("Consumption")[
            row.consumption]["resources"]] == [15]


def test_a_rich_account_buys_every_line_and_stock_with_the_original_masters(tmp_path, originals):
    now, state = jst_time(2026, 12, 22, 13), State(tmp_path / "state.db")
    seed_starter_profile(state, schema(), "player", originals)
    routes = FeatureRoutes(schema(), state, "player", originals, clock=lambda: now)
    context = routes.context
    numbers = iter(range(1, 10_000))

    def saved():
        return schema().response_type("/api.User/Get").FromString(state.snapshot("player")[0])

    def rpc(path, **fields):
        body, before = schema().request_type(path)(**fields).SerializeToString(), saved()
        reply = schema().response_type(path).FromString(routes.handle(path, body, str(next(numbers))))
        assert_reply_covers_changes(before, saved(), reply)
        return reply

    def enrich(tx):
        level = max(context.catalog.rows("ManagerLevel"), key=lambda row: row["level"])
        tx.snapshot.user.managerLevel, tx.snapshot.user.managerExp = level["level"], int(level["requiredExp"])
        tx.snapshot.balance.freeBalance = 9_000_000
        for area in context.catalog.main_areas():
            row = next((row for row in tx.snapshot.areas if row.areaId == area["id"]), None)
            row = tx.snapshot.areas.add(areaId=area["id"]) if row is None else row
            row.clearQuestCount = len(area["questIds"])
        medals = {booth.resource for booth in catalog.BOOTHS if booth.resource}
        medals = [Resource(ITEM, item, 10**9) for item in medals] + [Resource(PVP_MEDAL, "", 10**9)]
        cards = {line.reward.split(";")[1] for booth in catalog.BOOTHS for line in booth.exchanges
                 if line.reward.startswith("card_rarity_exp")}
        context.grants.grant(tx, medals + [Resource(CARD, card, 1) for card in sorted(cards)]
                             + [Resource(GOLD, "", 5 * 10**10)])
    context.mutate("/api.Card/Enhance", b"", enrich)

    listed = rpc(BOOTHS).booths
    assert [(booth.id, len(booth.exchanges)) for booth in listed] == [
        (booth.id, len(booth.exchanges)) for booth in catalog.BOOTHS]
    for booth in listed:
        for line in booth.exchanges:
            assert line.unlocked, line.id
            reply = rpc(EXCHANGE, exchangeId=line.id, count=1)
            assert reply.results and reply.HasField("booth")
    for item in (PRESENT, PACK):
        assert rpc(BUY, shopItemId=item).rewards
    for number in range(5):
        for item in rpc(STOCK).marketItems:
            assert next(row for row in rpc(MARKET_BUY, number=item.number).marketItems
                        if row.number == item.number).soldOut
        rpc(RESET, isFree=not number)
    market_feature = next(row for row in context.features if isinstance(row, CoinMarket))
    for rarity in range(1, 20):
        assert market_feature._accessories(rarity) == accessories(rarity)
