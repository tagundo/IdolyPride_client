"""Engine input of a grown and equipped unit, against values worked out by hand."""
from collections import Counter
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from idoly_local import live_prepare, main_live_rules
from idoly_local.live_input import MASTER_VERSION, SCHEMA_SHA256
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import schema as real_schema
from main_live_kit import QUEST, current, decode, game, grow, performer, rewrite

STATS = ("vocal", "dance", "visual", "stamina", "mental", "technique")


def prepare(game, edit=None):
    snapshot = current(game)
    if edit is not None:
        edit(snapshot)
    before = snapshot.SerializeToString()
    context = game.kit.context
    unit = live_prepare.prepare(context, snapshot, main_live_rules.resolve(context, QUEST), 1, 7)
    assert snapshot.SerializeToString() == before
    return unit


def stats(game, edit=None):
    unit = prepare(game, edit)
    return [tuple(getattr(card, name) for name in STATS) for card in performer(game.schema, unit.prepared).userDeck.cards]


def refused(game, code, detail, edit=None):
    with pytest.raises(RpcFailure) as failure:
        prepare(game, edit)
    assert failure.value.code == code and detail in failure.value.details


def equip(position, part1="", part2=""):
    def edit(snapshot):
        for identity in ("ac-vocal", "ac-both", "ac-mental", "ac-only-b"):
            snapshot.accessories.add(accessoryId=identity, amount=1)
        row = snapshot.deckPositions[position - 1]
        row.part1AccessoryId, row.part2AccessoryId = part1, part2
    return edit


def test_a_plain_unit_keeps_input_version_one_and_the_stored_values(game):
    unit = prepare(game)
    prepared, player = unit.prepared, performer(game.schema, unit.prepared)
    assert prepared["input_version"] == 1 and prepared["seed"] == 7 and prepared["music_id"] == "music-1"
    assert not any("bonuses" in row for row in prepared["cards"])
    assert prepared["cards"][1] == {"index": 2, "character_id": "char-b", "group_id": "group-1", "type": 2, "attribute": 2,
                                    "light_fans": 102, "middle_fans": 0, "heavy_fans": 0}
    assert [(card.index, card.cardId, card.level, card.rarity, card.displayCharacterId, card.displayCostumeId)
            for card in player.userDeck.cards] == [
        (index, f"card-{name}-3", 1, 3, "char-" + name, f"cos-{name}-live") for index, name in enumerate("abcde", 1)]
    assert stats(game) == [(110, 88, 77, 1101, 100, 100)] * 5
    assert [card.cardId for card in unit.cards] == [f"card-{name}-3" for name in "abcde"]
    assert unit.shown == tuple("char-" + name for name in "abcde")
    chart = lambda name: {decode(game.schema, "master.MusicChartPattern", raw).id for raw in prepared["proto"][name]}
    assert chart("Chart") == {"chart-1-002"} and chart("ReferenceChart") == {"chart-1-001"}


def test_an_opponent_joins_with_its_own_lanes_facts_and_skills(game):
    alone = prepare(game).prepared
    unit = performer(game.schema, alone)
    rival = type(unit)(index=2, name="Rival", isNpc=True)
    for lane, card in enumerate(unit.userDeck.cards, 6):
        rival.userDeck.cards.add().CopyFrom(card)
        rival.userDeck.cards[-1].index = lane
    extra = next(row["id"] for row in game.kit.context.catalog.rows("Skill")
                 if row["id"] not in {skill.skillId for card in unit.userDeck.cards for skill in card.skills})
    rival.userDeck.cards[0].skills[0].skillId = extra
    facts = tuple({**row, "index": row["index"] + 5} for row in alone["cards"])
    context = game.kit.context
    battle = live_prepare.prepare(context, current(game), main_live_rules.resolve(context, QUEST), 1, 7,
                                  live_prepare.Opponent(rival, facts))
    assert [row["index"] for row in battle.prepared["cards"]] == list(range(1, 11))
    users = [decode(game.schema, "api.LiveUserInfo", raw) for raw in battle.prepared["proto"]["UserInfo"]]
    assert users == [unit, rival] and len(battle.cards) == 5
    skills = {decode(game.schema, "master.Skill", raw).id for raw in battle.prepared["proto"]["Skill"]}
    assert extra in skills and len(skills) == len(alone["proto"]["Skill"]) + 1


