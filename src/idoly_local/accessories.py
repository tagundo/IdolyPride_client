"""Accessory fusion, limit break and sale: Enhance, LimitBreak and Sell of api.Accessory (item 2.7).

The materials and the price of a fusion follow the 6.1.1 screen, which shows
them before the player agrees (AccessoryManager._GetEnhanceMaterialInfo,
0x51edb10). Costs come from the masters. No capture shows what happens to an
accessory that a unit still wears; docs/accessories.md lists the local rules.
"""
from __future__ import annotations

from .card_growth import function_open
from .feature_context import Feature
from .grants import ACCESSORY, GOLD, Resource
from .rpc import RpcCode, RpcFailure

_FUSION_LOCK, _LIMIT_BREAK_LOCK = 10, 19  # FunctionLock types: after area 6 and after area 83.
_EXCLUDE_ALL, _EXCLUDE_LEAGUE, _ALL = 1, 2, 3  # AccessoryEnhanceMaterialType
_PARTS = ("part1AccessoryId", "part2AccessoryId")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Accessory: " + reason)


class _Units:
    """Which accessories the units wear. Units may share one, so the fullest unit counts (0x51f71bc)."""

    def __init__(self, snapshot):
        self._normal = self._grouped(snapshot.deckPositions, "number")
        self._league = self._grouped(snapshot.leagueDeckPositions, "leagueSeasonId", "deckType")

    @staticmethod
    def _grouped(rows, *names):
        units = {}
        for row in sorted(rows, key=lambda row: row.position):
            units.setdefault(tuple(getattr(row, name) for name in names), []).append(row)
        return list(units.values())

    @staticmethod
    def _places(unit, identity):
        return [(row, part) for row in unit for part in _PARTS if getattr(row, part) == identity]

    def worn(self, identity, material=_EXCLUDE_ALL) -> int:
        """Copies that this material type leaves alone (DeckManager.GetEquippedAccessoryAmount, 0x51ed9b0)."""
        units = {_EXCLUDE_ALL: self._normal + self._league, _EXCLUDE_LEAGUE: self._league, _ALL: []}[material]
        return max((len(self._places(unit, identity)) for unit in units), default=0)

    def take_off(self, tx, identity, owned) -> bool:
        """Leave at most ``owned`` copies in every unit, from its last place on; True when a league unit changed."""
        league = False
        for units in (self._normal, self._league):
            for unit in units:
                for row, part in self._places(unit, identity)[owned:]:
                    setattr(row, part, "")
                    tx.touch(row)
                    league = units is self._league
        return league

    def replace(self, tx, old, new) -> None:
        """Put ``new`` in the first place of every unit that wears ``old``."""
        for unit in self._normal + self._league:
            for row, part in self._places(unit, old)[:1]:
                setattr(row, part, new)
                tx.touch(row)


