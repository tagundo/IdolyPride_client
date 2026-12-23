"""The goods case: its page, catalogue, cases, sets, photos, the empty gallery and how it travels with the account."""
import json
import os
from pathlib import Path
from zipfile import ZipFile

import grpc
import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, schema
from photo_kit import jpeg, photo_kit, server, upload
from test_photo_account_zip import Device
from test_photo_create import FILM, IDOL_FILM, SECOND, films, tables as photo_tables

from idoly_local import codec, photo_create
from idoly_local.account_manager import AccountError
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.gameplay import seed_starter_profile
from idoly_local.h2_server import create_server
from idoly_local.photo_store import PictureFiles, album, picture_urls
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.showcase import COPIES, SHOP, Showcases, check_showcase
from idoly_local.state import State, encode_feature

TOP, SAVE, DETAIL, PREVIEW, CHECK, CREATE = ("/api.Showcase/" + name for name in (
    "Top", "Save", "SaveDetail", "CheckThumbnailShooting", "CheckShooting", "CreatePhoto"))
SAVE_SET, APPLY, RENAME, DELETE = ("/api.Showcase/" + name for name in (
    "SaveMyset", "ApplyMyset", "RenameMyset", "DeleteMyset"))
ITEMS, BUY, HOME, LOGIN, URLS = ("/api.Shop/ListItem", "/api.Shop/Purchase", "/api.Home/Enter", "/api.Home/Login",
                                 "/api.Photo/GetImageURL")
LETTER, BADGE, STAND, BANNER = ("toy-goods-" + name for name in ("letter", "badge", "stand", "banner"))
REFUSED, INVALID = RpcCode.FAILED_PRECONDITION, RpcCode.INVALID_ARGUMENT


def toy(identity, sides, order, tags=(), idols=()):
    return {"id": identity, "name": "グッズ " + identity, "description": "", "order": order, "putTypes": sides,
            "hashTagIds": list(tags), "photoShootingCharacterIds": list(idols)}


def tables():
    small = photo_tables()
    frame = {"assetId": "", "name": "", "description": "", "unlockConditionId": "cd-never"}
    return {
        **small,
        "Condition": small["Condition"] + [
            {"id": "cd-showcase", "settings": [{"clearArea": {"areaId": "area-main-001"}}]},
            {"id": "cd-showcase-005-view", "settings": [{"term": {"nowAfter": str(NOON + DAY), "nowBefore": "0"}}]}],
        "FunctionLock": small["FunctionLock"] + [{"type": 40, "unlockConditionId": "cd-showcase"}],
        "Tutorial": small["Tutorial"] + [{"type": kind, "stepInfo": [{"step": 1}]} for kind in (42, 43)],
        "Music": [row | {"releaseTime": time} for row, time in zip(
            small["Music"], ("0", str(NOON - 1), str(NOON + DAY), "0"), strict=True)],
        "ShowcaseMusic": [{"musicId": "music-" + name, "order": order, "showcaseMusicFilterId": ""}
                          for name, order in (("c", 3), ("a", 2), ("b", 1), ("of-later-masters", 4))],
        "ShowcaseFrame": [frame | {"id": "frame-wide", "order": 2, "showcaseToyPutCountLimit": 3},
                          frame | {"id": "frame-small", "order": 1, "showcaseToyPutCountLimit": 4}],
        "ShowcaseSetting": [{"id": "x", "ShowcaseMysetNameLimit": 6, "showcaseDetailNameLimit": 8,
                             "showcaseDetailDescriptionLimit": 10, "showcaseFrameDefaultId": "frame-small",
                             "showcaseToyObtainLimit": 10000}],
        "ShowcaseHashtag": [{"id": "tag-" + name, "number": number}
                            for name, number in (("a", 3), ("b", 2), ("group", 1), ("rare", 0))],
        "ShowcaseToy": [
            toy(LETTER, [1, 2], 4), toy(BADGE, [1, 2], 1, ("tag-a", "tag-group"), ("char-a",)),
            toy(STAND, [1], 2, ("tag-b", "tag-group"), ("char-b",)), toy(BANNER, [2], 3, ("tag-rare", "tag-unknown"))],
    }


def account(snapshot):
    films(snapshot)
    snapshot.areas.add(areaId="area-main-001", clearQuestCount=2, lastClearedTime=NOON - DAY)
    for quest in ("q-1", "q-2"):
        snapshot.quests.add(questId=quest, lastClearedTime=NOON - DAY)
    for goods, amount in ((LETTER, 3), (BADGE, 2), (STAND, 1), (BANNER, 1)):
        snapshot.showcaseToys.add(showcaseToyId=goods, amount=amount)
    snapshot.showcaseToys[0].MergeFromString(UNKNOWN)


@pytest.fixture
def kit(tmp_path):
    return photo_kit(tmp_path / "phone", tables=tables(), edit=account)


def layout(*rows):
    """Rows of (goods, face, parent row); the numbers and places follow from the order."""
    kinds = list(dict.fromkeys(row[0] for row in rows))
    return {"showcaseToyAssetInfos": [
                {"uniqueNumber": number, "showcaseToyId": kind, "count": sum(row[0] == kind for row in rows)}
                for number, kind in enumerate(kinds, 1)],
            "showcaseToyArrangementInfos": [
                {"uniqueNumber": number, "toyAssetInfoUniqueNumber": kinds.index(row[0]) + 1, "positionX": number / 7,
                 "positionY": -number / 3, "rotation": number * 11.1, "showcaseFaceNumber": row[1],
                 "parentUniqueNumber": row[2] if len(row) > 2 else 0} for number, row in enumerate(rows, 1)]}


