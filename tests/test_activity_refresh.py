"""One to three idols rest for coins. Their stamina is the captured one to the point."""
import json

import pytest

from activity_kit import COINS, HOME, HOURGLASS, IDOLS, LOGIN, JobKit, Original, clear, dressed, official_accounts
from feature_kit import DAY, HOUR, NOON, USER, schema
from idoly_local import activity_tables as tables
from idoly_local.activity_common import Activities, check_activities, job_place
from idoly_local.feature_context import FeatureTransaction
from idoly_local.rpc import RpcCode, RpcFailure

SHORT, LONG = "act-ref-01", "act-ref-02"
REST = 120 * 60_000
FAILED, INVALID = RpcCode.FAILED_PRECONDITION, RpcCode.INVALID_ARGUMENT


def tired(snapshot):
    for row in snapshot.characters:
        row.activityStamina = 4


@pytest.fixture
def kit(tmp_path):
    return JobKit(tmp_path, edit=tired)


def start(kit, level=1, job=SHORT, **outfits):
    return kit.ask("StartRefresh", activityRefreshId=job, activityRefreshLevel=level, **(outfits or dressed()))


def levels(kit):
    return kit.context.document("activities")["levels"]


def raise_job(kit, job, level):
    def change(tx):
        document = tx.context.feature(Activities).open(tx)
        document["levels"][job] = [level, 0]
        tx.store("activities", document)
    kit.mutate(change, path=LOGIN)


# ---- Home ------------------------------------------------------------------------------------------------

def test_home_lists_both_refreshes_as_captured(kit):
    before = kit.dump()
    info = kit.home().refreshInfo
    assert not info.HasField("activeRefresh") and [row.id for row in info.refreshes] == [SHORT, LONG]
    short, long = info.refreshes
    assert (short.name, short.requiredMinutes, short.unlockConditionId, short.isUnlocked, short.level, short.exp,
            short.nextLevelRequiredExp) == ("休息", 120, "cd-clear-area-main-009", True, 1, 0, 1)
    assert [(row.level, row.name, row.requiredGold, row.recoveryAmount, row.unlockConditionId, row.isUnlocked,
             row.activityPerformanceId, row.subGenre) for row in short.levels] == [
        (1, "カフェ", 60_000, 1_000, "", True, "cafe", "cafe"),
        (2, "ショッピング", 210_000, 1_800, "cd-clear-area-main-021", False, "shopping", "shopping")]
    assert (long.requiredMinutes, long.isUnlocked) == (480, False)
    assert [(row.requiredGold, row.recoveryAmount, row.isUnlocked, row.subGenre) for row in long.levels] == [
        (130_000, 2_500, False, "dormitory"), (360_000, 3_800, False, "theme-park")]
    assert kit.dump() == before


def test_later_levels_appear_with_their_areas(tmp_path):
    kit = JobKit(tmp_path, areas=26)
    short, long = kit.home().refreshInfo.refreshes
    assert [(row.level, row.isUnlocked) for row in short.levels] == [(1, True), (2, True), (3, False)]
    assert [(row.level, row.isUnlocked) for row in long.levels] == [(1, True), (2, True), (3, False)]


def test_the_names_follow_the_language_of_the_texts(kit):
    kit.runtime.language = "ko"
    assert [row.name for row in kit.home().refreshInfo.refreshes] == ["휴식", "휴가"]
    assert kit.home().refreshInfo.refreshes[0].levels[1].name == "쇼핑"


def test_the_feature_names_its_tutorial_only_with_the_original_tables(tmp_path):
    kit = JobKit(tmp_path / "all")
    names = {type(feature).__name__: feature for feature in kit.context.features}
    assert names["Refreshes"].tutorials == {5} and names["Refreshes"].emits == {"refresh_start", "job_finish"}
    old = JobKit(tmp_path / "old", tables={"ActivityPerformance": []})
    names = {type(feature).__name__: feature for feature in old.context.features}
    assert not names["Refreshes"].tutorials and not names["Refreshes"].emits
    old.login()
    assert old.context.document("activities") is None and old.badge() is None and not old.home().refreshInfo.refreshes
    old.refused(FAILED, start, old)


