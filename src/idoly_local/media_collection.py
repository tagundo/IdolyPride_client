"""Titles and memorial photos of the all-unlocked account.

Every profile title of the master and every fixed photo of ``PhotoAllInOne`` joins the
separate media account. This is a local unlock, not an official grant. Rows are only added:
a photo keeps the name, lock and unknown fields that the user gave it. The photo images are
game resources, so nothing here creates, uploads or replaces a picture.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from google.protobuf import message_factory

from .appearance import _owned
from .restored_masters import MasterCatalog
from .rpc import RpcCode, RpcFailure

_USER = "/api.User/Get"
_ASSET_IMAGE = 1  # PhotoImageType.Asset: the client loads the picture from its resources.


def _fail(reason):
    raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Invalid media collection: " + reason)


@dataclass(frozen=True)
class MediaCollection:
    """Validated rows for one schema; ``photo_extensions`` is the original maximum."""

    emblem_ids: tuple[str, ...]
    photo_ids: tuple[str, ...]
    photo_extensions: int
    _photos: tuple[bytes, ...] = field(repr=False)


def _photo(photo_type, row):
    """Copy one PhotoAllInOne row. Its identity is also the stable photo identity."""
    try:
        photo = photo_type(photoId=row["id"], assetId=row["assetId"], imageType=_ASSET_IMAGE,
                           characterIds=row["characterIds"], name=row["name"], rarity=row["rarity"],
                           placeName=row["placeName"], eventName=row["eventName"], level=row["level"],
                           shootingTime=int(row["shootingTime"]), focusCharacterId=row["focusCharacterId"])
        for ability in row["abilities"]:
            # An ability behind a mission stays closed: no mission was cleared here.
            photo.abilities.add(photoAbilityId=ability["photoAbilityId"], effectValue=ability["effectValue"],
                                missionId=ability["missionId"], grade=ability["grade"],
                                isAvailable=not ability["missionId"])
    except (KeyError, TypeError, ValueError):
        _fail("malformed memorial photo")
    if not photo.photoId or not photo.assetId:
        _fail("memorial photo without identity or image")
    return photo


def prepare_media_collection(schema, master_dir) -> MediaCollection:
    """Read both tables before any account is opened. An older payload lacks the photo table."""
    catalog = MasterCatalog(master_dir)
    emblems = catalog.ids("Emblem", required=True) if catalog.available("Emblem") else {}
    photos, extensions = {}, 0
    if catalog.available("PhotoAllInOne"):
        photos = catalog.ids("PhotoAllInOne", required=True)
        extensions = catalog.setting().get("photoLimitExtendLimit")
        if type(extensions) is not int or extensions <= 0:
            _fail("photo limit")
    descriptor = schema.response_type(_USER).DESCRIPTOR.fields_by_name["photos"].message_type
    photo_type = message_factory.GetMessageClass(descriptor)
    return MediaCollection(tuple(emblems), tuple(photos), extensions,
                           tuple(_photo(photo_type, row).SerializeToString() for row in photos.values()))


def apply_media_collection(snapshot, plan: MediaCollection, *, obtained_time: int) -> bool:
    """Add missing titles and photos; return False when the account already has them all."""
    owned_emblems = _owned(snapshot.emblems, "emblemId")
    owned_photos = _owned(snapshot.photos, "photoId")
    changed = False
    for identity in plan.emblem_ids:
        if identity not in owned_emblems:
            snapshot.emblems.add(emblemId=identity)
            changed = True
    for identity, payload in zip(plan.photo_ids, plan._photos):
        if identity not in owned_photos:
            photo = snapshot.photos.add()
            photo.ParseFromString(payload)
            # Without a fixed date the official server stores the time of the grant.
            photo.shootingTime = photo.shootingTime or obtained_time
            changed = True
    # The original limit starts at 600 and grows to 1,600, so these photos take no room away.
    if snapshot.user.photoLimitExtendedCount < plan.photo_extensions:
        snapshot.user.photoLimitExtendedCount = plan.photo_extensions
        changed = True
    return changed
