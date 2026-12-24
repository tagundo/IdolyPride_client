"""Prepare a saved unit and one quest for the native engine (item 2).

A performing stat is ``floor(base * (1000 + permil) / 1000) + flat``. The client
adds up the same sources in DeckCard.UpdateParameter (0x51f08b0): accessories,
photos, the live abilities of every owned card, the company bonus and the staff.
The rule reproduced all 90 stats of three official lives; no trained staff,
accessory boost or company bonus appears in them. A ``Lent`` unit of the manager
training knows only accessories and photos.
"""
from __future__ import annotations

import base64
from collections import Counter
from dataclasses import dataclass, field

from google.protobuf import message_factory

from .live_assets import project_live_assets, project_saved_deck_assets
from .live_input import _LATEST_MASTER_VERSION, SCHEMA_SHA256, _chart, _identity, _master_message, _number
from .public_cohort_support import require_master_cohort
from .rpc import RpcCode, RpcFailure

# ParameterType 1 to 6. Live ability types 1 to 23 have the numbers of the photo
# ability types that the engine reads: 2p-1 adds to parameter p, 2p multiplies it,
# and 17 to 23 change a score instead of a stat. Both use 13 for a passive skill.
_PARAMETERS = ("dance", "vocal", "visual", "stamina", "mental", "technique")
_STAT_BONUSES, _PASSIVE_SKILL, _SCORE_BONUSES = range(1, 13), 13, range(17, 24)
_ACCESSORY_BOOST = 25  # A live ability.
_STATUS_MODIFIERS, _COOLDOWN_CUTS = range(27, 31), range(31, 34)  # Photo abilities.
_SUPPORTED_ABILITIES = frozenset((*_STAT_BONUSES, *_SCORE_BONUSES, _ACCESSORY_BOOST))
_PHOTO_BONUSES = frozenset((*_STAT_BONUSES, *_SCORE_BONUSES, *_COOLDOWN_CUTS))
_DANCE, _VOCAL, _VISUAL = 1, 2, 3  # AttributeType, in the order of ParameterType and unlike the client's lists.
_CARD_SKILL, _PHOTO_SKILL, _QUEST_SKILL = 1, 2, 4  # SkillPossessionType, and below the first index of each.
_PHOTO_SKILL_INDEX, _QUEST_SKILL_INDEX = 1001, 3001
_SCORE_LIVE, _BATTLE_LIVE = 1, 2  # LiveType
_CENTER, _NEIGHBOR = 3, 4  # PhotoAbilityTargetType, the only two in the master.
_NEIGHBORS = {1: (2, 3), 2: (1, 4), 3: (1, 5), 4: (2,), 5: (3,)}  # Lanes stand as 4 2 1 3 5 (0x46a55a8).
_CONVERSION = "ef-status_effect_change-"


def _fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local live input: " + detail)


def _usable_photos(position, owned):
    """The photos that count: a card that lost levels keeps more than it has slots for (0x51f57ec)."""
    card = owned.get(position.cardId)
    return position.photoIds[:None if card is None else max(0, card.photoEquipableCount)]


def _what_counts(snapshot, number, catalog):
    """The snapshot, or a copy whose unit holds only the photos that count and hairs that exist.

    Most units of a captured official account name a hair that no master holds. The
    client then shows the usual one of the idol (0x51f2bd4), as the official replies do.
    """
    owned, hairs = {row.cardId: row for row in snapshot.cards}, catalog.ids("Hair", required=True)
    if all(len(_usable_photos(row, owned)) == len(row.photoIds) and (not row.hairId or row.hairId in hairs)
           for row in snapshot.deckPositions if row.number == number):
        return snapshot
    trial = type(snapshot)()
    trial.CopyFrom(snapshot)
    for row in trial.deckPositions:
        if row.number == number:
            del row.photoIds[len(_usable_photos(row, owned)):]
            if row.hairId not in hairs:
                row.hairId = ""
    return trial


def deck_assets(schema, snapshot, request, catalog):
    """Quest.ListAsset for one unit and a quest of the masters, with a different idol in every lane."""
    return _looks(snapshot, request.deckNumber, catalog,
                  lambda trial: project_live_assets(schema, trial, request, catalog))


