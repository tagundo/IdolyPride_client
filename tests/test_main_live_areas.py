"""Order, conditions and completion of the main areas, and the battle at the end of area 7."""
from concurrent.futures import ThreadPoolExecutor
import hashlib

import pytest

from idoly_local import live_opponents
from idoly_local.accessories import Accessories
from idoly_local.feature_context import Feature
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import FeatureChange, LiveReceipt
from idoly_local.venus_rank import VenusRank
from feature_kit import assert_reply_covers_changes, quiet
from main_live_kit import BATTLE, NOW, QUESTS, START, call, change, current, dump, game, restart, rewrite

ROUTE = [*QUESTS, *(f"qt-main-1-{number:03}-01" for number in range(2, 8)), BATTLE]


def clear(game, count):
    """Play the route up to ``count`` quests with a sufficient score."""
    game.engine.score = 20000
    return [call(game, str(index), questId=quest) for index, quest in enumerate(ROUTE[:count], 1)]


def level(game, value):
    change(game, lambda snapshot: (setattr(snapshot.user, "managerLevel", value),
                                   setattr(snapshot.user, "managerExp", (value - 1) * 10)))


def tutorials(message):
    return {row.tutorialType: row.step for row in message.tutorials if row.tutorialType != 1}


def refused(game, code, quest, detail=""):
    before, calls = dump(game), len(game.engine.calls)
    with pytest.raises(RpcFailure) as failure:
        call(game, "99", questId=quest)
    assert failure.value.code == code and detail in failure.value.details
    assert dump(game) == before and len(game.engine.calls) == calls


def test_every_quest_of_the_open_area_can_start_and_the_next_area_waits_for_all_of_them(game):
    game.engine.score = 20000
    refused(game, RpcCode.FAILED_PRECONDITION, ROUTE[3], "not open yet")
    for number, quest in enumerate((QUESTS[2], QUESTS[0]), 1):
        assert call(game, str(number), questId=quest).result.cleared
        assert current(game).areas[0].clearQuestCount == number
        refused(game, RpcCode.FAILED_PRECONDITION, ROUTE[3], "not open yet")
    call(game, "3", questId=QUESTS[1])
    assert call(game, "4", questId=ROUTE[3]).result.cleared
    assert [(row.areaId, row.clearQuestCount) for row in current(game).areas] == [("area-main-001", 3), ("area-main-002", 1)]


def test_area_five_opens_at_its_manager_level_and_area_six_raises_the_venus_grade(game):
    clear(game, 6)
    level(game, 7)
    refused(game, RpcCode.FAILED_PRECONDITION, ROUTE[6], "not open yet")
    level(game, 8)
    before = current(game)
    call(game, "7", questId=ROUTE[6])
    reply = call(game, "8", questId=ROUTE[7])
    after = current(game)
    change_info = reply.hierarchyChangeInfo
    assert (change_info.addHierarchyPoint, change_info.oldDetailGradeId, change_info.newDetailGradeId,
            change_info.currentRank) == (100, "low", "high", 0)
    assert (after.hierarchy.currentFixedPoint, after.hierarchy.bestTotalPoint, after.hierarchy.bestDetailGradeId) == (
        before.hierarchy.currentFixedPoint + 100, 100, "high")
    assert [(row.resourceType, row.amountI64, row.afterAmount) for row in reply.reward.clearRewards] == [(22, 100, 100)]
    assert call(game, "9", questId=ROUTE[8]).result.cleared


def test_functions_that_open_unrestored_get_finished_tutorials_with_the_clear(game, monkeypatch):
    quiet(monkeypatch, Accessories, VenusRank)  # The others are as if nobody had restored them.
    # Accessory fusion, 16, plays its own. The VENUS rank finishes 12 here only because this master lacks its tables.
    expected = {3: {}, 4: {2: 1, 46: 1, 48: 1}, 5: {4: 1}, 6: {6: 2}, 7: {8: 2, 12: 1}, 8: {9: 2}}
    game.engine.score, seen = 20000, {}
    for number, quest in enumerate(ROUTE[:8], 1):
        if number == 7:
            level(game, 8)
        before = current(game)
        reply = call(game, str(number), questId=quest)
        assert tutorials(reply.commonResponse.updatedData) == expected.get(number, {}), quest
        assert_reply_covers_changes(before, current(game), reply)
        seen.update(expected.get(number, {}))
        assert tutorials(current(game)) == seen
    # A replay finds nothing left to finish.
    assert not call(game, "20", questId=ROUTE[7]).commonResponse.updatedData.tutorials


