"""The shop, the coin market and the exchange booths of the ordinary account.

Nothing here costs money or paid stones: the diamond shop stays closed, no item
has a store product, and grants.py pays with free stones only. Which rows are
official and which are local policies is listed in docs/shops.md; the rows
themselves are in shop_catalog.py.
"""
from __future__ import annotations

import random

from . import shop_catalog as catalog
from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .grants import GOLD, STONE, Resource, write_results
from .periods import Period, check_counters, jst_date, next_start, number, use, used
from .rpc import RpcCode, RpcFailure

_SHOP_LIST, _SHOP_ITEMS, _SHOP_BUY = ("/api.Shop/" + name for name in ("List", "ListItem", "Purchase"))
_MARKET, _MARKET_BUY, _MARKET_RESET = ("/api.Market/" + name for name in ("ListItem", "Purchase", "Reset"))
_BOOTHS, _EXCHANGE = "/api.Exchange/List", "/api.Exchange/Execute"
_SLOTS = 100  # A market number is the number of the stock times this, plus the slot.
_MOST_AT_ONCE = 9_999  # The slider of the exchange sheet ends here.
_RESET = "reset"
_BATTLES = "cd-clear-area-main-011", "cd-is_pvp_open"  # Original conditions: VENUS battles can be played now.
# The market screen reacts to its two errors only when the reply also says to go on, with a text to show. It then
# reloads by itself at noon and midnight, but not when only the reply of a reset was lost.
_STALE = catalog.Text("商品が入れ替わりました。表示が変わらない場合は、マーケットを開き直してください。",
                      "상품이 교체되었습니다. 목록이 그대로면 마켓을 다시 열어 주세요.",
                      "The items have changed. If the list stays the same, open the market again.")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local shop: " + reason)


def _counters(document):
    return document["counters"] if document is not None else {}


def _left(counters, row, now_ms):
    """How often a limited row can still be bought in its period."""
    return max(row.limit - used(counters, row.id, row.period, now_ms), 0)


def _check_limits(document):
    """The document of the shop and of the booths: how often each row was bought."""
    if set(document) != {"version", "counters"} or document["version"] != 1:
        raise ValueError("unknown purchase counters")
    check_counters(document["counters"])


def check_market(document):
    """Refuse a stock that this version did not write."""
    if (set(document) != {"version", "stock", "half_day", "items", "resets"} or document["version"] != 1
            or type(document["items"]) is not list or not document["items"]
            or any(type(document[name]) is not int or not 0 < document[name] < 1 << 24
                   for name in ("stock", "half_day"))):
        raise ValueError("unknown market stock")
    check_counters(document["resets"])
    slots = set()
    for item in document["items"]:
        if (type(item) is not dict or set(item) != {"slot", "kind", "price", "discount", "reward", "sold"}
                or any(type(item[name]) is not int for name in ("slot", "kind", "price", "discount"))
                or item["slot"] in slots or not 0 < item["slot"] < _SLOTS or item["kind"] not in (GOLD, STONE)
                or not 0 < item["price"] < 1 << 31 or not 0 <= item["discount"] < 1000
                or type(item["reward"]) is not str or not item["reward"] or type(item["sold"]) is not bool):
            raise ValueError("invalid market item")
        slots.add(item["slot"])


