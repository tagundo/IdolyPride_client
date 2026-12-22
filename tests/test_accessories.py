"""Accessories are fused, broken past their limit and sold at the price that the game shows."""
import itertools
import os
from pathlib import Path
import random

import pytest

from feature_kit import NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local.accessories import Accessories, _Units
from idoly_local.feature_context import Feature
from idoly_local.restored_master_data import MASTER_VERSION
from idoly_local.rpc import RpcCode

FUSE, LIMIT_BREAK, SELL = ("/api.Accessory/" + name for name in ("Enhance", "LimitBreak", "Sell"))
EXCLUDE_ALL, EXCLUDE_LEAGUE, ALL = 1, 2, 3
RISER = "item-accessory_limit_break-01"
REQUESTS = itertools.count(1_000)


def accessory(identity, kind, rarity, phase=0, *, part=1, price=10, owner="", group="", cost=""):
    return {"id": identity, "classification": kind, "rarity": rarity, "limitBreakPhase": phase, "categoryType": part,
            "salePrice": price, "characterId": owner, "characterGroupId": group, "limitBreakConsumptionId": cost}


def tables():
    """Four ranks of one main and one sub accessory, two limit breaks, and the chain of one idol."""
    rows = masters()
    rows["Setting"][0] |= {"accessoryEnhancesRequiredMaterialAmount": 3, "accessoryLimit": "50"}
    rows["Item"].append({"id": RISER, "type": 13, "value": 1, "salePrice": 0, "description": ""})

    def cost(identity, risers, gold, *accessories):
        kinds = [(1, RISER, risers), *((3, name, 1) for name in accessories), (8, "", gold)]
        return {"id": identity, "resources": [
            {"resourceType": kind, "resourceIds": [name] if name else [], "amount": amount, "subResourceIds": []}
            for kind, name, amount in kinds]}
    return {
        "Setting": rows["Setting"], "Item": rows["Item"],
        "Accessory": [
            # The order of the rows says nothing: only rarity and phase do.
            accessory("dance-4b", "dance", 4, 2, cost="con-2", price=2_000), accessory("dance-1", "dance", 1),
            *(accessory(f"dance-{rank}", "dance", rank, price=rank * 10) for rank in (4, 3, 2)),
            accessory("dance-4a", "dance", 4, 1, cost="con-1", price=1_000),
            *(accessory(f"mental-{rank}", "mental", rank, part=2) for rank in (1, 2)),
            accessory("own-a", "dance", 4, price=0, owner="char-a"),
            accessory("own-a2", "dance", 4, 1, price=0, owner="char-a", cost="con-1"),
            accessory("own-b", "dance", 4, price=0, owner="char-b")],
        "AccessoryEnhancement": [{"rarity": rarity, "requiredGold": str(gold)}
                                 for rarity, gold in ((2, 1_000), (3, 5_000), (4, 20_000))],
        "Consumption": [cost("con-1", 1, 100_000), cost("con-2", 2, 200_000, "dance-4")],
        "FunctionLock": [{"type": 10, "unlockConditionId": "cd-6"}, {"type": 19, "unlockConditionId": "cd-83"}],
        "Condition": [{"id": "cd-6", "settings": [{"clearArea": {"areaId": "area-main-001"}}]},
                      {"id": "cd-83", "settings": [{"clearArea": {"areaId": "area-main-002"}}]}]}


def stocked(owned, *, gold=500_000, risers=5, units=(), league=(), areas=(1, 2)):
    """``units`` and ``league`` hold one list of (part 1, part 2) for each unit."""
    def edit(snapshot):
        for number in areas:
            snapshot.areas.add(areaId=f"area-main-00{number}", clearQuestCount=2)
        for identity, amount in owned.items():
            snapshot.accessories.add(accessoryId=identity, amount=amount)
        snapshot.points.add(pointType=1, amount=gold)
        snapshot.items.add(itemId=RISER, amount=risers)
        for number, unit in enumerate(units, 1):
            snapshot.decks.add(number=number, name="unit")
            for position, (main, sub) in enumerate(unit, 1):
                snapshot.deckPositions.add(number=number, position=position, cardId=f"card-{'abcde'[position - 1]}-3",
                                           part1AccessoryId=main, part2AccessoryId=sub)
        for deck_type, unit in enumerate(league, 1):
            for position, (main, sub) in enumerate(unit, 1):
                snapshot.leagueDeckPositions.add(leagueSeasonId="season", deckType=deck_type, position=position,
                                                 part1AccessoryId=main, part2AccessoryId=sub)
    return edit


