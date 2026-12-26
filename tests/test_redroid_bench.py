"""Requests for a redroid guest that stays switched on come from the work branch of this repository only."""
import importlib.util
import json
from pathlib import Path
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("redroid_bench", ROOT / "tools/redroid_bench.py")
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)
SHA = "a" * 40


def artifact(number, name=None, created=None, **run):
    return {"id": number, "created_at": created or f"2100-01-01T00:00:{number % 60:02}Z", "name": name or f"redroid-bench-request-{number}", "expired": False,
            "workflow_run": {"id": 9, "head_branch": bench.BRANCH, "repository_id": 5, "head_repository_id": 5, "head_sha": SHA, **run}}


def test_the_oldest_unread_request_of_the_own_branch_is_taken():
    # Run 51968757093: a request made later had the lower number, and was never played.
    page = [artifact(30, created="2100-01-01T00:00:09Z"), artifact(41, created="2100-01-01T00:00:01Z"),
            artifact(20, created="2100-01-01T00:00:05Z"), artifact(5, "redroid-actual-mv-proof")]
    assert [bench.next_request(page, read, 5)["id"] for read in ([], [41], [41, 20])] == [41, 20, 30]
    assert bench.next_request(page, [41, 20, 30], 5) is None
    for foreign in ({"head_repository_id": 6}, {"repository_id": 6, "head_repository_id": 6}, {"head_branch": "main"}):
        assert bench.next_request([artifact(40, **foreign)], [], 5) is None
    assert bench.next_request([{**artifact(41), "expired": True}], [], 5) is None


@pytest.mark.parametrize("change", [{"sha": "b" * 40}, {"cast": "a\nplay=yes"}, {"song_label": "a\nplay=yes"}, {"song_label": ""},
                                    {"input": "7"}, {"input": 0}, {"guest": "1; true"}])
def test_a_malformed_request_is_refused(change):
    request = {"sha": SHA, "cast": "panorama", "song_label": "Song", "input": 7}
    assert bench.checked(dict(request), SHA) == request
    with pytest.raises(SystemExit, match="bench_request_"):
        bench.checked({**request, **change}, SHA)


def test_a_request_brings_its_app_and_the_next_one_reuses_it(tmp_path, monkeypatch):
    requests = [artifact(40, created="2000-01-01T00:00:00Z"), artifact(45), artifact(50), artifact(59, id=10)]
    files = {"40": {"request.json": json.dumps({"sha": SHA, "cast": "panorama", "song_label": "Old", "input": 39})},
             "45": {"request.json": json.dumps({"sha": SHA, "cast": "panorama", "song_label": "Song", "input": 44, "guest": "2"})},
             "50": {"request.json": json.dumps({"sha": SHA, "cast": "panorama", "song_label": "Song", "input": 49})},
             "49": {"current-unified-observer.apk": "app"},
             "59": {"request.json": json.dumps({"sha": SHA, "cast": "original", "song_label": "Other", "input": None, "guest": "1"})}}

    def api(path, target=None):
        if target is None:
            return {"artifacts": [artifact(8, "input", id=1), *requests]} if "?" in path else artifact(49, "input")
        with zipfile.ZipFile(target, "w") as pack:
            for name, text in files[path.split("/")[-2]].items():
                pack.writestr(name, text)
    monkeypatch.setattr(bench, "api", api)
    monkeypatch.setattr(bench.time, "sleep", lambda seconds: pytest.fail("a request is waiting"))
    for key, value in (("GITHUB_REPOSITORY", "o/r"), ("GITHUB_RUN_ID", "1"), ("GITHUB_REPOSITORY_ID", "5")):
        monkeypatch.setenv(key, value)
    arguments = type("Arguments", (), {"work": tmp_path / "work", "input": tmp_path / "first", "minutes": 1})
    (tmp_path / "work/request-50/input").mkdir(parents=True)  # A former version left it.
    first, second = bench.wait(arguments), bench.wait(arguments)
    assert first["play"] == second["play"] == "yes" and (first["cast"], second["cast"]) == ("panorama", "original")
    assert first["input"] == second["input"] and (Path(first["input"]) / "current-unified-observer.apk").read_text() == "app"
    requests.clear()
    arguments.minutes = 0
    assert bench.wait(arguments) == {"play": "no"}
    requests.append(artifact(58))
    assert bench.wait(arguments) == {"play": "no"}, "A guest that gave up waiting ends"


