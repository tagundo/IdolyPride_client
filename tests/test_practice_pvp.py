"""VENUS battle against practice units: small hand-written masters with a scripted calculator.

test_practice_pvp_native.py plays with the original masters and the real one.
"""
import pytest

from feature_kit import DAY, HOUR, Kit, assert_reply_covers_changes, quiet
from idoly_local import live_opponents, live_prepare, practice_pvp
from idoly_local.account_manager import AccountManager
from idoly_local.client_errors import ClientError
from idoly_local.live_opponents import Rival
from idoly_local.practice_pvp import PracticeBattles, Season, check_pvp, next_level, rating_change
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.state import State
from main_live_kit import IDOLS, Calculator, tables, unit_account

TOP, OPPONENTS, RANKING, ASSETS, START = ("/api.Pvp/" + name for name in (
    "Top", "ListOpponent", "ListRanking", "ListAsset", "Start"))
LOG, HOME, MENU = "/api.Quest/OutputLiveResultDetailLog", "/api.Home/Enter", "/api.Quest/Top"
FIRST = 1_789_311_600_000  # 2026-09-14 00:00 JST, the captured start of season 180.
NOW = FIRST + 100 * DAY + 12 * HOUR  # Noon of the first day of season 190.
SEASON = "pvp-season-local-190"
BATTLES = {
    "qt-main-1-006-01": Rival(20, 20, (200, 40, 20), tuple((f"card-{name}-3", 3) for name in IDOLS)),
    "qt-main-1-007-04": Rival(60, 50, (2000, 400, 200), tuple((f"card-{name}-3", stars) for name, stars in zip("bcdea", (5, 5, 4, 4, 4)))),
}
LANES = {f"position{lane}AttributeType": 2 for lane in range(1, 6)}


def rows():
    result = tables()
    result["Quest"] = [{**row, **LANES} if row["id"].startswith("qt-main") else row for row in result["Quest"]]
    result["FunctionLock"] = [{"type": 7, "unlockConditionId": "cd-open", "requiredManagerLevel": 0}]
    result["Condition"] += [{"id": "cd-open", "settings": [{"clearArea": {"areaId": "area-main-001"}}]},
                            {"id": "cd-is_pvp_open", "settings": [{"pvpOpen": {"isPvpOpen": True}}]},
                            {"id": "cd-closed", "settings": [{"pvpOpen": {"isPvpOpen": False}}]}]
    result["QuestPressure"].append({"id": "pressure-of-battles", "weightPermil": 1})
    result["Item"].append({"id": "item-pvp_ticket", "type": 2005, "value": 1, "salePrice": 0, "description": ""})
    result["Tutorial"].append({"type": 7, "stepInfo": [{"step": 1}, {"step": 2}]})
    result["Mission"] = [
        {"id": f"ms-daily-{kind}", "categoryType": 1, "missionType": kind, "targetIds": [], "viewConditionId": condition,
         "progresses": [{"threshold": "3", "rewardSetId": "rd_auto;gold;;1"}], "eventMissionId": "", "order": 1, "companyEnjoyCharacterId": "",
         "companyEnjoyCharacterMissionCategoryType": 0, "companyTrustMissionCategoryType": 0}
        for kind, condition in ((45, "cd-is_pvp_open"), (8, ""))]
    return result


def account(snapshot):
    unit_account(snapshot)
    snapshot.areas.add(areaId="area-main-001", clearQuestCount=3, lastClearedTime=1)
    for number in (1, 2, 3):
        snapshot.quests.add(questId=f"qt-main-1-001-0{number}", lastClearedTime=1)
    snapshot.items.add(itemId="item-pvp_ticket", amount=4)


