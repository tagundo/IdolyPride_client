"""Saved photos: scenes, films, reserved picture ids, tutorials and the media account."""
from collections import Counter
import json
import os
from pathlib import Path
import random
import re

import pytest

from feature_kit import NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters, schema
from photo_kit import jpeg, photo_kit, pictures, upload

from idoly_local import account_manager, feature_routes, photo_create
from idoly_local.account_manager import AccountError, AccountManager
from idoly_local.feature_context import Feature
from idoly_local.feature_routes import FeatureRoutes
from idoly_local.photo_create import MAX_PHOTOS, QUALITIES, RARITY_WEIGHTS, STATED_QUALITY, PhotoCreation, Scene, Shot
from idoly_local.photo_store import SHOOTING_RESERVE
from idoly_local.restored_master_data import MASTER_VERSION
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure

LIST, CHECK, CREATE = "/api.Photo/ListShooting", "/api.Photo/CheckShooting", "/api.Photo/CreateShootings"
POSE_CHECK, POSE_CREATE = "/api.Photo/CheckExpressionShooting", "/api.Photo/CreateExpressionShootings"
TUTORIAL, HOME, LOGIN = "/api.Tutorial/CreateShooting", "/api.Home/Enter", "/api.Home/Login"
FILM, SECOND, IDOL_FILM = "item-photo_shooting-01", "item-photo_shooting-02", "item-photo_shooting-08-character_only-01"
STATED, LEVEL = "item-photo_shooting-09-25-0318", "item-photo_shooting_level_change-01"
LIVE = {"actionType": 3, "photoMusicId": "music-a", "photoStageId": "stage-a", "characterIds": ["char-a", "char-b"],
        "costumeIds": ["cos-a-day", "cos-b-day"], "hairIds": ["hair-a-day", "hair-b-day"]}
POSE = {"photoExpressionId": "expression-a", "characterId": "char-a", "costumeId": "cos-a-day", "hairId": "hair-a-day"}


def mission(identity, category, kind, *targets):
    return {"id": identity, "categoryType": category, "missionType": kind, "targetIds": list(targets),
            "viewConditionId": "", "eventMissionId": "", "companyEnjoyCharacterId": "",
            "companyEnjoyCharacterMissionCategoryType": 0, "companyTrustMissionCategoryType": 0,
            "progresses": [{"threshold": "3", "rewardSetId": "rd_auto;gold;;100"}]}


