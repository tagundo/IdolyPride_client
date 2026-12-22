"""Level assist and card reset: ReleaseSupport, SetSupport, RemoveSupport and Reset of api.Card (item 2.7).

The five highest cards lift weaker ones to the lowest level among them, for as
long as these stand in an assist slot. Leaving a slot and a contract renewal
give materials back. Both sums repeat the 6.1.1 screens, which show them before
the player agrees: UserCard.GetItemsWhenRemoveSupportCard (0x479efa8) and
GetItemsWhenReset (0x47a02a0). docs/card-growth-support.md lists the local rules.
"""
from __future__ import annotations

from .card_growth import LESSON_PIECE, POTENTIAL_PIECE, SKILL_POWDER, YELL_POWDER, function_open
from .feature_context import Feature
from .grants import ITEM, STONE, Resource
from .rpc import RpcCode, RpcFailure

_SUPPORT_LOCK, _RESET_LOCK = 11, 15  # FunctionLock types, both open after area 8.
_FIRST_SLOTS = 3  # Two official accounts without a bought slot have three. No master names the number.
_TRAINERS = 5
_MINUTE = 60_000
# Trained level field, the Card field that names what it trains, and the material.
_SKILLS = tuple(("skillLevel" + slot, "skillId" + slot, "Skill", SKILL_POWDER) for slot in "1234")
_YELLS = (("liveAbilityLevel", "liveAbilityId", "LiveAbility", YELL_POWDER),
          ("activityAbilityLevel", "activityAbilityId", "ActivityAbility", YELL_POWDER))


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Card support: " + reason)