class Game(Kit):
    """An account that may battle, and a calculator with chosen scores."""

    def __init__(self, tmp_path, edit=account, **options):
        self.engine = None
        super().__init__(tmp_path, tables=rows(), edit=edit, now=NOW, **options)
        self.engine, self.requests = Calculator(self.schema), 0
        self.reopen()

        def grow(tx):
            for card in tx.snapshot.cards:
                card.totalExp = self.context.cards.levels[25]
                self.context.cards.apply(card, 0)
        self.mutate(grow)

    def reopen(self):
        super().reopen()
        self.context.live_engine = self.engine

    @property
    def battles(self):
        return self.context.feature(PracticeBattles)

    @property
    def document(self):
        return self.context.document("pvp")

    def start(self, choice=1, won=True, request_id=None, top=None, **fields):
        top = top or self.rpc(TOP)
        self.engine.score, self.engine.rival = (5000, 4000) if won else (4000, 5000)
        self.requests += 1
        values = {"pvpSeasonId": top.topResult.pvpSeason.id, "opponentId": top.opponentInfos[choice].opponentId, "deckNumber": 1}
        return self.rpc(START, request_id=request_id or str(100 + self.requests), **{**values, **fields})


@pytest.fixture(autouse=True)
def small_world(monkeypatch):
    monkeypatch.setattr(live_prepare, "require_master_cohort", lambda *_: None)
    monkeypatch.setattr(live_opponents, "rival", BATTLES.get)
    monkeypatch.setattr(practice_pvp, "PRESSURE", "pressure-of-battles")


@pytest.fixture
def game(tmp_path, monkeypatch):
    quiet(monkeypatch, PracticeBattles)
    return Game(tmp_path)


def points(snapshot, kind):
    return next((row.amount for row in snapshot.points if row.pointType == kind), 0)


# --- What the screens read ------------------------------------------------------------------------


def test_the_list_shows_a_season_a_stage_and_three_practice_units(game):
    top = game.rpc(TOP)
    result, season = top.topResult, top.topResult.pvpSeason
    assert (season.id, season.name, season.challengeCount) == (SEASON, "190", 3)
    assert season.startTime == FIRST + 100 * DAY and season.nextStartTime - season.startTime == 10 * DAY
    assert season.endTime == season.aggregateEndTime == season.nextStartTime - 1
    assert (result.rank, result.userPvpSeason.point, result.userPvpSeason.challengeCount, result.pvpTicketAvailableAmount) == (0, 0, 3, 3)
    quest = result.pvpQuest
    assert quest.id == "pvp-quest-local-190" and quest.stageId == "stage" and quest.musicId == "music-1" and quest.liveSkipType == 2
    assert (quest.maxCapacity, quest.mentalThreshold, quest.questPressureId, quest.QuestAudienceAdvantageId) == (
        17500, 50, "pressure-of-battles", "audience")
    assert [getattr(quest, name) for name in LANES] == [2] * 5
    # The client takes both rewards of a row without a test for null. The second one has no contents.
    (reward,) = result.pvpRewards
    assert (reward.rankFrom, reward.challengeRewardId, reward.hierarchyVariablePoint) == (1, "rd_auto;pvp_medal;;50", 0)
    assert reward.rankingRewardId == practice_pvp._NOTHING
    assert len({row.opponentId for row in top.opponentInfos}) == 3 == len(top.opponentInfos)
    for row in top.opponentInfos:
        assert row.rank == 0  # The only sign by which the client writes "NPC".
        assert [card.position for card in row.cardInfos] == [1, 2, 3, 4, 5]
        assert len({card.cardId for card in row.cardInfos}) == 5 and all(card.level and card.rarity for card in row.cardInfos)
        assert row.point == row.managerLevel * practice_pvp.RATING_OF_LEVEL
    easy, even, hard = (row.managerLevel for row in top.opponentInfos)
    assert easy < even < hard


@pytest.mark.parametrize("language,words", [("ja", "練習ユニット"), ("ko", "연습 유닛"), ("en", "Practice Unit")])
def test_an_opponent_is_always_called_a_practice_unit(tmp_path, monkeypatch, language, words):
    quiet(monkeypatch, PracticeBattles)
    game = Game(tmp_path, runtime=RuntimeFacts(language=language))
    names = [row.name for row in game.rpc(TOP).opponentInfos]
    assert all(name.startswith(words) for name in names) and len(set(names)) == 3
    result = game.start().result
    assert result.userInfos[1].name == names[1] and result.userInfos[1].isNpc and not result.userInfos[1].userId


