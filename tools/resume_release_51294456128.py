"""One-time GitHub Releases delivery for a build whose optional LFS mirror failed."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SOURCE = "4214bd632054ed38f96566ce7ec8b8e6b0cdb44b"
RUN = 51294456128
VERSION = "2026.12.23.2"
BUILD = Path.cwd()
sys.path.insert(0, str(BUILD / "tools"))
import publish_optimized_release as p


def notes(rows, clients, metrics):
    # Keep the original upgrade warnings and installation instructions.
    text = p.release_body(SOURCE, RUN, {"commit": "NO_MIRROR"}, rows, metrics, android_clients=clients)
    start = text.index("새 서버 APK·통합 IPA 2파일의 불변 LFS 대체 주소")
    end = text.index("기존 서버 최적화 측정 범위를", start)
    text = (text[:start] + text[end:]).replace(
        "원본 Actions ZIP 전체 SHA-256과 새 서버 APK·통합 IPA 2파일의 LFS 전체 재다운로드 SHA-256을 확인합니다.",
        "원본 Actions ZIP 전체와 아래 다섯 설치 파일의 SHA-256을 확인했습니다. 다운로드는 GitHub Releases에서 제공합니다."
    ).replace("확인해야 합니다.", "확인했습니다.").replace(
        "[Actions 검증]", "[빌드 및 검사]"
    ).replace("개별 Where 예외의 원인은 이번 배포의 해결 범위로 주장하지 않습니다.",
              "[게시 검증](https://github.com/" + p.REPO + "/actions/runs/" + os.environ["GITHUB_RUN_ID"] + ")")
    p.need("LFS" not in text and "NO_MIRROR" not in text and
           all(p.asset_download_url(r["name"]) in text and r["sha256"] in text for r in rows+clients),
           "release_notes_inventory")
    return text


def main():
    os.umask(0o077)
    p.need(os.environ.get("GITHUB_REPOSITORY") == p.REPO and os.environ.get("GITHUB_ACTIONS") == "true"
           and os.environ.get("GITHUB_REF") == "refs/heads/release/resume-51294456128"
           and subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip() == SOURCE
           and p.ROOT == BUILD, "wrong_source_or_control")
    pins = p.read_json(Path(__file__).with_suffix(".json"))
    p.configure_release(VERSION)
    delivery = p.module("delivery", BUILD / "ios-unified/delivery.py")
    guard = delivery.Guard()
    token = os.environ["GH_TOKEN"]
    github = p.GitHub(token, delivery.OPENER)
    github.require_fresh()

    def check_gates():
        endpoint = "/actions/runs/" + str(RUN)
        run = github.api(endpoint)
        p.need(run["head_branch"] == "release/"+VERSION and run["run_attempt"] == 1
               and run["event"] == "workflow_dispatch", "unexpected_run")
        bindings = p.validate_run(run, github.api(endpoint+"/jobs?filter=latest&per_page=100"),
                                  github.api(endpoint+"/artifacts?per_page=100"), SOURCE, RUN)
        p.need(bindings == pins["input_artifacts"], "build_artifacts_changed")
        return bindings

    with TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as work:
        base = Path(work)
        bindings = check_gates()
        directories = {}
        for role, binding in bindings.items():
            print("Validating", role, flush=True)
            guard.check()
            archive = base / (role + ".zip")
            directory = base / role
            delivery.fetch_archive(binding, token, archive, guard)
            if role == "ios-unified":
                directory.mkdir()
                delivery.extract_archive(archive, directory, binding, guard)
            else:
                p.extract_generic(archive, directory, role, guard)
            directories[role] = directory
            archive.unlink()
        portable = directories["portable"]
        p.validate_portable(p.read_json(portable/"portable-report.json"), SOURCE, portable)
        metrics = p.validate_performance(directories["performance"], SOURCE)
        android = directories["android"]
        report = p.validate_platform(p.read_json(android/"platform-report.json"), "android", SOURCE)
        natives = [p.validate_platform_files(android, report, guard)]
        ios = base/"ios-proof"
        ios.mkdir()
        manifest, _ = delivery.verify_members(directories["ios-unified"], ios, SOURCE, RUN,
                                              bindings["ios-unified"]["artifact_id"], guard)
        natives += manifest["artifacts"]
        clients = p.validate_android_clients(directories["android-clients"], SOURCE, RUN)
        natives = p.stage_release_binaries(natives, base/"release-platforms", guard)
        clients = p.stage_release_binaries(clients, base/"release-clients", guard)
        rows = natives + clients
        expected = {r["name"]: [r["bytes"], r["sha256"]] for r in rows}
        p.need(len(rows) == 5 and expected == pins["files"], "binary_identity_differs")
        metadata = base / "metadata"
        metadata.mkdir()
        p.copy_metadata(directories, metadata)
        body = notes(natives, clients, metrics)
        check_gates()
        print("Verified original QA jobs, all source archives and all five package hashes", flush=True)

        def receipt(items):
            print("Full API readback verified", items[-1]["name"], items[-1]["sha256"], flush=True)

        release = github.publish(SOURCE, body, rows, guard, save_assets=receipt, before_promote=check_gates)
        p.write_json(Path(os.environ["RUNNER_TEMP"])/"release-readback.json",
                     dict(build_source=SOURCE, build_run=RUN, release=release, assets=github.asset_receipts))
        print("Published", release["html_url"])


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        code = str(error) if isinstance(error, p.ReleaseError) else type(error).__name__
        print("Release stopped at line", error.__traceback__.tb_next.tb_lineno
              if error.__traceback__.tb_next else "entry", code if code.replace("_","").isalnum() else "verification")
        raise SystemExit(1) from None
