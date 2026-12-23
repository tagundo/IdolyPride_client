"""Selling photos, their picture files, and the size of the album."""
import errno
import sqlite3
import time

import pytest

from feature_kit import DAY, UNKNOWN, Kit, assert_reply_covers_changes
from idoly_local import feature_routes, photo_create
from idoly_local.client_errors import ClientError
from idoly_local.photo_manage import RECYCLE_FILM, film_prices
from idoly_local.photo_store import PictureFiles, PictureFolder
from idoly_local.rpc import RpcCode, RpcFailure
from photo_kit import jpeg, photo_kit, pictures, upload
from test_photo_account_zip import Device
from test_photo_create import CHECK, CREATE, FILM, LIST, LIVE, reserve, shots, tables as scenes
from test_photo_store import Keeper

DELETE, EXTEND, HOME = "/api.Photo/Delete", "/api.Photo/ExtendLimit", "/api.Home/Enter"
RECIPE = "photo-recipe-5-rare-3-001"  # Sold for 60 ink and 12 golden ink.
INKS = "item-photo_ink-basic-01", "item-photo_ink-basic-02"
ALBUM = {"photoDefaultLimit": 5, "photoLimitExtendAmount": 2, "photoLimitExtendStone": 100, "photoLimitExtendLimit": 2,
         "photoDeleteAmountLimit": 3, "photoRecipeSaleAmountLimit": 50}


def tables(**limits):
    rows = scenes()
    rows["Setting"][0].update({**ALBUM, **limits})
    rows["Item"] += [{"id": name, "type": kind, "value": 1, "salePrice": 0, "description": ""}
                     for name, kind in ((RECYCLE_FILM, 6), *((ink, 15) for ink in INKS))]
    rows["Reward"].append({"id": "rd-photo-recipe_retouch-6-3-basic-sale", "resources": [
        {"resourceType": 1, "resourceId": ink, "amount": amount} for ink, amount in zip(INKS, (60, 12))]})
    return rows


def album(snapshot):
    """Four photos: two that the player took, one that the server drew and one of the masters."""
    snapshot.balance.freeBalance, snapshot.balance.paidBalance = 250, 5_000
    snapshot.items.add(itemId=FILM, amount=30)
    for name, kind, rarity, level in (("one", 2, 1, 10), ("two", 2, 3, 60), ("drawn", 3, 5, 150), ("memorial", 1, 5, 10)):
        snapshot.photos.add(photoId="photo-" + name, assetId=name, imageType=kind, rarity=rarity, level=level,
                            rerollable=True).MergeFromString(UNKNOWN)
    snapshot.tutorials.add(tutorialType=2, step=1)
    snapshot.deckPositions.add(number=1, position=1, cardId="card-a-3", photoIds=["photo-one", "photo-two"])
    snapshot.deckPositions.add(number=1, position=2, cardId="card-b-3", photoIds=["photo-drawn"])
    snapshot.leagueDeckPositions.add(leagueSeasonId="season", position=1, photoIds=["photo-two"])


def album_kit(tmp_path, *, edit=None, limits=(), **options):
    def fill(snapshot):
        album(snapshot)
        if edit is not None:
            edit(snapshot)
    kit = photo_kit(tmp_path, tables=tables(**dict(limits)), edit=fill, **options)
    folder = kit.runtime.photo_pictures.folder
    for name in ("one", "two", "drawn", "stranger"):  # The last two belong to nothing that a sale may touch.
        for part in (name, name + "_t"):
            folder.put(part, jpeg(fill=name[:1].encode()))
    folder.finish(["one", "two", "drawn", "stranger"])
    return kit


@pytest.fixture
def kit(tmp_path):
    return album_kit(tmp_path / "phone")


def saved(kit):
    folder = kit.runtime.photo_pictures.folder
    return {path.stem for path in folder.path.glob("*.jpg") if not path.stem.endswith("_t")}


def sell(kit, *names, request_id="1"):
    return kit.rpc(DELETE, request_id=request_id, photoIds=["photo-" + name for name in names])