def test_a_lent_unit_has_its_own_looks_additions_and_skills_and_no_help_from_owned_cards(game):
    grow(game, 30)
    snapshot, context = current(game), game.kit.context
    snapshot.staffs.add(parameterType=1, level=2)
    equip(1, "ac-vocal")(snapshot)
    snapshot.deckPositions[2].part1AccessoryId = "ac-both"
    own = live_prepare.prepare(context, snapshot, main_live_rules.resolve(context, QUEST), 1, 7)
    assert own.technique == (100,) * 5
    looks = tuple(live_prepare.unit_assets(game.schema, snapshot, 1, context.catalog).characterAssets)
    looks[0].costumeId = "cos-a-star"
    lent = live_prepare.Lent(looks, {lane: Counter(vocal=lane, dance=100, technique=9) for lane in range(1, 6)}, (0, 2, 0))
    for natural in (True, False):
        unit = live_prepare.prepare(context, snapshot, main_live_rules.resolve(context, QUEST), 1, 7,
                                    lent=replace(lent, natural_criticals=natural))
        cards = performer(game.schema, unit.prepared).userDeck.cards
        # Level 30: 1700 * 400 // 1000 = 680 vocal, times 1.1 for three stars = 748; the accessory adds 64.
        assert [card.vocal for card in cards] == [813, 750, 751, 752, 753]
        # An accessory with 55 permil and 101 dance raises the additions as well.
        assert [card.dance for card in cards] == [698, 698, 698 * 1055 // 1000 + 101, 698, 698]
        assert [card.technique for card in cards] == [109 if natural else 0] * 5 and unit.technique == (109,) * 5
        assert {tuple((row.index, row.skillId, row.skillLevel) for row in card.skills) for card in cards} == {((2, "skill-2", 2),)}
        assert cards[0].displayCostumeId == "cos-a-star" and not any("bonuses" in row for row in unit.prepared["cards"])


def test_each_card_type_reaches_the_engine_as_the_attribute_that_skills_aim_at(game):
    """The client's lists start with vocal, but AttributeType starts with dance."""
    main = {"card-a-3": "vocal", "card-b-3": "dance", "card-c-3": "visual"}
    for row in game.rows["Card"]:
        for name in ("vocal", "dance", "visual"):
            row[name + "RatioPermil"] = 400 if main.get(row["id"], "vocal") == name else 300
    rewrite(game, "Card")
    grow(game, 1)
    numbers = game.schema.pool.FindEnumTypeByName("enums.AttributeType").values_by_name
    expected = [numbers["AttributeType_" + main.get(f"card-{name}-3", "vocal").capitalize()].number for name in "abcde"]
    assert expected == [2, 1, 3, 2, 2]
    assert [row["attribute"] for row in prepare(game).prepared["cards"]] == expected


@pytest.mark.parametrize("vocal,dance,visual,attribute", ((334, 333, 333, 2), (400, 400, 200, 1), (400, 200, 400, 3),
                                                          (200, 400, 400, 3), (300, 300, 300, 3)))
def test_an_equal_main_stat_falls_to_the_later_type_like_in_the_client(vocal, dance, visual, attribute):
    master = {"vocalRatioPermil": vocal, "danceRatioPermil": dance, "visualRatioPermil": visual}
    assert live_prepare._attribute(master) == attribute


def test_learned_and_trained_skills_count_only_at_the_level_that_the_card_reaches(game):
    grow(game, 30, skillLevel1=2)
    skills = lambda: [(row.index, row.skillId, row.skillLevel, row.possessionType)
                      for row in performer(game.schema, prepare(game).prepared).userDeck.cards[0].skills]
    assert skills() == [(1, "skill-1", 1, 1), (2, "skill-2", 1, 1)]
    grow(game, 40, skillLevel1=2)
    assert skills() == [(1, "skill-1", 2, 1), (2, "skill-2", 1, 1)]
    card = performer(game.schema, prepare(game).prepared).userDeck.cards[0]
    assert (card.skillLevel1, card.skillLevel2, card.skillLevel3) == (2, 1, 0)


def test_a_status_conversion_brings_an_effect_that_states_the_limit(game):
    grow(game, 80, rarityTotalExp=210)
    effects = [decode(game.schema, "master.SkillEfficacy", raw).id for raw in prepare(game).prepared["proto"]["SkillEfficacy"]]
    assert effects == ["ef-dance_boost-1-target-self-10", "ef-score_get-1000-chart_dependence",
                       "ef-status_effect_change-target-self-dance_up-dance_boost"]


def test_live_abilities_of_all_owned_cards_raise_every_stat_and_reach_the_engine(game):
    # Level 30: 1700 * 400 // 1000 = 680 vocal, times 1.1 for three stars = 748.
    grow(game, 30)
    assert stats(game) == [(755, 598, 523, 1138, 100, 100)] * 5  # +10 permil vocal from a, +5 stamina from b.
    prepared = prepare(game).prepared
    assert prepared["input_version"] == 2
    assert [row["bonuses"] for row in prepared["cards"]] == [{"18": 20, "23": 15}] * 5
    # A card outside the unit helps as well, and a trained ability counts from its required level.
    def bench(snapshot):
        card = snapshot.cards.add(cardId="card-new-5", rarityTotalExp=110, totalExp=game.kit.context.cards.levels[30])
        game.kit.context.cards.apply(card, 0)
        snapshot.cards[0].liveAbilityLevel = 2
        game.kit.context.cards.apply(snapshot.cards[0], 0)
    assert [row["bonuses"] for row in prepare(game, bench).prepared["cards"]] == [{"18": 20, "20": 30, "23": 15}] * 5
    assert stats(game, bench)[0][0] == 755
    grow(game, 40)
    assert stats(game, bench)[0][0] == 2200 * 400 // 1000 * 1100 // 1000 * 1020 // 1000


@pytest.mark.parametrize("position,part1,part2,expected", (
    (1, "ac-vocal", "", (174, 88, 77, 1101, 100, 100)), (2, "ac-only-b", "", (110, 88, 86, 1101, 100, 100)),
    (3, "ac-both", "ac-mental", (110, 88 * 1055 // 1000 + 101, 77, 1101, 107, 100))))
def test_accessories_add_to_and_multiply_only_the_card_that_wears_them(game, position, part1, part2, expected):
    result = stats(game, equip(position, part1, part2))
    assert result.pop(position - 1) == expected and result == [(110, 88, 77, 1101, 100, 100)] * 4


def test_an_accessory_ability_raises_accessories_by_its_permil(game):
    grow(game, 30, "card-e-3")
    assert stats(game, equip(1, "ac-vocal"))[0][0] == 110 + 64 * 1500 // 1000
    assert stats(game, equip(3, "ac-both"))[2][1] == 88 * (1000 + 55 * 1500 // 1000) // 1000 + 101 * 1500 // 1000


def test_staff_and_company_bonuses_apply_like_the_client_does(game):
    def edit(snapshot):
        for kind in range(1, 7):
            snapshot.staffs.add(parameterType=kind, level=2 if kind in (1, 6) else 1)
        snapshot.characters[3].companyBonusParameterInfos.add(bonusParameterType=2, bonusParameterUpPermil=50)
    assert stats(game, edit) == [(110 * 1050 // 1000 if index == 3 else 110, 188, 77, 1101, 100, 200) for index in range(5)]


def test_assisted_and_historical_cards_perform_with_their_displayed_level(game):
    def edit(snapshot):
        snapshot.user.cardSupportLevel = 12
        card = snapshot.cards[0]
        card.supported = True
        game.kit.context.cards.apply(card, 12)
        snapshot.cards[1].rarityTotalExp = 0  # Old local starters never stored it.
    cards = performer(game.schema, prepare(game, edit).prepared).userDeck.cards
    assert [(card.level, card.rarity) for card in cards][:3] == [(12, 3), (1, 3), (1, 3)]
    assert (cards[0].vocal, cards[1].vocal) == (800 * 400 // 1000 * 1100 // 1000, 110)


@pytest.mark.parametrize("edit,code,detail", (
    (lambda s: s.deckPositions[0].photoIds.append("photo"), RpcCode.FAILED_PRECONDITION, "photo references must be owned"),
    (lambda s: setattr(s.cards[2], "vocal", 9999), RpcCode.FAILED_PRECONDITION, "do not match its growth"),
    (lambda s: setattr(s.cards[2], "level", 5), RpcCode.FAILED_PRECONDITION, "do not match its growth"),
    (lambda s: s.staffs.add(parameterType=1, level=99), RpcCode.FAILED_PRECONDITION, "staff level"),
    (lambda s: s.deckPositions.pop(), RpcCode.FAILED_PRECONDITION, "five distinct saved slots"),
    (lambda s: setattr(s.deckPositions[1], "cardId", "card-a-3"), RpcCode.FAILED_PRECONDITION, "distinct owned"),
    (equip(1, "ac-only-b"), RpcCode.FAILED_PRECONDITION, "does not fit"),
    (equip(1, "ac-mental"), RpcCode.FAILED_PRECONDITION, "does not fit"),
    (equip(1, "", "ac-vocal"), RpcCode.FAILED_PRECONDITION, "does not fit"),
    (lambda s: (equip(1, "ac-vocal")(s), setattr(s.deckPositions[1], "part1AccessoryId", "ac-vocal")),
     RpcCode.FAILED_PRECONDITION, "exceed owned quantities")))
def test_units_that_cannot_be_prepared_are_refused_and_not_approximated(game, edit, code, detail):
    refused(game, code, detail, edit)


# One photo ability of every kind; the three cards of the first lanes have types 2, 1 and 3 in the photo tests.
ABILITIES = {
    "flat": {"abilityType": 3}, "permil": {"abilityType": 4}, "score": {"abilityType": 18}, "critical": {"abilityType": 23},
    "cut": {"abilityType": 31}, "skill": {"abilityType": 13, "skillId": "skill-3"},
    "received": {"abilityType": 27, "statusEffectType": 2}, "given": {"abilityType": 30, "statusEffectType": 13},
    "center": {"abilityType": 23, "abilityTargetId": "center"}, "neighbor": {"abilityType": 4, "abilityTargetId": "neighbor"},
    "all": {"abilityType": 4, "abilityTargetId": "all"}, "scorer": {"abilityType": 3, "conditionCardType": 1},
    "supporter": {"abilityType": 3, "conditionCardType": 3}, "solo": {"abilityType": 3, "conditionLiveType": 1},
    "battle": {"abilityType": 3, "conditionLiveType": 2}, "gold": {"abilityType": 15}, "fans": {"abilityType": 24},
    "mood": {"abilityType": 3, "moodType": 2}, "any status": {"abilityType": 28}, "no skill": {"abilityType": 13}}


@pytest.fixture
def album(game):
    """Put photos into the deck: ``album({lane: [{ability: value}, ...]})`` returns an edit of the snapshot."""
    game.rows["PhotoAbility"] = [{"id": "ability-" + name, **row} for name, row in ABILITIES.items()]
    game.rows["PhotoAbilityTarget"] = [{"id": name, "type": kind} for name, kind in (("all", 2), ("center", 3), ("neighbor", 4))]
    for table in ("PhotoAbility", "PhotoAbilityTarget"):
        rewrite(game, table)
    for name, kind in (("b", 1), ("c", 3)):
        next(row for row in game.rows["Card"] if row["id"] == f"card-{name}-3")["type"] = kind
    rewrite(game, "Card")
    def place(lanes, **values):
        def edit(snapshot):
            for lane, photos in lanes.items():
                for number, abilities in enumerate(photos):
                    photo = snapshot.photos.add(photoId=f"photo-{lane}-{number}")
                    for name, value in abilities.items():
                        photo.abilities.add(**{"photoAbilityId": "ability-" + name, "effectValue": value, "isAvailable": True, **values})
                    snapshot.deckPositions[lane - 1].photoIds.append(photo.photoId)
        return edit
    return place


def test_photos_add_their_stored_values_to_the_card_that_wears_them(game, album):
    # 100 vocal times 1.1 for three stars is 110; the permil of both photos count once, together.
    result = stats(game, album({3: [{"flat": 40, "permil": 100}, {"permil": 25, "flat": 2}]}))
    assert result.pop(2)[0] == 110 * 1125 // 1000 + 42 and result == [(110, 88, 77, 1101, 100, 100)] * 4
    assert stats(game, album({1: [{"flat": 40, "permil": 100}]}, isAvailable=False)) == [(110, 88, 77, 1101, 100, 100)] * 5


def test_photos_reach_the_centre_and_the_idols_that_stand_next_to_the_card(game, album):
    # The lanes stand as 4 2 1 3 5 on stage.
    for lane, neighbors in {1: {2, 3}, 2: {1, 4}, 3: {1, 5}, 4: {2}, 5: {3}}.items():
        raised = {index for index, row in enumerate(stats(game, album({lane: [{"neighbor": 500}]})), 1) if row[0] == 165}
        assert raised == neighbors
        cards = prepare(game, album({lane: [{"center": 7, "score": 3}]})).prepared["cards"]
        assert {row["index"]: row["bonuses"] for row in cards if "bonuses" in row} == {
            **{lane: {"18": 3}}, 1: {"18": 3, "23": 7} if lane == 1 else {"23": 7}}


def test_a_photo_counts_only_for_its_own_card_type_and_kind_of_live(game, album):
    everything = {"scorer": 1, "supporter": 10, "solo": 100, "battle": 1000}
    assert [row[0] - 110 for row in stats(game, album({lane: [everything] for lane in range(1, 6)}))] == [100, 101, 110, 100, 100]
    context, snapshot = game.kit.context, current(game)
    rival = type(performer(game.schema, prepare(game).prepared))(index=2)
    album({1: [everything]})(snapshot)
    battle = live_prepare.prepare(context, snapshot, main_live_rules.resolve(context, QUEST), 1, 7, live_prepare.Opponent(rival, ()))
    assert performer(game.schema, battle.prepared).userDeck.cards[0].vocal == 110 + 1000


def test_photo_skills_follow_the_skills_of_the_card_as_in_official_replies(game, album):
    prepared = prepare(game, album({2: [{"skill": 2}, {"skill": 1, "score": 5}]})).prepared
    skills = [[(row.index, row.skillId, row.skillLevel, row.possessionType) for row in card.skills]
              for card in performer(game.schema, prepared).userDeck.cards]
    assert skills == [[(1, "skill-1", 1, 1)], [(1, "skill-1", 1, 1), (1001, "skill-3", 2, 2), (1002, "skill-3", 1, 2)],
                      *[[(1, "skill-1", 1, 1)]] * 3]
    assert {"skill-3"} < {decode(game.schema, "master.Skill", raw).id for raw in prepared["proto"]["Skill"]}
    refused(game, RpcCode.FAILED_PRECONDITION, "skill level has no effects", album({2: [{"skill": 9}]}))


def test_photo_effects_choose_the_lowest_input_version_that_can_state_them(game, album):
    def facts(*photos):
        prepared = prepare(game, album({4: list(photos)})).prepared
        return prepared["input_version"], {name: value for name, value in prepared["cards"][3].items() if name in ("bonuses", "modifiers")}
    assert facts({"flat": 9}) == (1, {}) and facts({"score": 5}, {"score": 6}) == (2, {"bonuses": {"18": 11}})
    assert facts({"cut": 5}) == (3, {"bonuses": {"31": 5}})
    assert facts({"received": 2, "given": 5}, {"received": 1}) == (3, {"modifiers": [
        {"type": 27, "status": 2, "amount": 3}, {"type": 30, "status": 13, "amount": 5}]})


def test_photos_beyond_the_open_slots_of_a_card_stay_in_the_deck_but_do_not_count(game, album):
    # A card opens two slots at once and the third at level 65.
    photos = {1: [{"flat": 1}, {"flat": 10}, {"flat": 100}]}
    assert [row[0] for row in stats(game, album(photos))] == [121, 110, 110, 110, 110]
    grow(game, 65)
    full = stats(game, album(photos))
    assert full[0][0] - full[1][0] == 111
    request = game.schema.request_type("/api.Quest/ListAsset")(questId=QUEST, deckNumber=1)
    grow(game, 1)
    snapshot = current(game)
    album(photos)(snapshot)
    shown = live_prepare.deck_assets(game.schema, snapshot, request, game.kit.context.catalog)
    assert len(shown.characterAssets) == 5 and len(snapshot.deckPositions[0].photoIds) == 3


def test_a_hair_that_no_master_holds_shows_the_usual_one_as_in_the_client(game):
    snapshot, catalog = current(game), game.kit.context.catalog
    usual = live_prepare.unit_assets(game.schema, snapshot, 1, catalog)
    snapshot.deckPositions[1].hairId = "00000000-0000-4000-8000-000000000000"
    before = snapshot.SerializeToString()
    assert live_prepare.unit_assets(game.schema, snapshot, 1, catalog) == usual and snapshot.SerializeToString() == before
    snapshot.deckPositions[1].hairId = "hair-a-live"  # One of another idol is still refused.
    with pytest.raises(RpcFailure, match="hair must resolve"):
        live_prepare.unit_assets(game.schema, snapshot, 1, catalog)


def test_every_unit_of_a_captured_official_account_can_go_on_stage():
    masters, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to dress the units of official accounts")
    catalog, units = MasterCatalog(Path(masters)), 0
    for path in sorted(Path(captures).glob("*.bin")):
        snapshot = real_schema().response_type("/api.User/Get").FromString(path.read_bytes())
        for deck in snapshot.decks:
            if sum(row.number == deck.number and bool(row.cardId) for row in snapshot.deckPositions) == 5:
                looks = live_prepare.unit_assets(real_schema(), snapshot, deck.number, catalog).characterAssets
                assert len({row.characterId for row in looks}) == 5 and all(row.hairId for row in looks)
                units += 1
    assert units


@pytest.mark.parametrize("name", ("all", "gold", "fans", "mood", "any status", "no skill"))
def test_a_photo_ability_without_a_known_effect_is_refused_unless_it_is_locked(game, album, name):
    refused(game, RpcCode.UNIMPLEMENTED, "photo ability in the unit is not supported", album({1: [{name: 5}]}))
    assert prepare(game, album({1: [{name: 5}]}, isAvailable=False)).prepared["input_version"] == 1


def test_a_photo_ability_that_the_master_does_not_hold_is_refused(game, album):
    edit = album({1: [{"flat": 5}]}, photoAbilityId="missing")
    refused(game, RpcCode.FAILED_PRECONDITION, "photo ability in the unit is unknown", edit)
    refused(game, RpcCode.FAILED_PRECONDITION, "unknown or invalid", album({1: [{"flat": -5}]}))


@pytest.fixture
def bonus(game):
    """Give the quest a live bonus with one passive skill of the stage."""
    game.rows["LiveBonusGroup"] = [{"groupId": "group", "liveBonusIds": ["bonus"]}]
    game.rows["LiveBonus"] = [{"id": "bonus", "liveAbilityId": "stage-ability", "liveAbilityLevel": 2}]
    game.rows["LiveAbility"].append({"id": "stage-ability", "levels": [
        {"level": level, "requiredCardLevel": 0, "type": 13, "value": value, "skillId": "skill-3"} for level, value in ((1, 2), (2, 1))]})
    next(row for row in game.rows["Quest"] if row["id"] == QUEST)["liveBonusGroupId"] = "group"
    for table in ("LiveBonusGroup", "LiveBonus", "LiveAbility", "Quest"):
        rewrite(game, table)
    def units(opponent=None):
        context = game.kit.context
        live = SimpleNamespace(id=QUEST, quest=context.catalog.ids("Quest")[QUEST], reference_chart_id="chart-1-001")
        prepared = live_prepare.prepare(context, current(game), live, 1, 7, opponent).prepared
        return prepared, [decode(game.schema, "api.LiveUserInfo", raw) for raw in prepared["proto"]["UserInfo"]]
    return units


def test_a_live_bonus_gives_the_stage_skill_to_both_sides(game, bonus):
    prepared, (own,) = bonus()
    row, = own.userDeck.bonusSkills
    assert (row.index, row.skillId, row.skillLevel, row.possessionType, row.liveAbilityId, row.liveAbilityLevel) == (
        3001, "skill-3", 1, 4, "stage-ability", 2)
    assert "skill-3" in {decode(game.schema, "master.Skill", raw).id for raw in prepared["proto"]["Skill"]}
    rival = type(own)(index=2, name="Rival")
    _prepared, users = bonus(live_prepare.Opponent(rival, ()))
    assert [len(user.userDeck.bonusSkills) for user in users] == [1, 1] and not rival.userDeck.bonusSkills


def test_a_stage_that_no_master_holds_uses_the_same_unit_and_favours_its_idols_on_both_sides(game, bonus):
    """VENUS battles and training stages bring their own quest row; an EX tower favours one group."""
    game.rows["QuestCharacterAdvantage"] = [{"id": "group-a", "advantagePermil": 1250, "characterIds": ["char-a", "char-c"]}]
    rewrite(game, "QuestCharacterAdvantage")
    context, snapshot = game.kit.context, current(game)
    row = {**context.catalog.ids("Quest")[QUEST], "id": "pvp-quest", "areaId": "", "QuestCharacterAdvantageId": "group-a"}
    live = SimpleNamespace(id="pvp-quest", quest=row, reference_chart_id="chart-1-001")
    rival = decode(game.schema, "api.LiveUserInfo", b"")
    rival.index, rival.name = 2, "Rival"
    facts = ({"index": 6, "character_id": "char-c"}, {"index": 7, "character_id": "char-x"})
    prepared = live_prepare.prepare(context, snapshot, live, 1, 7, live_prepare.Opponent(rival, facts)).prepared
    assert {card["index"]: card["character_advantage_permil"] for card in prepared["cards"]
            if "character_advantage_permil" in card} == {1: 1250, 3: 1250, 6: 1250}
    assert "character_advantage_permil" not in facts[0]  # The prepared rival is not changed.
    looks = live_prepare.unit_assets(game.schema, snapshot, 1, context.catalog)
    request = game.schema.request_type("/api.Quest/ListAsset")
    assert looks == live_prepare.deck_assets(game.schema, snapshot, request(questId=QUEST, deckNumber=1), context.catalog)
    for quest in ("", "pvp-quest"):  # The list itself still needs a quest of the masters.
        with pytest.raises(RpcFailure) as failure:
            live_prepare.deck_assets(game.schema, snapshot, request(questId=quest, deckNumber=1), context.catalog)
        assert failure.value.code == RpcCode.INVALID_ARGUMENT
    row["QuestCharacterAdvantageId"] = "missing"
    with pytest.raises(RpcFailure, match="favoured idols"):
        live_prepare.prepare(context, snapshot, live, 1, 7)


@pytest.mark.parametrize("table,change,code", (
    ("LiveBonusGroup", lambda row: row.update(groupId="other"), RpcCode.FAILED_PRECONDITION),
    ("LiveBonusGroup", lambda row: row.update(liveBonusIds=[]), RpcCode.FAILED_PRECONDITION),
    ("LiveBonus", lambda row: row.update(id="other"), RpcCode.UNIMPLEMENTED),
    ("LiveBonus", lambda row: row.update(liveAbilityLevel=3), RpcCode.UNIMPLEMENTED),
    ("LiveAbility", lambda row: row["levels"][1].update(type=4), RpcCode.UNIMPLEMENTED),
    ("LiveAbility", lambda row: row["levels"][1].update(moodType=1), RpcCode.UNIMPLEMENTED)))
def test_a_live_bonus_that_cannot_be_read_refuses_the_live(game, bonus, table, change, code):
    change(game.rows[table][-1])
    rewrite(game, table)
    with pytest.raises(RpcFailure, match="live bonus of this quest") as failure:
        bonus()
    assert failure.value.code == code


@pytest.mark.parametrize("kind,mood", ((13, 0), (14, 0), (26, 0), (4, 3)))
def test_an_unknown_kind_of_live_ability_is_refused(game, kind, mood):
    game.rows["LiveAbility"][0]["levels"][0].update(type=kind, moodType=mood)
    rewrite(game, "LiveAbility")
    grow(game, 30, "card-a-3")
    refused(game, RpcCode.UNIMPLEMENTED, "live ability is not supported")


@pytest.mark.parametrize("table,change", (
    ("SkillEfficacy", lambda rows: rows.pop(0)), ("SkillTrigger", lambda rows: rows[0].update(id="other")),
    ("Skill", lambda rows: rows[0]["levels"][0].update(skillDetails=[])),
    ("ComboAdvantage", lambda rows: rows.append(dict(rows[0]))), ("QuestAudienceAdvantage", lambda rows: rows[0].update(id="x")),
    ("MusicChartPattern", lambda rows: [row.update(id="x") for row in rows if row["id"] == "chart-1-001"]),
    ("QuestPressure", lambda rows: rows[0].update(id="other")), ("Stage", lambda rows: rows[0].update(id="other"))))
def test_a_missing_master_reference_is_refused(game, table, change):
    change(game.rows[table])
    rewrite(game, table)
    refused(game, RpcCode.FAILED_PRECONDITION, "Local live input: ")


def test_only_the_verified_current_server_data_is_accepted(game, monkeypatch):
    def changed(*_):
        raise ValueError("changed")
    monkeypatch.setattr(live_prepare, "require_master_cohort", changed)
    refused(game, RpcCode.FAILED_PRECONDITION, "unapproved or changed")
    monkeypatch.undo()
    assert game.schema.fingerprint == SCHEMA_SHA256
    live = main_live_rules.resolve(game.kit.context, QUEST)
    (game.master / "!version.txt").write_text(MASTER_VERSION)
    with pytest.raises(RpcFailure, match="current server data"):
        live_prepare.prepare(game.kit.context, current(game), live, 1, 7)
