# SPDX-License-Identifier: AGPL-3.0-or-later
"""Changed copies of 3D files that the game receives instead of the originals.

A mod names original asset bundles and holds a complete changed copy of each. The editor of both
apps makes them. The server never changes an original: while a mod is on, the row of its bundle
in the list that the game reads gets the size, hash and generation of the copy. Off, the row is
the original one again. The game sees a newer list in both cases and fetches only what differs.
A file whose name is that of an original with a mark (``original_name``) gets a row of its own
instead: the mod is an outfit beside the original. Those rows come and go with the start of the
server, together with the tables that name them (added_outfits.py).
docs/mods.md explains the format.
"""
from __future__ import annotations

from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import threading
import time

from .octo_manifest import Database, OctoObject

DIRECTORY = "mods"
MAX_OBJECT, MAX_OBJECTS, MAX_MODS, MAX_NOTE = 64 * 1024 * 1024, 16, 200, 1024 * 1024
# Only characters and the pictures of their outfits. Nothing here is a program or a rule of the game.
NAME = re.compile(r"(?:mdl_chr_[a-z0-9-]{1,60}_(?:body|hair|face)|img_(?:cos|hair)_thumb_[a-z0-9-]{1,60}"
                  r"|spi_sd_chr_(?:cos|hair)_[a-z0-9-]{1,60}(?:\.atlas|\.skl)?)\Z")
_ADDED = re.compile(r"((?:mdl_chr|img_(?:cos|hair)_thumb|spi_sd_chr_cos)_[a-z0-9-]+)-m[0-9a-f]{8}((?:_body|_hair|_face|\.atlas|\.skl)?)\Z")
_ID, _HEX32, _HEX64 = re.compile(r"[0-9a-f]{16}\Z"), re.compile(r"[0-9a-f]{32}\Z"), re.compile(r"[0-9a-f]{64}\Z")
_SDK_NAME = re.compile(r"[A-Za-z0-9]{6}\Z")
_FIELDS = {"schema", "id", "name", "created", "enabled", "platform", "objects", "note"}


