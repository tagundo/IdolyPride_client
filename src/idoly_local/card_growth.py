"""Card growth and item sale: Card.Enhance to RankUp and Item.Sell (item 1).

Level, star and rank requests name the state they want, so a resent one finds it
reached and costs nothing. Skill, ability and sale requests do not, so their
reply is kept under x-app-request-id. Costs and caps come from the masters and
the 6.1.1 card screen; docs/card-growth-support.md lists the local policies.
"""
from __future__ import annotations

from .card_projection import grow_card
from .feature_context import Feature
from .grants import GOLD, ITEM, Resource
from .rpc import RpcCode, RpcFailure

LESSON_PIECE, POTENTIAL_PIECE, _BLOOM_PIECE = "item-card_enhance", "item-card_rank", "item-card_limit_break"
SKILL_POWDER, YELL_POWDER = "item-card_skill", "item-card_ability"
_RANK_LOCK = 29  # FunctionLock type of the rank button.
_FIRST_PICTURE, _SECOND_PICTURE_RARITY = 1, 5


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Card growth: " + reason)


def function_open(tx, lock: int) -> bool:
    """True when the original FunctionLock of this type is open for the account."""
    rows = [row for row in tx.context.catalog.rows("FunctionLock", required=True) if row["type"] == lock]
    return len(rows) == 1 and tx.context.conditions.satisfied(rows[0]["unlockConditionId"], tx.snapshot, tx.now_ms)


