"""Quality, new options and recipes of owned photos."""
import os
from pathlib import Path
import random

import pytest

from feature_kit import UNKNOWN, assert_reply_covers_changes, masters, quiet, schema
from idoly_local import photo_retouch
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.photo_create import PhotoCreation
from idoly_local.photo_manage import ADVANCE_FILM, RECYCLE_FILM
from idoly_local.photo_retouch import PhotoRetouching
from idoly_local.photo_rules import ability_value
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode
from idoly_local.state import State
from photo_kit import photo_kit
from test_photo_create import mission
from test_photo_manage import INKS, RECIPE, tables as shop

ENHANCE, REROLL, RETOUCH, SALE = ("/api.Photo/" + name for name in ("Enhance", "Reroll", "Retouch", "SaleRecipe"))
RAINBOW = "item-photo_ink-basic-03"
SMALL = "photo-recipe-3-1-0001"  # Three stars, quality 70 to 95.
STARS5 = ("pab-vocal_add-5", "pab-visual_add-5")


def cost(identity, *resources):
    return {"id": identity, "resources": [{"resourceType": 1, "resourceIds": [item], "amount": amount, "subResourceIds": []}
                                          for item, amount in resources]}


def tables():
    rows = shop()
    rows["ManagerLevel"] = [row | {"maxPhotoEnhanceLevel": 60 if row["level"] < 10 else 200} for row in rows["ManagerLevel"]]
    rows["Condition"].append({"id": "cd-ten", "settings": [{"managerLevel": {"levelGte": 5, "levelLte": 0}}]})
    rows["FunctionLock"] += [{"type": kind, "unlockConditionId": "cd-ten"} for kind in (8, 9, 22)]
    rows["Character"] += [{"id": "char-ktn", "type": 1}]
    small = masters()["Card"]
    rows["Card"] = small + [{**small[0], "id": "card-ktn", "characterId": "char-ktn"}]
    rows["Item"] += [{"id": name, "type": kind, "value": 1, "salePrice": 0, "description": ""}
                     for name, kind in ((ADVANCE_FILM, 7), (RAINBOW, 15))]
    rows["Consumption"] = [cost("con-photo-recipe_retouch-6-3-basic", (INKS[0], 996), (INKS[1], 199), (RAINBOW, 2)),
                           cost("con-photo-recipe_retouch-3-1-basic", (INKS[0], 106)),
                           *(cost(f"con-photo-retouch-enhance-group-6-{level:03}", (ADVANCE_FILM, 40), (INKS[0], 120))
                             for level in range(15, 201, 5))]
    rows["Reward"].append({"id": "rd-photo-recipe_retouch-3-1-basic-sale", "resources": [
        {"resourceType": 1, "resourceId": INKS[0], "amount": 8}]})
    rows["Mission"] += [mission("ms-weekly-reroll", 2, 25), mission("ms-weekly-film", 2, 62, RECYCLE_FILM),
                        mission("ms-retouch-total", 3, 54), mission("ms-weekly-level", 2, 23)]
    return rows


def studio(snapshot):
    snapshot.user.managerLevel, snapshot.user.managerExp = 9, 8_000
    for item, amount in ((ADVANCE_FILM, 5_000), (RECYCLE_FILM, 9_000), (INKS[0], 5_000), (INKS[1], 500), (RAINBOW, 5)):
        snapshot.items.add(itemId=item, amount=amount)
    photo = snapshot.photos.add(photoId="photo-a", assetId="shot", imageType=2, name="Tester", rarity=5, level=50,
                                rerollable=True, focusCharacterId="char-ktn", locked=True, placeName="Stage")
    photo.MergeFromString(UNKNOWN)
    for identity in STARS5:
        photo.abilities.add(photoAbilityId=identity, grade=3, effectValue=1, isAvailable=True)
    snapshot.photos.add(photoId="photo-b", rarity=3, level=60, rerollable=True)
    snapshot.photos.add(photoId="photo-old", rarity=5, level=130, photoRecipeId=RECIPE)
    snapshot.photos.add(photoId="photo-base", rarity=5, level=40, rerollable=True, isDreamBase=True,
                        dreamMaterialPhotoRarity=5, dreamMaterialPhotoLevel=30, dreamMaterialPhotoRecipeId=RECIPE)
    snapshot.deckPositions.add(number=1, position=1, cardId="card-a-3", photoIds=["photo-old", "photo-a", "photo-b"])
    snapshot.deckPositions.add(number=2, position=1, cardId="card-b-3", photoIds=["photo-b"])
    snapshot.leagueDeckPositions.add(leagueSeasonId="season", position=1, cardId="card-c-3", photoIds=["photo-a"])
    snapshot.photoRecipes.add(photoRecipeId=RECIPE, amount=2)
    snapshot.photoRecipes.add(photoRecipeId=SMALL, amount=3)


