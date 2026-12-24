"""The towers of the original masters, and floors with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``,
IDOLY_LIVE_LIBRARY a locally built live engine.
"""
import os

import pytest

from idoly_local import tower_live
from idoly_local.main_live_rules import perform
from idoly_local.rpc import RpcCode, RpcFailure
from feature_kit import DAY
from test_daily_live_native import NOW, START, TOP, grown, send, server

HEIGHTS = {"area-tower-001": 975, "area-ex-tower-006": 90, "area-ex-tower-001": 600, "area-ex-tower-002": 550,
           "area-ex-tower-003": 550, "area-ex-tower-004": 550, "area-ex-tower-005": 250}


def stand(app, area, done):
    """Let the account have cleared main area 6 and the first floors of a tower."""
    def change(tx):
        areas = tx.context.catalog.ids("Area")
        for name, count in ((area, done), ("area-main-006", len(areas["area-main-006"]["questIds"]))):
            quests = areas[name]["questIds"][:count]
            for rows, key, identities in ((tx.snapshot.areas, "areaId", {name}), (tx.snapshot.quests, "questId", set(quests))):
                for index in reversed(range(len(rows))):
                    if getattr(rows[index], key) in identities:
                        del rows[index]
            tx.snapshot.areas.add(areaId=name, clearQuestCount=count, lastClearedTime=NOW - DAY)
            for quest in quests:
                tx.snapshot.quests.add(questId=quest, lastClearedTime=NOW - DAY, highestScore=1, highestScoreTime=NOW - DAY)
    app.features.context.mutate("/api.Home/Login", b"", change)


def lists(app):
    top = send(app, "/api.Quest/TowerTop")
    return [top.towerArea, *top.subTowerAreas]


def test_every_floor_is_supported_and_its_reward_can_be_paid(server):
    context, supported = server.features.context, {}
    quests, areas = context.catalog.ids("Quest"), context.catalog.ids("Area")
    for name, height in HEIGHTS.items():
        assert len(areas[name]["questIds"]) == height
        for order, quest in enumerate(areas[name]["questIds"], 1):
            live = tower_live.resolve(context, quest)
            assert quests[quest]["order"] == order and live.rewards and live.manager_exp and not live.card_exp
            assert not any(row.kind == 8 and row.id for row in live.rewards)
            supported[name] = supported.get(name, 0) + 1
    assert supported == HEIGHTS


def test_the_towers_open_like_the_official_ones(server):
    menu = send(server, TOP)
    assert (menu.currentTowerQuestId, len(menu.towerArea.quests), menu.isTowerTopUnlocked) == ("qt-tower-001", 5, False)
    assert menu.towerArea.quests[0].isPlayable and len(lists(server)) == 1
    stand(server, "area-tower-001", 37)
    menu = send(server, TOP)
    # The official account that had lost floor 38 saw exactly this.
    assert (menu.currentTowerQuestId, len(menu.towerArea.quests)) == ("qt-tower-038", 40)
    assert [row.questId for row in menu.towerArea.quests if row.isPlayable] == ["qt-tower-038"]
    for done, opened in ((299, 0), (300, 3), (350, 6)):
        stand(server, "area-tower-001", done)
        towers = lists(server)
        assert send(server, TOP).isTowerTopUnlocked is bool(opened)
        assert [row.area.areaId for row in towers] == list(HEIGHTS)[:7 if opened else 1]
        assert sum(row.area.unlocked for row in towers[1:]) == opened
        assert all(len(row.area.quests) == 5 and row.currentTowerQuestId.endswith("-001") for row in towers[1:])
        for row in towers[1:]:
            assert row.area.quests[0].isPlayable is row.area.unlocked


def test_floors_and_battles_with_the_real_calculator(server):
    if not os.environ.get("IDOLY_LIVE_LIBRARY"):
        pytest.skip("No native live library is configured")
    grown(server, 60, 60)
    stand(server, "area-tower-001", 0)
    context, play = server.features.context, lambda number, quest: send(
        server, START, str(number), questId=quest, deckNumber=1, playCount=1, isAuto=True)
    for number in range(1, 4):
        reply = play(number, f"qt-tower-{number:03}")
        assert reply.result.cleared and reply.hierarchyChangeInfo.addHierarchyPoint == 10
    with pytest.raises(RpcFailure) as failure:
        play(4, "qt-tower-003")
    assert failure.value.code == RpcCode.FAILED_PRECONDITION
    # Every 50th floor of all towers, battles among them, and the unit above the last card level.
    for name, height in HEIGHTS.items():
        for number in (1, *range(50, height + 1, 50)):
            live = tower_live.resolve(context, context.catalog.ids("Area")[name]["questIds"][number - 1])
            unit, result = perform(context, context.read(), context.live_engine, live, 1, 7)
            sides = result.userInfos
            assert len(sides) == (1 if live.clear_score else 2) and all(side.userResult.score > 0 for side in sides)
            favoured = [row.get("character_advantage_permil") for row in unit.prepared["cards"]]
            assert (name in ("area-tower-001", "area-ex-tower-006")) == (not live.quest["QuestCharacterAdvantageId"])
            assert live.quest["QuestCharacterAdvantageId"] or not any(favoured)
