"""Unsigned structural boundaries only; no real key, JNI build or installation."""
import hashlib
import importlib.util
from pathlib import Path
import re
import struct
import sys
import time
import json
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import pytest


PATH = Path(__file__).resolve().parents[1] / "build_addon.py"
SPEC = importlib.util.spec_from_file_location("presentation_addon", PATH)
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)
ANDROID = "{http://schemas.android.com/apk/res/android}"


def java_jni_contract():
    # Keep the existing five declarations byte-compatible and add one String
    # snapshot method. This fixture is also used by actual ELF export tests.
    return ("public static native void start();\n"
            "public static native boolean configure(int schema, long revision, boolean custom, int quality, "
            "int fps, float scale, int maxBufferPixel, int aaMode, int shadow, boolean expandPhotography);\n"
            "public static native String status();\n"
            "public static native boolean configurePlayback(int schema, long revision, boolean waitForOrientation, boolean muteAudience);\n"
            "public static native String playbackStatus();\n"
            "public static native String renderProbeStatus();\n"
            "public static native boolean configureMedia(int schema, long revision, boolean useMasterCostumeOrder);\n"
            "public static native String wardrobeStatus();\n")


@pytest.fixture
def frozen_fixture(tmp_path, monkeypatch):
    root = tmp_path / "source"
    native = root / "client-presentation/native"
    java = root / "client-presentation/java/game/qualiarts/idolypride/presentation"
    java.mkdir(parents=True); native.mkdir()
    for name in ("PresentationProvider", "PresentationClient", "NativePresentation"):
        (java / (name + ".java")).write_text("class " + name + " {" + (java_jni_contract() if name == "NativePresentation" else "") + "}")
    (native / "bridge.cpp").write_text("#define HOOK(entry, x, y) x\nHOOK(one, a, b)\n")
    (native / "profile.json").write_text(json.dumps({"aliases": {"one": {}}}))
    (native / "profile.hpp").write_text("// pinned profile")
    (native / "orientation.hpp").write_text("// pinned transition")
    (native / "playback_config.hpp").write_text("// pinned setting")
    for name in ("client-presentation/build_addon.py", "client-presentation/AndroidManifest.template",
                 "client-presentation/licenses/" + tool.RUNTIME_NOTICE,
                 "android-diagnostics/native/SHADOWHOOK-LICENSE", "android-diagnostics/native/THIRD-PARTY-NOTICES.txt"):
        path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b"public source")
    blobs = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    commit = "a" * 40
    def git(where, action, ref, *, limit):
        assert where == root and action == "show" and ref.startswith(commit + ":")
        return blobs[ref.split(":", 1)[1]]
    monkeypatch.setattr(tool.pybundle, "_git", git)
    return root, commit


def test_frozen_inventory_covers_both_rotation_headers_and_rejects_drift(frozen_fixture):
    root, commit = frozen_fixture
    sources = tool.frozen_sources(commit, root=root)
    assert "client-presentation/native/orientation.hpp" in sources
    assert "client-presentation/native/playback_config.hpp" in sources
    (root / "client-presentation/native/orientation.hpp").write_text("changed")
    with pytest.raises(ValueError, match="frozen commit"):
        tool.frozen_sources(commit, root=root)