def studio_kit(tmp_path, *, edit=None, **options):
    def fill(snapshot):
        studio(snapshot)
        if edit is not None:
            edit(snapshot)
    kit = photo_kit(tmp_path, **{"tables": tables(), **options}, edit=fill)
    seeded(kit)
    return kit


def seeded(kit, seed=5):
    kit.context.feature(PhotoCreation).rng = random.Random(seed)
    kit.context.feature(PhotoRetouching).rng = random.Random(seed)


@pytest.fixture
def kit(tmp_path, monkeypatch):
    quiet(monkeypatch, PhotoRetouching, PhotoCreation)
    return studio_kit(tmp_path)


def held(kit):
    return {row.itemId: row.amount for row in kit.snapshot().items}


def photo(kit, name="photo-a"):
    return next(row for row in kit.snapshot().photos if row.photoId == name)


def units(kit):
    snapshot = kit.snapshot()
    return [list(row.photoIds) for row in (*snapshot.deckPositions, *snapshot.leagueDeckPositions)]


def progress(kit):
    return {row.missionId: row.progress for row in kit.snapshot().missions if row.progress}


def values(kit, row):
    known = kit.context.catalog.ids("PhotoAbility")
    return [ability_value(known[ability.photoAbilityId], row.level, ability.grade) for ability in row.abilities]


# Quality.

def test_the_quality_rises_in_steps_and_costs_the_films_of_each(kit):
    before = kit.snapshot()
    reply = kit.rpc(ENHANCE, request_id="1", photoId="photo-a", level=60)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row, old = after.photos[0], before.photos[0]
    prices = {(price["rarity"], price["level"]): price["enhanceRequiredItem"]
              for price in kit.context.catalog.rows("PhotoRarityLevel")}
    assert held(kit)[ADVANCE_FILM] == 5_000 - prices[5, 55] - prices[5, 60] and prices[5, 55] > 0
    assert row.level == 60 and [ability.effectValue for ability in row.abilities] == values(kit, row)
    assert min(ability.effectValue for ability in row.abilities) > 1
    old.level = 60
    for ability, new in zip(old.abilities, row.abilities):
        ability.effectValue = new.effectValue
    assert old == row, "Nothing else changes, also no unknown field"
    assert progress(kit) == {"ms-weekly-level": 2} and units(kit) == units_before(before)


def units_before(snapshot):
    return [list(row.photoIds) for row in (*snapshot.deckPositions, *snapshot.leagueDeckPositions)]


@pytest.mark.parametrize("level, code", ((50, RpcCode.INVALID_ARGUMENT), (45, RpcCode.INVALID_ARGUMENT),
                                         (57, RpcCode.INVALID_ARGUMENT), (0, RpcCode.INVALID_ARGUMENT),
                                         (-5, RpcCode.INVALID_ARGUMENT), (65, RpcCode.FAILED_PRECONDITION)))
def test_a_quality_that_the_screen_cannot_ask_for_is_refused(kit, level, code):
    kit.refused(code, kit.rpc, ENHANCE, request_id="1", photoId="photo-a", level=level)


def test_the_manager_level_and_the_table_limit_the_quality(tmp_path):
    kit = studio_kit(tmp_path, edit=lambda snapshot: (setattr(snapshot.user, "managerLevel", 10),
                                                      setattr(snapshot.user, "managerExp", 9_000)))
    kit.rpc(ENHANCE, request_id="1", photoId="photo-a", level=200)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, ENHANCE, request_id="2", photoId="photo-a", level=205)
    assert photo(kit).level == 200


def test_films_that_are_missing_change_nothing(tmp_path):
    kit = studio_kit(tmp_path, edit=lambda snapshot: [setattr(row, "amount", 3) for row in snapshot.items])
    for path, request in ((ENHANCE, {"photoId": "photo-a", "level": 60}), (REROLL, {"photoId": "photo-a"}),
                          (RETOUCH, {"photoId": "photo-b", "photoRecipeId": RECIPE})):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, request_id="1", **request)


