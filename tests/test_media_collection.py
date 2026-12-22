"""The all-unlocked account owns every title and memorial photo without losing edits."""
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from feature_kit import DAY, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local.media_collection import apply_media_collection, prepare_media_collection
from idoly_local.photo_shooting import PhotoSceneAccess
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State


def photo(identity, *, missions=("",), **values):
    return {"id": identity, "assetId": identity + "-image", "name": "Photo", "rarity": 5, "placeName": "Place",
            "eventName": "Event", "level": 35, "characterIds": [], "shootingTime": "0", "focusCharacterId": "char-a",
            "abilities": [{"photoAbilityId": "pab-1", "effectValue": 200, "grade": 1, "missionId": mission}
                          for mission in missions]} | values


TABLES = {"PhotoAllInOne": [photo("phot-1"), photo("phot-2", missions=("", "ms-1"), focusCharacterId=""),
                            photo("phot-3", shootingTime="123", characterIds=["char-a", "char-b"])],
          "Setting": [masters()["Setting"][0] | {"photoLimitExtendLimit": 20}]}


@pytest.fixture
def kit(tmp_path):
    return Kit(tmp_path, tables=TABLES, media_mode=True)


def start(kit, now=NOON):
    """One start of the all-unlocked mode, limited to the collection."""
    plan = prepare_media_collection(kit.schema, kit.master)

    def unlock(raw):
        snapshot = kit.context.parse(raw)
        apply_media_collection(snapshot, plan, obtained_time=now)
        return snapshot.SerializeToString()
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, unlock)
    return kit.snapshot()


def denied(kit, code, app, path, **fields):
    """Refused by the whole server; only the login token of the test request may change."""
    before = kit.state.snapshot("player")
    with pytest.raises(RpcFailure) as failure:
        kit.send(app, path, **fields)
    assert failure.value.code == code and kit.state.snapshot("player") == before


def test_every_title_and_photo_is_added_with_the_original_values(kit):
    other = kit.state.snapshot("other")
    snapshot = start(kit)
    assert [row.emblemId for row in snapshot.emblems] == ["emb-1", "emb-fan"] and not snapshot.user.emblemId
    first, second, third = snapshot.photos
    assert (first.photoId, first.assetId, first.imageType, first.name, first.rarity, first.placeName, first.eventName,
            first.level, first.focusCharacterId) == ("phot-1", "phot-1-image", 1, "Photo", 5, "Place", "Event", 35,
                                                     "char-a")
    assert not (first.locked or first.rerollable or first.photoRecipeId or first.isDreamBase)
    ability = first.abilities[0]
    assert (ability.photoAbilityId, ability.effectValue, ability.grade, ability.missionId) == ("pab-1", 200, 1, "")
    # No mission was cleared, so an ability that needs one stays closed.
    assert [row.isAvailable for row in second.abilities] == [True, False] and second.abilities[1].missionId == "ms-1"
    assert (first.shootingTime, third.shootingTime) == (NOON, 123) and list(third.characterIds) == ["char-a", "char-b"]
    assert snapshot.user.photoLimitExtendedCount == 20
    assert kit.state.snapshot("other") == other


def test_a_second_start_adds_nothing_and_keeps_names_locks_and_unknown_fields(kit):
    start(kit)
    app = kit.application(photo_scene_access=PhotoSceneAccess())
    before = kit.snapshot()
    reply = kit.send(app, "/api.Photo/Update", photoId="phot-1", name="Mine")
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    kit.send(app, "/api.Photo/SwitchLock", request_id="7", photoIds=["phot-2"])

    def mark(raw):
        snapshot = kit.context.parse(raw)
        snapshot.photos[2].MergeFromString(UNKNOWN)
        snapshot.emblems[0].MergeFromString(UNKNOWN)
        snapshot.user.photoLimitExtendedCount = 25
        return snapshot.SerializeToString()
    kit.state.mutate_snapshot("player", kit.schema.fingerprint, mark)
    saved = kit.dump()
    kit.reopen()
    snapshot = start(kit, NOON + DAY)
    assert kit.dump() == saved
    assert (snapshot.photos[0].name, snapshot.photos[1].locked) == ("Mine", True)
    assert UNKNOWN in snapshot.photos[2].SerializeToString() and UNKNOWN in snapshot.emblems[0].SerializeToString()


def test_an_older_media_account_gets_only_the_rows_it_lacks(tmp_path):
    def edit(snapshot):
        snapshot.emblems.add(emblemId="emb-fan").MergeFromString(UNKNOWN)
        snapshot.emblems.add(emblemId="emb-retired")
        snapshot.photos.add(photoId="own", assetId="upload", imageType=2, name="Own", locked=True)
        snapshot.photos.add(photoId="phot-2", assetId="phot-2-image", imageType=1, name="Kept")
        snapshot.user.emblemId = "emb-retired"
    kit = Kit(tmp_path, tables=TABLES, media_mode=True, edit=edit)
    before = kit.snapshot()
    after = start(kit)
    assert [row.emblemId for row in after.emblems] == ["emb-fan", "emb-retired", "emb-1"]
    assert [row.photoId for row in after.photos] == ["own", "phot-2", "phot-1", "phot-3"]
    assert after.emblems[:2] == before.emblems[:] and after.photos[:2] == before.photos[:]
    assert after.user.emblemId == "emb-retired"
    for name in ("emblems", "photos"):
        del getattr(after, name)[2:]
    after.user.photoLimitExtendedCount = 0
    assert after == before