# ---- One rest --------------------------------------------------------------------------------------------

def test_a_rest_brings_exactly_the_captured_stamina(kit):
    reply = start(kit)
    run = reply.progress
    assert (run.startTime, run.finishTime, run.requiredMinutes, run.recoveryAmount) == (NOON, NOON + REST, 120, 1_000)
    assert (run.activityRefreshName, run.activityRefreshSubName, run.activityPerformanceId) == ("休息", "カフェ", "cafe")
    assert [row.characterId for row in run.characters] == list(IDOLS)
    assert kit.coins() == COINS - 60_000 and kit.badge() == (True, NOON + REST)
    assert all(kit.idol(idol).inActivity and kit.idol(idol).activityStamina == 4 for idol in IDOLS)
    active = kit.home().refreshInfo
    assert list(active.activeRefresh.characterIds) == list(IDOLS) and active.activeRefresh.finishTime == NOON + REST
    assert (active.activeRefresh.name, active.activeRefresh.subName) == ("休息", "カフェ") and not active.refreshes
    # The captured rest had ended 9,570,000 ms earlier: 319 more points and 13 of a maximum that is higher there.
    raise_level(kit, 9)
    kit.now += REST + 9_570_000 + 29_999
    reply = kit.ask("FinishRefresh")
    assert [row.characterId for row in reply.characters] == list(IDOLS)
    row = kit.idol()
    assert (row.activityStamina, row.staminaUpdatedTime, row.inActivity) == (1_323, NOON + REST + 9_570_000, False)
    assert kit.badge() == (False, 0) and kit.snapshot().totalCount.activityRefreshCount == 1
    assert kit.coins() == COINS - 60_000 and not kit.context.document("activities")["runs"]


def raise_level(kit, level):
    """Give every idol the EXP of this job level."""
    exp = next(row["requiredExp"] for row in kit.context.catalog.rows("CharacterActivityLevel") if row["level"] == level)

    def change(tx):
        for row in tx.snapshot.characters:
            row.activityExp, row.activityLevel = exp, level
    kit.mutate(change, path=LOGIN)


def test_the_game_may_go_away_and_come_back_in_the_middle(kit):
    run = start(kit).progress
    kit.now += HOUR
    kit.reopen()
    before = kit.dump()
    assert kit.rpc("/api.Activity/LoadRefresh").progress == run and kit.dump() == before
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishRefresh", request_id="9004")
    kit.now += HOUR - 2_000
    kit.reopen()
    kit.ask("FinishRefresh")  # Two seconds are the tolerance between the two clocks.
    assert kit.idol().activityStamina == 1_004 and kit.idol().staminaUpdatedTime == kit.now


def test_the_overflow_stops_at_one_and_a_half_times_the_maximum(tmp_path):
    kit = JobKit(tmp_path, areas=21, edit=lambda snapshot: setattr(snapshot.characters[0], "activityStamina", 700))
    raise_job(kit, SHORT, 2)
    start(kit, level=2, **dressed(IDOLS[:1]))
    assert kit.coins() == COINS - 210_000
    kit.now += REST + DAY
    kit.ask("FinishRefresh")
    assert (kit.idol().activityStamina, kit.idol().staminaUpdatedTime) == (1_200, kit.now)
    kit.now += DAY  # Above the maximum nothing comes back and nothing is lost.
    kit.refused(FAILED, start, kit, level=1, **dressed(IDOLS[:1]))
    kit.login()
    assert kit.idol().activityStamina == 1_200


