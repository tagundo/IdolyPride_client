"""Selling photos and the size of the album.

A sale pays the recycle film of the masters, and for a retouched photo also the
ink of its last recipe. It takes the photos off every unit, and then removes
their picture files, unless another photo or a restore point still needs them
(photo_store.py). The prices, limits and rules are the original ones; the game
checks them too (0x594d950, 0x594bdc4). See docs/photo-saving.md.
"""
from __future__ import annotations

from collections import Counter

from . import grants
from .feature_context import Feature
from .grants import Resource, write_results
from .photo_create import refuse
from .photo_rules import detach, is_name_card
from .photo_store import USER_IMAGE
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text

_DELETE, _EXTEND = "/api.Photo/Delete", "/api.Photo/ExtendLimit"
RECYCLE_FILM, ADVANCE_FILM = "item-photo_reroll", "item-photo_enhance"
_TABLES = ("Setting", "Item", "PhotoRarityLevel")

_BASE = Text("イメージトレーニングのステージを生成済みのフォトは売却できません。選択から外してください。",
             "이미지 트레이닝 스테이지를 생성한 포토는 판매할 수 없습니다. 선택에서 빼 주세요.",
             "A photo with an image training stage cannot be sold. Take it out of the selection.")
NO_STONES = Text("無償ダイヤが足りません。このサーバーでは有償ダイヤを使用しません。",
                 "무료 다이아가 부족합니다. 이 서버는 유료 다이아를 쓰지 않습니다.",
                 "Not enough free diamonds. This server never spends paid ones.")


def fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local photo: " + reason)


def setting(catalog, name: str) -> int:
    value = catalog.setting().get(name)
    return value if type(value) is int else fail("the masters lack " + name)


def film_prices(catalog) -> dict[tuple[int, int], dict]:
    """What a photo of each rarity and quality is worth, and what new options and the step to it cost, in films."""
    return {(row["rarity"], row["level"]): row for row in catalog.rows("PhotoRarityLevel", required=True)}


class PhotoManagement(Feature):
    """Photo.Delete of both accounts, and Photo.ExtendLimit of the ordinary one."""

    media = True

    def handle(self, path, plain, request_id):
        if path not in (_DELETE, _EXTEND) or not self.context.catalog.available(*_TABLES):
            return None
        if path == _EXTEND:  # The media account starts with the largest album.
            return None if self.context.media_mode else self.context.mutate(
                path, plain, self._extend, request_id=request_id, receipt=True)
        pictures = self.context.runtime.photo_pictures
        if pictures is None:
            return self.context.mutate(path, plain, self._sell, request_id=request_id, receipt=True)
        with pictures.lock:
            try:
                return self.context.mutate(path, plain, lambda tx: pictures.selling(self._sell(tx)),
                                           request_id=request_id, receipt=True)
            finally:  # A repeated request makes up for a first one that ended before this.
                pictures.drop_sold()

    def _sell(self, tx) -> set[str]:
        """Pay for the photos and take them out of the account; returns their pictures."""
        identities, catalog = set(tx.request.photoIds), self.context.catalog
        if not 0 < len(tx.request.photoIds) <= setting(catalog, "photoDeleteAmountLimit"):
            fail("one to 300 photos can be sold at once", RpcCode.INVALID_ARGUMENT)
        photos = [photo for photo in tx.snapshot.photos if photo.photoId in identities]
        if len(photos) != len(tx.request.photoIds):
            fail("every photo to sell must be in the album, and named once", RpcCode.INVALID_ARGUMENT)
        if any(photo.locked or is_name_card(tx.snapshot, photo) for photo in photos):
            fail("a protected photo and the one of the name card cannot be sold")
        if any(photo.isDreamBase for photo in photos):  # The game lets the player choose one.
            refuse(self.context, _BASE, "a photo with an image training stage cannot be sold")
        prices, films, rewards = film_prices(catalog), 0, []
        for (rarity, level), count in Counter((photo.rarity, photo.level) for photo in photos).items():
            price = prices.get((rarity, level)) or fail("this quality has no price")
            films += price["deleteRewardItem"] * count
        for recipe, count in Counter(photo.photoRecipeId for photo in photos if photo.photoRecipeId).items():
            rewards += recipe_value(self.context, recipe, count)
        rewards = [Resource(grants.ITEM, RECYCLE_FILM, films), *rewards]
        write_results(self.context.grants.grant(tx, rewards), tx.response.rewardResults)
        images = {photo.assetId for photo in photos if photo.imageType == USER_IMAGE and photo.assetId}
        detach(tx, identities)
        for photo in photos:
            tx.delete("photos", photo)
        return images

    def _extend(self, tx):
        catalog, user = self.context.catalog, tx.snapshot.user
        if user.photoLimitExtendedCount >= setting(catalog, "photoLimitExtendLimit"):
            fail("the album has its largest size")
        cost = [Resource(grants.STONE, "", setting(catalog, "photoLimitExtendStone"))]
        if self.context.grants.missing(tx, cost):  # The game counts paid stones as well (0x47c47c8).
            refuse(self.context, NO_STONES, "not enough free stones")
        self.context.grants.consume(tx, cost)
        user.photoLimitExtendedCount += 1
        tx.touch(user)


def recipe_value(context, identity: str, count: int) -> list[Resource]:
    """The ink that ``count`` photo recipes of one kind bring, sold alone or with the photo that used them."""
    recipe = context.catalog.photo_recipe(identity)
    if recipe is None:
        fail("unknown photo recipe", RpcCode.INVALID_ARGUMENT)
    return [Resource(row.kind, row.id, row.amount * count)
            for row in context.grants.resources(recipe["saleRewardId"])]