def test_accounts_that_are_already_past_an_area_are_repaired_by_their_next_action(game, monkeypatch):
    quiet(monkeypatch)

    def imported(snapshot):
        for number, count in ((1, 3), (2, 1), (3, 1), (4, 1)):
            snapshot.areas.add(areaId=f"area-main-{number:03}", clearQuestCount=count, lastClearedTime=1)
        for quest in ROUTE[:6]:
            snapshot.quests.add(questId=quest, lastClearedTime=1)
        snapshot.tutorials.add(tutorialType=4, step=120)  # Finished officially: another last step.
        snapshot.tutorials.add(tutorialType=6, step=1)  # Started but not finished for the client.
        snapshot.tutorials.add(tutorialType=33, step=0)  # Not one of these tutorials.
    change(game, imported)
    before = current(game)
    raw = game.kit.context.mutate("/api.Home/Login", b"", lambda tx: None)
    reply = game.schema.response_type("/api.Home/Login").FromString(raw)
    assert tutorials(reply.commonResponse.updatedData) == {2: 1, 46: 1, 48: 1, 6: 2}
    assert tutorials(current(game)) == {2: 1, 46: 1, 48: 1, 4: 120, 6: 2, 33: 0}
    assert_reply_covers_changes(before, current(game), reply)
    after = dump(game)
    game.kit.context.mutate("/api.Home/Login", b"", lambda tx: None)
    assert dump(game) == after


def test_the_tutorial_repair_stays_off_without_its_tables_and_in_the_media_account(game):
    clear(game, 3)
    change(game, lambda snapshot: snapshot.areas.add(areaId="area-main-002", clearQuestCount=1))
    (game.master / "Tutorial.json").unlink()
    before = dump(game)
    game.kit.reopen()
    game.kit.context.mutate("/api.Home/Login", b"", lambda tx: None)
    assert dump(game) == before
    game.kit.media_mode = True
    game.kit.reopen()
    assert "TutorialGates" not in {type(feature).__name__ for feature in game.kit.context.features}


@pytest.mark.parametrize("damage", (
    "area-count-only", "score-only", "missing-area", "duplicate-clear", "count-too-low", "negative-time", "future-time"))
def test_progress_that_contradicts_itself_is_refused_before_a_calculation(game, damage):
    clear(game, 1)
    edits = {
        "area-count-only": lambda s: s.quests.pop(),
        "score-only": lambda s: (setattr(s.quests[0], "lastClearedTime", 0), setattr(s.quests[0], "highestScore", 9)),
        "missing-area": lambda s: s.areas.pop(),
        "duplicate-clear": lambda s: s.quests.add(questId=QUESTS[0], lastClearedTime=NOW - 1),
        "count-too-low": lambda s: setattr(s.areas[0], "clearQuestCount", 0),
        "negative-time": lambda s: setattr(s.quests[0], "lastClearedTime", -1),
        "future-time": lambda s: setattr(s.quests[0], "lastClearedTime", NOW + 1)}
    change(game, edits[damage])
    refused(game, RpcCode.FAILED_PRECONDITION, QUESTS[1])


@pytest.mark.parametrize("field,value", (
    ("clearScore", "0"), ("QuestCharacterAdvantageId", "advantage"), ("ticketAmount", 1),
    ("dailyLimitCount", 1), ("moodType", 1), ("rankAdditionalRewardId", "reward-1"), ("achievedRankRewards", [{}]),
    ("liveSkipType", 4), ("areaId", "area-main-002")))
def test_a_quest_with_an_unrestored_rule_is_refused_before_a_calculation(game, field, value):
    game.rows["Quest"][0][field] = value
    rewrite(game, "Quest")
    refused(game, RpcCode.UNIMPLEMENTED, QUESTS[0])


