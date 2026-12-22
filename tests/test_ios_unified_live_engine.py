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
    value = {"target": target, "go_version": "go version go1.27.3 darwin/arm64", "abi_version": 1, "ruleset": "live-v5",
             "upstream_commit": builder.verify_sources()["upstream_commit"], "no_db_or_server_dependencies": True,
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