def amounts(kit):
    return {row.itemId: row.amount for row in kit.snapshot().items}


def shown(failure):
    return failure.error, failure.message


# What a sale pays and changes.

def test_a_sale_pays_by_stars_and_quality_and_takes_the_photos_off_every_unit(kit):
    before = kit.snapshot()
    reply = sell(kit, "two", "drawn")
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert [row.photoId for row in after.photos] == ["photo-one", "photo-memorial"]
    assert {row.photoId for row in reply.commonResponse.deletedData.photos} == {"photo-two", "photo-drawn"}
    assert amounts(kit)[RECYCLE_FILM] == 13 + 1403, "Three stars at 60 and five stars at 150"
    assert [(row.resourceId, row.amountI64, row.afterAmount) for row in reply.rewardResults] == [
        (RECYCLE_FILM, 1416, 1416)]
    assert [list(row.photoIds) for row in after.deckPositions] == [["photo-one"], []]
    assert [list(row.photoIds) for row in after.leagueDeckPositions] == [[]]
    assert [row.cardId for row in after.deckPositions] == ["card-a-3", "card-b-3"]
    assert after.photos[0].SerializeToString() == before.photos[0].SerializeToString()
    assert after.user == before.user


def test_the_sale_of_a_retouched_photo_also_pays_the_ink_of_its_last_recipe(tmp_path):
    def retouched(snapshot):
        for index in (0, 1):
            snapshot.photos[index].photoRecipeId, snapshot.photos[index].rerollable = RECIPE, False
            snapshot.photos[index].rarity, snapshot.photos[index].level = 1, 10
    kit = album_kit(tmp_path, edit=retouched)
    reply = sell(kit, "one", "two", "drawn")
    held = amounts(kit)
    assert (held[RECYCLE_FILM], held[INKS[0]], held[INKS[1]]) == (1 + 1 + 1403, 120, 24), "Two photos of one kind"
    assert len(reply.rewardResults) == 3


@pytest.mark.parametrize("change", (
    lambda snapshot: setattr(snapshot.photos[0], "locked", True),
    lambda snapshot: setattr(snapshot.profile, "favoritePhotoId", "photo-one"),
), ids=("locked", "name card"))
def test_a_protected_photo_stops_the_whole_sale(tmp_path, change):
    kit = album_kit(tmp_path, edit=change)
    kit.refused(RpcCode.FAILED_PRECONDITION, sell, kit, "one", "two")
    assert saved(kit) == {"one", "two", "drawn", "stranger"}
    sell(kit, "two")
    assert "photo-one" in {row.photoId for row in kit.snapshot().photos}


def test_a_training_base_is_refused_with_a_text_that_the_game_shows(tmp_path):
    kit = album_kit(tmp_path, edit=lambda snapshot: setattr(snapshot.photos[0], "isDreamBase", True))
    kit.runtime.language = "ko"
    error, text = shown(kit.refused(RpcCode.FAILED_PRECONDITION, sell, kit, "one", "two"))
    assert error == ClientError.CONDITION_INVALID and "이미지 트레이닝" in text


@pytest.mark.parametrize("names", ((), ("one", "one"), ("one", "of-nobody"), ("one", "two", "drawn", "memorial")))
def test_an_impossible_selection_changes_nothing(kit, names):
    kit.refused(RpcCode.INVALID_ARGUMENT, sell, kit, *names)
    assert saved(kit) == {"one", "two", "drawn", "stranger"}


def test_a_quality_without_a_price_is_refused(tmp_path):
    kit = album_kit(tmp_path, edit=lambda snapshot: setattr(snapshot.photos[0], "level", 12))
    kit.refused(RpcCode.FAILED_PRECONDITION, sell, kit, "one")


def test_the_original_prices_cover_every_quality(kit):
    prices = film_prices(kit.context.catalog)
    assert set(prices) == {(stars, level) for stars in range(1, 6) for level in range(10, 201, 5)}
    assert all(row["deleteRewardItem"] > 0 and row["rerollRequiredItem"] > 0 for row in prices.values())
    assert all((row["enhanceRequiredItem"] == 0) == (level == 10) for (_stars, level), row in prices.items())