def unit_assets(schema, snapshot, number, catalog):
    """The same looks without a quest, for a battle or a stage that no master holds."""
    return _looks(snapshot, number, catalog, lambda trial: project_saved_deck_assets(schema, trial, number, catalog))


def _looks(snapshot, number, catalog, project):
    """What ``project`` shows of a unit, without two cards of one idol.

    Officially a second card of the same idol shows another owned idol. How that
    idol is chosen is not known. Local policy: the first idol in identity order
    that has a card and no place in the unit, dressed as outside a unit.
    """
    snapshot = _what_counts(snapshot, number, catalog)
    result = project(snapshot)
    shown = [row.characterId for row in result.characterAssets]
    repeated = [index for index, owner in enumerate(shown) if owner in shown[:index]]
    if not repeated:
        return result
    masters, spares = catalog.ids("Card", required=True), {}
    for card in sorted(snapshot.cards, key=lambda row: row.cardId):
        owner = masters.get(card.cardId, {}).get("characterId")
        if owner and owner not in shown:
            spares.setdefault(owner, card.cardId)
    if len(spares) < len(repeated):
        _fail("the unit repeats an idol and no other owned idol can take the place")
    trial = type(snapshot)()
    trial.CopyFrom(snapshot)
    positions = sorted((row for row in trial.deckPositions if row.number == number), key=lambda row: row.position)
    for index, owner in zip(repeated, sorted(spares)):
        for name in ("costumeId", "hairId", "photoIds", "part1AccessoryId", "part2AccessoryId"):
            positions[index].ClearField(name)
        positions[index].cardId = spares[owner]
    return project(trial)


@dataclass(frozen=True)
class Unit:
    """Engine input, the owned cards in lane order, the idols on stage and the technique to show for each."""

    prepared: dict
    cards: tuple
    shown: tuple[str, ...]
    technique: tuple[int, ...]


@dataclass(frozen=True)
class Opponent:
    """The other side of a battle: an api.LiveUserInfo with lanes 6 to 10, and the facts of ``_performer`` for each."""

    user: object
    cards: tuple[dict, ...]


@dataclass(frozen=True)
class Lent:
    """What a unit that the masters lend has beside the cards, photos and idols of its snapshot.

    ``looks`` are api.LiveCharacterAssetInfo rows in lane order. ``additions`` maps
    a lane to what its stats gain. ``skill_levels`` are the only learned levels of
    the skills 1 to 3, and 0 is not learned. Without ``natural_criticals`` the
    engine gets the technique 0, on which nothing but the critical rate depends;
    the result then needs ``Unit.technique`` again.
    """

    looks: tuple
    additions: dict[int, Counter]
    skill_levels: tuple[int, ...]
    natural_criticals: bool = True


def _account_bonuses(context, snapshot):
    """Bonuses that every performing card receives: owned live abilities and staff."""
    bonuses = Counter()
    for card in snapshot.cards:
        if not card.liveAbilityId:
            continue
        # The level in effect: it can be below the trained one.
        effective = context.cards.project(card, snapshot.user.cardSupportLevel)
        if not effective["liveAbilityId"]:
            continue
        master = context.catalog.ids("LiveAbility", required=True)[effective["liveAbilityId"]]
        level = next(row for row in master["levels"] if row["level"] == effective["liveAbilityLevel"])
        if level["type"] not in _SUPPORTED_ABILITIES or level.get("moodType"):
            _fail("an owned live ability is not supported", RpcCode.UNIMPLEMENTED)
        bonuses[level["type"]] += level["value"]
    if snapshot.staffs:
        advantages = {(row["parameterType"], row["level"]): row["advantage"]
                      for row in context.catalog.rows("StaffLevel", required=True)}
        for staff in snapshot.staffs:
            if (staff.parameterType, staff.level) not in advantages:
                _fail("an owned staff level is not in the master")
            bonuses[2 * staff.parameterType - 1] += advantages[staff.parameterType, staff.level]
    return bonuses