def test_only_the_bridge_source_may_exceed_the_common_source_bound(frozen_fixture, monkeypatch):
    root, commit = frozen_fixture
    blobs, limits = {}, {}
    def git(where, action, ref, *, limit):
        name = ref.split(":", 1)[1]
        limits[name] = limit
        return blobs.get(name, (root / name).read_bytes())
    monkeypatch.setattr(tool.pybundle, "_git", git)
    bridge, other = root / tool.NATIVE_BRIDGE_SOURCE, root / "client-presentation/native/orientation.hpp"
    source = bridge.read_bytes()
    bridge.write_bytes(source + b"/" * tool.MAX_SOURCE)
    assert tool.NATIVE_BRIDGE_SOURCE in tool.frozen_sources(commit, root=root)
    assert tool.native_profile_counts(root) == (1, 1)
    assert limits.pop(tool.NATIVE_BRIDGE_SOURCE) == tool.MAX_BRIDGE_SOURCE and set(limits.values()) == {tool.MAX_SOURCE}
    blobs[tool.NATIVE_BRIDGE_SOURCE] = source  # The larger bound still compares every byte.
    with pytest.raises(ValueError, match="frozen commit"): tool.frozen_sources(commit, root=root)
    blobs.clear(); bridge.write_bytes(source + b"/" * tool.MAX_BRIDGE_SOURCE)
    with pytest.raises(ValueError, match="bounded"): tool.frozen_sources(commit, root=root)
    with pytest.raises(ValueError, match="bounded"): tool.native_profile_counts(root)
    bridge.write_bytes(source); other.write_bytes(b"/" * (tool.MAX_SOURCE + 1))
    with pytest.raises(ValueError, match="bounded"): tool.frozen_sources(commit, root=root)


def test_current_native_sources_fit_the_release_bounds():
    aliases = json.loads((tool.ROOT / "client-presentation/native/profile.json").read_text())["aliases"]
    prefixes, hooks = tool.native_profile_counts()
    assert prefixes == len(aliases) and 0 < hooks <= prefixes
    for name in tool.native_source_paths():
        assert (tool.ROOT / name).stat().st_size <= tool.source_limit(name), name


def test_real_tree_native_profile_counts_match_profile_and_hook_tables():
    """The shipped sources, not a fixture: growth or drift must fail here first."""
    native = tool.ROOT / "client-presentation/native"
    aliases = json.loads((native / "profile.json").read_bytes())["aliases"]
    bridge = (native / "bridge.cpp").read_text(encoding="utf-8")
    # Count the installed table rows between each macro's #define and #undef,
    # independently of the whole-file scan inside native_profile_counts.
    rows = []
    for macro in ("SHARED_HOOK", "HOOK"):
        table = re.findall(r"^#define " + macro + r"\([^\n]*\n(.*?)^#undef " + macro + r"$", bridge, re.M | re.S)
        assert len(table) == 1
        names = re.findall(r"(?<!\w)" + macro + r"\((\w+),", table[0])
        assert names
        rows += names
    assert len(rows) == len(set(rows)) and set(rows) <= aliases.keys()
    assert tool.native_profile_counts() == (len(aliases), len(rows))


def test_native_receipt_requires_exact_commit_sources_artifact_and_profile(frozen_fixture, tmp_path, monkeypatch):
    root, commit = frozen_fixture
    sources = tool.frozen_sources(commit, root=root)
    path = tmp_path / "libidoly_presentation.so"; path.write_bytes(b"x" * 120)
    sha = tool.digest(path)
    receipt = {"source_commit": commit, "sha256": sha, "bytes": 120,
               "profile_prefix_count": 1, "profile_hook_count": 1,
               "source_unchanged_during_build": True,
               "source_sha256": {name: sources[name] for name in tool.native_source_paths(root)}}
    proof = path.with_name("build-receipt.json")
    proof.write_text(json.dumps(receipt))
    monkeypatch.setattr(tool, "check_elf", lambda path: [16384])
    monkeypatch.setattr(tool, "check_jni", lambda path, **kwargs: tool.expected_jni_exports(root=root))
    assert tool.verified_native(path, commit, sources, root=root)["sha256"] == sha
    for key, value in (("source_commit", "b" * 40), ("profile_hook_count", 2),
                       ("profile_prefix_count", 2), ("source_unchanged_during_build", False),
                       ("sha256", "0" * 64), ("bytes", 121), ("source_sha256", {})):
        proof.write_text(json.dumps({**receipt, key: value}))
        with pytest.raises(ValueError, match="frozen compile inputs"):
            tool.verified_native(path, commit, sources, root=root)
    proof.write_text(json.dumps(receipt)); path.write_bytes(b"y" * 120)
    with pytest.raises(ValueError, match="frozen compile inputs"):
        tool.verified_native(path, commit, sources, root=root)