def tables(**changes):
    small = masters()
    film = {"value": 1, "salePrice": 0, "description": "", "isPhotoShootingCharacterOnly": False}
    lock = [{"managerLevel": {"levelGte": 1, "levelLte": 0}}]
    scene = {"stageId": "place-a", "costumeTypeIds": [], "impossibleShootingCharacterIds": [],
             "viewConditionId": "", "unlockConditionId": ""}
    return {
        "Setting": [small["Setting"][0] | {"tutorialPhotoShootingItemId": FILM, "tutorialPhotoShootingStageId": "stage-a",
                                           "tutorialPhotoShootingCharacterIds": ["char-b"]}],
        "Item": small["Item"] + [
            film | {"id": FILM, "type": 11}, film | {"id": SECOND, "type": 11, "value": 2},
            film | {"id": STATED, "type": 11, "value": 9}, film | {"id": LEVEL, "type": 13, "value": 5},
            film | {"id": IDOL_FILM, "type": 11, "value": 8, "isPhotoShootingCharacterOnly": True},
            film | {"id": "item-ink", "type": 15}],
        "Character": small["Character"] + [{"id": "char-ai", "type": 1}],
        "Hair": [row | {"wearableCostumeIds": [], "notWearableCostumeIds": []} for row in small["Hair"]],
        "ManagerLevel": [row | {"maxPhotoReportLevel": max(10, row["level"] // 5 * 5)} for row in small["ManagerLevel"]],
        "Condition": [{"id": "cd-open", "settings": lock},
                      {"id": "cd-later", "settings": [{"managerLevel": {"levelGte": 9, "levelLte": 0}}]},
                      {"id": "cd-tutorial", "settings": [{"tutorialStep": {"tutorialType": 2, "stepGte": 1, "stepLte": 0}}]},
                      {"id": "cd-80", "settings": [{"managerLevel": {"levelGte": 20, "levelLte": 0}}]}],
        "FunctionLock": [{"type": kind, "unlockConditionId": "cd-open"} for kind in (16, 47, 49)],
        "Tutorial": [{"type": kind, "stepInfo": [{"step": 1}]} for kind in (2, 46, 48)],
        "Mission": [mission("ms-photo-manager_level_achievement-80", 6, 4, "cd-80"), mission("ms-daily-photo", 1, 33),
                    mission("ms-photo-total", 3, 34)],
        "PhotoActivity": [scene | {"id": "activity-a", "type": 1, "name": "カフェ"},
                          scene | {"id": "activity-b", "type": 2, "name": "岩盤浴", "unlockConditionId": "cd-later"}],
        "PhotoQuestMusic": [{"id": "music-a", "name": "曲", "viewConditionId": "", "unlockConditionId": ""},
                            {"id": "music-b", "name": "曲2", "viewConditionId": "", "unlockConditionId": "cd-tutorial"},
                            {"id": "music-c", "name": "曲3", "viewConditionId": "cd-later", "unlockConditionId": ""},
                            {"id": "music-mv", "name": "青春", "viewConditionId": "", "unlockConditionId": ""}],
        "Music": [{"id": "music-" + name, "mvAssetId": "movie" if name == "mv" else ""} for name in ("a", "b", "c", "mv")],
        "PhotoQuestStage": [{"id": "stage-a", "name": "Rapture\n渋谷", "viewConditionId": "", "unlockConditionId": ""}],
        "PhotoExpression": [scene | {"id": "expression-a", "name": "リビング", "characterAmountArray": [1]}],
        "Stage": [{"id": "place-a", "assetId": "place", "name": "場所"}],
        "PhotoExpressionStagePosition": [{"stageId": "place-a", "number": 1, "initialPhotoPoseId": "photo-pose-1"},
                                         {"stageId": "elsewhere", "number": 1, "initialPhotoPoseId": "photo-pose-3"}],
        "PhotoPose": [{"id": f"photo-pose-{number}"} for number in (1, 2, 3)],
        "Reward": small["Reward"] + [{"id": "rd-photo_expression-start", "resources": [
            {"resourceType": 34, "resourceId": "photo-pose-2", "amount": 1},
            {"resourceType": 34, "resourceId": "photo-pose-of-another-master", "amount": 1}]}],
        **changes}


def films(snapshot):
    snapshot.tutorials.add(tutorialType=2, step=1)
    for item, amount in ((FILM, 30), (SECOND, 5), (STATED, 1), (LEVEL, 1), (IDOL_FILM, 1), ("item-ink", 9)):
        snapshot.items.add(itemId=item, amount=amount)
    snapshot.photos.add(photoId="old", assetId="old-image", imageType=2, name="old").MergeFromString(UNKNOWN)


@pytest.fixture
def kit(tmp_path):
    return photo_kit(tmp_path / "server", tables=tables(), edit=films)


def reserve(kit, path=CHECK, **request):
    """Ask for the scene as the client does and return the ids of the next pictures."""
    return list(kit.rpc(path, **(request or LIVE)).commonResponse.updatedData.user.nextPhotoImageIds)


def shots(images, film=FILM, idol="char-a"):
    return [{"photoImageId": image, "itemId": film, "mainCharacterId": idol} for image in images]


def shoot(kit, *films, request_id="1", idol="char-a", **changes):
    images = reserve(kit)[:len(films)]
    upload(kit, *images)
    rows = [row for image, film in zip(images, films) for row in shots([image], film, idol)]
    return kit.rpc(CREATE, request_id=request_id, **{**LIVE, "createShootingParams": rows, **changes})


# Scenes of the ordinary account.

def test_the_lists_follow_the_original_conditions_and_the_home_reply_repeats_them(kit):
    reply = kit.rpc(LIST)
    assert [(row.photoActivityId, row.isUnlocked) for row in reply.activities] == [("activity-a", True), ("activity-b", False)]
    assert [(row.musicId, row.isUnlocked) for row in reply.musics] == [
        ("music-a", True), ("music-b", True), ("music-mv", True)]
    assert [row.photoExpressionId for row in reply.expressions] == ["expression-a"]
    home = kit.schema.response_type(HOME)()
    home.photoMusics.add(musicId="stale")
    PhotoCreation.fill_home(creation(kit), home, kit.snapshot())
    for mine, theirs in (("activities", "photoActivities"), ("musics", "photoMusics"), ("stages", "photoStages"),
                         ("expressions", "photoExpressions")):
        assert list(getattr(home, theirs)) == list(getattr(reply, mine)) != []


def test_the_first_list_brings_the_poses_of_the_start_and_of_each_place_once(kit):
    before = kit.snapshot()
    reply = kit.rpc(LIST)  # The game does not name this request, so a repeated one is a new one.
    assert [row.photoPoseId for row in reply.commonResponse.updatedData.photoPoses] == ["photo-pose-2", "photo-pose-1"]
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    saved = kit.dump()
    assert kit.rpc(LIST) == reply and kit.dump() == saved, "A client that missed the first reply gets the poses again"


def test_an_account_with_poses_keeps_them(tmp_path):
    """An official account may lack a pose of the start reward; only the poses of the places matter."""
    kit = photo_kit(tmp_path, tables=tables(), edit=lambda snapshot: snapshot.photoPoses.add(photoPoseId="photo-pose-1"))
    before = kit.snapshot()
    assert [row.photoPoseId for row in kit.rpc(LIST).commonResponse.updatedData.photoPoses] == ["photo-pose-1"]
    assert kit.snapshot().photoPoses == before.photoPoses


def test_a_check_sends_twenty_ids_and_keeps_them(kit):
    before = kit.snapshot()
    reply = kit.rpc(CHECK, **LIVE)
    images = list(reply.commonResponse.updatedData.user.nextPhotoImageIds)
    assert len(set(images)) == 20
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    saved = kit.dump()
    assert reserve(kit) == reserve(kit, POSE_CHECK, **POSE) == images and kit.dump() == saved
    kit.reopen()
    assert reserve(kit) == images


@pytest.mark.parametrize("change,code", (
    ({"photoMusicId": "music-c"}, RpcCode.FAILED_PRECONDITION), ({"photoMusicId": "nope"}, RpcCode.INVALID_ARGUMENT),
    ({"characterIds": ["char-new", "char-b"]}, RpcCode.PERMISSION_DENIED),
    ({"costumeIds": ["cos-b-day", "cos-b-day"]}, RpcCode.INVALID_ARGUMENT),
    ({"actionType": 2, "photoActivityId": "activity-b"}, RpcCode.FAILED_PRECONDITION)))
def test_a_closed_or_wrong_scene_changes_nothing(kit, change, code):
    images = reserve(kit)
    upload(kit, images[0])
    kit.refused(code, kit.rpc, CHECK, **{**LIVE, **change})
    kit.refused(code, kit.rpc, CREATE, request_id="1", **{**LIVE, **change, "createShootingParams": shots(images[:1])})


def lending(tmp_path, **changes):
    """Scenes for swimsuits, which nobody owns. Idol "a" has two of them in the masters, and a casual outfit."""
    small = masters()
    outfit = lambda name, kind, order: {"id": f"cos-a-{name}", "characterId": "char-a", "costumeTypeId": kind,
                                        "defaultHairId": f"hair-a-{name}", "order": order}
    rows = tables()
    scene = {"costumeTypeIds": ["swim"], "forceCostumeTypeId": "swim"}
    return photo_kit(tmp_path, edit=films, tables=rows | {
        "Costume": [row | {"costumeTypeId": "idol", "order": 1} for row in small["Costume"]] + [
            outfit("swim-1", "swim", 5), outfit("swim-2", "swim", 9), outfit("casual", "casual", 2)],
        "Hair": rows["Hair"] + [{"id": f"hair-a-{name}", "characterId": "char-a", "wearableCostumeIds": [],
                                 "notWearableCostumeIds": []} for name in ("swim-1", "swim-2", "casual")],
        "PhotoActivity": [rows["PhotoActivity"][0] | scene | changes],
        "PhotoExpression": [rows["PhotoExpression"][0] | scene | changes]})


JOB = {"actionType": 1, "photoActivityId": "activity-a"}
PLACE = {"photoExpressionId": "expression-a"}


def worn(*outfits):
    return {name: list(values) for name, values in zip(("characterIds", "costumeIds", "hairIds"), zip(*outfits))}


LENT, OTHER, OWN_HAIR = (("char-a", "cos-a-swim-1", "hair-a-swim-1"), ("char-a", "cos-a-swim-2", "hair-a-swim-2"),
                         ("char-a", "cos-a-swim-1", "hair-a-day"))


@pytest.mark.parametrize("path,create,scene,rows", (
    (CHECK, CREATE, JOB, "createShootingParams"), (POSE_CHECK, POSE_CREATE, PLACE, "createExpressionShootingParams")))
@pytest.mark.parametrize("outfit", (LENT, OTHER, OWN_HAIR))
def test_a_scene_lends_an_outfit_of_its_type_and_the_account_keeps_nothing(tmp_path, path, create, scene, rows, outfit):
    """The game does so for an idol who owns none that fits. Which one is first depends on the menu order."""
    kit = lending(tmp_path)
    request = {**scene, **worn(outfit)}
    images = reserve(kit, path, **request)
    upload(kit, images[0])
    before = kit.snapshot()
    photo, = kit.rpc(create, request_id="1", **request, **{rows: shots(images[:1])}).photos
    assert photo.focusCharacterId == "char-a"
    assert (kit.snapshot().costumes, kit.snapshot().hairs) == (before.costumes, before.hairs)


@pytest.mark.parametrize("outfit,changes,code", (
    (("char-a", "cos-a-casual", "hair-a-casual"), {}, RpcCode.PERMISSION_DENIED),
    (("char-a", "cos-a-swim-1", "hair-a-swim-2"), {}, RpcCode.PERMISSION_DENIED),
    (("char-a", "cos-a-day", "hair-a-swim-1"), {}, RpcCode.PERMISSION_DENIED),
    (("char-b", "cos-a-swim-1", "hair-a-swim-1"), {}, RpcCode.INVALID_ARGUMENT),
    (("char-new", "cos-a-swim-1", "hair-a-swim-1"), {}, RpcCode.PERMISSION_DENIED),
    (("char-a", "cos-a-day", "hair-a-day"), {}, RpcCode.INVALID_ARGUMENT),  # Owned, but wrong for the scene.
    (LENT, {"impossibleShootingCharacterIds": ["char-a"]}, RpcCode.INVALID_ARGUMENT),
    (LENT, {"forceCostumeTypeId": ""}, RpcCode.PERMISSION_DENIED),
    (LENT, {"forceCostumeTypeId": "casual"}, RpcCode.PERMISSION_DENIED)))
def test_no_other_outfit_is_lent(tmp_path, outfit, changes, code):
    kit = lending(tmp_path, **changes)
    reserve(kit)
    for path, scene in ((CHECK, JOB), (POSE_CHECK, PLACE)):
        kit.refused(code, kit.rpc, path, **scene, **worn(outfit))
    kit.refused(RpcCode.PERMISSION_DENIED, kit.rpc, CHECK, **{**LIVE, **worn(LENT)})  # A live lends nothing.


def test_a_standby_idol_may_also_wear_a_lent_outfit(tmp_path):
    kit = lending(tmp_path)
    own = ("char-b", "cos-b-day", "hair-b-day")
    kit.mutate(lambda tx: tx.snapshot.costumes.add(costumeId="cos-a-swim-2"))
    kit.mutate(lambda tx: tx.snapshot.hairs.add(hairId="hair-a-swim-2"))
    assert len(reserve(kit, POSE_CHECK, **PLACE, **worn(OTHER, LENT))) == 20
    assert len(reserve(kit, POSE_CHECK, **PLACE, **worn(LENT, own))) == 20


def test_locked_functions_stay_closed(tmp_path):
    kit = photo_kit(tmp_path, tables=tables(FunctionLock=[
        {"type": kind, "unlockConditionId": "cd-later"} for kind in (16, 47, 49)]), edit=films)
    for path, request in ((CHECK, LIVE), (POSE_CHECK, POSE), ("/api.PhotoPanorama/CheckShooting", {})):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, **request)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TUTORIAL, request_id="1", photoImageId="x")
    assert not kit.rpc(LIST).commonResponse.updatedData.photoPoses


# A new photo.

def test_five_kinds_of_film_become_five_photos(kit):
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", 17))
    kit.mutate(lambda tx: tx.snapshot.characters.add(characterId="char-ai", activityLevel=1))
    images = reserve(kit)
    upload(kit, *images[:5])
    before = kit.snapshot()
    rows = [row for image, (film, idol) in zip(images, ((FILM, "char-a"), (SECOND, "char-b"), (STATED, "char-b"),
                                                         (LEVEL, "char-b"), (IDOL_FILM, "char-ai")))
            for row in shots([image], film, idol)]
    reply = kit.rpc(CREATE, request_id="7", **LIVE, createShootingParams=rows, manualCount=3)
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert list(after.photos)[0] == before.photos[0] and list(after.photos)[1:] == list(reply.photos)
    assert not reply.isGift and [row.assetId for row in reply.photos] == images[:5]
    for photo in reply.photos:
        assert (photo.imageType, photo.name, photo.placeName, photo.eventName, photo.rerollable, photo.locked,
                photo.shootingTime) == (2, "Tester", "Rapture渋谷", "ライブ", True, False, NOON)
    assert len({photo.photoId for photo in after.photos}) == 6
    film, second, stated, level, idol = reply.photos
    assert QUALITIES[1][0] <= film.level <= QUALITIES[1][1] and QUALITIES[2][0] <= second.level <= QUALITIES[2][1]
    assert (stated.rarity, stated.level) == (5, 160) and level.level == 15
    assert (idol.rarity, idol.level, list(idol.characterIds), idol.focusCharacterId) == (5, 150, ["char-ai"], "char-ai")
    assert not any(photo.characterIds for photo in list(reply.photos)[:4])
    amounts = {row.itemId: row.amount for row in after.items}
    assert [amounts[name] for name in (FILM, SECOND, STATED, LEVEL, IDOL_FILM)] == [29, 4, 0, 0, 0]
    trust = {row.characterId: row.reliability for row in after.characters if row.reliability}
    assert trust == {"char-a": 1, "char-b": 3, "char-ai": 1}
    assert after.totalCount.photoShootCount == before.totalCount.photoShootCount + 5
    left = list(after.user.nextPhotoImageIds)
    assert left[:15] == images[5:] and len(set(left)) == 20 and not set(left) & set(images[:5])
    assert list(reply.commonResponse.updatedData.user.nextPhotoImageIds) == left


def test_an_idol_photo_opens_its_skill_at_the_level_of_its_mission(kit):
    kit.mutate(lambda tx: tx.snapshot.characters.add(characterId="char-ai", activityLevel=1))
    photo, = shoot(kit, IDOL_FILM, idol="char-ai").photos
    skill = photo.abilities[0]
    assert not skill.isAvailable
    assert skill.missionId == "ms-photo-manager_level_achievement-80"
    assert all(row.isAvailable and not row.missionId for row in list(photo.abilities)[1:])
    login = lambda number: kit.schema.response_type(LOGIN).FromString(kit.routes.handle(LOGIN, b"", number))
    assert not login("5").commonResponse.updatedData.photos
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "managerLevel", 20))
    sent, = login("6").commonResponse.updatedData.photos
    assert sent.photoId == photo.photoId and sent.abilities[0].isAvailable
    assert not login("7").commonResponse.updatedData.photos


