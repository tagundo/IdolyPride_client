"""The three undated ticket gachas of the ordinary account.

Banners, buttons, costs and duplicate rewards are original master rows. The two
piece banners draw from their captured pools, which the masters reproduce. The
odds, and the pool of the ticket banner, are local policies; see
docs/gift-and-ticket-gacha.md. Draw and Probability use the same ``RATES``.
"""
from __future__ import annotations

import random

from .conditions import DAY_MS, jst_day
from .feature_context import Feature
from .grants import CARD, Resource, write_costs, write_results
from .rpc import RpcCode, RpcFailure
from .social import _validate_enums

_LIST, _DRAW, _HISTORY, _PROBABILITY = (
    "/api.Gacha/" + name for name in ("List", "Draw", "History", "Probability"))
_TICKET_GACHA, _ITEM_GACHA = 1, 2  # GachaType Normal and Item: the ticket and the piece banners.
WHOLE = 100_000  # The client divides by 1,000 to show a percentage.
# Banner identity: chance of each initial rarity, in thousandths of a percent.
RATES = {
    "gacha-item-21-0624-03-ticket-piece": {5: 3_500, 4: 15_000, 3: 81_500},
    "gacha-item-21-0624-04-ticket-r5-piece": {5: WHOLE},
    "gacha-ticket-21-0816-01-r5": {5: WHOLE},
}
# The three series that exist for exactly the 17 base idols.
_SERIES = {3: "-03-schl-00", 4: "-04-casl-00", 5: "-05-idol-00"}
# The draw sheet of the 6.1.1 client offers at most ten executions of these buttons.
_MOST_DRAWS = 10
# The history sheet of the client announces up to 100 results of the past 30 days.
HISTORY_KEPT, HISTORY_MS = 100, 30 * DAY_MS


def check_gacha(document):
    """Refuse a draw history that this version cannot read."""
    if set(document) != {"version", "history"} or document["version"] != 1 or type(document["history"]) is not list:
        raise ValueError("Unknown gacha history")
    for row in document["history"]:
        if (type(row) is not dict or set(row) != {"type", "gacha", "card", "time"}
                or any(type(row[key]) is not str or not row[key] for key in ("gacha", "card"))
                or type(row["type"]) is not int or row["type"] not in (_TICKET_GACHA, _ITEM_GACHA)
                or type(row["time"]) is not int or not 0 < row["time"] < 1 << 63):
            raise ValueError("Invalid gacha history row")


def _recent(rows, now_ms):
    """The results that the client announces, counted for each history sheet."""
    kept, counts = [], {}
    for row in rows:
        counts[row["type"]] = counts.get(row["type"], 0) + 1
        if counts[row["type"]] <= HISTORY_KEPT and row["time"] > now_ms - HISTORY_MS:
            kept.append(row)
    return kept


