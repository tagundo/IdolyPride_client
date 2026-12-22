"""Korean labels: the shipped repair on a model of the original layout, and its pins."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"


def section(name):
    text = (NATIVE / "bridge.cpp").read_text()
    return text.split(f"// BEGIN_{name}\n", 1)[1].split(f"// END_{name}", 1)[0]


def test_hangul_returns_to_the_text_and_everything_else_stays(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    (tmp_path / "label_layout_hook.inc").write_text(section("LABEL_LAYOUT_HOOK"))
    program = tmp_path / "label-layout"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(tmp_path), str(NATIVE / "tests/label_layout_test.cpp"), "-o", str(program)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stderr


@pytest.mark.parametrize("folder", [NATIVE, IOS])
def test_pins_and_constants_are_the_original_ones(folder):
    profile = json.loads((folder / "profile.json").read_text())
    header = (NATIVE / "label_layout.hpp").read_text()
    facts = profile["korean_labels"]
    assert int(re.search(r"child_ = (0x[0-9a-f]+)", header)[1], 16) == facts["layout_child_offset"]
    assert int(re.search(r"hidden_ = (0x[0-9a-f]+)", header)[1], 16) == facts["hidden_object_flags"]
    assert re.search(r'mesh_\[\] = "([^"]+)"', header)[1] == facts["hidden_object_name"]
    names = {"label_layout": "Qua.UI.FitToChild.SetLayout", "label_child_count": "UnityEngine.Transform.get_childCount",
             "label_child_at": "UnityEngine.Transform.GetChild"}
    aliases = profile["aliases"]
    assert {alias: row["name"] for alias, row in aliases.items() if alias.startswith("label_")} == names
    compiled = (folder / ("profile.hpp" if folder == NATIVE else "ios_profile.hpp")).read_text()
    for alias in names:
        row = aliases[alias]
        rva = row["rva"] if isinstance(row["rva"], str) else hex(row["rva"])
        prefix = ", ".join("0x" + row["prefix16"][i:i + 2] for i in range(0, 32, 2))
        assert f"inline constexpr Entry {alias}{{{json.dumps(row['name'])}, {rva}u, {{{prefix}}}" in compiled
        assert compiled.count(f"    {alias},\n") == 1  # Checked against the running image before any hook.


def test_only_the_layout_is_hooked():
    bridge, installer = (NATIVE / "bridge.cpp").read_text(), (IOS / "static_install.hpp").read_text()
    for text in (bridge, installer):
        assert text.count("HOOK(label_layout,label_layout_hook,label_layout_original)") == 1
        assert not re.search(r"HOOK\(label_child", text)
