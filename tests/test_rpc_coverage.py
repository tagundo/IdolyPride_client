"""The RPC coverage table says what the server really answers."""
from collections import Counter
import os
from pathlib import Path

import pytest

from feature_kit import Kit
from tools import rpc_coverage as tool

ROOT = Path(__file__).resolve().parents[1]
ROWS = tool.read()
# These replay public records that only an installed payload has.
RECORDED = {"/api.Story/ListEvent", "/api.Story/ListExtra", "/api.Tutorial/StartQuest"}


def test_the_table_lists_every_rpc_once_and_explains_every_usable_route():
    assert len(ROWS) == 428 and list(ROWS) == sorted(ROWS)
    assert tool.TABLE.read_text(encoding="utf-8") == tool.render(ROWS.values())
    for path, row in ROWS.items():
        closed = row["default_status"] == "unsupported_by_default"
        assert (row["scope_limit"] == tool.UNSUPPORTED) == closed and row["scope_limit"], path
        assert not closed or not row["module"] and not row["media_module"], path
        for module in {row["module"], row["media_module"]} - {""}:
            assert (ROOT / "src/idoly_local" / (module + ".py")).is_file(), path


def test_the_baseline_document_repeats_the_counts_of_the_table():
    text = (ROOT / "docs/original-client-baseline.md").read_text(encoding="utf-8")
    for name, count in Counter(row["default_status"] for row in ROWS.values()).items():
        assert f"| `{name}` | {count} |" in text


def test_the_ordinary_account_answers_as_the_table_says(tmp_path):
    # The kit leaves missions out; one row brings the feature in.
    mission = {"id": "ms", "categoryType": 3, "missionType": 48, "targetIds": [], "viewConditionId": "",
               "eventMissionId": "", "companyEnjoyCharacterId": "", "companyEnjoyCharacterMissionCategoryType": 0,
               "companyTrustMissionCategoryType": 0, "progresses": [{"threshold": "5", "rewardSetId": ""}]}
    kit = Kit(tmp_path, tables={"Mission": [mission], "EventMission": []})
    served = kit.schema.response_type("/api.Master/Get")()
    served.masterTag.version = "served"
    options = {"master_response": served.SerializeToString()}
    capture = kit.application(**options)
    capture.dream.capture_catalog_path = tmp_path / "a-capture.json"
    capture.dream.capture_catalog_path.write_text("{}")
    answers = {"ordinary": tool.probe(kit.application(**options)), "dream": tool.probe(capture),
               "live": tool.probe(kit.application(experimental_main_live=True, live_engine=object(), **options))}
    for path, method in kit.schema.methods.items():
        row = ROWS[path]
        expected = row["default_status"], row["module"]
        if expected[0] == "media_account_only" or path in RECORDED:
            expected = "unsupported_by_default", ""
        assert tool.status(path, method, answers) == expected, path


def test_every_column_matches_the_installed_masters():
    masters = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not masters or not tool.DESCRIPTOR.is_file():
        pytest.skip("IDOLY_TEST_MASTER_DIR and the client descriptor are needed")
    assert tool.main(["--master-dir", masters, "--check"]) == 0