# The files.

def test_the_files_of_sold_photos_go_and_no_other(kit):
    folder = kit.runtime.photo_pictures.folder
    (folder.path / "drawn.jpg").touch()
    sell(kit, "one", "drawn")
    assert saved(kit) == {"two", "drawn", "stranger"}, "Only a picture that the player took is a file of the photo"
    assert not folder.saved("one_t") and folder.saved("two_t") and not folder.sold()
    assert kit.runtime.photo_pictures.receive("one", jpeg())[0] == 404


def test_a_picture_that_another_photo_still_shows_stays(tmp_path, monkeypatch):
    def twin(snapshot):
        snapshot.photos.add(photoId="photo-twin", assetId="one", imageType=2, rarity=1, level=10)
        snapshot.showcases.add(number=1, thumbnailAssetId="two")
    monkeypatch.setattr(feature_routes, "FEATURES", (*feature_routes.FEATURES, Keeper))
    kit = album_kit(tmp_path, edit=twin)
    sell(kit, "one", "two")
    assert {"one", "two"} <= saved(kit)
    sell(kit, "twin", request_id="2")
    assert saved(kit) == {"two", "drawn", "stranger"}


def test_a_lost_reply_is_repeated_and_never_pays_twice(kit):
    first = sell(kit, "one", "two")
    state = kit.dump()
    kit.reopen()
    assert sell(kit, "one", "two") == first and kit.dump() == state
    kit.refused(RpcCode.INVALID_ARGUMENT, sell, kit, "drawn")  # Another request under the same identity.
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, DELETE, photoIds=["photo-drawn"])


@pytest.mark.parametrize("restart", (False, True))
def test_a_sale_that_ended_before_its_files_went_is_finished_later(kit, monkeypatch, restart):
    with monkeypatch.context() as patched:
        patched.setattr(PictureFiles, "drop_sold", lambda self: None)
        first = sell(kit, "one")
    assert "one" in saved(kit) and kit.runtime.photo_pictures.folder.sold() == {"one"}
    if restart:
        kit.runtime.photo_pictures = pictures(kit)
    else:
        assert sell(kit, "one") == first
    assert saved(kit) == {"two", "drawn", "stranger"} and not kit.runtime.photo_pictures.folder.sold()


def test_a_sale_that_fails_keeps_the_pictures(kit, monkeypatch):
    from idoly_local.missions import Missions

    def broken(self, tx):
        raise ValueError("no")
    with monkeypatch.context() as patched:
        patched.setattr(Missions, "settle", broken)
        kit.refused(RpcCode.FAILED_PRECONDITION, sell, kit, "one")
    folder = kit.runtime.photo_pictures.folder
    assert saved(kit) == {"one", "two", "drawn", "stranger"} and folder.saved("one_t") and not folder.sold()
    # The app ends inside the sale: the note is there, and the photo as well.
    folder.mark_sold(["one", "two"])
    kit.runtime.photo_pictures = pictures(kit)
    assert saved(kit) == {"one", "two", "drawn", "stranger"} and not folder.sold()


def test_a_full_disk_cannot_stop_a_sale_that_would_free_it(kit, monkeypatch):
    def full(*_args):
        raise OSError(errno.ENOSPC, "full")
    monkeypatch.setattr(PictureFolder, "_write", full)
    sell(kit, "one")
    assert saved(kit) == {"two", "drawn", "stranger"}


def test_a_damaged_note_is_not_trusted(kit):
    folder = kit.runtime.photo_pictures.folder
    outside = folder.path.parent / "victim.jpg"
    outside.write_bytes(b"x")
    for raw in (b"{", b"7", b'["../victim", 5, null, "a/b"]'):
        (folder.path / "sold").write_bytes(raw)
        assert pictures(kit).folder.sold() == set()
        assert outside.exists() and saved(kit) == {"one", "two", "drawn", "stranger"}


def test_an_account_without_any_picture_storage_can_sell(tmp_path):
    kit = Kit(tmp_path, tables=tables(), edit=album)
    assert sell(kit, "one") and len(kit.snapshot().photos) == 3


