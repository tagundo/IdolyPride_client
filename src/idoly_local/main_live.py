"""Opt-in main lives of areas 1 to 6, using computed live-v5 results.

The native engine calculates every result from the saved unit; a win is never
assumed. The result, the rewards, the progress and the retry receipt are saved in
one FeatureContext transaction. Fans are not raised: no source gives their rule.
"""
from __future__ import annotations

import secrets

from google.protobuf.message import DecodeError

from . import live_prepare, main_live_rules
from .live_prepare import RULESET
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
        if (request.playCount != 1 or request.useDailyTicket or request.isAuto
                or request.userBuddyDeckPositions):
            fail('only one ordinary play with a saved deck is supported', RpcCode.UNIMPLEMENTED)
        # A live always has a receipt, so an exact retry never plays again.
        return self.features.mutate(path, plain, self._start, request_id=request_id, ruleset=RULESET)

    def fill_home(self, home, snapshot):
        """Light the LIVE badge while a quest that the lists offer waits for its first clear.

        The client copies this flag for the badge of the LIVE button (0x4672a00,
        0x5250800). Only main lives count, because no other live can be started.
        """
        if "isUnclearedPlayableQuest" not in home.DESCRIPTOR.fields_by_name:
            return  # Reduced protocols lack the badge.
        context = self.features
        offered = main_live_rules.access(context.catalog, context.conditions, snapshot, context.now_ms()).offered
        home.isUnclearedPlayableQuest = bool(offered.difference(
            row.questId for row in snapshot.quests if row.lastClearedTime))

    def _start(self, tx):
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
        live = main_live_rules.resolve(context, request.questId)
        if live.id not in main_live_rules.access(context.catalog, context.conditions, snapshot, tx.now_ms).quests:
            fail('this quest is not open yet')
        main_live_rules.check_progress(snapshot, live, tx.now_ms)
        # isSkip only selects the client's playback mode. It gets the same
        # simulation and settlement, never a canned success.
        tx.seed = secrets.randbits(64)
        unit = live_prepare.prepare(context, snapshot, live, request.deckNumber, tx.seed)
        result, score = self._result(self.engine.simulate(unit.prepared), snapshot, unit, live)
        response = tx.response
        response.questId = live.id
        response.result.CopyFrom(result)
        response.reward.SetInParent()
        response.commonResponse.updatedData.SetInParent()
        response.commonResponse.deletedData.SetInParent()
        for rank, threshold in live.rank_patterns:
            response.rankPatterns.add(rankType=rank, thresholdScore=threshold)
        if result.cleared:
            main_live_rules.settle_clear(tx, live, unit.cards, unit.shown, score)
        saved = next((row for row in snapshot.quests if row.questId == live.id), None)
        if saved is not None:
            response.highestScore, response.highestRank = saved.highestScore, saved.highestRank

    def _result(self, raw, snapshot, unit, live):
        """Accept only a complete timeline of this unit whose scores add up."""
        if not isinstance(raw, bytes) or not raw:
            fail('engine returned no protobuf result', RpcCode.INTERNAL)
        try:
            result = type(self.schema.response_type(_PATH)().result).FromString(raw)
        except DecodeError:
            fail('engine returned malformed protobuf', RpcCode.INTERNAL)
        if len(result.userInfos) != 1 or not result.charts or not result.HasField('preChart'):
            fail('engine result has no complete player timeline', RpcCode.INTERNAL)
        player, identities = result.userInfos[0], [card.cardId for card in unit.cards]
        if (player.index != 1 or player.isNpc or player.userId != snapshot.userPublic.publicUserId
                or player.name != snapshot.user.name or not player.HasField('userResult')
                or [(row.index, row.cardId) for row in player.userDeck.cards] != list(enumerate(identities, 1))):
            fail('engine result does not match the local player and saved unit', RpcCode.INTERNAL)
        score, cards = player.userResult.score, player.userResult.cardResults
        if (score < 0 or sorted(row.cardId for row in cards) != sorted(identities)
                or any(row.totalScore < 0 for row in cards) or sum(row.totalScore for row in cards) != score
                or result.cleared != (score >= live.clear_score)):
            fail('engine clear status or card scores are inconsistent', RpcCode.INTERNAL)
        # No detail-log or replay service is implemented for these local attempts.
        result.detailLogId = ''
        result.isDisplayDetailAvailable = False
        return result, score