def test_before_its_area_only_the_live_menu_names_the_season(tmp_path, monkeypatch):
    """As in the public captures of accounts that had not cleared area 11."""
    quiet(monkeypatch, PracticeBattles)
    game = Game(tmp_path, edit=unit_account)
    app = game.application(live_engine=game.engine, experimental_main_live=True)
    menu = game.send(app, MENU).pvpInfo
    assert (menu.latestPvpSeason.id, menu.remainingChallengeCount, menu.rank) == (SEASON, 3, 0)
    assert not game.send(app, HOME).pvpInfo.HasField("latestPvpSeason")
    assert game.document is None  # Reading never writes.


def test_the_menus_follow_the_battles(game):
    app = game.application(live_engine=game.engine, experimental_main_live=True)
    assert game.send(app, MENU).pvpInfo.rank == 0 and game.send(app, HOME).pvpInfo.latestPvpSeason.id == SEASON
    game.start()
    menu, home = game.send(app, MENU).pvpInfo, game.send(app, HOME).pvpInfo
    assert (menu.rank, menu.remainingChallengeCount, home.remainingChallengeCount) == (1, 2, 2)


def test_everything_is_closed_before_its_area(tmp_path, monkeypatch):
    quiet(monkeypatch, PracticeBattles)
    game = Game(tmp_path, edit=unit_account)
    fields = {"pvpSeasonId": SEASON}
    game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, TOP)
    for path in (OPPONENTS, RANKING):
        game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, path, **fields)
    for path in (ASSETS, START):
        game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, path, request_id="1", opponentId="practice-unit-0-1", deckNumber=1, **fields)


def test_without_the_live_switch_nothing_is_answered_or_named(game):
    game.start()
    game.context.live_engine = None
    for path in (TOP, OPPONENTS, RANKING, ASSETS, START):
        assert game.routes.handle(path, b"", "9") is None
    assert not game.battles.tutorials and not game.battles.emits
    conditions, snapshot = game.context.conditions, game.snapshot()
    assert not conditions.satisfied("cd-is_pvp_open", snapshot, NOW) and not conditions.satisfied("cd-closed", snapshot, NOW)
    home, menu = game.schema.response_type(HOME)(), game.schema.response_type(MENU)()
    game.battles.fill_home(home, snapshot)
    game.battles.fill_live_menu(menu, snapshot)
    assert not home.HasField("pvpInfo") and not menu.HasField("pvpInfo")


def test_with_the_live_switch_a_season_is_open_every_day(game):
    conditions, snapshot = game.context.conditions, game.snapshot()
    for day in (0, 1, 8, 9, 10, 3650, -4000):
        now = NOW + day * DAY
        assert conditions.satisfied("cd-is_pvp_open", snapshot, now) and not conditions.satisfied("cd-closed", snapshot, now)
        season = Season.at(now)
        assert season.start_ms <= now < Season(season.number + 1).start_ms
    # The captured seasons.
    assert Season.at(FIRST) == (180,) and Season.at(FIRST - 1) == (179,) and Season.at(FIRST + 40 * DAY) == (184,)


def test_an_older_payload_names_nothing_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(live_opponents, "rival", {}.get)
    game = Game(tmp_path)
    assert not game.battles.tutorials and not game.battles.emits
    assert game.battles.answer("pvpOpen", game.snapshot(), NOW) is None
    # Not passed on: with the live switch on nobody looks at a private capture.
    assert "tables are missing" in game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, TOP).details


