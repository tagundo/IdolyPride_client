"""Owned cards grow by exact original costs, and three items can be sold."""
import json
import os
from pathlib import Path

import pytest

from feature_kit import HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local import codec
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.feature_context import Feature
from idoly_local.gameplay import seed_starter_profile
from idoly_local.rpc import RpcCode
from idoly_local.state import State

ENHANCE, LIMIT_BREAK, RANK_UP = "/api.Card/Enhance", "/api.Card/LimitBreak", "/api.Card/RankUp"
SKILL, LIVE, ACTIVITY = ("/api.Card/" + name for name in (
    "SkillEnhance", "LiveAbilityEnhance", "ActivityAbilityEnhance"))
SELL = "/api.Item/Sell"
ALL = (ENHANCE, LIMIT_BREAK, RANK_UP, SKILL, LIVE, ACTIVITY, SELL)
CARD = "card-a-3"
STOCK = {"item-card_enhance": 50_000, "item-card_limit_break": 500, "item-card_skill": 5_000,
         "item-card_ability": 500, "item-card_rank": 100}
MISSION = Path(__file__).parent / "fixtures/official-card-level-mission.v1.json"


def tables():
    rows = masters()
    yell = next(row for row in rows["Card"] if row["id"] == "card-b-3")
    yell["liveAbilityId"], yell["activityAbilityId"] = "", "activity"
    rows["ActivityAbility"] = [{"id": "activity", "levels": [
        {"level": 1, "requiredCardLevel": 0, "requiredItemAmount": 0},
        {"level": 2, "requiredCardLevel": 30, "requiredItemAmount": 70}]}]
    rows["LiveAbility"][0]["levels"][1]["requiredCardLevel"] = 40
    mission = json.loads(MISSION.read_text())["mission_master"]["card_level_achievement"]
    return {name: rows[name] for name in ("Card", "ActivityAbility", "LiveAbility")} | {
        "Mission": [mission], "FunctionLock": [{"type": 29, "unlockConditionId": "cd-rank"}, {"type": 1}],
        "Condition": [{"id": "cd-rank", "settings": [{"managerLevel": {"levelGte": 25, "levelLte": 0}}]}]}


def rich(snapshot):
    snapshot.user.managerLevel, snapshot.user.managerExp = 25, 24_000
    snapshot.points.add(pointType=1, amount=10)
    snapshot.missions.add(missionId="ms-normal-card_level_achievement", currentThreshold=5, progress=1, statusType=1)
    for identity, amount in STOCK.items():
        snapshot.items.add(itemId=identity, amount=amount)


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path, tables=tables(), edit=rich)


class Probe(Feature):
    """Keeps what the last action told the missions."""

    def settle(self, tx):
        self.context.seen = [(event.name, dict(event.values)) for event in tx.events]


def card(kit, identity=CARD):
    return next(row for row in kit.snapshot().cards if row.cardId == identity)


def stock(kit, identity):
    return sum(row.amount for row in kit.snapshot().items if row.itemId == identity)


def grown(kit, level, identity=CARD, stars=3):
    """Prepare one card at a level without spending anything."""
    def change(tx):
        row = next(row for row in tx.snapshot.cards if row.cardId == identity)
        row.totalExp, row.rarityTotalExp = (level - 1) * 100, tx.context.cards.rarities[stars]
        tx.context.cards.apply(row, tx.snapshot.user.cardSupportLevel)
    kit.mutate(change)


def spend(kit, path, item, request_id=None, **fields):
    """Send one request and return its reply with the amount it used up."""
    before = kit.snapshot()
    reply = kit.rpc(path, request_id=request_id, **fields)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert not kit.context.cards.differences(card(kit), after.user.cardSupportLevel)
    owned = [sum(row.amount for row in snapshot.items if row.itemId == item) for snapshot in (before, after)]
    return reply, owned[0] - owned[1]


def test_an_enhancement_pays_the_exact_experience_of_any_level_jump(kit):
    kit.context.features = (*kit.context.features, Probe(kit.context))
    reply, paid = spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=4)
    row = card(kit)
    assert paid == 300 and (row.level, row.baseLevel, row.totalExp) == (4, 4, 300)
    assert row.lastEnhanceTime == NOON and row.obtainedTime == 1
    assert kit.context.seen == [("card_level_up", {"card_id": CARD, "levels": 3})]
    assert [(entry.progress, entry.statusType) for entry in reply.commonResponse.updatedData.missions] == [(4, 1)]

    def add(tx):
        next(entry for entry in tx.snapshot.cards if entry.cardId == CARD).totalExp += 40
    kit.mutate(add)
    assert spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=5)[1] == 60


