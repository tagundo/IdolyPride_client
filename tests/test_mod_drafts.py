"""Edits that are not a mod yet: what the server keeps, and when the page sends it."""
import json
from pathlib import Path
import subprocess

import pytest

from idoly_local import mod_drafts
from idoly_local.mod_drafts import DraftStore
from idoly_local.mods import ModError
from test_mods import server  # noqa: F401  (the same page server)

ROOT = Path(__file__).resolve().parents[1]
ID, OTHER = "0123456789abcdef", "fedcba9876543210"


def draft(identity=ID, **change):
    return {"id": identity, "kind": "body", "asset": "ktn-idol-02", "mod": None, "step": 0, "steps": [{"recipe": "{}", "images": {}, "base": None}], **change}


def code(call, *args):
    with pytest.raises(ModError) as error:
        call(*args)
    return error.value.code


def test_a_draft_keeps_its_steps_and_only_the_files_they_name(tmp_path):
    store = DraftStore(tmp_path)
    assert store.rows() == []
    picture, model, left = store.keep(ID, b"p" * 5000), store.keep(ID, b"UnityFS\0model"), store.keep(ID, b"undone long ago")
    assert store.keep(ID, b"p" * 5000) == picture
    steps = [{"recipe": "{}", "images": {}, "base": None}, {"recipe": '{"baked":true}', "images": {"t_chr_a_bdy_col": picture}, "base": model}]
    store.save(draft(steps=steps, step=1), now=5)
    assert DraftStore(tmp_path).read(ID) == {**draft(steps=steps, step=1), "changed": 5}  # Another run of the app.
    assert store.file(ID, picture) == b"p" * 5000 and store.file(ID, model) == b"UnityFS\0model" and code(store.file, ID, left) == "mod_unknown"
    assert sum(path.stat().st_size for path in (tmp_path / "mod-drafts" / ID).glob("*.z")) < 500  # Packed.
    store.save(draft(OTHER, kind="hair", mod=ID), now=6)
    assert store.rows() == [{"id": OTHER, "changed": 6, "kind": "hair", "asset": "ktn-idol-02", "mod": ID}, {"id": ID, "changed": 5, "kind": "body", "asset": "ktn-idol-02", "mod": None}]
    store.save(draft(), now=7)
    assert [row["id"] for row in store.rows()] == [ID, OTHER] and not list((tmp_path / "mod-drafts" / ID).glob("*.z"))
    store.remove(ID), store.remove(ID)
    assert [row["id"] for row in store.rows()] == [OTHER] and code(store.read, ID) == "mod_unknown"


def test_the_oldest_make_room_but_never_the_present_one(tmp_path, monkeypatch):
    monkeypatch.setattr(mod_drafts, "MAX_DRAFTS", 3)
    store, names = DraftStore(tmp_path), [f"{number:016x}" for number in range(6)]
    for number, name in enumerate(names[:5]):
        store.save(draft(name), now=number)
    assert [row["id"] for row in store.rows()] == names[4:1:-1]
    monkeypatch.setattr(mod_drafts, "MAX_BYTES", 10)
    store.keep(names[5], b"left behind")
    big = store.keep(names[2], bytes(range(256)) * 9)
    store.save(draft(names[2], steps=[{"recipe": "{}", "images": {"a": big}, "base": None}]), now=1)
    assert [row["id"] for row in store.rows()] == [names[2]] and [path.name for path in (tmp_path / "mod-drafts").iterdir()] == [names[2]]


@pytest.mark.parametrize("change", [{"id": "../x"}, {"kind": "face"}, {"asset": "A/b"}, {"mod": "x"}, {"step": 1}, {"step": True and -1}, {"steps": []}, {"more": 1}, {"changed": 1},
                                    {"steps": [{"recipe": "[]", "images": {}, "base": None}]}, {"steps": [{"recipe": {}, "images": {}, "base": None}]},
                                    {"steps": [{"recipe": "{}", "images": {"a": "../../x"}, "base": None}]}, {"steps": [{"recipe": "{}", "images": {}}]}])
def test_strange_drafts_are_refused(tmp_path, change):
    store = DraftStore(tmp_path)
    assert code(store.save, draft(**change)) in ("mod_invalid", "mod_unknown") and store.rows() == []


def test_a_damaged_draft_or_file_is_told_apart(tmp_path):
    store = DraftStore(tmp_path)
    key = store.keep(ID, b"picture")
    store.save(draft(steps=[{"recipe": "{}", "images": {"a": key}, "base": None}]))
    (tmp_path / "mod-drafts" / ID / (key + ".z")).write_bytes(b"broken")
    assert code(store.file, ID, key) == "mod_bundle_invalid"
    (tmp_path / "mod-drafts" / ID / "draft.json").write_text("{")
    assert store.rows() == []
    store.save(draft(OTHER))
    assert (tmp_path / "mod-drafts" / ID).is_dir()  # It stays on the disk; only its list is wrong.
    assert code(store.save, draft(steps=[{"recipe": "{}", "images": {"a": "0" * 64}, "base": None}])) == "mod_unknown"


def test_the_page_keeps_reads_and_drops_a_draft(server):  # noqa: F811
    ask = server[0] if isinstance(server, tuple) else server
    own = {"X-Idoly-Mods": "1"}
    status, reply, _ = ask(f"/draft/{ID}/file", b"picture", own)
    assert status == 200
    steps = [{"recipe": "{}", "images": {"a": reply["file"]}, "base": None}]
    status, reply, _ = ask("/draft", json.dumps(draft(steps=steps)).encode(), own)
    assert status == 200 and [row["id"] for row in reply["drafts"]] == [ID] == [row["id"] for row in ask("")[1]["drafts"]]
    assert ask(f"/draft/{ID}")[1]["steps"] == steps and ask(f"/draft/{ID}/{steps[0]['images']['a']}")[1] == b"picture"
    assert ask("/draft", b"{}", own)[0] == 400 and ask("/draft", json.dumps(draft()).encode())[0] == 403 and ask(f"/draft/{ID}/file", b"x")[0] == 403
    assert ask(f"/draft/{OTHER}")[:2] == (404, {"error": "mod_unknown"}) and ask("/draft/x/file", b"x", own)[0] == 400
    assert ask("/draft/remove", json.dumps({"id": ID}).encode(), own)[1] == {"drafts": []}


def test_the_page_sends_each_picture_once_and_goes_on_from_there():
    done = subprocess.run(["node", ROOT / "tests/draft_test.mjs"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-4000:]
