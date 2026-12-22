"""Order, conditions and completion of the six playable main areas."""
from concurrent.futures import ThreadPoolExecutor
import hashlib

import pytest

from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import assert_reply_covers_changes
from main_live_kit import NOW, QUESTS, START, call, change, current, dump, game, restart, rewrite

ROUTE = [*QUESTS, *(f"qt-main-1-{number:03}-01" for number in range(2, 8))]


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


def test_area_five_opens_at_its_manager_level_and_area_seven_is_not_supported(game):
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
    level(game, 90)
    refused(game, RpcCode.UNIMPLEMENTED, ROUTE[8], "only main areas 1 to 6")


def test_functions_that_open_unrestored_get_finished_tutorials_with_the_clear(game):
    expected = {3: {}, 4: {2: 1, 46: 1, 48: 1}, 5: {4: 1}, 6: {6: 2}, 7: {8: 2, 12: 1}, 8: {9: 2, 16: 1}}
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


def test_accounts_that_are_already_past_an_area_are_repaired_by_their_next_action(game):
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
    assert "MainLiveRules" not in {type(feature).__name__ for feature in game.kit.context.features}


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
    ("clearScore", "0"), ("liveBonusGroupId", "bonus"), ("QuestCharacterAdvantageId", "advantage"), ("ticketAmount", 1),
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
        assert not reply.reward.clearRewards and not reply.reward.rewardCards and reply.highestScore == 30000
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
    game.state.mutate_main_live_snapshot("player", game.schema.fingerprint, "99", hashlib.sha256(request).hexdigest(),
                                         START, game.kit.context.catalog.version(), "live-v5",
                                         lambda raw: (raw, expected, 123456, NOW))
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
    assert offered(game, app) == ROUTE[:8]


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
    for number in (7, 8):
        call(game, str(number), questId=ROUTE[number - 1])
    assert badge() is False  # Area 7 is open but not restored.


def test_areas_that_are_only_marked_as_cleared_light_no_live_badge(game):
    """The media account counts clears of an area without the quest rows."""
    change(game, lambda snapshot: [snapshot.areas.add(areaId=f"area-main-{number:03}", clearQuestCount=count)
                                   for number, count in ((1, 3), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1))])
    home = game.schema.response_type("/api.Home/Enter")()
    game.provider.fill_home(home, current(game))
    assert home.isUnclearedPlayableQuest is False


def test_quest_start_accepts_every_offered_quest_and_any_replay(game):
    clear(game, 4)
    app = game.kit.application(experimental_main_live=True, live_engine=game.engine)
    assert offered(game, app) == ROUTE[4:5]
    for quest in ROUTE[5:]:
        refused(game, RpcCode.UNIMPLEMENTED if quest == ROUTE[8] else RpcCode.FAILED_PRECONDITION, quest)
    for number, quest in enumerate(ROUTE[:5], 100):
        assert game.kit.send(app, START, str(number), questId=quest, deckNumber=1, playCount=1).result.cleared
