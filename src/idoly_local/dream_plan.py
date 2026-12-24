"""The stages and the growth of one training area: a pure function of two photos (item 3.5).

``outline`` is everything that the material list shows. ``GenerateArea`` calls it
again with the same two photos and saves the result, so the preview cannot differ
from the area. No capture and no master holds the official formulas: the values
below are LOCAL RULES, docs/image-training.md gives their reasons. Every stage is
an original main live, with its own song, chart, venue and target score.
"""
from __future__ import annotations

import hashlib
from typing import NamedTuple


# ---- Local rules, to change as one likes. An area that exists keeps what it was made with. ----
# From these two qualities together and from this quality of the base on, an area has so many stages and costs so
# many manuals. Players report the first row and the 35 stages below it.
AREAS = ((320, 160, 50, 5), (240, 0, 35, 4), (160, 0, 25, 3), (100, 0, 20, 2), (0, 0, 15, 2))
# The difficulty of the last stage: this part in a thousand of both qualities, within these bounds. Main lives reach 337,
# and fewer than fifteen of one attribute are easier than 50.
DIFFICULTY_PERMIL, EASIEST, HARDEST = 950, 60, 335
FIRST_STAGE_PERMIL = 350  # The first stage has this part of that difficulty, and the others rise evenly.
CHOICES = 3  # Each stage is one of so many unused lives next to its difficulty, chosen by the two photos.
# Difficulty of the last stage from which on an area has this DreamAreaRankType. S+1 to S+10 follow in steps of ten.
D, C, B, A, S, S_PLUS = range(1, 7)
GRADES = ((240, S_PLUS), (230, S), (200, A), (150, B), (100, C), (0, D))
PLUS_STEP, LAST_PLUS = 10, 10
# How much an option grows until the last stage, in thousandths of its value: for the number of stages, for a material
# with an option of the same kind, more for exactly the same one, and more for the colour (grade 1 to 10) of that option.
GROWTH = {50: 200, 35: 180, 25: 170, 20: 160, 15: 150}
SAME_KIND, SAME_OPTION, FOR_EACH_GRADE, LAST_GRADE = 80, 40, 8, 10
FOUR_STARS_PERMIL = 700  # A base of four stars grows only by this part of it.
# A skill grows by one level when the material has a skill, and by more for the same skill from these qualities on.
SKILL_QUALITIES = (240, 320)
# ------------------------------------------------------------------------------------------------

SKILL = 13  # PhotoAbilityType of a photo skill, whose value is its level.
FOUR_STARS = 4
DANCE, VOCAL, VISUAL = 1, 2, 3  # AttributeType, in the order of the photo ability types 1 to 6.
SHOWN_GROWTH = 100  # The material screen hides the grade and the number of stages below this growth (0x542dbe0).


class Option(NamedTuple):
    """One option of the base: its value before the training, and what the training adds.

    ``kept`` is the part of ``growth`` that was reached when the area was planned again.
    """

    id: str
    start: int
    growth: int
    kept: int = 0


class Outline(NamedTuple):
    difficulty: int
    stages: int
    manuals: int
    attribute: int
    growth_permil: int
    options: tuple[Option, ...]


class Stage(NamedTuple):
    """A main live that can be a stage, in the order of its difficulty."""

    difficulty: int
    score: int
    quest: str