def _accessory_bonuses(catalog, position, owner, group, boost):
    bonuses = Counter()
    for category, identity in enumerate((position.part1AccessoryId, position.part2AccessoryId), 1):
        if not identity:
            continue
        master = catalog.ids("Accessory", required=True)[identity]
        if (master["categoryType"] != category or master.get("characterId") not in (None, "", owner)
                or master.get("characterGroupId") not in (None, "", group)):
            _fail("an accessory does not fit its place or idol")
        for name in ("param1", "param2"):
            parameter = master.get(name + "Type")
            if parameter:
                bonuses[2 * parameter - 1] += master[name + "Value"] * (1000 + boost) // 1000
                bonuses[2 * parameter] += master[name + "Permil"] * (1000 + boost) // 1000
    return bonuses


@dataclass
class _PhotoEffects:
    """What the photos of a unit bring to one lane."""

    bonuses: Counter = field(default_factory=Counter)
    skills: list = field(default_factory=list)
    modifiers: Counter = field(default_factory=Counter)


def _photo_effects(context, snapshot, positions, live_type):
    """Photo abilities by the lane that they reach.

    Follows DeckCard.SetPhotosParameterBonuses (0x51f56c0). The stored value of an
    ability counts, not its formula (0x47b26e8). The card that wears the photo must
    meet its conditions (0x51e9a20), and the target may be other lanes (0x52044f0).
    """
    result = {row.position: _PhotoEffects() for row in positions}
    if not any(row.photoIds for row in positions):
        return result
    catalog, owned = context.catalog, {row.cardId: row for row in snapshot.cards}
    photos, masters = {row.photoId: row for row in snapshot.photos}, catalog.ids("PhotoAbility", required=True)
    for position in positions:
        card_type = context.cards.master(position.cardId)["type"]
        for ability in (row for identity in _usable_photos(position, owned) for row in photos[identity].abilities):
            if not ability.isAvailable or not ability.effectValue:
                continue
            master = masters.get(ability.photoAbilityId)
            if master is None or ability.effectValue < 0:
                _fail("a photo ability in the unit is unknown or invalid")
            if (master.get("conditionCardType") not in (None, 0, card_type)
                    or master.get("conditionLiveType") not in (None, 0, live_type)):
                continue
            for lane in _photo_lanes(catalog, master, position.position):
                kind, status = master["abilityType"], master.get("statusEffectType")
                if kind in _PHOTO_BONUSES:
                    result[lane].bonuses[kind] += ability.effectValue
                elif kind == _PASSIVE_SKILL and master.get("skillId"):
                    result[lane].skills.append((master["skillId"], ability.effectValue))
                elif kind in _STATUS_MODIFIERS and status:
                    result[lane].modifiers[kind, status] += ability.effectValue
                else:
                    _unsupported_photo()
    return result


def _unsupported_photo():
    _fail("a photo ability in the unit is not supported", RpcCode.UNIMPLEMENTED)


def _photo_lanes(catalog, master, lane):
    target = master.get("abilityTargetId")
    kind = catalog.ids("PhotoAbilityTarget", required=True).get(target, {}).get("type") if target else None
    if master.get("moodType") or target and kind not in (_CENTER, _NEIGHBOR):
        _unsupported_photo()
    return (lane,) if not target else (1,) if kind == _CENTER else _NEIGHBORS[lane]


def _quest_skills(catalog, quest):
    """The live bonus of a quest: passive skills of the stage itself.

    Local policy: in a battle both sides have it. The client can show one for the
    other side (0x489ea44), but no public battle tells whether it has one.
    """
    group = quest.get("liveBonusGroupId")
    if not group:
        return []
    rows = [row for row in catalog.rows("LiveBonusGroup", required=True) if row["groupId"] == group]
    bonuses, abilities = catalog.ids("LiveBonus", required=True), catalog.ids("LiveAbility", required=True)
    skills = []
    for identity in rows[0]["liveBonusIds"] if len(rows) == 1 else ():
        bonus = bonuses.get(identity, {})
        level = next((row for row in abilities.get(bonus.get("liveAbilityId"), {}).get("levels", ())
                      if row["level"] == bonus["liveAbilityLevel"]), {})
        if level.get("type") != _PASSIVE_SKILL or level.get("moodType") or not level.get("skillId"):
            _fail("the live bonus of this quest is not supported", RpcCode.UNIMPLEMENTED)
        skills.append({"index": _QUEST_SKILL_INDEX + len(skills), "skillId": level["skillId"],
                       "skillLevel": level["value"], "possessionType": _QUEST_SKILL,
                       "liveAbilityId": bonus["liveAbilityId"], "liveAbilityLevel": bonus["liveAbilityLevel"]})
    if not skills:
        _fail("the live bonus of this quest is not in the master")
    return skills


