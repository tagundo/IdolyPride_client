"""Derived fields of idols, which lives, jobs, rewards and the VENUS office all keep right.

A UserCharacter row stores fans, job EXP and bond points. The audience, the job
level and the bond bonus follow from them; the client reads the stored values
of the first two and computes the third by itself (0x5047830), while lives on
this server read the stored rows. All 34 idols of two official accounts agree
with the audience and the job level.
"""
from __future__ import annotations

from collections import Counter

from .rpc import RpcCode, RpcFailure

ORDINARY = 1  # CharacterType of the 20 idols who work, earn bond points and count for every average.
PARAMETERS = range(1, 7)  # ParameterType, dance to technique.
_FANS = ("light", "middle", "heavy")


def audience_candidates(setting: dict, row) -> int:
    """How many people an idol brings to a live (0x46b0dd0). Write it after every change of the fans."""
    candidates = sum(getattr(row, name + "FanAmount") * int(setting["live" + name.capitalize() + "FanAmountWeightPermil"])
                     // 1000 for name in _FANS)
    return max(candidates, int(setting["liveMinimumGuaranteedAudienceAmount"]))


def job_level(catalog, experience: int) -> dict:
    """The CharacterActivityLevel row that a total job EXP reaches, with its ``level`` and ``maxStamina``."""
    rows = [row for row in catalog.rows("CharacterActivityLevel", required=True) if int(row["requiredExp"]) <= experience]
    if not rows:
        raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local idol: the job levels are missing")
    return max(rows, key=lambda row: row["level"])


def bond_level(catalog, points: int) -> int:
    """The bond level that these points reach. Level 1 needs none."""
    return max((row["levelKey"] for row in catalog.rows("CompanyEnjoyCharacterLevel", required=True)
                if int(row["requiredPoint"]) <= points), default=0)


def ordinary(catalog, characters) -> list:
    """The owned idols that count for an average: no memories and no collaboration idols."""
    masters = catalog.ids("Character", required=True)
    return [row for row in characters if masters.get(row.characterId, {}).get("type") == ORDINARY]


def average(rows, name: str) -> int:
    """The average of one field, rounded down as in the captured account."""
    return sum(getattr(row, name) for row in rows) // len(rows) if rows else 0


def refresh_bond_bonus(tx) -> None:
    """Write the six bonus rows of every owned idol, from the bond points of the ordinary ones.

    Memories and collaboration idols use the average of the ordinary idols (0x466f72c),
    so points of one idol, or a new idol, can change all of them.
    """
    catalog, characters = tx.context.catalog, tx.snapshot.characters
    levels = [(int(row["requiredPoint"]), row["bonusParameterType"], row["bonusParameterUpPermil"])
              for row in catalog.rows("CompanyEnjoyCharacterLevel", required=True)]
    counted = ordinary(catalog, characters)
    shared, own = average(counted, "companyEnjoyPoint"), {row.characterId for row in counted}
    for row in characters:
        points, bonus = row.companyEnjoyPoint if row.characterId in own else shared, Counter()
        for required, parameter, permil in levels:
            if required <= points:
                bonus[parameter] += permil
        wanted = [(parameter, bonus[parameter]) for parameter in PARAMETERS]
        if [(info.bonusParameterType, info.bonusParameterUpPermil) for info in row.companyBonusParameterInfos] != wanted:
            del row.companyBonusParameterInfos[:]
            for parameter, permil in wanted:
                row.companyBonusParameterInfos.add(bonusParameterType=parameter, bonusParameterUpPermil=permil)
            tx.touch(row)