@pytest.fixture
def make(tmp_path):
    def build(owned, **options):
        return Kit(tmp_path, tables=tables(), edit=stocked(owned, **options))
    return build


class Probe(Feature):
    def settle(self, tx):
        self.context.seen = [(event.name, dict(event.values)) for event in tx.events]


def owned(kit):
    return {row.accessoryId: row.amount for row in kit.snapshot().accessories if row.amount}


def gold(kit):
    return kit.snapshot().points[0].amount


def worn(kit, *, league=False):
    """Every unit as its list of (part 1, part 2)."""
    snapshot, units = kit.snapshot(), {}
    for row in snapshot.leagueDeckPositions if league else snapshot.deckPositions:
        units.setdefault(row.deckType if league else row.number, []).append((row.part1AccessoryId, row.part2AccessoryId))
    return list(units.values())


def act(kit, path, request_id=None, **fields):
    """Send one request; every change is in the reply, and no unit wears more than the account owns."""
    before = kit.snapshot()
    reply = kit.rpc(path, request_id=request_id or str(next(REQUESTS)), **fields)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    stock = owned(kit)
    for unit in worn(kit) + worn(kit, league=True):
        names = [name for place in unit for name in place if name]
        assert all(names.count(name) <= stock.get(name, 0) for name in names)
    return reply


def fuse(kit, identity, material=EXCLUDE_ALL, **fields):
    return act(kit, FUSE, accessoryId=identity, count=1, materialType=material, **fields)


# Fusion

def test_three_of_one_rank_become_one_of_the_next(make):
    kit = make({"dance-1": 4})
    kit.context.features = (*kit.context.features, Probe(kit.context))
    reply = fuse(kit, "dance-2", request_id="1")
    assert owned(kit) == {"dance-1": 1, "dance-2": 1} and gold(kit) == 499_000
    assert not reply.isUnsetLeague and kit.context.seen == [("accessory_fusion", {"count": 1})]
    raw = kit.dump()
    kit.reopen()
    assert kit.rpc(FUSE, request_id="1", accessoryId="dance-2", count=1, materialType=1) == reply and kit.dump() == raw
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FUSE, request_id="1", accessoryId="dance-2", count=1, materialType=3)
    assert kit.snapshot().SerializeToString().endswith(UNKNOWN)


def test_missing_ranks_are_made_on_the_way(make):
    """One of rank 3 is there. The other two need six of rank 2, of which four are there, so six of rank 1 follow."""
    kit = make({"dance-3": 1, "dance-2": 4, "dance-1": 7})
    fuse(kit, "dance-4")
    assert owned(kit) == {"dance-4": 1, "dance-1": 1}
    assert gold(kit) == 500_000 - (20_000 + 2 * 5_000 + 2 * 1_000)
    # The used-up rows stay with amount zero, as items do.
    assert {row.accessoryId for row in kit.snapshot().accessories} == {"dance-4", "dance-3", "dance-2", "dance-1"}


def test_the_last_copy_leaves_an_empty_row_that_a_later_one_fills(make):
    kit = make({"dance-1": 3})
    reply = fuse(kit, "dance-2")
    assert [(row.accessoryId, row.amount) for row in reply.commonResponse.updatedData.accessories] == [
        ("dance-1", 0), ("dance-2", 1)] and not reply.commonResponse.HasField("deletedData")
    kit.mutate(lambda tx: setattr(tx.snapshot.accessories[0], "amount", 3))
    fuse(kit, "dance-2")
    assert owned(kit) == {"dance-2": 2} and len(kit.snapshot().accessories) == 2


