"""The fish mini-game of April 2026, open again without an end.

The whole game runs in the client. The server sends the difficulty rows and the
costume of the runner, keeps the best score and hands out the two titles that
the original score mission promises. The official difficulty exists nowhere, so
the values below are LOCAL RULES. docs/fish-mini-game.md explains them and names
the client code that every value has to respect.
"""
from __future__ import annotations

from typing import NamedTuple

from . import gifts
from .feature_context import Feature
from .grants import EMBLEM
from .rpc import RpcCode, RpcFailure


class Level(NamedTuple):
    score: int  # Dodged fish from which this row counts.
    duration: float  # Seconds that a row of fish needs from its start to the player's place.
    interval: float  # Seconds between two rows of fish.
    music: float  # Speed of the music and of the fins; the client never goes below 1.


# ---- Local rules, to change as one likes. check_levels() refuses what the client cannot play. ----
LEVELS = (
    Level(0, 2.80, 1.60, 1.00),
    Level(10, 2.55, 1.40, 1.00),
    Level(20, 2.30, 1.20, 1.02),
    Level(35, 2.05, 1.00, 1.04),
    Level(50, 1.90, 0.88, 1.06),
    Level(70, 1.75, 0.76, 1.08),
    Level(100, 1.60, 0.64, 1.10),
    Level(140, 1.50, 0.56, 1.12),
    Level(200, 1.40, 0.48, 1.14),
    Level(280, 1.30, 0.40, 1.16),
    Level(360, 1.20, 0.32, 1.18),
    Level(450, 1.15, 0.28, 1.20),
)
COSTUME = "cos-szk-ggyt-01"  # The fish suit that Shizuku got on the day of the event.
OPEN_CONDITION = "cd-event-april-26-0401-extra"  # From 2026-04-08 without an end; the event's story uses it too.
TITLE_GIFT_DAYS = 30  # A title that is not taken in time comes again after the next game.
BANNER_ORDER = 1000  # Behind the other events.
# The original name, and this project's translation of it in the mission table.
NAME = {"ja": "ぎょぎょ！雫のミラクル魚群伝", "ko": "교교! 시즈쿠의 미라클 어군전",
        "en": "Gyogyo! Shizuku's Miracle Fish School Legend"}
# --------------------------------------------------------------------------------------------------

# From the original tables, catalogue and client.
_EVENT, _BANNER = "fishheaven-26-0401", "img_banner_l_event-april-26-0401-01"
_MISSION = "event-ms-april-26-0401-00-fish_heaven_score_achievement"
_LINK_TYPE = 119
_TOP, _START, _FINISH, _RANKING, _CLEAR = ("/api.FishHeaven/" + name for name in (
    "Top", "StartMiniGame", "FinishMiniGame", "ListRanking", "ClearMiniGameTutorial"))
_DOCUMENT = "fish_heaven"
_MAX_SCORE = 99_999  # The screen has five digits and fails on a sixth (0x54a035c).
# A row of fish touches the player's line after this part of its way (sizes in the prefab of the main screen).
_HIT_AT = 985 / 1270


def check_levels(levels):
    """Refuse rows that make the client fail, or that can put two rows of fish on the player at once."""
    if len(levels) < 2 or levels[0].score != 0:
        # A single row is never applied: the client would start a row of fish in every frame (0x549e0d0).
        raise ValueError("The first of at least two levels must start at score 0")
    for level in levels:
        if level.interval < 0.2 or level.duration < 1 or not 1 <= level.music <= 3:
            raise ValueError("A level is too fast for a hand or for the client")
    for old, new in zip(levels, levels[1:]):
        if new.score - old.score < 2:
            raise ValueError("One row of fish must not skip a level")
        if old.interval - _HIT_AT * (old.duration - new.duration) < min(old.interval, new.interval) - 1e-9:
            raise ValueError("The first faster fish would catch up with the last slower ones")


def check_fish_heaven(document):
    if (set(document) != {"version", "best"} or document["version"] != 1 or type(document["best"]) is not int
            or not 0 < document["best"] <= _MAX_SCORE):
        raise ValueError("unknown fish game record")