class Accessories(Feature):
    """Owned accessories become better ones or coins; nothing here gives a new material."""

    emits = frozenset({"accessory_fusion"})
    tutorials = frozenset({16})  # The accessory screen starts it by itself (0x4a7b6a8).

    def handle(self, path, plain, request_id):
        change = {"/api.Accessory/Enhance": self._fuse, "/api.Accessory/LimitBreak": self._limit_break,
                  "/api.Accessory/Sell": self._sell}.get(path)
        if change is None:
            return None
        return self.context.mutate(path, plain, change, request_id=request_id, receipt=True)

    # Fusion

    def _fuse(self, tx):
        request, grants = tx.request, self.context.grants
        if not function_open(tx, _FUSION_LOCK):
            _fail("fusion is still locked")
        if request.count != 1 or request.materialType not in (_EXCLUDE_ALL, _EXCLUDE_LEAGUE, _ALL):
            _fail("one accessory and a material type are required", RpcCode.INVALID_ARGUMENT)
        ranks, units = self._ranks(self._master(request.accessoryId)), _Units(tx.snapshot)
        materials, price = self._materials(tx, units, ranks, request.materialType)
        grants.consume(tx, [Resource(GOLD, "", price)])
        for identity, amount in materials:
            if units.take_off(tx, identity, self._take(tx, identity, amount)):
                tx.response.isUnsetLeague = True
        grants.grant(tx, [Resource(ACCESSORY, request.accessoryId, 1)])
        tx.emit("accessory_fusion", count=1)

    def _ranks(self, target):
        """The target and everything below it, best first, as AccessoryMaster orders them (0x4fc30ac)."""
        if target.get("characterId") or target.get("characterGroupId"):
            _fail("an accessory of one idol cannot be made", RpcCode.INVALID_ARGUMENT)
        ranks = {}
        for row in sorted(self.context.catalog.rows("Accessory", required=True),
                          key=lambda row: (row["rarity"], row["limitBreakPhase"])):
            if (row["classification"] == target["classification"] and row["rarity"] <= target["rarity"]
                    and not row.get("characterId") and not row.get("characterGroupId")):
                ranks.setdefault(row["rarity"], row)
        if ranks[target["rarity"]]["id"] != target["id"] or len(ranks) < 2:
            _fail("this accessory cannot be made", RpcCode.INVALID_ARGUMENT)
        return [ranks[rarity] for rarity in sorted(ranks, reverse=True)]

    def _materials(self, tx, units, ranks, material):
        """Copies to use up and coins to pay. A missing copy is made from the rank below, down to the lowest."""
        prices = {row["rarity"]: int(row["requiredGold"])
                  for row in self.context.catalog.rows("AccessoryEnhancement", required=True)}
        step = self.context.catalog.setting()["accessoryEnhancesRequiredMaterialAmount"]
        used, price, needed = [], prices[ranks[0]["rarity"]], step
        for row in ranks[1:]:
            usable = max(self._owned(tx, row["id"]) - units.worn(row["id"], material), 0)
            if usable:
                used.append((row["id"], min(usable, needed)))
            if usable >= needed:
                return used, price
            price += prices.get(row["rarity"], 0) * (needed - usable)
            needed = (needed - usable) * step
        _fail("not enough materials")

    # Limit break

    def _limit_break(self, tx):
        if not function_open(tx, _LIMIT_BREAK_LOCK):
            _fail("limit break is still locked")
        target, units, grants = self._master(tx.request.accessoryId), _Units(tx.snapshot), self.context.grants
        old = self._phase_before(target)["id"]
        # The list shows every copy, those in use first (0x4981900), and the player picks one.
        if self._owned(tx, old) - (0 if tx.request.isInUse else units.worn(old)) < 1:
            _fail("there is no such accessory to break")
        cost = grants.cost(target["limitBreakConsumptionId"])
        materials = [row for row in cost if row.kind == ACCESSORY]
        for row in materials:
            if self._owned(tx, row.id) - units.worn(row.id) < row.amount:
                _fail("not enough materials")
            self._take(tx, row.id, row.amount)
        grants.consume(tx, [row for row in cost if row.kind != ACCESSORY])
        self._take(tx, old, 1)
        grants.grant(tx, [Resource(ACCESSORY, target["id"], 1)])
        if tx.request.isInUse:
            units.replace(tx, old, target["id"])

    def _phase_before(self, target):
        names = ("classification", "rarity", "characterId", "characterGroupId")
        same = sorted((row for row in self.context.catalog.rows("Accessory", required=True)
                       if all(row.get(name) == target.get(name) for name in names)),
                      key=lambda row: row["limitBreakPhase"])
        place = next(index for index, row in enumerate(same) if row["id"] == target["id"])
        if not place or not target["limitBreakConsumptionId"]:
            _fail("this accessory is no limit break", RpcCode.INVALID_ARGUMENT)
        return same[place - 1]

    # Sale

    def _sell(self, tx):
        master, amount = self._master(tx.request.accessoryId), tx.request.count
        if amount < 1:
            _fail("a positive amount is required", RpcCode.INVALID_ARGUMENT)
        if master["salePrice"] < 1:
            _fail("this accessory cannot be sold")
        if self._owned(tx, master["id"]) - _Units(tx.snapshot).worn(master["id"]) < amount:
            _fail("there are not so many outside the units")
        self._take(tx, master["id"], amount)
        self.context.grants.grant(tx, [Resource(GOLD, "", master["salePrice"] * amount)])

    # Shared

    def _master(self, identity):
        row = self.context.catalog.ids("Accessory", required=True).get(identity)
        if row is None:
            _fail("unknown accessory", RpcCode.INVALID_ARGUMENT)
        return row

    @staticmethod
    def _row(tx, identity):
        rows = [row for row in tx.snapshot.accessories if row.accessoryId == identity]
        if len(rows) > 1:
            _fail("the account has ambiguous accessory rows")
        return rows[0] if rows else None

    def _owned(self, tx, identity) -> int:
        row = self._row(tx, identity)
        return row.amount if row is not None else 0

    def _take(self, tx, identity, amount) -> int:
        """Use up copies and return how many are left. An empty row stays, which every list skips (0x4984a84)."""
        row = self._row(tx, identity)
        row.amount -= amount
        tx.touch(row)
        return row.amount