def test_the_yells_of_all_cards_raise_the_amount(tmp_path):
    def cards(snapshot):
        tired(snapshot)
        for row in snapshot.cards[:2]:
            row.activityAbilityId, row.activityAbilityLevel = "yell-3001", 1
        snapshot.cards[2].activityAbilityId, snapshot.cards[2].activityAbilityLevel = "yell-2002", 1
    kit = JobKit(tmp_path, edit=cards)
    assert start(kit).progress.recoveryAmount == 1_200
    kit.now += REST
    kit.ask("FinishRefresh")
    assert kit.idol().activityStamina == 1_200  # 4 + 1200, cut at the limit of level 1.


# ---- The hourglass ---------------------------------------------------------------------------------------

def test_an_hourglass_moves_both_times_and_never_past_now(tmp_path):
    kit = JobKit(tmp_path, areas=14, edit=tired)
    run = start(kit, job=LONG).progress
    kit.now += 30 * 60_000
    moved = kit.ask("UseRefreshItem", itemId=HOURGLASS, amount=1).progress
    assert (moved.startTime, moved.finishTime) == (run.startTime - REST, run.finishTime - REST)
    assert kit.item(HOURGLASS) == 9 and kit.badge() == (True, moved.finishTime)
    # Five and a half hours are left. Three are enough, and what the third does not need is lost; the fourth is kept.
    ended = kit.ask("UseRefreshItem", itemId=HOURGLASS, amount=4).progress
    assert (ended.startTime, ended.finishTime) == (kit.now - 480 * 60_000, kit.now) and kit.item(HOURGLASS) == 6
    assert kit.ask("UseRefreshItem", itemId=HOURGLASS, amount=1).progress == ended and kit.item(HOURGLASS) == 6
    kit.ask("FinishRefresh")
    assert (kit.idol().activityStamina, kit.idol().staminaUpdatedTime) == (1_200, kit.now)


@pytest.mark.parametrize("fields", [{"itemId": HOURGLASS}, {"itemId": HOURGLASS, "amount": -1}, {"amount": 1},
                                    {"itemId": "item-act_promotion_shorten", "amount": 1}, {"itemId": "none", "amount": 1}])
def test_other_items_do_not_shorten_a_rest(kit, fields):
    start(kit)
    kit.refused(INVALID, kit.rpc, "/api.Activity/UseRefreshItem", request_id="1", **fields)


def test_an_hourglass_must_be_owned(tmp_path):
    kit = JobKit(tmp_path, edit=lambda snapshot: (tired(snapshot), snapshot.items.remove(
        next(row for row in snapshot.items if row.itemId == HOURGLASS))))
    start(kit)
    kit.refused(FAILED, kit.rpc, "/api.Activity/UseRefreshItem", request_id="1", itemId=HOURGLASS, amount=1)


# ---- Refusals --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change,code", [
    ({"activityRefreshId": "act-pro-01"}, INVALID), ({"activityRefreshId": ""}, INVALID),
    ({"activityRefreshLevel": 0}, INVALID), ({"activityRefreshLevel": 5}, INVALID),
    ({"activityRefreshLevel": 2}, FAILED), ({"activityRefreshId": LONG}, FAILED),
    (dressed(()), INVALID), (dressed((*IDOLS, "char-d")), INVALID), (dressed(("char-a", "char-a")), INVALID),
    (dressed(("char-new",)), INVALID), (dressed(("char-none",)), INVALID), (dressed(("char-guest",)), INVALID),
    ({"hairIds": ["hair-a-day"]}, INVALID), (dressed(outfit="live"), INVALID),  # Stage outfits do not fit a café.
    ({"costumeIds": ["cos-b-day", "cos-b-day", "cos-c-day"]}, INVALID),
    ({"hairIds": ["hair-a-star", "hair-b-day", "hair-c-day"]}, RpcCode.PERMISSION_DENIED),
])
def test_a_start_that_the_screen_does_not_offer_is_refused(kit, change, code):
    fields = {"activityRefreshId": SHORT, "activityRefreshLevel": 1, **dressed(), **change}
    kit.refused(code, kit.rpc, "/api.Activity/StartRefresh", request_id="1", **fields)


