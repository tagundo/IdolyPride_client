"""VENUS Tower and EX towers: one floor at a time, paid once, with autoplay, battles and the ranking of one."""
import pytest

from idoly_local import tower_live
from idoly_local.live_opponents import NAME
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.tower_live import TowerLives, check_units
from feature_kit import DAY, assert_reply_covers_changes, quiet
from main_live_kit import IDOLS, NOW, call, change, current, decode, dump, game, provider, restart, rewrite

RANKING, TOP, LIST, TOWER_TOP, HOME = ("/api.Quest/ListTowerRanking", "/api.Quest/Top", "/api.Quest/ListTower",
                                       "/api.Quest/TowerTop", "/api.Home/Enter")
CLOSED, CURRENT = "this tower is not open yet", "only the current floor"


def floor(number, area="tower"):
    return f"qt-{area}-{number:03}"


@pytest.fixture
def tower(game):
    """The account after area 6."""
    def edit(snapshot):
        snapshot.user.managerLevel, snapshot.user.managerExp = 8, 70
        for area in game.rows["Area"]:
            if area["type"] == 1 and area["order"] < 7:
                snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]), lastClearedTime=NOW - 9 * DAY)
                for quest in area["questIds"]:
                    snapshot.quests.add(questId=quest, lastClearedTime=NOW - 9 * DAY)
    change(game, edit)
    reopen(game)
    return game


def reopen(game):
    game.app = game.kit.application(experimental_main_live=True, live_engine=game.engine)


def send(game, path, **fields):
    return game.kit.send(game.app, path, **fields)


def refused(game, code, detail, identity="999", **values):
    before, calls = dump(game), len(game.engine.calls)
    with pytest.raises(RpcFailure) as failure:
        call(game, identity, **values)
    assert failure.value.code == code and detail in failure.value.details, failure.value
    assert dump(game) == before and len(game.engine.calls) == calls


def climb(game, last, area="tower", first=1):
    """Clear every floor up to ``last``, each with a request identity of its own."""
    for number in range(first, last + 1):
        identity = {"tower": 1000, "ex-tower-1": 2000, "ex-tower-2": 3000}[area] + number
        assert call(game, str(identity), questId=floor(number, area), isAuto=True).result.cleared


def shown(info):
    """The floors of a list: C for a cleared one, P for the one to play, a dash for the others."""
    return "".join("C" if row.cleared else "P" if row.isPlayable else "-" for row in info.quests)


def test_a_floor_pays_once_and_is_never_played_again(tower):
    before = current(tower)
    reply, after = call(tower, questId=floor(1)), current(tower)
    assert reply.result.cleared and reply.result.detailLogId == floor(1)
    # The coins of an EX tower have an identity in the master, which the game does not know.
    assert [(row.resourceType, row.resourceId, row.amountI64) for row in reply.reward.clearRewards] == [(8, "", 100), (22, "", 10)]
    assert after.points[0].amount == before.points[0].amount + 100
    assert after.hierarchy.currentFixedPoint == before.hierarchy.currentFixedPoint + 10 == 10
    assert (reply.hierarchyChangeInfo.addHierarchyPoint, after.user.managerExp) == (10, before.user.managerExp + 20)
    assert [(row.rankType, row.plus, row.thresholdScore) for row in reply.rankPatterns] == [(3, 0, 1200), (2, 0, 1000), (1, 0, 0)]
    assert (reply.rankType, reply.rankPlus, reply.highestScore, reply.highestRank) == (0, 0, 5000, 0)
    quest, area = after.quests[-1], after.areas[-1]
    assert (quest.questId, quest.lastClearedTime, quest.highestScore, quest.highestScoreRank) == (floor(1), NOW, 5000, 0)
    assert (area.areaId, area.clearQuestCount, area.lastClearedTime) == ("tower", 1, NOW)
    # The song, its mastery and new fans come as with every clear, but the idols of the main areas stay.
    assert [row.musicId for row in after.musics] == ["music-1"] and len(after.characterMusics) == 5
    assert list(after.user.questMainAreaLastClearCharacterIds) == list(before.user.questMainAreaLastClearCharacterIds)
    assert after.cards == before.cards and {row.exp for row in reply.reward.rewardCards} == {0}
    assert_reply_covers_changes(before, after, reply)
    # A lost reply comes again as it was; nothing else can repeat a clear.
    settled = dump(tower)
    assert call(tower, questId=floor(1)) == reply and dump(tower) == settled
    refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(1))
    refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(1), isAuto=True)
    refused(tower, RpcCode.INVALID_ARGUMENT, "already used", "1", questId=floor(1), isAuto=True)
    restart(tower)
    assert call(tower, questId=floor(1)) == reply and dump(tower) == settled