def test_the_steps_of_a_retouched_photo_contain_its_films(kit):
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerExp", 9_000) or setattr(tx.snapshot.user, "managerLevel", 10))
    kit.rpc(ENHANCE, request_id="1", photoId="photo-old", level=140)
    assert (held(kit)[ADVANCE_FILM], held(kit)[INKS[0]]) == (5_000 - 80, 5_000 - 240)


def test_the_material_of_a_training_base_costs_nothing_above_its_highest_quality(tmp_path, monkeypatch):
    def edit(snapshot):
        base = next(row for row in snapshot.photos if row.photoId == "photo-base")
        base.dreamMaterialPhotoLevel, base.dreamMaterialPhotoRecipeId = 195, ""
    kit = studio_kit(tmp_path, edit=edit)
    monkeypatch.setattr(photo_retouch, "enhance_base", lambda tx, base, level: setattr(base, "level", level))
    prices = {(price["rarity"], price["level"]): price["enhanceRequiredItem"]
              for price in kit.context.catalog.rows("PhotoRarityLevel")}
    kit.rpc(ENHANCE, request_id="1", photoId="photo-base", level=55)
    assert held(kit)[ADVANCE_FILM] == 5_000 - sum(prices[5, level] for level in (45, 50, 55, 200))


def test_a_training_base_pays_for_its_material_too_and_waits_for_image_training(kit, monkeypatch):
    kit.refused(RpcCode.UNIMPLEMENTED, kit.rpc, ENHANCE, request_id="1", photoId="photo-base", level=50)
    raised = []

    def enhance(tx, base, level):
        raised.append((base.photoId, base.level, level))
        base.level, base.dreamMaterialPhotoLevel = level, base.dreamMaterialPhotoLevel + level - base.level
    monkeypatch.setattr(photo_retouch, "enhance_base", enhance)
    kit.rpc(ENHANCE, request_id="1", photoId="photo-base", level=50)
    prices = {(price["rarity"], price["level"]): price["enhanceRequiredItem"]
              for price in kit.context.catalog.rows("PhotoRarityLevel")}
    assert raised == [("photo-base", 40, 50)] and photo(kit, "photo-base").level == 50
    assert held(kit)[ADVANCE_FILM] == 5_000 - prices[5, 45] - prices[5, 50] - 80, "The steps 35 and 40 of the material"
    assert held(kit)[INKS[0]] == 5_000 - 240


# New options.

def test_new_options_keep_everything_else_and_count_for_missions(kit):
    before = kit.snapshot()
    reply = kit.rpc(REROLL, request_id="1", photoId="photo-a")
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row, old = after.photos[0], before.photos[0]
    price = next(price["rerollRequiredItem"] for price in kit.context.catalog.rows("PhotoRarityLevel")
                 if (price["rarity"], price["level"]) == (5, 50))
    assert held(kit)[RECYCLE_FILM] == 9_000 - price
    sets = [entry["photoAbilityIds"] for entry in kit.context.catalog.rows("PhotoAbilitySet") if entry["photoRarity"] == 5]
    assert [ability.photoAbilityId for ability in row.abilities] in sets
    assert [ability.effectValue for ability in row.abilities] == values(kit, row)
    for field in ("abilities", "characterIds"):
        row.ClearField(field)
        old.ClearField(field)
    assert row == old, "Stars, quality, picture, name and protection stay"
    assert progress(kit) == {"ms-weekly-reroll": 1, "ms-weekly-film": 3}, "The second one ends at its threshold"


def test_fixed_options_cannot_be_drawn_again(kit):
    for name in ("photo-old", "photo-base"):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REROLL, request_id="1", photoId=name)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REROLL, request_id="1", photoId="of-nobody")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REROLL, request_id="1")


class Pick:
    """Chooses the set that a test names, and the first grade."""

    def __init__(self, wanted):
        self.wanted, self.seen = wanted, []

    def choice(self, rows):
        self.seen.append(rows)
        return next((row for row in rows if isinstance(row, dict) and row.get("id") == self.wanted), rows[0])