def test_a_fusion_that_the_game_does_not_offer_changes_nothing(make):
    kit = make({"dance-1": 2, "dance-2": 2, "dance-3": 2, "dance-4": 50, "mental-1": 3, "own-b": 9}, gold=1_000)
    refused = kit.refused
    for identity, code in (("dance-2", RpcCode.FAILED_PRECONDITION), ("dance-3", RpcCode.FAILED_PRECONDITION),
                           ("dance-1", RpcCode.INVALID_ARGUMENT), ("dance-4a", RpcCode.INVALID_ARGUMENT),
                           ("own-a", RpcCode.INVALID_ARGUMENT), ("unknown", RpcCode.INVALID_ARGUMENT),
                           ("", RpcCode.INVALID_ARGUMENT)):
        refused(code, kit.rpc, FUSE, request_id="1", accessoryId=identity, count=1, materialType=ALL)
    for fields in ({"count": 0, "materialType": 1}, {"count": 2, "materialType": 1}, {"count": 1, "materialType": 0},
                   {"count": 1, "materialType": 4}, {"count": -1, "materialType": 1}):
        refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FUSE, request_id="1", accessoryId="mental-2", **fields)
    refused(RpcCode.INVALID_ARGUMENT, kit.rpc, FUSE, accessoryId="mental-2", count=1, materialType=1)
    fuse(kit, "mental-2")
    kit.mutate(lambda tx: setattr(tx.snapshot.accessories[4], "amount", 3))
    refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FUSE, request_id="1", accessoryId="mental-2", count=1, materialType=1)
    assert gold(kit) == 0


def test_a_full_stack_takes_no_more(make):
    kit = make({"dance-1": 3, "dance-2": 50})
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FUSE, request_id="1", accessoryId="dance-2", count=1, materialType=1)


def test_each_function_waits_for_its_area(make):
    kit = make({"dance-1": 3, "dance-4": 1}, areas=())
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FUSE, request_id="1", accessoryId="dance-2", count=1, materialType=1)
    kit.mutate(lambda tx: tx.snapshot.areas.add(areaId="area-main-001", clearQuestCount=2) and None)
    fuse(kit, "dance-2")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIMIT_BREAK, request_id="2", accessoryId="dance-4a")
    act(kit, SELL, accessoryId="dance-4", count=1)  # The game has no lock for the sale.


DANCE, NONE = ("dance-1", ""), ("", "")


def test_materials_leave_out_what_the_units_wear_unless_the_player_says_otherwise(make):
    """Two units share the same two copies, so two of the four are in use and not four."""
    unit = [DANCE, ("", "mental-1"), DANCE, NONE, NONE]
    kit = make({"dance-1": 4, "mental-1": 1}, units=(unit, unit))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FUSE, request_id="1", accessoryId="dance-2", count=1, materialType=1)
    reply = fuse(kit, "dance-2", EXCLUDE_LEAGUE)
    assert owned(kit) == {"dance-1": 1, "dance-2": 1, "mental-1": 1} and not reply.isUnsetLeague
    # Every unit keeps what is left, in its first place.
    assert worn(kit) == [[DANCE, ("", "mental-1"), NONE, NONE, NONE]] * 2


def test_the_league_units_count_apart(make):
    kit = make({"dance-1": 4}, units=([DANCE, NONE, NONE],), league=([DANCE, DANCE], [NONE, DANCE]))
    for material in (EXCLUDE_ALL, EXCLUDE_LEAGUE):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, FUSE, request_id="1", accessoryId="dance-2", count=1,
                    materialType=material)
    reply = fuse(kit, "dance-2", ALL)
    assert reply.isUnsetLeague and owned(kit) == {"dance-1": 1, "dance-2": 1}
    assert worn(kit) == [[DANCE, NONE, NONE]] and worn(kit, league=True) == [[DANCE, NONE], [NONE, DANCE]]


def test_a_fusion_of_spare_copies_leaves_every_unit_alone(make):
    kit = make({"dance-1": 5, "dance-2": 1}, units=([DANCE, ("dance-2", "")],), league=([DANCE, DANCE],))
    for material in (EXCLUDE_ALL, EXCLUDE_LEAGUE, ALL):
        reply = fuse(kit, "dance-2", material)
        assert not reply.commonResponse.updatedData.deckPositions and not reply.isUnsetLeague
        kit.mutate(lambda tx: setattr(tx.snapshot.accessories[0], "amount", 5))


# Limit break

