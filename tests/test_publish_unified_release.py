"""Only the exact verified draft becomes public, with one Android app and one IPA."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publish_unified_release_test", ROOT / "tools/publish_unified_release.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
stage = tool.stage
SOURCE = "a" * 40


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def github(monkeypatch):
    for key, value in {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": stage.REPO, "GITHUB_SHA": SOURCE,
                       "GITHUB_REF": stage.BRANCH, "GITHUB_EVENT_NAME": "workflow_dispatch",
                       "GITHUB_WORKFLOW_REF": stage.REPO + "/" + tool.WORKFLOW + "@" + stage.BRANCH}.items():
        monkeypatch.setenv(key, value)
    data = {name: name.encode() for name in tool.asset_names(SOURCE) - {stage.VERIFICATION, "SHA256SUMS"}}
    data[stage.VERIFICATION] = json.dumps({"source_commit": SOURCE, "version": stage.VERSION, "files": [
        {"name": name, "sha256": digest(raw)} for name, raw in data.items()]}).encode()
    data["SHA256SUMS"] = "".join(f"{digest(raw)}  {name}\n" for name, raw in data.items()).encode()
    ids = {name: 100 + index for index, name in enumerate(sorted(data))}
    draft = {"id": 17, "tag_name": stage.tag(SOURCE), "target_commitish": SOURCE, "draft": True, "prerelease": True,
             "published_at": None, "html_url": "https://github.com/" + stage.REPO + "/releases/tag/x",
             "upload_url": "https://uploads.github.com/repos/" + stage.REPO + "/releases/17/assets{?name,label}",
             "assets": [{"id": ids[name], "name": name, "size": len(raw), "state": "uploaded",
                         "digest": "sha256:" + digest(raw)} for name, raw in data.items()]}
    state = {"head": SOURCE, "tag": None, "draft": draft, "data": data, "patches": []}

    def api(path, *, body=None, method=None, absent=False):
        if path == "git/ref/heads/feat/ios-unified-server":
            return {"object": {"sha": state["head"]}}
        if path == "git/ref/tags/" + tool.TAG:
            return state["tag"]
        if path == "releases/tags/" + tool.TAG:
            return draft if state["tag"] else None
        if path == "releases?per_page=100&page=1":
            return [draft]
        assert path == "releases/17"
        if method == "PATCH":
            state["patches"].append(body)
            draft.update(body)
            state["tag"] = {"object": {"type": "commit", "sha": body["target_commitish"]}}
        return draft

    def download(path, destination, *, size, digest):
        raw = next(data[name] for name, number in ids.items() if path == f"releases/assets/{number}")
        stage.need(len(raw) == size and hashlib.sha256(raw).hexdigest() == digest, "remote_complete_readback_differs")
        destination.write_bytes(raw)
    monkeypatch.setattr(stage, "api", api)
    monkeypatch.setattr(stage, "download", download)
    return state


def test_the_verified_draft_becomes_the_public_version(github, tmp_path):
    proof = tool.publish(SOURCE, tmp_path / "work")
    assert proof["published"] is True and len(github["patches"]) == 1
    patch = github["patches"][0]
    assert patch["tag_name"] == "v" + stage.VERSION and patch["draft"] is False and patch["target_commitish"] == SOURCE
    # One app for each platform, and what an owner of the two separate Android apps must do first.
    linked = [line for line in patch["body"].splitlines() if "/releases/download/" in line]
    assert len(linked) == 2 and stage.APK in linked[0] and stage.ipa_name(SOURCE) in linked[1]
    assert "Android 11 이상" in linked[0] and "계정은 자동으로 옮겨지지 않습니다" in patch["body"]
    assert digest(github["data"][stage.APK]) in patch["body"]


def test_a_dry_run_reads_everything_and_changes_nothing(github, tmp_path):
    assert tool.publish(SOURCE, tmp_path / "work", dry_run=True)["published"] is False
    assert github["patches"] == []


@pytest.mark.parametrize("damage, reason", [
    ("head", "release_branch_moved"), ("tag", "version_already_published"), ("bytes", "readback"),
    ("missing", "asset_set"), ("sums", "checksums"), ("draft", "verified_draft_required"), ("job", "publish_context")])
def test_anything_else_is_never_published(github, tmp_path, monkeypatch, damage, reason):
    if damage == "head":
        github["head"] = "b" * 40
    elif damage == "tag":
        github["tag"] = {"object": {"type": "commit", "sha": SOURCE}}
    elif damage == "bytes":
        github["data"][stage.APK] = b"x" * len(github["data"][stage.APK])
    elif damage == "missing":
        github["draft"]["assets"].pop(0)
    elif damage == "sums":
        raw = github["data"]["SHA256SUMS"] = github["data"]["SHA256SUMS"] + b"not a row\n"
        next(row for row in github["draft"]["assets"] if row["name"] == "SHA256SUMS").update(
            size=len(raw), digest="sha256:" + digest(raw))
    elif damage == "draft":
        github["draft"]["tag_name"] = "mp4-preview-other"
    else:
        monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    with pytest.raises(ValueError, match=reason):
        tool.publish(SOURCE, tmp_path / "work")
    assert github["patches"] == []


def test_the_workflow_publishes_only_on_request():
    workflow = (ROOT / tool.WORKFLOW).read_text()
    assert "workflow_dispatch:" in workflow and "push:" not in workflow and "default: false" in workflow
    assert "inputs.publish && ' ' || '--dry-run'" in workflow
