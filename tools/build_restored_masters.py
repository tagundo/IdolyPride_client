#!/usr/bin/env python3
"""Embed the original master tables that restored features read but no payload ships.

The installed payload has a fixed table set, so extra tables cannot be added to
data/master-json without breaking every existing install. This tool decodes the
same pinned public archive and writes one Python data module instead. Rows keep
their original order and every protobuf field. Tables with a FILTER ship only
part of their rows; the provenance file records the filter and both row counts.
A grouped table keeps every row, but writes the values that a group shares once.

Needs the master extra (SQLCipher). No network, game process or account is used.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import zlib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

POLICY = "restored-master-tables-v1"
MODULE = ROOT / "src/idoly_local/restored_master_data.py"
PROVENANCE = ROOT / "docs/restored-master-data.json"
PIN = ROOT / "data/latest-server-data-pin.json"
SCHEMA_SHA256 = "c82cee62abdca7144d11e710a6f773211464a89d2ddede207999a0a5e7aec8ad"
MASTER_VERSION = "6b77e0d8a64b26d5bebd09a7c19a47f2dfad2af914c5160418aa2e7292e13a11"
MAX_MODULE = 2 * 1024**2
MAX_MEMBER = 16 * 1024**2
WIDTH = 100

TABLES = (
    "AccessoryEnhancement", "ActivityAbility", "ActivityFanEvent", "ActivityPerformance", "ActivityPromotion",
    "ActivityRefresh", "CardDuplicateExp", "CardDuplicateReward", "CardEvolution", "CardEvolutionLevel",
    "CardEvolutionLevelRelease", "CardRank", "CardSupportRelease", "CompanyEnjoyObtainPointItemSetting",
    "CompanyPoint", "CompanySalarySetting", "Exercise", "ExerciseAccessoryGroup", "ExerciseCardGroup",
    "ExerciseCostume", "ExerciseDeck", "ExercisePhotoGroup", "ExerciseUser", "FunctionLock", "Gacha", "GachaButton",
    "Guild", "HierarchyDivisionReward", "HierarchyReward", "LiveAbility", "LiveBonus", "LiveBonusGroup", "LoginBonus",
    "LoginBonusText", "MusicMasteryLevel", "MusicMasteryReward", "MusicMasteryRewardSet", "PhotoAbility",
    "PhotoAbilitySet", "PhotoAbilityTarget", "PhotoAllInOne", "PhotoExpressionStagePosition", "PhotoFacial",
    "PhotoRarityLevel", "PhotoRecipe", "PhotoRecipeAbilitySet", "PhotoRetouchEnhance", "QuestCharacterAdvantage",
    "QuestContestRankingSeason", "Salary", "ShowcaseFrame", "ShowcaseHashtag", "ShowcaseMusic", "ShowcaseSetting",
    "ShowcaseToy", "StaffLevel", "StaffLevelLimitBreakRank", "StaffTrainingReset", "StaffTrainingResetGroup",
    "Telephone", "TotalStaffEnhanceAdvantage",
)
TICKET_GACHAS = ("gacha-item-21-0624-03-ticket-piece", "gacha-item-21-0624-04-ticket-r5-piece",
                 "gacha-ticket-21-0816-01-r5")
# These draw for free stones or the ordinary ticket: one banner for the first
# 72 hours, and the six memorial banners, whose original period is over.
STONE_GACHAS = ("gacha-beginner-21-1126", "gacha-birthday-26-1030-01", "gacha-fes-26-1030-01",
                "gacha-limited-26-1030-01", "gacha-limited-26-1030-02", "gacha-link-26-1030-01",
                "gacha-normal-26-1030-01")
# For the pieces of promotions and fan events, one banner for each range of manager levels, all without an end.
WORK_GACHAS = tuple(f"gacha-item-activity-{kind}-01-mlv-{level}-24-0701"
                    for kind in ("fan", "promotion") for level in (1, 70, 130, 180))
GACHAS = (*TICKET_GACHAS, *STONE_GACHAS, *WORK_GACHAS)
_RECIPE_SETS, _RECIPE_COLUMNS = "pab-set-recipe-", ("id", "photoAbilitySetId", "order")
FILTERS = {"Gacha": {"field": "id", "values": GACHAS}, "GachaButton": {"field": "gachaId", "values": GACHAS},
           # The sets that only a photo recipe names are a table of their own, so that no draw can meet them.
           "PhotoAbilitySet": {"field": "id", "excluded_prefix": _RECIPE_SETS},
           "PhotoRecipeAbilitySet": {"source": "PhotoAbilitySet", "field": "id", "prefix": _RECIPE_SETS},
           "PhotoRecipe": {"grouped": _RECIPE_COLUMNS}}


def need(value, code):
    if not value:
        raise ValueError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(rows):
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def grouped(rows, columns):
    """One row for each group of equal values, which holds the ``columns`` that differ as lists."""
    groups = {}
    for row in rows:
        shared = {name: value for name, value in row.items() if name not in columns}
        group = groups.setdefault(canonical(shared), {**shared, **{name: [] for name in columns}})
        for name in columns:
            group[name].append(row[name])
    return list(groups.values())


def select(table, rows):
    rule = FILTERS.get(table)
    if rule is None:
        return rows
    if "grouped" in rule:
        return grouped(rows, rule["grouped"])
    field = rule["field"]
    if "values" in rule:
        kept = [row for row in rows if row.get(field) in rule["values"]]
        need({row[field] for row in kept} == set(rule["values"]), "restored_filter_rows_missing: " + table)
    elif "prefix" in rule:
        kept = [row for row in rows if row[field].startswith(rule["prefix"])]
    else:
        kept = [row for row in rows if not row[field].startswith(rule["excluded_prefix"])]
    return kept


def pack_name(table):
    """The original table that a table of this module comes from."""
    return FILTERS.get(table, {}).get("source", table)


def decode(server_data):
    """Return {table: all original rows} and pack proofs from the pinned archive."""
    from idoly_local.master_build import _sqlcipher_driver
    from idoly_local.master_translation_build import read_master_rows
    from idoly_local.schema import Schema

    pin = json.loads(PIN.read_text(encoding="utf-8"))["source_blob"]
    with Path(server_data).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    need(Path(server_data).stat().st_size == pin["bytes"] and digest == pin["sha256"], "restored_source_differs")
    driver, _version = _sqlcipher_driver()
    tables, packs = {}, {}
    with ZipFile(server_data) as archive, tempfile.TemporaryDirectory() as temporary:
        def member(name):
            info = archive.getinfo(name)
            need(0 < info.file_size <= MAX_MEMBER, "restored_member_bound: " + name)
            return archive.read(info)

        base = "data/original-master/"
        work = Path(temporary)
        descriptor = member("data/protocol/idolypride-6.1.1.pb")
        need(sha(descriptor) == SCHEMA_SHA256, "restored_schema_differs")
        (work / "schema.pb").write_bytes(descriptor)
        schema = Schema.from_descriptor_set(work / "schema.pb")
        tag = json.loads(member(base + "master-tag.json"))
        need(tag["version"] == MASTER_VERSION
             and member("data/master-json/!version.txt").decode().strip() == MASTER_VERSION,
             "restored_master_version_differs")
        found = {pack["type"]: pack for pack in tag["masterTagPacks"]}
        need(len(found) == len(tag["masterTagPacks"]) and set(map(pack_name, TABLES)) <= set(found), "restored_pack_missing")
        for table in TABLES:
            pack = found[pack_name(table)]
            need(Path(pack["fileName"]).name == pack["fileName"], "restored_pack_name_invalid")
            raw = member(base + "assets/master/" + pack["fileName"])
            (work / pack["fileName"]).write_bytes(raw)
            tables[table] = read_master_rows(schema, driver, work, pack)
            packs[table] = {"file_name": pack["fileName"], "bytes": len(raw), "sha256": sha(raw)}
    return tables, packs, {"bytes": pin["bytes"], "sha256": pin["sha256"]}


def literal(value):
    lines = [value[index:index + WIDTH] for index in range(0, len(value), WIDTH)]
    return "(\n" + "".join("        " + repr(line) + "\n" for line in lines) + "    )"


def build(tables, packs, source):
    """Return the module bytes and provenance bytes; equal input gives equal output."""
    entries, proofs = [], {}
    for table in TABLES:
        kept = select(table, tables[table])
        raw = canonical(kept)
        need(kept and all(type(row) is dict for row in kept), "restored_rows_invalid: " + table)
        encoded = base64.b85encode(zlib.compress(raw, 9)).decode("ascii")
        entries.append(f"    {table!r}: ({len(kept)}, {len(raw)}, {sha(raw)!r}, {literal(encoded)}),\n")
        proofs[table] = {"pack": packs[table], "source_rows": len(tables[table]), "rows": len(kept),
                         "json_bytes": len(raw), "json_sha256": sha(raw)}
        if table in FILTERS:
            proofs[table]["filter"] = FILTERS[table]
    module = ("# Generated by tools/build_restored_masters.py from the pinned public archive. Do not edit.\n"
              "# table: (rows, JSON bytes, JSON SHA-256, base85 of zlib-compressed canonical JSON)\n"
              f"MASTER_VERSION = {MASTER_VERSION!r}\n"
              "TABLES = {\n" + "".join(entries) + "}\n").encode("ascii")
    need(len(module) <= MAX_MODULE, "restored_module_exceeds_platform_bound")
    provenance = {"schema": 1, "policy": POLICY, "master_version": MASTER_VERSION,
                  "schema_sha256": SCHEMA_SHA256, "source": source, "module": MODULE.relative_to(ROOT).as_posix(),
                  "tables": proofs}
    return module, json.dumps(provenance, indent=2, sort_keys=True).encode("ascii") + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-data", type=Path, required=True, help="pinned latest ServerData.zip")
    parser.add_argument("--check", action="store_true", help="compare with the committed files, write nothing")
    args = parser.parse_args()
    module, provenance = build(*decode(args.server_data))
    if args.check:
        need(PROVENANCE.read_bytes() == provenance, "restored_provenance_differs")
        need(MODULE.read_bytes() == module, "restored_module_differs")
    else:
        MODULE.write_bytes(module)
        PROVENANCE.write_bytes(provenance)
    print(json.dumps({"status": "PASS", "module_bytes": len(module), "tables": len(TABLES)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
