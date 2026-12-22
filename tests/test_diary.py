"""The diary lists its 445 original pages and keeps every read mark once."""
from datetime import date
import os
from pathlib import Path
import re
from zipfile import ZipFile

import pytest

from feature_kit import DAY, UNKNOWN, Kit
from idoly_local.diary import PAGES, check_diary
from idoly_local.photo_shooting import PhotoSceneAccess
from idoly_local.rpc import RpcCode

LIST, READ = "/api.Diary/GetInfos", "/api.Diary/Read"
EVERY = [page.id for page in PAGES]


@pytest.fixture(params=[False, True], ids=["ordinary", "media"])
def kit(request, tmp_path):
    return Kit(tmp_path, media_mode=request.param)


def marks(kit):
    return [info.id for info in kit.rpc(LIST).infos if info.isRead]


def badge(kit):
    home = kit.schema.response_type("/api.Home/Enter")
    raw = kit.routes.fill_home(home(currentMainAreaId="area").SerializeToString() + UNKNOWN)
    assert UNKNOWN in raw and home.FromString(raw).currentMainAreaId == "area"
    return home.FromString(raw).isRemainingDiary


def test_there_are_445_pages_with_real_dates_in_order():
    dates = [date(page.year, page.month, page.day) for page in PAGES]
    assert len(PAGES) == 445 and all(first < second for first, second in zip(dates, dates[1:]))
    assert (dates[0], dates[-1]) == (date(2016, 5, 5), date(2017, 12, 27))
    assert [page.asset_id for page in (PAGES[0], PAGES[-1])] == ["16-05-05", "17-12-27"]
    numbers = [int(re.fullmatch(r"diary-(\d{3})", page.id)[1]) for page in PAGES]
    assert numbers == [*range(1, 58), *range(64, 450), 500, 501]


def test_a_new_account_sees_every_page_unread_and_listing_writes_nothing(kit):
    before = kit.dump()
    reply = kit.rpc(LIST)
    assert [(info.id, info.year, info.month, info.day, info.assetId) for info in reply.infos] == [
        (page.id, page.year, page.month, page.day, page.asset_id) for page in PAGES]
    assert not any(info.isRead for info in reply.infos) and badge(kit) is True
    assert reply.HasField("commonResponse") and not reply.commonResponse.ListFields()
    assert kit.dump() == before


def test_a_page_is_marked_once_and_stays_read_after_a_restart(kit):
    snapshot = kit.state.snapshot("player")
    reply = kit.rpc(READ, diaryIds=["diary-064", "diary-001"])
    assert reply.HasField("commonResponse") and not reply.commonResponse.ListFields()
    assert marks(kit) == ["diary-001", "diary-064"]
    before = kit.dump()
    # The request names pages, not a change, so sending it again is safe without a receipt.
    assert kit.rpc(READ, diaryIds=["diary-001", "diary-064", "diary-001"]) == reply and kit.dump() == before
    kit.reopen()
    kit.now += DAY
    kit.rpc(READ, diaryIds=["diary-064", "diary-002"])
    assert marks(kit) == ["diary-001", "diary-002", "diary-064"]
    assert kit.context.document("diary") == {"version": 1, "read": ["diary-001", "diary-002", "diary-064"]}
    assert kit.state.snapshot("player") == snapshot and UNKNOWN in snapshot[0]
    assert kit.state.feature_state("other", "diary", kit.schema.fingerprint) is None


def test_the_home_badge_goes_out_with_the_last_page(kit):
    kit.rpc(READ, diaryIds=EVERY[:-1])
    assert badge(kit) is True
    kit.rpc(READ, diaryIds=EVERY[-1:])
    assert badge(kit) is False and marks(kit) == EVERY
    kit.reopen()
    assert badge(kit) is False


@pytest.mark.parametrize("identities", [[], [""], ["diary-058"], ["diary-450"], ["diary-502"], ["16-05-05"],
                                        ["diary-001", "unknown"]])
