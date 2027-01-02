"""The rules of the outfit editor, which run in the page of both apps (mod-editor/)."""
from pathlib import Path
import shutil
import subprocess

import pytest

from idoly_local.mod_service import ROUTE, read_zip
from idoly_local.mods import ModError

ROOT = Path(__file__).resolve().parents[1]


def test_editor_rules_and_its_files_read_by_python(tmp_path):
    done = subprocess.run(["node", ROOT / "tests/mod_editor_test.mjs", tmp_path], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-4000:]
    with pytest.raises(ModError, match="mod_invalid"):  # The ZIP itself is whole; only its description is empty.
        read_zip((tmp_path / "mod.zip").read_bytes())
    import zipfile
    with zipfile.ZipFile(tmp_path / "mod.zip") as archive:
        assert archive.testzip() is None and archive.namelist() == ["mod.json", "한글.bundle"]


@pytest.mark.parametrize("name", ["motion", "body", "exchange", "pieces", "figure", "graft", "even", "pierce", "line", "seat", "face", "brush", "sculpt"])
def test_moving_parts_other_bodies_3d_files_and_pieces(name):
    done = subprocess.run(["node", ROOT / f"tests/{name}_test.mjs"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-4000:]


@pytest.mark.parametrize("name", ["body.js", "brush.js", "cut.js", "draft.js", "editor.js", "even.js", "exchange.js", "face.js", "fbx.js", "figure.js", "glb.js", "graft.js", "grow.js", "icon.js", "line.js", "look.js", "motion.js", "old.js", "pieces.js", "pierce.js", "png.js", "seat.js", "room.js", "sculpt.js", "view.js", "worker.js"])
def test_page_scripts_parse(name):
    assert shutil.which("node"), "node is part of the test setup"
    assert subprocess.run(["node", "--check", ROOT / "mod-editor" / name]).returncode == 0


def test_every_text_of_the_page_has_three_languages():
    """t(ko, ja, en) with a missing language would show an empty label."""
    script = """
const source = require('fs').readFileSync(process.argv[1], 'utf8'), calls = [...source.matchAll(/(?<![\\w.$])t\\(/g)];
let bad = 0; for (const {index} of calls) { let depth = 0, commas = 0, quote = '', at = index + 1; for (; at < source.length; at++) { const c = source[at];
  if (quote) { if (c === '\\\\') at++; else if (c === quote) quote = ''; continue; } if ('"`\\''.includes(c)) { quote = c; continue; } if ('([{'.includes(c)) depth++; else if (')]}'.includes(c)) { if (!--depth) break; } else if (c === ',' && depth === 1) commas++; }
  if (commas !== 2) { bad++; console.error(source.slice(index, at + 1)); } } console.log(calls.length); process.exit(bad ? 1 : 0);"""
    done = subprocess.run(["node", "-e", script, ROOT / "mod-editor/editor.js"], capture_output=True, text=True)
    assert done.returncode == 0 and int(done.stdout) > 60, done.stderr


def test_the_editor_stays_inside_a_narrow_screen():
    """A grid column without a least width grows with the longest row of buttons (English, 400 pixels)."""
    assert ".edit { display: grid; grid-template-columns: minmax(0, 1fr);" in (ROOT / "mod-editor/editor.css").read_text(encoding="utf-8")


def test_a_drag_turns_the_figure_instead_of_picking_out_the_words():
    """With a mouse, as on a Mac, dragging over a button or the stage must not select and carry off its words."""
    css = (ROOT / "mod-editor/editor.css").read_text(encoding="utf-8")
    assert "body { -webkit-user-select: none; user-select: none;" in css and "* { -webkit-user-drag: none; }" in css
    assert "input, textarea, output, #notice, #notice * { -webkit-user-select: text; user-select: text; }" in css
    assert css.count("user-select: text") == 2  # Typed text and the message stay selectable, nothing else.


def test_apps_open_the_page_that_the_server_has():
    android = (ROOT / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/ModEditorActivity.java").read_text(encoding="utf-8")
    ios = (ROOT / "ios-unified/native/IdolyMods.m").read_text(encoding="utf-8")
    assert f"http://127.0.0.1:8080{ROUTE}/" in android and f"http://127.0.0.1:8080{ROUTE}/" in ios


def test_a_chosen_file_arrives_from_a_web_view_that_forgets_inputs_outside_the_page():
    """iOS drops an input that is not in the page while its file window is open, and then no choice arrives."""
    source = (ROOT / "mod-editor/editor.js").read_text()
    asks = next(line for line in source.splitlines() if "choose = (accept" in line)
    script = """
const inside = new Set(), inputs = [], document = {body: {append: node => inside.add(node)}};
const h = (tag, props) => { const node = {...props, tag, remove: () => inside.delete(node), click: () => node.opened = inside.has(node)}; inputs.push(node); return node; };
const pick = (input, file) => { input.files = file ? [file] : []; if (inside.has(input)) input.onchange(); };
""" + asks + """
const check = (ok, text) => { if (!ok) { console.error(text); process.exit(1); } };
const first = choose(".zip"); check(inputs[0].opened && inputs[0].hidden && inputs[0].type === "file" && inputs[0].accept === ".zip", "not in the page");
pick(inputs[0], "a.glb"); check(await first === "a.glb" && !inside.size, "the file is lost or its input stays");
choose(""); const next = choose(""); check(inside.size === 1, "an unanswered input stays"); pick(inputs[2], "b.fbx"); check(await next === "b.fbx" && !inside.size, "the second file is lost");
const none = choose(""); inputs[3].oncancel(); check(await none === null && !inside.size, "cancelling does not answer");
const many = choose(".zip", true); check(inputs[4].multiple === true && inputs[0].multiple === false, "only one file"); inputs[4].files = ["a.zip", "b.zip"]; inputs[4].onchange(); check((await many).join() === "a.zip,b.zip" && !inside.size, "files are lost");
"""
    done = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert 'input", {type: "file"' not in source.replace(asks, ""), "Every file goes through choose"
