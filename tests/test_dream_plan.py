"""The stages and the growth of a training area, first on small masters and then on the original ones."""
import itertools
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from idoly_local import dream_plan as rules
from idoly_local.dream_plan import DANCE, SKILL, VISUAL, VOCAL, Option, Stage, choose, display_limit, grade, outline, reached

ABILITIES = {
    "vocal": {"abilityType": 3}, "vocal-old": {"abilityType": 3}, "vocal-rise": {"abilityType": 4},
    "dance": {"abilityType": 1}, "visual-rise": {"abilityType": 6}, "mental": {"abilityType": 9},
    "boost": {"abilityType": 28, "statusEffectType": 5}, "boost-other": {"abilityType": 28, "statusEffectType": 6},
    "sing": {"abilityType": SKILL, "skillId": "s-sing"}, "shout": {"abilityType": SKILL, "skillId": "s-shout"},
}
SKILLS = {"s-sing": {"levels": [{"level": number} for number in range(1, 9)]},
          "s-shout": {"levels": [{"level": number} for number in range(1, 7)]}}
LIVES = {attribute: [Stage(difficulty, difficulty * 1000, f"{attribute}-{difficulty}") for difficulty in range(1, 338)]
         for attribute in (DANCE, VOCAL, VISUAL)}


def photo(identity, level, *options, rarity=5):
    return SimpleNamespace(photoId=identity, level=level, rarity=rarity, abilities=[
        SimpleNamespace(photoAbilityId=name, effectValue=value, grade=colour) for name, value, colour in options])


def plan(base, material, **more):
    return outline(base, material, ABILITIES, SKILLS, LIVES, **more)


@pytest.mark.parametrize("base, material, stages, manuals, difficulty", [
    (10, 10, 15, 2, 60), (55, 44, 15, 2, 94), (55, 45, 20, 2, 95), (80, 80, 25, 3, 152), (120, 120, 35, 4, 228),
    (155, 175, 35, 4, 314), (160, 160, 50, 5, 304), (175, 175, 50, 5, 333), (200, 200, 50, 5, 335)])
def test_both_qualities_decide_the_size_the_price_and_the_difficulty(base, material, stages, manuals, difficulty):
    found = plan(photo("b", base, ("vocal", 100, 1)), photo("m", material, ("dance", 100, 1)))
    assert (found.stages, found.manuals, found.difficulty) == (stages, manuals, difficulty)


@pytest.mark.parametrize("difficulty, expected", [
    (40, (1, 0)), (99, (1, 0)), (100, (2, 0)), (150, (3, 0)), (199, (3, 0)), (200, (4, 0)), (229, (4, 0)), (230, (5, 0)),
    (239, (5, 0)), (240, (6, 1)), (259, (6, 2)), (329, (6, 9)), (330, (6, 10)), (335, (6, 10))])
def test_the_grade_follows_the_difficulty(difficulty, expected):
    assert grade(difficulty) == expected


def test_a_similar_material_brings_more_growth():
    def growth(*options, rarity=5):
        found = plan(photo("b", 60, ("vocal", 10_000, 1), rarity=rarity), photo("m", 60, *options))
        assert found.growth_permil == found.options[0].growth // 10
        return found.growth_permil

    different, kind, same = growth(("dance", 1, 10)), growth(("vocal-old", 1, 1)), growth(("vocal", 1, 1))
    assert (different, kind, same) == (160, 160 + 80 + 8, 160 + 80 + 40 + 8)
    assert growth(("vocal", 1, 10)) == 160 + 80 + 40 + 80  # The colour of the option counts as well,
    assert growth(("vocal-old", 1, 10), ("vocal", 1, 1)) == 160 + 80 + 80  # and the best option of the material wins.
    assert growth(("vocal", 1, 10), rarity=4) == 360 * 7 // 10


def test_boosts_of_another_status_are_another_kind():
    base = photo("b", 60, ("boost", 11, 1))
    assert plan(base, photo("m", 60, ("boost-other", 9, 1))).growth_permil == 160
    assert plan(base, photo("m", 60, ("boost", 9, 1))).growth_permil == 288


@pytest.mark.parametrize("level, other, quality, growth", [
    (5, "vocal", 120, 0), (5, "shout", 175, 1), (5, "sing", 60, 1), (5, "sing", 120, 2), (5, "sing", 160, 3),
    (7, "sing", 160, 1), (8, "sing", 160, 0)])
def test_a_skill_needs_a_skill_and_stops_at_its_last_level(level, other, quality, growth):
    base = photo("b", quality, ("sing", level, 1), ("vocal", 100, 1))
    found = plan(base, photo("m", quality, (other, 1, 1)))
    assert found.options[0] == Option("sing", level, growth)
    assert found.growth_permil >= 100  # The skill has no rate of its own.