class CardGrowth(Feature):
    """Owned cards grow by original costs; nothing here gives a material."""

    media = True  # Only for Card.Enhance, which that account always had.

    def handle(self, path, plain, request_id):
        if self.context.media_mode and path != "/api.Card/Enhance":
            return None
        change = {"/api.Card/Enhance": self._enhance, "/api.Card/LimitBreak": self._limit_break,
                  "/api.Card/RankUp": self._rank_up}.get(path)
        if change is not None:
            return self.context.mutate(path, plain, change)
        change = {"/api.Card/SkillEnhance": self._skill, "/api.Card/LiveAbilityEnhance": self._live_ability,
                  "/api.Card/ActivityAbilityEnhance": self._activity_ability, "/api.Item/Sell": self._sell}.get(path)
        if change is not None:
            return self.context.mutate(path, plain, change, request_id=request_id, receipt=True)
        return None

    def on_login(self, tx, login):
        """Complete the cards of local starters, whose seed left out two facts.

        Without the EXP of its stars the client asks too many pieces for the next
        one, and a fixed first picture would hide the one that five stars bring.
        """
        if not self.context.catalog.available("Card", "CardRarity"):
            return
        known = self.context.catalog.ids("Card")
        for card in tx.snapshot.cards:
            changed = card.cardId in known and self.context.cards.normalize_starter(card)
            if card.displayType == _FIRST_PICTURE and card.rarity < _SECOND_PICTURE_RARITY:
                card.displayType, changed = 0, True
            if changed:
                tx.touch(card)

    @staticmethod
    def _card(tx):
        rows = [row for row in tx.snapshot.cards if row.cardId == tx.request.cardId]
        if not rows:
            _fail("the requested card is not owned", RpcCode.INVALID_ARGUMENT)
        if len(rows) != 1:
            _fail("the account has ambiguous card rows")
        return rows[0]

    def _reached(self, tx, card, piece):
        """Answer a resent request with everything its lost reply may have changed."""
        opened = self.context.cards.stories(card)
        tx.touch(card, tx.snapshot.user, *(row for row in tx.snapshot.cards if row.supported),
                 *(row for row in tx.snapshot.items if row.itemId == piece),
                 *(row for row in tx.snapshot.stories if row.storyId in opened))

    def _pay(self, tx, item, amount):
        self.context.grants.consume(tx, [Resource(ITEM, item, amount)])

    def _enhance(self, tx):
        cards, card, target = self.context.cards, self._card(tx), tx.request.level
        if target == card.baseLevel:
            return self._reached(tx, card, LESSON_PIECE)
        if target < card.baseLevel or target not in cards.levels:
            _fail("the requested level is not above the current one", RpcCode.INVALID_ARGUMENT)
        if card.supported:
            _fail("an assisted card cannot gain levels")
        cards.normalize_starter(card)
        if target > cards.level_cap(card, tx.snapshot.user.managerLevel):
            _fail("the requested level is above the current limit", RpcCode.INVALID_ARGUMENT)
        self._pay(tx, LESSON_PIECE, cards.levels[target] - card.totalExp)
        card.lastEnhanceTime = max(card.lastEnhanceTime, tx.now_ms)
        grow_card(tx, card, total_exp=cards.levels[target])
        if self.context.media_mode:
            # missions.py is off there, so the one saved achievement still moves here.
            from .card_level_missions import advance_mission
            mission = advance_mission(tx.snapshot, self.context.catalog, card.lastEnhanceTime)
            if mission is not None:
                tx.touch(mission)

    def _limit_break(self, tx):
        cards, card, target = self.context.cards, self._card(tx), tx.request.rarity
        if target == card.rarity:
            return self._reached(tx, card, _BLOOM_PIECE)
        if target != card.rarity + 1 or target not in cards.rarities:
            _fail("only the next star can be opened", RpcCode.INVALID_ARGUMENT)
        cards.normalize_starter(card)
        self._pay(tx, _BLOOM_PIECE, cards.rarities[target] - card.rarityTotalExp)
        grow_card(tx, card, rarity_total_exp=cards.rarities[target])

    def _rank_up(self, tx):
        cards, card, target = self.context.cards, self._card(tx), tx.request.rank
        if target > 0 and target == card.rank:
            return self._reached(tx, card, POTENTIAL_PIECE)
        if target != card.rank + 1 or target not in cards.ranks:
            _fail("only the next rank can be opened", RpcCode.INVALID_ARGUMENT)
        if not function_open(tx, _RANK_LOCK):
            _fail("potential ranks are still locked")
        if card.baseLevel != self._card_limit(card):
            _fail("the card is below its level limit")
        self._pay(tx, POTENTIAL_PIECE, cards.ranks[target] - card.rankTotalExp)
        grow_card(tx, card, rank_total_exp=cards.ranks[target])

    def _card_limit(self, card):
        """Limit from stars and rank only; the manager level does not count here."""
        rarity = {row["rarity"]: row["levelLimit"] for row in self.context.catalog.rows("CardRarity")}
        rank = {row["rank"]: row["levelLimitUpAmount"] for row in self.context.catalog.rows("CardRank")}
        return rarity[card.rarity] + rank[card.rank]

    def _skill(self, tx):
        card = self._train(tx, "Skill", tx.request.skillId, SKILL_POWDER,
                           {"skillId" + slot: "skillLevel" + slot for slot in "1234"})
        # Missions count skills only; the client has another type for abilities.
        tx.emit("skill_level_up", card_id=card.cardId, levels=1)

    def _live_ability(self, tx):
        self._train(tx, "LiveAbility", tx.request.abilityId, YELL_POWDER, {"liveAbilityId": "liveAbilityLevel"})

    def _activity_ability(self, tx):
        self._train(tx, "ActivityAbility", tx.request.abilityId, YELL_POWDER,
                    {"activityAbilityId": "activityAbilityLevel"})

    def _train(self, tx, table, identity, powder, slots):
        """Raise one learned skill or ability by exactly one level."""
        cards, card, assist = self.context.cards, self._card(tx), tx.snapshot.user.cardSupportLevel
        cards.normalize_starter(card)
        cards.verify(card)
        cards.apply(card, assist)
        slot = next((level for name, level in slots.items() if identity and getattr(card, name) == identity), None)
        if slot is None:
            _fail("the card has not learned this skill", RpcCode.INVALID_ARGUMENT)
        master = self.context.catalog.ids(table, required=True)[identity]
        target = getattr(card, slot) + 1
        step = next((row for row in master["levels"] if row["level"] == target), None)
        if step is None:
            _fail("the skill is at its highest level")
        if card.level < step["requiredCardLevel"]:
            _fail("the next skill level needs a higher card level")
        self._pay(tx, powder, step["requiredItemAmount"])
        setattr(card, slot, target)
        cards.apply(card, assist)
        tx.touch(card)
        return card

    def _sell(self, tx):
        identity, amount = tx.request.itemId, tx.request.amount
        item = self.context.catalog.ids("Item", required=True).get(identity)
        if item is None or amount < 1:
            _fail("a known item and a positive amount are required", RpcCode.INVALID_ARGUMENT)
        price = int(item.get("salePrice") or 0)
        if price < 1:
            _fail("this item cannot be sold")
        self._pay(tx, identity, amount)
        self.context.grants.grant(tx, [Resource(GOLD, "", price * amount)])