def test_an_idol_photo_leaves_the_cards_of_other_idols(kit):
    draw = kit.context.feature(PhotoRetouching).rng = Pick("pab-set-sk-phot-ktn-idol-00")
    kit.mutate(lambda tx: setattr(tx.snapshot.photos[0], "level", 60))
    kit.mutate(lambda tx: tx.snapshot.deckPositions.add(number=3, position=1, cardId="card-ktn", photoIds=["photo-a"]) and None)
    before = kit.snapshot()
    reply = kit.rpc(REROLL, request_id="1", photoId="photo-a")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    row = photo(kit)
    assert list(row.characterIds) == ["char-ktn"] and len(draw.seen[0]) == 1060 + 4
    skill, = (ability for ability in row.abilities if ability.missionId)
    assert not skill.isAvailable, "Its mission needs a higher manager level"
    assert units(kit) == [["photo-old", "photo-b"], ["photo-b"], ["photo-a"], []]
    # Other options make it a photo for everyone again.
    kit.context.feature(PhotoRetouching).rng = Pick("pab-set-5-0001")
    kit.rpc(REROLL, request_id="2", photoId="photo-a")
    assert not photo(kit).characterIds and units(kit)[2] == ["photo-a"]


def test_the_options_of_an_idol_begin_where_all_of_them_have_a_value(kit):
    draw = kit.context.feature(PhotoRetouching).rng = Pick("")
    kit.rpc(REROLL, request_id="1", photoId="photo-a")  # Five stars, quality 50.
    kit.mutate(lambda tx: setattr(tx.snapshot.photos[0], "level", 60))
    kit.rpc(REROLL, request_id="2", photoId="photo-a")
    kit.rpc(REROLL, request_id="3", photoId="photo-b")  # Three stars, and nobody is on it.
    early, late, common = ({row["id"] for row in rows if row["limited"]} for rows in draw.seen)
    assert late == {f"pab-set-sk-phot-ktn-idol-0{number}" for number in range(4)}
    assert early == {"pab-set-sk-phot-ktn-idol-03"} and not common
    assert [len(rows) for rows in draw.seen] == [1060 + 1, 1060 + 4, 12]


# Recipes.

def test_a_recipe_gives_its_stars_its_options_and_a_quality_of_its_range(kit):
    before = kit.snapshot()
    reply = kit.rpc(RETOUCH, request_id="1", photoId="photo-b", photoRecipeId=RECIPE)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row = photo(kit, "photo-b")
    assert (row.rarity, row.photoRecipeId, row.rerollable) == (5, RECIPE, False) and row.level in range(125, 146, 5)
    recipe = kit.context.catalog.photo_recipe(RECIPE)
    chosen = kit.context.catalog.ids("PhotoRecipeAbilitySet")[recipe["photoAbilitySetId"]]
    assert [ability.photoAbilityId for ability in row.abilities] == chosen["photoAbilityIds"]
    assert [ability.effectValue for ability in row.abilities] == values(kit, row)
    assert all(ability.isAvailable and not ability.missionId for ability in row.abilities)
    amounts = held(kit)
    assert (amounts[INKS[0]], amounts[INKS[1]], amounts[RAINBOW]) == (5_000 - 996, 500 - 199, 3)
    assert {entry.photoRecipeId: entry.amount for entry in after.photoRecipes} == {RECIPE: 1, SMALL: 3}
    assert after.totalCount.photoRetouchCount == 1 and progress(kit) == {"ms-retouch-total": 1}
    # One idol wears one retouched photo. The first card has one already, the second has none.
    assert units(kit) == [["photo-old", "photo-a"], ["photo-b"], ["photo-a"]]


def test_a_retouched_photo_takes_another_recipe_and_the_last_copy_goes(kit):
    kit.rpc(RETOUCH, request_id="1", photoId="photo-b", photoRecipeId=RECIPE)
    reply = kit.rpc(RETOUCH, request_id="2", photoId="photo-old", photoRecipeId=RECIPE)
    assert [row.photoRecipeId for row in reply.commonResponse.deletedData.photoRecipes] == [RECIPE]
    assert [row.photoRecipeId for row in kit.snapshot().photoRecipes] == [SMALL]
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RETOUCH, request_id="3", photoId="photo-b", photoRecipeId=RECIPE)
    kit.rpc(RETOUCH, request_id="4", photoId="photo-b", photoRecipeId=SMALL)
    row = photo(kit, "photo-b")
    assert (row.rarity, row.photoRecipeId, len(row.abilities)) == (3, SMALL, 4) and row.level in range(70, 96, 5)
    assert kit.snapshot().totalCount.photoRetouchCount == 3