def test_the_shown_growth_never_hides_the_grade_and_the_stages():
    weakest = plan(photo("b", 10, ("vocal", 100, 1), rarity=4), photo("m", 10, ("dance", 1, 1)))
    assert weakest.growth_permil == 105
    assert plan(photo("b", 10, ("sing", 1, 1), rarity=4), photo("m", 10, ("dance", 1, 1))).growth_permil == 100


@pytest.mark.parametrize("options, expected", [
    ([("vocal", 90, 1), ("dance", 100, 1)], DANCE), ([("vocal", 60, 1), ("vocal-old", 60, 1), ("dance", 100, 1)], VOCAL),
    ([("visual-rise", 5, 1), ("mental", 900, 1)], VISUAL), ([("vocal", 10, 1), ("visual-rise", 500, 1)], VOCAL),
    ([("vocal-rise", 5, 1), ("dance", 0, 1)], VOCAL)])
def test_the_strongest_option_decides_the_attribute(options, expected):
    assert plan(photo("b", 60, *options), photo("m", 60, ("dance", 1, 1))).attribute == expected


def test_a_base_without_such_an_option_has_one_attribute_for_good():
    found = {plan(photo("b", 60, ("mental", 5, 1)), photo(name, 60, ("dance", 1, 1))).attribute for name in "mnopq"}
    others = {plan(photo(str(number), 60, ("mental", 5, 1)), photo("m", 60, ("dance", 1, 1))).attribute for number in range(30)}
    assert len(found) == 1 and others == {DANCE, VOCAL, VISUAL}


def test_an_unknown_option_is_an_error():
    with pytest.raises(KeyError):
        plan(photo("b", 60, ("vocal", 5, 1)), photo("m", 60, ("new", 5, 1)))


def test_the_growth_rises_evenly_and_ends_exactly():
    values = [reached(100, stage, 35) for stage in range(36)]
    assert values == sorted(values) and values[0] == 0 and values[-1] == 100
    assert max(after - before for before, after in itertools.pairwise(values)) == 3
    assert [reached(2, stage, 15) for stage in range(16)] == [0] * 8 + [1] * 7 + [2]
    # Planned again after 20 stages with 57 of 100 reached: nothing is lost, and the remaining stages bring the rest.
    again = [reached(120, stage, 50, 20, 57) for stage in range(20, 51)]
    assert again == sorted(again) and again[0] == 57 and again[-1] == 120
    assert reached(120, 35, 35, 35, 120) == 120


