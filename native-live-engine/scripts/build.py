#!/usr/bin/env python3
"""Verify the attributed sources and build the isolated local-rules C ABI."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
C_ABI = ("IdolyLiveABIVersion", "IdolyLiveFree", "IdolyLiveSimulate")
# Every app that contains the library ships these with it. The manifest pins the
# upstream files, the C ABI adapter and the iOS process guard; NOTICE says where
# the complete corresponding source is, including the build files.
NOTICES = ("LICENSE", "NOTICE", "third-party-licenses/Go-LICENSE", "third-party-licenses/Protobuf-LICENSE",
           "third-party-licenses/YAML-LICENSE", "third-party-licenses/YAML-NOTICE", "source-manifest.json")
# What decides the content of a library, beside the toolchain. The manifest pins
# every Go source; a packager compares these with its own checkout.
BUILD_INPUTS = ("source-manifest.json", "go.mod", "go.sum", "scripts/build.py")
IOS_FRAMEWORK = "IdolyLive.framework"
IOS_INSTALL_NAME = "@rpath/IdolyLive.framework/IdolyLive"
# The device minimum is the unified app's own. arm64 Simulators begin at iOS 14.
IOS_TARGETS = {
    "ios": {"sdk": "iphoneos", "triple": "arm64-apple-ios13.0", "minimum_os": "13.0",
            "platform": 2, "supported_platform": "iPhoneOS"},
    "ios-simulator": {"sdk": "iphonesimulator", "triple": "arm64-apple-ios14.0-simulator", "minimum_os": "14.0",
                      "platform": 7, "supported_platform": "iPhoneSimulator"},
}
IOS_DEPENDENCIES = {"/usr/lib/libSystem.B.dylib",
                    "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"}
# ios/process_guard.c answers these for the Go runtime inside the framework.
IOS_GUARDED_CALLS = {"chdir", "setrlimit", "sigaction"}
# No engine goroutine needs signal-based preemption. The runtime reads this
# linked default because iOS offers no environment that could carry GODEBUG.
IOS_GODEBUG = "asyncpreemptoff=1"
# The guard and the settings above were reviewed against this runtime's source.
IOS_GO = "go version go1.27.3 "
MAX_IOS_LIBRARY = 32 * 1024 * 1024


def verify_sources():
    manifest = json.loads((ROOT / "source-manifest.json").read_text())
    for entry in manifest["copied_files"]:
        path = (ROOT / entry["file"]).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError("Upstream manifest path leaves the module")
        raw = path.read_bytes()
        if len(raw) != entry["bytes"] or hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("Upstream source differs from its pin: " + entry["file"])
    if hashlib.sha256((ROOT / "cmd/livebridge/bridge.go").read_bytes()).hexdigest() != manifest["adapter_sha256"]:
        raise ValueError("C ABI adapter differs from its verified pin")
    if hashlib.sha256((ROOT / "ios/process_guard.c").read_bytes()).hexdigest() != manifest["ios_process_guard_sha256"]:
        raise ValueError("iOS process guard differs from its verified pin")
    return manifest


def build_inputs():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in BUILD_INPUTS}


def run(argv, env):
    result = subprocess.run([str(value) for value in argv], cwd=ROOT, env=env,
                            text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip())
    if result.stderr.strip():  # Keep linker and signing warnings in the build log.
        print(result.stderr.rstrip(), file=sys.stderr, flush=True)
    return result.stdout


def target_settings(target, ndk=None, *, system=None, machine=None):
    """Choose a compiler target; Apple execution is never inferred from Linux."""
    if target == "macos":
        system = platform.system() if system is None else system
        machine = platform.machine() if machine is None else machine
        if system != "Darwin" or machine != "arm64":
            raise ValueError("macos requires a native Apple Silicon Darwin/arm64 host")
        return {"GOOS": "darwin", "GOARCH": "arm64", "CC": "clang", "CXX": "clang++",
                "MACOSX_DEPLOYMENT_TARGET": "13.0"}, "libidoly_live.dylib"
    if target in IOS_TARGETS:
        system = platform.system() if system is None else system
        if system != "Darwin":
            raise ValueError(target + " requires a Darwin host with the Xcode iOS SDK")
        return {"GOOS": "ios", "GOARCH": "arm64"}, IOS_FRAMEWORK + "/IdolyLive"
    if target in ("android", "android-x86_64"):
        if ndk is None:
            raise ValueError("--ndk is required for Android")
        ndk = Path(ndk).resolve()
        if "Pkg.Revision = 26.3.11579264" not in (ndk / "source.properties").read_text():
            raise ValueError("This proof is pinned to NDK 26.3.11579264")
        compiler = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin"
        arch, triple = (("arm64", "aarch64") if target == "android" else ("amd64", "x86_64"))
        return {"GOOS": "android", "GOARCH": arch, "CC": str(compiler / (triple + "-linux-android26-clang")),
                "CXX": str(compiler / (triple + "-linux-android26-clang++"))}, "libidoly_live.so"
    if target == "linux":
        return {"GOOS": "linux", "GOARCH": "amd64", "CC": "cc", "CXX": "c++"}, "libidoly_live.so"
    raise ValueError("Unsupported build target")


def check_macos_library(raw):
    # Require a thin ARM64 MH_DYLIB. A Darwin label or filename is not enough.
    if (len(raw) < 32 or raw[:4] != b"\xcf\xfa\xed\xfe"
            or struct.unpack_from("<I", raw, 4)[0] != 0x0100000C
            or struct.unpack_from("<I", raw, 12)[0] != 6):
        raise ValueError("macos output must be a thin ARM64 Mach-O dynamic library")


def inspect_macho(raw):
    """Read the load commands and symbols of one thin little-endian 64-bit image."""
    def string(start, end):
        stop = raw.find(b"\0", start, end)
        if not 0 <= start < stop:
            raise ValueError("Mach-O string is not terminated")
        return raw[start:stop].decode("utf-8")
    if len(raw) < 32 or raw[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError("Expected a thin 64-bit Mach-O image")
    cpu, _subtype, kind, count, size = struct.unpack_from("<5I", raw, 4)
    result = {"cpu": cpu, "filetype": kind, "builds": [], "install_names": [], "dependencies": [],
              "rpaths": [], "exports": [], "imports": [], "signed": False}
    offset, end = 32, 32 + size
    if not count or end > len(raw):
        raise ValueError("Mach-O load commands are incomplete")
    for _ in range(count):
        if offset + 8 > end:
            raise ValueError("Mach-O load commands are incomplete")
        command, length = struct.unpack_from("<II", raw, offset)
        named = command in (0xC, 0xD, 0x80000018, 0x8000001F, 0x80000023, 0x8000001C)
        if length < (24 if command in (0x2, 0x32) else 16 if named else 8) or length % 8 or offset + length > end:
            raise ValueError("Mach-O load command size is invalid")
        if command == 0x32:  # LC_BUILD_VERSION
            build, minimum, sdk = struct.unpack_from("<3I", raw, offset + 8)
            result["builds"].append({"platform": build, "minimum_os": minimum, "sdk": sdk})
        elif named:  # LC_LOAD_DYLIB and its variants, LC_ID_DYLIB, LC_RPATH
            name = string(offset + struct.unpack_from("<I", raw, offset + 8)[0], offset + length)
            result["install_names" if command == 0xD else "rpaths" if command == 0x8000001C
                   else "dependencies"].append(name)
        elif command == 0x1D:  # LC_CODE_SIGNATURE
            result["signed"] = True
        elif command == 0x2:  # LC_SYMTAB
            table, symbols, strings, string_size = struct.unpack_from("<4I", raw, offset + 8)
            if table + symbols * 16 > len(raw) or strings + string_size > len(raw):
                raise ValueError("Mach-O symbol table is incomplete")
            for index in range(symbols):
                name, flags = struct.unpack_from("<IB", raw, table + index * 16)
                # External only: skip debugging, private-extern and local rows.
                if not flags & 0x01 or flags & 0xF0:
                    continue
                text = string(strings + name, strings + string_size).removeprefix("_")
                result["exports" if flags & 0x0E else "imports"].append(text)
        offset += length
    if offset != end:
        raise ValueError("Mach-O load commands are incomplete")
    return result


def check_ios_library(raw, target):
    """Check the actual iOS image, never the SDK or file name it was built with."""
    expected, image = IOS_TARGETS[target], inspect_macho(raw)
    def need(value, message):
        if not value:
            raise ValueError(target + " output " + message)
    need(len(raw) <= MAX_IOS_LIBRARY, "exceeds its size limit")
    need(image["cpu"] == 0x0100000C and image["filetype"] == 6, "must be a thin ARM64 Mach-O dynamic library")
    need([build["platform"] for build in image["builds"]] == [expected["platform"]],
         "was built for another Apple platform")
    major, minor = map(int, expected["minimum_os"].split("."))
    need(image["builds"][0]["minimum_os"] == major << 16 | minor << 8,
         "must have minimum iOS " + expected["minimum_os"])
    need(image["install_names"] == [IOS_INSTALL_NAME], "must use install name " + IOS_INSTALL_NAME)
    need(set(image["dependencies"]) == IOS_DEPENDENCIES and not image["rpaths"],
         "has unexpected dependencies: " + ", ".join(image["dependencies"] + image["rpaths"]))
    need(sorted(image["exports"]) == sorted(C_ABI), "must export only the C ABI: " + ", ".join(image["exports"][:16]))
    unguarded = IOS_GUARDED_CALLS & set(image["imports"])
    need(not unguarded, "does not use the process guard: " + ", ".join(sorted(unguarded)))
    need(IOS_GODEBUG.encode() in raw, "is missing the linked runtime default " + IOS_GODEBUG)
    need(image["signed"], "is not signed")
    sdk = image["builds"][0]["sdk"]
    return {"architecture": "arm64", "platform": expected["supported_platform"],
            "ios_minimum_version": expected["minimum_os"], "ios_sdk_version": f"{sdk >> 16}.{sdk >> 8 & 0xFF}",
            "install_name": IOS_INSTALL_NAME, "system_dependencies": sorted(image["dependencies"]),
            "exports": sorted(image["exports"]), "guarded_calls": sorted(IOS_GUARDED_CALLS),
            "linked_godebug": IOS_GODEBUG}


def ios_compiler(target, env):
    """Ask the selected Xcode for the compiler and SDK of one iOS platform."""
    sdk = IOS_TARGETS[target]["sdk"]
    compiler = run(["xcrun", "--sdk", sdk, "--find", "clang"], env).strip()
    root = run(["xcrun", "--sdk", sdk, "--show-sdk-path"], env).strip()
    return [compiler, "-target", IOS_TARGETS[target]["triple"], "-isysroot", root]


def link_ios_framework(target, compiler, archive, framework, env):
    """Wrap Go's c-archive, the only iOS build mode, in a signed framework.

    Loose dynamic libraries are neither accepted by the unified app's package
    audit nor signed by every sideloading tool; a flat framework is both. The
    header keeps room for tools that convert or sign the app, such as PlayCover.
    """
    if framework.exists():
        shutil.rmtree(framework)
    framework.mkdir()
    run([*compiler, "-dynamiclib", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fvisibility=hidden",
         ROOT / "ios/process_guard.c", "-Wl,-force_load," + str(archive), "-framework", "CoreFoundation",
         "-Wl,-install_name," + IOS_INSTALL_NAME, "-Wl,-headerpad_max_install_names", "-Wl,-S", "-Wl,-x",
         *("-Wl,-exported_symbol,_" + name for name in C_ABI), "-o", framework / "IdolyLive"], env)
    (framework / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "local.idoly.live-engine", "CFBundleName": "IdolyLive",
        "CFBundleExecutable": "IdolyLive", "CFBundlePackageType": "FMWK", "CFBundleVersion": "1",
        "CFBundleShortVersionString": "1.0", "MinimumOSVersion": IOS_TARGETS[target]["minimum_os"],
        "CFBundleSupportedPlatforms": [IOS_TARGETS[target]["supported_platform"]]}))
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", framework], env)
    run(["codesign", "--verify", "--strict", "--verbose=2", framework], env)


def check_android_library(raw, target):
    """Check the actual output architecture and every 16-KiB load segment."""
    machine = {"android": 183, "android-x86_64": 62}.get(target)
    if (machine is None or len(raw) < 64 or raw[:6] != b"\x7fELF\x02\x01"
            or struct.unpack_from("<HH", raw, 16) != (3, machine)):
        raise ValueError("Android output must be the selected 64-bit ELF dynamic library")
    offset = struct.unpack_from("<Q", raw, 32)[0]
    size, count = struct.unpack_from("<HH", raw, 54)
    if size < 56 or not count or offset + size * count > len(raw):
        raise ValueError("Android ELF program headers are incomplete")
    alignments = []
    for index in range(count):
        kind, _flags, file_offset, address, _physical, file_size, _memory, alignment = struct.unpack_from(
            "<IIQQQQQQ", raw, offset + index * size)
        if kind != 1:  # PT_LOAD
            continue
        if (alignment < 16384 or alignment & (alignment - 1)
                or (address - file_offset) % alignment or file_offset + file_size > len(raw)):
            raise ValueError("Android ELF load segments must support 16-KiB pages")
        alignments.append(alignment)
    if not alignments:
        raise ValueError("Android ELF has no load segments")
    return alignments


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--go", default=os.environ.get("IDOLY_GO_BINARY", "go"),
                        help="Go compiler path or name; beware unrelated /usr/bin/go programs")
    parser.add_argument("--target", choices=("linux", "android", "android-x86_64", "macos", *IOS_TARGETS), default="linux")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--ndk", type=Path)
    args = parser.parse_args(argv)
    manifest = verify_sources()
    if args.verify_only:
        print(json.dumps({"upstream_commit": manifest["upstream_commit"],
                          "upstream_files_plus_license_verified": len(manifest["copied_files"]),
                          "adapter_verified": True, "ios_process_guard_verified": True}))
        return
    try:
        target_env, library_name = target_settings(args.target, args.ndk)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    output = (args.output or ROOT / "build" / args.target).resolve()
    cache = (args.cache or ROOT / "build/cache").resolve()
    # The default output/cache are ignored. Prevent accidental overwrites of
    # the vendored source when a caller chooses another in-module directory.
    for directory in (output, cache):
        if directory == ROOT or (directory.is_relative_to(ROOT)
                                 and directory.relative_to(ROOT).parts[0] not in ("build", "dist", "cache")):
            parser.error("In-module outputs must stay in build/, dist/ or cache/")
    go = shutil.which(args.go)
    if go is None:
        parser.error("Go compiler not found; pass --go /path/to/bin/go")
    env = os.environ.copy()
    env.update({"GOCACHE": str(cache / "buildcache"), "GOMODCACHE": str(cache / "modcache"),
                "GOPATH": str(cache / "gopath"), "GOTMPDIR": str(cache / "tmp"), "CGO_ENABLED": "1"})
    for name in ("buildcache", "modcache", "gopath", "tmp"):
        (cache / name).mkdir(parents=True, exist_ok=True)
    try:
        version = run([go, "version"], env).strip()
    except (RuntimeError, OSError) as error:
        parser.error("Selected program is not a usable Go compiler; pass --go /path/to/bin/go. " + str(error))
    if not re.fullmatch(r"go version go\d+\.\d+(?:\.\d+)? \S+", version):
        parser.error("Selected program is not the Go compiler; /usr/bin/go may be a board-game program")
    if args.target in IOS_TARGETS and not version.startswith(IOS_GO):
        parser.error("iOS targets require Go 1.27.3, the runtime that ios/process_guard.c was reviewed against")
    env.update(target_env)
    output.mkdir(parents=True, exist_ok=True)
    library = output / library_name
    linker_flags, build_mode, build_output = "-s -w", "c-shared", library
    if args.target in ("android", "android-x86_64"):
        linker_flags += " -extldflags=-Wl,-z,max-page-size=16384"
    elif args.target == "macos":
        linker_flags += " -extldflags=-Wl,-install_name,@rpath/libidoly_live.dylib"
    elif args.target in IOS_TARGETS:
        compiler = ios_compiler(args.target, env)
        env["CC"] = env["CXX"] = shlex.join(compiler)
        linker_flags += " -X=runtime.godebugDefault=" + IOS_GODEBUG
        build_mode, build_output = "c-archive", output / "libidoly_live.a"
    run([go, "build", "-mod=readonly", "-buildvcs=false", "-trimpath", "-buildmode=" + build_mode,
         "-ldflags=" + linker_flags, "-o", build_output, "./cmd/livebridge"], env)
    dependencies = run([go, "list", "-mod=readonly", "-deps", "./cmd/livebridge"], env).splitlines()
    forbidden = [name for name in dependencies if any(value in name for value in
                 ("mongo", "grpc", "gofiber", "sqlcipher", "/db/", "/server/"))]
    if forbidden:
        raise ValueError("Unexpected server/DB dependency: " + ", ".join(forbidden))
    if args.target == "macos":
        check_macos_library(library.read_bytes())
        install_names = run(["otool", "-D", library], env).splitlines()
        if "@rpath/libidoly_live.dylib" not in [line.strip() for line in install_names]:
            raise ValueError("macos dynamic library must use a relocatable @rpath install name")
        run(["codesign", "--force", "--sign", "-", "--timestamp=none", library], env)
        run(["codesign", "--verify", "--strict", "--verbose=2", library], env)
    if args.target in IOS_TARGETS:
        link_ios_framework(args.target, compiler, build_output, library.parent, env)
    raw = library.read_bytes()
    report = {"target": args.target, "go_version": version, "upstream_commit": manifest["upstream_commit"],
              "abi_version": 1, "ruleset": manifest["ruleset"], "local_rules_only": True,
              "build_host": {"system": platform.system(), "machine": platform.machine()},
              "library_bytes": len(raw), "library_sha256": hashlib.sha256(raw).hexdigest(),
              "build_inputs": build_inputs(),
              "no_db_or_server_dependencies": True, "dependencies": dependencies,
              "official_score_equivalence": False}
    if args.target in ("android", "android-x86_64"):
        alignments = check_android_library(raw, args.target)
        report.update(ndk_revision="26.3.11579264", android_min_api=26,
                      linker_max_page_size=16384, device_execution_tested=False,
                      android_abi="arm64-v8a" if args.target == "android" else "x86_64",
                      architecture="arm64" if args.target == "android" else "x86_64",
                      elf_load_segment_alignment=alignments, elf_16k_load_alignment_verified=True)
    if args.target == "macos":
        report.update(architecture="arm64", macos_deployment_target="13.0",
                      install_name="@rpath/libidoly_live.dylib",
                      ad_hoc_codesign_verified=True, library_execution_tested=False,
                      full_simulation_tested=False)
    if args.target in IOS_TARGETS:
        report.update(check_ios_library(raw, args.target), framework=IOS_FRAMEWORK,
                      process_guard_sha256=hashlib.sha256((ROOT / "ios/process_guard.c").read_bytes()).hexdigest(),
                      ad_hoc_codesign_verified=True, library_execution_tested=False,
                      device_execution_tested=False, full_simulation_tested=False)
    (output / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "dependencies"}))


if __name__ == "__main__":
    main()