FULL = layout((STAND, 0), (BADGE, 0, 1), (BADGE, 1), (BANNER, 3))
SMALL = layout((LETTER, 0), (LETTER, 2))


def reserved(kit):
    return list(kit.rpc(TOP).commonResponse.updatedData.user.nextPhotoImageIds)


def save(kit, number=1, goods=FULL, frame="frame-small", request_id="900"):
    """The first save of a case, as the game does it: upload under the next id, then name it."""
    image = reserved(kit)[0]
    upload(kit, image)
    return image, kit.rpc(SAVE, request_id=request_id, number=number, frameId=frame, assetId=image, layoutInfo=goods)


def shown(kit, number=1):
    return next(row for row in kit.rpc(TOP).showcaseInfos if row.number == number)


# The page.

def test_the_first_page_holds_all_that_the_screens_read(kit):
    kit.runtime.language = "ko"
    before = kit.snapshot()
    page = kit.rpc(TOP)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, page)
    shop, = page.shops
    assert (shop.id, shop.type, shop.name) == (SHOP, 1003, "굿즈 카탈로그") and shop.HasField("noticeInfo")
    assert [(row.number, row.defaultName, row.isUnlocked, row.unlockConditionId) for row in page.showcaseInfos] == [
        *((number, f"케이스 {number}", True, "") for number in range(1, 5)),
        (5, "케이스 5", False, "cd-showcase-005-view")]
    assert all(row.HasField("layoutInfo") for row in page.showcaseInfos)
    assert [(row.number, row.defaultName) for row in page.mysetInfos] == [(n, f"마이 세트 {n}") for n in range(1, 6)]
    assert [(row.id, row.isUnlocked) for row in page.frameInfos] == [("frame-small", True), ("frame-wide", True)]
    assert list(page.showcaseMusicIds) == ["music-b", "music-a"]
    assert [row.showcaseMusicId for row in after.showcaseMusics] == ["music-b", "music-a"]
    assert not page.dokanInfos and not page.topDokanInfos and page.totalLikedCount == 0
    updated = page.commonResponse.updatedData
    # The tutorial that leaves only the way to other players is over before the page is shown.
    assert [(row.tutorialType, row.step) for row in updated.tutorials] == [(43, 1), (42, 1)]
    assert len(updated.user.nextPhotoImageIds) == 20 and updated.HasField("showcaseLike")
    # The game does not name this request, so a second one must bring the same rows again.
    saved = kit.dump()
    again = kit.rpc(TOP).commonResponse.updatedData
    assert again.showcaseMusics == updated.showcaseMusics and again.tutorials[0].tutorialType == 43
    assert kit.dump() == saved
    kit.now += DAY
    later = kit.rpc(TOP)
    assert list(later.showcaseMusicIds) == ["music-b", "music-a", "music-c"] and later.showcaseInfos[4].isUnlocked


def test_everything_waits_for_its_area(tmp_path):
    kit = photo_kit(tmp_path, tables=tables(), edit=films)
    requests = ((TOP, {}), (ITEMS, {"shopId": SHOP}), (BUY, {"shopItemId": "shop_item_" + LETTER}),
                (SAVE, {"number": 1, "frameId": "frame-small", "layoutInfo": {}}), (DETAIL, {"number": 1, "name": "x"}),
                (SAVE_SET, {"number": 1, "frameId": "frame-small", "layoutInfo": {}}),
                (RENAME, {"number": 1, "name": "x"}), *((path, {"number": 1}) for path in (
                    DELETE, APPLY, CHECK, PREVIEW, CREATE)))
    for path, fields in requests:
        with pytest.raises(RpcFailure):
            kit.rpc(path, request_id="1", **fields)
    home = kit.send(kit.application(), HOME)
    assert not home.unlockedShowcaseNumbers and not home.showcaseToyShopIds and not home.notiShowcaseShopItem.shopId
    assert not kit.snapshot().showcases and kit.context.document("showcase") is None


def test_home_names_the_open_cases_and_the_catalogue(kit):
    home = kit.send(kit.application(), HOME)
    assert list(home.unlockedShowcaseNumbers) == [1, 2, 3, 4] and list(home.showcaseToyShopIds) == [SHOP]
    assert home.notiShowcaseShopItem.shopId == SHOP and not home.notiShowcaseShopItem.shopItemIds


def test_an_account_without_the_row_of_hearts_gets_it_before_home_reads_it(tmp_path):
    def old(snapshot):
        account(snapshot)
        snapshot.ClearField("showcaseLike")
    kit = photo_kit(tmp_path, tables=tables(), edit=old)
    app = kit.application()
    assert kit.send(app, LOGIN).commonResponse.updatedData.HasField("showcaseLike")
    assert kit.snapshot().HasField("showcaseLike")
    assert not kit.send(app, LOGIN, request_id="2").commonResponse.updatedData.HasField("showcaseLike")
    # Hearts of an imported account stay, although nobody is there to get them.
    kit.mutate(lambda tx: setattr(tx.snapshot.showcaseLike, "rewardLikeCount", 30))
    assert kit.rpc(TOP).commonResponse.updatedData.showcaseLike.rewardLikeCount == 30