def _add_advantage(catalog, quest, metadata):
    """Raise the scores of the idols that a stage favours, for example those of one group in an EX tower.

    Local policy: in a battle this counts for both sides, like the live bonus.
    """
    identity = quest.get("QuestCharacterAdvantageId")
    if not identity:
        return
    row = catalog.ids("QuestCharacterAdvantage", required=True).get(identity)
    if row is None:
        _fail("the favoured idols of this quest are not in the master")
    permil, idols = _number(row["advantagePermil"], "idol advantage", positive=True), set(row["characterIds"])
    for facts in metadata:
        if facts["character_id"] in idols:
            facts["character_advantage_permil"] = permil


def performing_stats(values, bonuses):
    """Stats on stage, from the values of ``CardProjector.project``."""
    return {name: values[name] * (1000 + bonuses[2 * number]) // 1000 + bonuses[2 * number - 1]
            for number, name in enumerate(_PARAMETERS, 1)}


def _attribute(master):
    """AttributeType of the main stat, by which skills aim at vocal, dance or visual idols.

    Follows Card.GetMainParameterType (0x4df0f40) and its ToAttributeType
    (0x503df10): vocal must beat both others, and dance must beat visual.
    """
    vocal, dance, visual = (_number(master.get(name + "RatioPermil"), name + " ratio")
                            for name in ("vocal", "dance", "visual"))
    return _VOCAL if vocal > max(dance, visual) else _DANCE if dance > visual else _VISUAL


def _learned_effects(catalog, learned):
    """Every efficacy that the learned skill levels use, with checked references."""
    skills = catalog.ids("Skill", required=True)
    efficacies = catalog.ids("SkillEfficacy", required=True)
    triggers, targets = catalog.ids("SkillTrigger", required=True), catalog.ids("SkillTarget", required=True)
    effects = set()
    for identity, number in learned:
        level = next((row for row in skills[identity]["levels"] if row.get("level") == number), None)
        details = level.get("skillDetails") if level is not None else None
        if not details:
            _fail("a learned skill level has no effects")
        for trigger in (level.get("triggerId"), *(row.get("triggerId") for row in details)):
            if trigger and trigger not in triggers:
                _fail("a learned skill has a missing trigger")
        for row in details:
            effect = row.get("efficacyId")
            target = efficacies[effect].get("skillTargetId") if effect in efficacies else None
            if effect not in efficacies or target and target not in targets:
                _fail("a learned skill has a missing effect or target")
            effects.add(effect)
            if effect.startswith(_CONVERSION):
                # A status change has no limit of its own; the engine reads it
                # from any effect that grants the resulting status.
                status = "ef-" + effect.rsplit("-", 1)[1] + "-"
                effects.add(next((name for name in efficacies if name.startswith(status)), effect))
    return effects


def _breakpoints(rows, name):
    values = [_number(row.get(name), name) for row in rows]
    if not values or len(set(values)) != len(values):
        _fail("numeric live master breakpoints are missing or ambiguous")
    return rows


def _lend(values, master, additions, skill_levels):
    """Card values of a lent unit. Its additions count before accessories and photos (0x548f95c, 0x548de1c)."""
    values = {**values, **{name: values[name] + additions[name] for name in _PARAMETERS}}
    for slot, level in enumerate(skill_levels, 1):
        values["skillId" + str(slot)] = master.get("skillId" + str(slot), "") if level else ""
        values["skillLevel" + str(slot)] = level
    return values