def test_a_spare_copy_is_broken_and_the_units_keep_theirs(make):
    unit = [("dance-4", ""), NONE]
    kit = make({"dance-4": 2}, units=(unit,))
    reply = act(kit, LIMIT_BREAK, request_id="1", accessoryId="dance-4a")
    assert owned(kit) == {"dance-4": 1, "dance-4a": 1} and gold(kit) == 400_000 and worn(kit) == [unit]
    assert kit.snapshot().items[0].amount == 4
    raw = kit.dump()
    assert kit.rpc(LIMIT_BREAK, request_id="1", accessoryId="dance-4a") == reply and kit.dump() == raw
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIMIT_BREAK, request_id="2", accessoryId="dance-4a")


def test_a_broken_copy_in_use_stays_where_it_is_worn(make):
    worn_old, worn_new = ("dance-4", "mental-1"), ("dance-4a", "mental-1")
    kit = make({"dance-4": 2, "mental-1": 2}, units=([worn_old, worn_old, NONE], [NONE, worn_old], [NONE]),
               league=([worn_old],))
    act(kit, LIMIT_BREAK, accessoryId="dance-4a", isInUse=True, isInUseLeague=True)
    assert owned(kit) == {"dance-4": 1, "dance-4a": 1, "mental-1": 2}
    assert worn(kit) == [[worn_new, worn_old, NONE], [NONE, worn_new], [NONE]] and worn(kit, league=True) == [[worn_new]]


def test_a_limit_break_can_need_another_accessory(make):
    kit = make({"dance-4": 1, "dance-4a": 1}, units=([("dance-4", ""), NONE],))
    # The only material is worn, and the game never uses that one up.
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIMIT_BREAK, request_id="1", accessoryId="dance-4b")
    kit.mutate(lambda tx: setattr(tx.snapshot.accessories[0], "amount", 2))
    act(kit, LIMIT_BREAK, accessoryId="dance-4b")
    assert owned(kit) == {"dance-4": 1, "dance-4b": 1} and gold(kit) == 300_000 and kit.snapshot().items[0].amount == 3


def test_a_limit_break_without_its_parts_changes_nothing(make):
    kit = make({"dance-4": 1, "dance-3": 9, "own-a": 1}, risers=0)
    for identity, code in (("dance-4a", RpcCode.FAILED_PRECONDITION), ("dance-4b", RpcCode.FAILED_PRECONDITION),
                           ("dance-4", RpcCode.INVALID_ARGUMENT), ("dance-1", RpcCode.INVALID_ARGUMENT),
                           ("own-b", RpcCode.INVALID_ARGUMENT), ("unknown", RpcCode.INVALID_ARGUMENT)):
        for in_use in (False, True):
            kit.refused(code, kit.rpc, LIMIT_BREAK, request_id="1", accessoryId=identity, isInUse=in_use)
    kit.mutate(lambda tx: setattr(tx.snapshot.items[0], "amount", 1))
    act(kit, LIMIT_BREAK, accessoryId="own-a2")
    assert owned(kit) == {"dance-4": 1, "dance-3": 9, "own-a2": 1}


# Sale

def test_only_copies_outside_the_units_are_sold(make):
    kit = make({"dance-2": 5, "own-a": 2}, units=([("dance-2", ""), ("dance-2", "")],), league=([("dance-2", "")],))
    reply = act(kit, SELL, request_id="1", accessoryId="dance-2", count=2)
    assert owned(kit) == {"dance-2": 3, "own-a": 2} and gold(kit) == 500_040
    assert kit.snapshot().totalCount.pointGoldAmount == 40
    raw = kit.dump()
    assert kit.rpc(SELL, request_id="1", accessoryId="dance-2", count=2) == reply and kit.dump() == raw
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, SELL, request_id="1", accessoryId="dance-2", count=1)
    for identity, count, code in (("dance-2", 2, RpcCode.FAILED_PRECONDITION), ("dance-1", 1, RpcCode.FAILED_PRECONDITION),
                                  ("own-a", 1, RpcCode.FAILED_PRECONDITION), ("dance-2", 0, RpcCode.INVALID_ARGUMENT),
                                  ("dance-2", -1, RpcCode.INVALID_ARGUMENT), ("unknown", 1, RpcCode.INVALID_ARGUMENT)):
        kit.refused(code, kit.rpc, SELL, request_id="2", accessoryId=identity, count=count)
    assert "cannot be sold" in kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SELL, request_id="2",
                                           accessoryId="own-a", count=1).details
    act(kit, SELL, accessoryId="dance-2", count=1)
    assert owned(kit) == {"dance-2": 2, "own-a": 2}