def test_public_receipts_reject_duplicate_keys_links_and_oversize(tmp_path):
    path = tmp_path / "proof.json"; path.write_text('{"schema":1,"schema":2}')
    with pytest.raises(ValueError, match="Duplicate"): tool.read_public_json(path)
    link = tmp_path / "link"; link.symlink_to(path)
    with pytest.raises(ValueError, match="regular"): tool.read_public_json(link)
    path.write_bytes(b"x" * (256 * 1024 + 1))
    with pytest.raises(ValueError, match="bounded"): tool.read_public_json(path)


def test_new_feature_accepts_only_exact_source_bound_members(frozen_fixture, tmp_path, monkeypatch):
    root, commit = frozen_fixture
    sources = tool.frozen_sources(commit, root=root)
    native = synthetic_jni_elf(tool.expected_jni_exports(root=root))
    sha = hashlib.sha256(native).hexdigest()
    monkeypatch.setattr(tool, "license_hashes", lambda profile: {})
    marker = tool.feature_marker("diagnostics", sha)
    path = tmp_path / "diagnostics.apk"
    members = {"classes.dex": b"new own Java DEX", "AndroidManifest.xml": b"own feature manifest",
               tool.LIBRARY: native, tool.MARKER: json.dumps(marker).encode()}
    with ZipFile(path, "w") as archive:
        for name, raw in members.items(): archive.writestr(name, raw)
    proof = {**marker, "source_commit": commit, "source_sha256": sources,
             "addon_apk_sha256": tool.digest(path), "addon_bytes": path.stat().st_size,
             "signature_and_alignment_verified": True, "base_unchanged": True,
             "member_sha256": {name: hashlib.sha256(raw).hexdigest() for name, raw in members.items()},
             "native_input": {"source_commit": commit, "sha256": sha, "bytes": len(native),
                 "source_sha256": {name: sources[name] for name in tool.native_source_paths(root)},
                 "profile_prefix_count": 1, "profile_hook_count": 1,
                 "jni_exports": tool.expected_jni_exports(root=root), "jni_method_count": 8}}
    receipt = path.with_suffix(".provenance.json")
    receipt.write_text(json.dumps(proof))
    assert tool.verified_feature(path, commit, sources, root=root) == proof
    for key, value in (("source_commit", "b" * 40), ("source_sha256", {}),
                       ("signature_and_alignment_verified", False), ("member_sha256", {}),
                       ("native_input", {**proof["native_input"], "jni_exports": proof["native_input"]["jni_exports"][:-1]}),
                       ("native_input", {**proof["native_input"], "jni_method_count": 6})):
        receipt.write_text(json.dumps({**proof, key: value}))
        with pytest.raises(ValueError): tool.verified_feature(path, commit, sources, root=root)
    receipt.write_text(json.dumps(proof))
    with ZipFile(path, "a") as archive: archive.writestr("classes2.dex", b"unexpected SDK")
    with pytest.raises(ValueError): tool.verified_feature(path, commit, sources, root=root)


def synthetic_jni_elf(names):
    strings = bytearray(b'\0'); symbols = bytearray(24)
    for name in names:
        symbols.extend(struct.pack('<IBBHQQ',len(strings),0x12,0,1,0,0))
        strings.extend(name.encode()+b'\0')
    raw = bytearray(64+3*64);raw[:6]=b'\x7fELF\x02\x01'
    struct.pack_into('<Q',raw,40,64);struct.pack_into('<HH',raw,58,64,3)
    struct.pack_into('<II4QII2Q',raw,128,0,3,0,0,len(raw),len(strings),0,0,1,0)
    symbol_start=len(raw)+len(strings)
    struct.pack_into('<II4QII2Q',raw,192,0,11,0,0,symbol_start,len(symbols),1,0,8,24)
    raw.extend(strings);raw.extend(symbols)
    return bytes(raw)


