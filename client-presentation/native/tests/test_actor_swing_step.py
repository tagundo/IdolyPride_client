"""The sway at more than 60 frames per second: the shipped code on a small solver, and where it is called."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"


def body(source, head):
    return source.split(head, 1)[1].split("\n}\n", 1)[0]


def test_shorter_steps_move_like_whole_ones(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "actor-swing-step"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined", "-I", str(NATIVE),
                            str(NATIVE / "tests/actor_swing_step_test.cpp"), "-o", str(program)], capture_output=True, text=True, timeout=90)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_both_bodies_of_the_solver_take_the_step_of_the_frame():
    bridge = (NATIVE / "bridge.cpp").read_text()
    for name, call in (("process", "mp4_actor_process_original(job,stream,method);"), ("burst", "mp4_actor_burst_original(job,stream,tag,ranges,index);")):
        shorter = body(bridge, f"void sway_{name}(")
        assert shorter.count(call) == 1 and "idoly_actor_swing::evaluate(job," in shorter and "sway_pace.step()" in shorter
        assert f"mp4_actor_{name}_original?sway_{name}:nullptr" in body(bridge, f"void mp4_actor_{name}_hook(")
    assert "static_cast<uint32_t>(tag)==1?sway_pace.step():1.f" in body(bridge, "void sway_burst(")


def test_the_pace_is_taken_at_every_frame_and_an_export_says_its_own():
    bridge = (NATIVE / "bridge.cpp").read_text()
    clock = body(bridge, "void mp4_native_time_hook(void* manager,double wall){")
    assert clock.lstrip().startswith("struct Frame{~Frame(){sway_frame();}} frame;")  # After the clock, on every way out.
    assert bridge.count("sway_pace.frame(") == 1
    assert "sway_pace.frame(monotonic_seconds(),clock.active()?clock.simulation_hz():0);" in body(bridge, "void sway_frame(){")


def test_both_clients_look_for_the_wind_before_the_first_frame():
    for source in ((NATIVE / "bridge.cpp").read_text().split("void *install(void *) {", 1)[1], (IOS / "static_install.hpp").read_text()):
        assert source.count("prepare_sway_step();") == 1
        assert source.index("prepare_sway_step();") < source.index("ready.store(true", source.index("prepare_sway_step();"))


def test_the_two_sets_of_pins_are_complete():
    names = re.findall(r'inline constexpr Pin (\w+)\{"[\w.]+\.(\w+)"', (NATIVE / "actor_swing_step.hpp").read_text())
    assert names == [("wind_numbers", "Get"), ("wind_power", "CalcWindPower"), ("root_known", "IsValid"), ("root_pose", "GetGlobalTR")] * 2


def test_ios_finds_the_mathematics_in_the_system_library():
    symbols = (IOS / "libSystem.tbd").read_text()
    assert all(re.search(rf"\b_{name}\b", symbols) for name in ("pow", "cos", "acos"))