def test_a_full_purse_refuses_a_sale(make):
    kit = make({"dance-1": 2}, gold=999_985)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SELL, request_id="1", accessoryId="dance-1", count=2)
    act(kit, SELL, accessoryId="dance-1", count=1)


def test_the_other_account_and_the_media_account_stay_as_they_are(make, tmp_path):
    kit = make({"dance-1": 9})
    other = kit.state.snapshot("other")
    fuse(kit, "dance-2")
    act(kit, SELL, accessoryId="dance-1", count=1)
    assert kit.state.snapshot("other") == other
    media = Kit(tmp_path / "media", tables=tables(), edit=stocked({"dance-1": 9}), media_mode=True)
    assert [media.routes.handle(path, b"", "1") for path in (FUSE, LIMIT_BREAK, SELL)] == [None] * 3


# The original masters

def client_plan(ranks, target, available, prices):
    """AccessoryManager._GetEnhanceMaterialInfo (0x51edb10) for one family, as the enhancement sheet shows it."""
    materials, price, need, index = [], prices[ranks[target]["rarity"]], 3, target - 1
    while index >= 0:
        identity = ranks[index]["id"]
        short = need - available[identity]
        if short <= 0:
            return [*materials, (identity, need)], price
        if available[identity] >= 1:
            materials.append((identity, available[identity]))
        price += short * prices.get(ranks[index]["rarity"], 0)
        need, index = short * 3, index - 1
    return None


def test_every_original_family_costs_what_the_game_shows(tmp_path):
    root = Path(os.environ.get("IDOLY_TEST_MASTER_DIR") or Path(__file__).resolve().parents[1] / "data/master-json")
    version = root / "!version.txt"
    if not version.is_file() or version.read_text().strip() != MASTER_VERSION:
        pytest.skip("The current public master JSON is unavailable")
    kit = Kit(tmp_path)
    kit.master = root
    kit.reopen()
    feature = next(feature for feature in kit.context.features if isinstance(feature, Accessories))
    prices = {row["rarity"]: int(row["requiredGold"]) for row in kit.context.catalog.rows("AccessoryEnhancement")}
    families = {}
    for row in kit.context.catalog.rows("Accessory"):
        if not row["characterId"] and not row["characterGroupId"] and not row["limitBreakPhase"]:
            families.setdefault(row["classification"], []).append(row)
    assert {name: len(rows) for name, rows in families.items()} == dict.fromkeys(
        ("dance", "vocal", "visual", "stamina", "mental", "technique"), 21)
    draw, possible, longest = random.Random(7), 0, 0

    def compare(tx):
        nonlocal possible, longest
        for name, rows in families.items():
            ranks = sorted(rows, key=lambda row: row["rarity"])
            for _round in range(40):
                del tx.snapshot.accessories[:]
                rich = draw.choice((3, 9, 40, 400))
                available = {row["id"]: draw.randrange(rich) for row in ranks}
                for identity, amount in available.items():
                    tx.snapshot.accessories.add(accessoryId=identity, amount=amount)
                target = draw.randrange(1, 21)
                shown = client_plan(ranks, target, available, prices)
                chain = feature._ranks(ranks[target])
                assert [row["id"] for row in chain] == [row["id"] for row in reversed(ranks[:target + 1])]
                if shown is None:
                    with pytest.raises(Exception, match="not enough materials"):
                        feature._materials(tx, _Units(tx.snapshot), chain, EXCLUDE_ALL)
                    continue
                assert feature._materials(tx, _Units(tx.snapshot), chain, EXCLUDE_ALL) == shown
                possible, longest = possible + 1, max(longest, len(shown[0]))
    kit.mutate(compare)
    assert possible > 100 and longest > 3
    # Every limit break of the masters names one accessory of the phase before it, and costs that can be paid.
    broken = [row for row in kit.context.catalog.rows("Accessory") if row["limitBreakPhase"]]
    for row in broken:
        old = feature._phase_before(row)
        assert (old["limitBreakPhase"], old["characterId"], old["classification"]) == (
            row["limitBreakPhase"] - 1, row["characterId"], row["classification"])
        assert {entry.kind for entry in kit.context.grants.cost(row["limitBreakConsumptionId"])} <= {1, 3, 8}
    assert len(broken) == 24 * 20
