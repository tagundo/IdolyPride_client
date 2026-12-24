"""Rewards and costs are checked completely before the first change."""
import random
from types import SimpleNamespace

from google.protobuf import descriptor_pb2, descriptor_pool
import pytest

from feature_kit import DAY, NOON, Kit, assert_reply_covers_changes, masters
from idoly_local import grants
from idoly_local.conditions import jst_day_end
from idoly_local.grants import Resource, merged, write_costs, write_results
from idoly_local.rpc import RpcCode, RpcFailure

DRAW = "/api.Gacha/Draw"


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path)


def give(kit, *resources, check=True):
    before = kit.snapshot()

    def change(tx):
        write_results(tx.context.grants.grant(tx, resources), tx.response.rewardResults)
        give.events = [(event.name, dict(event.values)) for event in tx.events]
    reply = kit.mutate(change, path=DRAW)
    if check:
        assert_reply_covers_changes(before, kit.snapshot(), reply)
    return reply, kit.snapshot()


def shown(rows):
    return [(row.resourceType, row.resourceId, row.beforeAmount, row.afterAmount, row.amountI64, row.isNew)
            for row in rows]


def test_rewards_resolve_inline_names_and_reward_rows(kit):
    rules = kit.context.grants
    assert rules.resources("rd_auto;gold;;500") == (Resource(8, "", 500),)
    assert rules.resources("rd_auto;item;item-card_skill;3") == (Resource(1, "item-card_skill", 3),)
    assert rules.resources("rd_auto;anime_story_point;;2") == (Resource(18, "", 2),)
    assert rules.resources("rd-set") == (Resource(1, "item-card_enhance", 50), Resource(15, "", 10))
    for bad in ("", "rd-none", "rd_auto;gold;;0", "rd_auto;gold;;x", "rd_auto;nothing;;1", "rd_auto;gold;1"):
        with pytest.raises(RpcFailure):
            rules.resources(bad)


@pytest.mark.parametrize("prefix", ("", "ResourceType_"))
def test_resource_display_keys_match_native_member_names_for_bare_and_recovered_enum(prefix):
    file = descriptor_pb2.FileDescriptorProto(name="resource-display.proto", package="display")
    enum = file.enum_type.add(name="ResourceType")
    for name, number in (("Unknown", 0), ("Item", 1), ("Gold", 8), ("ManagerExp", 14), ("Stone", 15)):
        enum.value.add(name=prefix + name, number=number)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    schema = SimpleNamespace(files=[pool.FindFileByName(file.name)])
    assert grants.resource_types(schema) == {
        "item": 1, "gold": 8, "manager_exp": 14, "stone": 15}


def test_resource_display_key_normalization_rejects_ambiguous_enum_aliases():
    file = descriptor_pb2.FileDescriptorProto(name="ambiguous-resource.proto", package="display")
    enum = file.enum_type.add(name="ResourceType")
    enum.value.add(name="ResourceType_Item", number=1)
    enum.value.add(name="Item", number=2)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    schema = SimpleNamespace(files=[pool.FindFileByName(file.name)])
    with pytest.raises(RpcFailure) as failure:
        grants.resource_types(schema)
    assert failure.value.code == RpcCode.FAILED_PRECONDITION


def test_numeric_rewards_report_amounts_and_reach_the_client(kit):
    reply, saved = give(kit, Resource(8, "", 100), Resource(15, "", 7), Resource(9, "", 3), Resource(19, "", 2),
                        Resource(14, "", 2500), Resource(3, "ac-1", 1), Resource(8, "", 50))
    assert shown(reply.rewardResults) == [
        (8, "", 0, 150, 150, False), (15, "", 0, 7, 7, False), (9, "", 0, 3, 3, False), (19, "", 0, 2, 2, False),
        (14, "", 0, 2500, 2500, False), (3, "ac-1", 0, 1, 1, True)]
    assert {row.pointType: row.amount for row in saved.points} == {1: 150, 6: 3, 3: 2}
    assert saved.totalCount.pointGoldAmount == 150 and saved.balance.freeBalance == 7
    assert (saved.user.managerExp, saved.user.managerLevel) == (2500, 3)