class ModError(ValueError):
    """A fixed code that the page translates; never a path or the text of an exception."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def need(condition, code):
    if not condition:
        raise ModError(code)


def original_name(name):
    """The original of a file that stands beside it under a name of its own, or none."""
    found = _ADDED.match(name)
    return found[1] + found[2] if found else None


def _sdk_name(name, number):
    """Six letters or digits, as the game wants them, and the same for the same file."""
    value, letters = int.from_bytes(hashlib.sha256(f"{number}/{name}".encode()).digest(), "big"), ""
    for _ in range(6):
        value, place = divmod(value, 62)
        letters += "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"[place]
    return letters


def _pairs(items):
    row = dict(items)
    need(len(row) == len(items), "mod_invalid")
    return row


def plain_bundle(raw, name):
    """The bundle as Unity reads it."""
    return raw if raw.startswith(b"UnityFS\0") else masked_bundle(raw, name)


def masked_bundle(raw, name):
    """Hide or show the first 256 bytes: every original of a character keeps them behind its name."""
    source, values = name.encode("ascii"), bytearray(len(name) * 2)
    for index, value in enumerate(source):
        values[index * 2], values[len(values) - 1 - index * 2] = value, value ^ 255
    check = 0x9B
    for value in values:
        check = ((check & 1) << 7 | check >> 1) ^ value
    return bytes(value ^ values[index % len(values)] ^ check for index, value in enumerate(raw[:256])) + raw[256:]


def _signature(rows):
    return [(row["id"], [item["sha256"] for item in row["objects"]]) for row in rows]


def _checked(row):
    need(type(row) is dict and set(row) == _FIELDS and row["schema"] == 1 and type(row["schema"]) is int, "mod_invalid")
    need(type(row["id"]) is str and _ID.match(row["id"]) and type(row["enabled"]) is bool
         and row["platform"] in ("android", "ios") and type(row["created"]) is int and 0 <= row["created"] < 2**53, "mod_invalid")
    need(type(row["name"]) is str and 1 <= len(row["name"].strip()) <= 80 and row["name"].isprintable(), "mod_name_invalid")
    need(type(row["note"]) is dict and len(json.dumps(row["note"], ensure_ascii=False).encode()) <= MAX_NOTE, "mod_note_invalid")
    objects = row["objects"]
    need(type(objects) is list and 1 <= len(objects) <= MAX_OBJECTS, "mod_invalid")
    for item in objects:
        need(type(item) is dict and set(item) == {"name", "bytes", "md5", "sha256"} and type(item["name"]) is str
             and NAME.match(item["name"]), "mod_object_unsupported")
        need(type(item["bytes"]) is int and 0 < item["bytes"] <= MAX_OBJECT and type(item["md5"]) is str and _HEX32.match(item["md5"])
             and type(item["sha256"]) is str and _HEX64.match(item["sha256"]), "mod_invalid")
    need(len({item["name"] for item in objects}) == len(objects), "mod_invalid")
    marks = {(match := _ADDED.match(item["name"])) and item["name"][match.end(1):match.start(2)] for item in objects}
    need(len(marks) == 1 and (marks == {None} or any(item["name"].startswith("mdl_chr_") for item in objects)), "mod_invalid")
    return row


class ModStore:
    """One directory for each mod: ``mod.json`` and its bundles, named after their SHA-256."""

    def __init__(self, root):
        self.root, self._lock = Path(root) / DIRECTORY, threading.RLock()
        self.served = frozenset()  # The mods that the game of this run was told about.

    def _write(self, row, directory):
        raw = json.dumps(_checked(row), ensure_ascii=False, sort_keys=True).encode()
        part = directory / ".mod.json.part"
        with part.open("wb") as target:
            target.write(raw); target.flush(); os.fsync(target.fileno())
        os.replace(part, directory / "mod.json")

    def rows(self):
        """Every readable mod, the oldest first. A damaged one is left out and stays on the disk."""
        with self._lock:
            found = []
            for directory in (self.root.iterdir() if self.root.is_dir() else ()):
                if not _ID.match(directory.name) or directory.is_symlink():
                    continue
                with suppress(OSError, ValueError, RecursionError):
                    path = directory / "mod.json"
                    need(not path.is_symlink() and path.stat().st_size <= 2 * MAX_NOTE, "mod_invalid")
                    row = _checked(json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=_pairs))
                    files = [directory / (item["sha256"] + ".bundle") for item in row["objects"]]
                    need(row["id"] == directory.name and all(
                        not file.is_symlink() and file.stat().st_size == item["bytes"] for file, item in zip(files, row["objects"])), "mod_invalid")
                    found.append(row)
            return sorted(found, key=lambda row: (row["created"], row["id"]))

    def add(self, name, platform, objects, note=None, *, enabled=True, now=None):
        """Store a complete mod. ``objects`` are pairs of an original's name and its changed copy."""
        need(type(objects) in (list, tuple) and 1 <= len(objects) <= MAX_OBJECTS, "mod_invalid")
        items, copies = [], []
        for original, raw in objects:
            need(type(original) is str and NAME.match(original), "mod_object_unsupported")
            need(type(raw) is bytes and 0 < len(raw) <= MAX_OBJECT and raw.startswith(b"UnityFS\0"), "mod_bundle_invalid")
            raw = masked_bundle(raw, original)  # The game gets the form of the originals.
            copies.append(raw)
            items.append({"name": original, "bytes": len(raw), "md5": hashlib.md5(raw, usedforsecurity=False).hexdigest(),
                          "sha256": hashlib.sha256(raw).hexdigest()})
        row = _checked({"schema": 1, "id": secrets.token_hex(8), "name": name, "created": int(time.time() * 1000 if now is None else now),
                        "enabled": enabled, "platform": platform, "objects": items, "note": {} if note is None else note})
        with self._lock:
            need(len(self.rows()) < MAX_MODS, "mod_too_many")
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            for left in self.root.glob(".part-*"):  # A copy that the app did not live to finish.
                shutil.rmtree(left, ignore_errors=True)
            part = self.root / (".part-" + row["id"])
            part.mkdir(mode=0o700)
            try:
                for item, raw in zip(items, copies):
                    with (part / (item["sha256"] + ".bundle")).open("wb") as target:
                        target.write(raw); target.flush(); os.fsync(target.fileno())
                self._write(row, part)
                os.replace(part, self.root / row["id"])
            except BaseException:
                shutil.rmtree(part, ignore_errors=True)
                raise
        return row

    def _row(self, identity):
        need(type(identity) is str and _ID.match(identity), "mod_unknown")
        row = next((row for row in self.rows() if row["id"] == identity), None)
        need(row is not None, "mod_unknown")
        return row

    def enable(self, identity, enabled):
        need(type(enabled) is bool, "mod_invalid")
        with self._lock:
            row = {**self._row(identity), "enabled": enabled}
            self._write(row, self.root / identity)
            return row

    def remove(self, identity):
        with self._lock:
            self._row(identity)
            if identity in self.served:  # The game of this run may still ask for its files.
                os.replace(self.root / identity, self.root / (".gone-" + identity))
                return
            part = self.root / (".part-" + identity)
            os.replace(self.root / identity, part)  # Gone at once, also when the deletion is cut short.
            shutil.rmtree(part, ignore_errors=True)

    def serve(self, identities):
        """A new run of the server: it uses these mods, and nothing needs the deleted ones of the last run any more."""
        with self._lock:
            self.served = frozenset(identities)
            for left in self.root.glob(".gone-*"):
                shutil.rmtree(left, ignore_errors=True)

    def serve_also(self, identities):
        """Mods that came during this run. The game may still ask for a file of the earlier ones."""
        with self._lock:
            self.served |= set(identities)

    def read(self, identity, name):
        with self._lock:
            item = next((item for item in self._row(identity)["objects"] if item["name"] == name), None)
            need(item is not None, "mod_unknown")
            raw = (self.root / identity / (item["sha256"] + ".bundle")).read_bytes()
        need(hashlib.sha256(raw).hexdigest() == item["sha256"], "mod_bundle_invalid")
        return plain_bundle(raw, name)