def test_photo_missions_count_every_photo(kit):
    sent = shoot(kit, FILM, FILM).commonResponse.updatedData.missions
    assert {row.missionId: row.progress for row in sent} == {"ms-daily-photo": 2, "ms-photo-total": 2}
    shoot(kit, FILM, request_id="2")
    assert {row.missionId: row.progress for row in kit.snapshot().missions}["ms-daily-photo"] == 3


def test_a_lost_reply_is_repeated_and_never_shoots_twice(kit):
    images = reserve(kit)
    upload(kit, images[0])
    request = {**LIVE, "createShootingParams": shots(images[:1])}
    first = kit.rpc(CREATE, request_id="9", **request)
    saved = kit.dump()
    folder = kit.runtime.photo_pictures.folder
    for name in (images[0], images[0] + "_t"):
        os.replace(folder.saved(name), folder.incoming / (name + ".jpg"))  # The first try ended before the move.
    kit.reopen()
    assert kit.rpc(CREATE, request_id="9", **request) == first and kit.dump() == saved
    assert folder.saved(images[0]) and not folder.waiting()
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, CREATE, request_id="9", **{**request, "manualCount": 1})
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="10", **request)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, CREATE, **request)


def test_both_files_of_every_shot_must_be_there_first(kit):
    images = reserve(kit)
    files = kit.runtime.photo_pictures
    upload(kit, images[0])
    request = {**LIVE, "createShootingParams": shots(images[:2])}
    for name in (None, images[1]):
        if name is not None:
            assert files.receive(name, jpeg())[0] == 200
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="1", **request)
    assert files.receive(images[1] + "_t", jpeg())[0] == 200
    assert len(kit.rpc(CREATE, request_id="1", **request).photos) == 2


