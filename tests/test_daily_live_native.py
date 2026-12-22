"""The daily lives of the original masters, and their course with the real calculator.

IDOLY_TEST_MASTER_DIR or IDOLY_LIVE_MASTER_DIR names a current ``master-json``,
IDOLY_LIVE_LIBRARY a locally built live engine.
"""
import os
from pathlib import Path

import pytest

from idoly_local import daily_live
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.gameplay import seed_starter_profile
from idoly_local.live_engine import NativeLiveEngine
from idoly_local.live_input import _LATEST_MASTER_VERSION
from idoly_local.main_live_rules import perform
from idoly_local.state import State
from feature_kit import DAY, Kit, schema as real_schema

START, BULK, TOP = ("/api.Quest/" + name for name in ("Start", "StartBulkDaily", "Top"))
NOW = 1_800_068_400_000  # 2027-01-16 12:00 JST, inside the period of the special area.
AREAS = {"area-daily-sp-26-1022": 14, "area-daily-001": 26, "area-daily-002": 26, "area-daily-003": 20}


class Client(Kit):
    """``send`` of the kit for an application over the original masters."""

    def __init__(self, app):
        self.schema, self.state = app.schema, app.state


@pytest.fixture
def server(tmp_path):
    root = os.environ.get("IDOLY_LIVE_MASTER_DIR") or os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not root or (Path(root) / "!version.txt").read_text().strip() != _LATEST_MASTER_VERSION:
        pytest.skip("The current master-json is not configured")
    library = os.environ.get("IDOLY_LIVE_LIBRARY")
    schema, state = real_schema(), State(tmp_path / "state.db")
    seed_starter_profile(state, schema, "player", Path(root))
    engine = NativeLiveEngine(Path(library)) if library else object()
    app = Application(schema, state, FixtureStore(tmp_path / "fixtures", schema), "player", master_dir=Path(root),
                      experimental_main_live=True, live_engine=engine)
    app.features.context.now_ms = lambda: app.clock
    app.clock = NOW
    return app


def grown(app, level, manager_level):
    """The starter unit at a card level, after the first five main areas."""
    def change(tx):
        context, snapshot = tx.context, tx.snapshot
        for area in context.catalog.main_areas()[:5]:
            row = next((row for row in snapshot.areas if row.areaId == area["id"]), None) or snapshot.areas.add(areaId=area["id"])
            row.clearQuestCount, row.lastClearedTime = len(area["questIds"]), NOW - 9 * DAY
            for quest in area["questIds"]:
                snapshot.quests.add(questId=quest, lastClearedTime=NOW - 9 * DAY)
        row = next(row for row in context.catalog.rows("ManagerLevel") if row["level"] == manager_level)
        snapshot.user.managerLevel, snapshot.user.managerExp = manager_level, int(row["requiredExp"])
        for card in snapshot.cards:
            context.cards.normalize_starter(card)
            card.totalExp = context.cards.levels[level]
            context.cards.apply(card, 0)
    app.features.context.mutate("/api.Home/Login", b"", change)


def send(app, path, request_id="1", **fields):
    return Client(app).send(app, path, request_id, **fields)


def test_every_stage_of_the_four_open_areas_is_supported(server):
    grown(server, 1, 285)
    context = server.features.context
    snapshot, items = context.read(), context.catalog.ids("Item")
    areas = {row["id"]: row for row in context.catalog.rows("Area")}
    for name, count in AREAS.items():
        area = areas[name]
        assert (len(area["questIds"]), area["dailyLimitCount"]) == (count, 5)
        assert items[daily_live._pass_item(context, area)]["name"].endswith("パス")
        for quest in area["questIds"]:
            live = daily_live.resolve(context, quest)
            assert live.quest["ticketAmount"] == 1 and live.manager_exp > 0
            for field in ("clearRewardId", "rankSRewardId", "rankARewardId", "rankBRewardId", "rankAdditionalRewardId"):
                resources = context.grants.roll(live.quest[field], 5)
                assert sum(row.amount for row in resources) >= 5
            for field in ("viewConditionId", "unlockConditionId"):
                assert not live.quest[field] or context.conditions.unsupported(live.quest[field]) == ()
    top = send(server, TOP)
    assert [area.areaId for area in top.dailyAreas] == list(AREAS) and top.isDailyPlayable
    # Later stages show with the stage before them, but those of the special area at once.
    assert [len(area.quests) for area in top.dailyAreas] == [14, 1, 1, 1]
    assert not snapshot.quests[-1].dailyClearCount


def test_five_plays_and_the_bulk_play_of_the_next_day_with_the_real_calculator(server):
    if not os.environ.get("IDOLY_LIVE_LIBRARY"):
        pytest.skip("No native live library is configured")
    grown(server, 60, 40)
    context = server.features.context
    for name in AREAS:
        for quest in context.catalog.ids("Area")[name]["questIds"]:
            live = daily_live.resolve(context, quest)
            _unit, result = perform(context, context.read(), context.live_engine, live, 1, 7)
            assert result.charts and result.cleared == (result.userInfos[0].userResult.score >= live.clear_score)
    first = [name.replace("area", "qt") + "-01" for name in AREAS]
    for number, quest in enumerate(first, 1):
        reply = send(server, START, str(number), questId=quest, deckNumber=1, playCount=5)
        assert reply.result.cleared and reply.rankType >= 2, quest
        assert {row.dailyClearCount for row in reply.commonResponse.updatedData.areas} == {5}
    assert not send(server, TOP).isDailyPlayable
    server.clock += DAY
    assert [row.questId for row in send(server, TOP).bulkDailyInfos] == first
    results = send(server, BULK, "9").results
    assert [(row.questId, row.playCount) for row in results] == [(quest, 5) for quest in first]
    films = results[3].reward.clearRewards
    assert sum(row.amountI64 for row in films) == 5
    assert {row.resourceId for row in films} <= {"item-photo_shooting-01", "item-photo_shooting-02"}