@pytest.mark.parametrize("level,learned,photos,opened", [
    (19, (True, False, False), 2, 0), (20, (True, True, False), 2, 0), (30, (True, True, False), 2, 0),
    (34, (True, True, False), 2, 0), (35, (True, True, False), 2, 1), (45, (True, True, False), 2, 2),
    (79, (True, True, False), 3, 2), (80, (True, True, True), 3, 2)])
def test_every_release_of_the_former_level_wall_opens(tmp_path, level, learned, photos, opened):
    kit = Kit(tmp_path, tables=tables(), edit=lambda snapshot: (rich(snapshot), snapshot.cards.add(
        cardId="card-a-5", rarityTotalExp=110)))
    grown(kit, 1, "card-a-5", stars=5)
    reply = kit.rpc(ENHANCE, cardId="card-a-5", level=level)
    row = card(kit, "card-a-5")
    assert tuple(bool(getattr(row, "skillId" + slot)) for slot in "123") == learned
    assert bool(row.liveAbilityId) == (level >= 30) and row.photoEquipableCount == photos
    stories = [(entry.storyId, entry.statusType) for entry in reply.commonResponse.updatedData.stories]
    # Kit cards open their first story with the level, too; a real card owns it from the start.
    assert stories == [(f"st-card-a-{number}", 1) for number in range(1, opened + 2)]
    assert [entry.storyId for entry in kit.snapshot().stories] == [identity for identity, _status in stories]


@pytest.mark.parametrize("stars", range(1, 7))
def test_the_level_limit_follows_stars_rank_and_manager(kit, stars):
    grown(kit, stars * 20 - 1, stars=stars)
    spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=stars * 20)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ENHANCE, cardId=CARD, level=stars * 20 + 1)


def test_the_manager_level_limits_a_card_below_its_stars(kit):
    def change(tx):
        tx.snapshot.user.managerLevel, tx.snapshot.user.managerExp = 2, 1_000
    kit.mutate(change)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ENHANCE, cardId=CARD, level=21)
    assert spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=20)[1] == 1_900


def test_a_star_costs_only_the_missing_experience_and_raises_the_limit(kit):
    kit.context.features = (*kit.context.features, Probe(kit.context))
    grown(kit, 60)

    def add(tx):
        next(entry for entry in tx.snapshot.cards if entry.cardId == CARD).rarityTotalExp += 5
    kit.mutate(add)
    before = card(kit)
    _reply, paid = spend(kit, LIMIT_BREAK, "item-card_limit_break", cardId=CARD, rarity=4)
    row = card(kit)
    assert paid == 20 and (row.rarity, row.rarityTotalExp, row.level) == (4, 60, 60)
    assert row.vocal > before.vocal and row.lastEnhanceTime == before.lastEnhanceTime
    assert kit.context.seen == [("card_rarity_up", {"card_id": CARD, "levels": 1})]
    spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=61)
    for stars, pieces in ((5, 50), (6, 100)):
        assert spend(kit, LIMIT_BREAK, "item-card_limit_break", cardId=CARD, rarity=stars)[1] == pieces
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LIMIT_BREAK, cardId=CARD, rarity=7)


@pytest.mark.parametrize("path,field,value", [
    (ENHANCE, "level", 0), (ENHANCE, "level", -1), (ENHANCE, "level", 29), (ENHANCE, "level", 121),
    (LIMIT_BREAK, "rarity", 0), (LIMIT_BREAK, "rarity", 2), (LIMIT_BREAK, "rarity", 5),
    (RANK_UP, "rank", 0), (RANK_UP, "rank", 2), (RANK_UP, "rank", -1)])
def test_a_target_that_is_not_the_next_step_is_refused(kit, path, field, value):
    grown(kit, 30)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, cardId=CARD, **{field: value})


