"""The ticket gachas, the beginner gacha and the six memorial gachas of the ordinary account.

Banners, buttons, costs and duplicate rewards are original master rows. The two
piece banners draw from their captured pools, which the masters reproduce. The
memorial banners ended on 2026-11-30 and exist only while client_master_patch.py
has reopened them for the game as well. The pieces of promotions and fan events
draw items, accessories and two cards, as the masters list them for each range of
manager levels. All odds and most five-star pools are local policies; see
docs/gift-and-ticket-gacha.md. Draw and Probability use the same groups.
"""
from __future__ import annotations

import random
from typing import NamedTuple

from .client_errors import ClientError, ClientRefusal
from .conditions import DAY_MS, jst_day
from .feature_context import Feature
from .grants import CARD, STONE, Resource, write_costs, write_results
from .rpc import RpcCode, RpcFailure
from .social import _validate_enums

_LIST, _DRAW, _HISTORY, _PROBABILITY = (
    "/api.Gacha/" + name for name in ("List", "Draw", "History", "Probability"))
_NORMAL_GACHA, _ITEM_GACHA = 1, 2  # GachaType: the piece banners are item gachas.
WHOLE = 100_000  # The client divides by 1,000 to show a percentage.
_USUAL = {5: 3_500, 4: 15_000, 3: 81_500}
# Banner identity: chance of each initial rarity, in thousandths of a percent.
RATES = {
    "gacha-beginner-21-1126": _USUAL,
    "gacha-birthday-26-1030-01": _USUAL,
    "gacha-fes-26-1030-01": _USUAL,
    "gacha-item-21-0624-03-ticket-piece": _USUAL,
    "gacha-item-21-0624-04-ticket-r5-piece": {5: WHOLE},
    "gacha-limited-26-1030-01": _USUAL,
    "gacha-limited-26-1030-02": _USUAL,
    "gacha-link-26-1030-01": _USUAL,
    "gacha-normal-26-1030-01": _USUAL,
    "gacha-ticket-21-0816-01-r5": {5: WHOLE},
}
# Part of the five-star chance that belongs to each pickup card. The notice of the beginner
# banner promises its two cards; the pickups of the memorial banners are only its pictures.
PICKUP = {"gacha-beginner-21-1126": 750}
# The banners for the pieces of promotions and fan events, one for each range of manager levels. The masters list what is
# in them without amounts. These are the amounts of what has more than one; everything else comes once. Those from level 1
# on are captured, and those from level 180 on are the ones of solis-server, whose other lists equal the captured ones.
# The powder between them grows evenly in percent, a local policy.
_POWDER = {1: (60, 100, 180, 520, 870), 70: (90, 150, 270, 800, 1330), 130: (140, 220, 410, 1220, 2030),
           180: (210, 320, 630, 1870, 3110)}
WORK = {
    **{f"gacha-item-activity-fan-01-mlv-{level}-24-0701": {
        "item-card_skill": powder, "item-daily_quest_ticket_01": (1, 5)} for level, powder in _POWDER.items()},
    **{f"gacha-item-activity-promotion-01-mlv-{level}-24-0701": {
        "item-daily_quest_ticket_02": (1, 5)} for level in _POWDER}}
