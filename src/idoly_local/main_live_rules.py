"""Quest rules and settlement helpers for the main lives of all 125 areas (items 2 and 2.1).

The rules are read from the hash-verified master: 915 score lives and 24 battles
against an NPC unit, 46 of them with a live bonus. A quest that needs any other
rule is refused. ``access`` serves the quest lists and Quest.Start alike,
so Quest.Start accepts every quest that a list calls playable.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import gifts, live_opponents
from .card_projection import grow_card
from .conditions import jst_day
from .grants import HIERARCHY_POINT, MANAGER_EXP, Resource, write_results
from .rpc import RpcCode, RpcFailure

MASTERY_GIFT_DAYS = 14
_HIGHLIGHT_SKIP = 2  # LiveSkipType Always: the scene still plays, unlike type 4.
_I32 = (1 << 31) - 1
# Local fan rule, fitted to eight gains in two official clears: 1.31 percent of what is
# missing up to 3.72 times the capacity of the venue. One twentieth become middle fans.
_FAN_GOAL_PERCENT, _FAN_GAIN, _MIDDLE_FANS_PERMIL = 372, 131, 50
_UNRESTORED_QUEST_RULES = (
    "QuestCharacterAdvantageId", "moodType", "ticketAmount", "dailyLimitCount",
    "rankAdditionalRewardId", "rankSRewardId", "rankARewardId", "rankBRewardId", "rankCRewardId", "rankDRewardId",
    "achievedRankRewards")


def fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Experimental main live: " + detail)


def _number(value):
    if type(value) not in (int, str):
        fail("invalid quest number in the master")
    try:
        result = int(value)
    except ValueError:
        fail("invalid quest number in the master")
    if not 0 <= result < 1 << 63:
        fail("invalid quest number in the master")
    return result


def _allowed(conditions, row, snapshot, now_ms):
    return all(not row.get(name) or conditions.satisfied(row[name], snapshot, now_ms)
               for name in ("viewConditionId", "unlockConditionId"))


@dataclass(frozen=True)
class Access:
    """Identities of the unlocked main areas and of the quests that can start now.

    ``offered`` are the quests that the lists mark as playable, a part of ``quests``.
    """

    areas: frozenset[str]
    quests: frozenset[str]
    offered: frozenset[str]


def access(catalog, conditions, snapshot, now_ms) -> Access:
    """Open the areas in order; every quest of an open area is playable at once.

    Local policy: a cleared quest can be played again, without first-clear
    rewards. The official list never marks it as playable, and the client opens
    its area list on the first area with a playable quest (0x5767cc8). So while
    an uncleared quest waits, the areas before it are not offered.
    """
    masters = catalog.ids("Quest", required=True)
    counts = {row.areaId: row.clearQuestCount for row in snapshot.areas}
    cleared = {row.questId for row in snapshot.quests if row.lastClearedTime}
    areas, open_quests, reached = set(), [], True
    for area in catalog.main_areas():
        done = cleared.intersection(area["questIds"])
        saved = counts.get(area["id"], 0)
        count = max(saved, len(done))
        if count or reached and _allowed(conditions, area, snapshot, now_ms):
            areas.add(area["id"])
            # The media account has areas that are only marked as cleared.
            # check_progress refuses those, so their quests are not offered.
            if saved == len(done):
                open_quests.append({identity for identity in area["questIds"]
                                    if identity in done or _allowed(conditions, masters[identity], snapshot, now_ms)})
        reached = count >= len(area["questIds"])
    frontier = next((index for index, quests in enumerate(open_quests) if quests - cleared), 0)
    return Access(frozenset(areas), frozenset().union(*open_quests), frozenset().union(*open_quests[frontier:]))


@dataclass(frozen=True)
class MainLive:
    """One playable quest with its rewards, read from the master."""

    quest: dict
    area: dict
    clear_score: int
    manager_exp: int
    card_exp: int
    rewards: tuple[Resource, ...]
    rival: live_opponents.Rival | None  # A battle has one, and then no clear score.

    @property
    def id(self) -> str:
        return self.quest["id"]

    @property
    def reference_chart_id(self) -> str:
        """The song's own first chart, which normalizes the beat score."""
        return "chart-" + self.quest["musicId"].removeprefix("music-") + "-001"

    @property
    def rank_patterns(self) -> tuple[tuple[int, int], ...]:
        """Displayed B, C and D thresholds, as in three official replies. All are zero in a battle."""
        return (3, self.clear_score * 12 // 10), (2, self.clear_score), (1, 0)


def resolve(context, quest_id) -> MainLive:
    """Read one supported quest, or refuse it before anything is calculated."""
    quest = context.catalog.ids("Quest", required=True).get(quest_id)
    area = next((row for row in context.catalog.main_areas() if quest_id in row["questIds"]), None)
    if quest is None or area is None or quest.get("areaId") != area["id"]:
        fail("only quests of the main areas are supported", RpcCode.UNIMPLEMENTED)
    goal, rival = _number(quest.get("clearScore")), live_opponents.rival(quest_id)
    if (bool(goal) == (rival is not None) or any(quest.get(name) for name in _UNRESTORED_QUEST_RULES)
            or quest.get("liveSkipType") != _HIGHLIGHT_SKIP):
        fail("this quest uses a rule that is not restored", RpcCode.UNIMPLEMENTED)
    # Two official replies list the rewards by resource type, not in master order.
    rewards = sorted(context.grants.resources(quest.get("clearRewardId")), key=lambda row: row.kind)
    return MainLive(quest, area, goal, _number(quest.get("rewardManagerExp")), _number(quest.get("rewardCardExp")),
                    tuple(rewards), rival)


def _find(rows, name, identity):
    found = [row for row in rows if getattr(row, name) == identity]
    if len(found) > 1:
        fail("the account has ambiguous " + name + " rows")
    return found[0] if found else None


def check_progress(snapshot, live, now_ms) -> None:
    """Refuse progress whose clear count, times and scores contradict each other."""
    quests = [_find(snapshot.quests, "questId", identity) for identity in live.area["questIds"]]
    area = _find(snapshot.areas, "areaId", live.area["id"])
    if (area.clearQuestCount if area is not None else 0) != sum(row is not None and row.lastClearedTime > 0
                                                               for row in quests):
        fail("the area clear count disagrees with its saved quests")
    for row in (*quests, area):
        if row is None:
            continue
        if not 0 <= row.lastClearedTime <= now_ms or not 0 <= row.dailyClearCount < _I32:
            fail("a saved clear is ahead of the local clock or invalid")
        if row is not area and (not 0 <= row.highestScoreTime <= now_ms or row.highestScore < 0
                                or not 0 <= row.highestRank <= _I32):
            fail("a saved score is ahead of the local clock or invalid")


def settle_clear(tx, live, cards, shown, score) -> None:
    """Record one clear, raise fans and song mastery, and pay the first clear.

    ``cards`` are the owned rows of the unit in lane order, ``shown`` the idols
    that appeared on stage. ``check_progress`` has accepted this account.
    """
    snapshot = tx.snapshot
    quest = _find(snapshot.quests, "questId", live.id)
    area = _find(snapshot.areas, "areaId", live.area["id"])
    quest = quest if quest is not None else snapshot.quests.add(questId=live.id)
    area = area if area is not None else snapshot.areas.add(areaId=live.area["id"])
    owners = [tx.context.cards.master(card.cardId)["characterId"] for card in cards]
    fans, experience = _raise_fans(tx, _number(live.quest.get("maxCapacity")), owners), {}
    if not quest.lastClearedTime:
        experience = _pay_first_clear(tx, live, cards, shown)
        area.clearQuestCount += 1
    for card, owner in zip(cards, owners):
        gained = experience.get(card.cardId, 0)
        tx.response.reward.rewardCards.add(cardId=card.cardId, funAmount=fans[owner], exp=gained,
                                           isExpTruncated=bool(experience) and gained < live.card_exp)
    _raise_mastery(tx, live.quest["musicId"], owners)
    for row in (quest, area):
        same_day = row.lastClearedTime and jst_day(row.lastClearedTime) == jst_day(tx.now_ms)
        row.dailyClearCount = row.dailyClearCount + 1 if same_day else 1
        row.lastClearedTime = tx.now_ms
    if score > quest.highestScore:
        quest.highestScore, quest.highestScoreTime = score, tx.now_ms
        quest.highestScoreRank = 0  # Main lives have no score rank.
    tx.touch(quest, area)
    tx.emit("live_clear", quest_id=live.id, count=1)


def _grade(tx):
    saved = tx.snapshot.hierarchy
    return tx.context.catalog.hierarchy_grade(saved.currentFixedPoint + saved.currentVariablePoint,
                                              saved.bestDetailGradeId)


def _raise_fans(tx, capacity, owners):
    """Bring new fans to every idol of the unit, and return their number for each.

    Two cards of one idol bring them once, as in two official clears. Local policy:
    how many they are, and that a repeated clear brings fans as well.
    """
    setting, rows = tx.context.catalog.setting(), {row.characterId: row for row in tx.snapshot.characters}
    weights = {name + "FanAmount": _number(setting.get("live" + name.capitalize() + "FanAmountWeightPermil"))
               for name in ("light", "middle", "heavy")}
    minimum, gains = _number(setting.get("liveMinimumGuaranteedAudienceAmount")), {}
    for owner in dict.fromkeys(owners):
        row = rows[owner]
        missing = _FAN_GOAL_PERCENT * capacity - 100 * sum(getattr(row, name) for name in weights)
        gains[owner] = gain = max(0, missing * _FAN_GAIN // 1_000_000)
        if gain:
            middle = gain * _MIDDLE_FANS_PERMIL // 1000
            row.lightFanAmount += gain - middle
            row.middleFanAmount += middle
            # As the client counts them (0x46b0dd0). The media account already has more than its fans bring.
            candidates = sum(getattr(row, name) * weight // 1000 for name, weight in weights.items())
            row.audienceCandidateAmount = max(row.audienceCandidateAmount, candidates, minimum)
            tx.touch(row)
    return gains


def _pay_first_clear(tx, live, cards, shown):
    """Pay the rewards once and return the experience that each card could take."""
    context, user, gained = tx.context, tx.snapshot.user, {}
    points = sum(row.amount for row in live.rewards if row.kind == HIERARCHY_POINT)
    if points:
        change = tx.response.hierarchyChangeInfo  # No other players, so currentRank stays zero.
        change.addHierarchyPoint, change.oldDetailGradeId = points, _grade(tx)
    # The manager level counts first: it can raise the level cap of the cards.
    resources = live.rewards
    if live.manager_exp:
        resources = (*resources, Resource(MANAGER_EXP, "", live.manager_exp))
    # A full balance must not throw the clear away; the reply marks what was cut.
    results = context.grants.grant(tx, resources, truncate=True)
    write_results(sorted((row for row in results if row.kind != MANAGER_EXP), key=lambda row: row.kind),
                  tx.response.reward.clearRewards)
    if points:
        change.newDetailGradeId = _grade(tx)
    del user.questMainAreaLastClearCharacterIds[:]
    user.questMainAreaLastClearCharacterIds.extend(shown)
    tx.touch(user)
    for card in cards:
        context.cards.normalize_starter(card)
        cap = context.cards.levels[context.cards.level_cap(card, user.managerLevel)]
        before = card.totalExp
        grow_card(tx, card, total_exp=max(before, min(before + live.card_exp, cap)))
        gained[card.cardId] = card.totalExp - before
    return gained


def _mastery_level(levels, points):
    return max(row["level"] for row in levels if row["requiredMasteryPoint"] <= points)


def _raise_mastery(tx, music_id, owners):
    """Add one point for every idol of the unit, and pay each level it reaches.

    As in two official clears, the reply lists the stones and the gift box
    brings them, for exactly 14 days. The media account has no gift box, so
    there they go straight to the balance, as far as its limit allows.
    """
    catalog, resources = tx.context.catalog, []
    levels = catalog.rows("MusicMasteryLevel", required=True)
    sets = {row["characterId"]: row["musicMasteryRewardSetId"]
            for row in catalog.rows("MusicMasteryReward", required=True) if row["musicId"] == music_id}
    saved = {}
    for row in tx.snapshot.characterMusics:
        if row.musicId == music_id and saved.setdefault(row.characterId, row) is not row:
            fail("the account has ambiguous song mastery rows")
    for owner in dict.fromkeys(owners):
        row = saved.get(owner)
        if row is None:
            row = tx.snapshot.characterMusics.add(characterId=owner, musicId=music_id)
        if not 0 <= row.masteryPoint < _I32:
            fail("saved song mastery is invalid")
        before = _mastery_level(levels, row.masteryPoint)
        row.masteryPoint += 1
        row.masteryLevel = _mastery_level(levels, row.masteryPoint)
        tx.touch(row)
        for entry in catalog.rows("MusicMasteryRewardSet", required=True):
            if entry["id"] == sets.get(owner) and before < entry["level"] <= row.masteryLevel:
                resources.extend(tx.context.grants.resources(entry["rewardId"]))
    if resources and tx.context.media_mode:
        resources = [row for row in tx.context.grants.grant(tx, resources, truncate=True) if row.amount]
    elif resources:
        gifts.post(tx, resources, MASTERY_GIFT_DAYS)
    for row in resources:
        tx.response.reward.musicMasteryRewards.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)
