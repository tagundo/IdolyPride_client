"""What several photo features need to know about one photo: where it is used, and what an ability is worth.

Shooting, enhancing, rerolling, retouching and the daily report all give a photo
its values with ``ability_value``. Whoever takes a photo away from the album
calls ``detach`` in the same transaction.
"""
from __future__ import annotations

from .rpc import RpcCode, RpcFailure

QUALITY_STEP = 5
_UNITS = ("deckPositions", "leagueDeckPositions")


def ability_value(master: dict, level: int, grade: int) -> int:
    """``effectValue`` of a PhotoAbility at a photo quality and an option grade.

    It equals all 54 values of the captured album and report.
    """
    value = next((row["value"] for row in master["photoAbilityLevels"] if row["level"] == level), None)
    bonus = next((row for row in master["photoAbilityGrades"] if row["grade"] == grade), None)
    if value is None or bonus is None:
        raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local photo: an ability has no value for this quality")
    return int(value) * bonus["bonusPermil"] // 1000 + bonus["bonusValue"]


def worn(snapshot) -> set[str]:
    """The photos that any unit wears, the units of the VENUS League included."""
    return {identity for name in _UNITS for row in getattr(snapshot, name) for identity in row.photoIds}


def is_name_card(snapshot, photo) -> bool:
    """The game never offers this photo for sale or as a material (0x59458a0)."""
    return bool(photo.photoId) and snapshot.profile.favoritePhotoId == photo.photoId


def detach(tx, photo_ids) -> None:
    """Take these photos off every unit. The units stay as they are otherwise."""
    gone = set(photo_ids)
    for name in _UNITS:
        for row in getattr(tx.snapshot, name):
            kept = [identity for identity in row.photoIds if identity not in gone]
            if len(kept) != len(row.photoIds):
                del row.photoIds[:]
                row.photoIds.extend(kept)
                tx.touch(row)