def test_the_looks_of_both_sides(game):
    opponent = game.rpc(TOP).opponentInfos[2]
    before = game.dump()
    reply = game.rpc(ASSETS, pvpSeasonId=SEASON, opponentId=opponent.opponentId, deckNumber=1)
    assert [row.characterId for row in reply.characterAssets] == ["char-" + name for name in IDOLS]
    owners = [game.context.cards.master(card.cardId)["characterId"] for card in opponent.cardInfos]
    assert [row.characterId for row in reply.opponentCharacterAssets] == owners
    assert all(row.costumeId.endswith("-live") and row.hairId for row in reply.opponentCharacterAssets)
    assert game.dump() == before
    game.refused(RpcCode.INVALID_ARGUMENT, game.rpc, ASSETS, pvpSeasonId=SEASON, opponentId=opponent.opponentId, deckNumber=9)


def test_the_opponents_stay_until_the_next_battle(game):
    first = game.rpc(TOP).opponentInfos
    listed = game.rpc(OPPONENTS, pvpSeasonId=SEASON).opponentInfos
    game.reopen()
    assert list(game.rpc(TOP).opponentInfos) == list(first) == list(listed)
    game.start()
    assert not {row.opponentId for row in game.rpc(TOP).opponentInfos} & {row.opponentId for row in first}


# --- Battles --------------------------------------------------------------------------------------


def test_a_won_battle_pays_medals_rate_and_mastery(game):
    before, top = game.snapshot(), game.rpc(TOP)
    reply = game.start()
    after = game.snapshot()
    assert reply.result.cleared and reply.result.detailLogId == "pvp-quest-local-190" and reply.result.isDisplayDetailAvailable
    assert [row.index for row in reply.result.userInfos[1].userDeck.cards] == [6, 7, 8, 9, 10]
    assert [(card.cardId, card.level) for card in reply.result.userInfos[1].userDeck.cards] == [
        (card.cardId, card.level) for card in top.opponentInfos[1].cardInfos]
    assert (reply.point, reply.addPoint, reply.rank) == (162, 162, 1)
    (medals,) = reply.challengeRewards
    assert (medals.resourceType, medals.amountI64, medals.beforeAmount, medals.afterAmount) == (9, 50, 0, 50)
    assert points(after, 6) == 50 and [row.musicId for row in after.musics] == ["music-1"]
    assert {row.characterId: row.masteryPoint for row in after.characterMusics} == {"char-" + name: 1 for name in IDOLS}
    assert [(row.resourceType, row.amount) for row in reply.musicMasteryRewards] == [(15, 10)] * 4
    # Neither profile: the client then leaves out the entrance of the managers, and nobody is invented.
    assert not reply.HasField("profile") and not reply.HasField("opponentProfile")
    assert_reply_covers_changes(before, after, reply)
    # No fans, card experience, manager level or VENUS points, and no main quest.
    assert after.characters == before.characters and after.cards == before.cards and after.quests == before.quests
    assert after.user == before.user and after.hierarchy == before.hierarchy and after.areas == before.areas


def test_a_lost_battle_pays_the_same_medals_and_nothing_of_the_song(game):
    before = game.snapshot()
    reply = game.start(won=False)
    after = game.snapshot()
    assert not reply.result.cleared and (reply.point, reply.addPoint, reply.rank) == (25, 25, 1)
    assert points(after, 6) == 50 and not reply.musicMasteryRewards
    assert after.musics == before.musics and after.characterMusics == before.characterMusics
    assert_reply_covers_changes(before, after, reply)


def test_missions_count_every_battle_and_every_win(game):
    for won in (True, False, True):
        game.start(won=won)
    progress = {row.missionId: row.progress for row in game.snapshot().missions}
    assert (progress["ms-daily-45"], progress["ms-daily-8"]) == (3, 2)


def test_the_battle_tells_missions_its_score_and_idols(game, monkeypatch):
    events = []
    monkeypatch.setattr(PracticeBattles, "settle", lambda self, tx: events.extend(tx.events))
    game.start(won=False)
    played = [event for event in events if event.name.startswith("pvp")]
    assert [(event.name, dict(event.values)) for event in played] == [
        ("pvp_play", {"count": 1, "score": 4000, "character_ids": tuple("char-" + name for name in IDOLS)})]
    events.clear()
    game.start()
    assert [event.name for event in events if event.name.startswith("pvp")] == ["pvp_win", "pvp_play"]