def test_a_start_needs_coins_tired_idols_and_a_free_place(tmp_path):
    def poor(snapshot):
        tired(snapshot)
        snapshot.points[0].amount = 59_999
    kit = JobKit(tmp_path / "poor", edit=poor)
    kit.refused(FAILED, start, kit)
    rested = JobKit(tmp_path / "rested")
    rested.refused(FAILED, start, rested)
    kit = JobKit(tmp_path / "busy", areas=14, edit=tired)
    start(kit, **dressed(IDOLS[:1]))
    kit.refused(FAILED, start, kit, job=LONG, **dressed(IDOLS[1:2]))  # One refresh at a time, as captured.
    locked = JobKit(tmp_path / "locked", areas=8, edit=tired)
    locked.refused(FAILED, start, locked)
    for path in ("LoadRefresh", "FinishRefresh", "UseRefreshItem"):
        locked.refused(FAILED, locked.rpc, "/api.Activity/" + path, request_id="9100", **(
            {"itemId": HOURGLASS, "amount": 1} if path == "UseRefreshItem" else {}))


def test_an_open_area_alone_does_not_open_a_level(tmp_path):
    kit = JobKit(tmp_path, areas=21, edit=tired)
    assert kit.home().refreshInfo.refreshes[0].levels[1].isUnlocked  # The game shows it closed until the level is 2.
    kit.refused(FAILED, start, kit, level=2)
    raise_job(kit, SHORT, 2)
    assert start(kit, level=2).progress.recoveryAmount == 1_800


def test_an_ended_job_sends_the_game_home(kit):
    app = kit.application()
    for path in ("LoadRefresh", "FinishRefresh"):
        with pytest.raises(RpcFailure) as failure:
            kit.send(app, "/api.Activity/" + path)
        assert failure.value.code == FAILED
    assert dict(kit.error_metadata)["x-error-code"] == "3010"


# ---- Levels ----------------------------------------------------------------------------------------------

def rest(kit, **options):
    kit.mutate(lambda tx: [setattr(row, "activityStamina", 4) or setattr(row, "staminaUpdatedTime", kit.now)
                           for row in tx.snapshot.characters], path=LOGIN)
    start(kit, **options)
    kit.now += 8 * HOUR
    return kit.ask("FinishRefresh").activityLevelProgress


def test_a_closed_level_stops_the_experience_as_captured(kit):
    first, second = rest(kit), rest(kit)
    assert (first.maxActivityLevel, first.before.level, first.before.exp) == (1, 1, 0)
    assert (second.before.level, second.before.exp, second.before.nextLevelLocked) == (1, 1, False)
    assert (second.after.level, second.after.exp, second.after.nextLevelLocked) == (1, 1, True)
    assert dict(second.nextLevelRequiredExpMap) == {1: 1}
    kit.mutate(lambda tx: clear(tx.snapshot, 21), path=LOGIN)
    third = rest(kit)  # The kept point and the new one open level 2, whose own point is then there as well.
    assert (third.maxActivityLevel, third.after.level, third.after.exp, third.after.nextLevelLocked) == (2, 2, 1, True)
    assert dict(third.nextLevelRequiredExpMap) == {1: 1, 2: 1}


def test_the_last_level_is_shown_as_the_maximum(tmp_path):
    kit = JobKit(tmp_path, areas=61)
    raise_job(kit, SHORT, 3)
    last = rest(kit)
    assert (last.after.level, last.after.exp, last.after.nextLevelLocked) == (4, 0, False)
    assert dict(last.nextLevelRequiredExpMap) == {3: 1}
    again = rest(kit)
    assert (again.after.level, again.after.exp) == (4, 0) and not again.nextLevelRequiredExpMap
    assert kit.home().refreshInfo.refreshes[0].nextLevelRequiredExp == 0