def test_a_rank_needs_the_manager_the_full_level_and_the_pieces(kit):
    grown(kit, 59)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RANK_UP, cardId=CARD, rank=1)
    grown(kit, 60)
    _reply, paid = spend(kit, RANK_UP, "item-card_rank", cardId=CARD, rank=1)
    assert paid == 25 and (card(kit).rank, card(kit).rankTotalExp, card(kit).level) == (1, 25, 60)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RANK_UP, cardId=CARD, rank=2)
    spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=62)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ENHANCE, cardId=CARD, level=63)
    spend(kit, RANK_UP, "item-card_rank", cardId=CARD, rank=2)
    spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=64)
    spend(kit, RANK_UP, "item-card_rank", cardId=CARD, rank=3)
    spend(kit, ENHANCE, "item-card_enhance", cardId=CARD, level=66)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RANK_UP, cardId=CARD, rank=4)


def test_a_rank_stays_locked_below_the_original_manager_level(kit):
    grown(kit, 60)

    def change(tx):
        tx.snapshot.user.managerLevel, tx.snapshot.user.managerExp = 24, 23_000
    kit.mutate(change)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RANK_UP, cardId=CARD, rank=1)


def test_a_low_manager_limit_does_not_stand_in_for_the_full_level(tmp_path):
    managers = [{"level": 1, "requiredExp": "0", "maxCardLevel": 10},
                {"level": 25, "requiredExp": "24000", "maxCardLevel": 50}]
    kit = Kit(tmp_path, tables=tables() | {"ManagerLevel": managers}, edit=rich)
    grown(kit, 50)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ENHANCE, cardId=CARD, level=51)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RANK_UP, cardId=CARD, rank=1)


def test_a_skill_gains_one_level_for_its_powder_and_card_level(kit):
    kit.context.features = (*kit.context.features, Probe(kit.context))
    grown(kit, 39)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SKILL, request_id="1", cardId=CARD, skillId="skill-1")
    grown(kit, 40)
    before = card(kit)
    _reply, paid = spend(kit, SKILL, "item-card_skill", request_id="2", cardId=CARD, skillId="skill-1")
    row = card(kit)
    assert paid == 200 and (row.skillLevel1, row.baseSkillLevel1, row.skillLevel2) == (2, 2, 1)
    assert row.lastEnhanceTime == before.lastEnhanceTime and row.vocal == before.vocal
    assert kit.context.seen == [("skill_level_up", {"card_id": CARD, "levels": 1})]
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SKILL, request_id="3", cardId=CARD, skillId="skill-1")
    grown(kit, 60)
    assert spend(kit, SKILL, "item-card_skill", request_id="4", cardId=CARD, skillId="skill-1")[1] == 300
    assert spend(kit, SKILL, "item-card_skill", request_id="5", cardId=CARD, skillId="skill-2")[1] == 200
    assert (card(kit).skillLevel1, card(kit).skillLevel2) == (3, 2)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SKILL, request_id="6", cardId=CARD, skillId="skill-1")


@pytest.mark.parametrize("identity", ["", "skill-3", "skill-9", "live-ability"])
def test_a_skill_that_the_card_has_not_learned_cannot_be_trained(kit, identity):
    grown(kit, 60)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, SKILL, request_id="1", cardId=CARD, skillId=identity)


def test_abilities_use_their_own_powder_and_are_not_skills_for_missions(kit):
    kit.context.features = (*kit.context.features, Probe(kit.context))
    grown(kit, 40)
    grown(kit, 30, "card-b-3")
    assert spend(kit, LIVE, "item-card_ability", request_id="1", cardId=CARD, abilityId="live-ability")[1] == 200
    assert (card(kit).liveAbilityLevel, card(kit).baseLiveAbilityLevel, card(kit).skillLevel1) == (2, 2, 1)
    assert kit.context.seen == []
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, ACTIVITY, request_id="2", cardId=CARD, abilityId="live-ability")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LIVE, request_id="2", cardId="card-b-3", abilityId="")
    assert spend(kit, ACTIVITY, "item-card_ability", request_id="3", cardId="card-b-3", abilityId="activity")[1] == 70
    assert card(kit, "card-b-3").activityAbilityLevel == 2
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ACTIVITY, request_id="4", cardId="card-b-3", abilityId="activity")


@pytest.mark.parametrize("path,item,short,fields", [
    (ENHANCE, "item-card_enhance", 99, {"level": 61}), (LIMIT_BREAK, "item-card_limit_break", 49, {"rarity": 5}),
    (RANK_UP, "item-card_rank", 24, {"rank": 1}), (SKILL, "item-card_skill", 199, {"skillId": "skill-1"}),
    (LIVE, "item-card_ability", 199, {"abilityId": "live-ability"})])
