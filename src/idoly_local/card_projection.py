"""The only formula for derived UserCard fields, shared by every feature.

Protocol fields numbered below 100 are stored facts; the rest follow from them,
the master tables and the account's assist level. 6.1.1 CalcCardParameter
(0x46a4b7c) floors once before and once after the rarity bonus. The projection
reproduced every derived field of 46 official cards (3 to 7 stars, level 1 to
42, two assisted); higher levels and trained skills follow the client formula.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

from .rpc import RpcCode, RpcFailure

_PARAMETERS = ("vocal", "dance", "visual", "stamina")
_SKILL, _LIVE, _ACTIVITY, _STORY, _PHOTO = 1, 2, 3, 4, 7
_ASSIST_RANK = 5
_UNREAD = 1
_TRAINED = tuple("skillLevel" + str(slot) for slot in (1, 2, 3, 4)) + ("liveAbilityLevel", "activityAbilityLevel")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Card projection: " + reason)


def _number(value, label):
    if type(value) not in (int, str):
        _fail("invalid " + label)
    try:
        result = int(value)
    except ValueError:
        _fail("invalid " + label)
    if not 0 <= result < 1 << 63 or isinstance(value, str) and str(result) != value:
        _fail("invalid " + label)
    return result


def _reached(steps, total):
    """Highest step whose threshold is covered; ``steps`` maps step to threshold."""
    eligible = [step for step, threshold in steps.items() if threshold <= total]
    if not eligible:
        _fail("experience is below the first threshold")
    return max(eligible)


class CardProjector:
    """Pure reads over a shared catalog; only ``apply`` changes a given card."""

    def __init__(self, catalog):
        self.catalog = catalog

    def _steps(self, table, step, threshold):
        result = {}
        for row in self.catalog.rows(table, required=True):
            number = _number(row.get(step), table + " step")
            if number in result:
                _fail("duplicate " + table + " step")
            result[number] = _number(row.get(threshold), table + " threshold")
        ordered = [result[number] for number in sorted(result)]
        if any(low >= high for low, high in zip(ordered, ordered[1:])):
            _fail("unordered " + table + " thresholds")
        return result

    def _grouped(self, table, group):
        result = {}
        for row in self.catalog.rows(table, required=True):
            result.setdefault(row.get(group), []).append(row)
        return result

    @cached_property
    def levels(self) -> dict[int, int]:
        """Card level to required total EXP."""
        return self._steps("CardLevel", "level", "requiredExp")

    @cached_property
    def rarities(self) -> dict[int, int]:
        """Rarity to required total rarity EXP."""
        return self._steps("CardRarity", "rarity", "requiredExp")

    @cached_property
    def ranks(self) -> dict[int, int]:
        """Potential rank to required total rank EXP; rank zero exists."""
        return self._steps("CardRank", "rank", "requiredExp")

    @cached_property
    def _rarity_rows(self):
        return {row["rarity"]: row for row in self.catalog.rows("CardRarity", required=True)}

    @cached_property
    def _rank_rows(self):
        return {row["rank"]: row for row in self.catalog.rows("CardRank", required=True)}

    @cached_property
    def _parameters(self):
        return {(row.get("id"), row.get("level")): row for row in self.catalog.rows("CardParameter", required=True)}

    @cached_property
    def _releases(self):
        return self._grouped("CardLevelRelease", "id")

    @cached_property
    def _evolution_releases(self):
        return self._grouped("CardEvolutionLevelRelease", "groupId")

    @cached_property
    def _evolution_levels(self):
        return self._grouped("CardEvolutionLevel", "groupId")

    def evolution_after(self, master: dict, total: int, copies: int) -> int:
        """Evolution EXP after ``copies`` more of a card; the last level's threshold is the end."""
        steps = sorted((_number(row.get("exp"), "evolution threshold"),
                        _number(row.get("duplicateObtainExp"), "evolution EXP of a copy"))
                       for row in self._evolution_levels.get(master.get("cardEvolutionLevelGroupId"), ()))
        if not steps:
            _fail("missing card evolution levels")
        for _copy in range(copies):
            gained = [gain for threshold, gain in steps if threshold <= total]
            if total >= steps[-1][0] or not gained:
                break
            total = min(total + gained[-1], steps[-1][0])
        return total

    def master(self, card_id: str) -> dict:
        row = self.catalog.ids("Card", required=True).get(card_id)
        if row is None:
            _fail("unknown card")
        return row

    def base_level(self, card) -> int:
        return _reached(self.levels, card.totalExp)

    def level_cap(self, card, manager_level: int) -> int:
        """Lowest of the manager cap and the card's rarity cap plus rank bonus."""
        managers = [row for row in self.catalog.rows("ManagerLevel", required=True)
                    if row.get("level") == manager_level]
        if len(managers) != 1:
            _fail("unknown manager level")
        rarity = self._rarity_rows[_reached(self.rarities, card.rarityTotalExp)]
        rank = self._rank_rows[_reached(self.ranks, card.rankTotalExp)]
        return min(_number(managers[0].get("maxCardLevel"), "manager card cap"),
                   _number(rarity.get("levelLimit"), "rarity card cap")
                   + _number(rank.get("levelLimitUpAmount"), "rank card cap"))

    def assist_level(self, cards) -> int:
        """Fifth highest base level, at most the original limit, at least one."""
        levels = sorted((self.base_level(card) for card in cards), reverse=True)
        limit = _number(self.catalog.setting().get("cardSupportLevelLimit"), "assist limit")
        return min(levels[_ASSIST_RANK - 1], limit) if len(levels) >= _ASSIST_RANK else 1

    def stories(self, card) -> list[str]:
        """Card stories opened by the base level; empty for a card without stories."""
        master = self.master(card.cardId)
        numbers = sorted(number for kind, number in self._targets(master, self.base_level(card)) if kind == _STORY)
        stories = [row.get("storyId") for row in master.get("stories", ())]
        return [stories[number - 1] for number in numbers if 0 < number <= len(stories) and stories[number - 1]]

    def _targets(self, master, level):
        found = []
        for row in self._releases.get(master.get("cardLevelReleaseId"), ()):
            if _number(row.get("level"), "release level") <= level:
                found.extend((target.get("type"), target.get("number")) for target in row.get("targets", ()))
        if not found:
            _fail("missing card releases")
        return found

    def _trained(self, table, identity, stored, level):
        row = self.catalog.ids(table, required=True).get(identity)
        if row is None:
            _fail("unknown " + table)
        # Assistance can raise a card past a requirement its base level misses,
        # so a trained level only counts where that side meets it.
        return max([1] + [_number(entry.get("level"), "trained level") for entry in row.get("levels", ())
                          if entry["level"] <= stored
                          and _number(entry.get("requiredCardLevel"), "required card level") <= level])

    def _side(self, card, master, level, rarity, evolution):
        parameter = self._parameters.get((master.get("cardParameterId"), level))
        if parameter is None:
            _fail("missing card parameters")
        bonus = _number(self._rarity_rows[rarity].get("parameterBonusPermil"), "rarity bonus")
        side = {}
        for name in _PARAMETERS:
            value = _number(parameter.get("staminaValue" if name == "stamina" else "value"), "base parameter")
            ratio = _number(master.get(name + "RatioPermil"), "parameter ratio")
            side[name] = value * ratio // 1000 * bonus // 1000
        targets = self._targets(master, level)
        side["photoEquipableCount"] = sum(number for kind, number in targets if kind == _PHOTO)
        learned = {target for target in targets if target[0] != _PHOTO}
        group = master.get("cardEvolutionLevelReleaseGroupId", "")
        for row in self._evolution_releases.get(group, ()) if group else ():
            if row["level"] <= evolution:
                learned.update((target["type"], target["number"]) for target in row["targets"])
        slots = [("skillId" + str(slot), "skillLevel" + str(slot), (_SKILL, slot), "Skill") for slot in (1, 2, 3, 4)]
        slots += [("liveAbilityId", "liveAbilityLevel", (_LIVE, 1), "LiveAbility"),
                  ("activityAbilityId", "activityAbilityLevel", (_ACTIVITY, 1), "ActivityAbility")]
        for id_field, level_field, target, table in slots:
            identity = master.get(id_field, "") if target in learned else ""
            side[id_field] = identity
            side[level_field] = self._trained(table, identity, getattr(card, level_field), level) if identity else 1
        return side

    def _progress(self, card, master):
        group = master.get("cardEvolutionLevelGroupId", "")
        evolution = {row["level"]: _number(row["exp"], "evolution threshold")
                     for row in self._evolution_levels.get(group, ())} if group else {0: 0}
        return {"baseLevel": self.base_level(card), "rarity": _reached(self.rarities, card.rarityTotalExp),
                "rank": _reached(self.ranks, card.rankTotalExp),
                "evolutionLevel": _reached(evolution, card.evolutionLevelTotalExp)}

    def verify(self, card) -> None:
        """Refuse a card whose stored EXP does not explain its level or stars.

        ``apply`` follows the EXP, so it would silently lower such a card.
        """
        for name, value in self._progress(card, self.master(card.cardId)).items():
            if getattr(card, name) != value:
                _fail("the stored experience and " + name + " disagree")

    def project(self, card, assist_level: int) -> dict[str, int | str]:
        """Every derived field, plus the trained levels that count at this level.

        The trained level fields themselves are stored. ``project`` reports the
        level in effect, which is lower than the stored one only when an
        assisted card lost the level that a skill requires.
        """
        master = self.master(card.cardId)
        progress = self._progress(card, master)
        base, rarity, evolution = progress["baseLevel"], progress["rarity"], progress["evolutionLevel"]
        level = max(base, assist_level) if card.supported else base
        setting = self.catalog.setting()
        result = {"level": level, **progress,
                  "mental": _number(setting.get("cardDefaultMental"), "default mental"),
                  "technique": _number(setting.get("cardDefaultTechnique"), "default technique")}
        result.update(self._side(card, master, level, rarity, evolution))
        for name, value in self._side(card, master, base, rarity, evolution).items():
            result["base" + name[0].upper() + name[1:]] = value
        return result

    def differences(self, card, assist_level: int) -> dict[str, tuple]:
        """Derived fields that disagree, as {field: (expected, saved)}.

        The trained levels are stored facts, and one can be above the level in
        effect; read that level from ``project``. Local starters store level
        zero for a skill that is not learned yet; the official server stores
        one. Both mean the same to the client.
        """
        expected = self.project(card, assist_level)
        result = {}
        for name, value in expected.items():
            if name in _TRAINED:
                continue
            saved = getattr(card, name)
            unlearned = (value, saved) == (1, 0) and expected.get(name.replace("Level", "Id")) == ""
            if saved != value and not unlearned:
                result[name] = (value, saved)
        return result

    def apply(self, card, assist_level: int) -> bool:
        """Rewrite the derived fields from the stored ones; True when one changed."""
        before = card.SerializeToString()
        for name, value in self.project(card, assist_level).items():
            if name not in _TRAINED:
                setattr(card, name, value)
        for name in _TRAINED:
            if getattr(card, name) == 0:
                setattr(card, name, 1)
        return card.SerializeToString() != before

    def normalize_starter(self, card) -> bool:
        """Restore the rarity EXP that old local starters never stored.

        The card itself shows the omission: every captured official card stores
        at least the threshold of its initial rarity. The starter version cannot
        tell, because a saved starter may come back as an import, version zero.
        """
        initial = self.master(card.cardId).get("initialRarity")
        if card.rarityTotalExp or card.rarity != initial or not self.rarities.get(initial):
            return False
        card.rarityTotalExp = self.rarities[initial]
        return True


