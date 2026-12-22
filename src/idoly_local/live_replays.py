"""Results of earlier lives (item 2.1): the latest own clear of a quest, and the detail log.

A replay is the stored reply of ``Quest.Start`` itself, nothing is calculated again.
State keeps the newest 32 replies of an account, so the replay of a quest ends when
32 newer lives have been played. ``live_records`` names the reply of each quest.
"""
from __future__ import annotations

from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .rpc import RpcCode, RpcFailure
from .state import LIVE_ATTEMPTS_KEPT, State

RECORDS = "live_records"
_START, _LIST, _RESULT, _LOG = ("/api.Quest/" + name for name in (
    "Start", "ListLatestClear", "GetLatestClearLiveResult", "OutputLiveResultDetailLog"))
_CARD = ("cardId", "level", "rarity", "evolutionLevel")


def check_records(document) -> None:
    """Raise ValueError for a document that ``record`` did not write."""
    replays = document.get("replays")
    if document.get("version") != 1 or type(replays) is not dict:
        raise ValueError("unknown live records")
    for row in replays.values():
        kinds = [type(row.get(name)) for name in ("deck", "time", "score", "cards")] if type(row) is dict else ()
        if (kinds != [str, int, int, list] or min(row["time"], row["score"]) < 0
                or any(type(card) is not list or [type(value) for value in card] != [str, int, int, int]
                       for card in row["cards"])):
            raise ValueError("unknown replay record")
        State.live_request_id(row.get("request"))


def record(tx, request_id: str) -> None:
    """Name the reply of this clear as the replay of its quest."""
    document = tx.load(RECORDS) or {"version": 1, "replays": {}}
    replays, player = document["replays"], tx.response.result.userInfos[0]
    replays.pop(tx.response.questId, None)
    while len(replays) >= LIVE_ATTEMPTS_KEPT:
        del replays[min(replays, key=lambda quest: replays[quest]["time"])]
    replays[tx.response.questId] = {
        "request": request_id, "time": tx.now_ms, "score": player.userResult.score, "deck": player.userDeck.deckName,
        "cards": [[getattr(card, name) for name in _CARD] for card in player.userDeck.cards]}
    tx.store(RECORDS, document)


class LiveReplays(Feature):
    """The list shows only the player's own clear: a private server has no other managers."""

    media = True
    documents = {RECORDS: check_records}

    def handle(self, path, plain, request_id):
        answer = {_LIST: self._list, _RESULT: self._result, _LOG: self._log}.get(path)
        if answer is None:
            return None
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        answer(request, response)
        return response.SerializeToString()

    def _quest(self, identity):
        if identity not in self.context.catalog.ids("Quest", required=True):
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local live results need a known quest")
        return identity

    def _stored(self, quest):
        """The record of a quest and its stored reply, or None when newer lives have replaced the reply."""
        document = self.context.document(RECORDS)
        row = document["replays"].get(quest) if document is not None else None
        reply = self.context.state.main_live_attempt(self.context.profile, row["request"]) if row is not None else None
        # The game may use an identity again once its reply is gone.
        if reply is None or (reply["started_time"], reply["schema_sha256"]) != (row["time"], self.context.schema.fingerprint):
            return None
        return row, reply["response"]

    def _list(self, request, response):
        found = self._stored(self._quest(request.questId))
        if found is None:
            return
        row, snapshot = found[0], self.context.read()
        clear = response.clears.add(
            score=row["score"], userName=snapshot.user.name, deckName=row["deck"], emblemId=snapshot.user.emblemId,
            userId=snapshot.userPublic.publicUserId, isLiveResultDetailAvailable=True)
        for position, card in enumerate(row["cards"], 1):
            clear.cards.add(position=position, **dict(zip(_CARD, card)))

    def _result(self, request, response):
        """The same result for the replay and for the analysis, which only sets ``isDetail``."""
        found = self._stored(self._quest(request.questId))
        if found is None or request.userId != self.context.read().userPublic.publicUserId:
            raise ClientRefusal(RpcCode.NOT_FOUND, "Local live result is not kept", ClientError.LIVE_RESULT_NOT_FOUND)
        live = self.context.schema.response_type(_START).FromString(found[1])
        response.result.CopyFrom(live.result)
        response.rankPatterns.extend(live.rankPatterns)

    def _log(self, request, response):
        """The game reports that the player opened the analysis of a live. There is nobody to report to."""
        self._quest(request.liveResultDetailLogId)