def test_exact_eight_jni_methods_include_render_probe_media_and_wardrobe_without_type_confusion(tmp_path):
    prefix = 'Java_game_qualiarts_idolypride_presentation_NativePresentation_'
    java=tmp_path/'client-presentation/java/game/qualiarts/idolypride/presentation/NativePresentation.java'
    java.parent.mkdir(parents=True);java.write_text(java_jni_contract())
    names = {'JNI_OnLoad', *(prefix + name for name in ('start', 'configure', 'status',
              'configurePlayback', 'playbackStatus', 'renderProbeStatus', 'configureMedia', 'wardrobeStatus'))}
    library=tmp_path/'native.so';library.write_bytes(synthetic_jni_elf(sorted(names)))
    assert tool.native_jni_exports(library)==names
    assert tool.check_jni(library,root=tmp_path)==sorted(names)
    # A playback export cannot stand in for configure; a status-prefixed name
    # cannot stand in for the new renderProbeStatus native method.
    for replacement in [names - {prefix+'configure'}, names - {prefix+'renderProbeStatus'},
                        names - {prefix+'wardrobeStatus'},
                        names | {prefix+'renderProbeStatusExtra'}]:
        library.write_bytes(synthetic_jni_elf(sorted(replacement)))
        with pytest.raises(ValueError,match='exactly'):tool.check_jni(library,root=tmp_path)
    library.write_bytes(synthetic_jni_elf(sorted(names)))
    for changed in [java_jni_contract().replace('String renderProbeStatus()', 'boolean renderProbeStatus()'),
                    java_jni_contract().replace('renderProbeStatus()', 'renderProbeStatus(int unexpected)'),
                    java_jni_contract().replace('String wardrobeStatus()', 'boolean wardrobeStatus()'),
                    java_jni_contract()+'public static native String renderProbeStatus();',
                    java_jni_contract().replace('public static native String renderProbeStatus();', '')]:
        java.write_text(changed)
        with pytest.raises(ValueError,match='JNI'):tool.check_jni(library,root=tmp_path)


@pytest.mark.parametrize("drift", ["missing-probe", "extra-prefix-method"])
def test_feature_rejects_native_export_drift_even_when_receipt_lists_eight_methods(frozen_fixture, tmp_path, monkeypatch, drift):
    root, commit = frozen_fixture
    sources = tool.frozen_sources(commit, root=root)
    expected = tool.expected_jni_exports(root=root)
    actual = set(expected)
    if drift == "missing-probe":
        actual.remove(tool.JNI_PREFIX + "renderProbeStatus")
    else:
        actual.add(tool.JNI_PREFIX + "renderProbeStatusExtra")
    native = synthetic_jni_elf(sorted(actual))
    sha = hashlib.sha256(native).hexdigest()
    monkeypatch.setattr(tool, "license_hashes", lambda profile: {})
    marker = tool.feature_marker("diagnostics", sha)
    path = tmp_path / "diagnostics.apk"
    members = {"classes.dex": b"own Java DEX checked elsewhere", "AndroidManifest.xml": b"own feature manifest",
               tool.LIBRARY: native, tool.MARKER: json.dumps(marker).encode()}
    with ZipFile(path, "w") as archive:
        for name, raw in members.items(): archive.writestr(name, raw)
    proof = {**marker, "source_commit": commit, "source_sha256": sources,
             "addon_apk_sha256": tool.digest(path), "addon_bytes": path.stat().st_size,
             "signature_and_alignment_verified": True, "base_unchanged": True,
             "member_sha256": {name: hashlib.sha256(raw).hexdigest() for name, raw in members.items()},
             "native_input": {"source_commit": commit, "sha256": sha, "bytes": len(native),
                 "source_sha256": {name: sources[name] for name in tool.native_source_paths(root)},
                 "profile_prefix_count": 1, "profile_hook_count": 1,
                 "jni_exports": expected, "jni_method_count": 8}}
    path.with_suffix(".provenance.json").write_text(json.dumps(proof))
    # All source/member identities agree. The raw ELF still cannot omit or add
    # a method merely because its public receipt claims the expected inventory.
    with pytest.raises(ValueError, match="Feature native JNI exports"):
        tool.verified_feature(path, commit, sources, root=root)


def test_raw_native_export_reader_preserves_the_small_library_bound():
    with pytest.raises(ValueError, match="bounded"):
        tool.native_jni_exports_bytes(b'x' * (tool.MAX_NATIVE + 1))


