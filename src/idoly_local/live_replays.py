"""Results of earlier lives (item 2.1): the latest own clear of a quest, and the detail log.

A replay is the stored reply of ``Quest.Start`` itself, nothing is calculated again.
State keeps the newest 32 replies of an account, so the replay of a quest ends when
32 newer lives have been played. ``live_records`` names the reply of each quest, and
keeps the last unit of each daily area for bulk play, which must not be lost with
the reply.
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
_EQUIPMENT = ("cardId", "part1AccessoryId", "part2AccessoryId", "costumeId", "hairId")


def check_records(document) -> None:
    """Raise ValueError for a document that ``record`` did not write."""
    replays, units = document.get("replays"), document.get("units")
    if document.get("version") != 1 or type(replays) is not dict or type(units) is not dict:
        raise ValueError("unknown live records")
    for row in replays.values():
        check_run(row)
    for row in units.values():
        _check(row, quest=str, deck=str, positions=list, rank=int, plus=int)
        for position in row["positions"]:
            _check(position, photoIds=list, **dict.fromkeys(_EQUIPMENT, str))
            if len(row["positions"]) != 5 or any(type(identity) is not str for identity in position["photoIds"]):
                raise ValueError("unknown live record")


def check_run(row) -> None:
    """Raise ValueError for a run that ``record`` did not write."""
    check_unit(row)
    _check(row, time=int, score=int, rank=int, plus=int)
    State.live_request_id(row.get("request"))


def check_unit(row) -> None:
    """Raise ValueError for a row without the deck and the cards of a run."""
    _check(row, deck=str, cards=list)
    if any(type(card) is not list or [type(value) for value in card] != [str, int, int, int] for card in row["cards"]):
        raise ValueError("unknown live record")


def _check(row, **kinds):
    if type(row) is not dict or any(type(row.get(name)) is not kind or kind is int and row[name] < 0
                                    for name, kind in kinds.items()):
        raise ValueError("unknown live record")


def _load(tx):
    return tx.load(RECORDS) or {"version": 1, "replays": {}, "units": {}}


def write_cards(row: dict, cards) -> None:
    for position, card in enumerate(row["cards"], 1):
        cards.add(position=position, **dict(zip(_CARD, card)))


def stored_reply(context, row: dict) -> bytes | None:
    """The reply that a run names, or None when newer lives have replaced it."""
    reply = context.state.main_live_attempt(context.profile, row["request"])
    # The game may use an identity again once its reply is gone.
    if reply is None or (reply["started_time"], reply["schema_sha256"]) != (row["time"], context.schema.fingerprint):
        return None
    return reply["response"]


def write_result(context, request, reply: bytes | None, response) -> None:
    """Send the player's own live again. A replay and the analysis, which only sets ``isDetail``, get the same."""
    if reply is None or request.userId != context.read().userPublic.publicUserId:
        raise ClientRefusal(RpcCode.NOT_FOUND, "Local live result is not kept", ClientError.LIVE_RESULT_NOT_FOUND)
    live = context.schema.response_type(_START).FromString(reply)
    response.result.CopyFrom(live.result)
    wear_known_outfits(response.result, context.catalog)
    response.rankPatterns.extend(live.rankPatterns)


def record(tx, request_id: str) -> None:
    """Name the reply of this clear as the replay of its quest."""
    document = _load(tx)
    replays, player = document["replays"], tx.response.result.userInfos[0]
    replays.pop(tx.response.questId, None)
    while len(replays) >= LIVE_ATTEMPTS_KEPT:
        del replays[min(replays, key=lambda quest: replays[quest]["time"])]
    replays[tx.response.questId] = {
        "request": request_id, "time": tx.now_ms, "score": player.userResult.score, "deck": player.userDeck.deckName,
        "rank": tx.response.rankType, "plus": tx.response.rankPlus,
        "cards": [[getattr(card, name) for name in _CARD] for card in player.userDeck.cards]}
    tx.store(RECORDS, document)


def record_unit(tx, area: dict, quest: str, deck: str, positions, rank: tuple[int, int]) -> None:
    """Keep the unit of the highest daily stage of an area, with its equipment and the rank it reached."""
    document, order = _load(tx), area["questIds"]
    saved = document["units"].get(area["id"])
    if saved is not None and saved["quest"] in order and order.index(saved["quest"]) > order.index(quest):
        return
    document["units"][area["id"]] = {
        "quest": quest, "deck": deck, "rank": rank[0], "plus": rank[1],
        "positions": [{**{name: getattr(row, name) for name in _EQUIPMENT}, "photoIds": list(row.photoIds)} for row in positions]}
    tx.store(RECORDS, document)


def wear_known_outfits(result, catalog) -> None:
    """Give an idol her usual outfit where the stored result names one that the game no longer has.

    A guest wears an outfit that exists only while the server offers it
    (``guest_performers``; version 2026.12.23.2 had more of them), and the game
    cannot show a replay without its row. The stored result keeps the name.
    """
    costumes, hairs, idols = (catalog.ids(name) for name in ("Costume", "Hair", "Character"))
    for player in result.userInfos:
        for card in player.userDeck.cards:
            if card.displayCostumeId in {"", *costumes} and card.displayHairId in {"", *hairs}:
                continue
            idol = idols.get(card.displayCharacterId, {})
            identity = idol.get("defaultLiveCostumeId") or idol.get("defaultCostumeId")
            hair = costumes.get(identity, {}).get("defaultHairId")
            if hair in hairs:
                card.displayCostumeId, card.displayHairId = identity, hair


def latest(tx, quest: str) -> dict:
    """The run that ``record`` has just named."""
    return _load(tx)["replays"][quest]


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
        reply = stored_reply(self.context, row) if row is not None else None
        return (row, reply) if reply is not None else None

    def _list(self, request, response):
        found = self._stored(self._quest(request.questId))
        if found is None:
            return
        row, snapshot = found[0], self.context.read()
        clear = response.clears.add(
            score=row["score"], userName=snapshot.user.name, deckName=row["deck"], emblemId=snapshot.user.emblemId,
            userId=snapshot.userPublic.publicUserId, rankType=row["rank"], plus=row["plus"], isLiveResultDetailAvailable=True)
        write_cards(row, clear.cards)

    def _result(self, request, response):
        found = self._stored(self._quest(request.questId))
        write_result(self.context, request, found[1] if found is not None else None, response)

    def _log(self, request, response):
        """The game reports that the player opened the analysis of a live. There is nobody to report to."""
        self._quest(request.liveResultDetailLogId)
