"""Opt-in lives, battles included, with computed results.

The native engine calculates every result from the saved unit; a win is never
assumed. The result, the rewards, the progress and the retry receipt are saved in
one FeatureContext transaction. Each kind of live has its rules in a module of its own.
"""
from __future__ import annotations

import secrets

from . import contest_live, daily_live, live_replays, main_live_rules, tower_live
from .live_engine import RULESET
from .main_live_rules import fail
from .rpc import RpcCode

_PATH = '/api.Quest/Start'
_OTHER_KINDS = (daily_live, tower_live, contest_live)  # Each answers None for the quests of the others and while it is off.


class MainLives:
    """Calculate and settle the explicitly enabled main lives.

    The foundation creates every handler from the same arguments. ``features``
    already holds the account's state and masters.
    """

    def __init__(self, schema, state, profile, master_dir, engine=None, enabled=False, *, features):
        self.schema, self.features = schema, features
        self.engine, self.enabled = engine, enabled

    def handle(self, path, plain, request_id=None):
        if path != _PATH or not self.enabled:
            return None
        request = self.features.request(path, plain)
        if not request.questId or request.deckNumber <= 0 or request.playCount <= 0:
            fail('quest, saved deck and positive play count are required', RpcCode.INVALID_ARGUMENT)
        # A live always has a receipt, so an exact retry never plays again.
        return self.features.mutate(path, plain, lambda tx: self._start(tx, request_id), request_id=request_id,
                                    ruleset=RULESET)

    def _rules(self, quest_id):
        """The module with the rules of a quest. That of the main lives also refuses what nobody knows."""
        return next((kind for kind in _OTHER_KINDS if kind.resolve(self.features, quest_id) is not None), main_live_rules)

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
        rules = self._rules(request.questId)
        modes = {name for name, asked in (("isAuto", request.isAuto), ("playCount", request.playCount != 1),
                                          ("useDailyTicket", request.useDailyTicket)) if asked}
        if request.userBuddyDeckPositions or not modes <= rules.MODES:
            fail('only one ordinary play with a saved deck is supported', RpcCode.UNIMPLEMENTED)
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
        live = rules.resolve(context, request.questId)
        cost = rules.admit(tx, live)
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
        response.rankType, response.rankPlus = live.rank(result.userInfos[0].userResult.score)
        if result.cleared:
            live_replays.record(tx, request_id)
            rules.settle_clear(tx, live, unit, result, cost)
        saved = next((row for row in snapshot.quests if row.questId == live.id), None)
        if saved is not None:
            response.highestScore, response.highestRank = saved.highestScore, saved.highestRank