def test_it_is_refused_while_the_game_cannot_save_pictures_and_absent_without_its_masters(tmp_path):
    kit = photo_kit(tmp_path / "a", asked=False, tables=tables(), edit=account)
    kit.refused(REFUSED, kit.rpc, TOP)
    assert not kit.send(kit.application(), HOME).showcaseToyShopIds
    kit.runtime.photo_pictures.ask()
    assert kit.rpc(TOP).showcaseInfos
    for name, options in (("b", {"tables": {**tables(), "Music": None}}),
                          ("c", {"tables": tables(), "media_mode": True})):
        other = photo_kit(tmp_path / name, edit=account, **options)
        for path in (TOP, "/api.Showcase/GalleryTop", DETAIL):
            assert other.routes.handle(path, b"", "1") is None


# The catalogue.

def test_the_catalogue_is_free_up_to_ten_of_each(kit):
    kit.rpc(TOP)
    listing = kit.rpc(ITEMS, shopId=SHOP).shopItems
    assert {row.id: (row.leftCount, row.purchaseLimit, row.order, row.unlocked, row.rewardId) for row in listing} == {
        "shop_item_" + goods: (COPIES - owned, COPIES, order, True, f"rd_auto;showcase_toy;{goods};1")
        for goods, owned, order in ((LETTER, 3, 4), (BADGE, 2, 1), (STAND, 1, 2), (BANNER, 1, 3))}
    assert not any(row.consumptionId or row.productId or row.nextResetTime for row in listing)
    kit.reopen()
    kit.runtime.language = "ko"  # The embedded names belong to the original goods, not to those of other masters.
    assert {row.name for row in kit.rpc(ITEMS, shopId=SHOP).shopItems} == {
        "グッズ " + goods for goods in (LETTER, BADGE, STAND, BANNER)}
    before = kit.snapshot()
    reply = kit.rpc(BUY, request_id="1", shopItemId="shop_item_" + BANNER)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    reward, = reply.rewards
    assert (reward.resourceType, reward.resourceId, reward.amountI64, reward.beforeAmount, reward.afterAmount) == (
        32, BANNER, 1, 1, 2)
    after.showcaseToys[3].amount = 1
    assert after == before  # Nothing else changed: no stones, coins or items.
    assert kit.rpc(BUY, request_id="1", shopItemId="shop_item_" + BANNER) == reply  # A repeated request pays once.
    kit.refused(INVALID, kit.rpc, BUY, request_id="1", shopItemId="shop_item_" + LETTER)
    for number in range(2, COPIES):
        kit.rpc(BUY, request_id=str(number), shopItemId="shop_item_" + BANNER)
    kit.now -= 400 * DAY  # Moving the clock brings no more of them.
    kit.refused(REFUSED, kit.rpc, BUY, request_id="901", shopItemId="shop_item_" + BANNER)
    row = next(row for row in kit.rpc(ITEMS, shopId=SHOP).shopItems if row.id.endswith(BANNER))
    assert row.leftCount == 0 and kit.snapshot().showcaseToys[3].amount == COPIES
    kit.refused(INVALID, kit.rpc, BUY, request_id="902", shopItemId="shop_item_toy-goods-of-nobody")
    kit.refused(INVALID, kit.rpc, BUY, request_id=None, shopItemId="shop_item_" + LETTER)
    assert kit.snapshot().showcaseToys[0].SerializeToString().endswith(UNKNOWN)


def test_an_imported_account_keeps_more_than_ten(kit):
    kit.mutate(lambda tx: setattr(tx.snapshot.showcaseToys[0], "amount", 250))
    assert next(row for row in kit.rpc(ITEMS, shopId=SHOP).shopItems if row.id.endswith(LETTER)).leftCount == 0
    kit.refused(REFUSED, kit.rpc, BUY, request_id="1", shopItemId="shop_item_" + LETTER)
    assert kit.snapshot().showcaseToys[0].amount == 250


def test_other_shops_stay_with_their_owner(kit):
    feature = next(entry for entry in kit.context.features if isinstance(entry, Showcases))
    assert kit.routes.context.features.index(feature) < next(
        number for number, entry in enumerate(kit.context.features) if type(entry).__name__ == "Shops")
    for path, fields in ((ITEMS, {"shopId": "shop_top_shop"}),
                         (BUY, {"shopItemId": "shop_item_gacha_ticket_piece-010"})):
        plain = kit.schema.request_type(path)(**fields).SerializeToString()
        assert feature.handle(path, plain, "1") is None


# Cases.

def test_a_case_is_saved_with_a_preview_that_keeps_its_id(kit):
    kit.rpc(TOP)
    before = kit.snapshot()
    image, reply = save(kit)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row, = after.showcases
    assert (row.number, row.name, row.isOpen, row.thumbnailAssetId, row.showcaseFrameId) == (
        1, "ケース1", True, image, "frame-small")
    # Two badges and a stand share the group; the unknown tag is left out, the rest follows its number.
    assert list(row.hashTagIds) == ["tag-group", "tag-a", "tag-rare"]
    assert image not in after.user.nextPhotoImageIds and len(after.user.nextPhotoImageIds) == 20
    wanted = kit.schema.request_type(SAVE)(layoutInfo=FULL).layoutInfo
    assert shown(kit).layoutInfo == wanted and not shown(kit, 2).layoutInfo.showcaseToyAssetInfos
    assert kit.rpc(SAVE, request_id="900", number=1, frameId="frame-small", assetId=image, layoutInfo=FULL) == reply
    assert kit.snapshot() == after
    folder = kit.runtime.photo_pictures.folder
    assert folder.saved(image) and not folder.waiting()

    # Later the game replaces the picture under the same id and names none.
    upload(kit, image, fill=b"z")
    kit.rpc(SAVE, request_id="2", number=1, frameId="frame-wide", layoutInfo=SMALL)
    row, = kit.snapshot().showcases
    assert (row.thumbnailAssetId, row.showcaseFrameId, list(row.hashTagIds)) == (image, "frame-wide", [])
    assert folder.read(image) == jpeg(fill=b"z") and len(shown(kit).layoutInfo.showcaseToyArrangementInfos) == 2
    kit.reopen()  # A restart.
    assert len(shown(kit).layoutInfo.showcaseToyArrangementInfos) == 2
    kit.rpc(SAVE, request_id="3", number=1, frameId="frame-wide", layoutInfo={})  # All goods stowed away.
    assert not shown(kit).layoutInfo.showcaseToyArrangementInfos
    assert kit.snapshot().showcases[0].thumbnailAssetId == image


