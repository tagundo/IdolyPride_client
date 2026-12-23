"""The latest own clear of a quest, its stored result, and the log of the analysis."""
from types import SimpleNamespace

import pytest

from idoly_local.client_errors import ClientError
from idoly_local.live_replays import check_records, wear_known_outfits
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import LIVE_ATTEMPTS_KEPT
from main_live_kit import QUEST, QUESTS, call, dump, game, provider, restart

LIST, RESULT, LOG = ("/api.Quest/" + name for name in (
    "ListLatestClear", "GetLatestClearLiveResult", "OutputLiveResultDetailLog"))


def clears(game, quest=QUEST):
    return game.kit.rpc(LIST, questId=quest).clears


def result(game, quest=QUEST, user="public-id", **values):
    return game.kit.rpc(RESULT, questId=quest, userId=user, **values)


def missing(game, quest=QUEST, user="public-id"):
    """The refusal that the client knows as "no such result"."""
    failure = game.kit.refused(RpcCode.NOT_FOUND, result, game, quest, user)
    return failure.error == ClientError.LIVE_RESULT_NOT_FOUND


def test_the_latest_clear_is_listed_and_replayed_from_the_stored_reply(game):
    assert not clears(game) and missing(game)
    call(game)
    game.kit.now += 1
    game.engine.score = 6000
    latest = call(game, "2")
    game.engine.score = 0
    assert not call(game, "3").result.cleared
    before = dump(game)
    (row,) = clears(game)
    assert (row.score, row.userName, row.deckName, row.userId, row.emblemId, row.isLiveResultDetailAvailable) == (
        6000, "Local manager", "Saved unit", "public-id", "", True)
    unit = latest.result.userInfos[0].userDeck.cards
    assert [(card.position, card.cardId, card.level, card.rarity, card.evolutionLevel) for card in row.cards] == [
        (card.index, card.cardId, card.level, card.rarity, 0) for card in unit]
    for detail in (False, True):
        reply = result(game, isDetail=detail)
        assert reply.result == latest.result and reply.rankPatterns == latest.rankPatterns
    assert reply.HasField("commonResponse") and not clears(game, QUESTS[1]) and missing(game, QUESTS[1])
    assert missing(game, user="someone-else") and dump(game) == before
    restart(game)
    assert result(game).result == latest.result


def test_a_replay_ends_when_32_newer_lives_have_replaced_its_reply(game):
    game.engine.score = 6000
    call(game)
    for number in range(2, LIVE_ATTEMPTS_KEPT + 1):
        game.kit.now += 1
        call(game, str(number), questId=QUESTS[1])
    assert clears(game) and clears(game, QUESTS[1])
    game.engine.score = 0
    call(game, "50")  # A loss takes a place as well.
    assert not clears(game) and missing(game) and clears(game, QUESTS[1])
    # The game may use an old identity again. Another live under it is no replay of this quest.
    game.engine.score = 6000
    call(game, "1", questId=QUESTS[1])
    game.kit.context.note("live_records", lambda saved: {**saved, "replays": {
        QUEST: {**saved["replays"][QUESTS[1]], "time": saved["replays"][QUESTS[1]]["time"] - 1}}})
    assert not clears(game) and missing(game)


def test_the_index_keeps_the_newest_32_quests(game):
    call(game)
    def fill(saved):
        row = saved["replays"][QUEST]
        return {**saved, "replays": {f"old-{number}": {**row, "time": number} for number in range(LIVE_ATTEMPTS_KEPT)}}
    game.kit.context.note("live_records", fill)
    call(game, "2")
    replays = game.kit.context.document("live_records")["replays"]
    assert len(replays) == LIVE_ATTEMPTS_KEPT and QUEST in replays and "old-0" not in replays and "old-1" in replays


def test_the_media_account_has_replays_and_the_other_account_keeps_its_own(game):
    game.kit.media_mode = True
    game.provider = provider(game, game.engine)
    call(game)
    assert clears(game)
    with game.state.connect() as db:
        assert [row[0] for row in db.execute("SELECT DISTINCT profile FROM profile_feature_state")] == ["player"]


def test_the_log_of_the_analysis_is_acknowledged_for_known_quests_only(game):
    before = dump(game)
    assert game.kit.rpc(LOG, liveResultDetailLogId=QUEST, cleared=True, score=5000).HasField("commonResponse")
    game.kit.refused(RpcCode.INVALID_ARGUMENT, game.kit.rpc, LOG, liveResultDetailLogId="other", score=1)
    game.kit.refused(RpcCode.INVALID_ARGUMENT, game.kit.rpc, LIST, questId="")
    with pytest.raises(RpcFailure) as failure:
        game.kit.routes.handle(LIST, b"\x0a\x04x", None)
    assert failure.value.code == RpcCode.INVALID_ARGUMENT and dump(game) == before


def test_only_documents_that_this_version_wrote_are_read(game):
    call(game)
    good = game.kit.context.document("live_records")
    check_records(good)
    row = good["replays"][QUEST]
    for broken in ({}, {"version": 2, "replays": {}}, {"version": 1}, {"version": 1, "replays": []},
                   *({"version": 1, "replays": {QUEST: bad}} for bad in (
                       None, {}, {**row, "request": "01"}, {**row, "request": 1}, {**row, "time": "1"}, {**row, "score": -1},
                       {**row, "deck": None}, {**row, "cards": {}}, {**row, "cards": [[]]}, {**row, "cards": ["card"]},
                       {**row, "cards": [["card", 1, 1]]}))):
        with pytest.raises(ValueError):
            check_records(broken)


def test_a_replay_shows_the_usual_outfit_where_a_guest_is_gone():
    tables = {"Character": {"char-b": {"defaultCostumeId": "cos-b-day", "defaultLiveCostumeId": "cos-b-live"},
                            "char-c": {"defaultCostumeId": "cos-c-day"}, "char-d": {"defaultCostumeId": "cos-gone"}},
              "Costume": {"cos-b-live": {"defaultHairId": "hair-b"}, "cos-b-guest-a": {}, "cos-c-day": {"defaultHairId": "hair-c"}},
              "Hair": {"hair-b": {}, "hair-c": {}, "hair-b-guest-a": {}}}

    def replayed(idol, costume, hair):
        card = SimpleNamespace(displayCharacterId=idol, displayCostumeId=costume, displayHairId=hair)
        wear_known_outfits(SimpleNamespace(userInfos=[SimpleNamespace(userDeck=SimpleNamespace(cards=[card]))]),
                           SimpleNamespace(ids=lambda name: tables[name]))
        return card.displayCostumeId, card.displayHairId

    assert replayed("char-b", "cos-b-guest-a", "hair-b-guest-a") == ("cos-b-guest-a", "hair-b-guest-a")  # Still offered.
    assert replayed("char-b", "cos-b-guest-x", "hair-b-guest-x") == ("cos-b-live", "hair-b")
    assert replayed("char-b", "cos-b-live", "hair-b-guest-x") == ("cos-b-live", "hair-b")
    assert replayed("char-c", "cos-c-guest-x", "hair-c") == ("cos-c-day", "hair-c")
    assert replayed("char-d", "cos-d-guest-x", "") == ("cos-d-guest-x", "")  # Nothing better is known.
    assert replayed("char-npc", "cos-npc", "") == ("cos-npc", "")