def test_a_new_account_starts_at_level_one_and_an_imported_one_where_its_areas_are(tmp_path):
    local = JobKit(tmp_path / "local", areas=30)
    local.login()
    assert set(map(tuple, levels(local).values())) == {(1, 0)}
    imported = JobKit(tmp_path / "import", areas=30, starter_version=0)
    imported.login()
    assert levels(imported)[SHORT] == [3, 0] and levels(imported)[LONG] == [2, 0]
    assert levels(imported)["act-fan-01"] == [10, 0] and levels(imported)["act-pro-01"] == [18, 0]


# ---- Repeats, clocks and other accounts ------------------------------------------------------------------

def test_a_lost_reply_is_repeated_and_pays_once(kit):
    fields = {"activityRefreshId": SHORT, "activityRefreshLevel": 1, **dressed()}
    first = kit.ask("StartRefresh", request_id="9001", **fields)
    kit.reopen()
    before = kit.dump()
    assert kit.rpc("/api.Activity/StartRefresh", "9001", **fields) == first and kit.dump() == before
    kit.refused(INVALID, kit.rpc, "/api.Activity/StartRefresh", "9001", **{**fields, "activityRefreshLevel": 2})
    kit.refused(INVALID, kit.rpc, "/api.Activity/StartRefresh", None, **fields)
    kit.now += REST
    done = kit.ask("FinishRefresh", request_id="9002")
    kit.now += HOUR
    before = kit.dump()
    assert kit.rpc("/api.Activity/FinishRefresh", "9002") == done and kit.dump() == before
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishRefresh", "9003")
    assert kit.snapshot().totalCount.activityRefreshCount == 1


def test_a_clock_that_moves_back_stops_the_rest_and_pays_nothing(kit):
    start(kit)
    kit.now -= DAY
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishRefresh", "9004")
    kit.login()
    assert kit.home().refreshInfo.activeRefresh.finishTime == kit.now + REST == kit.badge()[1]
    kit.now += REST
    kit.ask("FinishRefresh")
    assert kit.idol().activityStamina == 1_004
    kit.now -= DAY
    kit.login()
    row = kit.idol()
    assert (row.activityStamina, row.staminaUpdatedTime) == (1_004, kit.now)
    kit.refused(FAILED, kit.rpc, "/api.Activity/FinishRefresh", "9007")


def test_the_login_works_on_a_device_that_lost_its_clock(kit):
    start(kit)
    kit.now = 5_000  # Five seconds into 1970.
    kit.login()
    assert kit.home().refreshInfo.activeRefresh.finishTime == kit.now + REST
    kit.now = NOON + DAY
    kit.login()
    kit.ask("FinishRefresh")
    assert not kit.idol().inActivity


def test_a_job_of_an_idol_who_is_gone_is_given_up(kit):
    start(kit)

    def leave(tx):
        del tx.snapshot.characters[1]
    kit.mutate(leave, path=LOGIN)
    kit.login()
    assert not kit.context.document("activities")["runs"] and not kit.idol().inActivity and kit.badge() == (False, 0)


def test_a_rest_over_the_border_of_a_day_ends_as_any_other(kit):
    kit.now = NOON + 11 * HOUR + 30 * 60_000  # 23:30 in Japan.
    kit.mutate(lambda tx: tired(tx.snapshot), path=LOGIN)
    kit.mutate(lambda tx: [setattr(row, "staminaUpdatedTime", kit.now) for row in tx.snapshot.characters], path=LOGIN)
    start(kit)
    kit.now += REST
    kit.login()
    kit.ask("FinishRefresh")
    assert kit.idol().activityStamina == 1_004


