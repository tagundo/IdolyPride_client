"""One projection rebuilds every derived card field, and growth settles its effects."""
import os
from pathlib import Path

import pytest

from feature_kit import UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local.card_projection import CardProjector, grow_card
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path)


def card(kit, identity="card-a-3", **values):
    """A detached three-star card row with the given stored fields."""
    return kit.schema.response_type(USER)().cards.add(cardId=identity, **{"rarityTotalExp": 35, **values})


def test_parameters_floor_once_before_and_once_after_the_rarity_bonus(kit):
    row = card(kit, totalExp=100, rarityTotalExp=60)
    projected = kit.context.cards.project(row, 0)
    # value 300 at level 2; ratios .4/.32/.28/1.0; the four-star bonus is 1.15.
    assert [projected[name] for name in ("vocal", "dance", "visual")] == [138, 110, 96]
    assert projected["stamina"] == 1002 * 1150 // 1000
    assert (projected["level"], projected["rarity"], projected["mental"], projected["technique"]) == (2, 4, 100, 100)


@pytest.mark.parametrize("level,photos,skills,ability", [
    (1, 2, 1, ""), (19, 2, 1, ""), (20, 2, 2, ""), (29, 2, 2, ""), (30, 2, 2, "live-ability"),
    (64, 2, 2, "live-ability"), (65, 3, 2, "live-ability"), (79, 3, 2, "live-ability"), (80, 3, 3, "live-ability")])
def test_release_boundaries(kit, level, photos, skills, ability):
    projected = kit.context.cards.project(card(kit, totalExp=(level - 1) * 100), 0)
    assert projected["photoEquipableCount"] == photos
    assert [projected["skillId" + str(slot)] for slot in (1, 2, 3, 4)] == [
        "skill-" + str(slot) if slot <= skills else "" for slot in (1, 2, 3, 4)]
    assert projected["liveAbilityId"] == projected["baseLiveAbilityId"] == ability
    assert projected["activityAbilityId"] == ""


def test_an_assisted_card_has_a_shown_side_and_a_base_side(kit):
    row = card(kit, totalExp=1900, supported=True, skillLevel1=3, skillLevel2=2)
    projected = kit.context.cards.project(row, 45)
    assert (projected["level"], projected["baseLevel"]) == (45, 20)
    assert projected["vocal"] > projected["baseVocal"] and projected["baseLiveAbilityId"] == ""
    # Skill level 3 needs card level 60 and level 2 needs 40, which only the shown side has.
    assert (projected["skillLevel1"], projected["baseSkillLevel1"]) == (2, 1)
    assert kit.context.cards.project(row, 5)["level"] == 20
    kit.context.cards.apply(row, 45)
    assert row.skillLevel1 == 3 and row.level == 45


def test_apply_is_idempotent_keeps_unknown_fields_and_reports_differences(kit):
    projector = kit.context.cards
    row = card(kit, totalExp=2900)
    row.MergeFromString(UNKNOWN)
    assert projector.differences(row, 0)
    assert projector.apply(row, 0) and not projector.apply(row, 0) and not projector.differences(row, 0)
    assert row.SerializeToString().endswith(UNKNOWN)
    # Older local starters store zero for skills that are not learned yet.
    row.skillLevel3 = row.baseSkillLevel3 = row.activityAbilityLevel = 0
    assert not projector.differences(row, 0)
    row.skillLevel1 = row.vocal = 0
    assert set(projector.differences(row, 0)) == {"skillLevel1", "vocal"}


def test_caps_combine_manager_rarity_and_rank(kit):
    projector = kit.context.cards
    assert projector.level_cap(card(kit), 3) == 30
    assert projector.level_cap(card(kit), 30) == 60
    assert projector.level_cap(card(kit, rankTotalExp=50), 30) == 64
    with pytest.raises(RpcFailure):
        projector.level_cap(card(kit), 99)


@pytest.mark.parametrize("identity,values", [("no-card", {}), ("card-a-3", {"totalExp": 10**9}),
                                             ("card-a-3", {"rarityTotalExp": -1})])