# The three series that exist for exactly the 17 base idols.
_SERIES = {3: "-03-schl-00", 4: "-04-casl-00", 5: "-05-idol-00"}
# The five-star cards that the original banners offered as permanent ones: a pickup of a
# gacha-normal, gacha-pick-set-bloom or gacha-pickup banner, and all cards idol-00.
_PERMANENT = {
    "ai": "chna-01 idol-00 rock-00 tact-00 yukt-00",
    "aoi": "circ-00 idol-00 past-00 vlnt-00 yukt-00",
    "chs": "alic-00 flow-00 idol-00 maid-00 pajm-00 rock-00 yukt-00",
    "hrk": "chna-00 idol-00 onep-00 pajm-00 sail-00",
    "kan": "chia-00 chna-00 idol-00",
    "kkr": "flow-00 idol-00 mizg-01 mizg-02",
    "kor": "idol-00 idol-03 nurs-00",
    "ktn": "circ-00 idol-00 poli-00 yukt-00",
    "mei": "casl-02 idol-00 mizg-02",
    "mhk": "chna-00 circ-00 idol-00 pajm-00 poli-00 wedd-00",
    "mna": "idol-00 msic-00",
    "ngs": "casl-02 flow-00 frut-00 idol-00 mizg-01 yukt-00",
    "rei": "casl-02 chia-00 idol-00 onep-00 rock-00 sail-00",
    "rio": "casl-02 halw-00 idol-00 pajm-00 past-00 wedd-00",
    "rui": "date-00 idol-00 mizg-01 yukt-00",
    "ski": "idol-00 kifj-00 mizg-02 onep-00 poli-00 ster-00 waso-00",
    "skr": "anml-00 chna-00 idol-00 sail-00",
    "smr": "frut-00 idol-00 idol-04 maid-00 mizg-01 seik-00",
    "suz": "angl-00 idol-00 mizg-01 seik-00 wedd-00",
    "szk": "angl-00 chna-00 idol-00 rock-00 sail-00 yukt-00",
    "yu": "casl-02 chna-00 idol-00 vlnt-00 wedd-01",
}
# The series that make up the pool of one kind of banner, and four more cards of the fes banners.
_ONLY_SERIES = {"birthday": {"birt"}, "fes": {"fest", "wdnc"}, "link": {"link"}}
_FES = frozenset(("card-ngs-05-maid-01", "card-suz-05-alic-00", "card-szk-05-alic-00", "card-yu-05-ster-00"))
# No original banner ever offered these two, nor the series "prem".
_NEVER = frozenset(("card-ktn-05-add-00", "card-mna-05-casl-04"))
# The units that the banners name: Tsuki no Tempest, LizNoir and IIIX; Sunny Peace, TRINITYAiLE and Mana Nagase.
_UNITS = {"gacha-limited-26-1030-01": ("1", "4", "6"), "gacha-limited-26-1030-02": ("2", "3", "5")}
# The draw sheet of the 6.1.1 client offers at most ten executions of a ticket button,
# and exactly one of a button that costs stones.
_MOST_DRAWS = 10
# The history sheet of the client announces up to 100 results of the past 30 days.
HISTORY_KEPT, HISTORY_MS = 100, 30 * DAY_MS
_NO_STONES = {"ja": "ブルーダイヤが足りません。", "ko": "무료 다이아가 부족합니다.", "en": "Not enough free gems."}


def _check_history(document, names, numbers):
    """Refuse a draw history that this version cannot read."""
    if set(document) != {"version", "history"} or document["version"] != 1 or type(document["history"]) is not list:
        raise ValueError("Unknown gacha history")
    for row in document["history"]:
        if (type(row) is not dict or set(row) != {*names, *numbers, "time"}
                or any(type(row[key]) is not str or not row[key] for key in names)
                or any(type(row[key]) is not int or not 0 < row[key] < 1 << 63 for key in (*numbers, "time"))):
            raise ValueError("Invalid gacha history row")


def check_gacha(document):
    _check_history(document, ("gacha", "card"), ("type",))
    if any(row["type"] not in (_NORMAL_GACHA, _ITEM_GACHA) for row in document["history"]):
        raise ValueError("Invalid gacha history row")


def check_items(document):
    _check_history(document, ("gacha", "id"), ("kind", "amount"))


class Group(NamedTuple):
    """Equally likely cards of one rarity that share one chance."""

    rarity: int
    chance: int  # Of WHOLE.
    cards: tuple[str, ...]
    pickup: bool = False


def _recent(rows, now_ms):
    """The results that the client announces, counted for each history sheet."""
    kept, counts = [], {}
    for row in rows:
        sheet = row.get("type", _ITEM_GACHA)
        counts[sheet] = counts.get(sheet, 0) + 1
        if counts[sheet] <= HISTORY_KEPT and row["time"] > now_ms - HISTORY_MS:
            kept.append(row)
    return kept