class CardSupport(Feature):
    """Assist slots and contract renewal of the ordinary account."""

    # Home unlocks the button, and the screen itself shows the second page (0x519e35c, 0x5192224).
    tutorials = frozenset({10, 19})

    def handle(self, path, plain, request_id):
        if path == "/api.Card/SetSupport":
            return self.context.mutate(path, plain, self._set)
        change = {"/api.Card/ReleaseSupport": self._release, "/api.Card/RemoveSupport": self._remove,
                  "/api.Card/Reset": self._reset}.get(path)
        if change is None:
            return None
        return self.context.mutate(path, plain, change, request_id=request_id, receipt=True)

    def settle(self, tx):
        """Give a local account its first slots, and the assist level of its cards, as soon as the function opens."""
        if (not self.context.catalog.available("FunctionLock", "Condition", "Area", "CardLevel", "Setting")
                or not function_open(tx, _SUPPORT_LOCK)):
            return
        user = tx.snapshot.user
        slots = _FIRST_SLOTS + user.cardSupportReleaseCount
        if user.cardSupportMaxNumber >= slots:
            return
        user.cardSupportMaxNumber = slots
        if not any(card.supported for card in tx.snapshot.cards):
            user.cardSupportLevel = max(user.cardSupportLevel, self.context.cards.assist_level(tx.snapshot.cards))
        tx.touch(user)

    # Level assist

    def _release(self, tx):
        if not function_open(tx, _SUPPORT_LOCK):
            _fail("level assist is still locked")
        user = tx.snapshot.user
        rows = [row for row in self.context.catalog.rows("CardSupportRelease", required=True)
                if row["count"] == user.cardSupportReleaseCount + 1]
        if len(rows) != 1:
            _fail("every assist slot is open")
        cost = (Resource(STONE, "", rows[0]["stoneAmount"]) if tx.request.useStone
                else Resource(ITEM, rows[0]["itemId"], rows[0]["itemAmount"]))
        self.context.grants.consume(tx, [cost])
        user.cardSupportReleaseCount += 1
        user.cardSupportMaxNumber += 1
        tx.touch(user)

    def _set(self, tx):
        cards, user, number = self.context.cards, tx.snapshot.user, tx.request.number
        if not function_open(tx, _SUPPORT_LOCK):
            _fail("level assist is still locked")
        card, slot = self._card(tx, tx.request.cardId), self._slot(tx, number)
        if slot is not None and slot.cardId == card.cardId and card.supported:
            return tx.touch(slot, card)  # The reply was lost; the twelve hours do not start again.
        if not 1 <= number <= user.cardSupportMaxNumber:
            _fail("this assist slot is not open", RpcCode.INVALID_ARGUMENT)
        if slot is not None and slot.cardId:
            _fail("this assist slot is taken")
        if card.supported or any(row.cardId == card.cardId for row in tx.snapshot.cardSupports):
            _fail("the card already stands in an assist slot")
        cards.normalize_starter(card)
        cards.verify(card)
        if self._trainer(tx, card):
            _fail("one of the five highest cards cannot be assisted")
        if card.baseLevel >= user.cardSupportLevel:
            _fail("the assist level does not lift this card")
        if slot is None:
            slot = tx.snapshot.cardSupports.add(number=number)
        slot.cardId = card.cardId
        slot.removableTime = tx.now_ms + self.context.catalog.setting()["cardSupportRemovableMinutes"] * _MINUTE
        card.supported = True
        cards.apply(card, user.cardSupportLevel)
        tx.touch(slot, card)

    def _remove(self, tx):
        slot = self._slot(tx, tx.request.number)
        if slot is None or not slot.cardId:
            _fail("there is no card in this assist slot", RpcCode.INVALID_ARGUMENT)
        if tx.now_ms < slot.removableTime:
            _fail("the card cannot leave its assist slot yet")
        card = self._card(tx, slot.cardId)
        self.context.cards.normalize_starter(card)
        self.context.cards.verify(card)
        kept = self.context.cards.project(card, 0)  # What its own level allows, without any assistance.
        self._return(tx, self._powders(card, kept))
        for field, *_rest in (*_SKILLS, *_YELLS):
            setattr(card, field, kept[field])
        card.supported = False
        self.context.cards.apply(card, tx.snapshot.user.cardSupportLevel)
        # DeletedData has no assist slots, and the screen shows a row without a card as a free slot (0x519872c).
        slot.cardId, slot.removableTime = "", 0
        tx.touch(slot, card)

    # Contract renewal

    def _reset(self, tx):
        """Return a card to level 1 with everything it was trained with, except its stars."""
        if not function_open(tx, _RESET_LOCK):
            _fail("contract renewal is still locked")
        cards, card = self.context.cards, self._card(tx, tx.request.cardId)
        cards.normalize_starter(card)
        cards.verify(card)
        if card.baseLevel <= 1 and all(getattr(card, field) <= 1 for field, *_rest in (*_SKILLS, *_YELLS)):
            _fail("the card has nothing to return")
        self.context.grants.consume(tx, [Resource(STONE, "", self.context.catalog.setting()["cardResetStoneAmount"])])
        start = {field: 1 for field, *_rest in (*_SKILLS, *_YELLS)}
        self._return(tx, [Resource(ITEM, LESSON_PIECE, card.totalExp), *self._powders(card, start),
                          Resource(ITEM, POTENTIAL_PIECE, cards.ranks[card.rank])])
        card.totalExp = card.rankTotalExp = 0
        for field, level in start.items():
            setattr(card, field, level)
        # An assisted card stays in its slot, and the account keeps its assist level.
        cards.apply(card, tx.snapshot.user.cardSupportLevel)
        tx.touch(card)

    # Shared

    def _powders(self, card, kept):
        """The cost of every trained level above ``kept``, as SkillData adds it up (0x504ab74)."""
        master, catalog = self.context.cards.master(card.cardId), self.context.catalog
        for group in (_SKILLS, _YELLS):
            total = 0
            for field, name, table, _powder in group:
                if master.get(name) and getattr(card, field) > max(kept[field], 1):
                    levels = catalog.ids(table, required=True)[master[name]]["levels"]
                    total += sum(row["requiredItemAmount"] for row in levels
                                 if max(kept[field], 1) < row["level"] <= getattr(card, field))
            yield Resource(ITEM, group[0][3], total)

    def _return(self, tx, resources):
        returned = [row for row in resources if row.amount]
        if returned:
            self.context.grants.grant(tx, returned)
        for row in returned:
            tx.response.rewards.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)

    @staticmethod
    def _card(tx, identity):
        rows = [row for row in tx.snapshot.cards if row.cardId == identity]
        if not rows:
            _fail("the requested card is not owned", RpcCode.INVALID_ARGUMENT)
        if len(rows) != 1:
            _fail("the account has ambiguous card rows")
        return rows[0]

    @staticmethod
    def _slot(tx, number):
        rows = [row for row in tx.snapshot.cardSupports if row.number == number]
        if len(rows) > 1:
            _fail("the account has ambiguous assist slots")
        return rows[0] if rows else None

    def _trainer(self, tx, card):
        """One of the first five by base level, then by the earlier enhancement (0x466e8d0).

        Cards that tie in both are ordered by the game's own list, which the
        server does not know, so a card counts as a trainer only when it is one
        in every order.
        """
        def rank(row):
            return self.context.cards.base_level(row), -row.lastEnhanceTime
        own = rank(card)
        return sum(rank(row) >= own for row in tx.snapshot.cards if row.cardId != card.cardId) < _TRAINERS