def test_an_exact_retry_returns_the_stored_reply(game):
    top = game.rpc(TOP)
    first = game.start(request_id="77", top=top)
    state, calls = game.dump(), len(game.engine.calls)
    game.engine.score = 1
    assert game.start(request_id="77", top=top).SerializeToString() == first.SerializeToString()
    assert game.dump() == state and len(game.engine.calls) == calls
    game.reopen()
    assert game.start(request_id="77", top=top).SerializeToString() == first.SerializeToString()
    game.refused(RpcCode.INVALID_ARGUMENT, game.start, request_id="77", top=top, isSkip=True)
    game.refused(RpcCode.INVALID_ARGUMENT, game.rpc, START, pvpSeasonId=SEASON, opponentId="practice-unit-1-1", deckNumber=1)  # No identity.


def test_stale_opponents_and_seasons_send_the_player_home(tmp_path, monkeypatch):
    quiet(monkeypatch, PracticeBattles)
    game = Game(tmp_path, runtime=RuntimeFacts(language="ko"))
    old = game.rpc(TOP)
    game.start(top=old)
    opponent = old.opponentInfos[0].opponentId
    for path, more in ((START, {"request_id": "8"}), (ASSETS, {})):
        refusal = game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, path, pvpSeasonId=SEASON, opponentId=opponent, deckNumber=1, **more)
        assert (refusal.error, refusal.action) == (ClientError.OPPONENT_NOT_FOUND, "home") and "상대" in refusal.message
    current = game.rpc(TOP).opponentInfos[0].opponentId
    game.now += 10 * DAY
    for path, more in ((START, {"request_id": "9"}), (ASSETS, {}), (RANKING, {}), (OPPONENTS, {})):
        fields = {"opponentId": current, "deckNumber": 1} if path in (START, ASSETS) else {}
        refusal = game.refused(RpcCode.FAILED_PRECONDITION, game.rpc, path, pvpSeasonId=SEASON, **fields, **more)
        assert (refusal.error, refusal.action) == (ClientError.PVP_SEASON_NOT_OPENED, "home") and "시즌" in refusal.message


def _broken(prepared):
    raise RpcFailure(RpcCode.INTERNAL, "The live library failed")


def test_a_failure_leaves_the_account_unchanged(game):
    top = game.rpc(TOP)
    game.refused(RpcCode.INVALID_ARGUMENT, game.start, top=top, deckNumber=7)
    game.engine.mutation = lambda result: setattr(result, "cleared", not result.cleared)
    game.refused(RpcCode.INTERNAL, game.start, top=top)
    game.engine.mutation = None
    game.engine.simulate, simulate = _broken, game.engine.simulate
    game.refused(RpcCode.INTERNAL, game.start, top=top)
    game.engine.simulate = simulate
    assert game.start(top=top).rank == 1


# --- Limits ---------------------------------------------------------------------------------------


def passes(game):
    return next(row.amount for row in game.snapshot().items if row.itemId == "item-pvp_ticket")


def test_three_free_battles_and_then_three_for_a_pass(game):
    for left in (2, 1, 0):
        game.start(usePvpTicket=left == 1)  # The flag alone never costs a pass.
        assert game.rpc(TOP).topResult.userPvpSeason.challengeCount == left
    assert passes(game) == 4
    game.refused(RpcCode.FAILED_PRECONDITION, game.start)
    for left in (2, 1, 0):
        reply = game.start(usePvpTicket=True)
        assert [(row.itemId, row.amount) for row in reply.commonResponse.updatedData.items] == [("item-pvp_ticket", left + 1)]
        assert game.rpc(TOP).topResult.pvpTicketAvailableAmount == left
    game.refused(RpcCode.FAILED_PRECONDITION, game.start, usePvpTicket=True)
    assert passes(game) == 1 and points(game.snapshot(), 6) == 300
    game.now += 12 * HOUR  # Midnight in Japan.
    top = game.rpc(TOP).topResult
    assert (top.userPvpSeason.challengeCount, top.pvpTicketAvailableAmount) == (3, 3)