def test_busy_idols_without_a_known_job_are_free_after_the_login(tmp_path):
    def busy(snapshot):
        for row in snapshot.characters[:2]:
            row.inActivity, row.activityStamina, row.staminaUpdatedTime = True, 300, NOON - 90 * DAY
        snapshot.notifications.add(notificationType=1, valid=True, startTime=NOON - DAY)
        snapshot.notifications.add(notificationType=2, valid=True)
    kit = JobKit(tmp_path, edit=busy, starter_version=0)
    reply = kit.login()
    updated = reply.commonResponse.updatedData
    assert [(row.characterId, row.inActivity, row.activityStamina, row.staminaUpdatedTime)
            for row in updated.characters] == [("char-a", False, 300, NOON), ("char-b", False, 300, NOON)]
    assert kit.badge() == (False, 0) and [row.valid for row in kit.snapshot().notifications][:2] == [False, True]
    before = kit.dump()
    kit.login()
    assert kit.dump() == before
    start(kit, **dressed(IDOLS[:2]))
    kit.login()
    assert kit.idol().inActivity  # An idol of a known job stays there.


def test_the_other_account_and_unknown_fields_stay_as_they_are(kit):
    other = kit.state.snapshot("other")
    start(kit)
    kit.now += REST
    kit.ask("FinishRefresh")
    assert kit.state.snapshot("other") == other
    assert kit.state.snapshot("player")[0].endswith(b"\xf8\x7f\x2a")


def test_the_media_account_has_no_jobs(tmp_path):
    kit = JobKit(tmp_path, media_mode=True)
    assert kit.context.feature(Activities) is None and not kit.home().refreshInfo.refreshes


# ---- Events and names ------------------------------------------------------------------------------------

def test_a_start_and_an_end_are_reported(kit, monkeypatch):
    seen, real = [], FeatureTransaction.emit
    monkeypatch.setattr(FeatureTransaction, "emit", lambda tx, name, **values: (seen.append((name, values)),
                                                                              real(tx, name, **values)))
    start(kit)
    kit.now += REST
    kit.ask("FinishRefresh")
    assert seen == [("refresh_start", {"character_ids": IDOLS}),
                    ("job_finish", {"job_id": SHORT, "level": 1, "character_ids": IDOLS})]


def test_a_photo_names_the_job_and_its_place(tmp_path):
    kit = JobKit(tmp_path / "small")
    assert job_place(kit.context, SHORT, 2) == ("休息", "ショッピング")
    assert job_place(kit.context, "act-pro-01", 1) == ("宣伝", "チラシ配り")
    assert job_place(kit.context, "act-fan-02", 38) == ("撮影会", "撮影会")
    for identity, level in ((SHORT, 0), (SHORT, 5), ("act-none", 1)):
        assert job_place(kit.context, identity, level) is None
    assert job_place(JobKit(tmp_path / "media", media_mode=True).context, SHORT, 1) is None


def test_every_level_has_a_name_a_place_and_a_price(kit):
    shared = kit.context.feature(Activities)
    stages = kit.context.catalog.ids("ActivityPerformance")
    levels = [(job, level) for jobs in shared.jobs.values() for job in jobs.values() for level in job.levels]
    assert len(levels) == 8 + 185 + 113 and {level.stage for _job, level in levels} == set(stages) and len(stages) == 46
    assert {job.name for job, _level in levels} == set(tables.JOB_NAMES)
    assert {level.name for _job, level in levels} == set(tables.PLACES) | {"握手会", "撮影会", "サイン会"}
    assert {(job.id, level.number) for job, level in levels if job.id.startswith("act-ref")} == set(tables.REFRESH)
    texts = [text for text in tables.JOB_NAMES.values()] + [place.name for place in tables.PLACES.values()]
    assert all(text.ja and text.ko and text.en for text in texts) and len(set(texts)) == 36


@pytest.mark.parametrize("change", [
    {"version": 2}, {"levels": {"act-ref-01": [0, 0]}}, {"levels": {"act-ref-01": [1]}}, {"levels": []}, {"runs": {"other": {}}},
    {"runs": {"refresh": {"id": "act-ref-01"}}}, {"more": 1}, {"levels": {"act-none": [1, 0]}}, {"levels": {"act-ref-01": [5, 0]}},
])
def test_an_unreadable_record_is_refused(kit, change):
    start(kit)
    document = kit.context.document("activities")
    check_activities(document)
    with pytest.raises(ValueError):
        check_activities({**document, **change})
    run = document["runs"]["refresh"]
    for key, value in (("idols", []), ("idols", [["char-a", "", "h"]]), ("idols", [["a", "b", "c"]] * 2), ("start", -1),
                       ("finish", run["start"] - 1), ("recovery", 0), ("level", "1"), ("id", ""), ("seen", True),
                       ("level", 5), ("id", "act-pro-01")):
        with pytest.raises(ValueError):
            check_activities({**document, "runs": {"refresh": {**run, key: value}}})
    assert json.loads(json.dumps(document)) == document