class Shops(Feature):
    """The present of the day and one pack for free stones. The page also needs the tile of the closed shop."""

    documents = {"shops": _check_limits}

    def handle(self, path, plain, request_id):
        if path not in (_SHOP_LIST, _SHOP_ITEMS, _SHOP_BUY) or not self.context.catalog.available("Item", "Reward"):
            return None
        if not self._items():  # The page would fail on an empty list.
            _fail("the masters know none of its items")
        if path == _SHOP_BUY:
            return self.context.mutate(path, plain, self._buy, request_id=request_id, receipt=True)
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        if path == _SHOP_LIST:
            for identity, kind, name, order, (color, background), thumbnail in catalog.SHOPS:
                response.shops.add(id=identity, type=kind, name=self.context.runtime.text(name), order=order,
                                   colorCode=color, backgroundColorCode=background, thumbnailAssetId=thumbnail,
                                   resetTimingType=Period.NEVER)
        elif request.shopId != catalog.SHOP:
            _fail("this shop is closed or unknown")
        else:
            self._list(response.shopItems)
        return response.SerializeToString()

    def fill_home(self, home, snapshot):
        """The closed shop is left out: the client would show its badge for as long as nobody can enter it."""
        items = self._items()
        if not items:
            return
        home.shopIds.append(catalog.SHOP)
        home.notiNormalShopItem.shopId = catalog.SHOP
        home.notiNormalShopItem.shopItemIds.extend(row.id for row in items)
        now_ms, counters = self.context.now_ms(), _counters(self.context.document("shops"))
        home.isDefaultNormalShopFreeItemStockExist = any(
            _left(counters, row, now_ms) for row in items if not row.consumption)

    def _items(self):
        """The rows whose items the installed masters know."""
        known = self.context.catalog.ids("Item")
        return [row for row in catalog.SHOP_ITEMS if all(item in known for item in row.contents)]

    def _list(self, target):
        now_ms, counters = self.context.now_ms(), _counters(self.context.document("shops"))
        color, background = catalog.SHOP_COLORS
        for row in self._items():
            # A sold-out row stays in the list, as in the official one.
            target.add(id=row.id, name=self.context.runtime.text(row.name), description=self.context.runtime.text(row.description),
                       consumptionId=row.consumption, rewardId=row.reward, thumbnailAssetId=row.thumbnail,
                       purchaseLimit=row.limit, leftCount=_left(counters, row, now_ms), order=row.order,
                       resetTimingType=row.period, nextResetTime=next_start(row.period, now_ms), unlocked=True,
                       colorCode=color, backgroundColorCode=background)

    def _buy(self, tx):
        row = next((row for row in self._items() if row.id == tx.request.shopItemId), None)
        if row is None:
            _fail("this item is not sold here", RpcCode.INVALID_ARGUMENT)
        counters = _counters(tx.load("shops"))
        if not _left(counters, row, tx.now_ms):
            _fail("this item is sold out for now")
        grants = self.context.grants
        if row.consumption:
            grants.consume(tx, grants.cost(row.consumption))
        write_results(grants.grant(tx, grants.resources(row.reward)), tx.response.rewards)
        use(counters, row.id, row.period, tx.now_ms)
        tx.store("shops", {"version": 1, "counters": counters})


