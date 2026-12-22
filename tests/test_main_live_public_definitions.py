"""Optional checks of the 21 supported quests in the original master."""
import os
from pathlib import Path

import pytest

from idoly_local.conditions import Conditions
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.live_input import MAIN_QUEST_DEFINITIONS, _LATEST_MASTER_VERSION, _chart
from idoly_local.main_live_rules import _UNRESTORED_TUTORIALS, access, resolve
from feature_kit import schema as real_schema


@pytest.fixture(scope="module")
def context():
    root = Path(os.environ.get("IDOLY_TEST_MASTER_DIR") or Path(__file__).resolve().parents[1] / "data/master-json")
    version = root / "!version.txt"
    if not version.is_file() or version.read_text().strip() != _LATEST_MASTER_VERSION:
        pytest.skip("The current public master JSON is unavailable")
    return FeatureRoutes(real_schema(), None, "unused", root).context


def test_the_21_quests_of_areas_1_to_6_follow_one_rule(context):
    areas = context.catalog.main_areas()[:6]
    assert [area["id"] for area in areas] == [f"area-main-{number:03}" for number in range(1, 7)]
    lives = [resolve(context, identity) for area in areas for identity in area["questIds"]]
    assert [live.clear_score for live in lives] == [
        3000, 5400, 10000, 13000, 17000, 25000, 34000, 38000, 49000, 47000, 54000, 59000, 78000,
        95000, 103000, 116000, 123000, 148000, 170000, 164000, 172000]
    for live in lives:
        assert live.manager_exp > 0 and live.card_exp > 0
        assert {reward.kind for reward in live.rewards} <= {1, 3, 8, 15, 22}
        for identity in (live.quest["musicChartPatternId"], live.reference_chart_id):
            assert {row["id"] for row in _chart(context.catalog, identity)} == {identity}
        assert context.conditions.unsupported(live.quest["unlockConditionId"]) == ()
    # The three former pins agree with the rule; only their reward order was the master's.
    for definition, live in zip(MAIN_QUEST_DEFINITIONS, lives):
        assert (definition.quest_id, definition.reference_chart_id, definition.clear_score, definition.manager_exp,
                definition.card_exp) == (live.id, live.reference_chart_id, live.clear_score, live.manager_exp, live.card_exp)
        assert sorted(definition.rewards) == sorted((row.kind, row.id, row.amount) for row in live.rewards)


def test_areas_open_in_the_order_of_the_official_groups(context):
    groups = sorted(context.catalog.rows("AreaGroup"), key=lambda row: row["order"])
    main = [area["id"] for area in context.catalog.main_areas()]
    assert [identity for group in groups for identity in group["areaIds"] if identity in main] == main


def test_every_unrestored_tutorial_has_its_function_lock_and_area(context):
    locks = {row["type"]: row["unlockConditionId"] for row in context.catalog.rows("FunctionLock", required=True)}
    tutorials = {row["type"]: max(step["step"] for step in row["stepInfo"]) for row in context.catalog.rows("Tutorial")}
    snapshot = context.schema.response_type("/api.User/Get")()
    opened, seen = {}, set()
    for area in context.catalog.main_areas()[:7]:
        snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]))
        found = {kind for lock, (kind, finished) in _UNRESTORED_TUTORIALS.items()
                 if context.conditions.satisfied(locks[lock], snapshot, 1_800_000_000_000)} - seen
        seen |= found
        opened[area["id"][-3:]] = found
    assert opened == {"001": set(), "002": {2, 46, 48}, "003": {4}, "004": {6}, "005": {8, 12}, "006": {9, 16}, "007": set()}
    assert all(finished <= tutorials[kind] for kind, finished in _UNRESTORED_TUTORIALS.values())


def test_a_new_account_starts_with_the_three_quests_of_area_1(context):
    snapshot = context.schema.response_type("/api.User/Get")()
    snapshot.user.managerLevel = 1
    result = access(context.catalog, Conditions(context.catalog), snapshot, 1_800_000_000_000)
    assert result.areas == {"area-main-001"}
    assert result.quests == {"qt-main-1-001-01", "qt-main-1-001-02", "qt-main-1-001-03"}
