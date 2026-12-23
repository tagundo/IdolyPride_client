"""The RPC coverage table says what the server really answers."""
from collections import Counter
import os
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from feature_kit import masters
from idoly_local import photo_create
from idoly_local.restored_master_data import TABLES
from idoly_local.rpc import RpcFailure
from idoly_local.schema import Schema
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


def test_the_live_switch_can_replace_a_missing_capture():
    """VENUS battles against practice units: pvp.py refuses without a capture, and another module answers with the switch."""
    path, method = "/api.Pvp/Top", SimpleNamespace(client_streaming=False, server_streaming=False)
    missing, capture = ("pvp", "VENUS capture unavailable: locked"), ("needs_private_capture", "pvp")
    def answers(live, ordinary=missing):
        return {"ordinary": {path: ordinary}, "live": {path: live} if live else {}, "dream": {path: missing}, "media": {}}
    for reply in ("", "this function is not open yet"):
        assert tool.status(path, method, answers(("practice_pvp", reply))) == ("default_off_experiment", "practice_pvp")
    assert tool.status(path, method, answers(missing)) == tool.status(path, method, answers(None)) == capture
    # A route that works without the switch stays with whoever answers it then.
    assert tool.status(path, method, answers(("main_live", ""), ("quest", ""))) == ("restricted_local_handler", "quest")


def needing_an_id(app):
    """Requests that are refused for the only reason that they came without x-app-request-id."""
    token, _profile = app.state.login(app.profile)
    found = set()
    for path in app.schema.methods:
        try:
            app.handle(path, b"", tool._Call(("x-auth-token", token)))
        except RpcFailure as failure:
            if "x-app-request-id is required" in failure.details:
                found.add(path)
    return found


def test_the_protocol_page_lists_the_requests_that_need_an_id(tmp_path):
    section = (ROOT / "docs/protocol.md").read_text(encoding="utf-8").split("### 재시도와 `x-app-request-id`")[1].split("\n###")[0]
    rows = [line for line in section.splitlines() if line.startswith("| ")]
    listed = [f"/api.{service}/{name}" for service, name in re.findall(r"`(\w+)\.(\w+)`", "\n".join(rows))]
    assert len(listed) == len(set(listed)) and f"다음 {len(listed)}개가" in section
    kit = photo_kit(tmp_path)
    found = needing_an_id(kit.application(experimental_main_live=True, live_engine=object()))
    assert {"/api.Quest/Start", "/api.Photo/Delete"} <= found <= set(listed)
    masters = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not masters or not tool.DESCRIPTOR.is_file():
        pytest.skip("IDOLY_TEST_MASTER_DIR and the client descriptor are needed for the whole list")
    schema = Schema.from_descriptor_set(tool.DESCRIPTOR)
    (tmp_path / "installed").mkdir()
    applications = tool.applications(schema, Path(masters), tmp_path / "installed")
    assert set().union(*(needing_an_id(app) for _name, app in applications)) == set(listed)


def test_every_column_matches_the_installed_masters():
    masters = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not masters or not tool.DESCRIPTOR.is_file():
        pytest.skip("IDOLY_TEST_MASTER_DIR and the client descriptor are needed")
    assert tool.main(["--master-dir", masters, "--check"]) == 0