def test_a_clock_that_is_moved_back_neither_repeats_nor_opens_a_floor(tower):
    climb(tower, 2)
    tower.kit.now -= 3 * DAY
    refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(1))
    refused(tower, RpcCode.FAILED_PRECONDITION, "ahead of the local clock", questId=floor(3))
    tower.kit.now += 3 * DAY
    assert call(tower, "7", questId=floor(3)).result.cleared


def test_only_the_current_floor_can_be_played_and_a_loss_changes_nothing(tower):
    for number in (2, 9, 10):
        refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(number))
    climb(tower, 1)
    refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(3))
    tower.engine.score, before = 999, (tower.state.snapshot("player"), tower.kit.context.document("tower"))
    lost = call(tower, "7", questId=floor(2), isAuto=True)
    assert not lost.result.cleared and not lost.reward.ListFields()
    assert (tower.state.snapshot("player"), tower.kit.context.document("tower")) == before
    tower.engine.score = 1000
    climb(tower, 2, first=2)


@pytest.mark.parametrize("values", (
    {"playCount": 2}, {"useDailyTicket": True}, {"playCount": 2, "isAuto": True},
    {"userBuddyDeckPositions": [{"position": 1, "cardId": "card-a-3"}]}))
def test_a_tower_accepts_autoplay_and_nothing_else_besides_one_play(tower, values):
    refused(tower, RpcCode.UNIMPLEMENTED, "only one ordinary play", questId=floor(1), **values)


def test_autoplay_belongs_to_the_towers_alone(tower):
    for quest in ("qt-main-1-001-01", "daily-gold-1", "nobody"):
        refused(tower, RpcCode.UNIMPLEMENTED, "only one ordinary play", questId=quest, isAuto=True)


def test_the_tower_waits_for_area_6_although_the_list_shows_its_first_floor(tower):
    change(tower, lambda snapshot: setattr(snapshot.areas[-1], "clearQuestCount", 0))
    menu = send(tower, TOP)
    # Both official captures show the floor as playable; the game locks the button by itself.
    assert (shown(menu.towerArea), menu.towerArea.unlocked, menu.currentTowerQuestId) == ("P----", True, floor(1))
    refused(tower, RpcCode.FAILED_PRECONDITION, CLOSED, questId=floor(1))


def test_the_lists_grow_by_pages_of_five_and_agree_everywhere(tower):
    expected = {0: "P----", 1: "CP---", 4: "CCCCP", 5: "CCCCCP---", 8: "CCCCCCCCP", 9: "C" * 9}
    for number in range(10):
        if number:
            climb(tower, number, first=number)
        menu, listed, top = send(tower, TOP), send(tower, LIST), send(tower, TOWER_TOP)
        info = menu.towerArea
        assert info == listed.area == top.towerArea.area and info.unlocked and info.areaId == "tower"
        assert shown(info) == expected.get(number, shown(info)) and [row.questId for row in info.quests] == [
            floor(row) for row in range(1, len(info.quests) + 1)]
        # The tenth floor has not opened yet, so the ninth stays the current one.
        assert (menu.currentTowerQuestId == top.towerArea.currentTowerQuestId == send(tower, HOME).currentTowerQuestId
                == floor(min(number + 1, 9)))
        assert not any(row.highestScore or row.rankType or row.playableCount for row in info.quests)
        assert menu.isTowerTopUnlocked is (number >= 7) and listed.HasField("commonResponse")
        assert top.hierarchyNotiInfo == menu.hierarchyNotiInfo
    # Nothing is left to play, also not the last floor again.
    assert not any(row.isPlayable for row in send(tower, LIST).area.quests)
    for number in (9, 10):
        refused(tower, RpcCode.FAILED_PRECONDITION, CURRENT, questId=floor(number))
    tower.kit.now += 9 * DAY
    assert shown(send(tower, LIST).area) == "C" * 9 + "P" and call(tower, "7", questId=floor(10)).result.cleared