def test_a_waiting_guest_leaves_a_newer_case_to_the_script_of_its_request(monkeypatch, capsys):
    request = {"sha": SHA, "cast": "newer-case", "song_label": "Song", "input": 7}
    assert bench.checked(request, SHA) is request
    monkeypatch.setattr(sys, "argv", ["bench", "play", "--input", "i", "--cast", "newer-case", "--song", "s",
                                      "--descriptor-set", "d", "--output", "o"])
    with pytest.raises(SystemExit) as refused:
        bench.main()
    assert refused.value.code == 2 and "invalid choice: 'newer-case'" in capsys.readouterr().err


def test_archives_cannot_leave_their_directory(tmp_path):
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as pack:
        pack.writestr("../outside", "x")
    with pytest.raises(SystemExit, match="bench_member_name_invalid"):
        bench.unpack(tmp_path / "x.zip", tmp_path / "out")


def test_the_workflow_offers_the_casts_and_stays_an_ordinary_check_without_them():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((ROOT / ".github/workflows/verify-actual-mv-export-redroid.yml").read_text())
    inputs = workflow[True]["workflow_dispatch"]["inputs"]
    assert set(bench.CASTS) <= set(inputs["cast"]["options"]) and inputs["bench"]["default"] == "no"
    steps = [s for s in workflow["jobs"]["actual-game-redroid"]["steps"] if s.get("uses", "").endswith("redroid-bench-pass")]
    assert steps and all("inputs.bench == 'keep'" in s["if"] and "!cancelled()" in s["if"] for s in steps)
    assert [s["with"]["pass"] for s in steps] == list(range(1, len(steps) + 1))
    action = yaml.safe_load((ROOT / ".github/actions/redroid-bench-pass/action.yml").read_text())
    assert all(s.get("if") == "steps.request.outputs.play == 'yes'" for s in action["runs"]["steps"][1:])
    assert bench.options("original", "d") == ["--viewing-mode", "--no-orientation-wait", "--render-scale", "0.5"]
    assert bench.options("panorama", "d")[-2:] == ["--descriptor-set", "d"]
    command = next(s["run"] for s in workflow["jobs"]["actual-game-redroid"]["steps"] if s.get("id") == "game")
    assert all(name in command for name in bench.CASTS) and "*-start) SETUP+=(--start-only)" in command
    assert "*-cancel) SETUP+=(--start-only --cancel-started)" in command and {"--start-only", "--cancel-started"} <= set(bench.CASTS["panorama-cancel"])
    assert "*-queue) SETUP+=(--start-only --queue-first)" in command and {"--start-only", "--queue-first", "Stage"} <= set(bench.CASTS["panorama-queue"])
    assert "--start-only" in bench.options("panorama-dolly-start", "d") and "Dolly" in bench.options("panorama-dolly-start", "d")


def test_the_apps_of_a_guest_that_stays_on_have_one_signature():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((ROOT / ".github/workflows/verify-actual-mv-export-redroid.yml").read_text())
    step = next(s for s in workflow["jobs"]["current-input"]["steps"] if "--qa-keystore" in s.get("run", ""))
    alias = 'parser.add_argument("--alias", default="idoly-diagnostics-public")'
    assert step["env"]["BENCH"] == "${{ inputs.bench }}" and alias in (ROOT / "tools/package_android_unified.py").read_text()
    assert "-srcalias idoly-diagnostics-public" in step["run"] and "-destalias qa-ui-only" in step["run"]
    assert 'if [ "$BENCH" = keep ] || [ "$BENCH" = feed ]; then' in step["run"], "An ordinary check keeps its throwaway key"
