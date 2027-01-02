"""The daily photo report: what the day before brings, how it is shown and how it is received."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import random
import shutil

import pytest

from activity_kit import LOGIN, JobKit, Original, dressed, official_accounts
from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, schema
from idoly_local.account_manager import AccountManager
from idoly_local.conditions import jst_day
from idoly_local.photo_create import RARITY_WEIGHTS, PhotoCreation
from idoly_local.photo_report import MOST, PhotoReports, check_report
from idoly_local.photo_rules import ability_value
from idoly_local.rpc import RpcCode
from main_live_kit import AREA, QUESTS, START as LIVE, call, change, game, rewrite  # noqa: F401  ``game`` is a fixture.
from test_photo_create import tables as scenes

REPORT, BULK, URLS = "/api.Photo/Report", "/api.Quest/StartBulkDaily", "/api.Photo/GetImageURL"
MINUTE = HOUR // 60
FRIDAY = NOON - DAY


def shot(time, kind="メインライブ", place="ホール", idol="char-a"):
    return [time, kind, place, idol]


def report_kit(tmp_path, shots=(), edit=None, **options):
    """An account that logged in yesterday, after this server had come to know it."""
    kit = Kit(tmp_path, tables=scenes(), edit=edit, **options)
    kit.mutate(lambda tx: tx.store("photo_report", {"version": 1, "shots": list(shots)}))
    kit.app = kit.application()
    return kit


def login(kit):
    before = kit.snapshot()
    reply = kit.send(kit.app, LOGIN, request_id=str(kit.now))
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    return reply


def report(kit):
    return kit.snapshot().photoReport


def notes(kit):
    return kit.context.document("photo_report")["shots"]


# The report of a login.

def test_the_first_login_of_a_day_turns_yesterday_into_photos(tmp_path):
    kit = report_kit(tmp_path, [shot(FRIDAY - DAY), shot(FRIDAY), shot(FRIDAY + HOUR, "休息", "カフェ", "char-b"), shot(NOON)],
                     lambda snapshot: setattr(snapshot.user, "managerLevel", 17))
    assert login(kit).commonResponse.updatedData.photoReport == report(kit)
    first, second = report(kit).photos
    assert not report(kit).received and notes(kit) == [shot(NOON)], "The day before yesterday is gone, today still runs"
    assert (first.name, first.placeName, first.eventName, first.focusCharacterId, first.shootingTime) == (
        "Tester", "ホール", "メインライブ", "char-a", FRIDAY)
    assert (second.placeName, second.eventName, second.focusCharacterId) == ("カフェ", "休息", "char-b")
    for photo in (first, second):
        assert (photo.imageType, photo.level, photo.rerollable, photo.locked) == (3, 15, True, False)
        assert not photo.characterIds and len(photo.abilities) >= 2
        assert not any(ability.isAvailable for ability in photo.abilities), "Until it is received"
    assert first.assetId != second.assetId and first.assetId.startswith("photo-report-") and first.photoId != second.photoId
    state = kit.snapshot()
    kit.now += HOUR
    login(kit)
    assert kit.snapshot().photoReport == state.photoReport and notes(kit) == [shot(NOON)]


def test_a_day_without_work_brings_nothing(tmp_path):
    """The captured account had cleared many lives two days before its login, and its report was empty."""
    kit = report_kit(tmp_path, [shot(FRIDAY - DAY)])
    assert not login(kit).commonResponse.updatedData.HasField("photoReport")
    assert not report(kit).photos and notes(kit) == []


def test_photos_that_nobody_received_are_gone_the_next_day(tmp_path):
    kit = report_kit(tmp_path, [shot(FRIDAY)])
    login(kit)
    assert len(report(kit).photos) == 1
    kit.now += DAY
    reply = login(kit)
    assert reply.commonResponse.updatedData.HasField("photoReport"), "The game must hear that it is empty"
    assert not report(kit).photos and not kit.snapshot().photos


def test_a_changed_clock_never_pays_again(tmp_path):
    kit = report_kit(tmp_path, [shot(FRIDAY)])
    login(kit)
    kit.send(kit.app, REPORT, request_id="77")
    kit.now -= DAY  # Yesterday again: another live, and forward to the same day.
    kit.mutate(lambda tx: tx.store("photo_report", {"version": 1, "shots": [shot(tx.now_ms)]}))
    login(kit)
    kit.now += DAY
    login(kit)
    assert report(kit).received and len(kit.snapshot().photos) == 1
    kit.now += DAY
    login(kit)
    assert not report(kit).photos and not report(kit).received


def test_the_report_of_an_imported_account_waits_for_its_first_day(tmp_path):
    def official(snapshot):
        photo = snapshot.photoReport.photos.add(photoId="p", assetId="quest_a", imageType=3, rarity=5)
        photo.abilities.add(photoAbilityId="x")
        photo.abilities.add(photoAbilityId="y", missionId="ms-photo-manager_level_achievement-80")
        photo.MergeFromString(UNKNOWN)
    kit = Kit(tmp_path, tables=scenes(), edit=official, starter_version=0)
    kit.app = kit.application()
    before = report(kit)
    login(kit)
    assert report(kit) == before and notes(kit) == []
    kit.send(kit.app, REPORT, request_id="77")
    received, = kit.snapshot().photos
    assert [ability.isAvailable for ability in received.abilities] == [True, False], "Its mission is not reached"
    kit.now += DAY
    login(kit)
    assert not report(kit).photos and len(kit.snapshot().photos) == 1


# Receiving.

def test_the_photos_join_the_album_once(tmp_path):
    kit = report_kit(tmp_path, [shot(FRIDAY), shot(FRIDAY + 1)],
                     lambda snapshot: snapshot.photos.add(photoId="old", assetId="old", imageType=2))
    login(kit)
    waiting, before = report(kit), kit.snapshot()
    reply = kit.send(kit.app, REPORT, request_id="77")
    after = kit.snapshot()
    assert_reply_covers_changes(before, after, reply)
    assert not reply.isGift and after.photoReport.received and [photo.photoId for photo in after.photos] == [
        "old", *(photo.photoId for photo in waiting.photos)]
    assert list(after.photos)[1:] == list(after.photoReport.photos), "The page goes on showing them"
    assert all(ability.isAvailable for photo in after.photoReport.photos for ability in photo.abilities)
    assert after.totalCount.photoShootCount == before.totalCount.photoShootCount, "Nobody shot them, as captured"
    kit.app = kit.application()
    assert kit.send(kit.app, REPORT, request_id="77") == reply and kit.snapshot() == after
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REPORT, request_id="78")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REPORT)


def test_an_empty_report_cannot_be_received(tmp_path):
    kit = report_kit(tmp_path)
    login(kit)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REPORT, request_id="77")


def test_a_full_album_keeps_the_report_waiting(tmp_path):
    rows = scenes()
    rows["Setting"][0] |= {"photoDefaultLimit": 2, "photoLimitExtendAmount": 1}
    kit = Kit(tmp_path, tables=rows, edit=lambda snapshot: [
        snapshot.photos.add(photoId=name, assetId=name, imageType=2) for name in "ab"])
    kit.mutate(lambda tx: tx.store("photo_report", {"version": 1, "shots": [shot(FRIDAY)]}))
    kit.app = kit.application()
    login(kit)
    failure = kit.refused(RpcCode.RESOURCE_EXHAUSTED, kit.rpc, REPORT, request_id="77")
    assert "フォト" in dict(failure.metadata)["x-error-message-bin"].decode()
    kit.mutate(lambda tx: setattr(tx.snapshot.user, "photoLimitExtendedCount", 1))
    kit.rpc(REPORT, request_id="77")
    assert len(kit.snapshot().photos) == 3


def test_a_picture_that_nobody_has_gets_an_address_like_every_generated_one(tmp_path):
    kit = report_kit(tmp_path, [shot(FRIDAY)])
    login(kit)
    asset = report(kit).photos[0].assetId
    kit.send(kit.app, REPORT, request_id="77")
    entry, = kit.send(kit.app, URLS, type=1, assetIds=[asset]).urlList
    assert entry.assetId == asset and entry.origUrl.endswith("/client/photo-images/" + asset)


# What counts.

def test_lost_and_won_lives_count_and_repeated_replies_do_not(game):
    game.rows["Stage"][0]["name"] = "東京\nドーム"
    for row in game.rows["ManagerLevel"]:
        row["maxPhotoReportLevel"] = 20
    rewrite(game, "Stage"), rewrite(game, "ManagerLevel")
    change(game, lambda snapshot: [snapshot.areas.add(areaId=AREA, clearQuestCount=3)] + [
        snapshot.quests.add(questId=quest, lastClearedTime=1) for quest in QUESTS])  # Opens the daily lives.
    game.engine.score = 10
    assert not call(game, "1").result.cleared
    call(game, "1")
    game.kit.now += MINUTE
    game.engine.score = 9_999
    assert call(game, "2").result.cleared
    found = notes(game.kit)
    assert [(time, kind, place) for time, kind, place, _idol in found] == [
        (game.kit.now - MINUTE, "メインライブ", "東京ドーム"), (game.kit.now, "メインライブ", "東京ドーム")]
    assert {idol for *_rest, idol in found} <= {"char-" + name for name in "abcde"}
    for number in range(3, 9):
        call(game, str(number), questId="daily-gold-1" if number == 3 else "qt-main-1-001-01")
    assert len(notes(game.kit)) == MOST and notes(game.kit)[2][1] == "デイリーライブ"
    game.kit.now += DAY
    call(game, "9")
    assert len(notes(game.kit)) == MOST + 1, "Today begins, and yesterday waits for its login"
    game.kit.now += DAY
    call(game, "10")
    assert len(notes(game.kit)) == 2, "Nobody asked for the photos of the first day"


def test_every_idol_of_the_unit_can_be_in_the_photo(game):
    game.rows["Stage"][0]["name"] = "ホール"
    rewrite(game, "Stage")
    # Forty real draws leave one of the five out about once in 1,500 runs.
    game.kit.context.feature(PhotoReports).rng = random.Random(5)
    seen = set()
    for number in range(1, 41):
        call(game, str(number))
        seen.add(notes(game.kit)[-1][3])
        game.kit.mutate(lambda tx: tx.store("photo_report", {"version": 1, "shots": []}))
    assert len(seen) == 5


def test_the_daily_lives_of_one_button_and_other_battles_do_not_count(tmp_path):
    kit = report_kit(tmp_path)

    def cleared(tx):
        tx.emit("live_clear", quest_id="q-1", count=5, score=1, character_ids=("char-a",))
    for path in (BULK, "/api.Pvp/Start", "/api.Exercise/Start"):
        kit.context.mutate(path, b"", cleared)
    assert notes(kit) == []


def test_refreshes_and_payments_of_a_promotion_count(tmp_path):
    rows = {"ManagerLevel": [{"level": level, "requiredExp": str((level - 1) * 1_000), "maxCardLevel": 10, "maxPhotoReportLevel": 25}
                             for level in range(1, 200)], "Stage": []}
    kit = JobKit(tmp_path, tables=rows, edit=lambda snapshot: [
        setattr(row, "activityStamina", 5) for row in snapshot.characters if row.characterId in ("char-d", "char-e")])
    kit.ask("StartRefresh", activityRefreshId="act-ref-01", activityRefreshLevel=1, **dressed(("char-d", "char-e")))
    kit.ask("StartPromotion", activityPromotionId="act-pro-01", **dressed())
    kit.ask("ReceivePromotionReward")
    assert kit.context.document("photo_report") is None, "Nothing was paid yet"
    kit.now += 3 * HOUR
    kit.ask("ReceivePromotionReward")
    kit.ask("FinishPromotion")
    kit.ask("FinishRefresh")
    assert [(kind, place) for _time, kind, place, _idol in notes(kit)] == [("宣伝", "チラシ配り"), ("休息", "カフェ")]
    assert notes(kit)[0][3] in ("char-a", "char-b", "char-c") and notes(kit)[1][3] in ("char-d", "char-e")
    kit.ask("StartPromotion", activityPromotionId="act-pro-01", **dressed(("char-a", "char-b", "char-d")))
    kit.now += HOUR
    kit.ask("FinishPromotion")
    assert len(notes(kit)) == 3


def test_a_fan_event_does_not_count(tmp_path):
    kit = JobKit(tmp_path, tables={"Stage": [], "ManagerLevel": [
        {"level": level, "requiredExp": "0", "maxCardLevel": 10, "maxPhotoReportLevel": 25} for level in range(1, 200)]})
    kit.mutate(lambda tx: [tx.emit("job_finish", job_id=job, level=1, character_ids=("char-a",))
                           for job in ("act-fan-01", "act-unknown")] and None, path="/api.Activity/FinishFanEvent")
    assert kit.context.document("photo_report") is None


def test_a_payload_without_the_tables_changes_nothing(tmp_path):
    kit = Kit(tmp_path, tables={"Stage": None})
    kit.app = kit.application()
    login(kit)
    assert kit.context.document("photo_report") is None
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REPORT, request_id="1")


def test_the_document_refuses_what_it_did_not_write():
    check_report({"version": 1, "shots": [shot(1)] * 2 * MOST})
    for wrong in ({}, {"version": 2, "shots": []}, {"version": 1}, {"version": 1, "shots": [shot(1)] * 11},
                  {"version": 1, "shots": [[1, "a", "b"]]}, {"version": 1, "shots": [shot("1")]}, {"version": 1, "shots": {}},
                  {"version": 1, "shots": [shot(-1)]}, {"version": 1, "shots": [shot(1, idol="")]},
                  {"version": 1, "shots": [], "more": 1}):
        with pytest.raises(ValueError):
            check_report(wrong)


# The original masters.

JST = timezone(timedelta(hours=9))


def at(day, clock):
    return int(datetime.fromisoformat(f"2026-12-{day}T{clock}").replace(tzinfo=JST).timestamp() * 1000)


def official_day(server):
    """What the captured account did on one day: its order, quests, jobs and idols. The date and the times are invented."""
    context = server.context
    units = {"14:00": "rio smr hrk ktn ai", "14:01": "rio smr hrk ski rui"}

    def does(clock, path, change):
        server.now = at(14, clock)
        context.mutate(path, b"", change)

    def live(quest, unit, cleared=True):
        def change(tx):
            tx.response.questId, tx.response.result.cleared = quest, cleared
            cards = context.catalog.rows("Card")
            deck = tx.response.result.userInfos.add(index=1).userDeck
            for idol in unit.split():
                deck.cards.add(cardId=next(row["id"] for row in cards if row["characterId"] == "char-" + idol))
        return change

    def finish(job, level, *idols):
        return lambda tx: tx.emit("job_finish", job_id=job, level=level, character_ids=tuple("char-" + idol for idol in idols))

    def claim(tx):
        tx.response.rewards.add(resourceType=8, amount=22_464)
        tx.response.activityLevelProgress.before.level, tx.response.progress.activityPromotionLevel = 6, 7
        tx.response.progress.activityPromotionId = "act-pro-01"
        for idol in ("ski", "skr", "szk"):
            tx.response.progress.characters.add(characterId="char-" + idol)

    def bulk(tx):
        for quest in ("qt-daily-001-01", "qt-daily-002-01", "qt-daily-003-01"):
            tx.emit("live_clear", quest_id=quest, count=5, score=1, character_ids=("char-ktn",))
    does("12:00", "/api.Activity/FinishRefresh", finish("act-ref-01", 1, "rio"))
    does("12:01", BULK, bulk)
    does("14:00", LIVE, live("qt-main-1-010-01", units["14:00"], cleared=False))
    does("14:01", LIVE, live("qt-main-1-010-01", units["14:01"]))
    does("14:02", "/api.Activity/FinishFanEvent", finish("act-fan-01", 3, "ktn", "ngs", "mei"))
    does("14:03", "/api.Activity/ReceivePromotionReward", claim)
    does("15:00", "/api.Activity/FinishRefresh", finish("act-ref-01", 1, "rui", "yu", "smr"))
    does("16:00", LIVE, live("qt-main-1-010-02", units["14:01"]))


CAPTURED = [("12:00", "休息", "カフェ"), ("14:00", "メインライブ", "星見市高台のステージ"),
            ("14:01", "メインライブ", "星見市高台のステージ"), ("14:03", "宣伝", "駅前広場"), ("15:00", "休息", "カフェ")]


def told(photos):
    """When, what and where, in the order of the day. Only the last two are captured."""
    return [(datetime.fromtimestamp(photo.shootingTime / 1000, JST).strftime("%H:%M"), photo.eventName, photo.placeName)
            for photo in sorted(photos, key=lambda photo: photo.shootingTime)]


def test_the_captured_day_brings_the_captured_photos(tmp_path):
    server = Original(tmp_path, now=at(13, "10:00"))
    server.edit(lambda tx: setattr(tx.snapshot.user, "lastLoginTime", at(12, "10:00")))
    server.ask(LOGIN)
    server.now = at(14, "10:00")
    server.ask(LOGIN)
    official_day(server)
    server.now = at(15, "09:00")
    server.ask(LOGIN)
    photos = server.snapshot().photoReport.photos
    assert len(photos) == 5 and told(photos) == CAPTURED
    server.ask(REPORT)
    assert len([photo for photo in server.snapshot().photos if photo.imageType == 3]) == 5


def test_the_official_report_agrees_and_can_be_received(tmp_path):
    raw = next((raw for raw in official_accounts() if schema().response_type(USER).FromString(raw).photoReport.photos), None)
    if raw is None:
        pytest.skip("No capture with a report")
    snapshot = schema().response_type(USER).FromString(raw)
    assert [row[1:] for row in told(snapshot.photoReport.photos)] == [row[1:] for row in CAPTURED]
    assert not snapshot.photoReport.received
    server = Original(tmp_path, official=raw)
    server.ask(LOGIN)
    server.ask(REPORT)
    assert len(server.snapshot().photos) == len(snapshot.photos) + 5
    quality = {row["level"]: row["maxPhotoReportLevel"] for row in server.context.catalog.rows("ManagerLevel")}
    assert {photo.level for photo in snapshot.photoReport.photos} == {quality[39]}


def test_every_report_photo_has_its_values_on_the_original_masters(tmp_path):
    server = Original(tmp_path)
    creation, catalog = server.context.feature(PhotoCreation), server.context.catalog
    levels = {row["maxPhotoReportLevel"] for row in catalog.rows("ManagerLevel")}
    masters = catalog.ids("PhotoAbility")
    assert min(levels) == 10 and max(levels) == 170 and len(catalog.rows("ManagerLevel")) == 300
    for rarity in RARITY_WEIGHTS:
        for identity in {name for row in creation.common_sets(rarity) for name in row["photoAbilityIds"]}:
            for level in levels:
                assert all(ability_value(masters[identity], level, grade["grade"]) >= 0
                           for grade in masters[identity]["photoAbilityGrades"])
    server.context.feature(PhotoReports).rng = random.Random(5)
    today = jst_day(server.now)
    drawn = Counter()
    for day in range(1, 41):
        server.edit(lambda tx: tx.store("photo_report", {"version": 1, "shots": [shot(tx.now_ms)] * MOST}))
        server.now += DAY
        server.ask(LOGIN)
        photos = server.snapshot().photoReport.photos
        assert len(photos) == MOST and jst_day(photos[0].shootingTime) == today + day - 1
        drawn.update(photo.rarity for photo in photos)
    assert set(drawn) == set(RARITY_WEIGHTS) and drawn[1] > drawn[2] > drawn[4]


def test_an_account_archive_takes_the_day_and_an_outing_along(tmp_path):
    phone, tablet = tmp_path / "phone", tmp_path / "tablet"
    phone.mkdir()
    tablet.mkdir()
    server = Original(phone)
    server.clear(13)
    server.ask("/api.Excursion/Start", characterId="char-ktn", excursionPlaceId="ex-seaside")
    server.edit(lambda tx: tx.store("photo_report", {"version": 1, "shots": [shot(tx.now_ms, idol="char-ktn")]}))
    manager = AccountManager(phone, schema=server.schema)
    revision = manager.command("accounts_status", {})["status"]["accounts"][0]["revision"]
    path = manager.command("accounts_export", {"mode": "normal", "profile": "player", "expected_revision": revision})["path"]
    shutil.copyfile(path, tablet / "incoming.zip")
    receiver = AccountManager(tablet, schema=server.schema)
    token = receiver.command("accounts_preview", {"path": str(tablet / "incoming.zip")})["token"]
    receiver.command("accounts_import", {"token": token, "mode": "normal", "profile": "player", "replace": False,
                                         "expected_revision": None})
    moved = Original(tablet, now=server.now + DAY)
    moved.ask("/api.Excursion/Finish", gazeReactionNumbers=[1], costumeId="cos-ktn-casl-00", hairId="hair-ktn-casl-00")
    moved.ask(LOGIN)
    photo, = moved.snapshot().photoReport.photos
    assert photo.focusCharacterId == "char-ktn" and moved.context.document("outings")["visit"] == []
