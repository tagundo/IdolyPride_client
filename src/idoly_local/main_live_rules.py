"""Quest rules and settlement helpers for the main lives of all 125 areas (items 2 and 2.1).

The rules are read from the hash-verified master: 915 score lives and 24 battles
against an NPC unit, 46 of them with a live bonus. A quest that needs any other
rule is refused. ``access`` serves the quest lists and Quest.Start alike,
so Quest.Start accepts every quest that a list calls playable. Daily lives share
the calculation, the progress check and what every clear records.
"""
from __future__ import annotations

from dataclasses import dataclass

from google.protobuf.message import DecodeError

from . import gifts, live_opponents, live_prepare
from .card_projection import grow_card
from .conditions import jst_day
from .grants import HIERARCHY_POINT, MANAGER_EXP, Resource, write_results
from .rpc import RpcCode, RpcFailure

MASTERY_GIFT_DAYS = 14
_HIGHLIGHT_SKIP = 2  # LiveSkipType Always: the scene still plays, unlike type 4.
_I32 = (1 << 31) - 1
# Local fan rule, see ``_new_fans``. One twentieth of the new fans become middle fans, as in official clears.
_FAN_VENUE, _FAN_CURVE, _FAN_START, _FAN_LOSS, _MIDDLE_FANS_PERMIL = 700, 164_000, 900, 37, 50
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
class Live:
    """One playable quest with the values that every kind of live has, read from the master."""

    quest: dict
    area: dict
    clear_score: int
    manager_exp: int
    rival = None  # Only a battle has one, and then no clear score.

    @property
    def id(self) -> str:
        return self.quest["id"]

    @property
    def reference_chart_id(self) -> str:
        """The song's own first chart, which normalizes the beat score."""
        return "chart-" + self.quest["musicId"].removeprefix("music-") + "-001"