def test_stored_replies_of_a_whole_area_survive_replays_and_a_restart(game):
    originals = [reply.SerializeToString() for reply in clear(game, 3)]
    game.engine.score = 30000
    for identity, quest in (("4", QUESTS[1]), ("5", QUESTS[2])):
        reply = call(game, identity, questId=quest)
        assert not reply.reward.clearRewards and reply.highestScore == 30000
    snapshot = current(game)
    assert (snapshot.areas[0].clearQuestCount, snapshot.areas[0].dailyClearCount) == (3, 5)
    assert [row.dailyClearCount for row in snapshot.quests] == [1, 2, 2]
    restart(game)
    after = dump(game)
    assert [call(game, str(index), questId=quest).SerializeToString()
            for index, quest in enumerate(QUESTS, 1)] == originals
    assert dump(game) == after


def test_a_reply_that_an_older_version_stored_is_returned_without_reading_it(game):
    request = game.schema.request_type(START)(questId=QUESTS[0], deckNumber=1, playCount=1,
                                              buddyDeckName="Saved unit").SerializeToString()
    expected = game.schema.response_type(START)(questId=QUESTS[0], highestScore=4321).SerializeToString() + b"\x80\x4b\x7b"
    game.state.mutate_feature("player", game.schema.fingerprint,
                              lambda view: FeatureChange(expected, seed=123456, started_time=NOW),
                              receipt=LiveReceipt(START, "99", hashlib.sha256(request).hexdigest(),
                                                  game.kit.context.catalog.version(), "live-v5"))
    before = dump(game)
    assert game.provider.handle(START, request, "99") == expected
    assert dump(game) == before and not game.engine.calls


def test_concurrent_clears_of_the_last_quest_complete_the_area_once(game):
    clear(game, 2)
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(lambda identity: call(game, identity, questId=QUESTS[2]), ("3", "3", "4")))
    assert results[0].SerializeToString() == results[1].SerializeToString() and len(game.engine.calls) == 4
    assert sum(bool(reply.reward.clearRewards) for reply in (results[0], results[2])) == 1
    assert (current(game).areas[0].clearQuestCount, current(game).areas[0].dailyClearCount) == (3, 4)


def offered(game, app):
    """The quests that both lists call playable; the client reads either of them."""
    lists = [game.kit.send(app, "/api.Quest/Top").mainAreaGroups, game.kit.send(app, "/api.Quest/ListMain").areaGroups]
    first, second = ([row.questId for group in groups for area in group.areas for row in area.quests if row.isPlayable]
                     for groups in lists)
    assert first == second
    return first


def test_the_quest_lists_start_at_the_area_with_the_next_uncleared_quest(game):
    """The client opens its area list on the first area with a playable quest."""
    game.engine.score = 20000
    app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    assert offered(game, app) == list(QUESTS)
    for count, expected in ((1, QUESTS), (2, QUESTS), (3, ROUTE[3:4]), (4, ROUTE[4:5]), (5, ROUTE[5:6])):
        call(game, str(count), questId=ROUTE[count - 1])
        assert offered(game, app) == list(expected), count
    # Area 5 waits for manager level 8 and no other quest is new, so everything can be replayed.
    call(game, "6", questId=ROUTE[5])
    level(game, 7)
    assert offered(game, app) == ROUTE[:6]
    level(game, 8)
    assert offered(game, app) == ROUTE[6:7]
    for number in (7, 8):
        call(game, str(number), questId=ROUTE[number - 1])
    assert offered(game, app) == ROUTE[8:]
    for number in (9, 10):
        call(game, str(number), questId=ROUTE[number - 1])
    assert offered(game, app) == ROUTE  # Everything is cleared.