@dataclass(frozen=True)
class Growth:
    levels: int
    rarities: int


def grow_card(tx, card, *, total_exp: int | None = None, rarity_total_exp: int | None = None,
              rank_total_exp: int | None = None, evolution_total_exp: int | None = None) -> Growth:
    """Raise stored EXP and settle everything that follows from it.

    Reprojects the card, opens its stories, raises the assist level with the
    cards that use it, and sends the mission events. The caller checks cost and
    caps first. ``tx`` is the FeatureTransaction that owns ``card``. A card that
    ``verify`` refuses is not grown.
    """
    projector, user = tx.context.cards, tx.snapshot.user
    projector.normalize_starter(card)
    projector.verify(card)
    old_level, old_rarity = card.baseLevel, card.rarity
    for name, value in (("totalExp", total_exp), ("rarityTotalExp", rarity_total_exp),
                        ("rankTotalExp", rank_total_exp), ("evolutionLevelTotalExp", evolution_total_exp)):
        if value is not None:
            if type(value) is not int or value < getattr(card, name):
                _fail("experience cannot decrease")
            setattr(card, name, value)
    levels = projector.base_level(card) - old_level
    if levels:
        saved = {row.storyId: row for row in tx.snapshot.stories}
        for identity in projector.stories(card):
            story = saved.get(identity)
            if story is None:
                tx.touch(tx.snapshot.stories.add(storyId=identity, statusType=_UNREAD))
            elif story.isInvalid:
                # Story.Read refuses such a row, so it would stay locked for good.
                story.isInvalid = False
                tx.touch(story)
        assist = projector.assist_level(tx.snapshot.cards)
        if assist > max(user.cardSupportLevel, 1):
            user.cardSupportLevel = assist
            tx.touch(user)
            for other in tx.snapshot.cards:
                if other.supported and other.cardId != card.cardId:
                    normalized = projector.normalize_starter(other)
                    projector.verify(other)
                    if projector.apply(other, assist) or normalized:
                        tx.touch(other)
    projector.apply(card, user.cardSupportLevel)
    tx.touch(card)
    rarities = card.rarity - old_rarity
    if levels:
        tx.emit("card_level_up", card_id=card.cardId, levels=levels)
    if rarities:
        tx.emit("card_rarity_up", card_id=card.cardId, levels=rarities)
    return Growth(levels, rarities)