@dataclass(frozen=True)
class MainLive(Live):
    """A main quest. Its rewards are paid once."""

    card_exp: int
    rewards: tuple[Resource, ...]
    rival: live_opponents.Rival | None

    @property
    def rank_patterns(self) -> tuple[tuple[int, int, int], ...]:
        """Displayed B, C and D as rank, plus and threshold, as in three official replies. All are zero in a battle."""
        return (3, 0, self.clear_score * 12 // 10), (2, 0, self.clear_score), (1, 0, 0)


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


def perform(context, snapshot, engine, live, deck_number, seed):
    """Calculate one live with a saved unit; returns the unit and the checked result."""
    opponent = live_opponents.opponent(context, live.quest, live.rival) if live.rival is not None else None
    unit = live_prepare.prepare(context, snapshot, live, deck_number, seed, opponent)
    raw = engine.simulate(unit.prepared)
    if not isinstance(raw, bytes) or not raw:
        fail("engine returned no protobuf result", RpcCode.INTERNAL)
    try:
        result = type(context.schema.response_type("/api.Quest/Start")().result).FromString(raw)
    except DecodeError:
        fail("engine returned malformed protobuf", RpcCode.INTERNAL)
    sides = [(snapshot.userPublic.publicUserId, snapshot.user.name, [card.cardId for card in unit.cards])]
    if opponent is not None:
        sides.append(("", opponent.user.name, [row.cardId for row in opponent.user.userDeck.cards]))
    if len(result.userInfos) != len(sides) or not result.charts or not result.HasField("preChart"):
        fail("engine result has no complete player timeline", RpcCode.INTERNAL)
    scores = [_side_score(user, index, *side) for index, (user, side) in enumerate(zip(result.userInfos, sides), 1)]
    # Local policy: a tie is a loss, as in the engine.
    won = scores[0] >= live.clear_score if opponent is None else scores[0] > scores[1]
    if result.cleared != won:
        fail("engine clear status or card scores are inconsistent", RpcCode.INTERNAL)
    # The client offers the analysis and logs its use under this name, also after a loss.
    result.detailLogId, result.isDisplayDetailAvailable = live.id, True
    return unit, result


def _side_score(user, index, user_id, name, identities):
    """The total of one side, which must be the expected unit in lanes 1 to 5 or 6 to 10."""
    lanes = list(enumerate(identities, 5 * index - 4))
    if (user.index != index or user.isNpc != (index > 1) or user.userId != user_id or user.name != name
            or not user.HasField("userResult") or [(row.index, row.cardId) for row in user.userDeck.cards] != lanes):
        fail("engine result does not match the local player and saved unit", RpcCode.INTERNAL)
    score, cards = user.userResult.score, user.userResult.cardResults
    if (score < 0 or sorted(row.cardId for row in cards) != sorted(identities)
            or any(row.totalScore < 0 for row in cards) or sum(row.totalScore for row in cards) != score):
        fail("engine clear status or card scores are inconsistent", RpcCode.INTERNAL)
    return score


def settle_clear(tx, live, unit, result) -> None:
    """Record one clear and pay the first one. ``check_progress`` has accepted this account."""
    saved = _find(tx.snapshot.quests, "questId", live.id)
    first = saved is None or not saved.lastClearedTime
    experience = _pay_first_clear(tx, live, unit.cards, unit.shown) if first else {}
    reward = tx.response.reward
    record_clear(tx, live, unit.cards, result, reward)
    for row in reward.rewardCards if first else ():
        row.exp = experience[row.cardId]
        row.isExpTruncated = row.exp < live.card_exp


def record_clear(tx, live, cards, result, reward, plays=1) -> None:
    """What every clear does: fans, song mastery, the counters, the best score and the event.

    ``plays`` is above one for a daily live that was played several times at once.
    An official account counted each of these plays for the area, the quest, the
    mastery and the missions, although only one score was saved.
    """
    snapshot, player = tx.snapshot, result.userInfos[0]
    quest, area = _find(snapshot.quests, "questId", live.id), _find(snapshot.areas, "areaId", live.area["id"])
    quest = quest if quest is not None else snapshot.quests.add(questId=live.id)
    area = area if area is not None else snapshot.areas.add(areaId=live.area["id"])
    owners = [tx.context.cards.master(card.cardId)["characterId"] for card in cards]
    audience = sum(card.audienceAmount for card in player.userDeck.cards)
    fans = _raise_fans(tx, _number(live.quest.get("maxCapacity")), audience, owners, plays)
    for card, owner in zip(cards, owners):
        reward.rewardCards.add(cardId=card.cardId, funAmount=fans[owner])
    _raise_mastery(tx, live.quest["musicId"], owners, reward, plays)
    area.clearQuestCount += not quest.lastClearedTime
    for row in (quest, area):
        same_day = row.lastClearedTime and jst_day(row.lastClearedTime) == jst_day(tx.now_ms)
        row.dailyClearCount = (row.dailyClearCount if same_day else 0) + plays
        row.lastClearedTime = tx.now_ms
    if player.userResult.score > quest.highestScore:
        # The saved rank stays zero, also for daily lives; the lists derive it from the score.
        quest.highestScore, quest.highestScoreTime = player.userResult.score, tx.now_ms
        quest.highestScoreRank = 0
    tx.touch(quest, area)
    tx.emit("live_clear", quest_id=live.id, count=plays)


def _grade(tx):
    saved = tx.snapshot.hierarchy
    return tx.context.catalog.hierarchy_grade(saved.currentFixedPoint + saved.currentVariablePoint,
                                              saved.bestDetailGradeId)


def _new_fans(total, capacity, audience):
    """How many people in the audience an idol wins, by the fans it already has.

    Fitted to twelve gains in three official clears, one of them seen only as the
    difference of two account records: eleven are exact and one is one too low. They
    follow the audience of the unit, not the size of the venue. All three venues hold
    700, so that fans count in proportion to the venue is a guess.
    """
    fans = total * _FAN_VENUE // capacity + _FAN_START
    return max(0, audience * (_FAN_CURVE - _FAN_LOSS * fans) // (1000 * fans))


def _raise_fans(tx, capacity, audience, owners, plays):
    """Bring new fans to every idol of the unit, and return their number for each.

    Two cards of one idol bring them once, as in three official clears. Local policy:
    how many they are, and that every play of any live brings fans.
    """
    setting, rows = tx.context.catalog.setting(), {row.characterId: row for row in tx.snapshot.characters}
    weights = {name + "FanAmount": _number(setting.get("live" + name.capitalize() + "FanAmountWeightPermil"))
               for name in ("light", "middle", "heavy")}
    minimum, gains = _number(setting.get("liveMinimumGuaranteedAudienceAmount")), {}
    for owner in dict.fromkeys(owners):
        row = rows[owner]
        total = sum(getattr(row, name) for name in weights)
        gains[owner] = middle = 0
        for _play in range(plays):
            gain = _new_fans(total + gains[owner], capacity, audience)
            gains[owner] += gain
            middle += gain * _MIDDLE_FANS_PERMIL // 1000
        if gains[owner]:
            row.lightFanAmount += gains[owner] - middle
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


def _raise_mastery(tx, music_id, owners, reward, plays):
    """Add one point for every play and idol of the unit, and pay each level it reaches.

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
        row.masteryPoint += plays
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
        reward.musicMasteryRewards.add(resourceType=row.kind, resourceId=row.id, amount=row.amount)