def test_missing_or_expired_material_changes_nothing(kit, path, item, short, fields):
    grown(kit, 80 if path == RANK_UP else 60, stars=4)

    def change(tx):
        row = next(row for row in tx.snapshot.items if row.itemId == item)
        row.amount = short
        tx.snapshot.items.add(itemId=item, amount=1_000, expiredTime=NOON)  # Expired just now.
    kit.mutate(change)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, request_id="1", cardId=CARD, **fields)

    def refill(tx):
        next(row for row in tx.snapshot.items if row.itemId == item).amount += 1
    kit.mutate(refill)
    kit.rpc(path, request_id="1", cardId=CARD, **fields)
    assert next(row for row in kit.snapshot().items if row.itemId == item).amount == 0


@pytest.mark.parametrize("identity", ["", "card-a-5", "missing"])
@pytest.mark.parametrize("path,fields", [
    (ENHANCE, {"level": 2}), (LIMIT_BREAK, {"rarity": 4}), (RANK_UP, {"rank": 1}), (SKILL, {"skillId": "skill-1"}),
    (LIVE, {"abilityId": "live-ability"}), (ACTIVITY, {"abilityId": "activity"})])
def test_a_card_that_is_not_owned_is_refused(kit, path, fields, identity):
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, request_id="1", cardId=identity, **fields)


def test_only_priced_items_can_be_sold_for_gold(kit):
    reply = kit.rpc(SELL, request_id="1", itemId="item-card_skill", amount=30)
    gold, lifetime = kit.snapshot().points[0].amount, kit.snapshot().totalCount.pointGoldAmount
    assert (stock(kit, "item-card_skill"), gold, lifetime) == (4_970, 310, 300)
    updated = reply.commonResponse.updatedData
    assert (updated.points[0].amount, updated.items[0].amount, updated.totalCount.pointGoldAmount) == (310, 4_970, 300)
    for identity, amount in (("item-card_skill", 0), ("item-card_skill", -5), ("missing", 1), ("", 1)):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, SELL, request_id="2", itemId=identity, amount=amount)
    for identity, amount in (("item-card_rank", 1), ("item-card_skill", 4_971), ("item-card_skill", (1 << 63) - 1)):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SELL, request_id="2", itemId=identity, amount=amount)

    def fill(tx):
        tx.snapshot.points[0].amount = 999_991  # The small Setting row allows 1,000,000.
    kit.mutate(fill)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SELL, request_id="2", itemId="item-card_skill", amount=1)
    kit.rpc(SELL, request_id="2", itemId="item-card_enhance", amount=9)


@pytest.mark.parametrize("path,fields,other", [
    (SKILL, {"cardId": CARD, "skillId": "skill-1"}, {"skillId": "skill-2"}),
    (LIVE, {"cardId": CARD, "abilityId": "live-ability"}, {"cardId": "card-b-3"}),
    (ACTIVITY, {"cardId": "card-b-3", "abilityId": "activity"}, {"cardId": CARD}),
    (SELL, {"itemId": "item-card_skill", "amount": 5}, {"amount": 6})])
def test_an_action_without_a_target_runs_once_for_each_request_identity(kit, path, fields, other):
    grown(kit, 60)
    grown(kit, 60, "card-b-3")
    for identity in (None, "", "0", "x"):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, request_id=identity, **fields)
    first = kit.rpc(path, request_id="7", **fields)
    saved = kit.dump()
    kit.reopen()
    assert kit.rpc(path, request_id="7", **fields) == first and kit.dump() == saved
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, request_id="7", **{**fields, **other})


