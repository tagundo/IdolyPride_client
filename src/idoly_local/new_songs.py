"""Songs that the game received after the master version of the payload.

A public release of the masters after the pinned one added only rows: three songs, their
films and a few lines about them. new_song_data holds these rows. The game reads the tables
from encrypted packs and the server reads them from JSON, so both get the same rows, as with
the guests: the packs are copied under new names, the rows for the server exist in memory
only, and the installed files are never changed. When a pack cannot be copied completely,
the game keeps the original tag and the server does not know the songs either.
docs/new-songs.md explains the source and how to add the next ones.
"""
from __future__ import annotations

import base64
from bisect import bisect_right
from functools import partial
import json
from pathlib import Path
import zlib

from .client_master_patch import _read, _replace
from .gameplay import _Catalog
from .master_pack_copy import changed_tag, insert_rows
from .new_song_data import MASTER_VERSION, ROWS, TEXTS

TABLES = ("Music", "PhotoQuestMusic", "ShowcaseMusic", "MusicMasteryReward")
TAG_NAME = "active-new-songs-master-tag.json"
_PREFIX = "new-songs-"
_MAX_TAG = 512 * 1024


def song_rows(language="ja", *, media_mode=False):
    """The new rows of each table, in the form of the public master JSON."""
    rows = json.loads(zlib.decompress(base64.b85decode(ROWS)))
    for table in ("Music", "PhotoQuestMusic"):
        for row in rows[table]:
            row.update({name: TEXTS[language][value] for name, value in row.items()
                        if type(value) is str and value in TEXTS.get(language, {})})
    if media_mode:  # As in every row of the viewing masters.
        for row in rows["PhotoQuestMusic"]:
            row.update(viewConditionId="", unlockConditionId="")
    return rows


# ---- The server's own tables ----

_open_directories: dict[Path, dict[str, list]] = {}
_original_rows = _Catalog.rows


def _rows(self, table, *, required=False):
    """_Catalog.rows with the new songs of an open directory."""
    rows = _original_rows(self, table, required=required)
    songs = _open_directories.get(self.directory) if table in TABLES else None
    if not songs or not rows:
        return rows
    extended = self.__dict__.setdefault("_new_songs", {})
    if extended.get(table) is not rows:
        rows = extended[table] = self.loaded[table] = [*rows, *songs[table]]
    return rows


_Catalog.rows = _rows


def close_songs(master_dir):
    """Give the server the installed tables alone."""
    _open_directories.pop(Path(master_dir), None)


# ---- The packs that the game reads ----

def open_songs(schema, master_tag, pack_dir, master_dir, language, *, media_mode, mv_sort, aes_cbc=None) -> Path:
    """The tag to serve: with the copied packs and the server's tables extended, or ``master_tag`` itself."""
    path, master_dir = Path(master_tag), Path(master_dir)
    close_songs(master_dir)
    try:
        catalog = _Catalog(master_dir)
        if catalog.version() != MASTER_VERSION:
            return path
        songs = song_rows()
        known = catalog.ids("Music", required=True)
        if any(row["id"] in known for row in songs["Music"]):
            return path  # The payload has caught up.
        rows = song_rows(language, media_mode=media_mode)
        changes = {table: partial(insert_rows, rows=rows[table]) for table in TABLES}
        changes["PhotoQuestMusic"] = partial(_insert_sorted, rows=rows["PhotoQuestMusic"], choice=mv_sort)
        tag = changed_tag(schema, json.loads(_read(path, _MAX_TAG).decode("utf-8")), Path(pack_dir), changes,
                          _PREFIX, "new-songs-v1-", aes_cbc)
        destination = path.with_name(TAG_NAME)
        _replace(destination, json.dumps(tag, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    except Exception:  # Also those of a platform's AES. The game must open without the songs, too.
        return path
    _open_directories[master_dir] = songs
    return destination


def _insert_sorted(database, table, message, rows, choice):
    """Add the films to the photography list, whose pack has the player's sort order in its ``order``.

    The new songs are the newest ones. See master_sort_build.sort_rows for the four orders.
    """
    listed = [message.FromString(data) for data, in database.execute(f'SELECT "data" FROM "{table}"')]
    listed.sort(key=lambda row: (row.order, row.id))
    rows = sorted(rows, key=lambda row: (row["order"], row["id"]))
    if choice == "recent":
        order = [row["id"] for row in rows] + [row.id for row in listed]
    elif choice == "old":
        order = [row.id for row in listed] + [row["id"] for row in rows]
    else:
        keys = [row.name.casefold() if choice == "title" else row.id for row in listed]
        order = [row.id for row in listed]
        for row in rows:
            key = row["name"].casefold() if choice == "title" else row["id"]
            at = bisect_right(keys, key)
            keys.insert(at, key)
            order.insert(at, row["id"])
    ranks = {identity: rank for rank, identity in enumerate(order, 1)}
    for row in listed:
        row.order = ranks[row.id]
        database.execute(f'UPDATE "{table}" SET "data" = ? WHERE "Id" = ?',
                         (row.SerializeToString(deterministic=True), row.id))
    insert_rows(database, table, message, [{**row, "order": ranks[row["id"]]} for row in rows])