def test_hierarchy_points_update_the_grade_and_never_lower_the_best(kit):
    def edit(tx):
        tx.snapshot.hierarchy.currentVariablePoint = 40
    kit.mutate(edit)
    reply, saved = give(kit, Resource(22, "", 60))
    assert shown(reply.rewardResults) == [(22, "", 0, 60, 60, False)]
    state = saved.hierarchy
    assert (state.currentFixedPoint, state.bestTotalPoint, state.bestDetailGradeId) == (60, 100, "high")
    assert state.currentPointUpdateDatetime == NOON


def test_items_follow_their_stated_lifetime(kit):
    reply, _saved = give(kit, Resource(1, "item-gacha_ticket-r5", 1), Resource(1, "item-week", 2),
                         Resource(1, "item-card_skill", 1))
    rows = {row.itemId: (row.expiredTime, row.amount) for row in reply.commonResponse.updatedData.items}
    assert rows == {"item-gacha_ticket-r5": (jst_day_end(NOON, 180), 1), "item-week": (jst_day_end(NOON, 7), 2),
                    "item-card_skill": (0, 1)}
    kit.now += DAY
    reply, saved = give(kit, Resource(1, "item-gacha_ticket-r5", 4))
    assert shown(reply.rewardResults) == [(1, "item-gacha_ticket-r5", 1, 5, 4, False)]
    assert [row.amount for row in saved.items if row.itemId == "item-gacha_ticket-r5"] == [1, 4]


@pytest.mark.parametrize("kind,identity", [(17, "emb-1"), (26, "deco-1"), (34, "photo-pose-1")])
def test_titles_decorations_and_poses_are_owned_once(kit, kind, identity):
    assert shown(give(kit, Resource(kind, identity, 1))[0].rewardResults) == [(kind, identity, 0, 1, 1, True)]
    reply, saved = give(kit, Resource(kind, identity, 1))
    assert shown(reply.rewardResults) == [(kind, identity, 1, 1, 1, False)]
    assert len(saved.emblems) + len(saved.decorations) + len(saved.photoPoses) == 1 and not reply.commonResponse.HasField("updatedData")


def test_a_new_card_brings_its_idol_outfits_and_first_story_in_the_official_order(kit):
    reply, saved = give(kit, Resource(2, "card-new-5", 1))
    assert [(row.resourceType, row.resourceId) for row in reply.rewardResults] == [
        (2, "card-new-5"), (4, "char-new"), (5, "cos-new-day"), (28, "hair-new-day"), (5, "cos-new-live"),
        (28, "hair-new-live"), (5, "cos-new-star"), (28, "hair-new-star"), (10, "st-card-new-1")]
    card = next(row for row in saved.cards if row.cardId == "card-new-5")
    assert (card.rarityTotalExp, card.rarity, card.level, card.obtainedTime, card.skillLevel3) == (110, 5, 1, NOON, 1)
    assert not kit.context.cards.differences(card, 0)
    idol = next(row for row in saved.characters if row.characterId == "char-new")
    assert (idol.favoriteCostumeId, idol.liveCostumeId, idol.liveHairId, idol.activityStamina) == (
        "cos-new-day", "cos-new-live", "hair-new-live", 800)
    checked = {row.costumeId: row.checked for row in saved.costumes if "-new-" in row.costumeId}
    assert checked == {"cos-new-day": True, "cos-new-live": True, "cos-new-star": False}
    assert {row.storyId: row.statusType for row in saved.stories} == {"st-card-new-1": 1}
    # An owned idol only gains what is missing.
    reply, _saved = give(kit, Resource(2, "card-a-5", 1))
    assert [row.resourceId for row in reply.rewardResults] == ["card-a-5", "cos-a-star", "hair-a-star", "st-card-a-1"]