@pytest.mark.parametrize("rows,code", (
    (lambda images: [], RpcCode.INVALID_ARGUMENT),
    (lambda images: shots([images[0], images[0]]), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(images[:20] + ["x"]), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(["old-image"]), RpcCode.FAILED_PRECONDITION),
    (lambda images: shots(images[:1], ""), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(images[:1], "nope"), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(images[:1], "item-ink"), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(images[:1], idol="char-zzz"), RpcCode.INVALID_ARGUMENT),
    (lambda images: shots(images[:1], IDOL_FILM), RpcCode.FAILED_PRECONDITION),  # No idol photo of char-a exists.
    (lambda images: shots(images[:2], STATED), RpcCode.FAILED_PRECONDITION)))  # Only one such film is left.
def test_a_wrong_shot_costs_nothing(kit, rows, code):
    images = reserve(kit)
    upload(kit, *images)
    kit.refused(code, kit.rpc, CREATE, request_id="1", **LIVE, createShootingParams=rows(images))
    assert len(kit.runtime.photo_pictures.folder.waiting()) == 40, "The uploads stay for the next try"


def test_an_expired_film_does_not_count_and_the_first_to_expire_is_used(tmp_path):
    def edit(snapshot):
        snapshot.items.add(itemId=FILM, amount=1, expiredTime=NOON - 1)
        snapshot.items.add(itemId=FILM, amount=1)
        snapshot.items.add(itemId=FILM, amount=1, expiredTime=NOON + 1)
    kit = photo_kit(tmp_path, tables=tables(), edit=edit)
    shoot(kit, FILM)
    assert [row.amount for row in kit.snapshot().items] == [1, 1, 0]
    shoot(kit, FILM, request_id="2")
    images = reserve(kit)
    upload(kit, images[0])
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="3", **LIVE, createShootingParams=shots(images[:1]))


def test_a_shot_without_an_idol_belongs_to_the_first_one_and_a_movie_to_nobody(kit):
    photo, = shoot(kit, FILM, idol="").photos
    assert photo.focusCharacterId == "char-a"
    movie = {"actionType": 3, "photoMusicId": "music-mv"}
    images = reserve(kit, CHECK, **movie)
    upload(kit, images[0])
    before = [row.reliability for row in kit.snapshot().characters]
    photo, = kit.rpc(CREATE, request_id="2", **movie, createShootingParams=shots(images[:1], idol="")).photos
    assert (photo.focusCharacterId, photo.placeName, photo.eventName) == ("", "青春", "ライブ")
    assert [row.reliability for row in kit.snapshot().characters] == before


@pytest.mark.parametrize("path,check,request_,rows,place,event", (
    (CREATE, CHECK, {"actionType": 1, "photoActivityId": "activity-a", **{key: LIVE[key][:1] for key in (
        "characterIds", "costumeIds", "hairIds")}}, "createShootingParams", "カフェ", "お仕事"),
    (POSE_CREATE, POSE_CHECK, POSE, "createExpressionShootingParams", "リビング", "ポーズ撮影")))
def test_the_other_scenes_name_their_photos(kit, path, check, request_, rows, place, event):
    images = reserve(kit, check, **request_)
    upload(kit, images[0])
    photo, = kit.rpc(path, request_id="1", **request_, **{rows: shots(images[:1])}).photos
    assert (photo.placeName, photo.eventName, photo.focusCharacterId) == (place, event, "char-a")


def test_a_full_album_is_refused_before_the_scene_and_before_the_photo(kit, monkeypatch):
    images = reserve(kit)
    upload(kit, *images[:2])
    monkeypatch.setattr(photo_create, "MAX_PHOTOS", 20)
    kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CHECK, **LIVE)
    assert kit.rpc(LIST).musics, "The window itself still opens"
    monkeypatch.setattr(photo_create, "MAX_PHOTOS", 2)
    kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CREATE, request_id="1", **LIVE, createShootingParams=shots(images[:2]))
    assert len(kit.rpc(CREATE, request_id="1", **LIVE, createShootingParams=shots(images[:1])).photos) == 1
    assert MAX_PHOTOS > 1600, "More than the largest original album"


def test_shooting_stops_while_the_pictures_still_fit_into_an_account_zip(kit, monkeypatch):
    """An album that is too large for a ZIP could never be backed up again, and no route deletes a photo."""
    assert SHOOTING_RESERVE >= 20 * 1024 * 1024, "More than the twenty shots of a scene usually take"
    folder = kit.runtime.photo_pictures.folder
    one = 2 * len(jpeg())
    shoot(kit, FILM, FILM)
    (folder.path / "of-another-account.jpg").write_bytes(b"x" * 10 * one)  # Its photo is not in this account.

    def limits(size, reserve):
        monkeypatch.setattr(photo_create, "MAX_PICTURES", size)
        monkeypatch.setattr(photo_create, "SHOOTING_RESERVE", reserve)
        monkeypatch.setattr(account_manager, "MAX_PICTURES", size)

    limits(4 * one, 2 * one)
    images = reserve(kit)
    upload(kit, *images[:3])
    limits(4 * one - 1, 2 * one)
    for path, scene in ((CHECK, LIVE), (POSE_CHECK, POSE)):
        kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, path, **scene)
    assert kit.rpc(LIST).musics, "The window itself still opens"
    limits(4 * one, 2 * one)
    rows = lambda count: {**LIVE, "createShootingParams": shots(images[:count])}
    kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, CREATE, request_id="8", **rows(3))  # Larger than expected.
    kit.rpc(CREATE, request_id="8", **rows(2))
    manager = AccountManager(kit.master.parent, schema=kit.schema)
    account = lambda: next(row for row in manager.command("accounts_status", {})["status"]["accounts"]
                           if row["profile"] == "player")
    export = lambda: manager.command("accounts_export", {"mode": "normal", "profile": "player",
                                                         "expected_revision": account()["revision"]})
    assert export()["bytes"] > 4 * one, "The full album is still exportable"
    limits(4 * one - 1, 0)
    with pytest.raises(AccountError, match="^account_pictures_too_large$"):
        export()