def test_a_protected_photo_and_a_base_are_not_retouched(kit):
    for name in ("photo-a", "photo-base"):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, RETOUCH, request_id="1", photoId=name, photoRecipeId=RECIPE)
    for request in ({"photoId": "photo-b", "photoRecipeId": "photo-recipe-9"}, {"photoId": "photo-b"},
                    {"photoId": "of-nobody", "photoRecipeId": RECIPE}):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, RETOUCH, request_id="1", **request)


def test_recipes_are_sold_one_name_for_each_copy(kit):
    before = kit.snapshot()
    reply = kit.rpc(SALE, request_id="1", photoRecipeIds=[SMALL, RECIPE, SMALL, RECIPE])
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert {row.photoRecipeId: row.amount for row in kit.snapshot().photoRecipes} == {SMALL: 1}
    assert (held(kit)[INKS[0]], held(kit)[INKS[1]]) == (5_000 + 2 * 60 + 2 * 8, 500 + 24)
    for names in ([], [SMALL, SMALL], ["photo-recipe-9"]):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, SALE, request_id="2", photoRecipeIds=names)
    kit.mutate(lambda tx: setattr(tx.snapshot.photoRecipes[0], "amount", 60))
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, SALE, request_id="2", photoRecipeIds=[SMALL] * 51)
    kit.rpc(SALE, request_id="2", photoRecipeIds=[SMALL] * 50)


# What all four have in common.

@pytest.mark.parametrize("path, request_", (
    (ENHANCE, {"photoId": "photo-a", "level": 60}), (REROLL, {"photoId": "photo-a"}),
    (RETOUCH, {"photoId": "photo-b", "photoRecipeId": RECIPE}), (SALE, {"photoRecipeIds": [RECIPE]})),
    ids=("quality", "options", "recipe", "sale"))
def test_a_lost_reply_is_repeated_and_nothing_is_drawn_again(kit, path, request_):
    first = kit.rpc(path, request_id="1", **request_)
    state = kit.dump()
    kit.reopen()
    seeded(kit, 77)
    assert kit.rpc(path, request_id="1", **request_) == first and kit.dump() == state
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, **request_)
    other = {**request_, "photoRecipeIds": [SMALL]} if path == SALE else {**request_, "photoId": "photo-old"}
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, path, request_id="1", **other)


def test_each_function_opens_with_its_area(tmp_path):
    kit = studio_kit(tmp_path, edit=lambda snapshot: (setattr(snapshot.user, "managerLevel", 4),
                                                      setattr(snapshot.user, "managerExp", 3_000)))
    for path, request in ((ENHANCE, {"photoId": "photo-a", "level": 60}), (REROLL, {"photoId": "photo-a"}),
                          (RETOUCH, {"photoId": "photo-b", "photoRecipeId": RECIPE})):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, request_id="1", **request)
    assert kit.rpc(SALE, request_id="1", photoRecipeIds=[SMALL]).rewardResults, "Selling has no lock"


def test_old_masters_answer_only_what_they_know(tmp_path, monkeypatch):
    rows = tables()
    rows.pop("Consumption")
    kit = studio_kit(tmp_path / "a", tables={**rows, "Consumption": None})
    feature = kit.context.feature(PhotoRetouching)
    assert feature.emits == {"photo_level_up", "photo_reroll", "item_used"} and feature.announces == {14, 15}
    assert feature.handle(RETOUCH, b"", "1") is None and feature.handle(SALE, b"", "1") is None
    kit.rpc(REROLL, request_id="1", photoId="photo-a")
    older = studio_kit(tmp_path / "b")
    (older.master / "!version.txt").write_text("another")
    older.reopen()
    feature = older.context.feature(PhotoRetouching)
    assert not feature.emits and not feature.announces and feature.handle(REROLL, b"", "1") is None


def test_the_media_account_keeps_its_photos(tmp_path):
    kit = photo_kit(tmp_path, tables=tables(), edit=studio, media_mode=True)
    assert kit.context.feature(PhotoRetouching) is None


# The original masters.

def original(tmp_path, snapshot):
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original masters")
    state = State(tmp_path / "state.db")
    state.save_snapshot("player", snapshot.SerializeToString(), schema().fingerprint, starter_version=0)
    routes = FeatureRoutes(schema(), state, "player", Path(directory))
    numbers = iter(range(1, 10_000))

    def rpc(path, **fields):
        raw = routes.handle(path, schema().request_type(path)(**fields).SerializeToString(), str(next(numbers)))
        return schema().response_type(path).FromString(raw)
    return routes.context.catalog, rpc, lambda: schema().response_type("/api.User/Get").FromString(
        state.snapshot("player")[0])