def test_copies_pay_medals_by_the_rarity_before_each_copy(kit):
    reply, saved = give(kit, Resource(2, "card-a-3", 1), Resource(2, "card-new-5", 1), Resource(2, "card-a-3", 5),
                        Resource(2, "card-b-3", 1))
    results = reply.rewardResults
    # 35 EXP plus six copies of 5: the first five are paid at three stars, the sixth at four.
    assert shown(results)[:2] == [(2, "card-a-3", 1, 1, 6, False),
                                  (1, "item-gacha_medal", 0, 5 * 33 + 34 + 33, 232, True)]
    assert shown(results[0].duplicateRewardResults) == [(1, "item-gacha_medal", 0, 199, 199, True)]
    assert shown(results[-1].duplicateRewardResults) == [(1, "item-gacha_medal", 199, 232, 33, False)]
    card = next(row for row in saved.cards if row.cardId == "card-a-3")
    assert (card.rarityTotalExp, card.rarity) == (65, 4) and not kit.context.cards.differences(card, 0)
    assert give.events == [("card_rarity_up", {"card_id": "card-a-3", "levels": 1})]


def test_two_copies_of_an_unowned_card_give_one_card_and_one_duplicate(kit):
    reply, saved = give(kit, Resource(2, "card-new-5", 2))
    assert reply.rewardResults[0].isNew and reply.rewardResults[0].duplicateRewardResults[0].amountI64 == 55
    assert next(row for row in saved.cards if row.cardId == "card-new-5").rarityTotalExp == 210


@pytest.mark.parametrize("version", [0, 5])
def test_an_old_starter_card_first_gets_its_missing_rarity_experience(tmp_path, version):
    def edit(snapshot):
        for row in snapshot.cards:
            row.rarityTotalExp = 0
    kit = Kit(tmp_path, edit=edit, starter_version=version)
    _reply, saved = give(kit, Resource(2, "card-c-3", 1))
    assert [row.rarityTotalExp for row in saved.cards] == [0, 0, 40, 0, 0] and saved.cards[2].rarity == 3
    assert not give.events  # Nothing was gained by writing down the stars the card already had.


def test_experience_above_the_last_rarity_becomes_bloom_pieces(kit):
    # The small master ends at six stars, 210 EXP.
    reply, saved = give(kit, Resource(2, "card-new-5", 4))
    results = reply.rewardResults
    assert shown(results[0].duplicateRewardResults) == [
        (1, "item-gacha_medal", 0, 55 + 56 + 56, 167, True), (1, "item-card_limit_break", 0, 200, 200, True)]
    assert shown(row for row in results if row.resourceType == 1) == shown(results[0].duplicateRewardResults)
    card = next(row for row in saved.cards if row.cardId == "card-new-5")
    assert (card.rarity, card.rarityTotalExp) == (6, 210) and not kit.context.cards.differences(card, 0)
    assert give.events == [("card_rarity_up", {"card_id": "card-new-5", "levels": 1})]

    def almost_full(tx):
        next(item for item in tx.snapshot.items if item.itemId == "item-card_limit_break").amount = 999901
    kit.mutate(almost_full)
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(2, "card-new-5", 1))

    def almost_done(tx):
        tx.snapshot.cards[0].rarityTotalExp = 208
        tx.context.cards.apply(tx.snapshot.cards[0], 0)
    kit.mutate(almost_done)
    # The pieces of all copies count against the item limit, 168 for 34 copies.
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(2, "card-a-3", 34))
    reply, saved = give(kit, Resource(2, "card-a-3", 1))
    assert reply.rewardResults[0].duplicateRewardResults[1].amountI64 == 3 and saved.cards[0].rarityTotalExp == 210