def test_an_error_while_saving_leaves_the_account_and_the_uploads(kit, monkeypatch):
    images = reserve(kit)
    upload(kit, images[0])
    before = kit.dump()

    def broken(*_args):
        raise ValueError("no")
    monkeypatch.setattr(PhotoCreation, "_trust", staticmethod(broken))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, CREATE, request_id="1", **LIVE, createShootingParams=shots(images[:1]))
    monkeypatch.undo()
    assert kit.dump() == before
    assert kit.rpc(CREATE, request_id="1", **LIVE, createShootingParams=shots(images[:1])).photos


# Reserved ids never come back.

def test_another_account_in_the_slot_gets_new_ids_once(kit):
    old = reserve(kit)
    kit.runtime.photo_pictures.folder.renew()  # As after a clone, an import or a restore.
    new = reserve(kit)
    assert not set(old) & set(new) and len(new) == 20 and reserve(kit) == new


def test_an_imported_account_gets_new_ids_and_a_used_picture_is_never_reserved_again(tmp_path):
    def edit(snapshot):
        snapshot.user.nextPhotoImageIds.extend(["official-1", "official-1", "", "a/b"])
    kit = photo_kit(tmp_path, tables=tables(), edit=edit, starter_version=0)
    images = reserve(kit)
    assert len(images) == 20 and not any(image.startswith("official") for image in images)
    folder = kit.runtime.photo_pictures.folder
    folder.put(images[3], jpeg())
    folder.finish([images[3]])
    renewed = reserve(kit)
    assert images[3] not in renewed and renewed[:19] == images[:3] + images[4:]


# Tutorials and the game client.

def test_nothing_is_open_until_the_client_can_save(tmp_path):
    kit = photo_kit(tmp_path, tables=tables(), edit=films, asked=False)
    for path, request in ((LIST, {}), (CHECK, LIVE), (CREATE, LIVE), (TUTORIAL, {})):
        assert kit.routes.handle(path, kit.schema.request_type(path)(**request).SerializeToString(), "1") is None
    home = kit.schema.response_type(HOME)()
    creation(kit).fill_home(home, kit.snapshot())
    assert not home.photoMusics and creation(kit).tutorials == frozenset()
    kit.runtime.photo_pictures.ask()
    assert kit.rpc(LIST).musics and creation(kit).tutorials == {2, 46, 48}


def test_a_server_without_picture_files_hides_the_photo_missions(tmp_path):
    kit = Kit(tmp_path, tables=tables())
    assert creation(kit).emits == frozenset() == creation(kit).tutorials
    assert kit.routes.handle(LIST, b"", "1") is None
    assert PhotoCreation.emits == {"photo_shoot"}


def test_an_incomplete_payload_opens_nothing_and_traps_nobody(tmp_path):
    kit = photo_kit(tmp_path, tables=tables(PhotoQuestStage=None))
    assert kit.routes.handle(LIST, b"", "1") is None and creation(kit).tutorials == creation(kit).emits == frozenset()
    home = kit.schema.response_type(HOME)()
    creation(kit).fill_home(home, kit.snapshot())
    assert not home.photoMusics
    reply = kit.mutate(lambda tx: None)
    assert {row.tutorialType for row in reply.commonResponse.updatedData.tutorials} == {2, 46, 48}


def creation(kit):
    return next(feature for feature in kit.context.features if isinstance(feature, PhotoCreation))


def tutorial_kit(tmp_path, amount=1, **options):
    return photo_kit(tmp_path, tables=tables(), edit=lambda snapshot: snapshot.items.add(itemId=FILM, amount=amount),
                     **options)


@pytest.mark.parametrize("amount,left", ((3, 2), (0, 0)))
def test_the_tutorial_shot_uses_a_film_if_there_is_one_and_is_finished_with_the_photo(tmp_path, amount, left):
    kit = tutorial_kit(tmp_path, amount)
    images = reserve(kit)
    upload(kit, images[0])
    before = kit.snapshot()
    reply = kit.rpc(TUTORIAL, request_id="1", mainCharacterId="char-b", photoImageId=images[0])
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert (reply.photo.placeName, reply.photo.eventName, reply.photo.focusCharacterId) == (
        "Rapture渋谷", "ライブ", "char-b") and reply.photo == after.photos[0]
    assert after.items[0].amount == left and after.totalCount.photoShootCount == 1
    assert {row.tutorialType: row.step for row in after.tutorials}[2] == 1
    assert not any(row.reliability for row in after.characters)
    assert kit.rpc(TUTORIAL, request_id="1", mainCharacterId="char-b", photoImageId=images[0]) == reply
    upload(kit, images[1])
    if not left:
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, TUTORIAL, request_id="2", photoImageId=images[1])
    assert [row.isUnlocked for row in kit.rpc(LIST).musics] == [True, True, True]


def test_a_tutorial_that_cannot_be_finished_lets_the_player_go(tmp_path):
    kit = tutorial_kit(tmp_path)
    for _ in range(photo_create._TUTORIAL_VISITS):
        assert not [row for row in kit.rpc(LIST).commonResponse.updatedData.tutorials if row.tutorialType == 2]
    sent = {row.tutorialType: row.step for row in kit.rpc(LIST).commonResponse.updatedData.tutorials}
    assert sent == {2: 1}
    assert creation(kit).tutorials == {46, 48}


def test_an_old_client_finishes_the_photo_tutorials_instead_of_trapping_the_player(tmp_path):
    kit = tutorial_kit(tmp_path, asked=False)
    reply = kit.mutate(lambda tx: None)
    assert {row.tutorialType for row in reply.commonResponse.updatedData.tutorials} == {2, 46, 48}
    kit = tutorial_kit(tmp_path / "patched")
    assert not kit.mutate(lambda tx: None).commonResponse.updatedData.tutorials


# The media account.

def test_the_media_account_never_runs_out_of_film(tmp_path, monkeypatch):
    from idoly_local.photo_shooting import PhotoSceneAccess
    everything = PhotoSceneAccess(activities={"activity-b": True}, musics={"music-a": True}, stages={"stage-a": True},
                                  expressions={"expression-a": True})
    monkeypatch.setattr(photo_create, "prepare_media_scenes", lambda _directory: everything)
    kit = photo_kit(tmp_path, tables=tables(FunctionLock=[]), media_mode=True)
    reply = kit.rpc(CHECK, **LIVE)
    assert [(row.itemId, row.amount) for row in reply.commonResponse.updatedData.items] == [(FILM, 99)]
    photo, = shoot(kit, FILM).photos
    after = kit.snapshot()
    assert photo == after.photos[0] and after.items[0].amount == 99
    assert kit.routes.handle(LIST, b"", "1") is None and kit.routes.handle(TUTORIAL, b"", "1") is None
    assert pictures(kit).folder.path.parent.name == "media"