def grown(snapshot, catalog_dir):
    catalog = MasterCatalog(Path(catalog_dir))
    level = catalog.rows("ManagerLevel", required=True)[-1]
    snapshot.user.managerLevel, snapshot.user.managerExp = level["level"], int(level["requiredExp"])
    for index in range(1, 17):
        area = f"area-main-{index:03}"
        row = next((row for row in snapshot.areas if row.areaId == area), None) or snapshot.areas.add(areaId=area)
        row.clearQuestCount = len(catalog.ids("Area")[area]["questIds"])
    for item in (ADVANCE_FILM, RECYCLE_FILM, *INKS, RAINBOW):
        row = next((row for row in snapshot.items if row.itemId == item), None) or snapshot.items.add(itemId=item)
        row.amount = 10_000_000


def test_captured_photos_go_through_everything_with_the_original_masters(tmp_path):
    """An imported official account: also photos whose picture stayed on the official server."""
    folder, directory = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR"), os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder or not directory:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR and IDOLY_TEST_MASTER_DIR to check official photos")
    snapshots = [schema().response_type("/api.User/Get").FromString(source.read_bytes())
                 for source in sorted(Path(folder).iterdir())]
    snapshot = max(snapshots, key=lambda row: len(row.photos))
    grown(snapshot, directory)
    snapshot.photoRecipes.add(photoRecipeId=RECIPE, amount=20)
    catalog, rpc, current = original(tmp_path, snapshot)
    known = catalog.ids("PhotoAbility")

    def right(row):
        return all(ability.effectValue == ability_value(known[ability.photoAbilityId], row.level, ability.grade)
                   for ability in row.abilities)
    assert len(snapshot.photos) >= 10
    for row in snapshot.photos:
        name = row.photoId
        rpc(ENHANCE, photoId=name, level=row.level + 10)
        if row.rerollable:
            rpc(REROLL, photoId=name)
        assert right(photo_of(current(), name))
        if not row.locked:
            rpc(RETOUCH, photoId=name, photoRecipeId=RECIPE)
            rpc(ENHANCE, photoId=name, level=175)
            assert right(photo_of(current(), name)) and photo_of(current(), name).photoRecipeId == RECIPE
    unlocked = [row.photoId for row in snapshot.photos if not row.locked]
    reply = rpc("/api.Photo/Delete", photoIds=unlocked)
    assert {row.resourceId for row in reply.rewardResults} == {RECYCLE_FILM, *INKS}
    assert not {identity for unit in current().deckPositions for identity in unit.photoIds} & set(unlocked)


def photo_of(snapshot, identity):
    return next(row for row in snapshot.photos if row.photoId == identity)


def test_every_original_recipe_can_be_used_and_sold(tmp_path):
    """All 10,248 recipes name options, costs and rewards that exist, for each quality they allow."""
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original masters")
    catalog = MasterCatalog(Path(directory))
    catalog.photo_recipe("")
    sets, abilities = catalog.ids("PhotoRecipeAbilitySet"), catalog.ids("PhotoAbility")
    levels = {identity: {row["level"] for row in master["photoAbilityLevels"]} for identity, master in abilities.items()}
    costs, rewards = catalog.ids("Consumption"), catalog.rewards()
    steps = {(row["groupId"], row["photoLevel"]): row["consumptionId"] for row in catalog.rows("PhotoRetouchEnhance")}
    seen = set()
    for identity in catalog._recipes:
        recipe = catalog.photo_recipe(identity)
        needed = set(range(recipe["minPhotoLevel"], recipe["maxPhotoLevel"] + 1, 5))
        assert all(needed <= levels[name] for name in sets[recipe["photoAbilitySetId"]]["photoAbilityIds"])
        assert recipe["characterIds"] == []
        seen.add((recipe["retouchConsumptionId"], recipe["saleRewardId"], recipe["photoRetouchEnhanceGroupId"]))
    assert len(catalog._recipes) == 10_248
    for consumption, reward, group in seen:
        assert consumption in costs and rewards[reward] and all((group, level) in steps for level in range(15, 201, 5))
    assert all(identity in costs for identity in steps.values())


def test_the_weekly_missions_about_photos_are_offered(kit):
    listed = {row.missionId for row in kit.rpc("/api.Mission/List").userMissions}
    assert {"ms-weekly-reroll", "ms-weekly-film", "ms-weekly-level", "ms-retouch-total"} <= listed
