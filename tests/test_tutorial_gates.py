"""A function that opens before it is restored never traps the player in its tutorial."""
import os
from pathlib import Path

import pytest

from feature_kit import NOON, Kit, assert_reply_covers_changes
from feature_kit import schema as real_schema
from idoly_local.feature_context import Feature
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.restored_master_data import MASTER_VERSION
from idoly_local.tutorial_gates import GATES, TutorialGates

LOGIN = "/api.Home/Login"


def office(tmp_path, *others):
    """An account at manager level 13, which opens the office and level assist here."""
    level = [{"managerLevel": {"levelGte": 13, "levelLte": 0}}]
    kit = Kit(tmp_path, tables={
        "Condition": [{"id": "cd-13", "settings": level},
                      {"id": "cd-14", "settings": [{"managerLevel": {"levelGte": 14, "levelLte": 0}}]}],
        "FunctionLock": [{"type": 39, "unlockConditionId": "cd-13"}, {"type": 11, "unlockConditionId": "cd-13"},
                         {"type": 1, "unlockConditionId": "cd-14"}],
        "Tutorial": [{"type": kind, "stepInfo": [{"step": step} for step in (1, last)]}
                     for kind, last in ((41, 1), (44, 1), (10, 2), (3, 1))]},
        edit=lambda snapshot: setattr(snapshot.user, "managerLevel", 13))
    kit.context.features = tuple(kind(kit.context) for kind in (TutorialGates, *others))
    return kit


def steps(message):
    return {row.tutorialType: row.step for row in message.tutorials if row.tutorialType != 1}


def test_a_first_page_that_was_seen_is_enough_for_home(tmp_path):
    kit = office(tmp_path)
    kit.mutate(lambda tx: tx.snapshot.tutorials.add(tutorialType=10, step=1), path=LOGIN)
    assert steps(kit.snapshot()) == {10: 1, 41: 1, 44: 1}  # An official account keeps its second page.


def test_one_lock_can_finish_two_tutorials_and_a_closed_one_waits(tmp_path):
    kit = office(tmp_path)
    before = kit.snapshot()
    reply = kit.mutate(lambda tx: None, path=LOGIN)
    assert steps(reply.commonResponse.updatedData) == steps(kit.snapshot()) == {10: 2, 41: 1, 44: 1}
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    saved = kit.dump()
    assert not kit.mutate(lambda tx: None, path=LOGIN).commonResponse.HasField("updatedData") and kit.dump() == saved


def test_a_feature_keeps_the_tutorials_it_can_play_even_when_that_changes_later(tmp_path):
    ready = []

    class Assist(Feature):
        @property
        def tutorials(self):
            return frozenset({10} if ready else ())
    kit = office(tmp_path, Assist)
    ready.append(True)
    kit.mutate(lambda tx: None, path=LOGIN)
    assert steps(kit.snapshot()) == {41: 1, 44: 1}
    ready.clear()
    kit.mutate(lambda tx: None, path=LOGIN)
    assert steps(kit.snapshot())[10] == 2


def test_every_gate_has_its_lock_tutorial_and_area_in_the_original_master():
    root = Path(os.environ.get("IDOLY_TEST_MASTER_DIR") or Path(__file__).resolve().parents[1] / "data/master-json")
    version = root / "!version.txt"
    if not version.is_file() or version.read_text().strip() != MASTER_VERSION:
        pytest.skip("The current public master JSON is unavailable")
    context = FeatureRoutes(real_schema(), None, "unused", root).context
    locks = {row["type"]: row["unlockConditionId"] for row in context.catalog.rows("FunctionLock", required=True)}
    last = {row["type"]: max(step["step"] for step in row["stepInfo"]) for row in context.catalog.rows("Tutorial")}
    snapshot = context.schema.response_type("/api.User/Get")()
    snapshot.user.managerLevel = 99
    opened, seen = {}, set()

    def look(name):
        found = {gate.tutorial for gate in GATES if context.conditions.satisfied(locks[gate.lock], snapshot, NOON)} - seen
        seen.update(found)
        if found:
            opened[name] = found
    for number, area in enumerate(context.catalog.main_areas()[:16], 1):
        snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]))
        look(number)
    snapshot.user.managerLevel = 100
    look("Lv100")
    assert opened == {2: {2, 46, 48}, 3: {4}, 4: {6}, 5: {8, 12}, 6: {9, 16}, 7: {3}, 8: {10, 19}, 9: {5}, 11: {7},
                      12: {11, 42}, 13: {41, 44, 50}, "Lv100": {33}}
    assert seen == {gate.tutorial for gate in GATES} and len(GATES) == len(seen)
    assert all(gate.enough <= last[gate.tutorial] for gate in GATES)