# The same steps for the photos of other features, here with the requests of the goods case.

CASE_TOP, CASE_CHECK, CASE_CREATE, CASE_SAVE = ("/api.Showcase/" + name for name in (
    "Top", "CheckShooting", "CreatePhoto", "Save"))


class Cases(Feature):
    """As little as a feature needs to photograph its own scene and to keep a preview."""

    def handle(self, path, plain, request_id):
        photos = self.context.feature(PhotoCreation)
        if path == CASE_TOP:
            return photos.open_scene(path, plain, lambda tx: tx.response.showcaseInfos.add(number=1), shooting=False)
        if path == CASE_CHECK:
            return photos.open_scene(path, plain, self._scene)
        if path == CASE_CREATE:
            return photos.create_photos(path, plain, request_id, lambda request: [
                Shot(row.assetId, row.itemId, row.mainCharacterId) for row in request.createPhotoParams], self._scene)
        if path == CASE_SAVE:
            return photos.save_preview(path, plain, request_id, lambda request: request.assetId, self._save)
        return None

    @staticmethod
    def _scene(tx):
        if tx.request.number != 1:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "there is no such case")
        return Scene("ケース1", "グッズ", ("char-b",))

    @staticmethod
    def _save(tx):
        row = next((row for row in tx.snapshot.showcases if row.number == tx.request.number), None)
        if row is None:
            row = tx.snapshot.showcases.add(number=tx.request.number)
        row.thumbnailAssetId = tx.request.assetId or row.thumbnailAssetId
        if not row.thumbnailAssetId:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "a new case needs a preview")
        tx.touch(row)


@pytest.fixture
def cases(tmp_path, monkeypatch):
    monkeypatch.setattr(feature_routes, "FEATURES", tuple(
        Cases if kind.__name__ == "Showcases" else kind for kind in feature_routes.FEATURES))
    return photo_kit(tmp_path / "server", tables=tables(), edit=films)


def test_another_feature_photographs_its_own_scene(cases, monkeypatch):
    images = reserve(cases, CASE_CHECK, number=1)
    assert len(images) == 20
    upload(cases, *images[:2])
    request = {"number": 1, "createPhotoParams": [{"assetId": images[0], "itemId": FILM, "mainCharacterId": "char-a"},
                                                  {"assetId": images[1], "itemId": SECOND}]}
    cases.refused(RpcCode.INVALID_ARGUMENT, cases.rpc, CASE_CREATE, request_id="1", **{**request, "number": 2})
    before = cases.snapshot()
    reply = cases.rpc(CASE_CREATE, request_id="1", **request)
    after = cases.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert list(reply.photos) == list(after.photos[1:]) and len(reply.photos) == 2
    assert [(row.assetId, row.placeName, row.eventName, row.focusCharacterId) for row in reply.photos] == [
        (images[0], "ケース1", "グッズ", "char-a"), (images[1], "ケース1", "グッズ", "char-b")]
    amounts = {row.itemId: row.amount for row in after.items}
    assert (amounts[FILM], amounts[SECOND]) == (29, 4) and after.totalCount.photoShootCount == 2
    assert next(row for row in after.missions if row.missionId == "ms-daily-photo").progress == 2
    folder = cases.runtime.photo_pictures.folder
    assert all(folder.saved(image) for image in images[:2]) and not folder.waiting()
    # A lost reply is repeated, and a full album opens the page but not the scene.
    assert cases.rpc(CASE_CREATE, request_id="1", **request) == reply and cases.snapshot() == after
    monkeypatch.setattr(photo_create, "MAX_PHOTOS", 3)
    cases.refused(RpcCode.RESOURCE_EXHAUSTED, cases.rpc, CASE_CHECK, number=1)
    page = cases.rpc(CASE_TOP)
    assert page.showcaseInfos[0].number == 1 and len(page.commonResponse.updatedData.user.nextPhotoImageIds) == 20
    cases.mutate(lambda tx: creation(cases).check_album(tx, 0) and None)
    cases.refused(RpcCode.RESOURCE_EXHAUSTED, cases.mutate, lambda tx: creation(cases).check_album(tx, 1))


def test_a_preview_takes_one_reserved_id_and_keeps_it(cases):
    first, second = cases.rpc(CASE_TOP).commonResponse.updatedData.user.nextPhotoImageIds[:2]
    folder = cases.runtime.photo_pictures.folder
    cases.refused(RpcCode.FAILED_PRECONDITION, cases.rpc, CASE_SAVE, request_id="1", number=1, assetId=first)
    cases.refused(RpcCode.FAILED_PRECONDITION, cases.rpc, CASE_SAVE, request_id="1", number=1, assetId="of-nobody")
    cases.refused(RpcCode.INVALID_ARGUMENT, cases.rpc, CASE_SAVE, request_id="1", number=1)
    upload(cases, first)
    before = cases.snapshot()
    reply = cases.rpc(CASE_SAVE, request_id="1", number=1, assetId=first)
    after = cases.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert after.showcases[0].thumbnailAssetId == first and folder.saved(first) and not folder.waiting()
    reserved = list(after.user.nextPhotoImageIds)
    assert len(reserved) == 20 and first not in reserved and reserved[0] == second
    assert len(after.photos) == len(before.photos) and after.items == before.items
    assert cases.rpc(CASE_SAVE, request_id="1", number=1, assetId=first) == reply and cases.snapshot() == after
    # The next save uploads under the same id and names none.
    upload(cases, first, fill=b"z")
    cases.rpc(CASE_SAVE, request_id="2", number=1)
    assert cases.snapshot() == after and folder.read(first) == jpeg(fill=b"z")


def test_no_feature_photographs_until_the_client_can_save(tmp_path, monkeypatch):
    monkeypatch.setattr(feature_routes, "FEATURES", (*feature_routes.FEATURES, Cases))
    kit = photo_kit(tmp_path, tables=tables(), asked=False)
    before = kit.dump()
    for path in (CASE_TOP, CASE_CHECK, CASE_CREATE, CASE_SAVE):
        assert kit.context.feature(Cases).handle(path, b"", "1") is None
    assert kit.dump() == before


def test_a_photo_of_a_stated_rarity_and_quality_is_drawn_like_a_shot(kit):
    drawn = creation(kit).traits(kit.snapshot(), NOON, 4, 35)
    assert (drawn["rarity"], drawn["level"], len(drawn["abilities"]), drawn["characterIds"]) == (4, 35, 4, [])
    masters_ = kit.context.catalog.ids("PhotoAbility")
    assert all(row["effectValue"] == photo_create.ability_value(masters_[row["photoAbilityId"]], 35, row["grade"])
               for row in drawn["abilities"])


