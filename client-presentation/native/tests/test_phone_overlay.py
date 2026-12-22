"""Phone call subtitles: overlay behaviour, original pins and hook wiring."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
HOOKS = ("phone_talk_step", "phone_view_frame", "phone_view_finish")


def test_overlay_follows_the_voice_and_fails_closed(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path / "phone-subtitles"
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                    str(NATIVE / "tests/phone_subtitles_test.cpp"), "-o", str(program)],
                   check=True, capture_output=True, timeout=60)
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "PASS\n"), result.stderr


@pytest.mark.parametrize("folder", [NATIVE, IOS])
def test_field_offsets_in_the_header_are_the_original_ones(folder):
    fields = json.loads((folder / "profile.json").read_text())["phone_subtitles"]["field_offsets"]
    header = (NATIVE / "phone_subtitles.hpp").read_text()
    used = {name: int(value, 16) for name, value in re.findall(
        r"\b((?:step|closure|presenter|view|sound)_\w+?)_ = (0x[0-9a-f]+)", header)}
    bridge = (NATIVE / "bridge.cpp").read_text()
    name = bridge.split("void *phone_player_name(", 1)[1].split("\n}", 1)[0]
    used["user_name"] = int(re.search(r"read<void \*>\(user,(0x[0-9a-f]+)\)", name)[1], 16)
    assert used == fields


@pytest.mark.parametrize("folder", [NATIVE, IOS])
def test_pins_name_the_original_methods_and_match_the_compiled_header(folder):
    aliases = json.loads((folder / "profile.json").read_text())["aliases"]
    presenter, view, text = "Solis.Common.TelephonePresenter", "Solis.Common.TelephoneView", "TMPro.TMP_Text"
    names = {
        "phone_talk_step": presenter + "/<StartTalkModeAsync>d__20.MoveNext",
        "phone_view_frame": view + ".PlayBgLayerAnimation", "phone_view_finish": view + ".ShowFinishTalkView",
        "phone_sound_get": "Qua.Sound.GlobalSoundManager.GetSound",
        "phone_audio_time": "UnityEngine.AudioSource.get_time", "phone_clone": "UnityEngine.Object.Instantiate",
        "phone_game_object": "UnityEngine.Component.get_gameObject",
        "phone_text_set": text + ".set_text", "phone_text_alpha": text + ".set_alpha",
        "phone_text_wrap": text + ".set_enableWordWrapping", "phone_text_auto_size": text + ".set_enableAutoSizing",
        "phone_text_size_min": text + ".set_fontSizeMin", "phone_text_size_max": text + ".set_fontSizeMax",
        "phone_string_replace": "System.String.Replace",
        "phone_user_get": "Solis.Common.User.UserDataManagerBase`1.get_User",
        "phone_class_image": "il2cpp_class_get_image", "phone_class_named": "il2cpp_class_from_name"}
    assert {alias: row["name"] for alias, row in aliases.items() if alias.startswith("phone_")} == names
    header = (folder / ("profile.hpp" if folder == NATIVE else "ios_profile.hpp")).read_text()
    for alias in names:
        row = aliases[alias]
        rva = row["rva"] if isinstance(row["rva"], str) else hex(row["rva"])
        prefix = ", ".join("0x" + row["prefix16"][i:i + 2] for i in range(0, 32, 2))
        assert f"inline constexpr Entry {alias}{{{json.dumps(row['name'])}, {rva}u, {{{prefix}}}" in header
        assert header.count(f"    {alias},\n") == 1  # Checked against the running image before any hook.


def test_every_hook_forwards_the_original_once_and_works_after_it():
    # The installer itself runs in tests/test_android_presentation_install.py.
    bridge = (NATIVE / "bridge.cpp").read_text()
    for name in HOOKS:
        body = bridge.split(f"void {name}_hook(void *self,Method *method) {{", 1)[1].split("\n}", 1)[0]
        assert body.count(f"{name}_original(self,method);") == 1 and "return" not in body
        before, after = body.split(f"{name}_original(self,method);")
        assert "phone_overlay.after" not in before and "phone_overlay.after" in after
        assert bridge.count(f"HOOK({name},{name}_hook,{name}_original)") == 1
        assert (IOS / "static_install.hpp").read_text().count(f"HOOK({name},{name}_hook,{name}_original)") == 1
