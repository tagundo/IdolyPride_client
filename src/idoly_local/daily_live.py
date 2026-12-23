"""Daily lives and bulk play (item 2.2).

Three lasting areas and the special one of the season follow the original masters.
An area has five free plays a day; later plays cost one pass each. One calculation
may stand for several plays, which multiplies the rewards and every counter: after
two days of five plays an official account had ten points of song mastery, 180
retouch tickets and all plays of its four areas in its mission. A loss costs nothing.

Rank S+n needs n + 1 times the clear score, as in three official results. Local
policy: S, A, B and C begin at 1.3, 1.2, 1.1 and 1.0 times, and S+20 is the end.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import secrets
from typing import ClassVar

from .client_errors import ClientError, ClientRefusal
from .conditions import jst_day
from .feature_context import Feature
from .grants import ITEM, MANAGER_EXP, Resource, write_results
from .live_replays import RECORDS, record_unit
from .main_live_rules import (_HIGHLIGHT_SKIP, Live, _allowed, _number, check_progress, enabled, fail, perform,
                              record_clear)
from .rpc import RpcCode

MODES = frozenset({"playCount", "useDailyTicket"})
_AREA_TYPE = 3
_TUTORIAL = 8
_BULK = "/api.Quest/StartBulkDaily"
_D, _C, _B, _A, _S, _S_PLUS = range(1, 7)  # ResultRankType. The bulk screen shows D as a loss (0x56fb01c).
_RANKS = ((_S, 13, "rankSRewardId"), (_A, 12, "rankARewardId"), (_B, 11, "rankBRewardId"), (_C, 10, "rankCRewardId"))
_LAST_PLUS = 20
_BULK_DECK = 1
_UNRESTORED_QUEST_RULES = ("QuestCharacterAdvantageId", "moodType", "dailyLimitCount", "rankDRewardId",
                           "achievedRankRewards", "rewardCardExp")


class RankedLive(Live):
    """A live that pays every clear, and more for a high score."""

    pluses: ClassVar[tuple[tuple[int, int], ...]]  # S+n and the tenths of the clear score that it needs, the highest first.

    @property
    def rank_patterns(self) -> tuple[tuple[int, int, int], ...]:
        """Rank, plus and threshold from the highest down. The client sorts them by itself (0x48985d0)."""
        tiers = (*((_S_PLUS, plus, tenths) for plus, tenths in self.pluses), *((rank, 0, tenths) for rank, tenths, _ in _RANKS))
        return (*((rank, plus, self.clear_score * tenths // 10) for rank, plus, tenths in tiers), (_D, 0, 0))

    def rank(self, score: int) -> tuple[int, int]:
        """The rank and plus of a score; every rank above D is a clear."""
        return next((rank, plus) for rank, plus, threshold in self.rank_patterns if score >= threshold)


@dataclass(frozen=True)
class DailyLive(RankedLive):
    """One stage of a daily area."""

    pluses = tuple((plus, (plus + 1) * 10) for plus in range(_LAST_PLUS, 0, -1))

    @property
    def free_plays(self) -> int:
        return _number(self.area.get("dailyLimitCount"))


def _read(quest, area) -> DailyLive | None:
    """One stage from its master rows, or None when it needs a rule that is not restored."""
    live = DailyLive(quest, area, _number(quest.get("clearScore")), _number(quest.get("rewardManagerExp")))
    unrestored = any(quest.get(name) for name in _UNRESTORED_QUEST_RULES) or quest.get("liveSkipType") != _HIGHLIGHT_SKIP
    return live if live.clear_score and quest["id"] in area["questIds"] and not unrestored else None


def resolve(context, quest_id) -> DailyLive | None:
    """Read one daily quest. None for every other quest, and while daily lives are off."""
    quest = context.catalog.ids("Quest", required=True).get(quest_id)
    area = context.catalog.ids("Area", required=True).get(quest.get("areaId")) if quest is not None else None
    if area is None or area.get("type") != _AREA_TYPE or not enabled(context):
        return None
    live = _read(quest, area)
    if live is None:
        fail("this quest uses a rule that is not restored", RpcCode.UNIMPLEMENTED)
    return live


def _playable(context, live, snapshot, now_ms) -> bool:
    return all(_allowed(context.conditions, row, snapshot, now_ms) for row in (live.area, live.quest))


def _free_left(snapshot, live, now_ms) -> int:
    """Free plays of today. A clear with a pass counts as well, so the number can pass the limit."""
    used = next((row.dailyClearCount for row in snapshot.areas if row.areaId == live.area["id"]
                 and jst_day(row.lastClearedTime) >= jst_day(now_ms)), 0)
    return max(0, live.free_plays - used)


def admit(tx, live) -> tuple[Resource, ...]:
    """Refuse a live that cannot start now; returns what a clear costs."""
    context, plays = tx.context, tx.request.playCount
    if not _playable(context, live, tx.snapshot, tx.now_ms):
        fail("this quest is not open yet")
    free = _free_left(tx.snapshot, live, tx.now_ms)
    if not tx.request.useDailyTicket:
        if plays > free:
            fail("not enough free daily plays are left")
        return ()
    if free:
        # The game counts the free plays itself and offers a pass only without them, so its count is of yesterday.
        # Its title screen leads to a new login, which brings the new counters.
        raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local daily live: the free plays of a new day are waiting",
                            ClientError.DATE_CHANGED, action="title")
    if plays > _number(context.catalog.setting().get("questDailyTicketLimitUseCount")):
        fail("too many plays at once")
    cost = (Resource(ITEM, _pass_item(context, live.area), _number(live.quest.get("ticketAmount")) * plays),)
    if not cost[0].amount or context.grants.missing(tx, cost):
        fail("not enough daily passes")
    return cost


def _pass_item(context, area) -> str:
    """The item that pays for a play: the special pass of the area, or the only item of its type."""
    return area.get("dailySpecialTicketItemId") or only_item(context, area.get("dailyTicketItemType"))


def only_item(context, kind) -> str:
    """The pass of a kind of lives, which is the only item of its ItemType."""
    found = [row["id"] for row in context.catalog.rows("Item", required=True) if row["type"] == kind]
    if len(found) != 1:
        fail("the pass of this live is not in the master")
    return found[0]


def settle_clear(tx, live, unit, result, cost=()) -> None:
    """Settle an ordinary clear and keep its unit for bulk play."""
    _settle(tx, live, unit.cards, result, tx.response.reward, tx.request.playCount, cost)
    _remember(tx, live, tx.request.deckNumber, result)


def _settle(tx, live, cards, result, reward, plays, cost=()) -> None:
    """Take the passes and pay every play: the clear, its rank, and one more reward for each plus.

    Only the reached rank pays. The 180 retouch tickets of that official account fit
    ten plays at S+3, with 15 for S and three times 1; the ranks below would add 22.
    """
    quest, (rank, plus) = live.quest, live.rank(result.userInfos[0].userResult.score)
    if cost:
        tx.context.grants.consume(tx, cost)
    pay(tx, quest.get("clearRewardId"), plays, reward.clearRewards, live.manager_exp * plays)
    pay_rank(tx, quest, rank, plays, reward.scoreRankRewards)
    pay(tx, quest.get("rankAdditionalRewardId"), plays * plus, reward.scoreRankAdditionalRewards)
    record_clear(tx, live, cards, result, reward, plays)


def pay_rank(tx, quest, rank, plays, target) -> None:
    """Pay the reached rank alone. S+ pays like S."""
    for kind, _tenths, field in _RANKS:
        if kind == min(rank, _S):
            pay(tx, quest.get(field), plays, target)


def pay(tx, reward_id, times, target, manager_exp=0, chance=None) -> None:
    """Pay a reward several times. ``chance`` is that of its entries without an amount, in a thousand."""
    grants = tx.context.grants
    resources = grants.roll(reward_id, times, chance=chance) if reward_id and times else ()
    if manager_exp:
        resources = (*resources, Resource(MANAGER_EXP, "", manager_exp))
    if resources:
        # A full balance must not throw the clear away; the reply marks what was cut.
        write_results([row for row in grants.grant(tx, resources, truncate=True) if row.kind != MANAGER_EXP], target)


def _remember(tx, live, deck_number, result) -> None:
    """Keep the unit of an ordinary clear for bulk play, unless a higher stage of its area already has one."""
    deck = next(row for row in tx.snapshot.decks if row.number == deck_number)
    positions = sorted((row for row in tx.snapshot.deckPositions if row.number == deck_number), key=lambda row: row.position)
    record_unit(tx, live.area, live.id, deck.name, positions, live.rank(result.userInfos[0].userResult.score))


def reset_counters(snapshot, now_ms) -> list:
    """Set the daily counters of earlier days to zero, and return the changed rows.

    The client reads the free plays from its own copy (0x5706340), so it needs these
    rows on a new day. Official accounts show zero there for every kind of quest.
    """
    rows = [row for row in (*snapshot.areas, *snapshot.quests)
            if row.dailyClearCount and jst_day(row.lastClearedTime) < jst_day(now_ms)]
    for row in rows:
        row.dailyClearCount = 0
    return rows


def _areas(context, snapshot, now_ms):
    """The visible areas in the order of the original menu, each with its visible stages."""
    quests = context.catalog.ids("Quest", required=True)
    visible = lambda row: context.conditions.satisfied(row.get("viewConditionId") or "", snapshot, now_ms)
    areas = [row for row in context.catalog.rows("Area", required=True) if row["type"] == _AREA_TYPE and visible(row)]
    stages = [(area, [_read(quests[identity], area) for identity in area["questIds"] if visible(quests[identity])])
              for area in sorted(areas, key=lambda row: (row["order"], row["id"]))]
    return [(area, [live for live in lives if live is not None]) for area, lives in stages]


def write_lists(context, snapshot, now_ms, areas, bulk) -> bool:
    """Fill the daily areas and the units for bulk play; True while a free play is left.

    As in the official lists, a stage stays playable without free plays, for the
    passes, and its rank follows from the best score.
    """
    left, visible, saved = False, _areas(context, snapshot, now_ms), {row.questId: row for row in snapshot.quests}
    for area, lives in visible:
        info = areas.add(areaId=area["id"], unlocked=_allowed(context.conditions, area, snapshot, now_ms))
        for live in lives:
            playable, best = _playable(context, live, snapshot, now_ms), saved.get(live.id)
            free = _free_left(snapshot, live, now_ms) if playable else 0
            left = left or free > 0
            row = info.quests.add(questId=live.id, isPlayable=playable, playableCount=free)
            if best is not None:
                row.cleared, row.highestScore = bool(best.lastClearedTime), best.highestScore
                if best.highestScore:
                    row.rankType, row.plus = live.rank(best.highestScore)
    for live, unit, _plays in _repeatable(context, snapshot, now_ms, visible, context.document(RECORDS)):
        _write_unit(unit, bulk.add(questId=live.id, rankType=unit["rank"], rankPlus=unit["plus"]).deckPositions)
    return left


def _write_unit(unit, positions):
    for number, position in enumerate(unit["positions"], 1):
        positions.add(position=number, cardId=position["cardId"])


def _repeatable(context, snapshot, now_ms, visible, document):
    """The highest cleared stage of every area with free plays, when its last unit is known."""
    units, cleared = (document or {}).get("units", {}), {row.questId for row in snapshot.quests if row.lastClearedTime}
    result = []
    for area, lives in visible if units else ():
        highest, unit = next((live for live in reversed(lives) if live.id in cleared), None), units.get(area["id"])
        if highest is not None and unit is not None and unit["quest"] == highest.id:
            plays = _free_left(snapshot, highest, now_ms) if _playable(context, highest, snapshot, now_ms) else 0
            if plays:
                result.append((highest, unit, plays))
    return result


def _dress(trial, unit):
    """Make the recorded unit the only deck of a copied account, without equipment that is gone by now."""
    del trial.decks[:], trial.deckPositions[:]
    trial.decks.add(number=_BULK_DECK, name=unit["deck"])
    left = Counter({row.accessoryId: row.amount for row in trial.accessories})
    owned = {"photoIds": {row.photoId for row in trial.photos}, "costumeId": {row.costumeId for row in trial.costumes},
             "hairId": {row.hairId for row in trial.hairs}}
    for number, saved in enumerate(unit["positions"], 1):
        row = trial.deckPositions.add(number=_BULK_DECK, position=number, cardId=saved["cardId"])
        row.photoIds.extend(identity for identity in saved["photoIds"] if identity in owned["photoIds"])
        for name in ("part1AccessoryId", "part2AccessoryId"):
            if left[saved[name]] > 0:
                left[saved[name]] -= 1
                setattr(row, name, saved[name])
        for name in ("costumeId", "hairId"):
            if saved[name] in owned[name]:
                setattr(row, name, saved[name])


class DailyLives(Feature):
    """Bulk play, the free plays of a new day and the badge. The ordinary start belongs to main_live.py."""

    @property
    def tutorials(self):
        """The live menu unlocks its daily button, and the screen behind it shows two texts (0x5707ccc). Nothing but
        ``Tutorial.Progress`` is asked, so the tutorial cannot get stuck."""
        return frozenset((_TUTORIAL,)) if enabled(self.context) else frozenset()

    @property
    def areas(self):
        return frozenset((_AREA_TYPE,)) if enabled(self.context) else frozenset()

    def handle(self, path, plain, request_id):
        if path != _BULK or not enabled(self.context):
            return None
        return self.context.mutate(path, plain, self._play_all, request_id=request_id, receipt=True)

    def on_login(self, tx, login):
        if enabled(self.context):
            tx.touch(*reset_counters(tx.snapshot, tx.now_ms))

    def fill_home(self, home, snapshot):
        if enabled(self.context) and "isDailyQuestPlayable" in home.DESCRIPTOR.fields_by_name:
            now_ms = self.context.now_ms()
            home.isDailyQuestPlayable = any(
                _playable(self.context, live, snapshot, now_ms) and _free_left(snapshot, live, now_ms) > 0
                for _area, lives in _areas(self.context, snapshot, now_ms) for live in lives)

    def _play_all(self, tx):
        """Use every free play of today at once, with one calculation for each area.

        An official account fits this: its bulk play of five raised each counter by
        five and saved one score, and the next list still showed the rank of the
        ordinary clear before it. So a bulk play leaves the recorded units alone.
        """
        context = self.context
        repeatable = _repeatable(context, tx.snapshot, tx.now_ms, _areas(context, tx.snapshot, tx.now_ms), tx.load(RECORDS))
        if not repeatable:
            fail("no daily live can be repeated now")
        trial = type(tx.snapshot)()
        trial.CopyFrom(tx.snapshot)
        for live, unit, plays in repeatable:
            check_progress(tx.snapshot, live, tx.now_ms)
            _dress(trial, unit)
            stage, result = perform(context, trial, context.live_engine, live, _BULK_DECK, secrets.randbits(64))
            rank, plus = live.rank(result.userInfos[0].userResult.score)
            # A lost area keeps its plays. The screen shows this number times the price as used passes (0x56fb25c).
            entry = tx.response.results.add(questId=live.id, playCount=plays if result.cleared else 0, rankType=rank,
                                            rankPlus=plus)
            _write_unit(unit, entry.deckPositions)
            entry.reward.SetInParent()
            if result.cleared:
                _settle(tx, live, stage.cards, result, entry.reward, plays)
