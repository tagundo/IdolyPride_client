"""Quality, new options and recipes of owned photos.

All costs, limits and qualities come from the masters, as the game shows them
before the player confirms. What the official server drew is unknown, so the two
draws are local rules. A photo that fits a unit no longer is taken off that unit.
See docs/photo-saving.md.
"""
from __future__ import annotations

from collections import Counter
import random

from . import grants
from .card_growth import function_open
from .dream_training import enhance_base
from .feature_context import Feature
from .grants import Resource, merged, write_results
from .photo_create import PhotoCreation
from .photo_manage import ADVANCE_FILM, RECYCLE_FILM, fail, film_prices, recipe_value, setting
from .photo_rules import QUALITY_STEP, ability_value
from .rpc import RpcCode

# --- Local rules: the odds of the official server are in no source. ---
# New options: every set that all photos of the rarity can have is equally likely, and besides those the sets that only
# the idol of the photo can wear, as soon as every option in them has a value for the quality (★5, most from 60 on).
# A recipe states a range of quality: each step of 5 in it is equally likely.
# Every grade of an option is equally likely, as for a new photo (photo_create.py).

_ENHANCE, _REROLL, _RETOUCH, _SALE = ("/api.Photo/" + name for name in ("Enhance", "Reroll", "Retouch", "SaleRecipe"))
_REROLL_LOCK, _ENHANCE_LOCK, _RETOUCH_LOCK = 8, 9, 22  # FunctionLock: main areas 10, 15 and 16.
_REROLL_TUTORIAL, _ENHANCE_TUTORIAL = 15, 14
_UNITS = ("deckPositions", "leagueDeckPositions")
_TABLES = ("Setting", "Item", "Condition", "FunctionLock", "ManagerLevel", "PhotoRarityLevel", "PhotoAbility",
           "PhotoAbilitySet")
_RECIPE_TABLES = ("PhotoRecipe", "PhotoRecipeAbilitySet", "PhotoRetouchEnhance", "Consumption", "Reward")


