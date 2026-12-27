# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list of the game's files whose rows can change while the server and the game run.

The game asks for "the changes since revision N" and puts each row it gets over the row of the same
name. So a change needs only the rows that differ, not the 54,000 others: a phone would take many
seconds to read the whole list again. ``octo_manifest`` stays the one place that checks a list; this
class adds later rows to a checked one. Rows and files that were served before stay valid, because a
download of the running game may still name them.
"""
from __future__ import annotations

import os
import threading
from types import MappingProxyType

from .octo_manifest import Database, OctoManifest, OctoObject, _crypt, _read_varint, _varint

_BUNDLES, _TAGS = 2, 3  # Fields of the list: its asset bundles and the names of their tags.


def _fields(wire):
    """(number, start, start of the value, end) of each field of a serialized list."""
    at = 0
    while at < len(wire):
        start = at
        key, at = _read_varint(wire, at)
        if key & 7 == 2:
            size, value = _read_varint(wire, at)
            at = value + size
        elif key & 7 == 0:
            value = at
            _, at = _read_varint(wire, at)
        else:
            raise ValueError("Unsupported field in the resource list")
        yield key >> 3, start, value, at


class LiveManifest(OctoManifest):
    """``advance`` gets the present revision and returns the next one, which it has written down."""

    def __init__(self, base, advance):
        self.__dict__.update(base.__dict__)
        self.base, self._advance, self._lock = base, advance, threading.Lock()
        self._rows, self._now, self._whole = {}, None, None
        self.added = MappingProxyType({})  # The records of all changes so far.
        self.delivered = None  # The newest revision that a game has asked for and received.

    @property
    def changed(self):
        return self._now is not None

    def rows(self, names):
        """The rows of asset bundles by name, as the list of the start of the server has them."""
        wire, wanted = self._full, {}
        for name in names:
            raw = name.encode("ascii")
            mark, at = b"\x1a" + _varint(len(raw)) + raw, -1  # Field 3 of a row.
            while (at := wire.find(mark, at + 1)) >= 0:
                wanted[at] = name
        found, places = {}, iter(sorted(wanted))
        place = next(places, None)
        for number, _, value, end in _fields(wire):
            hit = False
            while place is not None and place < end:
                hit, place = hit or place >= value, next(places, None)
            if hit and number == _BUNDLES:
                row = Database.FromString(b"\x12" + _varint(end - value) + wire[value:end]).assetBundleList[0]
                if row.name in names:
                    found[row.name] = row
            if place is None:
                break
        return found

    def change(self, rows):
        """Serve these rows from now on, in place of those with their names."""
        with self._lock:
            merged = {**self._rows, **{row.name: row for row in rows}}
            objects, added = dict(self.objects), dict(self.added)
            for row in rows:
                record = OctoObject("assetbundle", row.uploadVersionId, row.objectName, row.generation, row.size, row.md5.lower(), row.name)
                if objects.setdefault(record.identity, record) != record:
                    raise ValueError("Another file has this identity")
                added[record.identity] = record
            revision = self._advance(self.revision)
            # The game replaces its whole table of tags with the one it gets, so that table is always complete.
            part = Database(revision=revision, urlFormat=self.local_url_format,
                            assetBundleList=[merged[name] for name in sorted(merged)],
                            tagname=[self._full[value:end].decode("utf-8") for number, _, value, end in _fields(self._full) if number == _TAGS])
            unchanged = Database(revision=revision, urlFormat=self.local_url_format)
            self._rows, self._whole, self.objects, self.added = merged, None, MappingProxyType(objects), MappingProxyType(added)
            self._now = revision, part.SerializeToString(deterministic=True), unchanged.SerializeToString(deterministic=True)
            self.revision = revision
            return revision

    def _complete(self, revision):
        """The complete list with the changed rows, for a game that holds none or an older one."""
        with self._lock:
            if self._whole is None or self._whole[0] != revision:
                wire, parts, last, names = self._full, [], 0, {name: row for name, row in self._rows.items()}
                marks = sorted({at for name in names for at in _all(wire, b"\x1a" + _varint(len(name)) + name.encode("ascii"))})
                place = 0
                for number, start, value, end in _fields(wire):
                    if number == 1:
                        parts += [wire[last:start], b"\x08" + _varint(self.revision)]
                        last = end
                    hit = False
                    while place < len(marks) and marks[place] < end:
                        hit, place = hit or marks[place] >= value, place + 1
                    if hit and number == _BUNDLES:
                        name = Database.FromString(wire[start:end]).assetBundleList[0].name
                        if name in names:
                            raw = names[name].SerializeToString(deterministic=True)
                            parts += [wire[last:start], b"\x12" + _varint(len(raw)) + raw]
                            last = end
                self._whole = self.revision, b"".join([*parts, wire[last:]])
            return self._whole[1]

    def manifest_response(self, path, headers):
        now = self._now
        match = self._list.fullmatch(path) if isinstance(path, str) else None
        known = match and now and self.base.revision <= int(match[1]) <= now[0]
        # The base checks the address and the headers of every request, and knows which older lists it may replace.
        asked = path if now is None or not known else path[:match.start(1)] + str(self.base.revision)
        answer = self.base.manifest_response(asked, headers)
        if now is None:
            self.delivered = self.base.revision
            return answer
        revision = int(match[1])
        plain = now[2] if revision == now[0] else now[1] if known else self._complete(now[0])
        self.delivered = now[0]
        count, iv = 16 - len(plain) % 16, os.urandom(16)
        return iv + _crypt(self._aes, True, self._key, iv, plain + bytes((count,)) * count)


def _all(wire, mark):
    at = -1
    while (at := wire.find(mark, at + 1)) >= 0:
        yield at
