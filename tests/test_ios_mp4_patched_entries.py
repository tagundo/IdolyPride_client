"""MP4 export on iOS must accept the functions that the IPA patches before it starts.

Android checks the original bytes first and hooks afterwards. On iOS the entries are patched in the
file, so a check of their original bytes alone always failed there: the end of the presenter kept
replay unverified, and the video calls kept the offline video unavailable. The export never started.
"""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "client-presentation/native"
BRIDGE = (NATIVE / "bridge.cpp").read_text()


def function(signature):
    start = BRIDGE.index(signature)
    return BRIDGE[start:BRIDGE.index("\n}\n", start) + 3]


HOST = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "mp4_game_profile.hpp"
#include "mp4_camera_owner.hpp"
#include "mp4_replay_profile.hpp"
#include "mp4_photography_replay_profile.hpp"
#include "mp4_playback_state.hpp"
#include "ios_profile.hpp"
#define CHECK(condition) do { if (!(condition)) { std::printf("FAIL %d %s\n", __LINE__, #condition); std::exit(1); } } while (0)
namespace mp4game = idoly_mp4_game;
namespace pin = idoly::presentation::profile;
#define IDOLY_DARWIN_BRIDGE 1
@@STATIC@@
bool patched(uintptr_t rva) { for (const auto &entry : pin::all) if (entry.rva == rva && entry.gateway) return true; return false; }
// The IPA in memory: a patched entry begins with a branch, every other one is original.
bool mp4_prefix(const mp4game::Binding &binding) { return !patched(binding.rva); }
const char *failed = "none";
template<class Binding> void check(const Binding &binding, int &seen) {
    mp4game::Binding pin{}; pin.rva = binding.rva; std::memcpy(pin.prefix, binding.prefix, 16);
    if (!patched(pin.rva)) return;
    ++seen;
    CHECK(mp4_hook_was_statically_verified(pin));
    pin.prefix[5] ^= 1; // Another function than the one that was patched.
    CHECK(!mp4_hook_was_statically_verified(pin));
}
int main() {
    int replay = 0, video = 0, photography = 0;
    for (const auto &binding : idoly_mp4_replay::ios_replay_bindings) check(binding, replay);
    for (const auto &binding : idoly_mp4_photography_replay::ios_code_bindings) check(binding, photography);
    const auto &p = @@CAMERA@@;
    for (const auto *binding : {@@VIDEO@@}) check(*binding, video);
    CHECK(replay == 1 && photography == 0 && video >= 5);
    mp4game::Binding other{}; other.rva = 0x1234560;
    CHECK(!mp4_hook_was_statically_verified(other));
    std::puts("PASS");
}
'''


def test_every_patched_function_of_the_ipa_is_accepted_by_its_original_bytes(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    calls = function("bool mp4_fresh_video_bindings(){").split("calls[]={", 1)[1].split("};", 1)[0]
    camera = re.search(r"mp4_cam_profile\s*=\s*mp4camp::(\w*ios\w*)", BRIDGE)[1]
    space = re.search(r"namespace mp4camp\s*=\s*([\w:]+);", BRIDGE)[1]
    source = HOST.replace("@@STATIC@@", function("bool mp4_hook_was_statically_verified(const mp4game::Binding &binding) {"))
    source = source.replace("@@CAMERA@@", f"{space}::{camera}").replace("@@VIDEO@@", calls.replace("mp4_cam_profile", "p"))
    (tmp_path / "host.cpp").write_text(source)
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-I", str(NATIVE), "-I", str(NATIVE.parent / "ios"),
                            str(tmp_path / "host.cpp"), "-o", str(tmp_path / "host")], capture_output=True, text=True, timeout=90)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(tmp_path / "host")], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_replay_accepts_a_patched_entry_like_the_other_calls():
    body = function("void mp4_verify_original_calls() {").split("for(const auto& binding:mp4_replay_bindings){", 1)[1]
    assert "if(!mp4_prefix(pin)&&!mp4_hook_was_statically_verified(pin)){" in body and "memcmp" not in body


def test_ios_has_every_mp4_entry_of_android():
    """The export of every performer was refused on iOS because one entry existed on Android only."""
    import json
    folder = Path(__file__).resolve().parents[1] / "client-presentation"
    android, ios = (json.loads((folder / name / "profile.json").read_text()) for name in ("native", "ios"))
    entries = {name for name in android["aliases"] if name.startswith("mp4_")}
    assert "mp4_actor_solis_late" in entries and entries <= set(ios["aliases"])
    assert "mp4_actor_solis_late" in ios["hook_names"]
    bridge = (folder / "native/bridge.cpp").read_text()
    for part in bridge.split("mp4_actor_solis_late")[:-1]:  # None of its uses may be left out of the iOS build.
        assert part.rfind("#ifndef IDOLY_DARWIN_BRIDGE") <= part.rfind("#endif") or "HOOK(" in part[-40:]