def test_copies_of_an_evolving_card_raise_its_evolution_once_and_bring_the_partners_outfit(tmp_path):
    cards = masters()["Card"]
    cards[-1].update(cardEvolutionLevelGroupId="bond", cardEvolutionLevelReleaseGroupId="bond-release", skillId4="skill-1")
    evolution = [{"cardId": "card-new-5", "evolutionLevel": 1, "rewardCostumeId": "cos-b-star", "rewardHairId": ""},
                 {"cardId": "card-other", "evolutionLevel": 1, "rewardCostumeId": "cos-c-star", "rewardHairId": ""}]
    kit = Kit(tmp_path, tables={"Card": cards, "CardEvolution": evolution})
    reply, saved = give(kit, Resource(2, "card-new-5", 1))
    assert not reply.rewardResults[0].increasedAfterEvolutionLevel and not saved.cards[-1].skillId4
    reply, saved = give(kit, Resource(2, "card-new-5", 1))
    first = reply.rewardResults[0]
    assert first.increasedAfterEvolutionLevel == 1 and first.duplicateRewardResults[0].resourceId == "item-gacha_medal"
    assert {(row.resourceType, row.resourceId) for row in reply.rewardResults if row.isNew} >= {
        (5, "cos-b-star"), (28, "hair-b-star")}
    card = saved.cards[-1]
    assert (card.evolutionLevelTotalExp, card.evolutionLevel, card.skillId4, card.rarityTotalExp) == (100, 1, "skill-1", 210)
    assert not kit.context.cards.differences(card, 0)
    reply, saved = give(kit, Resource(2, "card-new-5", 1))
    assert not reply.rewardResults[0].increasedAfterEvolutionLevel and saved.cards[-1].evolutionLevelTotalExp == 100
    # The first draw of three copies does all of it in one reply.
    other = Kit(tmp_path / "second", tables={"Card": cards, "CardEvolution": evolution})
    reply, again = give(other, Resource(2, "card-new-5", 3))
    assert reply.rewardResults[0].isNew and reply.rewardResults[0].increasedAfterEvolutionLevel == 1
    assert again.cards[-1].evolutionLevelTotalExp == 100 and again.cards[-1].rarityTotalExp == 210 and "cos-c-star" not in {row.costumeId for row in again.costumes}
    evolution[0]["rewardCostumeId"] = "cos-none"
    broken = Kit(tmp_path / "third", tables={"Card": cards, "CardEvolution": evolution})
    broken.refused(RpcCode.FAILED_PRECONDITION, give, broken, Resource(2, "card-new-5", 2))


def test_rarity_experience_needs_the_card_and_opens_its_stars(kit):
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(24, "card-new-5", 10))
    reply, saved = give(kit, Resource(24, "card-a-3", 30))
    assert shown(reply.rewardResults) == [(24, "card-a-3", 35, 65, 30, False)]
    assert saved.cards[0].rarity == 4 and give.events == [("card_rarity_up", {"card_id": "card-a-3", "levels": 1})]
    # A copy in the same grant counts first; what the last star cannot hold becomes pieces.
    reply, saved = give(kit, Resource(2, "card-a-3", 1), Resource(24, "card-a-3", 150))
    assert saved.cards[0].rarityTotalExp == 210 and not kit.context.cards.differences(saved.cards[0], 0)
    rows = {(row.resourceType, row.resourceId): row for row in reply.rewardResults}
    assert (rows[24, "card-a-3"].beforeAmount, rows[24, "card-a-3"].afterAmount) == (70, 210)
    assert next(row.amount for row in saved.items if row.itemId == "item-card_limit_break") == 10