# ---- The original masters --------------------------------------------------------------------------------

def test_a_whole_rest_on_the_original_masters(tmp_path):
    server = Original(tmp_path)
    server.ask(LOGIN)
    server.clear(8)
    assert not server.ask(HOME).refreshInfo.refreshes[0].isUnlocked
    server.clear(9)
    assert 5 not in {row.tutorialType for row in server.snapshot().tutorials if row.step}  # Home starts it by itself.
    server.ask("/api.Tutorial/Progress", type=5, step=1)
    server.edit(lambda tx: [tx.snapshot.points.add(pointType=1, amount=100_000)] + [
        (setattr(row, "activityStamina", 4), setattr(row, "staminaUpdatedTime", server.now)) for row in tx.snapshot.characters])
    idols = ("char-rui", "char-yu", "char-smr")
    server.ask("StartRefresh", activityRefreshId=SHORT, activityRefreshLevel=1, **server.outfits(idols, "cafe"))
    server.restart()
    server.now += REST
    assert server.ask(HOME).refreshInfo.activeRefresh.finishTime == server.now
    server.ask("FinishRefresh")
    assert {row.activityStamina for row in server.snapshot().characters if row.characterId in idols} == {1_004}
    assert job_place(server.context, SHORT, 1) == ("休息", "カフェ")
    assert job_place(server.context, "act-pro-01", 1) == ("宣伝", "駅前広場")  # As in the captured report.


def test_the_game_can_lend_an_outfit_that_nobody_owns(tmp_path):
    server = Original(tmp_path)
    server.clear(35)
    server.edit(lambda tx: [tx.snapshot.points.add(pointType=1, amount=10_000_000)] + [
        setattr(row, "activityStamina", 4) or setattr(row, "staminaUpdatedTime", server.now) for row in tx.snapshot.characters])

    def ready(tx):
        document = tx.context.feature(Activities).open(tx)
        document["levels"][LONG] = [3, 0]
        tx.store("activities", document)
    server.edit(ready)
    outfits = server.outfits(("char-rei",), "hot_spring")
    assert all(row.costumeId != outfits["costumeIds"][0] for row in server.snapshot().costumes)
    reply = server.ask("StartRefresh", activityRefreshId=LONG, activityRefreshLevel=3, **outfits)
    assert reply.progress.recoveryAmount == 5_000 and reply.progress.characters[0].costumeId == outfits["costumeIds"][0]


def test_an_imported_official_account_gets_its_idols_back(tmp_path):
    for number, raw in enumerate(official_accounts()):
        busy = {row.characterId for row in schema().response_type(USER).FromString(raw).characters if row.inActivity}
        server = Original(tmp_path / str(number), official=raw)
        assert len(busy) == 9
        reply = server.ask(LOGIN)
        assert busy <= {row.characterId for row in reply.commonResponse.updatedData.characters}
        assert not any(row.inActivity for row in server.snapshot().characters)
        info = server.ask(HOME)
        assert not info.refreshInfo.HasField("activeRefresh") and info.refreshInfo.refreshes[0].isUnlocked
        idol = next(row.characterId for row in server.snapshot().characters
                    if row.characterId in busy and row.activityStamina < 10)
        server.ask("StartRefresh", activityRefreshId=SHORT, activityRefreshLevel=1, **server.outfits((idol,), "cafe"))
        server.now += REST
        server.ask("FinishRefresh")