def test_a_feature_replaces_its_own_part_of_the_live_menu(game):
    app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    plain = game.kit.send(app, "/api.Quest/Top")

    class Tower(Feature):
        def fill_live_menu(self, top, snapshot):
            assert snapshot.user.name == "Local manager"
            top.currentTowerQuestId, top.isTowerTopUnlocked = "floor", True
            top.pvpInfo.latestPvpSeason.endTime = 5
    context = app.features.context
    context.features = (*context.features, Tower(context))
    top = game.kit.send(app, "/api.Quest/Top")
    assert (top.currentTowerQuestId, top.isTowerTopUnlocked, top.pvpInfo.latestPvpSeason.endTime) == ("floor", True, 5)
    assert top.mainAreaGroups == plain.mainAreaGroups and not plain.isTowerTopUnlocked


def test_the_live_badge_shows_while_an_offered_quest_waits_for_its_first_clear(game):
    app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    badge = lambda server=app: game.kit.send(server, "/api.Home/Enter").isUnclearedPlayableQuest
    # Without the switch the badge would lead to a button that is refused.
    assert badge() is True and badge(game.kit.application()) is False
    clear(game, 6)
    level(game, 7)
    assert offered(game, app) and badge() is False  # Only replays until manager level 8.
    level(game, 8)
    assert badge() is True
    for number in (7, 8, 9):
        call(game, str(number), questId=ROUTE[number - 1])
    assert badge() is True  # The battle is left.
    call(game, "10", questId=BATTLE)
    assert badge() is False


def test_areas_that_are_only_marked_as_cleared_light_no_live_badge(game):
    """The media account counts clears of an area without the quest rows."""
    change(game, lambda snapshot: [snapshot.areas.add(areaId=f"area-main-{number:03}", clearQuestCount=count)
                                   for number, count in ((1, 3), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 2))])
    home = game.schema.response_type("/api.Home/Enter")()
    game.provider.fill_home(home, current(game))
    assert home.isUnclearedPlayableQuest is False


def test_quest_start_accepts_every_offered_quest_and_any_replay(game):
    clear(game, 4)
    app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    assert offered(game, app) == ROUTE[4:5]
    for quest in ROUTE[5:]:
        refused(game, RpcCode.FAILED_PRECONDITION, quest, "not open yet")
    for number, quest in enumerate(ROUTE[:5], 100):
        assert game.kit.send(app, START, str(number), questId=quest, deckNumber=1, playCount=1).result.cleared


def before_the_battle(game):
    clear(game, 6)
    level(game, 8)
    for number in (7, 8, 9):
        call(game, str(number), questId=ROUTE[number - 1])
    game.engine.calls.clear()


def test_a_battle_is_won_only_with_the_higher_score_and_pays_like_every_first_clear(game):
    before_the_battle(game)
    before = game.state.snapshot("player")
    for identity, score in (("20", 3999), ("21", 4000)):  # A tie is a loss.
        game.engine.score = score
        lost = call(game, identity, questId=BATTLE)
        assert not lost.result.cleared and lost.result.detailLogId == BATTLE and not lost.reward.ListFields()
        assert game.state.snapshot("player") == before
    game.engine.score, before = 4001, current(game)
    won, after = call(game, "22", questId=BATTLE), current(game)
    assert won.result.cleared and [user.userResult.score for user in won.result.userInfos] == [4001, 4000]
    assert [(row.rankType, row.thresholdScore) for row in won.rankPatterns] == [(3, 0), (2, 0), (1, 0)]
    assert [(row.resourceId, row.amountI64) for row in won.reward.clearRewards] == [("item-card_enhance", 7)]
    assert won.highestScore == 4001 and after.areas[-1].clearQuestCount == 2
    assert_reply_covers_changes(before, after, won)
    assert call(game, "22", questId=BATTLE) == won and len(game.engine.calls) == 3