def test_a_resent_target_is_free_and_repeats_everything_the_lost_reply_carried(tmp_path):
    def edit(snapshot):
        rich(snapshot)
        snapshot.cards.add(cardId="card-new-5", rarityTotalExp=110, supported=True)
        for name in "bcde":
            next(row for row in snapshot.cards if row.cardId == f"card-{name}-3").totalExp = 3_500
        snapshot.cards.add(cardId="card-a-5", rarityTotalExp=110)
    kit = Kit(tmp_path, tables=tables(), edit=edit)
    for name in "bcde":
        grown(kit, 36, f"card-{name}-3")
    grown(kit, 1, "card-a-5", stars=5)
    grown(kit, 1, "card-new-5", stars=5)
    first = kit.rpc(ENHANCE, cardId="card-a-5", level=35).commonResponse.updatedData
    assert first.user.cardSupportLevel == 35 and {row.cardId for row in first.cards} == {"card-a-5", "card-new-5"}
    assert [row.storyId for row in first.stories] == ["st-card-a-1", "st-card-a-2"]
    saved = kit.dump()
    kit.now += HOUR  # Within the day: the next one resets the daily missions.
    again = kit.rpc(ENHANCE, cardId="card-a-5", level=35).commonResponse.updatedData
    assert kit.dump() == saved
    for name in ("user", "items", "stories"):
        assert getattr(again, name) == getattr(first, name), name
    assert {row.cardId: row.SerializeToString() for row in again.cards} == {
        row.cardId: row.SerializeToString() for row in first.cards}
    assert kit.rpc(LIMIT_BREAK, cardId="card-a-5", rarity=5).commonResponse.updatedData.cards and kit.dump() == saved


def test_an_assisted_card_gains_no_level_but_stars_and_skills_at_its_shown_level(kit):
    def change(tx):
        row = next(row for row in tx.snapshot.cards if row.cardId == CARD)
        row.supported, tx.snapshot.user.cardSupportLevel = True, 45
        tx.context.cards.apply(row, 45)
    kit.mutate(change)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ENHANCE, cardId=CARD, level=2)
    spend(kit, LIMIT_BREAK, "item-card_limit_break", cardId=CARD, rarity=4)
    spend(kit, SKILL, "item-card_skill", request_id="1", cardId=CARD, skillId="skill-1")
    row = card(kit)
    assert (row.level, row.baseLevel, row.rarity, row.skillLevel1, row.baseSkillLevel1) == (45, 1, 4, 2, 1)


def test_a_card_whose_level_disagrees_with_its_experience_is_never_changed(kit):
    def change(tx):
        next(row for row in tx.snapshot.cards if row.cardId == CARD).totalExp = 5_000
    kit.mutate(change)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ENHANCE, cardId=CARD, level=52)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIMIT_BREAK, cardId=CARD, rarity=4)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, SKILL, request_id="1", cardId=CARD, skillId="skill-1")


def test_login_completes_only_what_the_local_starter_cards_lack(tmp_path):
    def edit(snapshot):
        rich(snapshot)
        for name in "ab":
            row = next(row for row in snapshot.cards if row.cardId == f"card-{name}-3")
            row.rarityTotalExp, row.displayType = 0, 1
        row.MergeFromString(UNKNOWN)
        snapshot.cards.add(cardId="card-a-5", rarityTotalExp=110, rarity=5, displayType=1)  # A player's choice.
        snapshot.cards.add(cardId="unknown")
    kit = Kit(tmp_path, tables=tables(), edit=edit)
    before = kit.snapshot()
    reply = kit.rpc("/api.Home/Login")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [row.cardId for row in reply.commonResponse.updatedData.cards] == ["card-a-3", "card-b-3"]
    assert [(row.rarityTotalExp, row.displayType) for row in kit.snapshot().cards] == [
        (35, 0)] * 2 + [(35, 0)] * 3 + [(110, 1), (0, 0)]
    assert UNKNOWN in card(kit, "card-b-3").SerializeToString()
    assert not kit.rpc("/api.Home/Login").commonResponse.updatedData.cards


def test_a_starter_card_without_star_experience_pays_the_same_price(kit):
    def change(tx):
        next(row for row in tx.snapshot.cards if row.cardId == CARD).rarityTotalExp = 0
    kit.mutate(change)
    assert spend(kit, LIMIT_BREAK, "item-card_limit_break", cardId=CARD, rarity=4)[1] == 25
    assert card(kit).rarityTotalExp == 60


def test_growth_keeps_unknown_fields_the_other_account_and_a_restart(kit):
    def change(tx):
        next(row for row in tx.snapshot.cards if row.cardId == CARD).MergeFromString(UNKNOWN)
    kit.mutate(change)
    other = kit.state.snapshot("other")
    app = kit.application()
    kit.send(app, ENHANCE, cardId=CARD, level=40)
    kit.send(app, SKILL, request_id="2", cardId=CARD, skillId="skill-1")
    kit.send(app, SELL, request_id="3", itemId="item-card_enhance", amount=1)
    assert UNKNOWN in card(kit).SerializeToString() and kit.state.snapshot("player")[0].endswith(UNKNOWN)
    assert kit.state.snapshot("other") == other
    kit.reopen()
    assert (card(kit).level, card(kit).skillLevel1, stock(kit, "item-card_enhance")) == (40, 2, 50_000 - 3_900 - 1)