def test_a_battle_floor_shows_its_opponent_in_every_list_and_a_tie_is_a_loss(tower):
    climb(tower, 4)
    assert not any(row.HasField("opponentInfo") for row in send(tower, LIST).area.quests)
    climb(tower, 5, first=5)
    for info in (send(tower, TOP).towerArea, send(tower, LIST).area, send(tower, TOWER_TOP).towerArea.area):
        rival = info.quests[5].opponentInfo
        assert (rival.name, rival.managerLevel, len(rival.cardInfos)) == (NAME, 9, 5)
        assert not any(row.HasField("opponentInfo") for index, row in enumerate(info.quests) if index != 5)
    tower.engine.score = tower.engine.rival = 4000
    assert not call(tower, "7", questId=floor(6)).result.cleared
    tower.engine.score = 4001
    won = call(tower, "8", questId=floor(6))
    assert won.result.cleared and [row.isNpc for row in won.result.userInfos] == [False, True]
    assert [row.thresholdScore for row in won.rankPatterns] == [0, 0, 0]


def test_ex_towers_appear_and_open_by_their_conditions(tower):
    refused(tower, RpcCode.FAILED_PRECONDITION, CLOSED, questId=floor(1, "ex-tower-1"))
    climb(tower, 6)
    assert not send(tower, TOWER_TOP).subTowerAreas
    climb(tower, 7, first=7)
    areas = lambda: [(row.area.areaId, row.area.unlocked, shown(row.area), row.currentTowerQuestId)
                     for row in send(tower, TOWER_TOP).subTowerAreas]
    # The second one is visible but closed, and its floors have a condition of their own. The special one is over.
    assert areas() == [("ex-tower-2", False, "-----", floor(1, "ex-tower-2")), ("ex-tower-1", True, "P-", floor(1, "ex-tower-1"))]
    for quest in (floor(1, "ex-tower-2"), floor(1, "ex-tower-over")):
        refused(tower, RpcCode.FAILED_PRECONDITION, CLOSED, questId=quest)
    climb(tower, 8, first=8)
    climb(tower, 2, "ex-tower-1")
    assert areas() == [("ex-tower-2", True, "P----", floor(1, "ex-tower-2")), ("ex-tower-1", True, "CC", floor(2, "ex-tower-1"))]
    climb(tower, 5, "ex-tower-2")
    assert areas()[0] == ("ex-tower-2", True, "CCCCCP", floor(6, "ex-tower-2"))
    # The favoured idol is known to the calculator, and only on the floors that favour it.
    favoured = {decode(tower.schema, "master.Quest", row["proto"]["Quest"][0]).id: [
        card.get("character_advantage_permil") for card in row["cards"]] for row in tower.engine.calls}
    assert favoured[floor(1, "ex-tower-1")] == [1250, None, None, None, None] and favoured[floor(1, "ex-tower-2")] == [None] * 5


def test_the_ranking_holds_only_the_player_with_the_unit_of_the_last_clear(tower):
    ranking = lambda area="tower": send(tower, RANKING, areaId=area)
    empty = ranking()
    assert (empty.selfHighestRank, empty.selfQuestId, empty.totalQuestNum, len(empty.ranks)) == (0, "", 9, 0)
    climb(tower, 2)
    reply, snapshot = ranking(), current(tower)
    assert (reply.selfHighestRank, reply.selfQuestId, reply.totalQuestNum) == (1, floor(2), 9)
    row, = reply.ranks
    assert (row.rank, row.questId, row.userName, row.deckName, row.userId) == (
        1, floor(2), "Local manager", "Saved unit", snapshot.userPublic.publicUserId)
    assert [(card.position, card.cardId, card.level, card.rarity) for card in row.cards] == [
        (index, f"card-{name}-3", 1, 3) for index, name in enumerate(IDOLS, 1)]
    assert ranking("ex-tower-1").totalQuestNum == 2 and not ranking("ex-tower-1").ranks
    # A floor whose unit nobody recorded has no row, and the unit of a lower floor does not take its place.
    change(tower, lambda snapshot: (snapshot.quests.add(questId=floor(3), lastClearedTime=NOW),
                                    setattr(snapshot.areas[-1], "clearQuestCount", 3)))
    assert (ranking().selfQuestId, ranking().selfHighestRank, len(ranking().ranks)) == (floor(3), 0, 0)
    for area in ("area-main-001", "nobody", ""):
        tower.kit.refused(RpcCode.INVALID_ARGUMENT, tower.kit.rpc, RANKING, areaId=area)


