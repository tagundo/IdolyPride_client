"""Opt-in main lives of all 125 areas, battles included, with computed results.

The native engine calculates every result from the saved unit; a win is never
assumed. The result, the rewards, the progress and the retry receipt are saved in
one FeatureContext transaction.
"""
from __future__ import annotations

import secrets

from google.protobuf.message import DecodeError

from . import live_opponents, live_prepare, live_replays, main_live_rules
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
        if (request.playCount != 1 or request.useDailyTicket or request.isAuto
                or request.userBuddyDeckPositions):
            fail('only one ordinary play with a saved deck is supported', RpcCode.UNIMPLEMENTED)
        # A live always has a receipt, so an exact retry never plays again.
        return self.features.mutate(path, plain, lambda tx: self._start(tx, request_id), request_id=request_id,
                                    ruleset=RULESET)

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
        live = main_live_rules.resolve(context, request.questId)
        if live.id not in main_live_rules.access(context.catalog, context.conditions, snapshot, tx.now_ms).quests:
            fail('this quest is not open yet')
        main_live_rules.check_progress(snapshot, live, tx.now_ms)
        # isSkip only selects the client's playback mode. It gets the same
        # simulation and settlement, never a canned success.
        tx.seed = secrets.randbits(64)
        opponent = live_opponents.opponent(context, live.quest, live.rival) if live.rival is not None else None
        unit = live_prepare.prepare(context, snapshot, live, request.deckNumber, tx.seed, opponent)
        result, score = self._result(self.engine.simulate(unit.prepared), snapshot, unit, live, opponent)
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
            live_replays.record(tx, request_id)
        saved = next((row for row in snapshot.quests if row.questId == live.id), None)
        if saved is not None:
            response.highestScore, response.highestRank = saved.highestScore, saved.highestRank

    def _result(self, raw, snapshot, unit, live, opponent):
        """Accept only a complete timeline of both sides whose scores add up."""
        if not isinstance(raw, bytes) or not raw:
            fail('engine returned no protobuf result', RpcCode.INTERNAL)
        try:
            result = type(self.schema.response_type(_PATH)().result).FromString(raw)
        except DecodeError:
            fail('engine returned malformed protobuf', RpcCode.INTERNAL)
        sides = [(snapshot.userPublic.publicUserId, snapshot.user.name, [card.cardId for card in unit.cards])]
        if opponent is not None:
            sides.append(('', opponent.user.name, [row.cardId for row in opponent.user.userDeck.cards]))
        if len(result.userInfos) != len(sides) or not result.charts or not result.HasField('preChart'):
            fail('engine result has no complete player timeline', RpcCode.INTERNAL)
        scores = [self._score(user, index, *side) for index, (user, side) in enumerate(zip(result.userInfos, sides), 1)]
        # Local policy: a tie is a loss, as in the engine.
        won = scores[0] >= live.clear_score if opponent is None else scores[0] > scores[1]
        if result.cleared != won:
            fail('engine clear status or card scores are inconsistent', RpcCode.INTERNAL)
        # The client offers the analysis and logs its use under this name, also after a loss.
        result.detailLogId, result.isDisplayDetailAvailable = live.id, True
        return result, scores[0]

    @staticmethod
    def _score(user, index, user_id, name, identities):
        """The total of one side, which must be the expected unit in lanes 1 to 5 or 6 to 10."""
        lanes = list(enumerate(identities, 5 * index - 4))
        if (user.index != index or user.isNpc != (index > 1) or user.userId != user_id or user.name != name
                or not user.HasField('userResult') or [(row.index, row.cardId) for row in user.userDeck.cards] != lanes):
            fail('engine result does not match the local player and saved unit', RpcCode.INTERNAL)
        score, cards = user.userResult.score, user.userResult.cardResults
        if (score < 0 or sorted(row.cardId for row in cards) != sorted(identities)
                or any(row.totalScore < 0 for row in cards) or sum(row.totalScore for row in cards) != score):
            fail('engine clear status or card scores are inconsistent', RpcCode.INTERNAL)
        return score
