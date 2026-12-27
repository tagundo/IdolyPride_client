"""The same idol in several places of a 3D MV: the corrections on a model of the original screen, and where they are installed."""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
OUTFITS = ("song", "row", "replace", "change", "actor")
HOOKS = ("live_initialize", "tile_click", "place_reset", "all_reset", "position_sheet") + OUTFITS


PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')


def test_pins_are_the_entries_of_the_original_library():
    original = Path(os.environ.get("IDOLY_PRESENTATION_ORIGINAL_IL2CPP",
        "/workspace/shared/artifacts/client-6.1.1/config.arm64_v8a/lib/arm64-v8a/libil2cpp.so"))
    if not original.is_file():
        pytest.skip("The original public 6.1.1 native library is unavailable")
    pins = PIN.findall((NATIVE / "same_idol_pick.hpp").read_text())
    assert len(pins) == 11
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


@pytest.mark.parametrize("ios", [False, True])
def test_taps_on_a_model_of_the_original_screen(tmp_path, ios):
    """The corrections alone, and the hooks of the bridge as the iOS library ships them."""
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "same-idol-pick"
    (tmp_path / "same_idol_hooks.inc").write_text(section())
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(tmp_path), *["-DIDOLY_DARWIN_BRIDGE=1"] * ios,
                            str(NATIVE / "tests/same_idol_pick_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stderr


def test_every_entry_is_compared_before_all_hooks_or_none():
    header, hooks = (NATIVE / "same_idol_pick.hpp").read_text(), section()
    pins = {name: rva for name, _, rva, _ in PIN.findall(header)}
    assert set(pins) == {*HOOKS, "set_selected_index"} and len(set(pins.values())) == 11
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
    assert bridge.count("poll_same_idol_pick();announce_guest_tiles();poll_mod_revision();pause_ms(2000);") == 1


def test_the_ios_entries_are_an_optional_set_with_the_proven_offsets():
    header = (NATIVE / "same_idol_pick.hpp").read_text()
    profile = json.loads((IOS / "profile.json").read_text())
    rows = {name: row for name, row in profile["aliases"].items() if name.startswith("same_idol_")}
    hooked = ["same_idol_live_initialize", "same_idol_tile_click", "same_idol_place_reset", "same_idol_sheet_button",
              "same_idol_all_reset", *("same_idol_" + name for name in OUTFITS)]
    assert profile["hook_names"][182:192] == hooked and set(rows) == {*hooked, "same_idol_set_index"}
    # Nine functions are the Android ones. The sheet is not: the iOS compiler merged that method
    # into the handler of its button and nothing calls the method any more.
    android = {name: method for name, method, _, _ in PIN.findall(header)}
    assert rows["same_idol_sheet_button"]["name"] == "Solis.OutGame.LivePhotographyScreenPresenter.<SetEvent>b__13_0"
    assert {rows[name]["name"] for name in rows if name != "same_idol_sheet_button"} == {
        android[name] for name in ("live_initialize", "tile_click", "place_reset", "all_reset", "set_selected_index", *OUTFITS)}
    # tools/audit_same_idol_pick.py proved each offset of the header in the iOS code.
    offsets = {name: int(value, 0) for line in re.findall(r"inline constexpr size_t ([^;]+);", header)
               for name, value in re.findall(r"(\w+) = (0x[0-9a-f]+|\d+)", line)}
    assert len(offsets) == 27 and profile["same_idol_pick"]["field_offsets"] == offsets
    assert profile["same_idol_pick"]["runtime_verified"] is False
    installer = (IOS / "static_install.hpp").read_text()
    decided = installer.split("unsigned extra_of(", 1)[1].split("\n}\n", 1)[0]
    assert all(f"at==pin::{name}.rva" in decided for name in rows)
    # A swapped pair would hand a place number to the tile hook, so each whole row is compared.
    for name, hook in (("live_initialize", "live"), ("tile_click", "click"), ("place_reset", "reset"),
                       ("sheet_button", "sheet_button"), ("all_reset", "reset_all"), *((key, key) for key in OUTFITS)):
        row = f"{{HOOK(same_idol_{name},same_idol_{hook}_hook,same_idol_{hook}_original),extra_pick}},"
        assert installer.count(row) == 1, name
    assert installer.count("),extra_pick},") == 10
    assert "same_idol_installed.store(!(extra_failures&extra_pick),std::memory_order_release);" in installer
    assert (IOS / "transport.hpp").read_text().count("        poll_same_idol_pick();\n") == 1


def test_a_vanished_screen_is_read_by_the_kernel_on_both_platforms():
    hooks = section()
    darwin, android = re.search(r"#ifdef IDOLY_DARWIN_BRIDGE\n(bool same_idol_read.+?)#else\n(.+?)#endif\n", hooks, re.S).groups()
    assert "vm_read_overwrite(mach_task_self_," in darwin and "process_vm_readv" not in darwin
    assert "process_vm_readv(getpid(),&local,1,&remote,1,0)" in android and "vm_read_overwrite" not in android
    assert "_vm_read_overwrite" in (IOS / "libSystem.tbd").read_text()
