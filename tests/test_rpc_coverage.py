"""The RPC coverage table says what the server really answers."""
from collections import Counter
import os
from pathlib import Path

import pytest

from feature_kit import masters
from idoly_local import photo_create
from idoly_local.restored_master_data import TABLES
from photo_kit import photo_kit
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
    text = tool.BASELINE.read_text(encoding="utf-8")
    for name, count in Counter(row["default_status"] for row in ROWS.values()).items():
        assert f"| `{name}` | {count} |" in text
    assert tool.with_counts(text, ROWS.values()) == text
    changed = tool.with_counts(text, [{"default_status": "unsupported_by_default"}])
    assert "| `unsupported_by_default` | 1 |" in changed and changed.count("\n") == text.count("\n")
    assert "| `fixture_only` | 0 |" in changed, "A status without routes must not keep its old number"
    with pytest.raises(ValueError, match="one row for"):
        tool.with_counts(text, [{"default_status": "new_status"}])


def test_a_note_belongs_to_one_feature_and_reaches_the_table(tmp_path):
    for path, note in tool.notes().items():
        assert ROWS[path]["scope_limit"] == note, "Run tools/rpc_coverage.py for " + path
    (tmp_path / "a.json").write_text('{"/api.Shop/List": "two shops"}')
    assert tool.notes(tmp_path) == {"/api.Shop/List": "two shops"}
    for text in ('{"/api.Shop/List": "again"}', '{"/api.Shop/Purchase": " "}'):
        (tmp_path / "b.json").write_text(text)
        with pytest.raises(ValueError, match="b.json"):
            tool.notes(tmp_path)


def test_the_ordinary_account_answers_as_the_table_says(tmp_path):
    # The kit leaves missions out; one row brings the feature in.
    mission = {"id": "ms", "categoryType": 3, "missionType": 48, "targetIds": [], "viewConditionId": "",
               "eventMissionId": "", "companyEnjoyCharacterId": "", "companyEnjoyCharacterMissionCategoryType": 0,
               "companyTrustMissionCategoryType": 0, "progresses": [{"threshold": "5", "rewardSetId": ""}]}
    scenes = {name: [] for name in photo_create._MASTERS if name not in masters() and name not in TABLES}
    kit = photo_kit(tmp_path, tables={"Mission": [mission], "EventMission": [], **scenes})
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
