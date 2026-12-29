# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mods that come as outfits and hairs of their own, beside the originals.

Such a mod holds its files under new names: the name of the original with a mark. The list of
files gets a row for each (mods.py), and the tables that the game reads get a Costume or Hair
row, together with the guests of the viewing account (guest_performers.py). This module makes
those rows. The account never stores one, as with the guests, so an older app can open it.
"""
from __future__ import annotations

from typing import NamedTuple

from .mods import ModStore, original_name

MARK = "-guest-"  # guest_performers keeps every identity with this mark out of the stored account.


class Added(NamedTuple):
    """New rows, and the hairs that go with a new outfit because they go with its original."""
    costumes: list
    hairs: list
    fitting: dict  # hair: (outfits to add to those it goes with, and to those it does not)


NOTHING = Added([], [], {})


def _wanted(root, platform):
    """The newest enabled mod of each new outfit and hair: (kind, asset, original, name, files)."""
    found = {}
    for row in ModStore(root).rows():
        names = {item["name"] for item in row["objects"]}
        for name in names:
            kind = name.rsplit("_", 1)[-1]
            original = original_name(name)
            if row["enabled"] and row["platform"] == platform and original and name.startswith("mdl_chr_") and kind in ("body", "hair"):
                asset, base = (text.removeprefix("mdl_chr_").rsplit("_", 1)[0] for text in (name, original))
                found[kind, asset] = kind, asset, base, row["name"], names
    return found.values()


def _pictured(asset, names):
    """Whether the mod has all files that the game looks for under the name of the small figure."""
    return {f"img_cos_thumb_{asset}", *(f"spi_sd_chr_cos_{asset}{end}" for end in ("", ".atlas", ".skl"))} <= names


def _own(rows, field, base, prefix):
    """The row of the original. Some characters without a model borrow the file of another; the owner is meant."""
    fits = [row for row in rows if row[field] == base]
    owner = "char-" + base.split("-", 1)[0]
    return min(fits, key=lambda row: (row["id"] != prefix + base, row["characterId"] != owner, row["order"], row["id"]), default=None)


def added_rows(root, platform, costumes, hairs) -> Added:
    """Rows in the form of the public master JSON, each a copy of the original's with the name of the mod."""
    result = Added([], [], {})
    for kind, asset, base, title, names in _wanted(root, platform):
        row = _own(costumes, "bodyAssetId", base, "cos-") if kind == "body" else _own(hairs, "hairAssetId", base, "hair-")
        if row is None:
            continue
        identity = ("cos-" if kind == "body" else "hair-") + row["characterId"].removeprefix("char-") + MARK + asset
        if kind == "hair":  # It goes with every outfit of the idol, the new ones too.
            result.hairs.append({**row, "id": identity, "hairAssetId": asset, "name": title, "wearableCostumeIds": [], "notWearableCostumeIds": []})
            continue
        result.costumes.append({**row, "id": identity, "bodyAssetId": asset, "name": title,
                                "sdAssetId": asset if _pictured(asset, names) else row["sdAssetId"]})
        for hair in hairs:
            for at, field in enumerate(("wearableCostumeIds", "notWearableCostumeIds")):
                if row["id"] in hair[field]:
                    result.fitting.setdefault(hair["id"], ([], []))[at].append(identity)
    return result


def fitted(hairs, fitting):
    """The hairs with the new outfits among those that they go with or do not go with."""
    return [row if row["id"] not in fitting else {**row, **{field: [*row[field], *more] for field, more in zip(
        ("wearableCostumeIds", "notWearableCostumeIds"), fitting[row["id"]])}} for row in hairs]


def fit_rows(database, table, message, fitting):
    """The same in the pack that the game reads."""
    for identity, lists in fitting.items():
        (raw,), = database.execute(f'SELECT "data" FROM "{table}" WHERE "Id" = ?', (identity,)).fetchall()
        row = message.FromString(raw)
        row.wearableCostumeIds.extend(lists[0])
        row.notWearableCostumeIds.extend(lists[1])
        database.execute(f'UPDATE "{table}" SET "data" = ? WHERE "Id" = ?', (row.SerializeToString(deterministic=True), identity))