class CoinMarket(Feature):
    """A stock that lasts until 00:00 or 12:00 JST or the next reset, whichever comes first."""

    documents = {"market": check_market}
    rng = random.SystemRandom()

    def handle(self, path, plain, request_id):
        if path not in (_MARKET, _MARKET_BUY, _MARKET_RESET) or not self.context.catalog.available("Item", "Accessory"):
            return None
        if path != _MARKET:
            return self.context.mutate(path, plain, self._buy if path == _MARKET_BUY else self._reset,
                                       request_id=request_id, receipt=True)
        now_ms, market = self.context.now_ms(), self.context.document("market")
        if not self._current(market, now_ms):
            return self.context.mutate(path, plain, self._open)
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        self._show(response, market, now_ms)
        return response.SerializeToString()

    @staticmethod
    def _current(market, now_ms):
        """A stock lasts until its half day is over, also when the clock was moved back, like every other limit."""
        return market is not None and market["half_day"] >= number(Period.HALF_DAY, now_ms)

    @staticmethod
    def _show(response, market, now_ms):
        for item in market["items"]:
            response.marketItems.add(
                number=market["stock"] * _SLOTS + item["slot"], consumptionResourceType=item["kind"],
                baseAmount=item["price"], discountAmount=CoinMarket._price(item), rewardId=item["reward"],
                discountRatePermil=item["discount"], soldOut=item["sold"])
        fields = response.DESCRIPTOR.fields_by_name
        if "freeResetRemainCount" in fields:
            resets = used(market["resets"], _RESET, Period.HALF_DAY, now_ms)
            response.freeResetRemainCount = int(not resets)
            response.resetRemainCount = catalog.RESETS - max(resets, 1)
            response.requiredResetStoneAmount = catalog.RESET_STONES
        if "nextResetTime" in fields:
            response.nextResetTime = next_start(Period.HALF_DAY, now_ms)

    @staticmethod
    def _price(item):
        return item["price"] * (1000 - item["discount"]) // 1000

    def _open(self, tx):
        """The first look at a new half day decides its stock."""
        market = tx.load("market")
        if not self._current(market, tx.now_ms):
            market = self._restock(tx, market)
        self._show(tx.response, market, tx.now_ms)

    def _restock(self, tx, market):
        items, known = [], self.context.catalog.ids("Item")
        sale = jst_date(tx.now_ms)[2] in catalog.DISCOUNT_DAYS
        battles = all(self.context.conditions.satisfied(name, tx.snapshot, tx.now_ms) for name in _BATTLES)
        for slot, kind, price, rewards in catalog.market_stock(tx.snapshot.user.managerLevel, self._accessories, battles):
            rewards = [reward for reward in rewards if reward.split(";")[1] != "item" or reward.split(";")[2] in known]
            if rewards:
                items.append({"slot": slot, "kind": kind, "price": price, "reward": self.rng.choice(rewards),
                              "discount": catalog.DISCOUNT_DAY_RATE if sale else self.rng.choices(
                                  list(catalog.DISCOUNTS), list(catalog.DISCOUNTS.values()))[0], "sold": False})
        if not items:  # The screen would fail on an empty list.
            _fail("the masters know nothing that the market sells")
        last = market if market is not None else {"stock": 0, "half_day": 0, "resets": {}}
        # A reset under a clock that was moved back must not end the half day that is saved.
        market = {"version": 1, "stock": last["stock"] + 1, "items": items, "resets": last["resets"],
                  "half_day": max(last["half_day"], number(Period.HALF_DAY, tx.now_ms))}
        tx.store("market", market)
        return market

    def _accessories(self, rarity):
        """The six ordinary accessories of a rarity, without those of one idol or group."""
        return sorted(row["id"] for row in self.context.catalog.rows("Accessory") if row.get("rarity") == rarity
                      and not (row.get("characterId") or row.get("characterGroupId") or row.get("limitBreakPhase")))

    def _expired(self, error, details):
        raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local market: " + details, error, action="continue_toast",
                            message=self.context.runtime.text(_STALE))

    def _buy(self, tx):
        market = tx.load("market")
        stock, slot = divmod(tx.request.number, _SLOTS)
        shown = market["items"] if self._current(market, tx.now_ms) and market["stock"] == stock else ()
        item = next((item for item in shown if item["slot"] == slot and not item["sold"]), None)
        if item is None:
            self._expired(ClientError.MARKET_ITEM_EXPIRED, "this item is sold or its stock was replaced")
        grants = self.context.grants
        grants.consume(tx, [Resource(item["kind"], "", self._price(item))])
        grants.grant(tx, grants.resources(item["reward"]))
        tx.snapshot.totalCount.marketExchangeCount += 1
        tx.touch(tx.snapshot.totalCount)
        item["sold"] = True
        tx.store("market", market)
        self._show(tx.response, market, tx.now_ms)

    def _reset(self, tx):
        market = tx.load("market")
        resets = used(market["resets"], _RESET, Period.HALF_DAY, tx.now_ms) if market is not None else 0
        if (not self._current(market, tx.now_ms) or tx.request.isFree != (not resets) or resets >= catalog.RESETS):
            self._expired(ClientError.MARKET_RESET_EXPIRED, "the resets have changed since the list was read")
        if resets:
            self.context.grants.consume(tx, [Resource(STONE, "", catalog.RESET_STONES)])
        use(market["resets"], _RESET, Period.HALF_DAY, tx.now_ms)
        self._show(tx.response, self._restock(tx, market), tx.now_ms)