@pytest.mark.parametrize("stages, quality", [(15, 10), (20, 55), (25, 100), (35, 130), (50, 175)])
def test_the_stages_rise_to_the_last_difficulty(stages, quality):
    found = plan(photo("b", quality, ("vocal", 100, 1)), photo("m", quality, ("dance", 1, 1)))
    quests = choose("b", "m", found, LIVES)
    numbers = [int(quest.partition("-")[2]) for quest in quests]
    assert len(set(quests)) == stages and numbers == sorted(numbers) and all(quest.startswith("2-") for quest in quests)
    assert abs(numbers[-1] - found.difficulty) <= 2 and abs(numbers[0] - found.difficulty * 35 // 100) <= 2


def test_the_two_photos_alone_choose_the_stages():
    found = plan(photo("b", 120, ("vocal", 100, 1)), photo("m", 120, ("dance", 1, 1)))
    assert choose("b", "m", found, LIVES) == choose("b", "m", found, LIVES)
    assert choose("b", "m", found, LIVES) != choose("b", "n", found, LIVES) != choose("c", "n", found, LIVES)
    # Written down, so that no Python version and no device chooses others.
    assert choose("b", "m", found, LIVES)[:4] == ["2-79", "2-84", "2-88", "2-92"]


def test_cleared_stages_stay_when_an_area_is_planned_again():
    small = plan(photo("b", 100, ("vocal", 100, 1)), photo("m", 130, ("dance", 1, 1)))
    before = choose("b", "m", small, LIVES)
    cleared = tuple(next(stage for stage in LIVES[VOCAL] if stage.quest == quest) for quest in before[:20])
    large = plan(photo("b", 160, ("vocal", 150, 1)), photo("m", 190, ("dance", 1, 1)))
    after = choose("b", "m", large, LIVES, cleared)
    numbers = [int(quest.partition("-")[2]) for quest in after]
    assert (small.stages, large.stages) == (25, 50) and len(set(after)) == 50 and after[:20] == before[:20]
    assert numbers[20:] == sorted(numbers[20:]) and min(numbers[20:]) >= numbers[19] - 2


def test_new_stages_are_never_easier_than_the_last_cleared_one():
    small = plan(photo("b", 155, ("vocal", 100, 1)), photo("m", 160, ("dance", 1, 1)))
    before = choose("b", "m", small, LIVES)
    cleared = tuple(next(stage for stage in LIVES[VOCAL] if stage.quest == quest) for quest in before)
    large = plan(photo("b", 160, ("vocal", 150, 1)), photo("m", 165, ("dance", 1, 1)))
    after = choose("b", "m", large, LIVES, cleared)
    assert (len(before), len(after)) == (35, 50) and after[:35] == before
    # The even rise over fifty stages alone would begin again at 251.
    assert min(int(quest.partition("-")[2]) for quest in after[35:]) > 285


def test_a_short_list_of_lives_shortens_the_area_before_it_is_shown():
    lives = {VOCAL: LIVES[VOCAL][:7]}
    found = outline(photo("b", 60, ("vocal", 5, 1)), photo("m", 60, ("dance", 5, 1)), ABILITIES, SKILLS, lives)
    assert found.stages == 7 == len(choose("b", "m", found, lives))


def test_the_gauge_never_ends_at_zero():
    limit = lambda *row: display_limit(Option(*row), ABILITIES, SKILLS)
    assert limit("vocal", 1000, 160) == 1400 and limit("sing", 5, 1) == 8 and limit("shout", 5, 1) == 6
    assert limit("vocal", 0, 0) == 1  # The client divides by it.
    assert limit("sing", 9, 0) == 9


@pytest.mark.parametrize("name, value", [
    ("FOUR_STARS_PERMIL", 600), ("GROWTH", {**rules.GROWTH, 15: 120}), ("AREAS", rules.AREAS[:-1]),
    ("AREAS", ((10, 0, 40, 1), (0, 0, 15, 1))), ("AREAS", ((0, 0, 15, 0),)), ("AREAS", rules.AREAS[1:4] + rules.AREAS[:1]),
    ("GRADES", ((250, 6), *rules.GRADES[1:])), ("CHOICES", 0), ("EASIEST", 0)])
def test_rules_that_do_not_fit_together_are_refused(monkeypatch, name, value):
    monkeypatch.setattr(rules, name, value)
    with pytest.raises(ValueError):
        rules.check_rules()


# The original masters

@pytest.fixture(scope="module")
def original():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("The server data is not available")
    from idoly_local.restored_masters import MasterCatalog
    return MasterCatalog(Path(directory))


def test_every_original_skill_has_room_for_training(original):
    skills, abilities = original.ids("Skill"), original.ids("PhotoAbility")
    room = {(rules.last_level(skills[row["skillId"]]), max(level["value"] for level in row["photoAbilityLevels"]))
            for row in abilities.values() if row["abilityType"] == SKILL}
    # The quality of a photo ends at level 5, the skill itself at 8 or 6.
    assert room == {(8, 5), (8, 4), (8, 3), (6, 5)}


def test_the_original_lives_fill_every_size_of_area(original):
    """An even rise that ends where the grade says, for each attribute and every quality that a photo can have."""
    quests, lives = original.ids("Quest"), {DANCE: [], VOCAL: [], VISUAL: []}
    for row in (quests[name] for area in original.main_areas() for name in area["questIds"]):
        if int(row["clearScore"]) and not row["liveBonusGroupId"]:
            weights = row["beatDanceWeightPermil"], row["beatVocalWeightPermil"], row["beatVisualWeightPermil"]
            lives[1 + weights.index(max(weights))].append(Stage(row["difficultyLevel"], int(row["clearScore"]), row["id"]))
    of = {stage.quest: stage.difficulty for rows in lives.values() for stage in rows}
    for quality in range(10, 176, 15):
        for option in ("dance", "vocal", "visual-rise"):
            found = outline(photo("b", quality, (option, 100, 1)), photo("m", quality, ("mental", 1, 1)), ABILITIES, SKILLS, lives)
            stages = [of[quest] for quest in choose("b", "m", found, lives)]
            assert len(stages) == found.stages and stages == sorted(stages)
            assert abs(stages[-1] - found.difficulty) <= 8 and stages[0] <= found.difficulty * 45 // 100


def test_no_original_photo_has_one_option_twice(original):
    """The client looks for an option by its identity and takes the first one."""
    rows = [row["photoAbilityIds"] for row in original.rows("PhotoAbilitySet")]
    rows += [[option["photoAbilityId"] for option in row["abilities"]] for row in original.rows("PhotoAllInOne")]
    assert rows and all(len(set(row)) == len(row) <= 5 for row in rows)
