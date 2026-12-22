#!/usr/bin/env python3
"""Run the ios-simulator framework inside a new, disposable iOS Simulator.

Compiles tests/ios_abi_host.c, and with --python-runtime also a CPython host,
into one small app folder and starts them with simctl spawn.
Only the C ABI, its loading and the state of the process are checked. This is
neither a live simulation nor a device or PlayCover test.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import uuid

import build

ROOT = build.ROOT
DEADLINES = {"boot": 420, "tool": 180}


def run(command, *, timeout=DEADLINES["tool"], check=True):
    """Keep every tool's complete output in the CI log, also when it fails."""
    command = [str(value) for value in command]
    print("+ " + " ".join(command), flush=True)
    try:
        result = subprocess.run(command, text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"Timed out after {timeout}s: {command[0]} {command[1]}\n{error.stdout}\n{error.stderr}") from None
    if check and result.returncode:
        raise RuntimeError(f"Exit {result.returncode}: {' '.join(command[:4])}\n{result.stdout}\n{result.stderr}")
    if result.stderr.strip():
        print(result.stderr.rstrip(), file=sys.stderr, flush=True)
    return result.stdout


def version(value):
    return tuple(int(part) for part in str(value).split("."))


def choose_simulator(catalog, sdk):
    """Newest installed iOS runtime that the selected Xcode's SDK can drive."""
    runtimes = [row for row in catalog.get("runtimes", [])
                if row.get("isAvailable") is True and ".SimRuntime.iOS-" in str(row.get("identifier"))
                and (14,) <= version(row["version"]) and version(row["version"])[:2] <= version(sdk)[:2]]
    for runtime in sorted(runtimes, key=lambda row: version(row["version"]), reverse=True):
        for device in runtime.get("supportedDeviceTypes", []):
            if device.get("productFamily") == "iPhone":
                return runtime["identifier"], device["identifier"]
    installed = sorted(str(row.get("version")) for row in catalog.get("runtimes", []) if row.get("isAvailable"))
    raise ValueError(f"No available iPhone Simulator runtime matches iOS SDK {sdk}; installed: {installed}")


def compile_host(compiler, source, app, *flags):
    # Sign outside the app folder: inside it codesign would seal the whole app.
    built, executable = app.parent / source.stem, app / source.stem
    run([*compiler, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-I", ROOT / "include", source,
         *flags, "-Wl,-rpath,@executable_path/Frameworks", "-o", built])
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", built])
    built.replace(executable)
    (app / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "local.idoly.live-engine-check", "CFBundleExecutable": executable.name,
        "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0"}))
    return executable


def last_json(output):
    """The hosts print one JSON object as their final line."""
    lines = output.strip().splitlines()
    print(output, flush=True)
    value = json.loads(lines[-1]) if lines else None
    if not isinstance(value, dict) or value.get("ok") is not True:
        raise ValueError("Simulator host did not report success")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--framework", type=Path, required=True, help="ios-simulator IdolyLive.framework")
    parser.add_argument("--work", type=Path, required=True, help="New directory for the host apps")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--python-runtime", type=Path,
                        help="Simulator output of ios-unified/prepare_runtime.py; also checks ctypes on iOS CPython")
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        parser.error("The iOS Simulator requires macOS with Xcode")
    framework = args.framework.resolve(strict=True)
    image = build.check_ios_library((framework / "IdolyLive").read_bytes(), "ios-simulator")
    compiler = build.ios_compiler("ios-simulator", None)
    app = args.work.resolve() / "IdolyLiveCheck.app"
    app.mkdir(parents=True)
    library = app / "Frameworks" / build.IOS_FRAMEWORK / "IdolyLive"
    if args.python_runtime is not None:
        shutil.copytree(args.python_runtime, app, dirs_exist_ok=True)
    shutil.copytree(framework, library.parent)
    hosts = [[compile_host(compiler, ROOT / "tests/ios_abi_host.c", app, "-framework", "CoreFoundation"), library]]
    if args.python_runtime is not None:
        python = compile_host(compiler, ROOT / "tests/ios_python_host.c", app, "-I",
                              app / "Frameworks/Python.framework/Headers", "-F", app / "Frameworks", "-framework", "Python")
        hosts.append([python, app, ROOT / "tests/ios_python_check.py", library])

    sdk = run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"]).strip()
    runtime, device = choose_simulator(json.loads(run(["xcrun", "simctl", "list", "runtimes", "--json"])), sdk)
    created = run(["xcrun", "simctl", "create", "idoly-live-check-" + uuid.uuid4().hex[:8], device, runtime]).strip()
    try:
        run(["xcrun", "simctl", "boot", created])
        run(["xcrun", "simctl", "bootstatus", created, "-b"], timeout=DEADLINES["boot"])
        results = {command[0].name: last_json(run(["xcrun", "simctl", "spawn", created, *command]))
                   for command in hosts}
    finally:
        run(["xcrun", "simctl", "shutdown", created], check=False)
        run(["xcrun", "simctl", "delete", created], check=False)
    report = {"schema": 1, "ok": True, "simulator_runtime": runtime, "simulator_device_type": device,
              "simulator_sdk": sdk, "library": image, "hosts": results,
              "device_execution_tested": False, "full_simulation_tested": False}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("PASS_IOS_SIMULATOR_ABI " + ", ".join(results))


if __name__ == "__main__":
    main()