class Gacha(Feature):
    """Lists a banner while its ticket is owned, draws, and shows odds and history."""

    documents = {"gacha": check_gacha}
    rng = random.SystemRandom()

    def handle(self, path, plain, request_id):
        if path not in (_LIST, _DRAW, _HISTORY, _PROBABILITY) or not self._available():
            return None
        if path == _DRAW:
            return self.context.mutate(path, plain, self._draw, request_id=request_id, receipt=True)
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        if path == _LIST:
            self._list(response.gachas, self.context.read())
        elif path == _HISTORY:
            self._history(request, response)
        else:
            self._probability(request, response)
        return response.SerializeToString()

    def fill_home(self, home, snapshot):
        if self._available():
            self._list(home.gachaInfos, snapshot)

    def _available(self):
        return self.context.catalog.available("Gacha", "GachaButton", "CardDuplicateExp", "CardDuplicateReward")

    def _open(self, gacha, snapshot, now_ms):
        return self.context.conditions.satisfied(gacha["viewConditionId"], snapshot, now_ms)

    def _pool(self, gacha_id):
        """The equally likely cards of each rarity, from the highest rarity down."""
        cards = self.context.catalog.ids("Card", required=True)
        idols = sorted(card.removesuffix(_SERIES[3]) for card in cards if card.endswith(_SERIES[3]))
        pool = {rarity: [idol + _SERIES[rarity] for idol in idols] for rarity in RATES[gacha_id]}
        if not idols or any(cards.get(card, {}).get("initialRarity") != rarity
                            for rarity, row in pool.items() for card in row):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "The cards of this gacha are not in the local masters")
        return pool

    def _list(self, target, snapshot):
        """Add every open banner in identity order, as the official server does."""
        now_ms = self.context.now_ms()
        masters, saved = self.context.catalog.ids("Gacha"), {row.gachaButtonId: row for row in snapshot.gachaButtons}
        for identity in RATES:
            gacha = masters.get(identity)
            if gacha is None or not self._open(gacha, snapshot, now_ms):
                continue
            info = target.add(id=identity, unlocked=True)
            for button in gacha["buttonIds"]:
                row = saved.get(button)
                if row is None:
                    # An official list shows its own time for a button without a draw.
                    info.buttons.add(id=button, drawTime=now_ms)
                else:
                    info.buttons.add(id=button, totalCount=row.totalCount, drawTime=row.drawTime,
                                     todayCount=row.todayCount if jst_day(row.drawTime) == jst_day(now_ms) else 0)
            if gacha["gachaType"] == _ITEM_GACHA:
                for card in sorted(card for cards in self._pool(identity).values() for card in cards):
                    info.itemGachaRewards.add(resourceType=CARD, resourceId=card, amount=1)

    def _draw(self, tx):
        catalog, grants, times = self.context.catalog, self.context.grants, tx.request.execCount
        button = catalog.ids("GachaButton").get(tx.request.gachaButtonId)
        gacha = catalog.ids("Gacha").get(button["gachaId"]) if button is not None else None
        if (gacha is None or gacha["id"] not in RATES or button["id"] not in gacha["buttonIds"]
                or any(button.get(key) for key in ("limitCount", "discountCount", "bonusCount"))):
            raise RpcFailure(RpcCode.UNIMPLEMENTED, "Only the three ticket gachas can be drawn locally")
        if not 1 <= times <= _MOST_DRAWS:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "One to ten draws are required")
        if not self._open(gacha, tx.snapshot, tx.now_ms):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "This gacha is not open for the account")
        write_costs(grants.consume(tx, grants.cost(button["consumptionId"], times)), tx.response.consumptionResults)
        pool, rates = self._pool(gacha["id"]), RATES[gacha["id"]]
        rarities = self.rng.choices(list(rates), list(rates.values()), k=button["drawCount"] * times)
        cards = [self.rng.choice(pool[rarity]) for rarity in rarities]
        for card in cards:
            tx.response.rewards.add(resourceType=CARD, resourceId=card, amount=1)
        write_results(grants.grant(tx, [Resource(CARD, card, 1) for card in cards]), tx.response.rewardResults)
        self._count(tx, button["id"], times)
        history = (tx.load("gacha") or {"history": []})["history"]
        drawn = [{"type": gacha["gachaType"], "gacha": gacha["id"], "card": card, "time": tx.now_ms} for card in cards]
        tx.store("gacha", {"version": 1, "history": _recent(drawn + history, tx.now_ms)})

    @staticmethod
    def _count(tx, identity, times):
        saved = next((row for row in tx.snapshot.gachaButtons if row.gachaButtonId == identity), None)
        if saved is None:
            saved = tx.snapshot.gachaButtons.add(gachaButtonId=identity)
        if jst_day(saved.drawTime) != jst_day(tx.now_ms):
            saved.todayCount = 0
        saved.todayCount += times
        saved.totalCount += times
        saved.drawTime = tx.now_ms
        tx.touch(saved)
        button = tx.response.button
        button.id, button.todayCount, button.totalCount, button.drawTime = (
            identity, saved.todayCount, saved.totalCount, saved.drawTime)

    def _history(self, request, response):
        _validate_enums(request)
        document = self.context.document("gacha")
        for row in _recent(document["history"] if document is not None else (), self.context.now_ms()):
            if request.gachaType in (0, row["type"]):
                response.histories.add(gachaType=row["type"], drawTime=row["time"], gachaId=row["gacha"],
                                       resourceType=CARD, resourceId=row["card"], amount=1)

    def _probability(self, request, response):
        if request.gachaId not in RATES:
            raise RpcFailure(RpcCode.UNIMPLEMENTED, "Only the three ticket gachas have local odds")
        for rarity, cards in self._pool(request.gachaId).items():
            group = response.rarityProbabilityInfos.add(rarity=rarity, probability=RATES[request.gachaId][rarity])
            for card in cards:
                # Rounded down to three decimals, as the original notice says.
                group.probabilityInfos.add(resourceType=CARD, resourceId=card, amount=1,
                                           probability=group.probability // len(cards))