def test_a_game_that_missed_the_first_reply_can_save_again(kit):
    image, _reply = save(kit)
    upload(kit, image, fill=b"y")  # It still takes the id for the next one, and its case for a new one.
    kit.rpc(SAVE, request_id="903", number=1, frameId="frame-small", assetId=image, layoutInfo=SMALL)
    assert kit.snapshot().showcases[0].thumbnailAssetId == image
    assert kit.runtime.photo_pictures.folder.read(image) == jpeg(fill=b"y")
    other = reserved(kit)[0]  # Or it has a new list of ids, but still no saved case.
    upload(kit, other)
    kit.rpc(SAVE, request_id="904", number=1, frameId="frame-small", assetId=other, layoutInfo=SMALL)
    assert kit.snapshot().showcases[0].thumbnailAssetId == other and other not in kit.snapshot().user.nextPhotoImageIds
    # The preview of one case is not a reserved id for another.
    kit.refused(REFUSED, kit.rpc, SAVE, request_id="905", number=2, frameId="frame-small", assetId=other,
                layoutInfo=SMALL)


def test_a_refused_save_changes_nothing(kit):
    image, spare = reserved(kit)[:2]
    upload(kit, image)
    good = {"number": 1, "frameId": "frame-small", "assetId": image, "layoutInfo": FULL}
    broken = layout((LETTER, 0), (LETTER, 0))
    broken["showcaseToyArrangementInfos"][1]["uniqueNumber"] = 1
    many = layout(*[(LETTER, 0)] * 4)
    for changes in ({"number": 0}, {"number": 5}, {"number": 6}, {"number": -1}, {"frameId": ""},
                    {"frameId": "frame-005"}, {"layoutInfo": None}, {"layoutInfo": broken}, {"layoutInfo": many},
                    {"assetId": ""},
                    {"layoutInfo": layout((BANNER, 0))}, {"layoutInfo": layout((STAND, 1))},
                    {"layoutInfo": layout((BADGE, 4))}, {"layoutInfo": layout(("toy-goods-gone", 0))},
                    {"layoutInfo": layout((LETTER, 0, 2), (LETTER, 0, 1))}, {"frameId": "frame-wide"}):
        fields = {name: value for name, value in {**good, **changes}.items() if value is not None}
        kit.refused(INVALID, kit.rpc, SAVE, request_id="1", **fields)
    kit.refused(REFUSED, kit.rpc, SAVE, request_id="1", **{**good, "assetId": spare})  # Not uploaded.
    kit.refused(REFUSED, kit.rpc, SAVE, request_id="1", **{**good, "assetId": "old-image"})
    kit.refused(INVALID, kit.rpc, SAVE, **good)
    assert not kit.snapshot().showcases and kit.context.document("showcase") is None
    kit.rpc(SAVE, request_id="1", **good)  # The upload is still there.


def test_the_details_of_a_case_have_the_limits_of_the_game(kit):
    detail = {"number": 2, "name": "내 상자", "comment": "한 줄\n두 줄", "musicId": "", "isOpen": False}
    kit.refused(REFUSED, kit.rpc, DETAIL, request_id="89", **{**detail, "musicId": "music-a"})  # Before the first page.
    kit.rpc(TOP)
    before = kit.snapshot()
    reply = kit.rpc(DETAIL, request_id="1", **{**detail, "musicId": "music-a"})  # Before the case holds anything.
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    row, = after.showcases
    assert (row.name, row.comment, row.musicId, row.isOpen, row.thumbnailAssetId, row.showcaseFrameId) == (
        "내 상자", "한 줄\n두 줄", "music-a", False, "", "frame-small")
    assert kit.rpc(DETAIL, request_id="1", **{**detail, "musicId": "music-a"}) == reply
    for changes in ({"name": ""}, {"name": " \u3000"}, {"name": "a" * 9}, {"name": "\U0001f338" * 5}, {"name": "a\nb"},
                    {"comment": "a" * 11}, {"comment": "a\x00"}):
        kit.refused(INVALID, kit.rpc, DETAIL, request_id="2", **{**detail, **changes})
    kit.refused(REFUSED, kit.rpc, DETAIL, request_id="2", **{**detail, "musicId": "music-c"})
    kit.rpc(DETAIL, request_id="3", number=2, name="\U0001f338" * 4, isOpen=True)
    image, _reply = save(kit, number=2)
    row, = kit.snapshot().showcases
    assert (row.name, row.thumbnailAssetId, row.isOpen) == ("\U0001f338" * 4, image, True)


# Sets.