# Rules of a new photo.

def drawer(directory=None):
    path = directory or Path(__file__).resolve().parents[1] / "missing"
    return PhotoCreation(FeatureRoutes(schema(), None, "unused", path).context)


def test_a_document_of_another_version_is_refused(kit):
    good = {"version": 1, "slot": "0" * 32}
    photo_create.check_photos(good)
    for bad in ({}, {"version": 2, "slot": "0" * 32}, {"version": 1}, good | {"slot": 5}, good | {"slot": "0" * 31},
                good | {"more": 1}):
        with pytest.raises(ValueError):
            photo_create.check_photos(bad)


def test_the_draw_covers_every_rarity_quality_and_grade(kit):
    feature = creation(kit)
    feature.rng = random.Random(7)
    films_ = kit.context.catalog.ids("Item")
    snapshot = kit.snapshot()
    drawn = [feature._draw(films_[FILM], "char-a", snapshot, NOON) for _ in range(2000)]
    rarities = Counter(row["rarity"] for row in drawn)
    assert sorted(rarities) == [1, 2, 3, 4, 5]
    assert all(abs(rarities[rarity] / 20 - weight) < 4 for rarity, weight in RARITY_WEIGHTS.items())
    levels = Counter(row["level"] for row in drawn)
    assert sorted(levels) == [10, 15, 20, 25] and levels[10] > levels[15] > levels[20] > levels[25]
    grades = Counter(ability["grade"] for row in drawn for ability in row["abilities"])
    assert sorted(grades) == list(range(1, 11))
    assert {row["rarity"]: len(row["abilities"]) for row in drawn} == {1: 3, 2: 3, 3: 4, 4: 4, 5: 5}
    assert not any("missionId" in ability for row in drawn for ability in row["abilities"])
    found = kit.context.catalog.ids("PhotoAbility")
    for photo in drawn:
        for ability in photo["abilities"]:
            values = {row["level"]: row["value"] for row in found[ability["photoAbilityId"]]["photoAbilityLevels"]}
            bonus = {row["grade"]: row["bonusPermil"] for row in found[ability["photoAbilityId"]]["photoAbilityGrades"]}
            assert ability["effectValue"] == values[photo["level"]] * bonus[ability["grade"]] // 1000 > 0


def real_catalog():
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder or (Path(folder) / "!version.txt").read_text().strip() != MASTER_VERSION:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original masters")
    return MasterCatalog(Path(folder))