def _performer(context, snapshot, owned, position, look, account, photos, lent):
    """One card on stage as LiveDeckCard fields, and the scoring facts beside them."""
    catalog, assist = context.catalog, snapshot.user.cardSupportLevel
    card = type(owned)()
    card.CopyFrom(owned)
    context.cards.normalize_starter(card)
    if context.cards.differences(card, assist):
        _fail("the stored values of a card in the unit do not match its growth")
    values, master = context.cards.project(card, assist), context.cards.master(card.cardId)
    if lent is not None:
        values = _lend(values, master, lent.additions[position.position], lent.skill_levels)
    # Scores and audience follow the card's own idol, also when another one shows.
    owner = master["characterId"]
    character = next(row for row in snapshot.characters if row.characterId == owner)
    group = _identity(catalog.ids("Character", required=True)[owner].get("characterGroupId"), "scoring group")
    bonuses = account + photos.bonuses + _accessory_bonuses(catalog, position, owner, group, account[_ACCESSORY_BOOST])
    for row in character.companyBonusParameterInfos:
        bonuses[2 * row.bonusParameterType] += row.bonusParameterUpPermil
    learned = {slot: (values["skillId" + str(slot)], values["skillLevel" + str(slot)])
               for slot in range(1, 5) if values["skillId" + str(slot)]}
    fields = {
        "index": position.position, "cardId": card.cardId, "level": values["level"], "rarity": values["rarity"],
        "evolutionLevel": values["evolutionLevel"], "displayCharacterId": look.characterId,
        "displayCostumeId": look.costumeId, "displayHairId": look.hairId, **performing_stats(values, bonuses),
        **{"skillLevel" + str(slot): level for slot, (_skill, level) in learned.items()},
        "skills": [{"index": slot, "skillId": identity, "skillLevel": level, "possessionType": _CARD_SKILL}
                   for slot, (identity, level) in learned.items()]
        + [{"index": index, "skillId": identity, "skillLevel": level, "possessionType": _PHOTO_SKILL}
           for index, (identity, level) in enumerate(photos.skills, _PHOTO_SKILL_INDEX)]}
    facts = {
        "index": position.position, "character_id": owner, "group_id": group,
        "type": _number(master.get("type"), "card type", positive=True), "attribute": _attribute(master),
        "light_fans": character.lightFanAmount, "middle_fans": character.middleFanAmount,
        "heavy_fans": character.heavyFanAmount}
    scores = {str(kind): bonuses[kind] for kind in (*_SCORE_BONUSES, *_COOLDOWN_CUTS) if bonuses[kind]}
    if scores:
        facts["bonuses"] = scores
    if photos.modifiers:
        facts["modifiers"] = [{"type": kind, "status": status, "amount": amount}
                              for (kind, status), amount in sorted(photos.modifiers.items())]
    return fields, facts


def _input_version(metadata):
    """The lowest version that states these facts, so that an older library still accepts simple units."""
    if any("modifiers" in row or any(str(kind) in row.get("bonuses", ()) for kind in _COOLDOWN_CUTS) for row in metadata):
        return 3
    return 2 if any("bonuses" in row for row in metadata) else 1