def grade(difficulty: int) -> tuple[int, int]:
    """The rank type of an area and its plus, which only S+ has."""
    rank = next(rank for least, rank in GRADES if difficulty >= least)
    return rank, min(LAST_PLUS, (difficulty - GRADES[1][0]) // PLUS_STEP) if rank == S_PLUS else 0


def reached(growth: int, stage: int, last: int, first: int = 0, kept: int = 0) -> int:
    """What ``stage`` cleared stages of ``last`` bring; ``kept`` was there after the first ``first`` of them."""
    if stage <= first:
        return kept
    return kept + (growth - kept) * (stage - first) // (last - first)


def last_level(skill: dict) -> int:
    return max(row["level"] for row in skill["levels"])


def outline(base, material, abilities: dict, skills: dict, lives: dict[int, list[Stage]],
            attribute: int | None = None) -> Outline:
    """Plan the area of ``base`` with ``material``, both like a ``UserPhoto`` whose options have their untrained values.

    ``abilities`` and ``skills`` are master rows by identity, and ``lives`` the possible stages of each attribute.
    A KeyError tells that a photo has an option which these masters do not know.
    """
    quality = base.level + material.level
    stages, manuals = next((stages, manuals) for both, own, stages, manuals in AREAS
                           if quality >= both and base.level >= own)
    attribute = attribute or _attribute(base, abilities)
    options, rates = [], []
    for option in base.abilities:
        master = abilities[option.photoAbilityId]
        if master["abilityType"] == SKILL:
            free = last_level(skills[master["skillId"]]) - option.effectValue
            growth = max(0, min(free, _skill_levels(master, material, abilities, quality)))
        else:
            rates.append(_rate(base, option, master, material, abilities, stages))
            growth = max(0, option.effectValue) * rates[-1] // 1000
        options.append(Option(option.photoAbilityId, option.effectValue, growth))
    difficulty = max(EASIEST, min(HARDEST, (quality * DIFFICULTY_PERMIL + 500) // 1000))
    # Only a photo that has nothing but skills has no rate of its own.
    permil = sum(rates) // len(rates) if rates else SHOWN_GROWTH
    return Outline(difficulty, min(stages, len(lives[attribute])), manuals, attribute, permil, tuple(options))


def display_limit(option: Option, abilities: dict, skills: dict) -> int:
    """The end of an option's gauge, the most that any material could bring. The client divides by it (0x54205d8)."""
    master = abilities[option.id]
    if master["abilityType"] == SKILL:
        most = last_level(skills[master["skillId"]])
    else:
        most = option.start * (1000 + max(GROWTH.values()) + SAME_KIND + SAME_OPTION + FOR_EACH_GRADE * LAST_GRADE) // 1000
    return max(1, most, option.start + option.growth)


def choose(base_id: str, material_id: str, plan: Outline, lives: dict[int, list[Stage]],
           cleared: tuple[Stage, ...] = ()) -> list[str]:
    """The quests of the stages, from the easiest to the hardest. ``cleared`` stay as the first ones."""
    pool, taken, found = lives[plan.attribute], {stage.quest for stage in cleared}, []
    least = max((stage.difficulty for stage in cleared), default=0)
    for number in range(len(cleared), plan.stages):
        rise = (1000 - FIRST_STAGE_PERMIL) * number // max(1, plan.stages - 1)
        wanted = max(least, plan.difficulty * (FIRST_STAGE_PERMIL + rise) // 1000)
        near = sorted((stage for stage in pool if stage.quest not in taken),
                      key=lambda stage: (abs(stage.difficulty - wanted), stage))[:CHOICES]
        found.append(near[_draw(base_id, material_id, number) % len(near)])
        taken.add(found[-1].quest)
    return [stage.quest for stage in (*cleared, *sorted(found))]


def _draw(*parts) -> int:
    """The same number for the same two photos, on every device and Python version."""
    return int.from_bytes(hashlib.sha256("\n".join(map(str, parts)).encode("utf-8")).digest()[:4], "big")


def _attribute(base, abilities) -> int:
    """The attribute that its flat options favour most, else its rising ones, else any."""
    flat, rising = dict.fromkeys((VOCAL, DANCE, VISUAL), 0), dict.fromkeys((VOCAL, DANCE, VISUAL), 0)
    for option in base.abilities:
        kind = abilities[option.photoAbilityId]["abilityType"]
        if 1 <= kind <= 6:
            (flat if kind % 2 else rising)[(kind + 1) // 2] += option.effectValue
    best = max(flat, key=lambda name: (flat[name], rising[name]))
    if flat[best] or rising[best]:
        return best
    return (DANCE, VOCAL, VISUAL)[_draw(base.photoId, "attribute") % 3]


def _kind(master):
    return master["abilityType"], master.get("statusEffectType"), master.get("skillId")


def _rate(base, option, master, material, abilities, stages) -> int:
    """Growth of one ordinary option in thousandths, with the option of the material that helps most."""
    helps = [SAME_KIND + SAME_OPTION * (other.photoAbilityId == option.photoAbilityId)
             + FOR_EACH_GRADE * max(0, min(LAST_GRADE, other.grade)) for other in material.abilities
             if _kind(abilities[other.photoAbilityId]) == _kind(master)]
    rate = GROWTH[stages] + max(helps, default=0)
    return rate * FOUR_STARS_PERMIL // 1000 if base.rarity <= FOUR_STARS else rate


def _skill_levels(master, material, abilities, quality) -> int:
    skills = {row["skillId"] for row in (abilities[other.photoAbilityId] for other in material.abilities)
              if row["abilityType"] == SKILL}
    if master["skillId"] not in skills:
        return int(bool(skills))
    return 1 + sum(quality >= least for least in SKILL_QUALITIES)


def check_rules():
    """Refuse local rules that contradict each other, for example a shown growth that the material screen would hide."""
    least = min(GROWTH.values()) * min(1000, FOUR_STARS_PERMIL) // 1000
    if (least < SHOWN_GROWTH or AREAS[-1][:2] != (0, 0) or any(row[2] not in GROWTH or row[3] < 1 for row in AREAS)
            or [row[:1] for row in AREAS] != sorted((row[:1] for row in AREAS), reverse=True)
            or GRADES[0][0] != GRADES[1][0] + PLUS_STEP or CHOICES < 1 or not 0 < EASIEST <= HARDEST):
        raise ValueError("The rules of image training do not fit together")


check_rules()