class ModLayer:
    """The list of files with the changed rows, and the copies behind them, for one run of the server."""

    def __init__(self, store, platform):
        self.platform, self.active, self.skipped, self.originals, self._files, self._store = platform, [], [], {}, {}, store
        self._before, self._chosen = {}, {}  # The original rows of the list, and the copies that now stand in their place.
        self.added = {}  # Files beside the originals, with the name of their mod. The tables of the game name them until the next start.
        self._homeless = set()  # Those whose original is not in the list.
        self.rows = self.wanted()
        store.serve(row["id"] for row in self.rows)

    def wanted(self):
        return [row for row in self._store.rows() if row["enabled"] and row["platform"] == self.platform]

    @staticmethod
    def _choose(rows):
        return {item["name"]: (row, item) for row in rows for item in row["objects"]}  # The newest mod of a file wins.

    @staticmethod
    def _titles(rows):
        return {item["name"]: row["name"] for row in rows for item in row["objects"] if original_name(item["name"])}

    @property
    def outdated(self):
        """Whether an outfit beside the originals came, went or was renamed, which the game learns when it starts."""
        return {name: title for name, title in self._titles(self.rows).items() if name not in self._homeless} != self.added

    def _insert(self, database, chosen, identities):
        """A row for each file beside an original. It opens what the original opens."""
        originals, wanted = {row.name: row for row in database.assetBundleList}, [name for name in sorted(chosen) if original_name(name)]
        if not wanted:
            return
        numbers = {row.id for row in database.assetBundleList}
        places = {(row.uploadVersionId, row.objectName) for row in database.assetBundleList}
        for name in wanted:
            source = originals.get(original_name(name))
            if name in originals or source is None or source.state == 4:
                self._homeless.add(name)
                continue
            row, item = chosen[name]
            entry = type(source).FromString(source.SerializeToString())
            entry.name = name
            entry.id = 10_000_000 + int(hashlib.sha256(name.encode()).hexdigest()[:6], 16)  # Far from the originals, and always the same.
            while entry.id in numbers:
                entry.id += 1
            entry.objectName = next(text for text in (_sdk_name(name, number) for number in range(99)) if (entry.uploadVersionId, text) not in places)
            if self._replace(entry, row, item, identities.__contains__):
                self.originals.pop(name, None)
                database.assetBundleList.append(entry)
                numbers.add(entry.id)
                places.add((entry.uploadVersionId, entry.objectName))
                identities.add((entry.uploadVersionId, entry.objectName, entry.generation))
                self.added[name] = row["name"]

    def _replace(self, entry, row, item, taken):
        """Let a row of the list name the copy. ``taken`` says whether another file has an identity."""
        generation = int(item["sha256"][:15], 16) or 1
        if entry.state == 4 or not _SDK_NAME.match(entry.objectName) or taken((entry.uploadVersionId, entry.objectName, generation)):
            return False
        if entry.name not in self._before:
            self._before[entry.name] = entry.SerializeToString()
            self.originals[entry.name] = OctoObject("assetbundle", entry.uploadVersionId, entry.objectName, entry.generation, entry.size, entry.md5.lower(), entry.name)
        entry.generation, entry.size, entry.md5, entry.crc, entry.state = generation, item["bytes"], item["md5"], 0, 2
        record = OctoObject("assetbundle", entry.uploadVersionId, entry.objectName, generation, item["bytes"], item["md5"], entry.name)
        self._files[record.cache_key] = record, row["id"], item["sha256"]
        self._chosen[entry.name] = item["sha256"]
        return True

    def apply(self, manifest):
        """The changed list, or the same bytes when no mod is on."""
        chosen = self._choose(self.rows)
        if not chosen:
            return manifest
        database, used = Database.FromString(manifest), set()
        identities = {(row.uploadVersionId, row.objectName, row.generation) for row in database.assetBundleList}
        for entry in database.assetBundleList:
            if entry.name in chosen and self._replace(entry, *chosen[entry.name], identities.__contains__):
                used.add(entry.name)
        self._insert(database, chosen, identities)
        used |= self.added.keys()
        self.active = sorted(used)
        self.skipped = sorted(set(chosen) - used)
        # A game that holds the original list must not take the changed one for the same.
        database.revision = min(database.revision + 1, 2**31 - 1)
        return database.SerializeToString(deterministic=True) if used else manifest

    def refresh(self, manifest):
        """Bring a ``LiveManifest`` to the mods that are on now, while the game runs. True when a row changed."""
        rows, before = self.wanted(), dict(self._chosen)
        chosen, changed = self._choose(rows), []
        differ = {name for name in chosen.keys() | self._chosen.keys()
                  if self._chosen.get(name) != (chosen[name][1]["sha256"] if name in chosen else None)}
        listed = manifest.rows(differ - self._before.keys())
        for name in sorted(differ):
            if original_name(name) and (name not in self.added or name not in chosen):
                continue  # The next start brings it, or takes it away.
            if name in self._before:
                entry = type(Database().assetBundleList.add()).FromString(self._before[name])
                entry.state = 2  # The game takes a row of this state in place of the one it has.
            elif name in listed:
                entry = listed[name]
            else:
                continue
            if name in chosen:
                original = self.originals.get(name)
                own = lambda key: (known := manifest.objects.get(("assetbundle", *key))) is not None and (known.name != name or known == original)
                if not self._replace(entry, *chosen[name], own):
                    continue
            else:
                del self._chosen[name]
            changed.append(entry)
        self._store.serve_also(row["id"] for row in rows)
        if changed:
            try:
                manifest.change(changed)
            except BaseException:
                self._chosen = before
                raise
            with suppress(OSError):  # Only for a later start, which deletes the copies that nothing names any more.
                self._remember(self._files)
        self.rows, used = rows, chosen.keys() & self._chosen.keys()
        self.active, self.skipped = sorted(used), sorted(chosen.keys() - used)
        return bool(changed)

    def tidy(self, cache_root):
        """Delete the copies of former mods from the cache of the game's files; nothing else names them."""
        path, now = self._store.root / f"served-{self.platform}.json", set(self._files)
        try:
            before = {key for key in json.loads(path.read_text("ascii")) if type(key) is str and _HEX64.match(key)}
        except (OSError, ValueError, TypeError):
            before = set()
        for key in before - now:
            with suppress(OSError):
                (Path(cache_root) / key[:2] / (key + ".bin")).unlink()
        if before != now:
            self._remember(now)

    def _remember(self, keys):
        self._store.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self._store.root / f"served-{self.platform}.json").write_text(json.dumps(sorted(keys)), "ascii")

    def open_source(self, record):
        """The copy of a changed row, as a stream for the cache, which checks its size and MD5 again."""
        found = self._files.get(record.cache_key)
        if found is None:
            return None
        expected, identity, digest = found
        need(record == expected, "mod_invalid")
        for directory in (identity, ".gone-" + identity):  # Deleted during this run, it is still there under the second name.
            with suppress(FileNotFoundError):
                return (self._store.root / directory / (digest + ".bundle")).open("rb")
        raise FileNotFoundError(record.name)
