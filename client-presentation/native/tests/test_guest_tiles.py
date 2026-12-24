"""The four guests as tiles: hidden from every other list, named, and never waited for."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')
HOOKS = {"collection_new": "collection", "tile_new": "tile", "voice_wait": "voice", "panorama_list": "panorama_list",
         "panorama_tile": "panorama_tile", "panorama_voice": "panorama_voice"}


def section():
    text = (NATIVE / "bridge.cpp").read_text()
    return text.split("// BEGIN_GUEST_TILES_HOOKS\n", 1)[1].split("// END_GUEST_TILES_HOOKS", 1)[0]


@pytest.mark.parametrize("ios", [False, True])
def test_guests_on_a_model_of_the_original_collection_and_tile(tmp_path, ios):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "guest-tiles"
    (tmp_path / "guest_tiles_hooks.inc").write_text(section())
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(tmp_path), *["-DIDOLY_DARWIN_BRIDGE=1"] * ios,
                            str(NATIVE / "tests/guest_tiles_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30,
                            env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})  # The model never frees its texts.
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stdout + result.stderr


def test_every_entry_is_compared_before_all_hooks_or_none():
    header, hooks = (NATIVE / "guest_tiles.hpp").read_text(), section()
    pins = [name for name, *_ in PIN.findall(header)]
    assert pins == [*HOOKS, "user_character"]
    assert [name.strip().lstrip("&") for name in re.search(r"pins\[\] = \{([^}]+)\}", header)[1].split(",")] == pins
    install = hooks.split("bool guest_tiles_install() {", 1)[1].split("\n}\n", 1)[0]
    assert install.index("pin->bytes,16)) return false;") < install.index("shadowhook_hook_func_addr")
    for name, hook in HOOKS.items():
        assert install.count(f"{{&guests::{name},reinterpret_cast<void *>(guest_{hook}_hook),") == 1
    assert "if (!installed && row.stub) shadowhook_unhook(row.stub);" in install
    bridge = (NATIVE / "bridge.cpp").read_text()
    # Their taps go through the hook of the other set, which also keeps them out of the other tabs.
    assert bridge.count("const bool guests_ready=same_idol_ready && guest_tiles_install();") == 1
    assert "guest_tiles::is_guest(same_idol::at<void *>(model,same_idol::model_character))\n        && !same_idol_session.live(self,same_idol_read)) return;" in bridge


def test_the_ios_entries_are_an_optional_set_with_the_proven_offsets():
    header = (NATIVE / "guest_tiles.hpp").read_text()
    profile = json.loads((IOS / "profile.json").read_text())
    rows = {name: row for name, row in profile["aliases"].items() if name.startswith("guest_")}
    assert profile["hook_names"][192:198] == list(rows)[:6] == ["guest_" + name for name in HOOKS]
    assert list(rows)[6:] == ["guest_user_character"]
    assert [row["name"] for row in rows.values()] == [name for _, name, *_ in PIN.findall(header)]
    offsets = {name: int(value, 0) for line in re.findall(r"inline constexpr size_t ([^;]+);", header)
               for name, value in re.findall(r"(\w+) = (0x[0-9a-f]+|\d+)", line)}
    assert profile["guest_tiles"]["field_offsets"] == offsets and profile["guest_tiles"]["runtime_verified"] is False
    installer = (IOS / "static_install.hpp").read_text()
    for name, hook in HOOKS.items():
        assert installer.count(f"{{HOOK(guest_{name},guest_{hook}_hook,guest_{hook}_original),extra_guests}},") == 1
    assert "if (extra_failures&extra_pick) extra_failures|=extra_guests|extra_panorama;" in installer
    assert "guest_tiles_installed.store(!(extra_failures&extra_guests),std::memory_order_release);" in installer
    assert (IOS / "transport.hpp").read_text().count("        announce_guest_tiles();\n") == 1


def test_client_and_server_name_the_same_four():
    from idoly_local import guest_performers
    from idoly_local.assets import GUEST_TILES_ROUTE
    listed = re.search(r"ids\[\] = \{([^}]+)\}", (NATIVE / "guest_tiles.hpp").read_text())[1]
    assert [name.strip().strip('"') for name in listed.split(",")] == list(map(guest_performers.character_id, guest_performers.GUESTS))
    assert f'"{GUEST_TILES_ROUTE}"' in section()
