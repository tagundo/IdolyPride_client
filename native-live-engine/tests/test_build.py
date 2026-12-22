"""Target selection must not turn a cross-build into an Apple runtime claim."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = load("live_engine_build", ROOT / "scripts/build.py")


def ios_image(target="ios", *, cpu=0x0100000C, filetype=6, platforms=None, minimum=None, name=build.IOS_INSTALL_NAME,
              dependencies=sorted(build.IOS_DEPENDENCIES), rpaths=(), exports=build.C_ABI, imports=("dlsym",),
              hidden=("sigaction", "chdir", "setrlimit"), signed=True, godebug=build.IOS_GODEBUG):
    """A complete little Mach-O image; no Apple tool or SDK is involved."""
    expected = build.IOS_TARGETS[target]
    if minimum is None:
        major, minor = map(int, expected["minimum_os"].split("."))
        minimum = major << 16 | minor << 8
    def path(command, value, fields):
        text = value.encode() + b"\0"
        size = (8 + 4 + 4 * fields + len(text) + 7) & ~7
        body = struct.pack("<III", command, size, 12 + 4 * fields) + bytes(4 * fields) + text
        return body.ljust(size, b"\0")
    commands = [struct.pack("<6I", 0x32, 24, platform, minimum, 0x120500, 0)
                for platform in (platforms if platforms is not None else [expected["platform"]])]
    commands += [path(0xD, name, 3)] + [path(0xC, value, 3) for value in dependencies]
    commands += [path(0x8000001C, value, 0) for value in rpaths]
    if signed:
        commands.append(struct.pack("<4I", 0x1D, 16, 32, 16))
    strings, rows = bytearray(b"\0"), []
    for symbols, flags in ((exports, 0x0F), (imports, 0x01), (hidden, 0x1F), (("local",), 0x0E)):
        for symbol in symbols:
            rows.append(struct.pack("<IBBHQ", len(strings), flags, 0, 0, 0))
            strings += b"_" + symbol.encode() + b"\0"
    size = sum(map(len, commands)) + 24
    table = 32 + size
    commands.append(struct.pack("<6I", 0x2, 24, table, len(rows), table + 16 * len(rows), len(strings)))
    header = struct.pack("<8I", 0xFEEDFACF, cpu, 0, filetype, len(commands), size, 0, 0)
    return header + b"".join(commands) + b"".join(rows) + bytes(strings) + godebug.encode() + b"\0"


# Starts a script as the pinned iOS CPython does: both streams already replaced.
IOS_STREAMS = """
import io, runpy, sys, types
script, outcome = sys.argv[1:]
class Engine:
    def __init__(self, library): pass
    def status(self): return {"included": True, "state": "not_loaded"}
    def check(self): return {"included": True, "state": "loaded", "verified": outcome == "works", "reason": None}
package, adapter, abi = (types.ModuleType(name) for name in ("idoly_local", "idoly_local.live_engine", "check_abi"))
adapter.DeferredLiveEngine = Engine
abi.check_abi = lambda library: {"ok": True, "platform": "ios", "machine": "arm64", "abi_version": 1,
                                 "invalid_cases": [], "parallel_invalid_calls": 16}
