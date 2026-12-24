#!/usr/bin/env python3
"""Publish the verified draft of this source: one Android APK and one IPA for iOS and PlayCover.

stage_mp4_preview.py built and checked the draft. Nothing is built or uploaded here: the files of
the draft are read back once more against its own checksums and the same release becomes public.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("unified_release_stage", ROOT / "tools/stage_mp4_preview.py")
stage = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = stage  # Its dataclass looks its own module up.
_spec.loader.exec_module(stage)
need = stage.need
WORKFLOW = ".github/workflows/publish-unified-release.yml"
TAG = "v" + stage.VERSION


def asset_names(source):
    ipa = stage.ipa_name(source)
    return {stage.APK, stage.APK_REPORT, ipa, ipa.removesuffix(".ipa") + ".report.json", stage.VERIFICATION, "SHA256SUMS"}


def context(source):
    stage.source_sha(source)
    need(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == stage.REPO
         and os.environ.get("GITHUB_SHA") == source and os.environ.get("GITHUB_REF") == stage.BRANCH
         and os.environ.get("GITHUB_WORKFLOW_REF") == stage.REPO + "/" + WORKFLOW + "@" + stage.BRANCH
         and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "exact_publish_context_required")


def notes(source, rows):
    base = "https://github.com/" + stage.REPO + "/releases/download/" + TAG + "/"
    files = {stage.APK: "Android 11 이상, ARM64 · 서버와 게임이 함께 든 앱", stage.ipa_name(source): "iPhone·iPad, Mac의 PlayCover · 서버와 게임이 함께 든 앱"}
    return ("# 아이프라 로컬 " + stage.VERSION + "\n\n"
            "| 받을 파일 | 기기 |\n| --- | --- |\n"
            + "".join(f"| [{name}]({base}{name}) | {use} |\n" for name, use in files.items()) + "\n"
            "**이제 Android도 통합 앱 하나만 설치합니다.** 서버 APK와 언어별 게임 APK는 더 내지 않습니다. 게임 언어는 앱의 서버 설정에서 고릅니다.\n\n"
            "**서버 APK와 게임 APK를 따로 쓰던 분은 순서를 지켜 주세요.** 계정은 자동으로 옮겨지지 않습니다.\n\n"
            "1. 지금 쓰는 서버 앱에서 계정 ZIP과 리소스 ZIP을 내보내고 서버를 멈춥니다.\n"
            "2. 통합 APK를 설치합니다. 게임 앱이 통합 앱으로 바뀝니다.\n"
            "3. 통합 앱에서 두 ZIP을 가져옵니다. 계정이 맞는지 확인할 때까지 이전 서버 앱을 지우지 마세요.\n\n"
            + stage.update_notes(source)
            + "두 앱은 `" + source + "`에서 만들었습니다. 공개하기 전에 모든 파일을 다시 받아 SHA-256을 확인했습니다.\n\n"
            + "".join(f"- `{digest}` {name}\n" for name, digest in sorted(rows.items()) if name in files))


def publish(source, work, *, dry_run=False):
    context(source)
    need(not work.exists() and not work.is_symlink(), "fresh_publication_directory_required")
    work.mkdir(mode=0o700, parents=True)
    names = asset_names(source)
    head = stage.api("git/ref/" + stage.BRANCH.removeprefix("refs/"))
    need(head.get("object", {}).get("sha") == source, "release_branch_moved")
    need(stage.api("git/ref/tags/" + TAG, absent=True) is None
         and stage.api("releases/tags/" + TAG, absent=True) is None, "version_already_published")
    draft = stage.find_draft(source, names)
    need(draft is not None, "verified_draft_required")
    assets = {row["name"]: row for row in draft["assets"]}
    need(assets.keys() == names, "draft_asset_set_differs")
    def fetch(name, digest):
        row = assets[name]
        need(row.get("state") == "uploaded" and type(row.get("size")) is int and 0 < row["size"] <= stage.MAX_FILE
             and stage.canonical_sha(row.get("digest")) == digest, "draft_asset_metadata_differs")
        path = work / name
        stage.download("releases/assets/" + str(row["id"]), path, size=row["size"], digest=digest)
        return path
    sums = fetch("SHA256SUMS", stage.canonical_sha(assets["SHA256SUMS"].get("digest"))).read_text()
    rows = dict(re.findall(r"^([0-9a-f]{64})  (\S+)$", sums, re.M))
    rows = {name: digest for digest, name in rows.items()}
    need(rows.keys() == names - {"SHA256SUMS"} and len(sums.splitlines()) == len(rows), "draft_checksums_differ")
    for name, digest in rows.items():
        path = fetch(name, digest)
        if name != stage.VERIFICATION:
            path.unlink()  # Only this helper's newly verified private download.
    manifest = stage.read(work / stage.VERIFICATION)
    need(manifest.get("source_commit") == source and manifest.get("version") == stage.VERSION
         and {row["name"]: row["sha256"] for row in manifest["files"]}
         == {name: digest for name, digest in rows.items() if name != stage.VERIFICATION}, "draft_verification_differs")
    proof = {"schema": 1, "source_commit": source, "tag": TAG, "release_id": draft["id"], "files": rows, "published": False}
    if not dry_run:
        stage.api("releases/" + str(draft["id"]), method="PATCH", body={
            "tag_name": TAG, "target_commitish": source, "name": "아이프라 로컬 " + stage.VERSION,
            "body": notes(source, rows), "draft": False, "prerelease": True, "make_latest": "false"})
        final = stage.api("releases/tags/" + TAG)
        tag = stage.api("git/ref/tags/" + TAG).get("object", {})
        need(final.get("id") == draft["id"] and final.get("draft") is False and final.get("target_commitish") == source
             and tag.get("type") == "commit" and tag.get("sha") == source
             and {(row["name"], row["id"], row["size"]) for row in final["assets"]}
             == {(row["name"], row["id"], row["size"]) for row in assets.values()}, "public_release_differs")
        proof.update(published=True, release_url=final.get("html_url"))
    (work / "publication-proof.json").write_text(json.dumps(proof, indent=2) + "\n")
    print(json.dumps(proof, indent=2))
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    publish(args.source, args.work, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
