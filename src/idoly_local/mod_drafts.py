# SPDX-License-Identifier: AGPL-3.0-or-later
"""Edits of the outfit editor that are not saved as a mod yet.

The page sends what it holds a moment after each change, so that an app that closes in the middle
loses nothing. A draft is the list of steps that the page can undo and redo. Pictures and models
from 3D files are kept once each, by their SHA-256. Nothing here reaches the game.
"""
from __future__ import annotations

from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import zlib

from .mods import _HEX64, _ID, MAX_NOTE, MAX_OBJECT, need

DIRECTORY = "mod-drafts"
MAX_DRAFTS, MAX_BYTES, MAX_STEPS, MAX_TEXT = 20, 512 * 1024 * 1024, 60, 8 * 1024 * 1024
_ASSET, _HEAD = re.compile(r"[a-z0-9-]{1,60}\Z"), ("id", "changed", "kind", "asset", "mod")


def _checked(row):
    need(type(row) is dict and set(row) == {*_HEAD, "steps", "step"}, "mod_invalid")
    need(type(row["id"]) is str and _ID.match(row["id"]) and type(row["changed"]) is int and 0 <= row["changed"] < 2**53, "mod_invalid")
    need(row["kind"] in ("body", "hair", "face") and type(row["asset"]) is str and _ASSET.match(row["asset"])
         and (row["mod"] is None or type(row["mod"]) is str and _ID.match(row["mod"])), "mod_invalid")
    steps = row["steps"]
    need(type(steps) is list and 1 <= len(steps) <= MAX_STEPS and type(row["step"]) is int and 0 <= row["step"] < len(steps), "mod_invalid")
    for step in steps:
        need(type(step) is dict and set(step) == {"recipe", "images", "base"} and type(step["recipe"]) is str
             and len(step["recipe"]) <= 4 * MAX_NOTE and type(json.loads(step["recipe"])) is dict and type(step["images"]) is dict, "mod_invalid")
        need(all(1 <= len(name) <= 120 for name in step["images"]) and all(
            type(key) is str and _HEX64.match(key) for key in (*step["images"].values(), *([] if step["base"] is None else [step["base"]]))), "mod_invalid")
    return row


def _files(row):
    return {key for step in row["steps"] for key in (*step["images"].values(), step["base"]) if key is not None}


class DraftStore:
    """One directory for each draft: ``draft.json`` and its packed files."""

    def __init__(self, root):
        self.root, self._lock, self._heads = Path(root) / DIRECTORY, threading.RLock(), {}

    def _load(self, identity):
        path = self.root / identity / "draft.json"
        need(not path.parent.is_symlink() and path.stat().st_size <= MAX_TEXT, "mod_invalid")
        row = _checked(json.loads(path.read_bytes().decode("utf-8")))
        need(row["id"] == identity, "mod_invalid")
        return row

    def rows(self):
        """What the page lists, the newest first. A damaged draft is left out."""
        with self._lock:
            found, before = [], self._heads
            self._heads = {}
            for directory in (self.root.iterdir() if self.root.is_dir() else ()):
                with suppress(OSError, ValueError, RecursionError):
                    state = (directory / "draft.json").stat()
                    mark, old = (state.st_mtime_ns, state.st_size), before.get(directory.name)
                    need(_ID.match(directory.name), "mod_invalid")
                    head = old[1] if old and old[0] == mark else {key: value for key, value in self._load(directory.name).items() if key in _HEAD}
                    self._heads[directory.name] = mark, head
                    found.append(head)
            return sorted(found, key=lambda row: (row["changed"], row["id"]), reverse=True)

    def keep(self, identity, raw):
        """One picture or model of a draft. Returns the name that the steps give it."""
        need(type(identity) is str and _ID.match(identity), "mod_unknown")
        need(type(raw) is bytes and 0 < len(raw) <= MAX_OBJECT, "mod_size_limit")
        key = hashlib.sha256(raw).hexdigest()
        with self._lock:
            path = self.root / identity / (key + ".z")
            if not path.is_file():
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                part = path.with_suffix(".part")
                part.write_bytes(zlib.compress(raw, 1))
                os.replace(part, path)
        return key

    def save(self, row, now=None):
        need(type(row) is dict and "changed" not in row, "mod_invalid")
        row = _checked({**row, "changed": int(time.time() * 1000 if now is None else now)})
        with self._lock:
            directory, used = self.root / row["id"], _files(row)
            need(all((directory / (key + ".z")).is_file() for key in used), "mod_unknown")
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            raw = json.dumps(row, ensure_ascii=False, sort_keys=True).encode()
            need(len(raw) <= MAX_TEXT, "mod_size_limit")
            part = directory / ".draft.json.part"
            part.write_bytes(raw)
            os.replace(part, directory / "draft.json")
            for path in directory.glob("*.z"):
                if path.stem not in used:
                    path.unlink(missing_ok=True)
            self._tidy(row["id"])
        return row

    def _tidy(self, present):
        """The oldest drafts make room, never the one that is being edited."""
        for directory in self.root.iterdir():  # Files whose draft never came, because the app was closed.
            if not (directory / "draft.json").exists():
                shutil.rmtree(directory, ignore_errors=True)
        total = 0
        for place, row in enumerate(sorted(self.rows(), key=lambda row: row["id"] != present)):
            total += sum(path.stat().st_size for path in (self.root / row["id"]).iterdir())
            if place and (place >= MAX_DRAFTS or total > MAX_BYTES):
                shutil.rmtree(self.root / row["id"], ignore_errors=True)

    def read(self, identity):
        need(type(identity) is str and _ID.match(identity), "mod_unknown")
        with self._lock:
            try:
                return self._load(identity)
            except FileNotFoundError:
                need(False, "mod_unknown")

    def file(self, identity, key):
        need(type(identity) is str and _ID.match(identity) and type(key) is str and _HEX64.match(key), "mod_unknown")
        with self._lock:
            path = self.root / identity / (key + ".z")
            need(path.is_file(), "mod_unknown")
            packed = path.read_bytes()
        try:
            unpack = zlib.decompressobj()
            raw = unpack.decompress(packed, MAX_OBJECT)
        except zlib.error:
            raw = b""
        need(hashlib.sha256(raw).hexdigest() == key, "mod_bundle_invalid")
        return raw

    def remove(self, identity):
        need(type(identity) is str and _ID.match(identity), "mod_unknown")
        with self._lock:
            shutil.rmtree(self.root / identity, ignore_errors=True)
