"""Opt-in main and daily lives, battles included, with computed results.

The native engine calculates every result from the saved unit; a win is never
assumed. The result, the rewards, the progress and the retry receipt are saved in
one FeatureContext transaction.
"""
from __future__ import annotations

import secrets

from . import daily_live, live_replays, main_live_rules
from .live_engine import RULESET
from .main_live_rules import fail
from .rpc import RpcCode

_PATH = '/api.Quest/Start'


class MainLives:
    """Calculate and settle the explicitly enabled main lives.

    The foundation creates every handler from the same arguments. ``features``
    already holds the account's state and masters.
    """

    home_snapshot = True  # As in Feature, for fill_home.

    def __init__(self, schema, state, profile, master_dir, engine=None, enabled=False, *, features):
        self.schema, self.features = schema, features
        self.engine, self.enabled = engine, enabled

    def handle(self, path, plain, request_id=None):
        if path != _PATH or not self.enabled:
            return None
        request = self.features.request(path, plain)
        if not request.questId or request.deckNumber <= 0 or request.playCount <= 0:
            fail('quest, saved deck and positive play count are required', RpcCode.INVALID_ARGUMENT)
        several = request.playCount != 1 or request.useDailyTicket  # Both belong to daily lives.
        if (request.isAuto or request.userBuddyDeckPositions
                or several and daily_live.resolve(self.features, request.questId) is None):
            fail('only one ordinary play with a saved deck is supported', RpcCode.UNIMPLEMENTED)
        # A live always has a receipt, so an exact retry never plays again.
        return self.features.mutate(path, plain, lambda tx: self._start(tx, request_id), request_id=request_id,
                                    ruleset=RULESET)

    def fill_home(self, home, snapshot):
        """Light the LIVE badge while a quest that the lists offer waits for its first clear.

        The client copies this flag for the badge of the LIVE button (0x4672a00,
        0x5250800). Only main lives count; daily lives have a badge of their own.
        """
        if "isUnclearedPlayableQuest" not in home.DESCRIPTOR.fields_by_name:
            return  # Reduced protocols lack the badge.
        context = self.features
        offered = main_live_rules.access(context.catalog, context.conditions, snapshot, context.now_ms()).offered
        home.isUnclearedPlayableQuest = bool(offered.difference(
            row.questId for row in snapshot.quests if row.lastClearedTime))

    def _start(self, tx, request_id):
        request, snapshot, context = tx.request, tx.snapshot, tx.context
        if not callable(getattr(self.engine, 'simulate', None)):
            fail('a compatible native live engine must be configured')
        if not snapshot.userPublic.publicUserId:
            fail('local profile identity is missing')
        deck = next((row for row in snapshot.decks if row.number == request.deckNumber), None)
        if deck is None:
            fail('the selected saved deck does not exist', RpcCode.INVALID_ARGUMENT)
        # The client names the player's own deck here even without a rental.
        if request.buddyDeckName and request.buddyDeckName != deck.name:
            fail('borrowed deck names are not supported', RpcCode.UNIMPLEMENTED)
        daily = daily_live.resolve(context, request.questId)
        live = daily or main_live_rules.resolve(context, request.questId)
        if daily is not None:
            cost = daily_live.admit(tx, daily, request.playCount, request.useDailyTicket)
        elif live.id not in main_live_rules.access(context.catalog, context.conditions, snapshot, tx.now_ms).quests:
            fail('this quest is not open yet')
        main_live_rules.check_progress(snapshot, live, tx.now_ms)
        # isSkip only selects the client's playback mode. It gets the same
        # simulation and settlement, never a canned success.
        tx.seed = secrets.randbits(64)
        unit, result = main_live_rules.perform(context, snapshot, self.engine, live, request.deckNumber, tx.seed)
        response = tx.response
        response.questId = live.id
        response.result.CopyFrom(result)
        response.reward.SetInParent()
        response.commonResponse.updatedData.SetInParent()
        response.commonResponse.deletedData.SetInParent()
        for rank, plus, threshold in live.rank_patterns:
            response.rankPatterns.add(rankType=rank, plus=plus, thresholdScore=threshold)
        if daily is not None:
            response.rankType, response.rankPlus = daily.rank(result.userInfos[0].userResult.score)
        if result.cleared:
            if daily is not None:
                daily_live.settle_clear(tx, daily, unit.cards, result, response.reward, request.playCount, cost)
                daily_live.remember(tx, daily, request.deckNumber, result)
            else:
                main_live_rules.settle_clear(tx, live, unit, result)
            live_replays.record(tx, request_id)
        saved = next((row for row in snapshot.quests if row.questId == live.id), None)
        if saved is not None:
            response.highestScore, response.highestRank = saved.highestScore, saved.highestRank
