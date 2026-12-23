"""The same idol in several places of a 3D MV: the corrections on a model of the original screen, and where they are installed."""
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
HOOKS = ("live_initialize", "tile_click", "place_reset", "position_sheet")


PIN = re.compile(r'inline constexpr Pin (\w+)\{"([\w.`]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')


def test_pins_are_the_entries_of_the_original_library():
    original = Path(os.environ.get("IDOLY_PRESENTATION_ORIGINAL_IL2CPP",
        "/workspace/shared/artifacts/client-6.1.1/config.arm64_v8a/lib/arm64-v8a/libil2cpp.so"))
    if not original.is_file():
        pytest.skip("The original public 6.1.1 native library is unavailable")
    pins = PIN.findall((NATIVE / "same_idol_pick.hpp").read_text())
    assert len(pins) == 5
    with original.open("rb") as source:
        data = os.pread(source.fileno(), 64, 0)
        assert data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", data, 18)[0] == 183
        offset = struct.unpack_from("<Q", data, 32)[0]
        entry_size, count = struct.unpack_from("<HH", data, 54)
        segments = [struct.unpack("<II6Q", os.pread(source.fileno(), 56, offset + i * entry_size)) for i in range(count)]
        for name, _, rva, listed in pins:
            rva, expected = int(rva, 16), bytes(int(value, 16) for value in listed.split(","))
            assert len(expected) == 16 and rva % 4 == 0
            matching = [segment for segment in segments if segment[0] == 1 and segment[1] & 5 == 5
                        and segment[3] <= rva and rva + 16 <= segment[3] + segment[5]]
            assert len(matching) == 1, name
            assert os.pread(source.fileno(), 16, matching[0][2] + rva - matching[0][3]) == expected, name


def section():
    text = (NATIVE / "bridge.cpp").read_text()
    return text.split("// BEGIN_SAME_IDOL_PICK_HOOKS\n", 1)[1].split("// END_SAME_IDOL_PICK_HOOKS", 1)[0]


def test_taps_on_a_model_of_the_original_screen(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "same-idol-pick"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            str(NATIVE / "tests/same_idol_pick_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stderr


def test_every_entry_is_compared_before_all_four_hooks_or_none():
    header, hooks = (NATIVE / "same_idol_pick.hpp").read_text(), section()
    pins = {name: rva for name, _, rva, _ in PIN.findall(header)}
    assert set(pins) == {*HOOKS, "set_selected_index"} and len(set(pins.values())) == 5
    listed = re.search(r"pins\[\] = \{([^}]+)\}", header)[1]
    assert [name.strip().lstrip("&") for name in listed.split(",")] == list(pins)
    install = hooks.split("bool same_idol_install() {", 1)[1].split("\n}\n", 1)[0]
    compare, hook = install.index("std::memcmp(reinterpret_cast<void *>(image_base+pin->rva),pin->bytes,16)) return false;"), install.index("shadowhook_hook_func_addr")
    assert compare < hook and install.count("shadowhook_hook_func_addr") == 1
    for name in HOOKS:
        assert install.count(f"{{&same_idol::{name},") == 1
    assert "&same_idol::set_selected_index," not in install  # called, never hooked
    assert "if (!installed && row.stub) shadowhook_unhook(row.stub);" in install


def test_off_until_the_server_says_so_and_only_in_the_live_tab():
    header, hooks = (NATIVE / "same_idol_pick.hpp").read_text(), section()
    assert "std::atomic<bool> on{false};" in header
    assert 'std::strcmp(reply, "{\\"enabled\\":true}")' in header
    assert "same_idol_session.on.store(answered && same_idol::allowed(reply)" in hooks
    assert "same_idol_enabled() && same_idol_session.adds(self,same_idol_read)" in hooks
    assert "same_idol_enabled() && same_idol_session.live(self,same_idol_read)" in hooks
    # The remembered presenter may be gone at a tap: it is never read directly again.
    session = header.split("struct Session {", 1)[1]
    assert session.count("at<") == 1 and "read(owner, &type) && type && type == kind.load" in session
    assert "process_vm_readv(getpid(),&local,1,&remote,1,0)" in hooks
    # A failed installation leaves the library as it was.
    bridge = (NATIVE / "bridge.cpp").read_text()
    assert bridge.count("    same_idol_ready=same_idol_install(); // Without it the selection screen stays the original one.\n") == 1
    assert bridge.count("poll_same_idol_pick();pause_ms(2000);") == 1


def test_ios_keeps_the_original_selection_screen():
    hooks = section()
    assert hooks.count("#ifndef IDOLY_DARWIN_BRIDGE\n") == 1 and "#else\ninline void poll_same_idol_pick() {}\n#endif\n" in hooks
    for name in ("hook-plan.json", "profile.json", "ios_profile.hpp", "static_install.hpp", "transport.hpp"):
        text = (IOS / name).read_text()
        assert "same_idol" not in text and "OnClickCell" not in text and "OpenCharacterPositionSheetAsync" not in text
