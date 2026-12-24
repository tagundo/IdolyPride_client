"""High-score lives (item 3.1).

Eighteen lasting songs open with the main areas. A play costs one high-score
pass, several passes at once multiply the rewards, and a live below the goal
costs none, as the client says. Every clear pays. The account keeps the best
score of each song, and their sum moves the missions and the salary.

Local rules, because no source tells them:

- The score ranks, ``ContestLive.pluses`` and those of the daily lives below S+.
  They match the two official results that are known: 10.90 times the clear score
  is S+5 and 1.65 times is S+1. The rule of the daily lives would give S+9 and S.
- Every clear reward names an item without an amount. ``_EXTRA_PERMIL`` of a
  thousand plays bring one.
- Only the reached rank pays, as in the daily lives.
- The ranking shows only the player, as the first of one, with the best run that
  was made here. No placement pays anything, and the saved placement of an
  account stays as it is: zero here, or what the official server saved.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import live_replays
from .daily_live import RankedLive, only_item, pay, pay_rank
from .feature_context import Feature
from .grants import ITEM, Resource
from .main_live_rules import _HIGHLIGHT_SKIP, _allowed, _number, enabled, fail, record_clear
from .rpc import RpcCode, RpcFailure

MODES = frozenset({"playCount"})
DOCUMENT = "contest"
_EXTRA_PERMIL = 100
_AREA_TYPE = 2
_TUTORIAL = 6
_PASS = 2004  # ItemType, as in the client (0x56f142c).
_UNRESTORED_QUEST_RULES = ("QuestCharacterAdvantageId", "moodType", "dailyLimitCount", "rankAdditionalRewardId",
                           "rankCRewardId", "rankDRewardId", "rewardCardExp")
_RANKING, _RESULT = "/api.Quest/ListContestRanking", "/api.Quest/GetRankingLiveResult"


@dataclass(frozen=True)
class ContestLive(RankedLive):
    """One song of the high-score lives."""

    pluses = ((5, 100), (4, 50), (3, 30), (2, 20), (1, 15))


def _area(context) -> dict | None:
    return next((row for row in context.catalog.rows("Area") if row["type"] == _AREA_TYPE), None)


def _read(quest, area) -> ContestLive | None:
    """One song from its master rows, or None when it needs a rule that is not restored."""
    live = ContestLive(quest, area, _number(quest.get("clearScore")), _number(quest.get("rewardManagerExp")))
    unrestored = any(quest.get(name) for name in _UNRESTORED_QUEST_RULES) or quest.get("liveSkipType") != _HIGHLIGHT_SKIP
    return live if live.clear_score and not unrestored else None


def resolve(context, quest_id) -> ContestLive | None:
    """Read one song. None for every other quest, and while the high-score lives are off."""
    area = _area(context) if enabled(context) else None
    if area is None or quest_id not in area["questIds"]:
        return None
    live = _read(context.catalog.ids("Quest", required=True)[quest_id], area)
    if live is None:
        fail("this quest uses a rule that is not restored", RpcCode.UNIMPLEMENTED)
    return live


def admit(tx, live) -> tuple[Resource, ...]:
    """Refuse a live that cannot start now; returns what a clear costs. The client asks for the passes as well (0x56f13ec)."""
    context, plays = tx.context, tx.request.playCount
    if not all(_allowed(context.conditions, row, tx.snapshot, tx.now_ms) for row in (live.area, live.quest)):
        fail("this quest is not open yet")
    if plays > _number(context.catalog.setting().get("questContestTicketLimitUseCount")):
        fail("too many plays at once")
    cost = (Resource(ITEM, only_item(context, _PASS), _number(live.quest.get("ticketAmount")) * plays),)
    if not cost[0].amount or context.grants.missing(tx, cost):
        fail("not enough high-score passes")
    return cost


def settle_clear(tx, live, unit, result, cost=()) -> None:
    """Take the passes, pay every play, and keep a new best score with the name of its reply."""
    quest, plays, reward = live.quest, tx.request.playCount, tx.response.reward
    score = result.userInfos[0].userResult.score
    best = max((row.highestScore for row in tx.snapshot.quests if row.questId == live.id), default=0)
    tx.context.grants.consume(tx, cost)
    pay(tx, quest["clearRewardId"], plays, reward.clearRewards, live.manager_exp * plays, _EXTRA_PERMIL)
    pay_rank(tx, quest, live.rank(score)[0], plays, reward.scoreRankRewards)
    record_clear(tx, live, unit.cards, result, reward, plays)
    _record_season(tx, next(row for row in tx.snapshot.quests if row.questId == live.id), score)
    if score > best:
        document = tx.load(DOCUMENT) or {"version": 1, "best": {}}
        document["best"][live.id] = live_replays.latest(tx, live.id)
        tx.store(DOCUMENT, document)


def _record_season(tx, row, score) -> None:
    """The best score of the ranking season, which starts again with a new one. The last known began on 2025-11-05."""
    seasons = [season for season in tx.context.catalog.rows("QuestContestRankingSeason", required=True)
               if int(season["startTime"]) <= tx.now_ms]
    season = max(seasons, key=lambda season: int(season["startTime"]))["id"] if seasons else ""
    if row.currentRankingSeasonID != season:
        row.currentRankingSeasonID, row.currentRankingHighestScore, row.currentRankingHighestRank = season, 0, 0
    if score > row.currentRankingHighestScore:
        row.currentRankingHighestScore, row.currentRankingHighestScoreTime = score, tx.now_ms


def write_list(context, snapshot, now_ms, info) -> None:
    """Fill the visible songs. As officially, a song stays playable after a clear and shows the rank of its best score."""
    area, quests, conditions = _area(context), context.catalog.ids("Quest", required=True), context.conditions
    info.areaId, info.unlocked = area["id"], _allowed(conditions, area, snapshot, now_ms)
    saved = {row.questId: row for row in snapshot.quests}
    for quest in sorted((quests[identity] for identity in area["questIds"]), key=lambda row: (row.get("order", 0), row["id"])):
        live, best = _read(quest, area), saved.get(quest["id"])
        if live is None or not conditions.satisfied(quest.get("viewConditionId") or "", snapshot, now_ms):
            continue
        row = info.quests.add(questId=live.id, isPlayable=info.unlocked and _allowed(conditions, quest, snapshot, now_ms))
        if best is not None:
            row.cleared, row.highestScore, row.highestRank = bool(best.lastClearedTime), best.highestScore, best.highestRank
            if best.highestScore:
                row.rankType, row.plus = live.rank(best.highestScore)


def write_menu(context, snapshot, now_ms, top) -> None:
    """The part of ``Quest.Top``. The total is the sum of all best scores, as in an official reply."""
    write_list(context, snapshot, now_ms, top.contestArea)
    songs = set(_area(context)["questIds"])
    top.contestTotalScore = sum(row.highestScore for row in snapshot.quests if row.questId in songs)


def check_best(document) -> None:
    """Raise ValueError for a document that ``settle_clear`` did not write."""
    if document.get("version") != 1 or type(document.get("best")) is not dict:
        raise ValueError("unknown high-score records")
    for row in document["best"].values():
        live_replays.check_run(row)


class ContestLives(Feature):
    """The ranking and the replay of the best run. quest.py answers the lists and main_live.py the start."""

    documents = {DOCUMENT: check_best}

    @property
    def _open(self) -> bool:
        return enabled(self.context) and _area(self.context) is not None

    @property
    def tutorials(self):
        """The tutorial needs only the list of songs, whose first ones always show (0x56f962c)."""
        return frozenset((_TUTORIAL,)) if self._open else frozenset()

    @property
    def areas(self):
        return frozenset((_AREA_TYPE,)) if self._open else frozenset()

    def handle(self, path, plain, request_id):
        answer = {_RANKING: self._ranking, _RESULT: self._result}.get(path)
        if answer is None or not enabled(self.context):
            return None
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        if request.questId not in (_area(self.context) or {"questIds": ()})["questIds"]:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local high-score results need a known song")
        response.commonResponse.SetInParent()
        run = (self.context.document(DOCUMENT) or {"best": {}})["best"].get(request.questId)
        answer(request, response, run, live_replays.stored_reply(self.context, run) if run is not None else None)
        return response.SerializeToString()

    def _ranking(self, request, response, run, reply):
        """The best run stays in the list after its reply is gone, but then without a replay."""
        snapshot = self.context.read()
        best = next((row for row in snapshot.quests if row.questId == request.questId), None)
        if best is not None:  # The same two numbers as in the list of songs.
            response.selfScore, response.selfHighestRank = best.highestScore, best.highestRank
        if run is not None:
            row = response.ranks.add(rank=1, score=run["score"], userName=snapshot.user.name, deckName=run["deck"],
                                     emblemId=snapshot.user.emblemId, userId=snapshot.userPublic.publicUserId,
                                     isLiveResultDetailAvailable=reply is not None)
            live_replays.write_cards(run, row.cards)

    def _result(self, request, response, run, reply):
        live_replays.write_result(self.context, request, reply, response)
