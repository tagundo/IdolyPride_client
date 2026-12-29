"""The optional live engine in the unified app: package, notices, proof and CI.

Every image is a tiny synthetic Mach-O file. Nothing here loads the engine or
stands for an Apple, Simulator or device result.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import plistlib
import re
import stat
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ios-unified"))
import package_unified as package
from test_ios_unified_packaging import _synthetic_renderer_program_inputs, package_fixture  # noqa: F401


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fixtures = load("live_engine_image_fixtures", "native-live-engine/tests/test_build.py")
delivery = load("live_engine_delivery", "ios-unified/delivery.py")
stager = load("live_engine_preview_stager", "tools/stage_mp4_preview.py")
builder = fixtures.build
APP = "Payload/Game.app/"


def engine(tmp_path, target="ios", *, report=None, **image):
    """The three framework files and the report that build.py writes beside them."""
    framework = tmp_path / ("engine-" + target) / builder.IOS_FRAMEWORK
    (framework / "_CodeSignature").mkdir(parents=True)
    raw = fixtures.ios_image(target, **image)
    (framework / "IdolyLive").write_bytes(raw)
    (framework / "IdolyLive").chmod(0o755)
    (framework / "_CodeSignature/CodeResources").write_bytes(b"signature")
    (framework / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "IdolyLive",
        "CFBundlePackageType": "FMWK", "CFBundleSupportedPlatforms": [builder.IOS_TARGETS[target]["supported_platform"]]}))
    source = builder.verify_sources()
    value = {"target": target, "go_version": "go version go1.27.3 darwin/arm64", "abi_version": 1,
             "ruleset": source["ruleset"], "upstream_commit": source["upstream_commit"], "no_db_or_server_dependencies": True,
             "library_bytes": len(raw), "library_sha256": hashlib.sha256(raw).hexdigest(),
             "process_guard_sha256": hashlib.sha256((ROOT / "native-live-engine/ios/process_guard.c").read_bytes()).hexdigest()}
    try:
        value.update(builder.check_ios_library(raw, target))
    except ValueError:
        pass
    value.update(report or {})
    (framework.parent / "build-report.json").write_text(json.dumps(value))
    return framework


def build_ipa(tmp_path, framework):
    runtime, native, data, translations, source, unity, manifest, web = package_fixture(tmp_path)
    output = tmp_path / "unified.ipa"
    report = package.package(source, unity, runtime, native, data, translations, output, source_commit="b" * 40,
                             manifest=manifest, web_root=web, live_engine=framework)
    return output, report


def test_ipa_contains_the_signed_framework_and_every_agpl_notice(tmp_path):
    framework = engine(tmp_path)
    output, report = build_ipa(tmp_path, framework)
    proof = report["live_engine"]
    assert proof["included"] is True and proof["default_enabled"] is False and proof["device_execution_tested"] is False
    assert proof["exports"] == sorted(builder.C_ABI) and proof["ios_minimum_version"] == "13.0"
    with ZipFile(output) as archive:
        for name in ("IdolyLive", "Info.plist", "_CodeSignature/CodeResources"):
            assert archive.read(APP + "Frameworks/IdolyLive.framework/" + name) == (framework / name).read_bytes()
        assert archive.getinfo(APP + "Frameworks/IdolyLive.framework/IdolyLive").external_attr >> 16 & 0o111
        for name in builder.NOTICES:
            assert archive.read(APP + "LocalServer/licenses/native-live-engine/" + name) == (ROOT / "native-live-engine" / name).read_bytes()
        assert json.loads(archive.read(APP + "LocalServer/licenses/native-live-engine/source-manifest.json"))["upstream_commit"] == proof["upstream_commit"]
        assert not any(name.endswith((".a", "build-report.json")) for name in archive.namelist())


def test_an_app_without_the_engine_says_so_and_has_no_trace_of_it(tmp_path):
    output, report = build_ipa(tmp_path, None)
    assert report["live_engine"] == {"schema": 1, "included": False}
    with ZipFile(output) as archive:
        assert not any("IdolyLive" in name or "native-live-engine" in name for name in archive.namelist())


def test_host_looks_for_the_library_exactly_where_the_package_puts_it():
    from idoly_local import ios_host
    assert ios_host.LIVE_ENGINE == "Frameworks/IdolyLive.framework/IdolyLive"
    assert builder.IOS_INSTALL_NAME == "@rpath/" + ios_host.LIVE_ENGINE.removeprefix("Frameworks/")


@pytest.mark.parametrize("change,message", [
    ({"exports": (*builder.C_ABI, "main")}, "export only the C ABI"),
    ({"imports": ("sigaction",)}, "process guard"),
    ({"dependencies": ["/usr/lib/libSystem.B.dylib"]}, "unexpected dependencies"),
    ({"minimum": 14 << 16}, "minimum iOS 13.0"),
    ({"signed": False}, "Unsigned framework"),
    ({"platforms": [7]}, "platform differs"),
    ({"report": {"library_sha256": "0" * 64}}, "report differs"),
    ({"report": {"target": "ios-simulator"}}, "report differs"),
    ({"report": {"upstream_commit": "0" * 40}}, "report differs"),
    ({"report": {"exports": []}}, "report differs"),
])
def test_unaudited_engine_never_enters_a_package(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        package.live_engine_files(engine(tmp_path, **change), "device")


@pytest.mark.parametrize("damage,message", [("extra", "inventory"), ("unsigned", "inventory"), ("link", "symlink"),
                                            ("renamed", "Exact live engine"), ("no-report", "build-report.json")])
def test_engine_framework_inventory_is_exact(tmp_path, damage, message):
    framework = engine(tmp_path)
    if damage == "extra":
        (framework / "helper.dylib").write_bytes(b"other native code")
    elif damage == "unsigned":
        (framework / "_CodeSignature/CodeResources").unlink()
    elif damage == "link":
        (framework / "Headers").symlink_to(tmp_path)
    elif damage == "renamed":
        framework = framework.rename(framework.with_name("Other.framework"))
    else:
        (framework.parent / "build-report.json").unlink()
    with pytest.raises((ValueError, OSError), match=message):
        package.live_engine_files(framework, "device")


def test_simulator_stage_accepts_only_the_simulator_build_and_the_probe_audits_it(tmp_path):
    runtime, native, data, translations, _source, _unity, manifest, web = package_fixture(tmp_path, "simulator")
    with pytest.raises(ValueError):
        package.stage_app(runtime, native, data, translations, tmp_path / "Wrong.app", manifest=manifest,
                          web_root=web, live_engine=engine(tmp_path, "ios"))
    prepared = tmp_path / "Prepared.app"
    report = package.stage_app(runtime, native, data, translations, prepared, manifest=manifest, web_root=web,
                               live_engine=engine(tmp_path, "ios-simulator"))
    assert report["live_engine"]["platform"] == "iPhoneSimulator"
    probe = load("live_engine_probe_builder", "ios-unified/build_probe.py")
    assert "IdolyLive" in probe.audit_frameworks(prepared / "Frameworks", "simulator", require_signature=False)


def delivered(tmp_path, *, rewrite=None, report_changes=None):
    framework = engine(tmp_path)
    output, report = build_ipa(tmp_path, framework)
    members = tmp_path / "members"; members.mkdir()
    (members / "device-live-engine-build.json").write_bytes((framework.parent / "build-report.json").read_bytes())
    if rewrite is not None:
        with ZipFile(output) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        rewrite(entries, report)
        output = tmp_path / "rewritten.ipa"
        with ZipFile(output, "w") as archive:
            for name, raw in entries.items():
                archive.writestr(name, raw)
    report["live_engine"].update(report_changes or {})
    with ZipFile(output) as archive:
        delivery.verify_live_engine(archive, APP, report, members)


def test_delivery_binds_binary_notices_and_build_report_to_this_source(tmp_path):
    delivered(tmp_path)


def _replace(name, raw, *, keep_report):
    def rewrite(entries, report):
        entries[APP + name] = raw
        if not keep_report:
            report["member_sha256"][APP + name] = hashlib.sha256(raw).hexdigest()
    return rewrite


@pytest.mark.parametrize("options,code", [
    ({"rewrite": lambda entries, report: entries.pop(APP + "LocalServer/licenses/native-live-engine/LICENSE")}, "inventory"),
    ({"rewrite": _replace("Frameworks/IdolyLive.framework/extra", b"x", keep_report=False)}, "inventory"),
    ({"rewrite": _replace("LocalServer/licenses/native-live-engine/NOTICE", b"changed", keep_report=False)}, "notice"),
    ({"rewrite": _replace("Frameworks/IdolyLive.framework/IdolyLive", b"changed", keep_report=True)}, "member_sha256"),
    ({"rewrite": _replace("Frameworks/IdolyLive.framework/IdolyLive", b"changed", keep_report=False)}, "binary"),
    ({"report_changes": {"included": False}}, "report"),
    ({"report_changes": {"default_enabled": True}}, "report"),
    ({"report_changes": {"adapter_sha256": "0" * 64}}, "report"),
])
def test_delivery_rejects_a_changed_or_incomplete_engine(tmp_path, options, code):
    with pytest.raises(delivery.DeliveryError, match="live_engine_.*" + code):
        delivered(tmp_path, **options)


def test_published_release_verification_runs_the_engine_check():
    body = (ROOT / "ios-unified/delivery.py").read_text().split("\ndef verify_members(", 1)[1].split("\nclass ", 1)[0]
    assert "\n     verify_live_engine(z,prefix,report,members)\n" in body


SOURCE = "c" * 40


def preview_artifact(tmp_path, monkeypatch, change):
    """The files ios_files reads, with every unrelated guard answered as passed."""
    app = "Payload/IDOLY PRIDE.app/"
    framework = engine(tmp_path)
    files, proof = package.live_engine_files(framework, "device")
    entries = {app + name: path.read_bytes() for name, path in files.items()}
    fixed = {"Frameworks/IdolyEmbeddedServer.framework/IdolyEmbeddedServer": b"server", "Frameworks/IdolyPresentation.dylib": b"bridge",
             "LocalServer/ServerData.zip": b"data", "LocalServer/bundledTranslations.zip": b"text",
             "Info.plist": plistlib.dumps({"CFBundleVersion": stager.BUILD})}  # The day's build number, as the stager works it out from the version.
    entries.update({app + name: raw for name, raw in fixed.items()})
    digest = lambda raw: hashlib.sha256(raw).hexdigest()
    build = json.loads((framework.parent / "build-report.json").read_text())
    change(entries, proof, build, app)
    folder = tmp_path / "artifact"; folder.mkdir()
    ipa = folder / stager.ipa_name(SOURCE)
    with ZipFile(ipa, "w") as archive:
        for name, raw in entries.items():
            archive.writestr(name, raw)
    guards = {
        "mp4_preview_payload_guard": SimpleNamespace(verify_upgrade_proof=lambda _proof: None),
        "mp4_preview_ios_korean_guard": SimpleNamespace(POLICY="policy", REVISION="revision", verify_refresh_proof=lambda _proof: None,
                                                        output_pin=lambda: {"sha256": digest(b"data")}),
        "mp4_preview_simulator_guard": SimpleNamespace(validate_language_matrix_report=lambda _value: {"order": []},
                                                       validate_report=lambda _value: None)}
    real = stager.module
    monkeypatch.setattr(stager, "module", lambda name, path: guards.get(name) or real(name, path))
    monkeypatch.setattr(stager, "source_pins", lambda *_arguments: None)
    monkeypatch.setattr(stager, "mp4_native_sources", lambda _values: None)
    monkeypatch.setattr(stager, "korean_translation_proof", lambda _report, _platform: {"sha256": digest(b"text")})
    languages = [{"language": name, "resource_only_bundle": True} for name in ("ko", "ja", "en")]
    modules = ("mp4_audio_bundle", "mp4_audio_broker", "mp4_export_library", "mp4_titles", "ios_host", "resource_translation_runtime")
    written = {
        ipa.with_suffix(".report.json").name: {
            "source_commit": SOURCE, "runtime_target": "device", "original_SDK_members_unchanged": True,
            "Unity_patch": {"all_other_Unity_bytes_equal": True}, "fresh_presentation_source_build": {"fresh_source_build": True},
            "output_bytes": ipa.stat().st_size, "output_sha256": digest(ipa.read_bytes()),
            "client_languages": {"manifest": {"languages": {"ko": {}, "ja": {}, "en": {}}}},
            "server_data_provenance": {"schema": 1, "policy": "policy", "original_cohort": {}, "korean_master_refresh": {}},
            "member_sha256": {name: digest(raw) for name, raw in entries.items()}, "live_engine": proof},
        "device-live-engine-build.json": build,
        "build-environment.json": {"source_commit": SOURCE, "server_runs_in_process": True},
        "client-languages-build.json": {"source_commit": SOURCE},
        "client-language-runtime-check.json": {"status": "PASS", "languages": languages,
                                               "all_source_and_output_hashes_verified_by_runtime": True},
        "korean-translation-refresh.json": {}, "presentation-native-build.json": {"sha256": digest(b"bridge")},
        "device-native-build.json": {"codesign_strict_verified": True, "smoke_probe_only": False, "MachO": {"platform": 2},
                                     "post_sign_binary_sha256": digest(b"server")},
        "device-runtime-report.json": {"target": "device", "frameworks_codesign_verify_passed": True, "source_sha256": {
            "idoly_local." + name: stager.sha(ROOT / "src/idoly_local" / (name + ".py")) for name in modules}},
        "mp4-ui-compile.json": {"status": "PASS_APPLE_UIKIT_COMPILE_ONLY"},
        "mp4-codec-report.json": {"status": "PASS_SYNTHETIC_CODEC_ONLY", "exit_code": 0, "codecs_required": ["h264", "hevc"]},
        "simulator-smoke.json": {"status": "PASS", "fresh_local_state_before_launch": True, "native_probe": {},
            "cleanup": {"shutdown": True, "delete": True},
            "rpcs": [{"path": path, "grpc_status": 0, "request_encrypted": True, "response_encrypted": True}
                     for path in ("/api.System/Check", "/api.Auth/Login", "/api.Home/Enter")]}}
    for name, value in written.items():
        (folder / name).write_text(json.dumps(value))
    (folder / "SHA256SUMS").write_text(digest(ipa.read_bytes()) + "  " + ipa.name + "\n")
    return folder


def test_preview_stager_accepts_the_ipa_with_the_engine_and_its_notices(tmp_path, monkeypatch):
    paths, summary = stager.ios_files(preview_artifact(tmp_path, monkeypatch, lambda *_values: None), SOURCE)
    assert paths[0].name == stager.ipa_name(SOURCE)
    assert summary["live_engine_and_notices_source_bound"] is True
    assert summary["live_engine_device_execution_verified"] is False


def _without_engine(entries, proof, _build, app):
    for name in [name for name in entries if "IdolyLive" in name or "native-live-engine" in name]:
        del entries[name]
    proof.clear(); proof.update(schema=1, included=False)


@pytest.mark.parametrize("change,code", [
    (_without_engine, "report"),
    (lambda entries, proof, build, app: entries.pop(app + "LocalServer/licenses/native-live-engine/LICENSE"), "inventory"),
    (lambda entries, proof, build, app: entries.update({app + "LocalServer/licenses/native-live-engine/NOTICE": b"none"}), "notice"),
    (lambda entries, proof, build, app: build.update(process_guard_sha256="0" * 64), "report")])
def test_preview_stager_rejects_an_ipa_whose_engine_or_notices_differ(tmp_path, monkeypatch, change, code):
    with pytest.raises(ValueError, match="live_engine_" + code):
        stager.ios_files(preview_artifact(tmp_path, monkeypatch, change), SOURCE)


def unified_build(tmp_path, monkeypatch, *options, packager=lambda command: "--live-engine" in command):
    """Run ci_build.main with every tool replaced by one that only writes its outputs."""
    ci = load("live_engine_ci_main", "ios-unified/ci_build.py")
    value = lambda command, name: Path(command[command.index(name) + 1])

    def run(*command):
        command = [str(part) for part in command]
        script = next((Path(part).name for part in command if part.endswith(".py")), "")
        target = value(command, "--output") if "--output" in command else None
        if script == "build.py":
            target.mkdir()
            (target / "build-report.json").write_text("{}")
        elif script == "build_startup_translation_receipt.py":
            value(command, "--receipt").write_text("{}")
        elif script == "build_ios_client_languages.py":
            target.with_suffix(".json").write_text("{}")
        elif script == "prepare_runtime.py":
            target.mkdir()
            (target / "runtime-report.json").write_text("{}")
        elif script == "build_native.py":
            target.mkdir()
            (target / "IdolyEmbeddedServer").write_bytes(b"server")
            target.with_suffix(".build.json").write_text("{}")
        elif script == "package_unified.py" and "--stage-only" in command:
            target.mkdir()
            if packager(command):
                (target / "Frameworks/IdolyLive.framework").mkdir(parents=True)
                (target / "Frameworks/IdolyLive.framework/IdolyLive").write_bytes(b"engine")
        elif script == "package_unified.py":
            target.write_bytes(b"ipa")
            target.with_suffix(".report.json").write_text(json.dumps({"live_engine": {"included": packager(command)}}))

    def prepare_server_data(_inputs, work, output):
        return work / "ServerData.zip", output / "server-data-upgrade.json"

    pin = json.loads((ROOT / "ios-unified/runtime_inputs.json").read_text())["inputs"]["translations"]
    catalog = {"runtimes": [{"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-5", "version": "18.5", "isAvailable": True}]}
    answers = {"list": json.dumps(catalog).encode(), "--show-sdk-version": "18.5\n", "-version": "Xcode\n"}
    inputs, work, output = tmp_path / "inputs", tmp_path / "work", tmp_path / "output"
    inputs.mkdir()
    presentation = tmp_path / "presentation.dylib"
    monkeypatch.setattr(ci, "run", run)
    monkeypatch.setattr(ci, "prepare_server_data", prepare_server_data)
    monkeypatch.setattr(ci, "prepare_presentation_bridge", lambda *_paths: (presentation, tmp_path / "plan.json"))
    monkeypatch.setattr(ci, "_tool_module", lambda _name: SimpleNamespace(output_pin=lambda: {"sha256": "0" * 64, "bytes": 1},
                                                                          refresh=lambda *_paths, **_options: pin))
    monkeypatch.setattr(ci, "subprocess", SimpleNamespace(check_output=lambda command, **_options: next(
        answer for name, answer in answers.items() if name in command)))
    monkeypatch.setitem(sys.modules, "presentation_candidate", SimpleNamespace(
        compose=lambda _stock, _plan, unity: unity.with_suffix(".json").write_text("{}")))
    monkeypatch.setattr(ci, "sys", SimpleNamespace(platform="darwin", executable=sys.executable))
    monkeypatch.setattr(ci, "platform", SimpleNamespace(machine=lambda: "arm64"))
    monkeypatch.setenv("IDOLY_RELEASE_VERSION", "2026.12.29.2")
    monkeypatch.setattr(sys, "argv", ["ci_build.py", "--inputs", str(inputs), "--work", str(work), "--output", str(output),
                                      "--source-commit", SOURCE, *options])
    ci.main()
    return (output / "README.txt").read_text()


def test_unified_build_reports_the_engine_that_the_finished_packages_contain(tmp_path, monkeypatch):
    assert "live calculation engine is included" in unified_build(tmp_path, monkeypatch)
    explicit = tmp_path / "explicit"; explicit.mkdir()
    readme = unified_build(explicit, monkeypatch, "--without-live-engine")
    assert "This build has no live calculation engine" in readme and "engine is included" not in readme


@pytest.mark.parametrize("lost", ["device", "simulator"])
def test_unified_build_stops_when_a_package_lost_the_requested_engine(tmp_path, monkeypatch, lost):
    def packager(command):
        return "--live-engine" in command and ("simulator" if "--stage-only" in command else "device") != lost
    with pytest.raises(ValueError, match="differs from the request: missing"):
        unified_build(tmp_path, monkeypatch, packager=packager)
    assert not (tmp_path / "output/README.txt").exists()


@pytest.mark.parametrize("fails", [False, True])
def test_engine_build_leaves_no_read_only_folder_that_blocks_deleting_a_build(tmp_path, monkeypatch, fails):
    ci = load("live_engine_ci_cache", "ios-unified/ci_build.py")

    def run(*command):
        command = [str(value) for value in command]
        module = Path(command[command.index("--cache") + 1]) / "modcache/golang.org/toolchain@v0.0.1/bin"
        module.mkdir(parents=True)
        (module / "go").write_bytes(b"go")
        (module / "go").chmod(0o555)
        for folder in (module, *module.parents[:3]):
            folder.chmod(0o555)
        if fails:
            raise ci.subprocess.CalledProcessError(1, command)
        folder = Path(command[command.index("--output") + 1])
        folder.mkdir()
        (folder / "build-report.json").write_text("{}")

    monkeypatch.setattr(ci, "run", run)
    work, output = tmp_path / "work", tmp_path / "output"; work.mkdir(); output.mkdir()
    if fails:
        with pytest.raises(ci.subprocess.CalledProcessError):
            ci.build_live_engine("device", work, output, "go")
    else:
        ci.build_live_engine("device", work, output, "go")
    folders = [path for path in (work / "live-engine-cache").rglob("*") if path.is_dir()]
    assert len(folders) == 4 and all(path.stat().st_mode & stat.S_IRWXU == stat.S_IRWXU for path in folders)
    assert (folders[-1] / "go").stat().st_mode & 0o777 == 0o555  # The cached files stay as Go left them.


def test_unified_build_compiles_the_engine_first_and_passes_it_to_both_apps(tmp_path, monkeypatch):
    ci = load("live_engine_ci_build", "ios-unified/ci_build.py")
    commands = []

    def run(*command):
        command = [str(value) for value in command]
        commands.append(command)
        folder = Path(command[command.index("--output") + 1])
        folder.mkdir(parents=True)
        (folder / "build-report.json").write_text("{}")

    monkeypatch.setattr(ci, "run", run)
    work, output = tmp_path / "work", tmp_path / "output"; work.mkdir(); output.mkdir()
    for target, expected in (("device", "ios"), ("simulator", "ios-simulator")):
        framework = ci.build_live_engine(target, work, output, "/go/bin/go")
        assert framework == work / ("live-engine-" + target) / "IdolyLive.framework"
        assert commands[-1][commands[-1].index("--target") + 1] == expected
        assert commands[-1][commands[-1].index("--go") + 1] == "/go/bin/go"
        assert (output / (target + "-live-engine-build.json")).read_text() == "{}"
    source = (ROOT / "ios-unified/ci_build.py").read_text()
    assert source.index('build_live_engine("device"') < source.index("prepare_server_data(inputs,work,output)")
    assert "--without-live-engine" in source


def test_every_unified_build_job_installs_the_pinned_go_first():
    found = 0
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job in re.split(r"\n  (?=[a-z0-9-]+:\n    )", path.read_text()):
            if "ios-unified/ci_build.py" in job:
                found += 1
                assert "go-version: '1.27.3'" in job.split("ios-unified/ci_build.py", 1)[0], path.name
    assert found == 4


def test_engine_workflow_runs_on_every_branch_and_never_claims_a_device():
    source = (ROOT / ".github/workflows/verify-live-engine.yml").read_text()
    trigger = source.split("permissions:", 1)[0]
    assert "push:" in trigger and "branches" not in trigger and "'native-live-engine/**'" in trigger
    job = source.split("\n  ios:\n", 1)[1]
    assert "runs-on: macos-15" in job and "for target in ios ios-simulator" in job
    assert "check_ios_simulator.py" in job and "--python-runtime" in job
    assert "'device_execution_tested': False" in job and "'playcover_tested': False" in job


def test_every_ipa_stage_uses_the_packager_capacity():
    # A larger packager bound alone would build an IPA that delivery refuses.
    from tools import publish_optimized_release as publish
    capacity = json.loads((ROOT / "ios-unified/runtime_inputs.json").read_text())["capacity"]["max_ipa_bytes"]
    assert capacity == delivery.MAX_IPA == publish.BINARY_LIMITS[publish.IPA] < delivery.MAX_ARCHIVE