@pytest.mark.parametrize("profile", ["diagnostics", "resources"])
def test_feature_manifest_inherits_base_and_has_only_own_unexported_provider(profile):
    tree = ET.fromstring(tool.manifest(profile))
    assert tree.get("package") == tool.PROFILES[profile]["package"]
    assert tree.get("split") == "idoly_presentation" and tree.get(ANDROID + "isFeatureSplit") == "true"
    assert tree.get(ANDROID + "versionCode") == "414"
    assert tree.find("uses-sdk").attrib == {ANDROID + "minSdkVersion": "28", ANDROID + "targetSdkVersion": "34"}
    app = tree.find("application")
    assert app.attrib == {ANDROID + "hasCode": "true"}
    assert len(app) == 1 and app[0].tag == "provider" and app[0].get(ANDROID + "exported") == "false"
    assert app[0].get(ANDROID + "authorities") == tool.PROFILES[profile]["package"] + ".idoly.presentation"
    assert not list(tree.findall("uses-permission")) and not list(app.findall("activity"))


def test_base_zip_entry_hash_is_streamed_and_requires_one_bounded_member(tmp_path):
    path = tmp_path / "base.apk"
    with ZipFile(path, "w") as archive: archive.writestr(tool.BOOTSTRAP, b"synthetic native")
    with ZipFile(path) as archive:
        assert tool.member_hash(archive, tool.BOOTSTRAP) == hashlib.sha256(b"synthetic native").hexdigest()
        with pytest.raises(ValueError): tool.member_hash(archive, "missing")


def test_profile_requires_existing_diag_dependency_but_refuses_resources_dependency_collision(tmp_path, monkeypatch):
    native = b"synthetic native"
    monkeypatch.setattr(tool, "BOOTSTRAP_SHA256", hashlib.sha256(native).hexdigest())
    path = tmp_path / "base.apk"
    with ZipFile(path, "w") as archive: archive.writestr(tool.BOOTSTRAP, native)
    with ZipFile(path) as archive:
        tool.check_base_members(archive, "resources")
        with pytest.raises(ValueError): tool.check_base_members(archive, "diagnostics")
    with ZipFile(path, "a") as archive: archive.writestr(next(iter(tool.SHADOW_HASHES)), b"unexpected library")
    with ZipFile(path) as archive:
        with pytest.raises(ValueError, match="conflicting"): tool.check_base_members(archive, "resources")


def test_tool_output_and_silent_runtime_are_bounded_and_reaped():
    started = time.monotonic()
    with pytest.raises(ValueError, match="timed out"):
        tool._run([sys.executable, "-c", "import time;time.sleep(10)"], {}, timeout=.1)
    assert time.monotonic() - started < 2
    with pytest.raises(ValueError, match="output exceeded"):
        tool._run([sys.executable, "-c", "import sys;sys.stdout.write('x'*1100000)"], {}, timeout=3)


def test_existing_v3_base_is_verified_but_new_split_still_requires_v2(monkeypatch):
    certificate = tool.PROFILES["diagnostics"]["certificate"]
    output = ("Signer #1 certificate SHA-256 digest: " + certificate + "\n"
              + "Verified using v2 scheme (APK Signature Scheme v2): false\n"
              + "Verified using v3 scheme (APK Signature Scheme v3): true\n")
    monkeypatch.setattr(tool, "_run", lambda *a, **k: (output, 0))
    assert tool.signature([], Path("base.apk"), certificate, {}, existing_base=True) == output
    with pytest.raises(ValueError): tool.signature([], Path("new.apk"), certificate, {})
    with pytest.raises(ValueError): tool.signature([], Path("base.apk"), "f" * 64, {}, existing_base=True)