def test_an_imported_photo_whose_picture_is_not_here_is_sold_like_any_other(tmp_path):
    def official(snapshot):
        snapshot.photos.add(photoId="photo-official", assetId="11111111-2222", imageType=2, rarity=5, level=160)
    kit = album_kit(tmp_path, edit=official, starter_version=0)
    sell(kit, "official")
    assert amounts(kit)[RECYCLE_FILM] == 1933 and saved(kit) == {"one", "two", "drawn", "stranger"}


# Restore points, copies and exports.

def test_a_restore_point_keeps_the_pictures_of_its_photos(kit, tmp_path):
    phone = Device(kit.master.parent)
    exported = phone.export()
    Kit(tmp_path / "empty")
    point = phone.bring(Device(tmp_path / "empty").export(), "player", replace=True)["restore_point"]["id"]
    phone.bring(exported, "player", replace=True)
    kit.runtime.photo_pictures = pictures(kit)  # Changing the account restarts the server.
    kit.reopen()
    sell(kit, "one")
    assert "one" in saved(kit) and not kit.runtime.photo_pictures.folder.sold()
    phone.run("restore", id=point, expected_revision=phone.revision("player"))
    assert phone.photos("player") == ["one", "two", "drawn", "memorial"] and "one" in saved(kit)


def test_pictures_newer_than_the_last_restore_point_go(kit, tmp_path):
    phone = Device(kit.master.parent)
    exported = phone.export()
    phone.bring(exported, "player", replace=True)  # The restore point names one and two.
    kit.runtime.photo_pictures = pictures(kit)
    kit.reopen()
    image = reserve(kit)[0]
    upload(kit, image)
    taken, = kit.rpc(CREATE, request_id="5", **LIVE, createShootingParams=shots([image])).photos
    kit.rpc(DELETE, request_id="6", photoIds=[taken.photoId, "photo-one"])
    assert saved(kit) == {"one", "two", "drawn", "stranger"}


def test_the_restore_points_of_other_accounts_do_not_matter(kit, tmp_path):
    phone = Device(kit.master.parent)
    phone.run("clone", "copy", source_profile="player", expected_revision=phone.revision("player"))
    phone.bring(phone.export("copy"), "copy", replace=True)
    sell(kit, "one", "two")
    assert saved(kit) == {"drawn", "stranger"}
    folder = phone.folder("copy")
    assert folder.saved("one") and folder.saved("two_t"), "A copy has its own files"


def test_a_missing_restore_point_needs_nothing_and_a_broken_one_keeps_everything(kit, tmp_path):
    phone = Device(kit.master.parent)
    point = phone.bring(phone.export(), "player", replace=True)["restore_point"]["id"]
    path = kit.master.parent / "account-management/restore-points" / (point + ".zip")
    raw = path.read_bytes()
    kit.runtime.photo_pictures = pictures(kit)
    path.write_bytes(raw[:-200])
    sell(kit, "one")
    assert "one" in saved(kit) and kit.runtime.photo_pictures.folder.sold() == {"one"}
    path.unlink()
    kit.runtime.photo_pictures = pictures(kit)
    assert saved(kit) == {"two", "drawn", "stranger"}


def test_no_picture_goes_while_an_account_is_exported_or_copied(kit):
    lock = kit.master.parent / "account-management" / "manager-lock.db"
    sell(kit, "one")
    busy = sqlite3.connect(lock, isolation_level=None)  # As another process that exports an account.
    busy.execute("BEGIN IMMEDIATE")
    try:
        start = time.monotonic()
        sell(kit, "two", request_id="2")
        assert time.monotonic() - start < 5
        assert "two" in saved(kit) and len(kit.snapshot().photos) == 2, "The sale itself does not wait"
    finally:
        busy.close()
    sell(kit, "drawn", request_id="3")
    assert saved(kit) == {"drawn", "stranger"}


# The size of the album.

