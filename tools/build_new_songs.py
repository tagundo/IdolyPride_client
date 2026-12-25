#!/usr/bin/env python3
"""Freeze the songs that a later public release of the masters added to the pinned one.

The rows come from the public JSON mirror of the masters, the file lists from the public
resource service. Both must differ from the pinned versions by additions alone; anything
else stops the tool, because then the payload itself has to be prepared again.
Needs the master extra (SQLCipher), for the names that existing songs have in Korean and
English. No network, game process or account is used. See docs/new-songs.md.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
MODULE = ROOT / "src/idoly_local/new_song_data.py"
PROVENANCE = ROOT / "docs/new-songs-data.json"
TABLES = {"Music": ("id",), "PhotoQuestMusic": ("id",), "ShowcaseMusic": ("musicId",),
          "MusicMasteryReward": ("musicId", "characterId")}
# The new conditions only wait for a day that has passed. What remains of them is the condition that they name.
CONDITIONS = {"cd-time-music-hsm-019-26-1224-close-shoot": "cd-clear-area-main-007"}
PEOPLE = ("lyricist", "composer", "arranger", "singer")
CATALOGS = {"android": "public-octo", "ios": "public-octo-ios"}
WIDTH = 100


def need(value, code):
    if not value:
        raise SystemExit("new songs: " + code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def added_rows(old, new, keys):
    """The rows that only ``new`` has; every other row must be equal."""
    identity = lambda row: tuple(row[key] for key in keys)
    known, later = {identity(row): row for row in old}, {identity(row): row for row in new}
    need(len(later) == len(new) and all(later.get(key) == row for key, row in known.items()), "a_known_row_changed")
    return [row for key, row in later.items() if key not in known]


def fields(raw):
    """The top-level protobuf fields as (offset, bytes)."""
    def number(at):
        value = shift = 0
        while True:
            byte, at = raw[at], at + 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value, at
            shift += 7
    at, result = 0, []
    while at < len(raw):
        start = at
        tag, at = number(at)
        need(tag & 7 in (0, 2), "catalog_field")
        value, at = number(at)
        at += value if tag & 7 == 2 else 0
        result.append((start, raw[start:at]))
    return result


def catalog_changes(old, new):
    """[(offset in old, removed bytes, inserted bytes)]: another first field, the revision, and added entries."""
    known, later, result, at = fields(old), fields(new), [], 0
    need(known[0][1][0] == later[0][1][0] == 8, "catalog_revision")
    result.append([0, len(known[0][1]), later[0][1]])
    known, later = known[1:], later[1:]
    for _offset, entry in later:
        if at < len(known) and known[at][1] == entry:
            at += 1
            continue
        offset = known[at][0] if at < len(known) else len(old)
        if len(result) > 1 and result[-1][0] == offset:
            result[-1][2] += entry
        else:
            result.append([offset, 0, entry])
    need(at == len(known), "catalog_entry_changed")
    return result


def literal(text, indent):
    pad = " " * indent
    return "(\n" + "".join(f"{pad}    {text[at:at + WIDTH]!r}\n" for at in range(0, len(text), WIDTH)) + pad + ")"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path, help="data directory of the installed server payload")
    parser.add_argument("--old", required=True, type=Path, help="JSON tables of the mirror at the known release")
    parser.add_argument("--new", required=True, type=Path, help="JSON tables of the mirror at the later release")
    parser.add_argument("--commit", required=True, help="commit of the mirror at the later release")
    parser.add_argument("--version", required=True, help="master version of the later release")
    parser.add_argument("--android", required=True, type=Path, help="file list of the resource service")
    parser.add_argument("--ios", required=True, type=Path, help="file list of the resource service")
    args = parser.parse_args()
    from idoly_local.master_build import _sqlcipher_driver
    from idoly_local.master_translation_build import read_master_rows
    from idoly_local.schema import Schema
    from google.protobuf import message_factory

    schema = Schema.from_descriptor_set(args.data / "protocol/idolypride-6.1.1.pb")
    rows = {table: added_rows(load(args.old / (table + ".json")), load(args.new / (table + ".json")), keys)
            for table, keys in TABLES.items()}
    conditions = {row["id"] for row in load(args.data / "master-json/Condition.json")}
    for table, entries in rows.items():
        need(entries, "nothing_added")
        names = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table)).DESCRIPTOR
        spelling = {field.name.lower(): field.name for field in names.fields}
        for index, row in enumerate(entries):
            row = entries[index] = {spelling[key.lower()]: value for key, value in row.items()}
            if table == "PhotoQuestMusic":
                for key in ("viewConditionId", "unlockConditionId"):
                    row[key] = CONDITIONS.get(row[key], row[key])
                    need(not row[key] or row[key] in conditions, "unknown_condition")

    # People keep the names that they have in the other songs. A title waits for its translation.
    driver, _version = _sqlcipher_driver()
    pool, texts = args.data / "original-master/assets/master", {}
    original = {row["id"]: row for row in load(args.data / "master-json/Music.json")}
    for language in ("ko", "en"):
        tag = load(args.data / f"original-master/languages/{language}/master-tag.json")
        pack = next(pack for pack in tag["masterTagPacks"] if pack["type"] == "Music")
        known = {}
        for row in read_master_rows(schema, driver, pool, pack):
            for key in PEOPLE:
                if row[key] != original[row["id"]][key]:  # Some songs of a person may lack a translation.
                    known.setdefault(original[row["id"]][key], set()).add(row[key])
        wanted = {row[key] for table in ("Music", "PhotoQuestMusic") for row in rows[table] for key in PEOPLE}
        need(all(len(known.get(name, ())) < 2 for name in wanted), "two_translations")
        texts[language] = {name: value for name in sorted(wanted) for value in known.get(name, ())}

    catalogs, proof = {}, {}
    for platform, directory in CATALOGS.items():
        old, new = (args.data / directory / "manifest.pb").read_bytes(), getattr(args, platform).read_bytes()
        changes = catalog_changes(old, new)
        revision = message_revision(changes[0][2])
        catalogs[platform] = {"installed_sha256": sha(old), "revision": revision, "sha256": sha(new),
                              "changes": [(offset, removed, base64.b85encode(data).decode())
                                          for offset, removed, data in changes]}
        proof[platform] = {"installed_sha256": sha(old), "revision": revision, "sha256": sha(new), "bytes": len(new),
                           "added_entries": len(fields(new)) - len(fields(old))}
    version = (args.data / "master-json/!version.txt").read_text().strip()
    encoded = base64.b85encode(zlib.compress(canonical(rows), 9)).decode()
    lines = ["# Generated by tools/build_new_songs.py. Do not edit.", f"MASTER_VERSION = {version!r}  # The installed masters",
             "# Base85 of zlib-compressed JSON: table -> rows", "ROWS = " + literal(encoded, 0),
             "# Language -> original name -> its translation in the other songs", "TEXTS = {"]
    for language, names in texts.items():
        lines += [f"    {language!r}: {{", *(f"        {name!r}: {value!r}," for name, value in names.items()), "    },"]
    lines += ["}", "# (offset in the installed list, removed bytes, base85 of the bytes in their place)", "CATALOGS = {"]
    for platform, entry in catalogs.items():
        lines += [f"    {platform!r}: {{", *(f"        {key!r}: {entry[key]!r}," for key in ("installed_sha256", "revision", "sha256")),
                  "        'changes': ("]
        lines += [f"            ({offset}, {removed}, {literal(text, 12)})," for offset, removed, text in entry["changes"]]
        lines += ["        ),", "    },"]
    MODULE.write_text("\n".join([*lines, "}"]) + "\n", encoding="utf-8")
    PROVENANCE.write_text(json.dumps({
        "schema": 1, "installed_master_version": version, "source_master_version": args.version,
        "source_repository": "https://github.com/CyleAR/ipr-master-diff", "source_commit": args.commit,
        "rows": {table: len(entries) for table, entries in rows.items()}, "rows_sha256": sha(canonical(rows)),
        "replaced_conditions": CONDITIONS, "catalogs": proof}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rows": {table: len(entries) for table, entries in rows.items()}, "texts": texts,
                      "catalogs": proof}, ensure_ascii=False, indent=1))


def message_revision(field):
    value = 0
    for shift, byte in enumerate(field[1:]):
        value |= (byte & 127) << 7 * shift
    return value


if __name__ == "__main__":
    main()