def test_an_imported_account_goes_on_where_it_stood_without_an_invented_unit(tower):
    def imported(snapshot):
        snapshot.areas.add(areaId="tower", clearQuestCount=3, lastClearedTime=NOW - DAY)
        for number in range(1, 4):
            snapshot.quests.add(questId=floor(number), lastClearedTime=NOW - DAY, highestScore=9000, highestScoreTime=NOW - DAY)
        snapshot.quests.add(questId=floor(4))  # The official server saves a lost floor like this.
    change(tower, imported)
    assert shown(send(tower, LIST).area) == "CCCP-"
    reply = send(tower, RANKING, areaId="tower")
    assert (reply.selfHighestRank, reply.selfQuestId, len(reply.ranks)) == (0, floor(3), 0)
    assert call(tower, "7", questId=floor(4)).result.cleared and current(tower).areas[-1].clearQuestCount == 4
    assert [row.questId for row in current(tower).quests].count(floor(4)) == 1


def test_progress_that_contradicts_itself_is_refused(tower):
    change(tower, lambda snapshot: snapshot.areas.add(areaId="tower", clearQuestCount=1))
    refused(tower, RpcCode.FAILED_PRECONDITION, "area clear count disagrees", questId=floor(1))


def test_towers_need_the_switch_and_stay_out_of_the_media_account(tower):
    off = tower.kit.application()
    menu = tower.kit.send(off, TOP)
    assert not any(row.isPlayable for row in menu.towerArea.quests) and menu.currentTowerQuestId == floor(1)
    assert not tower.kit.send(off, HOME).currentTowerQuestId
    features = [app.features.context.feature(TowerLives) for app in (off, tower.app)]
    assert [(set(row.tutorials), set(row.areas)) for row in features] == [(set(), set()), ({9}, {4, 5})]
    assert tower_live.resolve(off.features.context, floor(1)) is None
    assert features[0].handle(RANKING, b"", None) is None
    tower.kit.media_mode = True
    tower.provider = provider(tower, tower.engine)
    refused(tower, RpcCode.UNIMPLEMENTED, "this kind of quest", questId=floor(1))


def test_the_menu_still_opens_with_older_server_data(tower):
    climb(tower, 7)
    (tower.master / "!version.txt").write_text("older")  # The embedded tables belong to one version.
    reopen(tower)
    menu = send(tower, TOP)
    assert shown(menu.towerArea) == "C" * 7 + "P-" and not menu.isTowerTopUnlocked and menu.contestArea.quests
    assert send(tower, HOME).currentTowerQuestId == floor(8)


def test_the_tutorial_of_the_tower_waits_for_the_player(tower, monkeypatch):
    quiet(monkeypatch, TowerLives)
    steps = lambda: {row.tutorialType: row.step for row in current(tower).tutorials}
    climb(tower, 1)
    assert 9 not in steps() and steps()[6] == 2  # High-score lives count as not restored here.
    for step in (1, 2):
        tower.kit.send(tower.app, "/api.Tutorial/Progress", type=9, step=step)
    climb(tower, 2, first=2)
    assert steps()[9] == 2


@pytest.mark.parametrize("field,value", (("moodType", 1), ("rankSRewardId", "reward-1"), ("liveSkipType", 4), ("clearScore", "0")))
def test_a_floor_with_an_unknown_rule_is_refused(tower, field, value):
    next(row for row in tower.rows["Quest"] if row["id"] == floor(1))[field] = value
    rewrite(tower, "Quest")
    refused(tower, RpcCode.UNIMPLEMENTED, "a rule that is not restored", questId=floor(1))


def test_unreadable_units_are_refused_with_the_document(tower):
    climb(tower, 1)
    good = tower.kit.context.document("tower")
    check_units(good)
    unit = good["units"]["tower"]
    for broken in ({}, {"version": 2, "units": {}}, {"version": 1, "units": []}, {"version": 1, "units": {"tower": None}},
                   {"version": 1, "units": {"tower": {**unit, "quest": 1}}},
                   {"version": 1, "units": {"tower": {**unit, "cards": [["card-a-3", "1", 3, 0]]}}}):
        with pytest.raises(ValueError):
            check_units(broken)