class Gacha(Feature):
    """Lists the banners that are open for the account, draws, and shows odds and history."""

    # The draws from ``WORK`` have a document of their own, because an older app reads only cards in the first one.
    documents = {"gacha": check_gacha, "gacha_items": check_items}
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
        """The game judges the same condition with its own table, so both must agree."""
        condition = gacha["viewConditionId"]
        return (condition in self.context.runtime.reopened_conditions
                or self.context.conditions.satisfied(condition, snapshot, now_ms)
                and (gacha["id"] not in WORK or bool(self._prizes(gacha["id"]))))

    def _groups(self, gacha_id) -> list[Group]:
        """The odds of a banner, from the highest rarity down; the chances add up to WHOLE."""
        cards = self.context.catalog.ids("Card", required=True)
        idols = sorted(card.removesuffix(_SERIES[3]) for card in cards if card.endswith(_SERIES[3]))
        pools = {rarity: tuple(idol + series for idol in idols) for rarity, series in _SERIES.items()}
        kind = gacha_id.split("-")[1]
        if kind not in ("item", "ticket"):
            pools[5] = self._five_stars(gacha_id, kind, cards)
        groups = [Group(rarity, chance, pools[rarity]) for rarity, chance in RATES[gacha_id].items()]
        if gacha_id in PICKUP:
            pickup = tuple(self.context.catalog.ids("Gacha")[gacha_id]["pickupCardIds"])
            chance = PICKUP[gacha_id] * len(pickup)
            groups[:1] = [Group(5, chance, pickup, True), groups[0]._replace(chance=groups[0].chance - chance)]
        if any(not group.cards or any(cards.get(card, {}).get("initialRarity") != group.rarity for card in group.cards)
               for group in groups):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "The cards of this gacha are not in the local masters")
        return groups

    def _five_stars(self, gacha_id, kind, cards):
        """The five-star cards of a banner that costs stones, beside its pickups."""
        permanent = {f"card-{idol}-05-{series}" for idol, row in _PERMANENT.items() for series in row.split()}
        series = {card: card.partition("-05-")[2].rpartition("-")[0]
                  for card, row in cards.items() if row["initialRarity"] == 5}
        if kind in ("beginner", "normal"):
            chosen = permanent
        elif kind in _ONLY_SERIES:
            chosen = [card for card in series if series[card] in _ONLY_SERIES[kind] or kind == "fes" and card in _FES]
        else:
            # Limited cards are what is left of the idols of these units.
            elsewhere = permanent.union(_FES, _NEVER)
            other_series = {"prem"}.union(*_ONLY_SERIES.values())
            idols = {identity for identity, row in self.context.catalog.ids("Character", required=True).items()
                     if row["characterGroupId"].removeprefix("character_group_") in _UNITS[gacha_id]}
            chosen = [card for card in series if cards[card]["characterId"] in idols
                      and series[card] not in other_series and card not in elsewhere]
        return tuple(sorted(chosen))

    def _prizes(self, gacha_id) -> list[Resource]:
        """Everything in a banner of ``WORK``, each as likely as the others, in the order of the captured lists.

        Nothing where the masters do not name it; then the banner stays closed.
        """
        listed = self.context.catalog.rewards().get("rd-gacha-ratio-" + gacha_id.removeprefix("gacha-"), ())
        amounts = WORK[gacha_id]
        return [Resource(*row) for row in sorted(
            (kind, identity, amount) for kind, identity, _none in listed for amount in amounts.get(identity, (1,)))]

    def _list(self, target, snapshot):
        """Add every open banner in identity order, as the official server does."""
        now_ms = self.context.now_ms()
        masters, saved = self.context.catalog.ids("Gacha"), {row.gachaButtonId: row for row in snapshot.gachaButtons}
        for identity in sorted((*RATES, *WORK)):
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
                prizes = self._prizes(identity) if identity in WORK else [
                    Resource(CARD, card, 1) for card in sorted(
                        card for group in self._groups(identity) for card in group.cards)]
                _write(prizes, info.itemGachaRewards)

    def _draw(self, tx):
        catalog, grants, times = self.context.catalog, self.context.grants, tx.request.execCount
        button = catalog.ids("GachaButton").get(tx.request.gachaButtonId)
        gacha = catalog.ids("Gacha").get(button["gachaId"]) if button is not None else None
        if (gacha is None or gacha["id"] not in (*RATES, *WORK) or button["id"] not in gacha["buttonIds"]
                or any(button.get(key) for key in ("limitCount", "discountCount", "bonusCount"))):
            raise RpcFailure(RpcCode.UNIMPLEMENTED, "This gacha cannot be drawn locally")
        stones = any(row.kind == STONE for row in grants.cost(button["consumptionId"]))
        if not 1 <= times <= (1 if stones else _MOST_DRAWS):
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "The game cannot ask for this number of draws")
        if not self._open(gacha, tx.snapshot, tx.now_ms):
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "This gacha is not open for the account")
        cost = grants.cost(button["consumptionId"], times)
        if stones and grants.missing(tx, cost):
            # The game adds paid stones to its own check, so it can ask for a draw that only they would pay.
            raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "not enough free stones", ClientError.RESOURCE_NOT_ENOUGH,
                                action="continue_dialog", message=_NO_STONES[self.context.runtime.language])
        write_costs(grants.consume(tx, cost), tx.response.consumptionResults)
        count = button["drawCount"] * times
        if gacha["id"] in WORK:
            prizes = self._prizes(gacha["id"])
            drawn = [self.rng.choice(prizes) for _draw in range(count)]
            name, rows = "gacha_items", [{"gacha": gacha["id"], "kind": row.kind, "id": row.id, "amount": row.amount,
                                          "time": tx.now_ms} for row in drawn]
        else:
            groups = self._groups(gacha["id"])
            chosen = self.rng.choices(groups, [group.chance for group in groups], k=count)
            drawn = [Resource(CARD, self.rng.choice(group.cards), 1) for group in chosen]
            name, rows = "gacha", [{"type": gacha["gachaType"], "gacha": gacha["id"], "card": row.id, "time": tx.now_ms}
                                   for row in drawn]
        _write(drawn, tx.response.rewards)
        write_results(grants.grant(tx, drawn), tx.response.rewardResults)
        self._count(tx, button["id"], times)
        history = (tx.load(name) or {"history": []})["history"]
        tx.store(name, {"version": 1, "history": _recent(rows + history, tx.now_ms)})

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
        cards, items = ((self.context.document(name) or {"history": []})["history"] for name in ("gacha", "gacha_items"))
        # Both lists begin with the newest draw, and sorting leaves the results of one draw in their order.
        rows = sorted((*cards, *items), key=lambda row: -row["time"])
        for row in _recent(rows, self.context.now_ms()):
            if request.gachaType in (0, row.get("type", _ITEM_GACHA)):
                response.histories.add(
                    gachaType=row.get("type", _ITEM_GACHA), drawTime=row["time"], gachaId=row["gacha"],
                    resourceType=row.get("kind", CARD), resourceId=row.get("card") or row["id"], amount=row.get("amount", 1))

    def _probability(self, request, response):
        if request.gachaId in WORK:
            prizes = self._prizes(request.gachaId)
            if not prizes:
                raise RpcFailure(RpcCode.FAILED_PRECONDITION, "The rewards of this gacha are not in the local masters")
            for row in prizes:
                response.probabilityInfos.add(resourceType=row.kind, resourceId=row.id, amount=row.amount,
                                              probability=WHOLE // len(prizes))
            return
        if request.gachaId not in RATES:
            raise RpcFailure(RpcCode.UNIMPLEMENTED, "This gacha has no local odds")
        shown = {rarity: response.rarityProbabilityInfos.add(rarity=rarity, probability=chance)
                 for rarity, chance in RATES[request.gachaId].items()}
        for group in self._groups(request.gachaId):
            for card in group.cards:
                # Rounded down to three decimals, as the original notice says.
                shown[group.rarity].probabilityInfos.add(
                    resourceType=CARD, resourceId=card, amount=1, probability=group.chance // len(group.cards),
                    isRatioUp=group.pickup)


def _write(resources, target):
    for row in resources:
        target.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)