def test_an_album_at_its_picture_limit_takes_photos_again_after_a_sale(kit, monkeypatch):
    """Before, an account that had reached the limit could never take a photo again."""
    folder = kit.runtime.photo_pictures.folder
    size = folder.size(["one", "one_t", "two", "two_t"])
    monkeypatch.setattr(photo_create, "MAX_PICTURES", size)
    monkeypatch.setattr(photo_create, "SHOOTING_RESERVE", 1)
    kit.runtime.language = "en"
    error, text = shown(kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CHECK, **LIVE))
    assert error == ClientError.CONDITION_INVALID and "Sell some photos" in text
    sell(kit, "one")
    image = reserve(kit)[0]
    upload(kit, image)
    assert kit.rpc(CREATE, request_id="2", **LIVE, createShootingParams=shots([image])).photos


def test_a_full_album_opens_no_scene_until_there_is_room(kit):
    images = reserve(kit)
    upload(kit, *images[:3])
    kit.rpc(CREATE, request_id="2", **LIVE, createShootingParams=shots(images[:1]))  # Five photos are the limit.
    error, text = shown(kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CHECK, **LIVE))
    assert error == ClientError.CONDITION_INVALID and "上限" in text
    assert kit.rpc(LIST).musics, "The window itself still opens"
    # Shots of a scene that had begun are not lost.
    kit.rpc(CREATE, request_id="3", **LIVE, createShootingParams=shots(images[1:3]))
    assert len(kit.snapshot().photos) == 7
    before = kit.snapshot()
    reply = kit.rpc(EXTEND, request_id="4")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert reply.commonResponse.updatedData.user.photoLimitExtendedCount == 1
    assert kit.snapshot().balance.freeBalance == 150
    kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CHECK, **LIVE)  # Seven of seven.
    sell(kit, "one", request_id="5")
    assert len(reserve(kit)) == 20


def test_a_larger_album_of_an_older_version_opens_unchanged(tmp_path):
    def many(snapshot):
        for index in range(20):
            snapshot.photos.add(photoId=f"photo-{index}", assetId=f"old-{index}", imageType=2, rarity=1, level=10)
    kit = album_kit(tmp_path, edit=many)
    app, before = kit.application(), kit.snapshot()
    kit.send(app, HOME)
    assert kit.rpc(LIST).musics and kit.snapshot().photos == before.photos


def test_the_album_grows_for_free_stones_only_and_not_for_ever(tmp_path):
    kit = album_kit(tmp_path, limits={"photoLimitExtendLimit": 3})
    first = kit.rpc(EXTEND, request_id="1")
    assert kit.rpc(EXTEND, request_id="1") == first
    kit.rpc(EXTEND, request_id="2")
    assert kit.snapshot().user.photoLimitExtendedCount == 2 and kit.snapshot().balance.freeBalance == 50
    kit.runtime.language = "ko"
    error, text = shown(kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXTEND, request_id="3"))
    assert error == ClientError.CONDITION_INVALID and "무료 다이아" in text
    assert kit.snapshot().balance.paidBalance == 5_000
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 900))
    kit.rpc(EXTEND, request_id="4")
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, EXTEND, request_id="5")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, EXTEND)


def test_the_media_account_sells_and_has_its_largest_album_already(tmp_path):
    kit = album_kit(tmp_path, media_mode=True)
    sell(kit, "one")
    assert len(kit.snapshot().photos) == 3 and "one" not in saved(kit)
    raw = kit.schema.request_type(EXTEND)().SerializeToString()
    assert kit.routes.handle(EXTEND, raw, "2") is None


def test_the_game_receives_the_text_of_a_refusal(kit, monkeypatch):
    monkeypatch.setattr(photo_create, "MAX_PHOTOS", 1)
    app = kit.application()
    with pytest.raises(RpcFailure):
        kit.send(app, CHECK, **LIVE)
    metadata = dict(kit.error_metadata)
    assert metadata["x-error-code"] == "3010" and "x-error-action" not in metadata
    assert "フォトを売却" in metadata["x-error-message-bin"].decode()
    kit.now += DAY
    assert kit.send(app, DELETE, request_id="7", photoIds=["photo-one"]).rewardResults