def test_sets_are_saved_applied_renamed_and_deleted(kit):
    kit.rpc(TOP)
    kit.refused(REFUSED, kit.rpc, APPLY, number=1)
    kit.rpc(RENAME, request_id="89", number=2, name="봄")  # The name of an empty set.
    assert [(row.number, row.name, row.isSave) for row in kit.snapshot().showcaseMysets] == [(2, "봄", False)]
    kit.refused(REFUSED, kit.rpc, APPLY, number=2)
    before = kit.snapshot()
    reply = kit.rpc(SAVE_SET, request_id="1", number=2, frameId="frame-small", layoutInfo=FULL)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert [(row.name, row.isSave, row.showcaseFrameId) for row in after.showcaseMysets] == [("봄", True, "frame-small")]
    saved = kit.dump()
    given = kit.rpc(APPLY, number=2)
    assert given.frameId == "frame-small" and kit.dump() == saved and not after.showcases
    assert given.layoutInfo == kit.schema.request_type(SAVE)(layoutInfo=FULL).layoutInfo
    kit.rpc(SAVE_SET, request_id="2", number=1, frameId="frame-wide", layoutInfo=SMALL)
    assert kit.snapshot().showcaseMysets[1].name == "マイセット1"
    for path, fields in ((SAVE_SET, {"number": 6, "frameId": "frame-small", "layoutInfo": SMALL}),
                         (SAVE_SET, {"number": 0, "frameId": "frame-small", "layoutInfo": SMALL}),
                         (SAVE_SET, {"number": 1, "frameId": "frame-small"}),
                         (SAVE_SET, {"number": 1, "frameId": "frame-wide", "layoutInfo": FULL}),
                         (RENAME, {"number": 1, "name": ""}), (RENAME, {"number": 1, "name": "a" * 7}),
                         (RENAME, {"number": 9, "name": "a"}), (DELETE, {"number": 6})):
        kit.refused(INVALID, kit.rpc, path, request_id="906", **fields)
    before = kit.snapshot()
    reply = kit.rpc(DELETE, request_id="3", number=2)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert [row.number for row in reply.commonResponse.deletedData.showcaseMysets] == [2]
    assert kit.rpc(DELETE, request_id="3", number=2) == reply  # The lost reply still names the row.
    kit.rpc(DELETE, request_id="4", number=2)  # And a second wish finds nothing to do.
    assert set(kit.context.document("showcase")["sets"]) == {"1"}
    kit.refused(REFUSED, kit.rpc, APPLY, number=2)


def test_an_imported_case_without_a_layout_is_empty_and_can_be_used(kit):
    """The official User.Get tells the names of cases and sets, but never where the goods stand."""
    def official(tx):
        tx.snapshot.showcases.add(number=3, name="公式", isOpen=True, thumbnailAssetId="official-uuid", musicId="music-a",
                                  showcaseFrameId="frame-wide", hashTagIds=["tag-a"])
        tx.snapshot.showcaseMysets.add(number=4, name="公式", isSave=True, showcaseFrameId="frame-wide")
    kit.mutate(official)
    page = kit.rpc(TOP)
    assert [row.name for row in page.commonResponse.updatedData.showcases] == ["公式"]
    assert page.showcaseInfos[2].HasField("layoutInfo") and not page.showcaseInfos[2].layoutInfo.showcaseToyAssetInfos
    for path, number in ((CHECK, 3), (PREVIEW, 3), (APPLY, 4)):
        kit.refused(REFUSED, kit.rpc, path, number=number)
    upload(kit, "official-uuid")  # The game keeps the old id of the preview.
    kit.rpc(SAVE, request_id="1", number=3, frameId="frame-small", layoutInfo=FULL)
    row, = kit.snapshot().showcases
    assert (row.name, row.thumbnailAssetId) == ("公式", "official-uuid") and kit.rpc(CHECK, number=3)
    kit.rpc(DELETE, request_id="2", number=4)
    assert not kit.snapshot().showcaseMysets


# Pictures.

def test_photos_of_a_case(kit, monkeypatch):
    kit.refused(REFUSED, kit.rpc, CHECK, number=1)
    save(kit)
    kit.rpc(DETAIL, request_id="907", number=1, name="진열장", isOpen=True)
    before = kit.snapshot()
    images = list(kit.rpc(CHECK, number=1).commonResponse.updatedData.user.nextPhotoImageIds)[:2]
    upload(kit, *images)
    request = {"number": 1, "manualCount": 1, "createPhotoParams": [
        {"assetId": images[0], "itemId": FILM, "mainCharacterId": "char-b"}, {"assetId": images[1], "itemId": SECOND}]}
    sent = []
    monkeypatch.setattr("idoly_local.feature_context.FeatureTransaction.emit",
                        lambda self, name, **values: sent.append((name, values)))
    reply = kit.rpc(CREATE, request_id="1", **request)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert {(row.placeName, row.eventName, row.imageType) for row in reply.photos} == {("진열장", "グッズケース", 2)}
    assert [(row.assetId, row.focusCharacterId) for row in reply.photos] == [(images[0], "char-b"), (images[1], "")]
    assert sent == [("photo_shoot", {"count": 2, "character_ids": ()})]  # Goods are not the idol.
    trust = {row.characterId: row.reliability for row in after.characters}
    assert trust["char-b"] == 1 and sum(trust.values()) == 1
    assert kit.rpc(CREATE, request_id="1", **request) == reply and kit.snapshot() == after
    image = reserved(kit)[0]
    upload(kit, image)
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", 20))
    for changes, code, reason in (({"itemId": IDOL_FILM, "mainCharacterId": "char-ai"}, REFUSED, "only for the photo"),
                                  ({"itemId": "item-ink"}, INVALID, "film"), ({"assetId": "x"}, REFUSED, "reserved")):
        shot = {"assetId": image, "itemId": FILM, **changes}
        failure = kit.refused(code, kit.rpc, CREATE, request_id="2", number=1, createPhotoParams=[shot])
        assert reason in failure.details
    shot = {"assetId": image, "itemId": FILM}
    for number, code in ((2, REFUSED), (5, INVALID), (0, INVALID)):
        kit.refused(code, kit.rpc, CREATE, request_id="2", number=number, createPhotoParams=[shot])
        kit.refused(code, kit.rpc, CHECK, number=number)
    kit.rpc(SAVE, request_id="908", number=1, frameId="frame-small", layoutInfo={})
    kit.refused(REFUSED, kit.rpc, CHECK, number=1)