def prepare(context, snapshot, live, deck_number, seed, opponent: Opponent | None = None, *,
            lent: Lent | None = None) -> Unit:
    """Build the engine input from the open transaction; changes nothing.

    The live bonus and the favoured idols of the quest are added here, for the
    opponent as well. ``live`` needs only ``id``, ``quest`` and
    ``reference_chart_id``, and its quest may be a row that no master holds.
    With ``lent`` the snapshot is one that holds only the lent unit; no ability
    of its cards then helps the unit.
    """
    schema, catalog = context.schema, context.catalog
    if schema.fingerprint != SCHEMA_SHA256 or catalog.version() != _LATEST_MASTER_VERSION:
        _fail("the 6.1.1 schema and the current server data are required")
    try:
        require_master_cohort(context.master_dir, "main_live")
    except (OSError, ValueError):
        _fail("the server data is unapproved or changed")
    positions = sorted((row for row in snapshot.deckPositions if row.number == deck_number),
                       key=lambda row: row.position)
    looks = unit_assets(schema, snapshot, deck_number, catalog).characterAssets if lent is None else lent.looks
    owned = {row.cardId: row for row in snapshot.cards}
    account = _account_bonuses(context, snapshot) if lent is None else Counter()
    photos = _photo_effects(context, snapshot, positions, _SCORE_LIVE if opponent is None else _BATTLE_LIVE)
    unit = [_performer(context, snapshot, owned[position.cardId], position, look, account, photos[position.position], lent)
            for position, look in zip(positions, looks)]
    technique = tuple(fields["technique"] for fields, _facts in unit)
    if lent is not None and not lent.natural_criticals:
        for fields, _facts in unit:
            fields["technique"] = 0
    user = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("api.LiveUserInfo"))(
        index=1, userId=snapshot.userPublic.publicUserId, name=snapshot.user.name, emblemId=snapshot.user.emblemId,
        userDeck={"deckName": next(row.name for row in snapshot.decks if row.number == deck_number),
                  "cards": [fields for fields, _facts in unit]})
    users, metadata = [user], [facts for _fields, facts in unit]
    if opponent is not None:
        users.append(type(user)())
        users[1].CopyFrom(opponent.user)
        metadata.extend(dict(row) for row in opponent.cards)
    _add_advantage(catalog, live.quest, metadata)
    for skill in _quest_skills(catalog, live.quest):
        for row in users:
            row.userDeck.bonusSkills.add(**skill)
    learned = {(skill.skillId, skill.skillLevel) for row in users
               for skill in (*row.userDeck.bonusSkills, *(skill for card in row.userDeck.cards for skill in card.skills))}
    return Unit({"input_version": _input_version(metadata), "seed": seed, "music_id": live.quest["musicId"],
                 "proto": _tables(schema, catalog, live, users, learned), "cards": metadata,
                 "schema_sha256": schema.fingerprint, "master_version": catalog.version()},
                tuple(owned[row.cardId] for row in positions), tuple(row.characterId for row in looks), technique)


def _tables(schema, catalog, live, users, learned):
    """Serialize only the master rows that this live reads."""
    quest = live.quest
    music = catalog.ids("Music", required=True).get(quest["musicId"])
    pressure = catalog.ids("QuestPressure", required=True).get(quest["questPressureId"])
    if music is None or pressure is None or quest["stageId"] not in catalog.ids("Stage", required=True):
        _fail("quest music, stage or pressure is missing")
    skills = catalog.ids("Skill", required=True)
    efficacies = catalog.ids("SkillEfficacy", required=True)
    selected = {
        "Quest": [quest], "Setting": [catalog.setting()],
        "Chart": _chart(catalog, quest["musicChartPatternId"]),
        "ReferenceChart": _chart(catalog, live.reference_chart_id), "QuestPressure": [pressure],
        "QuestAudienceAdvantage": _breakpoints([
            row for row in catalog.rows("QuestAudienceAdvantage", required=True)
            if row["id"] == quest["QuestAudienceAdvantageId"]], "audienceAmount"),
        "ComboAdvantage": _breakpoints([
            row for row in catalog.rows("ComboAdvantage", required=True)
            if row["id"] == music["comboAdvantageId"]], "comboCount"),
        "QuestStaminaConsumption": _breakpoints(
            catalog.rows("QuestStaminaConsumption", required=True), "remainStaminaRatioPercent"),
        "Skill": [skills[identity] for identity in sorted({identity for identity, _level in learned})],
        "SkillEfficacy": [efficacies[identity] for identity in sorted(_learned_effects(catalog, learned))],
        "SkillTrigger": catalog.rows("SkillTrigger", required=True),
        "SkillTarget": catalog.rows("SkillTarget", required=True)}
    messages = {name: [_master_message(schema, "MusicChartPattern" if name.endswith("Chart") else name, row)
                       for row in rows] for name, rows in selected.items()}
    messages["UserInfo"] = users
    return {name: [base64.b64encode(row.SerializeToString(deterministic=True)).decode("ascii") for row in rows]
            for name, rows in messages.items()}