class ExchangeBooths(Feature):
    """The standing booths. Monthly ones keep one line-up whose limits start again on the first."""

    documents = {"exchange": _check_limits}
    _TABLES = {"item": "Item", "accessory": "Accessory", "card_rarity_exp": "Card", "photo_pose": "PhotoPose"}
    _NAMELESS = ("gold", "activate_photo_shooting_story_ticket")

    def handle(self, path, plain, request_id):
        if path not in (_BOOTHS, _EXCHANGE) or not self._available():
            return None
        if path == _EXCHANGE:
            return self.context.mutate(path, plain, self._exchange, request_id=request_id, receipt=True)
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        snapshot, now_ms = self.context.read(), self.context.now_ms()
        counters = _counters(self.context.document("exchange"))
        for booth in catalog.BOOTHS:
            rows = list(self._visible(booth, snapshot, now_ms))
            if rows:
                self._show(response.booths.add(), booth, rows, snapshot, counters, now_ms)
        return response.SerializeToString()

    def fill_home(self, home, snapshot):
        if self._available():
            now_ms = self.context.now_ms()
            home.exchangeBoothIds.extend(sorted(booth.id for booth in catalog.BOOTHS
                                                if next(self._visible(booth, snapshot, now_ms), None)))

    def _available(self):
        return self.context.catalog.available("Condition", "Item", "Accessory", "Card", "PhotoPose")

    def _holds(self, condition, snapshot, now_ms):
        return self.context.conditions.satisfied(condition, snapshot, now_ms)

    def _visible(self, booth, snapshot, now_ms):
        """The lines of an open booth that the account can see, as far as the masters know their rewards."""
        if (booth.resource and not self._known("item", booth.resource) or not self._holds(booth.view, snapshot, now_ms)
                or not self._holds(booth.unlock, snapshot, now_ms)):
            return
        for order, row in enumerate(booth.exchanges, 1):
            if self._known(*row.reward.split(";")[:2]) and self._holds(row.view, snapshot, now_ms):
                yield order, row

    def _known(self, kind, identity):
        catalog = self.context.catalog
        if kind == "photo_recipe":  # Reading the recipes for every Home would cost 2 MB; a test knows them all.
            return catalog.available("PhotoRecipe")
        return kind in self._NAMELESS or identity in catalog.ids(self._TABLES[kind])

    def _line(self, target, order, row, snapshot, counters, now_ms):
        """Without a name and a text the client shows those of the reward, in its own language."""
        target.id, target.rewardId, target.order = row.id, "rd_auto;" + row.reward, order
        target.requiredResourceAmount, target.exchangeLimit = row.price, row.limit
        target.leftCount = _left(counters, row, now_ms)
        target.resetTimingType, target.nextResetTime = row.period, next_start(row.period, now_ms)
        target.unlocked = self._unlocked(row, snapshot, now_ms)
        target.viewConditionId, target.unlockConditionId, target.assetId = row.view, row.unlock, row.image

    def _unlocked(self, row, snapshot, now_ms):
        kind, identity, _amount = row.reward.split(";")
        if kind == "photo_pose":
            # The text of the original condition is "already owned", but its setting is empty.
            return all(pose.photoPoseId != identity for pose in snapshot.photoPoses)
        return self._holds(row.unlock, snapshot, now_ms)

    def _show(self, target, booth, rows, snapshot, counters, now_ms):
        target.id, target.name, target.order = booth.id, self.context.runtime.text(booth.name), booth.order
        target.bannerAssetId, target.iconAssetId = booth.banner, booth.icon
        target.requiredResourceType, target.requiredResourceId = booth.kind, booth.resource
        target.resetTimingType, target.nextResetTime = booth.period, next_start(booth.period, now_ms)
        target.colorCode, target.backgroundColorCode, target.unlocked = booth.color, booth.background, True
        for order, row in rows:
            self._line(target.exchanges.add(), order, row, snapshot, counters, now_ms)

    def _exchange(self, tx):
        count, snapshot, now_ms = tx.request.count, tx.snapshot, tx.now_ms
        booth = next((booth for booth in catalog.BOOTHS
                      if any(row.id == tx.request.exchangeId for row in booth.exchanges)), None)
        if booth is None or not 1 <= count <= _MOST_AT_ONCE:
            _fail("one known line and 1 to 9,999 exchanges are required", RpcCode.INVALID_ARGUMENT)
        order, row = next((entry for entry in self._visible(booth, snapshot, now_ms)
                           if entry[1].id == tx.request.exchangeId), (0, None))
        if row is None or not self._unlocked(row, snapshot, now_ms):
            _fail("this exchange is not open for the account")
        counters = _counters(tx.load("exchange"))
        if row.limit and count > _left(counters, row, now_ms):
            _fail("fewer exchanges are left")
        grants = self.context.grants
        grants.consume(tx, [Resource(booth.kind, booth.resource, row.price * count)])
        rewards = [Resource(reward.kind, reward.id, reward.amount * count)
                   for reward in grants.resources("rd_auto;" + row.reward)]
        write_results(grants.grant(tx, rewards), tx.response.results)
        if row.limit:
            use(counters, row.id, row.period, now_ms, count)
            tx.store("exchange", {"version": 1, "counters": counters})
        self._line(tx.response.afterExchangeItem, order, row, snapshot, counters, now_ms)
        rows = list(self._visible(booth, snapshot, now_ms))
        if rows:  # Without a booth the client returns to the list, as it must when the last ticket is spent.
            self._show(tx.response.booth, booth, rows, snapshot, counters, now_ms)