def _best(document) -> int:
    return document["best"] if document is not None else 0


def _rank(best) -> int:
    """Nobody else plays here. Without a score the screens say "out of the ranking" for 0."""
    return int(best > 0)


class FishHeaven(Feature):
    """Keeps the player's best score; the ranking holds the player alone."""

    home_snapshot = False
    documents = {_DOCUMENT: check_fish_heaven}

    @property
    def _ready(self):
        """False with an older payload, whose client tables lack the costume or the opening condition."""
        catalog = self.context.catalog
        return (_TOP in self.context.schema.methods and catalog.available("Costume", "Condition")
                and COSTUME in catalog.ids("Costume") and OPEN_CONDITION in catalog.ids("Condition"))

    def fill_home(self, home, snapshot):
        """Add the game to the event list. ``homeFishHeavenInfo`` must stay absent, or Home keeps loading."""
        if self._ready:
            home.eventInfo.generalEventInfos.add(
                id=_EVENT, assetId=_BANNER, text=NAME[getattr(self.context.runtime, "language", "ja")],
                linkType=_LINK_TYPE, order=BANNER_ORDER, viewConditionId=OPEN_CONDITION)

    def handle(self, path, plain, request_id):
        if path not in (_TOP, _START, _FINISH, _RANKING, _CLEAR):
            return None
        if not self._ready:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local fish game: the original tables are missing")
        if path == _FINISH:
            return self.context.mutate(path, plain, self._finish, request_id=request_id, receipt=True)
        self.context.request(path, plain)
        if path == _CLEAR:
            # Never sent, as StartMiniGame gives no practice target. An empty success would leave the loading
            # screen open for ever, because only a story ends it (0x54a1a20, 0x54afcc4).
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local fish game: there is no practice round")
        response, best = self.context.schema.response_type(path)(), _best(self.context.document(_DOCUMENT))
        response.commonResponse.SetInParent()
        if path == _TOP:
            response.selfHighestScore = best  # endDateTime stays 0, which hides the remaining time.
            return response.SerializeToString()
        response.selfRank = _rank(best)
        if path == _START:
            response.playerCostumeId = COSTUME
            for level in LEVELS:
                response.difficultyInfos.add(score=level.score, duration=level.duration, interval=level.interval,
                                             bgmSpeed=level.music)
        elif best:
            snapshot = self.context.read()
            response.rankingInfos.add(userId=snapshot.userPublic.publicUserId, name=snapshot.user.name,
                                      rank=_rank(best), score=best, emblemId=snapshot.user.emblemId)
        return response.SerializeToString()

    def _finish(self, tx):
        score, before = tx.request.score, _best(tx.load(_DOCUMENT))
        if not 0 <= score <= _MAX_SCORE:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local fish game: a possible score is required")
        best = max(before, score)
        tx.response.selfRank = _rank(best)
        tx.response.isHighestScore, tx.response.isHigherRank = best > before, _rank(best) > _rank(before)
        if best > before:
            tx.store(_DOCUMENT, {"version": 1, "best": best})
        self._send_titles(tx, best)

    def _send_titles(self, tx, best):
        """Post the reached titles of the original score mission that are neither owned nor waiting.

        An incomplete payload costs only the title, never the score. A later game with whole tables brings it.
        """
        catalog = self.context.catalog
        mission = catalog.ids("Mission").get(_MISSION)
        reached = [row for tier in (mission["progresses"] if mission is not None else ())
                   if int(tier["threshold"]) <= best and catalog.rewards().get(tier["rewardSetId"])
                   for row in self.context.grants.resources(tier["rewardSetId"])
                   if row.kind == EMBLEM and row.id in catalog.ids("Emblem")]
        if not reached:
            return
        known = {row.emblemId for row in tx.snapshot.emblems}
        known.update(row["resource"] for row in (tx.load("gifts") or {"list": ()})["list"])
        due = [row for row in reached if row.id not in known]
        if due:
            gifts.post(tx, due, TITLE_GIFT_DAYS)


check_levels(LEVELS)