def test_a_full_album_closes_only_the_shooting(kit, monkeypatch):
    monkeypatch.setattr(photo_create, "MAX_PHOTOS", len(kit.snapshot().photos))
    save(kit)
    assert kit.rpc(TOP).showcaseInfos and kit.rpc(PREVIEW, number=1)
    kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CHECK, number=1)


def test_a_new_preview_needs_no_request_after_its_upload(kit, tmp_path):
    kit.refused(REFUSED, kit.rpc, PREVIEW, number=1)
    image, _reply = save(kit)
    kit.rpc(PREVIEW, number=1)
    with server(kit.runtime.photo_pictures, tmp_path) as send:
        for name in (image, image + "_t"):
            status = send("POST", "/" + name, jpeg(fill=b"n"), {"Content-Type": "image/jpeg"})[0]
            assert status == 200 and send("GET", "/" + name)[1] == jpeg(fill=b"n")
    assert image in album(kit.snapshot(), kit.context.document).cases
    kit.reopen()
    assert kit.runtime.photo_pictures.folder.read(image) == jpeg(fill=b"n")
    assert shown(kit).layoutInfo.showcaseToyAssetInfos


# Nobody else is here.

def test_the_gallery_is_empty_and_leads_back(kit):
    kit.rpc(TOP)
    app, saved = kit.application(), kit.snapshot()
    for name, fields in (("GalleryTop", {}), ("SearchFriendRecommendList", {}), ("Get", {"userId": "somebody"}),
                         ("SearchHashtagList", {"hashtagId": "tag-a", "isHead": True})):
        reply = kit.send(app, "/api.Showcase/" + name, **fields)
        assert not reply.showcaseInfos and reply.HasField("commonResponse")
        if name != "Get":
            assert (reply.termInfo.month, reply.termInfo.day, reply.termInfo.hour) == (1, 16, 12)
    assert reply.isEndHashtagSearchList and reply.isAlwaysEmpty  # Otherwise the page would ask on.
    for name in ("Like", "Display"):  # Neither can be reached without a case to look at, and nothing is pretended.
        with pytest.raises(RpcFailure) as failure:
            kit.send(app, "/api.Showcase/" + name, userId="somebody", number=1)
        assert failure.value.code == RpcCode.UNIMPLEMENTED
    assert kit.snapshot() == saved and kit.context.document("showcase") is None
    kit.now += 14 * HOUR
    term = kit.rpc("/api.Showcase/GalleryTop").termInfo
    assert (term.day, term.hour) == (17, 2)


# The document and its way to other devices.

def test_a_foreign_document_is_refused(kit):
    good = {"version": 1, "cases": {"1": {"goods": [], "pieces": []}}, "sets": {}}
    check_showcase(good)
    for changes in ({"version": 2}, {"cases": []}, {"cases": {"6": good["cases"]["1"]}},
                    {"cases": {"0": good["cases"]["1"]}}, {"cases": {"01": good["cases"]["1"]}}, {"sets": {"1": None}},
                    {"sets": {"1": {"goods": []}}},
                    {"cases": {"1": {"goods": [[1, "x", 1]], "pieces": []}}}, {"more": {}}):
        with pytest.raises(ValueError):
            check_showcase({**good, **changes})
        kit.refused(REFUSED, kit.mutate, lambda tx, bad={**good, **changes}: tx.store("showcase", bad))
    for name in good:
        with pytest.raises(ValueError):
            check_showcase({key: value for key, value in good.items() if key != name})


def seen(kit, device, profile="player"):
    """What the game shows of the goods cases after the next start of that device's server."""
    state = State(device.root / "state.db")
    files = PictureFiles(device.root, state, kit.schema, profile)
    files.ask()
    routes = FeatureRoutes(kit.schema, state, profile, kit.master, clock=lambda: kit.now,
                           runtime=RuntimeFacts(photo_pictures=files))

    def ask(path, **fields):
        raw = routes.handle(path, kit.schema.request_type(path)(**fields).SerializeToString(), "1")
        return kit.schema.response_type(path).FromString(raw)

    page = ask(TOP)
    rows = page.commonResponse.updatedData
    pictures = {name: files.folder.read(name) for row in rows.showcases
                for name in (row.thumbnailAssetId, row.thumbnailAssetId + "_t")}
    return {"cases": list(page.showcaseInfos), "rows": list(rows.showcases), "sets": list(rows.showcaseMysets),
            "set": ask(APPLY, number=1), "pictures": pictures}