def test_an_owned_title_can_be_selected_and_an_unknown_one_cannot(kit):
    app = kit.application(photo_scene_access=PhotoSceneAccess())
    denied(kit, RpcCode.PERMISSION_DENIED, app, "/api.Profile/UpdateEmblem", emblemId="emb-fan")
    start(kit)
    reply = kit.send(app, "/api.Profile/UpdateEmblem", emblemId="emb-fan")
    assert reply.commonResponse.updatedData.user.emblemId == kit.snapshot().user.emblemId == "emb-fan"
    denied(kit, RpcCode.INVALID_ARGUMENT, app, "/api.Profile/UpdateEmblem", emblemId="unknown")
    start(kit)
    assert kit.snapshot().user.emblemId == "emb-fan"


def test_a_memorial_photo_can_be_the_profile_background(kit):
    start(kit)
    app = kit.application(photo_scene_access=PhotoSceneAccess())
    kit.send(app, "/api.Profile/UpdateBackground", backgroundType=3, favoritePhotoId="phot-3")
    assert kit.snapshot().profile.favoritePhotoId == "phot-3"


def test_an_older_payload_without_the_photo_table_keeps_its_titles(tmp_path):
    kit = Kit(tmp_path, media_mode=True)
    (kit.master / "!version.txt").write_text("an-older-master")
    snapshot = start(kit)
    assert len(snapshot.emblems) == 2 and not snapshot.photos and not snapshot.user.photoLimitExtendedCount
    (kit.master / "Emblem.json").unlink()
    assert prepare_media_collection(kit.schema, kit.master).emblem_ids == ()


@pytest.mark.parametrize("table,rows", [
    ("PhotoAllInOne", [photo("phot-1"), photo("phot-1")]), ("PhotoAllInOne", [photo("")]),
    ("PhotoAllInOne", [photo("phot-1", assetId="")]), ("PhotoAllInOne", [photo("phot-1", level="high")]),
    ("PhotoAllInOne", [photo("phot-1", abilities=[{"photoAbilityId": "pab-1"}])]),
    ("PhotoAllInOne", [photo("phot-1", shootingTime=None)]), ("PhotoAllInOne", []),
    ("Emblem", [{"id": "emb-1"}, {"id": "emb-1"}]), ("Emblem", []),
    ("Setting", [masters()["Setting"][0]]), ("Setting", [masters()["Setting"][0] | {"photoLimitExtendLimit": 0}]),
])
def test_a_broken_table_is_refused_before_any_account_is_opened(tmp_path, table, rows):
    kit = Kit(tmp_path, tables=TABLES | {table: rows}, media_mode=True)
    kit.refused(RpcCode.FAILED_PRECONDITION, prepare_media_collection, kit.schema, kit.master)


@pytest.mark.parametrize("name,values", [("emblems", {"emblemId": "emb-1"}), ("photos", {"photoId": "phot-1"})])
def test_a_duplicate_saved_row_leaves_the_account_unchanged(tmp_path, name, values):
    def edit(snapshot):
        for _ in range(2):
            getattr(snapshot, name).add(**values)
    kit = Kit(tmp_path, tables=TABLES, media_mode=True, edit=edit)
    kit.refused(RpcCode.FAILED_PRECONDITION, start, kit)


def test_an_ordinary_account_gets_neither_titles_nor_photos(tmp_path):
    kit = Kit(tmp_path, tables=TABLES)
    app = kit.application()
    for path in ("/api.User/Get", "/api.Home/Login", "/api.Home/Enter"):
        kit.send(app, path)
    assert not kit.snapshot().emblems and not kit.snapshot().photos
    denied(kit, RpcCode.PERMISSION_DENIED, app, "/api.Profile/UpdateEmblem", emblemId="emb-1")
    denied(kit, RpcCode.UNIMPLEMENTED, app, "/api.PhotoPanorama/List")


def test_original_masters_fill_a_real_media_account_once(tmp_path):
    master = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not master:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to the latest master-json directory")
    from feature_kit import schema
    from idoly_local.media_runtime import prepare_media_profile
    state, protocol = State(tmp_path / "media-state.db"), schema()
    prepare_media_profile(state, protocol, "media", Path(master))
    saved = state.snapshot("media")
    snapshot = protocol.response_type("/api.User/Get").FromString(saved[0])
    emblems = json.loads((Path(master) / "Emblem.json").read_text())
    assert [row.emblemId for row in snapshot.emblems] == [row["id"] for row in emblems] and len(emblems) == 1265
    assert len(snapshot.photos) == 262 and snapshot.user.photoLimitExtendedCount == 20
    assert [row.photoId for row in snapshot.photos
            if not all(ability.isAvailable for ability in row.abilities)] == ["phot-clb-mission-2304"]
    prepare_media_profile(state, protocol, "media", Path(master))
    assert state.snapshot("media") == saved
    source = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if source:
        from idoly_local.octo_manifest import Database
        with ZipFile(source) as archive:
            for platform in ("public-octo", "public-octo-ios"):
                catalogue = Database.FromString(archive.read(f"data/{platform}/manifest.pb"))
                names = {row.name for row in catalogue.assetBundleList if row.state != 4}
                assert {"img_photo_full_" + row.assetId for row in snapshot.photos} <= names
                assert {"img_ui_emb_" + row["assetId"] for row in emblems} <= names