def test_unknown_or_impossible_cards_are_refused(tmp_path, identity, values):
    kit = Kit(tmp_path, tables={"CardParameter": masters()["CardParameter"][:119]})
    with pytest.raises(RpcFailure):
        kit.context.cards.project(card(kit, identity, **{"totalExp": 0, **values}), 0)


@pytest.mark.parametrize("version,normalized", [(None, False), (0, False), (3, False), (4, True), (5, True)])
def test_only_known_starters_get_their_missing_rarity_experience(kit, version, normalized):
    row = card(kit, rarityTotalExp=0, rarity=3)
    assert kit.context.cards.normalize_starter(row, version) is normalized
    assert row.rarityTotalExp == (35 if normalized else 0)
    assert not kit.context.cards.normalize_starter(row, version)


def grow(kit, identity, **experience):
    events, grown = [], []

    def change(tx):
        row = next(row for row in tx.snapshot.cards if row.cardId == identity)
        grown.append(grow_card(tx, row, **experience))
        events.extend(tx.events)
    before = kit.snapshot()
    reply = kit.mutate(change)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    return grown[0], events, reply


def test_growth_opens_stories_and_counts_each_level(tmp_path):
    def edit(snapshot):
        snapshot.cards.add(cardId="card-a-5", rarityTotalExp=110)
        snapshot.stories.add(storyId="st-card-a-1", statusType=2)
    kit = Kit(tmp_path, edit=edit)
    grown, events, reply = grow(kit, "card-a-5", total_exp=4450)
    assert (grown.levels, grown.rarities) == (44, 0)
    assert [(event.name, dict(event.values)) for event in events] == [
        ("card_level_up", {"card_id": "card-a-5", "levels": 44})]
    stories = {row.storyId: row.statusType for row in kit.snapshot().stories}
    assert stories == {"st-card-a-1": 2, "st-card-a-2": 1, "st-card-a-3": 1}
    grown, events, reply = grow(kit, "card-a-5", total_exp=4460)
    assert grown.levels == 0 and not events and not reply.commonResponse.updatedData.stories
    grown, _events, _reply = grow(kit, "card-a-3", total_exp=3500)
    assert grown.levels == 35  # A card without stories simply has none to open.


def test_growth_raises_the_assist_level_and_the_cards_that_use_it(tmp_path):
    def edit(snapshot):
        for row in snapshot.cards:
            row.totalExp = 1500
        helper = snapshot.cards.add(cardId="card-new-5", rarityTotalExp=110, supported=True)
        helper.level = helper.baseLevel = 1
        snapshot.user.cardSupportLevel = 10
    kit = Kit(tmp_path, edit=edit)
    _grown, _events, reply = grow(kit, "card-a-3", total_exp=2000)
    updated = reply.commonResponse.updatedData
    assert updated.user.cardSupportLevel == 16
    assert {(row.cardId, row.level, row.baseLevel) for row in updated.cards} == {
        ("card-a-3", 21, 21), ("card-new-5", 16, 1)}


def test_a_star_up_is_reported_and_experience_never_decreases(kit):
    grown, events, _reply = grow(kit, "card-b-3", rarity_total_exp=110)
    assert (grown.levels, grown.rarities) == (0, 2) and kit.snapshot().cards[1].rarity == 5
    assert dict(events[0].values) == {"card_id": "card-b-3", "levels": 2}

    def shrink(tx):
        grow_card(tx, tx.snapshot.cards[1], rarity_total_exp=35)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, shrink)


def test_projection_reproduces_locally_provided_official_cards():
    """Set both variables to directories that stay outside the repository."""
    masters, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official cards")
    projector = CardProjector(MasterCatalog(Path(masters)))
    files = sorted(Path(captures).glob("*.bin"))
    assert files
    for path in files:
        saved = schema().response_type(USER).FromString(path.read_bytes())
        assert projector.assist_level(saved.cards) == saved.user.cardSupportLevel
        for row in saved.cards:
            assert projector.differences(row, saved.user.cardSupportLevel) == {}
            assert not projector.apply(row, saved.user.cardSupportLevel)