def test_a_case_and_its_preview_survive_every_way_an_account_travels(kit, tmp_path):
    image, _reply = save(kit)
    kit.rpc(DETAIL, request_id="909", number=1, name="진열장", comment="안녕", musicId="music-a", isOpen=False)
    kit.rpc(SAVE_SET, request_id="910", number=1, frameId="frame-wide", layoutInfo=SMALL)
    upload(kit, image, fill=b"2")
    phone = Device(kit.master.parent)
    first = seen(kit, phone)
    assert first["pictures"] == {image: jpeg(fill=b"2"), image + "_t": jpeg(fill=b"2")}
    assert first["cases"][0].layoutInfo.showcaseToyArrangementInfos and first["rows"][0].name == "진열장"
    assert seen(kit, phone) == first  # A restart.

    path = phone.export()
    with ZipFile(path) as archive:
        assert {f"pictures/{image}.jpg", f"pictures/{image}_t.jpg"} <= set(archive.namelist())
    tablet = Device(tmp_path / "tablet")
    tablet.bring(path, "moved")
    assert seen(kit, tablet, "moved") == first
    phone.run("clone", "copy", source_profile="player", expected_revision=phone.revision("player"))
    assert seen(kit, phone, "copy") == first

    # The case changes, the older ZIP comes back over it, and then the state before that import.
    upload(kit, image, fill=b"3")
    kit.rpc(SAVE, request_id="911", number=1, frameId="frame-wide", layoutInfo=SMALL)
    second = seen(kit, phone)
    assert second["pictures"][image] == jpeg(fill=b"3") and second["cases"] != first["cases"]
    assert seen(kit, phone, "copy") == first
    point = phone.bring(path, "player", replace=True)["restore_point"]["id"]
    assert seen(kit, phone) == first
    phone.run("restore", id=point, expected_revision=phone.revision("player"))
    third = seen(kit, phone)
    # A restore point carries no pictures: the case is as it was, under the preview that the device has now.
    assert {**third, "pictures": 0} == {**second, "pictures": 0} and third["pictures"] == first["pictures"]


def test_a_zip_with_a_layout_that_the_game_cannot_load_replaces_nothing(kit, tmp_path):
    save(kit)
    broken = kit.context.document("showcase")
    broken["cases"]["1"]["pieces"].append(broken["cases"]["1"]["pieces"][0])  # Twice the same number.
    with kit.state.connect() as db:
        db.execute("UPDATE profile_feature_state SET response=? WHERE profile='player' AND feature='showcase'",
                   (encode_feature(broken),))
    phone, tablet = Device(kit.master.parent), Device(tmp_path / "tablet")
    path = phone.export()  # The damaged account itself can still be saved.
    with pytest.raises(AccountError, match="^account_feature_state_invalid$"):
        tablet.bring(path, "moved")
    before = kit.dump()
    with pytest.raises(AccountError, match="^account_feature_state_invalid$"):
        phone.bring(path, "player", replace=True)
    kit.refused(REFUSED, kit.rpc, TOP)
    assert kit.dump() == before


# The original masters.

def _masters():
    source = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not source:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to a directory with the original masters")
    return Path(source)


class Original(Kit):
    """The whole server with the original masters and one account."""

    def __init__(self, root, raw=None, language="ko"):
        self.schema, self.now, self.master, self.media_mode, self.count = schema(), NOON, _masters(), False, 0
        self.state, self.runtime = State(root / "state.db"), RuntimeFacts(language=language)
        if raw is None:
            seed_starter_profile(self.state, self.schema, "player", self.master)
        else:
            self.state.save_snapshot("player", raw, self.schema.fingerprint, starter_version=0)
        self.pictures = self.runtime.photo_pictures = PictureFiles(root, self.state, self.schema, "player")
        self.pictures.ask()
        self.app = Application(self.schema, self.state, FixtureStore(root / "none", self.schema), "player",
                               master_dir=self.master, runtime=self.runtime)
        self.context = self.app.features.context
        self.context.now_ms = lambda: self.now

    def ask(self, path, **fields):
        """Send a request as the game does. Every changed row must be in the reply."""
        self.count += 1
        before = self.snapshot()
        reply = self.send(self.app, path, str(self.count), **fields)
        assert_reply_covers_changes(before, self.snapshot(), reply)
        return reply

    def clear_areas(self, count):
        def clear(tx):
            for area in tx.context.catalog.main_areas()[:count]:
                if all(row.areaId != area["id"] for row in tx.snapshot.areas):
                    tx.snapshot.areas.add(areaId=area["id"], clearQuestCount=len(area["questIds"]), lastClearedTime=1)
                known = {row.questId for row in tx.snapshot.quests}
                for quest in area["questIds"]:
                    if quest not in known:
                        tx.snapshot.quests.add(questId=quest, lastClearedTime=1)
        self.context.mutate(LOGIN, b"", clear)