def test_an_unknown_or_missing_page_changes_nothing(kit, identities):
    kit.rpc(READ, diaryIds=["diary-003"])
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, READ, diaryIds=identities)
    assert marks(kit) == ["diary-003"]


def test_malformed_requests_are_refused(kit):
    for path in (LIST, READ):
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.routes.handle, path, b"\x0a\x80", None)


@pytest.mark.parametrize("document", [
    {}, {"version": 1}, {"read": []}, {"version": 2, "read": []}, {"version": True, "read": []},
    {"version": 1, "read": None}, {"version": 1, "read": "diary-001"}, {"version": 1, "read": [1]},
    {"version": 1, "read": [["diary-001"]]}, {"version": 1, "read": ["diary-001", "diary-001"]},
    {"version": 1, "read": ["diary-502"]}, {"version": 1, "read": [], "extra": 1},
])
def test_marks_that_this_version_cannot_read_are_refused(document):
    with pytest.raises(ValueError):
        check_diary(document)


def test_readable_marks_are_accepted():
    check_diary({"version": 1, "read": []})
    check_diary({"version": 1, "read": EVERY[::-1]})


def test_unreadable_saved_marks_are_never_replaced_by_an_empty_diary(kit):
    kit.rpc(READ, diaryIds=["diary-001"])
    with kit.state.connect() as db:
        changed = db.execute("UPDATE profile_feature_state SET response=? WHERE feature='diary'",
                             (b'{"read":["diary-001"],"version":2}',)).rowcount
    assert changed == 1
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, LIST)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, READ, diaryIds=["diary-002"])


def test_marks_move_with_an_account_copy_but_not_with_an_official_snapshot(kit):
    kit.rpc(READ, diaryIds=["diary-001", "diary-002"])
    bundle = kit.state.account_snapshot("player")[0]
    kit.rpc(READ, diaryIds=["diary-003"])
    kit.state.replace_account("player", bundle, expected_revision=kit.state.account_snapshot("player")[1])
    assert marks(kit) == ["diary-001", "diary-002"]
    # An imported official account brings no read marks, because User.Get has none.
    kit.state.save_snapshot("player", kit.state.snapshot("player")[0], kit.schema.fingerprint)
    assert marks(kit) == [] and badge(kit) is True


def test_the_whole_server_answers_the_diary_in_both_modes(kit):
    app = kit.application(photo_scene_access=PhotoSceneAccess())
    assert len(kit.send(app, LIST, request_id=None).infos) == 445
    kit.send(app, READ, request_id=None, diaryIds=["diary-501"])
    assert [info.id for info in kit.send(app, LIST).infos if info.isRead] == ["diary-501"]


def test_an_ordinary_home_carries_the_badge(tmp_path):
    kit = Kit(tmp_path)
    app = kit.application()
    assert kit.send(app, "/api.Home/Enter").isRemainingDiary is True
    kit.send(app, READ, diaryIds=EVERY)
    assert kit.send(app, "/api.Home/Enter").isRemainingDiary is False


def test_the_media_home_does_not_parse_the_account_again_for_the_badge(tmp_path, monkeypatch):
    kit = Kit(tmp_path, media_mode=True)
    monkeypatch.setattr(kit.context, "read", lambda: pytest.fail("the badge needs no snapshot"))
    assert badge(kit) is True


@pytest.mark.parametrize("platform", ["public-octo", "public-octo-ios"])
def test_the_pages_are_exactly_the_diary_images_of_the_original_catalogue(platform):
    source = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not source:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    from idoly_local.octo_manifest import Database
    with ZipFile(Path(source)) as archive:
        catalogue = Database.FromString(archive.read(f"data/{platform}/manifest.pb"))
    images = {row.name for row in catalogue.assetBundleList if row.state != 4 and row.name.startswith("img_ui_diary_")}
    assert images == {"img_ui_diary_" + page.asset_id for page in PAGES}