@pytest.mark.parametrize("path", ALL)
def test_a_malformed_request_is_invalid_and_the_media_account_only_gains_levels(tmp_path, kit, path):
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.routes.handle, path, b"\x0a\x80", "1")
    (tmp_path / "media").mkdir()
    media = Kit(tmp_path / "media", media_mode=True, tables=tables(), edit=rich)
    if path != ENHANCE:
        assert media.routes.handle(path, b"", "1") is None
        return
    reply, paid = spend(media, ENHANCE, "item-card_enhance", cardId=CARD, level=5)
    assert paid == 400 and card(media).level == 5
    # Nothing else moves the achievement there; the ordinary account leaves it to missions.py.
    assert [(row.progress, row.statusType) for row in reply.commonResponse.updatedData.missions] == [(5, 2)]
    media.refused(RpcCode.INVALID_ARGUMENT, media.rpc, ENHANCE, cardId=CARD, level=61)
    media.refused(RpcCode.INVALID_ARGUMENT, media.rpc, ENHANCE, cardId="card-new-5", level=2)


def test_an_original_card_reaches_its_last_level_for_the_exact_original_cost(tmp_path):
    """Optional: every step of a starter card with the real masters, from the seed to level 230."""
    directory = Path(os.environ.get("IDOLY_TEST_MASTER_DIR", "data/master-json"))
    if not (directory / "CardLevel.json").is_file():
        pytest.skip("The original master tables are unavailable")
    state, identity = State(tmp_path / "state.db"), "card-ktn-03-schl-00"
    seed_starter_profile(state, schema(), "player", directory)
    app = Application(schema(), state, FixtureStore(tmp_path / "none", schema()), "player", master_dir=directory)
    context, token, sent = app.features.context, state.login("player")[0], iter(range(1, 1_000))
    amounts = {"item-card_enhance": 99_999_999_999, "item-card_limit_break": 1_175, "item-card_skill": 3_000_000,
               "item-card_rank": 950}

    def prepare(raw):
        snapshot = context.parse(raw)
        snapshot.user.managerLevel = 300
        snapshot.user.managerExp = int(context.catalog.rows("ManagerLevel")[-1]["requiredExp"])
        del snapshot.items[:]
        for item, amount in amounts.items():
            snapshot.items.add(itemId=item, amount=amount)
        return snapshot.SerializeToString()
    state.mutate_snapshot("player", schema().fingerprint, prepare)

    class Call:
        def invocation_metadata(self):
            return ("x-auth-token", token), ("x-app-request-id", str(next(sent)))

        def abort(self, code, details):
            raise AssertionError(details)

    def rpc(path, **fields):
        body = codec.encode(schema().request_type(path)(cardId=identity, **fields).SerializeToString())
        return schema().response_type(path).FromString(app.handle(path, body, Call())).commonResponse.updatedData

    for stars in range(4, 11):
        rpc(LIMIT_BREAK, rarity=stars)
    for rank in range(1, 16):
        rpc(ENHANCE, level=198 + rank * 2)
        rpc(RANK_UP, rank=rank)
    row = rpc(ENHANCE, level=230).cards[0]
    for slot in "123":
        for _step in range(5):
            row = rpc(SKILL, skillId=getattr(row, "skillId" + slot)).cards[0]
    assert (row.level, row.rarity, row.rank, row.photoEquipableCount) == (230, 10, 15, 4)
    assert [getattr(row, "baseSkillLevel" + slot) for slot in "123"] == [6, 6, 6]
    left = {entry.itemId: entry.amount for entry in context.read().items}
    levels = {entry["level"]: int(entry["requiredExp"]) for entry in context.catalog.rows("CardLevel")}
    assert amounts["item-card_enhance"] - left["item-card_enhance"] == levels[230]
    assert left["item-card_limit_break"] == left["item-card_rank"] == 0
    assert amounts["item-card_skill"] - left["item-card_skill"] == 347_500 + 455_000 + 965_000
    assert not context.cards.differences(row, 0)