def test_candidates_without_an_amount_bring_one_piece_each_time(tmp_path):
    def entry(identity, amount):
        return {"resourceType": 1, "resourceId": identity, "amount": amount}
    rewards = [{"id": "films", "resources": [entry("item-week", 0), entry("item-card_skill", "0")]},
               {"id": "mixed", "resources": [entry("item-week", 0), entry("item-card_skill", 1)]},
               {"id": "lonely", "resources": [entry("item-week", 0)]}, *masters()["Reward"]]
    kit = Kit(tmp_path, tables={"Reward": rewards})
    rules = kit.context.grants
    rolled = rules.roll("films", 60, random.Random(4))
    assert {row.id for row in rolled} == {"item-week", "item-card_skill"} and sum(row.amount for row in rolled) == 60
    assert rolled == rules.roll("films", 60, random.Random(4)) and all(row.amount > 15 for row in rolled)
    assert [row.amount for row in rules.roll("films")] == [1]
    assert rules.roll("rd-set", 3) == (Resource(1, "item-card_enhance", 150), Resource(15, "", 30))
    assert rules.roll("rd_auto;gold;;5", 2) == (Resource(8, "", 10),)
    for identity, times, code in (("films", 0, RpcCode.FAILED_PRECONDITION), ("mixed", 1, RpcCode.UNIMPLEMENTED),
                                  ("lonely", 1, RpcCode.UNIMPLEMENTED), ("none", 1, RpcCode.FAILED_PRECONDITION)):
        with pytest.raises(RpcFailure) as failure:
            rules.roll(identity, times)
        assert failure.value.code == code
    for identity in ("films", "mixed"):
        with pytest.raises(RpcFailure):
            rules.resources(identity)  # Only the feature that means it may pay a candidate.


def test_a_feature_may_state_how_often_a_candidate_comes_besides_the_fixed_part(tmp_path):
    def entry(identity, amount, kind=1):
        return {"resourceType": kind, "resourceId": identity, "amount": amount}
    rewards = [{"id": "contest", "resources": [entry("item-card_skill", 3), entry("item-week", 0), entry("gold", "20", 8)]},
               {"id": "films", "resources": [entry("item-week", 0), entry("item-card_skill", 0)]}]
    rules = Kit(tmp_path, tables={"Reward": rewards}).context.grants
    fixed = (Resource(1, "item-card_skill", 3), Resource(8, "", 20))  # The tower names its coins.
    assert rules.split("contest") == (fixed, (Resource(1, "item-week", 1),))
    assert rules.roll("contest", 2, chance=0) == (Resource(1, "item-card_skill", 6), Resource(8, "", 40))
    assert rules.roll("contest", chance=1000) == (*fixed, Resource(1, "item-week", 1))
    pieces = rules.roll("contest", 1000, random.Random(1), chance=100)[-1]
    assert pieces.id == "item-week" and 70 < pieces.amount < 130
    assert rules.roll("films", 5, chance=0) == ()
    assert rules.roll("rd_auto;gold;;5", 2, chance=1000) == (Resource(8, "", 10),)


def office(tmp_path, edit=None, **tables):
    idols = [{**row, "characterGroupId": "group"} for row in masters()["Character"]]
    idols[4]["type"], idols[5]["characterGroupId"] = 2, "character_group_6"
    setting = {**masters()["Setting"][0], "PhotoRecipeLimit": "4", "liveMinimumGuaranteedAudienceAmount": 10,
               "liveLightFanAmountWeightPermil": 50, "liveMiddleFanAmountWeightPermil": 200, "liveHeavyFanAmountWeightPermil": 500}
    return Kit(tmp_path, edit=edit, tables={
        "Character": idols, "Setting": [setting],
        "CharacterActivityLevel": [{"level": level, "maxStamina": 700 + 100 * level, "requiredExp": required}
                                   for level, required in ((1, 0), (2, 50), (3, 400))],
        "CompanyEnjoyCharacterLevel": [
            {"levelKey": level, "requiredPoint": str(points), "bonusParameterType": kind, "bonusParameterUpPermil": permil}
            for level, points, kind, permil in ((1, 0, 0, 0), (2, 10, 5, 20), (3, 40, 1, 30), (4, 100, 5, 40))], **tables})


def bonus(row):
    assert [info.bonusParameterType for info in row.companyBonusParameterInfos] == [1, 2, 3, 4, 5, 6]
    return {info.bonusParameterType: info.bonusParameterUpPermil for info in row.companyBonusParameterInfos
            if info.bonusParameterUpPermil}