sys.modules.update({module.__name__: module for module in (package, adapter, abi)})
sys.argv = [script, "IdolyLive"]
sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
runpy.run_path(script, run_name="__main__")
"""


class SourcePinTests(unittest.TestCase):
    def test_every_changed_upstream_file_says_so_in_its_first_line_and_in_the_manifest(self):
        rows = json.loads((ROOT / "source-manifest.json").read_text())["copied_files"]
        self.assertEqual(sum(not row["verbatim"] for row in rows), 5)
        for row in rows:
            with self.subTest(file=row["file"]):
                first = (ROOT / row["file"]).read_text().splitlines()[0]
                self.assertEqual(first.startswith("// Modified for IdolyPride_client on "), not row["verbatim"])
                self.assertEqual({"upstream_sha256", "changes"} <= row.keys(), not row["verbatim"])
                self.assertNotEqual(row.get("upstream_sha256"), row["sha256"])

    def test_changed_guard_adapter_or_upstream_file_stops_the_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "native-live-engine"
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns("build", "dist", "cache", "__pycache__"))
            with mock.patch.object(build, "ROOT", root):
                build.verify_sources()
                for name, message in (("ios/process_guard.c", "process guard"), ("cmd/livebridge/bridge.go", "adapter"),
                                      ("internal/makino/live/engine.go", "Upstream source")):
                    raw = (root / name).read_bytes()
                    (root / name).write_bytes(raw + b"\n")
                    with self.subTest(name=name), self.assertRaisesRegex(ValueError, message):
                        build.verify_sources()
                    (root / name).write_bytes(raw)

    def test_every_input_of_a_build_is_named_with_its_current_hash(self):
        self.assertEqual(set(build.build_inputs()), {"source-manifest.json", "go.mod", "go.sum", "scripts/build.py"})
        # The manifest pins the C ABI adapter and every other Go source of the module.
        manifest = build.verify_sources()
        pinned = {row["file"] for row in manifest["copied_files"]} | {"cmd/livebridge/bridge.go"}
        sources = {path.relative_to(ROOT).as_posix() for path in ROOT.rglob("*.go")
                   if path.relative_to(ROOT).parts[0] not in ("build", "dist", "cache")}
        self.assertEqual(sources - pinned, set())

    def test_shipped_notice_leads_to_the_complete_corresponding_source(self):
        self.assertIn("NOTICE", build.NOTICES)
        self.assertIn("https://github.com/tagundo/IdolyPride_client folder native-live-engine/", (ROOT / "NOTICE").read_text())


class BuildTargetTests(unittest.TestCase):
    def test_android_targets_use_pinned_ndk_api26_and_distinct_architectures(self):
        with tempfile.TemporaryDirectory() as temporary:
            # macOS exposes temporary directories through the /var symlink.
            ndk = Path(temporary).resolve()
            (ndk / "source.properties").write_text("Pkg.Revision = 26.3.11579264\n")
            for target, arch, triple in (("android", "arm64", "aarch64"),
                                         ("android-x86_64", "amd64", "x86_64")):
                with self.subTest(target=target):
                    environment, filename = build.target_settings(target, ndk)
                    self.assertEqual(filename, "libidoly_live.so")
                    self.assertEqual(environment["GOOS"], "android")
                    self.assertEqual(environment["GOARCH"], arch)
                    prefix = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
                    self.assertEqual(environment["CC"], str(prefix / (triple + "-linux-android26-clang")))
                    self.assertEqual(environment["CXX"], str(prefix / (triple + "-linux-android26-clang++")))
            (ndk / "source.properties").write_text("Pkg.Revision = 27.0.0\n")
            with self.assertRaisesRegex(ValueError, "pinned"):
                build.target_settings("android-x86_64", ndk)
        with self.assertRaisesRegex(ValueError, "--ndk"):
            build.target_settings("android-x86_64")

    def test_android_output_must_match_architecture_and_all_16k_load_segments(self):
        def elf(machine, alignment=16384):
            raw = bytearray(120)
            raw[:6] = b"\x7fELF\x02\x01"
            struct.pack_into("<HH", raw, 16, 3, machine)
            struct.pack_into("<Q", raw, 32, 64)
            struct.pack_into("<HH", raw, 54, 56, 1)
            struct.pack_into("<IIQQQQQQ", raw, 64, 1, 5, 0, 0, 0, 120, 120, alignment)
            return bytes(raw)
        for target, machine in (("android", 183), ("android-x86_64", 62)):
            with self.subTest(target=target):
                self.assertEqual(build.check_android_library(elf(machine), target), [16384])
                with self.assertRaisesRegex(ValueError, "selected"):
                    build.check_android_library(elf(62 if machine == 183 else 183), target)
                with self.assertRaisesRegex(ValueError, "16-KiB"):
                    build.check_android_library(elf(machine, 4096), target)
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    build.check_android_library(elf(machine)[:80], target)

    def test_macos_requires_native_apple_silicon_host(self):
        for system, machine in (("Linux", "arm64"), ("Linux", "x86_64"), ("Darwin", "x86_64")):
            with self.subTest(system=system, machine=machine), self.assertRaisesRegex(ValueError, "Apple Silicon"):
                build.target_settings("macos", system=system, machine=machine)

    def test_macos_compiler_and_minimum_os_are_explicit(self):
        environment, filename = build.target_settings("macos", system="Darwin", machine="arm64")
        self.assertEqual(filename, "libidoly_live.dylib")
        self.assertEqual(environment, {"GOOS": "darwin", "GOARCH": "arm64", "CC": "clang", "CXX": "clang++",
                                       "MACOSX_DEPLOYMENT_TARGET": "13.0"})
        self.assertEqual(build.target_settings("linux")[1], "libidoly_live.so")

    def test_macos_report_requires_an_arm64_dynamic_library(self):
        header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6, 0, 0, 0, 0)
        build.check_macos_library(header)
        for wrong in (b"\x7fELF" + bytes(28), header[:20],
                      struct.pack("<8I", 0xFEEDFACF, 0x01000007, 0, 6, 0, 0, 0, 0),
                      struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 2, 0, 0, 0, 0)):
            with self.assertRaisesRegex(ValueError, "Mach-O"):
                build.check_macos_library(wrong)

    def test_ios_targets_require_an_apple_host_and_use_the_app_minimum(self):
        for target in build.IOS_TARGETS:
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "Darwin host"):
                build.target_settings(target, system="Linux", machine="arm64")
            environment, filename = build.target_settings(target, system="Darwin", machine="x86_64")
            self.assertEqual(environment, {"GOOS": "ios", "GOARCH": "arm64"})
            self.assertEqual(filename, "IdolyLive.framework/IdolyLive")
        app = (ROOT.parent / "ios-unified/native/build_native.py").read_text()
        self.assertIn("-apple-ios" + build.IOS_TARGETS["ios"]["minimum_os"] + "'", app)

    def test_ios_image_is_checked_for_platform_exports_dependencies_and_guard(self):
        for target in build.IOS_TARGETS:
            with self.subTest(target=target):
                report = build.check_ios_library(ios_image(target), target)
                self.assertEqual(report["exports"], sorted(build.C_ABI))
                self.assertEqual(report["ios_minimum_version"], build.IOS_TARGETS[target]["minimum_os"])
                self.assertEqual((report["architecture"], report["ios_sdk_version"]), ("arm64", "18.5"))
        rejected = (
            ({"cpu": 0x01000007}, "thin ARM64"), ({"filetype": 2}, "thin ARM64"),
            ({"platforms": [7]}, "another Apple platform"), ({"platforms": [1]}, "another Apple platform"),
            ({"platforms": [2, 6]}, "another Apple platform"), ({"minimum": 0x100000}, "minimum iOS 13.0"),
            ({"name": "@rpath/libidoly_live.dylib"}, "install name"),
            ({"dependencies": sorted(build.IOS_DEPENDENCIES) + ["/usr/lib/libresolv.9.dylib"]}, "libresolv"),
            ({"rpaths": ["/tmp/other"]}, "unexpected dependencies"),
            ({"exports": (*build.C_ABI, "crosscall2")}, "export only the C ABI: .*crosscall2"),
            ({"exports": build.C_ABI[:2]}, "export only the C ABI"),
            ({"imports": ("dlsym", "sigaction")}, "process guard: sigaction"),
            ({"imports": ("chdir",)}, "process guard: chdir"),
            ({"godebug": ""}, "asyncpreemptoff"), ({"signed": False}, "not signed"),
        )
        for change, message in rejected:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                build.check_ios_library(ios_image("ios", **change), "ios")
        with self.assertRaisesRegex(ValueError, "another Apple platform"):
            build.check_ios_library(ios_image("ios-simulator"), "ios")
        with mock.patch.object(build, "MAX_IOS_LIBRARY", 100), self.assertRaisesRegex(ValueError, "size limit"):
            build.check_ios_library(ios_image(), "ios")

    def test_ios_build_rejects_a_go_runtime_that_was_not_reviewed(self):
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(build.platform, "system", return_value="Darwin"), \
                mock.patch.object(build.shutil, "which", return_value="/usr/bin/go"), \
                mock.patch.object(build, "run", return_value="go version go1.28.0 darwin/arm64\n") as run, \
                mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            build.main(["--target", "ios", "--output", temporary + "/out", "--cache", temporary + "/cache"])
        self.assertEqual(run.call_count, 1)

    def test_malformed_macho_images_are_rejected_without_reading_past_the_end(self):
        image = ios_image()
        for broken in (b"", image[:31], b"\xca\xfe\xba\xbe" + image[4:], image[:40], image[:200],
                       image[:16] + struct.pack("<I", 0) + image[20:], image[:16] + struct.pack("<I", 99) + image[20:],
                       image[:36] + struct.pack("<I", 4) + image[40:], image[:36] + struct.pack("<I", 1 << 20) + image[40:],
                       struct.pack("<8I2I", 0xFEEDFACF, 0x0100000C, 0, 6, 1, 8, 0, 0, 0x32, 8)):
            with self.subTest(size=len(broken)), self.assertRaises(ValueError):
                build.inspect_macho(broken)
        symtab = image.index(struct.pack("<2I", 0x2, 24))
        with self.assertRaisesRegex(ValueError, "symbol table"):
            build.inspect_macho(image[:symtab + 12] + struct.pack("<I", 1 << 24) + image[symtab + 16:])

    def test_ios_framework_links_the_guard_and_exports_only_the_abi(self):
        commands = []
        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(build, "run", lambda argv, env: commands.append([str(value) for value in argv]) or ""):
            framework = Path(temporary) / build.IOS_FRAMEWORK
            framework.mkdir()
            (framework / "stale").write_text("previous build")
            build.link_ios_framework("ios", ["clang", "-target", "arm64-apple-ios13.0"], Path("/a/libidoly_live.a"),
                                     framework, {})
            self.assertEqual([path.name for path in framework.iterdir()], ["Info.plist"])
            info = build.plistlib.loads((framework / "Info.plist").read_bytes())
        self.assertEqual((info["CFBundleExecutable"], info["CFBundlePackageType"], info["MinimumOSVersion"],
                          info["CFBundleSupportedPlatforms"]), ("IdolyLive", "FMWK", "13.0", ["iPhoneOS"]))
        link = commands[0]
        self.assertTrue(any(value.endswith("ios/process_guard.c") for value in link))
        self.assertIn("-Wl,-force_load,/a/libidoly_live.a", link)
        self.assertEqual({value for value in link if value.startswith("-Wl,-exported_symbol,")},
                         {"-Wl,-exported_symbol,_" + name for name in build.C_ABI})
        self.assertEqual([command[0] for command in commands], ["clang", "codesign", "codesign"])

    def test_process_guard_keeps_the_apps_process_state(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.skipTest("A C compiler is required")
        # glibc defines RTLD_NEXT only for _GNU_SOURCE; Darwin always does.
        define = [] if sys.platform == "darwin" else ["-DRTLD_NEXT=((void *)-1L)"]
        with tempfile.TemporaryDirectory() as temporary:
            executable = Path(temporary) / "process-guard"
            subprocess.run([compiler, "-std=gnu11", "-Wall", "-Wextra", "-Werror", *define,
                            str(ROOT / "ios/process_guard.c"), str(ROOT / "tests/process_guard_test.c"),
                            "-o", str(executable), "-ldl"], check=True)
            result = subprocess.run([str(executable)], cwd=ROOT, text=True, capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (0, ""))


class SimulatorSelectionTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.dict(sys.modules, {"build": build}):
            self.check = load("live_engine_simulator_check", ROOT / "scripts/check_ios_simulator.py")

    def runtime(self, version, *, available=True, kind="iOS", families=("iPad", "iPhone")):
        return {"identifier": f"com.apple.CoreSimulator.SimRuntime.{kind}-" + version.replace(".", "-"),
                "version": version, "isAvailable": available,
                "supportedDeviceTypes": [{"identifier": family + "-" + version, "productFamily": family}
                                         for family in families]}

    def test_newest_iphone_runtime_not_newer_than_the_sdk_is_used(self):
        catalog = {"runtimes": [self.runtime("17.5"), self.runtime("18.5"), self.runtime("26.0"),
                                self.runtime("18.4", available=False), self.runtime("11.5", kind="watchOS")]}
        self.assertEqual(self.check.choose_simulator(catalog, "18.5"),
                         ("com.apple.CoreSimulator.SimRuntime.iOS-18-5", "iPhone-18.5"))
        with self.assertRaisesRegex(ValueError, "installed: .*26.0"):
            self.check.choose_simulator({"runtimes": [self.runtime("26.0")]}, "18.5")

    def test_the_created_simulator_is_deleted_even_when_a_host_fails(self):
        for hosts_succeed in (True, False):
            with self.subTest(hosts_succeed=hosts_succeed), tempfile.TemporaryDirectory() as temporary:
                root, commands = Path(temporary).resolve(), []
                framework, runtime = root / "built/IdolyLive.framework", root / "runtime"
                framework.mkdir(parents=True)
                (framework / "IdolyLive").write_bytes(ios_image("ios-simulator"))
                (runtime / "Frameworks/Python.framework").mkdir(parents=True)
                def run(command, **_options):
                    command = [str(value) for value in command]
                    commands.append(command)
                    if command[0] == "clang":
                        Path(command[-1]).write_bytes(b"host")
                    if command[-1] == "--show-sdk-version":
                        return "18.5\n"
                    if command[1:3] == ["simctl", "list"]:
                        return json.dumps({"runtimes": [self.runtime("18.5")]})
                    if command[1:3] == ["simctl", "create"]:
                        return "SIMULATOR\n"
                    if command[1:3] == ["simctl", "spawn"]:
                        if not hosts_succeed:
                            raise RuntimeError("Exit 1: FAILED line 1")
                        return json.dumps({"ok": True})
                    return ""
                arguments = ["--framework", str(framework), "--work", str(root / "work"),
                             "--report", str(root / "report.json"), "--python-runtime", str(runtime)]
                with mock.patch.object(self.check, "run", run), mock.patch("builtins.print"), \
                        mock.patch.object(self.check.sys, "platform", "darwin"), \
                        mock.patch.object(build, "ios_compiler", return_value=["clang"]):
                    if hosts_succeed:
                        self.check.main(arguments)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "FAILED line 1"):
                            self.check.main(arguments)
                self.assertEqual((root / "report.json").exists(), hosts_succeed)
                self.assertEqual(commands[-1], ["xcrun", "simctl", "delete", "SIMULATOR"])
                spawned = [command[4:] for command in commands if command[1:3] == ["simctl", "spawn"]]
                library = str(root / "work/IdolyLiveCheck.app/Frameworks/IdolyLive.framework/IdolyLive")
                self.assertEqual([Path(command[0]).name for command in spawned],
                                 ["ios_abi_host", "ios_python_host"][:len(spawned)])
                self.assertTrue(all(command[-1] == library for command in spawned))
                self.assertEqual(len(spawned), 2 if hosts_succeed else 1)

    def test_python_check_reports_through_the_pipes_that_ios_python_replaced(self):
        """The iOS interpreter starts scripts with both streams on the system log."""
        def execute(outcome):
            return subprocess.run([sys.executable, "-c", IOS_STREAMS, str(ROOT / "tests/ios_python_check.py"), outcome],
                                  text=True, capture_output=True, timeout=60)
        result = execute("works")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        with mock.patch("builtins.print"):
            self.assertTrue(self.check.last_json(result.stdout)["server_adapter_check"]["verified"])
        result = execute("fails")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertRegex(result.stderr, "(?s)Traceback.*AssertionError: .*'verified': False")

    def test_only_an_explicit_success_object_passes(self):
        with mock.patch("builtins.print"):
            self.assertEqual(self.check.last_json("log\n" + json.dumps({"ok": True})), {"ok": True})
            for output in ("", "{}", json.dumps({"ok": False}), json.dumps({"ok": True}) + "\ncrashed"):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    self.check.last_json(output)


if __name__ == "__main__":
    unittest.main()
