"""The high-score lives of the original masters, and their course with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``,
IDOLY_LIVE_LIBRARY a locally built live engine.
"""
import os

import pytest

from idoly_local import contest_live
from idoly_local.main_live_rules import perform
from feature_kit import DAY
from test_daily_live_native import NOW, START, TOP, grown, send, server

SONGS = [f"qt-area-1-{number:03}" for number in range(1, 19)]


def edit(app, change):
    app.features.context.mutate("/api.Home/Login", b"", lambda tx: change(tx.snapshot))


def test_the_18_lasting_songs_are_supported_and_open_one_after_another(server):
    context = server.features.context
    assert contest_live.only_item(context, contest_live._PASS) == "item-quest_contest_ticket"
    # A new account sees the first five, all locked, as in the official reply.
    area = send(server, TOP).contestArea
    assert area.unlocked and [(row.questId, row.isPlayable) for row in area.quests] == [(quest, False) for quest in SONGS[:5]]
    for quest in SONGS:
        live = contest_live.resolve(context, quest)
        assert live.quest["ticketAmount"] == 1 and live.quest["achievedRankRewards"]
        fixed, extra = context.grants.split(live.quest["clearRewardId"])
        assert [(row.kind, row.id) for row in fixed] == [(8, ""), (1, "item-gacha_ticket_piece")]
        assert [row.id for row in extra] == ["item-act_speed_up"]
        assert [context.grants.resources(live.quest[f"rank{rank}RewardId"])[0].kind for rank in "SAB"] == [8, 8, 8]
        for name in ("viewConditionId", "unlockConditionId"):
            assert not live.quest[name] or context.conditions.unsupported(live.quest[name]) == ()

    def finish(snapshot):
        mains = context.catalog.main_areas()
        del snapshot.areas[:], snapshot.quests[:]
        for area in mains:
            snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]), lastClearedTime=NOW - DAY)
            for quest in area["questIds"]:
                snapshot.quests.add(questId=quest, lastClearedTime=NOW - DAY)
        snapshot.areas.add(areaId="area-contest-001", clearQuestCount=17, lastClearedTime=NOW - DAY)
        for quest in SONGS[:-1]:
            snapshot.quests.add(questId=quest, lastClearedTime=NOW - DAY, highestScore=1, highestScoreTime=NOW - DAY)
    edit(server, finish)
    assert [(row.questId, row.isPlayable) for row in send(server, TOP).contestArea.quests] == [(quest, True) for quest in SONGS]


def test_every_song_with_the_real_calculator(server):
    if not os.environ.get("IDOLY_LIVE_LIBRARY"):
        pytest.skip("No native live library is configured")
    grown(server, 60, 40)
    edit(server, lambda snapshot: snapshot.items.add(itemId="item-quest_contest_ticket", amount=5))
    context = server.features.context
    for quest in SONGS:
        live = contest_live.resolve(context, quest)
        _unit, result = perform(context, context.read(), context.live_engine, live, 1, 7)
        assert result.charts and result.cleared == (result.userInfos[0].userResult.score >= live.clear_score)
    reply = send(server, START, "1", questId=SONGS[0], deckNumber=1, playCount=4)
    assert reply.result.cleared and reply.rankType == 6
    assert [(row.itemId, row.amount) for row in reply.commonResponse.updatedData.items if "contest" in row.itemId] == [
        ("item-quest_contest_ticket", 1)]
    row = next(row for row in reply.commonResponse.updatedData.quests if row.questId == SONGS[0])
    assert (row.currentRankingSeasonID, row.currentRankingHighestScore) == ("contest-season-002", row.highestScore)
    menu, mission = send(server, TOP), {row.missionId: row.progress for row in context.read().missions}
    assert menu.contestTotalScore == reply.highestScore == max(
        value for name, value in mission.items() if name.startswith("ms-normal-contest_total_score_achievement"))
    ranking = send(server, "/api.Quest/ListContestRanking", questId=SONGS[0]).ranks[0]
    seen = send(server, "/api.Quest/GetRankingLiveResult", questId=SONGS[0], userId=ranking.userId)
    assert seen.result == reply.result and seen.rankPatterns == reply.rankPatterns
