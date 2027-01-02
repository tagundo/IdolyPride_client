"""How much of the stage a live shows: the shipped code on cameras that keep their numbers like Unity's, and where it is called."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
BRIDGE = (NATIVE / "bridge.cpp").read_text()


def body(head, source=BRIDGE):
    return source.split(head, 1)[1].split("\n}\n", 1)[0]


def test_the_lens_follows_the_choice_and_the_game_keeps_its_own(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "live-view"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined", "-I", str(NATIVE),
                            str(NATIVE / "tests/live_view_test.cpp"), "-o", str(program)], capture_output=True, text=True, timeout=90)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_only_the_camera_work_of_cinemachine_starts_it():
    brain = body("void mp4_brain_update_hook(void* brain,Method* method){")
    assert "ScopedValue<bool> camera_work(lens_of_camera_work,true);\n        mp4_brain_update_original(brain,method);" in brain
    assert BRIDGE.count("lens_of_camera_work,true") == 1


def test_a_live_is_noticed_before_its_director_can_be_held_back():
    play = body("void mp4_director_play_hook(void*self,Method*method){")
    assert play.index("live_director_played(self,caller);") < play.index("mp4_fresh_defer_master_play(")
    assert "live_timeline_played(self);" in body("void mp4_timeline_play_hook(void*self,Method*method){")


def test_the_choice_is_taken_before_the_camera_work_of_every_frame():
    frame = body("void quality_update_hook(void *self, Method *method) {")
    assert frame.count("live_view_frame();") == 1
    assert frame.index("live_view_frame();") < frame.index("quality_update_original(self, method);\n    sound")
    assert "idoly_mp4_runtime::export_owns_scene()" in body("void live_view_frame() {")


def test_both_clients_take_over_the_lens_before_the_first_frame():
    for source in (BRIDGE.split("void *install(void *) {", 1)[1], (IOS / "static_install.hpp").read_text()):
        assert source.count("prepare_live_view();") == 1
        assert source.index("prepare_live_view();") < source.index("ready.store(true", source.index("prepare_live_view();"))


def test_the_two_sets_of_pins_are_complete():
    found = re.findall(r'inline constexpr Pin (\w+)\{"([\w.]+)", (0x[0-9a-f]+)u, (0x[0-9a-f]+)u, \{([^}]+)\}\};', (NATIVE / "live_view.hpp").read_text())
    names = [("live_play", "Solis.Common.Live.SolisLivePlayerBase.Play"), ("outline", "VL.VLOutline.UpdateOutlineParameter")]
    assert [row[:2] for row in found] == names * 2
    assert all(int(row[2], 16) and 0x40 < int(row[3], 16) < 0x400 and len(row[4].split(",")) == 16 for row in found)