def test_office_points_raise_the_bond_bonus_of_the_idol_and_of_the_memories(tmp_path):
    kit = office(tmp_path, CompanyPoint=[
        {"id": "company_grade_point-" + name} for name in ("trust", "salaly", "enjoy-a", "enjoy-new")])
    reply, saved = give(kit, Resource(31, "company_grade_point-enjoy-a", 100), Resource(31, "company_grade_point-trust", 7),
                        Resource(31, "company_grade_point-salaly", 3))
    assert shown(reply.rewardResults)[0] == (31, "company_grade_point-enjoy-a", 0, 100, 100, False)
    assert (saved.company.enjoyPoint, saved.company.trustPoint, saved.company.salaryPoint) == (100, 7, 3)
    idols = {row.characterId: row for row in saved.characters}
    assert idols["char-a"].companyEnjoyPoint == 100 and bonus(idols["char-a"]) == {5: 60, 1: 30}
    assert bonus(idols["char-b"]) == {} and bonus(idols["char-e"]) == {5: 20}  # 25 points on average.
    # An idol that joins without points lowers the average, and is not needed for the points of others.
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(31, "company_grade_point-enjoy-new", 5))
    _reply, saved = give(kit, Resource(31, "company_grade_point-enjoy-a", 1), Resource(4, "char-new", 1))
    idols = {row.characterId: row for row in saved.characters}
    assert bonus(idols["char-new"]) == {} and bonus(idols["char-e"]) == {5: 20} and bonus(idols["char-a"]) == {5: 60, 1: 30}


def test_the_last_idols_join_with_the_average_of_the_ordinary_ones(tmp_path):
    def edit(snapshot):
        for number, row in enumerate(snapshot.characters):  # The fifth one is a memory and does not count.
            row.activityExp, row.lightFanAmount, row.heavyFanAmount = 101 * number, 1001, 41
            row.middleFanAmount = 7 * number
    kit = office(tmp_path, edit)
    _reply, saved = give(kit, Resource(4, "char-new", 1))
    row = saved.characters[-1]
    assert (row.activityExp, row.activityLevel, row.activityStamina) == (151, 2, 900)
    assert (row.lightFanAmount, row.middleFanAmount, row.heavyFanAmount) == (1001, 10, 41)
    assert row.audienceCandidateAmount == 50 + 2 + 20 and row.favoriteCostumeId == "cos-new-day"


def test_recipes_goods_and_story_tickets_are_counted_up_to_their_own_limits(tmp_path):
    kit = office(tmp_path)
    recipe, other, toy = "photo-recipe-5-rare-3-001", "photo-recipe-3-1-0001", "toy-goods-alphabet_alphabet-00-000"
    reply, saved = give(kit, Resource(27, recipe, 3), Resource(32, toy, 9999), Resource(33, "music-hsm-001", 1),
                        Resource(29, "", 2))
    assert shown(reply.rewardResults) == [(27, recipe, 0, 3, 3, True), (32, toy, 0, 9999, 9999, True),
                                          (33, "music-hsm-001", 0, 1, 1, True), (29, "", 0, 2, 2, False)]
    assert saved.showcaseMusics[0].showcaseMusicId == "music-hsm-001" and saved.points[0].pointType == 7
    # All recipes together count, as the help says that the rest goes elsewhere.
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(27, other, 2))
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(27, other, 1), Resource(27, "photo-recipe-3-1-0002", 1))
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, Resource(32, toy, 2))
    _reply, saved = give(kit, Resource(27, other, 1), Resource(32, toy, 1))
    assert [row.amount for row in saved.photoRecipes] == [3, 1] and saved.showcaseToys[0].amount == 10000
    kit.mutate(lambda tx: tx.context.grants.consume(tx, [Resource(29, "", 2)]))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate, lambda tx: tx.context.grants.consume(tx, [Resource(29, "", 1)]))