def _play(server):
    """Everything that a player can do with one case, on the original masters."""
    with pytest.raises(RpcFailure):
        server.ask(TOP)
    server.clear_areas(12)
    server.ask(LOGIN)
    home = server.ask(HOME)
    assert list(home.unlockedShowcaseNumbers) == [1, 2, 3, 4, 5] and list(home.showcaseToyShopIds) == [SHOP]
    page = server.ask(TOP)
    assert len(page.showcaseInfos) == 5 and len(page.frameInfos) == 4 and len(page.showcaseMusicIds) == 80
    assert next(row.step for row in server.snapshot().tutorials if row.tutorialType == 43) == 1
    listing = server.ask(ITEMS, shopId=SHOP).shopItems
    assert len(listing) == 995 and all(row.name.strip() and row.leftCount <= COPIES for row in listing)
    toys = server.context.catalog.ids("ShowcaseToy")
    floor = next(row for row in toys.values() if row["putTypes"] == [1] and row["photoShootingCharacterIds"])
    wall = next(row for row in toys.values() if row["putTypes"] == [2])
    for goods in (floor, wall):
        assert server.ask(BUY, shopItemId="shop_item_" + goods["id"]).rewards[0].resourceId == goods["id"]
    image = page.commonResponse.updatedData.user.nextPhotoImageIds[0]
    upload(server, image)
    server.ask(SAVE, number=1, frameId="frame-003", assetId=image, layoutInfo=layout((floor["id"], 0), (wall["id"], 2)))
    server.ask(DETAIL, number=1, name="케이스", musicId="music-hsm-001", isOpen=True)
    tags = server.snapshot().showcases[0].hashTagIds
    assert tags and set(tags) <= {*floor["hashTagIds"], *wall["hashTagIds"]}
    images = list(server.ask(CHECK, number=1).commonResponse.updatedData.user.nextPhotoImageIds)[:1]
    upload(server, *images)
    server.context.mutate(LOGIN, b"", lambda tx: tx.snapshot.items.add(itemId="item-photo_shooting-02", amount=1))
    photo, = server.ask(CREATE, number=1, createPhotoParams=[{
        "assetId": images[0], "itemId": "item-photo_shooting-02",
        "mainCharacterId": floor["photoShootingCharacterIds"][0]}]).photos
    assert photo.placeName == "케이스" and photo.focusCharacterId in floor["photoShootingCharacterIds"]
    urls = server.send(server.app, URLS, type=3, assetIds=[image, images[0]]).urlList
    assert {row.assetId: row.origUrl for row in urls} == {name: picture_urls(name)[0] for name in (image, images[0])}
    server.ask(LOGIN)
    assert len(server.ask(TOP).showcaseInfos[0].layoutInfo.showcaseToyArrangementInfos) == 2


def test_a_local_account_with_the_original_masters(tmp_path):
    _play(Original(tmp_path))


def test_the_goods_case_over_the_real_connections(tmp_path, request):
    """The game asks over gRPC and uploads over HTTP. The list of all goods is the largest reply of this feature."""
    account = Original(tmp_path)
    account.clear_areas(12)
    token, _profile = account.state.login("player")
    number = iter(range(1, 100))
    listener = create_server(account.app, port=0).start()
    request.addfinalizer(listener.stop)
    with server(account.pictures, tmp_path) as pictures, grpc.insecure_channel(
            f"127.0.0.1:{listener.port}") as channel:
        def ask(path, **fields):
            call = channel.unary_unary(path, request_serializer=codec.encode, response_deserializer=codec.decode)
            raw = call(account.schema.request_type(path)(**fields).SerializeToString(), timeout=30, metadata=(
                ("x-auth-token", token), ("x-app-request-id", str(next(number)))))
            return account.schema.response_type(path).FromString(raw)

        image = ask(TOP).commonResponse.updatedData.user.nextPhotoImageIds[0]
        goods = ask(ITEMS, shopId=SHOP).shopItems
        assert len(goods) == 995
        ask(BUY, shopItemId=goods[0].id)
        kind = goods[0].id.removeprefix("shop_item_")
        for name in (image, image + "_t"):
            assert pictures("POST", "/" + name, jpeg(), {"Content-Type": "image/jpeg"})[0] == 200
        ask(SAVE, number=5, frameId="frame-001", assetId=image, layoutInfo=layout((kind, 0)))
        with pytest.raises(grpc.RpcError) as failure:
            ask(SAVE, number=5, frameId="frame-001", layoutInfo=layout((kind, 0), (kind, 0)))
        assert failure.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        assert len(ask(TOP).showcaseInfos[4].layoutInfo.showcaseToyArrangementInfos) == 1


@pytest.mark.parametrize("name", ("1.bin", "2.bin", "3.bin", "4.bin"))
def test_an_imported_official_account_with_the_original_masters(tmp_path, name):
    folder = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to a directory with decoded official User.Get files")
    raw = (Path(folder) / name).read_bytes()
    server = Original(tmp_path, raw)
    before = server.snapshot()
    _play(server)
    after = server.snapshot()
    kept = {row.showcaseToyId: row.amount for row in after.showcaseToys}
    assert all(kept[row.showcaseToyId] >= row.amount for row in before.showcaseToys)  # Its goods stay and can be used.
    assert after.showcaseLike.rewardLikeCount == before.showcaseLike.rewardLikeCount


def test_every_original_kind_of_goods_can_be_taken(tmp_path):
    server = Original(tmp_path)
    grants = server.context.grants

    def take(tx):
        for goods in tx.context.catalog.rows("ShowcaseToy"):
            resource, = grants.resources("rd_auto;showcase_toy;" + goods["id"] + ";1")
            grants.grant(tx, [resource])
            assert set(goods["putTypes"]) <= {1, 2} and goods["putTypes"]
    server.context.mutate(LOGIN, b"", take)
    assert len(server.snapshot().showcaseToys) == 995


def test_the_names_of_the_goods_are_those_of_the_language_packs(tmp_path):
    archive = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not archive:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned ServerData.zip")
    pytest.importorskip("sqlcipher3")
    from idoly_local.master_build import _sqlcipher_driver
    from idoly_local.master_translation_build import read_master_rows
    driver, _version = _sqlcipher_driver()
    with ZipFile(archive) as data:
        for language in ("ko", "en"):
            tag = json.loads(data.read(f"data/original-master/languages/{language}/master-tag.json"))
            pack = next(row for row in tag["masterTagPacks"] if row["type"] == "ShowcaseToy")
            (tmp_path / pack["fileName"]).write_bytes(
                data.read("data/original-master/assets/master/" + pack["fileName"]))
            names = {row["id"]: row["name"] for row in read_master_rows(schema(), driver, tmp_path, pack)}
            feature = Showcases(Original(tmp_path / language, language=language).context)
            assert feature._toy_names() == names and len(names) == 995
