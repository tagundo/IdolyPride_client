"""A changed outfit mod in the running game: the shipped code on a model, and where it is called."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"


@pytest.mark.parametrize("ios", [False, True])
def test_one_request_for_each_change(tmp_path, ios):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    bridge = (NATIVE / "bridge.cpp").read_text()
    (tmp_path / "octo_refresh_part.inc").write_text(bridge.split("// BEGIN_OCTO_REFRESH\n", 1)[1].split("// END_OCTO_REFRESH", 1)[0])
    program = tmp_path / "octo-refresh"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(tmp_path), *["-DIDOLY_DARWIN_BRIDGE=1"] * ios, str(NATIVE / "tests/octo_refresh_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_both_clients_ask_on_the_polling_thread_and_call_on_the_game_thread():
    bridge = (NATIVE / "bridge.cpp").read_text()
    hook = bridge.split("void quality_update_hook(void *self, Method *method) {", 1)[1].split("\n}\n", 1)[0]
    assert hook.index("!game_call(true)") < hook.index("list_refresh.frame(monotonic_seconds(),idoly_mp4_runtime::busy_stage());") < hook.index("if (!has) {")
    assert bridge.count("list_refresh.frame(") == 1
    assert "poll_mod_revision();pause_ms(2000);" in bridge.split("void *phone_poll(void *subtitles) {", 1)[1].split("\n}\n", 1)[0]
    assert re.search(r"poll_mod_revision\(\);\s+pause_ms\(2000\);", (IOS / "transport.hpp").read_text())
    for source in (bridge.split("void *install(void *) {", 1)[1], (IOS / "static_install.hpp").read_text()):
        assert source.count("prepare_list_refresh();") == 1
        assert source.index("prepare_list_refresh();") < source.index("ready.store(true", source.index("prepare_list_refresh();"))


def test_the_two_sets_of_pins_are_complete():
    text = (NATIVE / "octo_refresh.hpp").read_text()
    names = re.findall(r'inline constexpr Pin (\w+)\{"Octo\.OctoManager\.(\w+)"', text)
    assert names == [("is_set_up", "get_IsSetupped"), ("revision", "get_DbRevision"), ("update", "StartDbUpdate")] * 2
