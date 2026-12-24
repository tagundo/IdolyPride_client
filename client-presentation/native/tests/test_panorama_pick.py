"""The same idol in several places of a 360 LIVE: the hooks on a model of the original sheet, and where they are installed."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
HOOKS = ("open", "click", "reset", "reset_all", "figure", "row", "change", "actor")
PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')


def section():
    text = (NATIVE / "bridge.cpp").read_text()
    return text.split("// BEGIN_PANORAMA_PICK_HOOKS\n", 1)[1].split("// END_PANORAMA_PICK_HOOKS", 1)[0]


@pytest.mark.parametrize("ios", [False, True])
def test_taps_and_outfits_on_a_model_of_the_original_sheet(tmp_path, ios):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "panorama-pick"
    (tmp_path / "panorama_hooks.inc").write_text(section())
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(tmp_path), *["-DIDOLY_DARWIN_BRIDGE=1"] * ios,
                            str(NATIVE / "tests/panorama_pick_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_every_entry_is_compared_before_all_hooks_or_none():
    header, hooks = (NATIVE / "panorama_pick.hpp").read_text(), section()
    names = [name for name, *_ in PIN.findall(header)]
    assert len(names) == 8 and [name.strip().lstrip("&") for name in re.search(r"pins\[\] = \{([^}]+)\}", header)[1].split(",")] == names
    install = hooks.split("bool panorama_install() {", 1)[1]
    assert install.index("std::memcmp(") < install.index("shadowhook_hook_func_addr")
    rows = dict(zip(names, HOOKS))
    for name, hook in rows.items():
        assert install.count("{&panorama::%s,reinterpret_cast<void *>(panorama_%s_hook),reinterpret_cast<void **>(&panorama_%s_original),nullptr}" % (name, hook, hook)) == 1
    assert 'same_idol_ready && panorama_install()?"installed":"not_installed"' in (NATIVE / "bridge.cpp").read_text()


def test_the_ios_entries_are_an_optional_set_with_the_proven_offsets():
    header = (NATIVE / "panorama_pick.hpp").read_text()
    profile = json.loads((IOS / "profile.json").read_text())
    hooked = ["panorama_" + name for name in HOOKS]
    rows = {name: row for name, row in profile["aliases"].items() if name.startswith("panorama_")}
    assert profile["hook_names"][199:207] == hooked == list(rows)
    assert [rows[name]["name"] for name in hooked] == [method for _, method, *_ in PIN.findall(header)]
    offsets = {name: int(value, 0) for line in re.findall(r"inline constexpr size_t ([^;]+);", header)
               for name, value in re.findall(r"(\w+) = (0x[0-9a-f]+|\d+)", line)}
    assert profile["panorama_pick"]["field_offsets"] == offsets and profile["panorama_pick"]["runtime_verified"] is False
    installer = (IOS / "static_install.hpp").read_text()
    for name in HOOKS:
        assert f"at==pin::panorama_{name}.rva" in installer
        assert installer.count(f"{{HOOK(panorama_{name},panorama_{name}_hook,panorama_{name}_original),extra_panorama}},") == 1
    assert "if (extra_failures&extra_pick) extra_failures|=extra_guests|extra_panorama;" in installer