def test_every_original_film_has_the_result_that_its_text_states():
    catalog = real_catalog()
    films_ = {identity: row for identity, row in catalog.ids("Item").items() if row["type"] in (11, 13)}
    stated = {identity: re.search(r"★5確定で品質(\d+)", row["description"]) for identity, row in films_.items()}
    assert {identity: int(found[1]) for identity, found in stated.items() if found} == STATED_QUALITY
    assert len(films_) == 18
    feature = drawer(Path(os.environ["IDOLY_TEST_MASTER_DIR"]))
    feature.rng = random.Random(3)
    snapshot = schema().response_type("/api.User/Get")()
    levels = {row["level"] for row in catalog.rows("PhotoRarityLevel")}
    for level in (1, 40, 80, 165, 200):
        snapshot.user.managerLevel = level
        for film in films_.values():
            for _ in range(20):
                photo = feature._draw(film, "char-ktn", snapshot, NOON)
                assert photo["level"] in levels and all(row["effectValue"] > 0 for row in photo["abilities"])
                if film["id"] in STATED_QUALITY:
                    assert (photo["rarity"], photo["level"]) == (5, STATED_QUALITY[film["id"]])
                elif film["type"] == 13:
                    assert photo["level"] == min(max(10, level // 5 * 5), 165) and "165" in film["description"]
                else:
                    assert QUALITIES[film["value"]][0] <= photo["level"] <= QUALITIES[film["value"]][1]
    # A film level never promises more than a film of the same level states.
    for level, (low, high) in QUALITIES.items():
        named = [STATED_QUALITY[name] for name, row in films_.items() if name in STATED_QUALITY and row["value"] == level]
        assert not named or max(named) == high
        assert low < high and level in {row["value"] for row in films_.values()}


def test_every_idol_with_an_original_photo_can_use_the_idol_film():
    catalog = real_catalog()
    feature = drawer(Path(os.environ["IDOLY_TEST_MASTER_DIR"]))
    snapshot = schema().response_type("/api.User/Get")()
    snapshot.user.managerLevel = 80
    idols = {row["id"].split("-")[4] for row in catalog.rows("PhotoAbilitySet") if row["limited"]}
    assert len(idols) == 28 and all("char-" + idol in catalog.ids("Character") for idol in idols)
    for idol in idols:
        photo = feature._draw(catalog.ids("Item")[IDOL_FILM], "char-" + idol, snapshot, NOON)
        assert photo["characterIds"] == ["char-" + idol]
        assert all(row["isAvailable"] for row in photo["abilities"])
        assert sum("missionId" in row for row in photo["abilities"]) <= 1


def test_the_formula_and_the_odds_agree_with_captured_accounts():
    catalog = real_catalog()
    folder = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to check official photos")
    masters_ = catalog.ids("PhotoAbility")
    seen, taken = 0, []
    for source in sorted(Path(folder).iterdir()):
        snapshot = schema().response_type("/api.User/Get").FromString(source.read_bytes())
        for photo in snapshot.photos:
            for ability in photo.abilities:
                master = masters_[ability.photoAbilityId]
                value = next(int(row["value"]) for row in master["photoAbilityLevels"] if row["level"] == photo.level)
                grade = next(row for row in master["photoAbilityGrades"] if row["grade"] == ability.grade)
                assert ability.effectValue == value * grade["bonusPermil"] // 1000 + grade["bonusValue"]
                seen += 1
            if photo.imageType == 2:
                assert photo.name == snapshot.user.name and photo.rerollable and not photo.characterIds
                assert photo.eventName == "ライブ" and photo.placeName in {
                    row["name"] for row in catalog.rows("PhotoQuestStage")}
                sets = [set(row["photoAbilityIds"]) for row in catalog.rows("PhotoAbilitySet")
                        if row["photoRarity"] == photo.rarity and not row["limited"]]
                assert {row.photoAbilityId for row in photo.abilities} in sets
                taken.append(photo)
    assert seen and taken


@pytest.mark.parametrize("media", (False, True))
def test_the_original_scenes_save_photos(tmp_path, media):
    """The real masters: a stage, a movie, a pose, a 360 LIVE and, in the media account, an outing."""
    catalog = real_catalog()
    directory = Path(os.environ["IDOLY_TEST_MASTER_DIR"])
    from idoly_local.live_assets import _wearable
    from idoly_local.media_runtime import prepare_media_profile
    from idoly_local.gameplay import seed_starter_profile
    from idoly_local.runtime_facts import RuntimeFacts
    from idoly_local.state import State

    state = State(tmp_path / "state.db")
    if media:
        prepare_media_profile(state, schema(), "player", directory)
    else:
        seed_starter_profile(state, schema(), "player", directory)

        def clear(raw):
            snapshot = schema().response_type("/api.User/Get").FromString(raw)
            snapshot.items.add(itemId=SECOND, amount=9)
            for area in ("area-main-001", "area-main-002"):
                snapshot.areas.add(areaId=area, clearQuestCount=len(catalog.ids("Area")[area]["questIds"]))
            return snapshot.SerializeToString()
        state.mutate_snapshot("player", schema().fingerprint, clear)
    from idoly_local.photo_store import PictureFiles
    files = PictureFiles(tmp_path, state, schema(), "player", media)
    files.ask()
    routes = FeatureRoutes(schema(), state, "player", directory, media_mode=media,
                           runtime=RuntimeFacts(photo_pictures=files))
    numbers = iter(range(1, 100))

    def rpc(path, **fields):
        raw = routes.handle(path, schema().request_type(path)(**fields).SerializeToString(), str(next(numbers)))
        return schema().response_type(path).FromString(raw)

    def take(check, create, rows, film, **request):
        image = rpc(check, **request).commonResponse.updatedData.user.nextPhotoImageIds[0]
        assert {files.receive(name, jpeg())[0] for name in (image, image + "_t")} == {200}
        photo, = rpc(create, **request, **{rows: [film | {"photoImageId": image}]}).photos
        assert files.picture(photo.assetId).read_bytes() == jpeg()
        return photo.placeName, photo.eventName

    if not media:
        image = reserve_real(rpc)
        assert {files.receive(name, jpeg())[0] for name in (image, image + "_t")} == {200}
        photo = rpc(TUTORIAL, mainCharacterId="char-ktn", photoImageId=image).photo
        assert (photo.placeName, photo.eventName) == ("Rapture渋谷", "ライブ")
        listing = rpc(LIST)
        assert len(listing.activities) == 17 and len(listing.expressions) == 24
        poses = {row.photoPoseId for row in listing.commonResponse.updatedData.photoPoses}
        assert {row["initialPhotoPoseId"] for row in catalog.rows("PhotoExpressionStagePosition")} <= poses
        assert len(poses) == 13
        songs = rpc("/api.PhotoPanorama/List").musics
        assert len(songs) == 16 and all(row.isUnlocked and row.assetId and row.stageId for row in songs)
    film = {"itemId": FILM if media else SECOND, "mainCharacterId": "char-ktn"}
    idols = ["char-" + name for name in ("ktn", "ngs", "mei", "suz", "ski")]
    cast = {"characterIds": idols, "costumeIds": [idol.replace("char", "cos") + "-schl-00" for idol in idols],
            "hairIds": [idol.replace("char", "hair") + "-schl-00" for idol in idols]}
    assert take(CHECK, CREATE, "createShootingParams", film, **cast, **STAGE) == ("Rapture渋谷", "ライブ")
    assert take(CHECK, CREATE, "createShootingParams", film | {"mainCharacterId": ""}, actionType=3,
                photoMusicId="music-mv-001") == (catalog.ids("PhotoQuestMusic")["music-mv-001"]["name"], "ライブ")
    one = {name: values[:1] for name, values in cast.items()}
    assert take(POSE_CHECK, POSE_CREATE, "createExpressionShootingParams", film,
                photoExpressionId="photo_activity-living", **one)[1] == "ポーズ撮影"
    if not media:  # Nobody begins with a swimsuit, so the game lends one for the scenes at the pool.
        lent = min((row for row in catalog.rows("Costume") if (row["characterId"], row["costumeTypeId"]) == (
            "char-ktn", "mizg")), key=lambda row: row["order"])
        suit = {"characterIds": ["char-ktn"], "costumeIds": [lent["id"]], "hairIds": [lent["defaultHairId"]]}
        assert take(POSE_CHECK, POSE_CREATE, "createExpressionShootingParams", film,
                    photoExpressionId="photo_expression-pool", **suit)[1] == "ポーズ撮影"
        assert take(CHECK, CREATE, "createShootingParams", film, actionType=catalog.ids("PhotoActivity")[
            "photo_activity-pool"]["type"], photoActivityId="photo_activity-pool", **suit)[1] == "お仕事"
        owned = schema().response_type("/api.User/Get").FromString(state.snapshot("player")[0])
        assert lent["id"] not in {row.costumeId for row in owned.costumes}
    assert take("/api.PhotoPanorama/CheckShooting", "/api.PhotoPanorama/CreateShootings", "createShootingParams", film,
                photoMusicId="music-hsm-003", **cast) == ("日本伝統館", "360°LIVE")
    outing = "/api.Photo/CreateExcursionShootings"
    if not media:
        assert routes.context.feature(PhotoCreation).handle(outing, b"", "99") is None
        return
    owned = schema().response_type("/api.User/Get").FromString(state.snapshot("player")[0])
    costume = next(row.costumeId for row in owned.costumes if row.costumeId.startswith("cos-ktn-mizg"))
    hair = next(row.hairId for row in owned.hairs
                if row.hairId.startswith("hair-ktn") and _wearable(catalog.ids("Hair")[row.hairId], costume))
    assert take("/api.Photo/CheckExcursionShooting", outing, "createExcursionShootingParams", {"itemId": FILM},
                excursionPlaceId="ex-pool", characterId="char-ktn", costumeId=costume, hairId=hair) == ("プール", "おでかけ")


STAGE = {"actionType": 3, "photoMusicId": "music-hsm-003", "photoStageId": "stage-live-house-00-00"}


def reserve_real(rpc):
    return rpc(CHECK, **STAGE, characterIds=["char-ktn"], costumeIds=["cos-ktn-schl-00"],
               hairIds=["hair-ktn-schl-00"]).commonResponse.updatedData.user.nextPhotoImageIds[0]


def test_the_whole_application_answers_photos_and_home(kit):
    app = kit.application()
    home = kit.send(app, HOME)
    assert [row.musicId for row in home.photoMusics] == ["music-a", "music-b", "music-mv"]
    images = list(kit.send(app, CHECK, **LIVE).commonResponse.updatedData.user.nextPhotoImageIds)
    upload(kit, images[0])
    reply = kit.send(app, CREATE, request_id="5", **LIVE, createShootingParams=shots(images[:1]))
    found = kit.send(app, "/api.Photo/GetImageURL", type=1, assetIds=[reply.photos[0].assetId]).urlList
    assert found[0].origUrl.endswith("/client/photo-images/" + images[0])
    with pytest.raises(RpcFailure) as failure:
        kit.send(app, CREATE, request_id=None, **LIVE, createShootingParams=shots(images[1:2]))
    assert failure.value.code == RpcCode.INVALID_ARGUMENT
    assert json.loads(json.dumps(kit.context.document("photos")))["version"] == 1