def test_after_midnight_the_old_screen_does_not_waste_a_pass(game):
    for _ in range(3):
        game.start()
    top = game.rpc(TOP)
    game.now += 12 * HOUR
    game.start(top=top, usePvpTicket=True)
    assert passes(game) == 4 and game.rpc(TOP).topResult.userPvpSeason.challengeCount == 2


def test_no_battle_without_a_pass(tmp_path, monkeypatch):
    quiet(monkeypatch, PracticeBattles)

    def poor(snapshot):
        account(snapshot)
        snapshot.items[-1].amount = 0
    game = Game(tmp_path, edit=poor)
    for _ in range(3):
        game.start()
    game.refused(RpcCode.FAILED_PRECONDITION, game.start, usePvpTicket=True)


def test_a_clock_that_moves_back_pays_nothing_twice(game):
    for _ in range(3):
        game.start()
    point = game.document["point"]
    game.now -= DAY
    assert game.rpc(TOP).topResult.userPvpSeason.challengeCount == 0
    game.refused(RpcCode.FAILED_PRECONDITION, game.start)
    game.now -= 20 * DAY  # An earlier season shows, but the state stays that of the later one.
    top = game.rpc(TOP).topResult
    assert top.pvpSeason.id == "pvp-season-local-187" and top.pvpSeason.startTime <= game.now <= top.pvpSeason.endTime
    assert (top.userPvpSeason.point, top.userPvpSeason.challengeCount) == (point, 0) and game.document["season"] == 190
    game.now = NOW + DAY
    assert game.rpc(TOP).topResult.userPvpSeason.challengeCount == 3
    game.start()
    game.now += 10 * DAY
    assert game.rpc(TOP).topResult.userPvpSeason.challengeCount == 3
    game.now -= 10 * DAY  # Not even the start of another season gives the battles of an earlier day back.
    assert game.rpc(TOP).topResult.userPvpSeason.challengeCount == 2


def test_the_scores_move_the_ladder(game):
    levels = [game.rpc(TOP).opponentInfos[1].managerLevel]
    for won in (True, True, False):
        game.start(won=won)
        assert game.document["level"] == game.rpc(TOP).opponentInfos[1].managerLevel
        levels.append(game.document["level"])
    assert levels == [17, 18, 19, 18]  # Both scores were close.
    top = game.rpc(TOP)
    game.now += DAY
    game.engine.score, game.engine.rival = 90_000, 4000
    game.rpc(START, request_id="900", pvpSeasonId=SEASON, opponentId=top.opponentInfos[1].opponentId, deckNumber=1)
    assert game.document["level"] == 34


def test_a_new_season_starts_the_rate_again_and_keeps_the_ladder(game):
    for _ in range(3):
        game.start(choice=2)
    saved, medals = game.document, points(game.snapshot(), 6)
    assert saved["point"] and saved["level"] > 5
    game.now += 10 * DAY
    before = game.snapshot()
    top = game.rpc(TOP)
    assert (top.topResult.userPvpSeason.point, top.topResult.rank, top.topResult.pvpSeason.name) == (0, 0, "191")
    assert game.document["level"] == saved["level"] and game.document["draw"] == 3
    # Nothing is paid for the old one.
    assert points(game.snapshot(), 6) == medals and game.snapshot().hierarchy == before.hierarchy
    assert top.topResult.pvpQuest.musicId != "" and top.topResult.pvpQuest.id == "pvp-quest-local-191"
    ranking = game.rpc(RANKING, pvpSeasonId="pvp-season-local-191")
    assert not ranking.rankingInfos and (ranking.selfPoint, ranking.selfRank) == (0, 0)


def test_the_ranking_holds_the_player_alone(game):
    empty = game.rpc(RANKING, pvpSeasonId=SEASON)
    assert not empty.rankingInfos and empty.selfRank == 0
    game.start()
    reply = game.rpc(RANKING, pvpSeasonId=SEASON)
    (row,) = reply.rankingInfos
    assert (row.userId, row.name, row.rank, row.point, row.deckName) == ("public-id", "Local manager", 1, 162, "Saved unit")
    assert [(card.position, card.cardId) for card in row.cardInfos] == [(index, f"card-{name}-3") for index, name in enumerate(IDOLS, 1)]
    assert all(card.level and card.rarity for card in row.cardInfos) and (reply.selfPoint, reply.selfRank) == (162, 1)