def test_the_rival_stands_in_lanes_six_to_ten_with_everything_the_client_draws(game):
    before_the_battle(game)
    player, rival = call(game, "20", questId=BATTLE).result.userInfos
    assert (rival.index, rival.isNpc, rival.name, rival.emblemId, rival.userId) == (2, True, live_opponents.NAME, "", "")
    assert [(card.index, card.cardId, card.level, card.rarity) for card in rival.userDeck.cards] == [
        (6, "card-b-3", 3, 3), (7, "card-c-3", 3, 3), (8, "card-d-3", 3, 3), (9, "card-e-3", 3, 3), (10, "card-a-5", 3, 5)]
    assert [(card.displayCharacterId, card.displayCostumeId, card.displayHairId) for card in rival.userDeck.cards][:2] == [
        ("char-b", "cos-b-live", "hair-b-live"), ("char-c", "cos-c-live", "hair-c-live")]
    # Difficulty 1 lies before the curve: card level 3 gives 350 * 400 / 1000 * 1.1 = 154 vocal, and 350 more.
    assert (rival.userDeck.cards[0].vocal, rival.userDeck.cards[0].stamina) == (504, 1103)
    assert {(card.mental, card.technique) for card in rival.userDeck.cards} == {(130, 130)}
    assert [(skill.index, skill.skillId, skill.skillLevel, skill.possessionType)
            for skill in rival.userDeck.cards[0].skills] == [(1, "skill-1", 1, 1)]
    facts = game.engine.calls[0]["cards"]
    assert [row["index"] for row in facts] == list(range(1, 11))
    assert facts[9] == {"index": 10, "character_id": "char-a", "group_id": "group-1", "type": 2, "attribute": 2,
                        "light_fans": 30, "middle_fans": 20, "heavy_fans": 10}
    assert [card.cardId for card in player.userDeck.cards] == [f"card-{name}-3" for name in "abcde"]


@pytest.mark.parametrize("mutation", (
    lambda rival: setattr(rival, "isNpc", False), lambda rival: setattr(rival, "index", 3),
    lambda rival: setattr(rival, "name", "Another"), lambda rival: setattr(rival.userDeck.cards[0], "index", 1),
    lambda rival: setattr(rival.userResult.cardResults[0], "totalScore", 1),
    lambda rival: setattr(rival.userResult, "score", 5001), lambda rival: rival.ClearField("userResult")))
def test_a_battle_result_with_another_rival_is_not_settled(game, mutation):
    before_the_battle(game)
    game.engine.mutation = lambda result: mutation(result.userInfos[1])
    before = dump(game)
    with pytest.raises(RpcFailure) as failure:
        call(game, "20", questId=BATTLE)
    assert failure.value.code == RpcCode.INTERNAL and dump(game) == before


def test_both_quest_lists_show_the_rival_of_a_locked_and_of_a_cleared_battle(game):
    def rivals():
        app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
        groups = (game.kit.send(app, "/api.Quest/Top").mainAreaGroups, game.kit.send(app, "/api.Quest/ListMain").areaGroups)
        return [{row.questId: (row.cleared, row.opponentInfo) for group in side for area in group.areas for row in area.quests
                 if row.HasField("opponentInfo")} for side in groups]
    locked = rivals()
    assert locked[0] == locked[1] and list(locked[0]) == [BATTLE]
    cleared, info = locked[0][BATTLE]
    assert not cleared and (info.name, info.managerLevel) == (live_opponents.NAME, 9)
    assert [(row.position, row.cardId, row.level, row.rarity, row.lightFanAmount, row.middleFanAmount, row.heavyFanAmount,
             row.evolutionLevel) for row in info.cardInfos][3:] == [
        (4, "card-e-3", 3, 3, 30, 20, 10, 0), (5, "card-a-5", 3, 5, 30, 20, 10, 0)]
    before_the_battle(game)
    call(game, "20", questId=BATTLE)
    assert rivals()[0][BATTLE] == (True, info)


def test_a_battle_needs_a_known_rival_and_no_clear_score(game, monkeypatch):
    before_the_battle(game)
    battle = next(row for row in game.rows["Quest"] if row["id"] == BATTLE)
    battle["clearScore"] = "1"
    rewrite(game, "Quest")
    refused(game, RpcCode.UNIMPLEMENTED, BATTLE, "a rule that is not restored")
    battle["clearScore"] = "0"
    rewrite(game, "Quest")
    monkeypatch.setattr(live_opponents, "_UNITS", {})
    refused(game, RpcCode.UNIMPLEMENTED, BATTLE, "a rule that is not restored")