def test_a_truncated_grant_pays_up_to_each_limit_and_says_so(tmp_path):
    kit = Kit(tmp_path, edit=lambda snapshot: (setattr(snapshot.balance, "freeBalance", 100_001),  # Past the limit.
                                               snapshot.points.add(pointType=1, amount=999_995)))
    before = kit.snapshot()
    resources = [Resource(15, "", 5), Resource(3, "ac-1", 120), Resource(8, "", 3), Resource(8, "", 4),
                 Resource(17, "emb-1", 1), Resource(1, "item-card_skill", 7)]
    kit.refused(RpcCode.FAILED_PRECONDITION, give, kit, *resources)
    def change(tx):
        write_results(tx.context.grants.grant(tx, resources, truncate=True), tx.response.rewardResults)
    reply = kit.mutate(change, path=DRAW)
    assert [(row.resourceType, row.beforeAmount, row.amountI64, row.afterAmount, row.isTruncate)
            for row in reply.rewardResults] == [(3, 0, 99, 99, True), (8, 999_995, 5, 1_000_000, True), (17, 0, 1, 1, False),
                                                (1, 0, 7, 7, False), (15, 100_001, 0, 100_001, True)]
    after = kit.snapshot()
    assert after.balance == before.balance and after.points[0].amount == 1_000_000 and after.accessories[0].amount == 99
    assert_reply_covers_changes(before, after, reply)
    for bad in ([], [Resource(1, "item-none", 1)], [Resource(8, "", 0)]):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate,
                    lambda tx, bad=bad: tx.context.grants.grant(tx, bad, truncate=True), path=DRAW)