# --- Rules ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("own,opponent,won,points", [
    (0, 0, True, 162), (0, 900, True, 162), (999, 999, True, 95), (999, 0, True, 50), (100, 250, True, 162), (100, 249, True, 162),
    (100, 200, True, 140), (1000, 1000, True, 90), (2000, 2000, True, 85), (3000, 3000, True, 75), (4000, 4000, True, 70),
    (5000, 5000, True, 65), (6000, 9999, True, 52), (7000, 9999, True, 50), (0, 0, False, 25), (1999, 0, False, 25),
    (2000, 0, False, 15), (3999, 0, False, 12), (4000, 0, False, -5), (5999, 0, False, -15), (6000, 0, False, -25)])
def test_the_rate_follows_the_public_worksheet(own, opponent, won, points):
    assert rating_change(own, opponent, won) == points


def test_the_ladder_goes_halfway_to_the_level_of_equal_scores():
    assert next_level(50, 50, 100, 100) == 50
    assert next_level(50, 50, 272, 100) == 55 and next_level(50, 50, 100, 272) == 45
    assert next_level(50, 44, 272, 100) == 52  # An expected win against the easy unit moves it little.
    assert next_level(50, 60, 100, 101) == 50 and next_level(50, 60, 101, 100) == 55  # Never up after a loss.
    assert next_level(50, 50, 10 ** 9, 0) == 70 and next_level(50, 50, 0, 10 ** 9) == 30


def test_the_ladder_follows_an_account_of_any_strength(game):
    """A unit of strength s beats a practice unit of level L by the ratio 2 ** ((s - L) / 7), as roughly the real calculator."""
    battles, snapshot = game.battles, game.snapshot()
    season = Season.at(NOW)
    for strength in (8, 20, 33, 55):
        for choice, least, most in ((0, 0.9, 1), (1, 0.3, 0.7), (2, 0, 0.1)):
            state, wins = {**battles._state(None, snapshot, NOW), "level": 30}, 0
            for battle in range(60):
                level = battles._offers(state, season)[choice].rival.manager_level
                own, rival = round(10_000 * 2 ** ((strength - level + (-1) ** battle * 0.4) / 7)), 10_000
                wins += own > rival and battle >= 20
                state = {**state, "draw": battle + 1, "level": battles._within(next_level(state["level"], level, own, rival))}
            assert least <= wins / 40 <= most, (strength, choice, wins)
            assert abs(state["level"] - strength) <= 3 + strength // 8


def test_practice_units_of_every_level_are_complete(game):
    battles, masters = game.battles, game.context.catalog.ids("Card")
    known, previous = {row.id: row for row in battles._cards}, None
    for level in range(practice_pvp.LOWEST_LEVEL, 61):
        for seed in "xy":
            unit = battles._unit(level, "name", battles._quest(Season(190)), seed)
            idols = [masters[card]["characterId"] for card, _stars in unit.cards]
            assert unit.manager_level == level and len(set(idols)) == 5 and all(fan > 0 for fan in unit.fans)
            assert all(known[card].least <= stars <= known[card].most for card, stars in unit.cards)
            strength = (unit.card_level, unit.fans, sum(stars for _card, stars in unit.cards))
            assert previous is None or all(new >= old for new, old in zip(strength, previous))
            previous = strength
    last = battles._unit(60, "name", battles._quest(Season(190)), "x")
    assert (last.card_level, last.fans) == (50, (2000, 400, 200))
    assert battles._within(4000) == 60 and battles._within(-3) == practice_pvp.LOWEST_LEVEL