class PhotoRetouching(Feature):
    """Photo.Enhance, Reroll, Retouch and SaleRecipe of the ordinary account."""

    rng = random.SystemRandom()

    def __init__(self, context):
        super().__init__(context)
        self._complete = context.catalog.available(*_TABLES)
        self._recipes = self._complete and context.catalog.available(*_RECIPE_TABLES)

    @property
    def emits(self):
        return (frozenset({"photo_level_up", "photo_reroll", "item_used"} if self._complete else ())
                | frozenset({"photo_retouch"} if self._recipes else ()))

    @property
    def announces(self):
        """The photo screens start these two by themselves and need only Tutorial.Progress (0x5941564, 0x59614b8)."""
        return frozenset({_ENHANCE_TUTORIAL, _REROLL_TUTORIAL} if self._complete else ())

    def handle(self, path, plain, request_id):
        actions = {_ENHANCE: self._enhance, _REROLL: self._reroll, _RETOUCH: self._retouch, _SALE: self._sale}
        if path not in actions or not (self._recipes if path in (_RETOUCH, _SALE) else self._complete):
            return None
        return self.context.mutate(path, plain, actions[path], request_id=request_id, receipt=True)

    def _photo(self, tx, lock):
        if not function_open(tx, lock):
            fail("this function is not open yet")
        photo = next((row for row in tx.snapshot.photos if row.photoId == tx.request.photoId), None)
        if photo is None or not photo.photoId:
            fail("this photo is not in the album", RpcCode.INVALID_ARGUMENT)
        return photo

    # Quality.

    def _enhance(self, tx):
        photo, target, catalog = self._photo(tx, _ENHANCE_LOCK), tx.request.level, self.context.catalog
        steps = range(photo.level + QUALITY_STEP, target + 1, QUALITY_STEP)
        if not steps or steps[-1] != target:
            fail("the quality rises in steps of five", RpcCode.INVALID_ARGUMENT)
        best = next((row["maxPhotoEnhanceLevel"] for row in catalog.rows("ManagerLevel", required=True)
                     if row["level"] == tx.snapshot.user.managerLevel), 0)
        if target > best:
            fail("the manager level does not allow this quality yet")
        cost = self._steps(photo.photoRecipeId, photo.rarity, steps)
        if photo.isDreamBase:
            # Its material rises by the same steps and is paid as well (0x593fe88), but no step beyond the highest
            # quality has a price (0x4fe0480).
            stars, level = photo.dreamMaterialPhotoRarity, photo.dreamMaterialPhotoLevel
            highest = max((level for rarity, level in film_prices(catalog) if rarity == stars), default=0)
            cost += self._steps(photo.dreamMaterialPhotoRecipeId, stars, range(
                level + QUALITY_STEP, min(level + target - photo.level, highest) + 1, QUALITY_STEP))
        self.context.grants.consume(tx, merged(cost))
        if photo.isDreamBase:
            enhance_base(tx, photo, target)
        else:
            masters = catalog.ids("PhotoAbility", required=True)
            for ability in photo.abilities:
                if ability.photoAbilityId not in masters:
                    fail("unknown photo option")
                ability.effectValue = ability_value(masters[ability.photoAbilityId], target, ability.grade)
            photo.level = target
        tx.touch(photo)
        tx.emit("photo_level_up", count=len(steps))

    def _steps(self, recipe, rarity, levels) -> list[Resource]:
        """The cost of all these levels. That of a retouched photo already contains its films (0x5940230)."""
        catalog = self.context.catalog
        if recipe:
            master = catalog.photo_recipe(recipe) if self._recipes else None
            group = master["photoRetouchEnhanceGroupId"] if master is not None else None
            prices = {row["photoLevel"]: row["consumptionId"] for row in catalog.rows("PhotoRetouchEnhance")
                      if row["groupId"] == group}
            if not set(levels) <= prices.keys():
                fail("this quality has no price")
            return [row for level in levels for row in self.context.grants.cost(prices[level])]
        prices = film_prices(catalog)
        if any((rarity, level) not in prices for level in levels):
            fail("this quality has no price")
        films = sum(prices[rarity, level]["enhanceRequiredItem"] for level in levels)
        return [Resource(grants.ITEM, ADVANCE_FILM, films)] if films else []

    # New options.

    def _reroll(self, tx):
        photo = self._photo(tx, _REROLL_LOCK)
        if not photo.rerollable or photo.isDreamBase:
            fail("the options of this photo are fixed")
        price = film_prices(self.context.catalog).get((photo.rarity, photo.level))
        if price is None:
            fail("this quality has no price")
        photos = self.context.feature(PhotoCreation)
        values = self.context.catalog.ids("PhotoAbility", required=True)
        own = [row for row in photos.idol_sets(photo.rarity, photo.focusCharacterId)
               if all(any(value["level"] == photo.level for value in values[identity]["photoAbilityLevels"])
                      for identity in row["photoAbilityIds"])]
        chosen = self.rng.choice(photos.common_sets(photo.rarity) + own)
        films = price["rerollRequiredItem"]
        self.context.grants.consume(tx, [Resource(grants.ITEM, RECYCLE_FILM, films)])
        self._replace(tx, photo, chosen, [photo.focusCharacterId] if chosen["limited"] else [])
        tx.emit("photo_reroll", count=1)
        tx.emit("item_used", item_id=RECYCLE_FILM, count=films)

    def _replace(self, tx, photo, chosen, idols):
        """Give the photo the options of this set, at its quality, for these idols alone or for everyone."""
        photos = self.context.feature(PhotoCreation)
        drawn = photos.abilities(tx.snapshot, tx.now_ms, chosen, photo.level)
        del photo.abilities[:], photo.characterIds[:]
        for ability in drawn:
            photo.abilities.add(**ability)
        photo.characterIds.extend(idols)
        tx.touch(photo)
        self._refit(tx, photo)

    @staticmethod
    def _refit(tx, photo):
        """Take the photo off cards that cannot wear it: of another idol, or with another retouched photo."""
        owners = {row["id"]: row["characterId"] for row in tx.context.catalog.rows("Card", required=True)} \
            if photo.characterIds else {}
        retouched = {row.photoId for row in tx.snapshot.photos if row.photoRecipeId and row.photoId != photo.photoId}
        for name in _UNITS:
            for row in getattr(tx.snapshot, name):
                if photo.photoId in row.photoIds and (
                        photo.characterIds and owners.get(row.cardId) not in photo.characterIds
                        or photo.photoRecipeId and not retouched.isdisjoint(row.photoIds)):
                    row.photoIds.remove(photo.photoId)
                    tx.touch(row)

    # Recipes.

    def _retouch(self, tx):
        photo, catalog = self._photo(tx, _RETOUCH_LOCK), self.context.catalog
        if photo.locked or photo.isDreamBase:
            fail("a protected photo and one with a training stage cannot be retouched")
        recipe, owned = self._recipe(tx, tx.request.photoRecipeId)
        sets = {**catalog.ids("PhotoAbilitySet", required=True), **catalog.ids("PhotoRecipeAbilitySet", required=True)}
        chosen = sets.get(recipe["photoAbilitySetId"])
        levels = range(recipe["minPhotoLevel"], recipe["maxPhotoLevel"] + 1, QUALITY_STEP)
        if chosen is None or not levels:
            fail("this photo recipe is incomplete")
        self.context.grants.consume(tx, self.context.grants.cost(recipe["retouchConsumptionId"]))
        self._use(tx, owned, 1)
        photo.rarity, photo.level = chosen["photoRarity"], self.rng.choice(levels)
        photo.photoRecipeId, photo.rerollable = recipe["id"], False  # The game relies on the second one (0x59388c4).
        self._replace(tx, photo, chosen, recipe["characterIds"])
        tx.snapshot.totalCount.photoRetouchCount += 1
        tx.touch(tx.snapshot.totalCount)
        tx.emit("photo_retouch", count=1)

    def _sale(self, tx):
        """The game names a recipe once for each copy that is sold."""
        sold = Counter(tx.request.photoRecipeIds)
        if not 0 < sold.total() <= setting(self.context.catalog, "photoRecipeSaleAmountLimit"):
            fail("one to 50 recipes can be sold at once", RpcCode.INVALID_ARGUMENT)
        rewards = []
        for identity, count in sold.items():
            _recipe, owned = self._recipe(tx, identity, count)
            self._use(tx, owned, count)
            rewards += recipe_value(self.context, identity, count)
        write_results(self.context.grants.grant(tx, rewards), tx.response.rewardResults)

    def _recipe(self, tx, identity, count=1):
        recipe = self.context.catalog.photo_recipe(identity)
        owned = next((row for row in tx.snapshot.photoRecipes if row.photoRecipeId == identity), None)
        if recipe is None or owned is None or owned.amount < count:
            fail("this photo recipe is not owned", RpcCode.INVALID_ARGUMENT)
        return recipe, owned

    @staticmethod
    def _use(tx, owned, count):
        owned.amount -= count
        if owned.amount:
            tx.touch(owned)
        else:
            tx.delete("photoRecipes", owned)