@pytest.mark.parametrize("code,resources", [
    (RpcCode.UNIMPLEMENTED, [Resource(7, "", 1)]), (RpcCode.UNIMPLEMENTED, [Resource(16, "", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(31, "", 1)]), (RpcCode.FAILED_PRECONDITION, [Resource(27, "photo-recipe-none", 1)]),
    (RpcCode.UNIMPLEMENTED, [Resource(1, "item-dated", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(1, "item-none", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(2, "card-none", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(17, "emb-none", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(8, "named", 1)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(8, "", 0)]), (RpcCode.FAILED_PRECONDITION, []),
    (RpcCode.FAILED_PRECONDITION, [Resource(8, "", 600000), Resource(8, "", 400001)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(15, "", 100001)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(3, "ac-1", 100)]),
    (RpcCode.FAILED_PRECONDITION, [Resource(1, "item-gacha_medal", 999990), Resource(2, "card-a-3", 1)]),
])
def test_a_refused_reward_changes_nothing_and_the_action_may_continue(kit, code, resources):
    def change(tx):
        before = tx.snapshot.SerializeToString()
        for action in (tx.context.grants.check, tx.context.grants.grant):
            with pytest.raises(RpcFailure) as failure:
                action(tx, [Resource(15, "", 1), *resources] if resources else [])
            assert failure.value.code == code
        assert tx.snapshot.SerializeToString() == before and not tx.events and not tx._touched
        tx.context.grants.check(tx, [Resource(15, "", 1)])
        assert tx.snapshot.SerializeToString() == before
        tx.context.grants.grant(tx, [Resource(15, "", 1)])
    reply = kit.mutate(change)
    assert reply.commonResponse.updatedData.balance.freeBalance == 1


@pytest.mark.parametrize("damage", ["repeated costume", "no stamina", "no parameters", "no idol"])
def test_a_card_that_cannot_be_completed_is_refused_before_any_change(tmp_path, damage):
    tables = {"no stamina": {"CharacterActivityLevel": []}, "no idol": {"Character": []}}.get(damage)

    def edit(snapshot):
        if damage == "repeated costume":
            for _ in range(2):
                snapshot.costumes.add(costumeId="cos-new-star")
        del snapshot.cards[:]
    kit = Kit(tmp_path, edit=edit, tables=tables)
    if damage == "no parameters":
        (kit.master / "CardParameter.json").write_text("[]")
        kit.reopen()

    def change(tx):
        before = tx.snapshot.SerializeToString()
        with pytest.raises(RpcFailure):
            tx.context.grants.grant(tx, [Resource(15, "", 1), Resource(2, "card-new-5", 1)])
        assert tx.snapshot.SerializeToString() == before and not tx._touched
    kit.mutate(change)


def test_costs_use_expiring_items_first_and_keep_empty_rows(tmp_path):
    def edit(snapshot):
        for expiry, amount in ((0, 5), (NOON + 2, 2), (NOON + 1, 1), (NOON, 9)):
            snapshot.items.add(itemId="item-gacha_ticket-r5", amount=amount, expiredTime=expiry)
        snapshot.points.add(pointType=1, amount=100)
        snapshot.balance.freeBalance, snapshot.balance.paidBalance = 30, 900
    kit = Kit(tmp_path, edit=edit)
    rules = kit.context.grants
    before = kit.snapshot()

    def pay(tx):
        cost = (*rules.cost("con-ticket", 4), Resource(8, "", 100), Resource(15, "", 30))
        assert not rules.missing(tx, cost)
        write_costs(rules.consume(tx, cost), tx.response.consumptionResults)
        assert rules.missing(tx, rules.cost("con-ticket", 5))
    reply = kit.mutate(pay, path=DRAW)
    assert [(row.resourceType, row.beforeAmount, row.afterAmount, row.amount) for row in reply.consumptionResults] == [
        (1, 8, 4, 4), (8, 100, 0, 100), (15, 30, 0, 30)]
    saved = kit.snapshot()
    assert [row.amount for row in saved.items] == [4, 0, 0, 9]
    assert saved.balance.freeBalance == 0 and saved.balance.paidBalance == 900
    assert_reply_covers_changes(before, saved, reply)
    for kind, code in ((15, RpcCode.FAILED_PRECONDITION), (16, RpcCode.UNIMPLEMENTED)):
        kit.refused(code, kit.mutate, lambda tx, kind=kind: rules.consume(
            tx, [Resource(1, "item-gacha_ticket-r5", 1), Resource(kind, "", 1)]))


def test_every_kind_of_point_can_be_a_cost(tmp_path):
    kit = Kit(tmp_path, edit=lambda snapshot: snapshot.points.add(pointType=6, amount=50))
    reply = kit.mutate(lambda tx: write_costs(tx.context.grants.consume(tx, [Resource(9, "", 30)]),
                                              tx.response.consumptionResults), path=DRAW)
    assert [(row.resourceType, row.beforeAmount, row.afterAmount) for row in reply.consumptionResults] == [(9, 50, 20)]
    assert reply.commonResponse.updatedData.points[0].amount == kit.snapshot().points[0].amount == 20
    for kind in (9, 11):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.mutate,
                    lambda tx, kind=kind: tx.context.grants.consume(tx, [Resource(kind, "", 21)]))


def test_a_cut_reward_shares_the_limit_of_recipes_too(tmp_path):
    kit = office(tmp_path)
    give(kit, Resource(27, "photo-recipe-3-1-0001", 1))

    def change(tx):
        write_results(tx.context.grants.grant(tx, [Resource(27, f"photo-recipe-3-1-{number:04}", 2) for number in (2, 3, 4)],
                                              truncate=True), tx.response.rewardResults)
    reply = kit.mutate(change, path=DRAW)
    assert [(row.amountI64, row.isTruncate) for row in reply.rewardResults] == [(2, False), (1, True), (0, True)]
    assert sum(row.amount for row in kit.snapshot().photoRecipes) == 4


def test_a_cost_with_alternatives_is_not_guessed(tmp_path):
    choice = {"resourceType": 1, "resourceIds": ["a", "b"], "amount": 1, "subResourceIds": []}
    kit = Kit(tmp_path, tables={"Consumption": [{"id": "con-choice", "resources": [choice]}]})
    with pytest.raises(RpcFailure) as failure:
        kit.context.grants.cost("con-choice")
    assert failure.value.code == RpcCode.UNIMPLEMENTED


def test_equal_resources_merge_in_first_seen_order():
    rows = [Resource(8, "", 1), Resource(1, "a", 2), Resource(8, "", 3), Resource(1, "b", 1)]
    assert merged(rows) == [Resource(8, "", 4), Resource(1, "a", 2), Resource(1, "b", 1)]
    assert grants.KINDS.isdisjoint({0, 6, 7, 12, 13, 16, 21, 23, 25, 30, 999})