@pytest.mark.parametrize("alignment", [4096, 16384])
def test_native_arm64_load_alignment_boundary(tmp_path, alignment):
    raw = bytearray(120); raw[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<H", raw, 18, 183); struct.pack_into("<Q", raw, 32, 64)
    struct.pack_into("<HH", raw, 54, 56, 1)
    struct.pack_into("<II6Q", raw, 64, 1, 5, 0, 0, 0, len(raw), len(raw), alignment)
    path = tmp_path / "lib.so"; path.write_bytes(raw)
    if alignment == 4096:
        with pytest.raises(ValueError): tool.check_elf(path)
    else: assert tool.check_elf(path) == [16384]


def test_bundle_manifest_has_fixed_profile_assets_and_rejects_changed_identity():
    profile = tool.PROFILES["diagnostics"]
    report = {"profile": "diagnostics", "target_package": profile["package"], "base_version_code": 414,
        "certificate_sha256": profile["certificate"], "split_id": tool.SPLIT,
        "signature_and_alignment_verified": True, "addon_bytes": 8000, "addon_apk_sha256": "a" * 64,
        "supported_installation_modes": list(tool.SUPPORTED_INSTALLATION_MODES),
        "required_base_members": tool.required_base_members("diagnostics")}
    manifest = tool.bundle_manifest([report])
    assert manifest["profiles"][0]["asset"] == "presentation/diagnostics.apk"
    for change in ({"target_package": "game.qualiarts.idolypride"}, {"addon_bytes": tool.MAX_ADDON + 1},
                   {"certificate_sha256": "b" * 64}, {"base_version_code": 415},
                   {"supported_installation_modes": ["MODE_INHERIT_EXISTING", "MODE_FULL_INSTALL"]},
                   {"supported_installation_modes": ["MODE_FULL_INSTALL"]},
                   {"supported_installation_modes": "MODE_FULL_INSTALL"},
                   {"required_base_members": {}}, {"required_base_members": {tool.BOOTSTRAP: "f" * 64}}):
        with pytest.raises(ValueError): tool.bundle_manifest([{**report, **change}])
    with pytest.raises(ValueError): tool.bundle_manifest([report, report])


@pytest.mark.parametrize("profile", ["diagnostics", "resources"])
def test_static_runtime_notice_is_in_both_profiles_and_dependency_notices_are_pinned(profile):
    members = tool.license_members(profile)
    assert {name: hashlib.sha256(raw).hexdigest() for name, raw in members.items()} == tool.license_hashes(profile)
    notice = members[tool.LICENSE_PREFIX + tool.RUNTIME_NOTICE]
    assert all(value in notice for value in (b"Component: compiler-rt", b"Component: libc++abi", b"Component: libunwind",
        b"LLVM Exceptions to the Apache 2.0 License", b"Copyright (c) 2009-2019", b"Copyright (c) 2011-2019"))
    assert (tool.LICENSE_PREFIX + "SHADOWHOOK-LICENSE" in members) == (profile == "resources")


@pytest.mark.parametrize("explicit", (True, False))
def test_build_resource_callback_is_explicit_and_default_strict_guard_is_preserved(tmp_path, monkeypatch, explicit):
    import os
    from types import SimpleNamespace
    import build_android_server_manual as limits
    base, native = tmp_path / "base.apk", tmp_path / "native.so"
    base.write_bytes(b"stable base fixture"); native.write_bytes(b"stable native fixture")
    monkeypatch.setattr(tool, "frozen_sources", lambda *_: {})
    monkeypatch.setattr(tool, "verified_native", lambda *_: {})
    monkeypatch.setattr(tool, "check_elf", lambda *_: [16384])
    class StopAtGuard(Exception):
        pass
    calls = []
    def strict(root):
        calls.append(("strict", root)); raise StopAtGuard()
    def selected(root):
        calls.append(("selected", root)); raise StopAtGuard()
    monkeypatch.setattr(limits, "_resource_guard", strict)
    args = SimpleNamespace(source_commit="1" * 40, profile="diagnostics", base_apk=base,
        native_library=native, output=tmp_path / "output.apk", jdk_bin=tmp_path,
        build_tools=tmp_path, android_jar=tmp_path / "android.jar")
    old_umask = os.umask(0o077)
    try:
        with pytest.raises(StopAtGuard):
            tool.build(args, **({"resource_guard": selected} if explicit else {}))
    finally:
        os.umask(old_umask)
    assert calls == [("selected" if explicit else "strict", tool.ROOT)]