def test_the_ladder_starts_below_the_best_saved_unit(game):
    snapshot = game.snapshot()
    assert game.battles._first_level(snapshot) == 17  # Of level 25.
    snapshot.cards.add(cardId="card-new-5", level=100)  # Outside of every unit.
    assert game.battles._first_level(snapshot) == 17
    for position in range(1, 5):
        snapshot.deckPositions.add(number=2, position=position, cardId="card-new-5")
    assert game.battles._first_level(snapshot) == 56  # An incomplete unit counts with four of five cards.
    del snapshot.deckPositions[:]
    assert game.battles._first_level(snapshot) == practice_pvp.LOWEST_LEVEL


# --- With the rest of the server ------------------------------------------------------------------


def test_the_tutorial_plays_and_its_notice_can_come(game):
    assert game.battles.tutorials == {7}
    game.rpc(TOP)
    assert all(row.tutorialType != 7 for row in game.snapshot().tutorials)
    game.context.live_engine = None
    game.mutate(lambda tx: None)
    assert {row.tutorialType: row.step for row in game.snapshot().tutorials}[7] == 2


def test_the_analysis_of_a_battle_is_acknowledged(game):
    game.start()
    before = game.dump()
    assert game.rpc(LOG, liveResultDetailLogId="pvp-quest-local-190").HasField("commonResponse")
    game.context.live_engine = None  # A result that is still on the screen.
    assert game.rpc(LOG, liveResultDetailLogId="pvp-quest-local-190").HasField("commonResponse")
    assert game.dump() == before
    with pytest.raises(RpcFailure):
        game.rpc(LOG, liveResultDetailLogId="pvp-quest-180")
    assert game.rpc(LOG, liveResultDetailLogId="qt-main-1-001-01").HasField("commonResponse")


def test_a_private_capture_is_not_read_while_the_switch_is_on(game, tmp_path):
    catalog = tmp_path / "pvp-catalog.json"
    catalog.write_text("{}")
    app = game.application(live_engine=game.engine, experimental_main_live=True, pvp_catalog_path=catalog)
    assert game.send(app, TOP).topResult.pvpSeason.id == SEASON
    off = game.application(pvp_catalog_path=catalog)
    with pytest.raises(RpcFailure) as refused:
        game.send(off, TOP)
    assert "VENUS capture unavailable" in refused.value.details


def test_an_account_takes_its_season_to_another_device(game, tmp_path):
    identity = game.state.ensure_profile("player")

    def name(tx):
        tx.snapshot.userPublic.serverUserId, tx.snapshot.userPublic.publicUserId = identity["server_id"], identity["public_id"]
    game.mutate(name)
    game.start()
    here = AccountManager(tmp_path, "player", schema=game.schema)
    row = next(row for row in here.status()["accounts"] if row["profile"] == "player")
    saved = here.command("accounts_export", {"mode": "normal", "profile": "player", "expected_revision": row["revision"]})
    there = AccountManager(tmp_path / "other", "player", schema=game.schema)
    token = there.command("accounts_preview", {"path": saved["path"]})["token"]
    there.command("accounts_import", {"token": token, "mode": "normal", "profile": "player", "replace": False, "expected_revision": None})
    fingerprint = game.schema.fingerprint
    assert State(tmp_path / "other/state.db").feature_state("player", "pvp", fingerprint) == game.document


def test_the_saved_state_is_checked(game):
    game.start()
    good = game.document
    check_pvp(good)
    check_pvp({**good, "unit": None})
    for change in ({"version": 2}, {"point": -1}, {"season": "190"}, {"battles": True}, {"draw": -1}, {"level": 0}, {"level": 1.5},
                   {"counters": {"free": [1]}}, {"counters": []}, {"unit": {"deck": "x", "cards": []}}, {"unit": []}, {"more": 1},
                   {"unit": {**good["unit"], "cards": [["card", 1, 1, -1]] * 5}}, {"unit": {**good["unit"], "deck": 1}}):
        with pytest.raises(ValueError):
            check_pvp({**good, **change})
    for name in good:
        with pytest.raises(ValueError):
            check_pvp({key: value for key, value in good.items() if key != name})
