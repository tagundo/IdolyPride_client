"""The birthday event: a week with three idols, whose decorations come once."""
from datetime import date
import json
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from feature_kit import DAY, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters, schema
from idoly_local import birthday
from idoly_local.birthday import BANNER_ORDER, EVENT_DAYS, NOTICE_DAYS, TEXTS, Birthdays, check_birthday
from idoly_local.client_errors import ClientError
from idoly_local.language_settings import LANGUAGES
from idoly_local.periods import jst_time
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode

TOP, WATCH, REWARD, LOG, NOTICED = ("/api.Birthday/" + name for name in (
    "Top", "SetWatched", "ReceiveReward", "OutputWatchedLog", "SetWatchedRemindInfo"))
LOGIN, REGISTER = "/api.Home/Login", "/api.Profile/UpdateBirthday"
FAVORITES = "/api.Profile/UpdateFavoriteCharacters"
START = jst_time(2027, 1, 16)  # NOON is January 16.
END = START + EVENT_DAYS * DAY
NOTICE = START - NOTICE_DAYS * DAY


def tables():
    """Six idols with a scene. The order is reversed, and only the first two own the basic outfit."""
    names = ("a", "b", "c", "d", "e", "new")
    return {
        "Character": [{**row, "order": 10 - number} for number, row in enumerate(masters()["Character"])],
        "Costume": masters()["Costume"] + [{"id": f"cos-{name}-casl-00", "characterId": "char-" + name}
                                           for name in ("a", "b")],
        "Decoration": [{"id": "deco-1"}, {"id": "deco-user-birthday-nobody-01"}]
        + [{"id": f"deco-user-birthday-{name}-01"} for name in names],
        "FunctionLock": [{"type": 31, "unlockConditionId": "cd-never"}, {"type": 32, "unlockConditionId": "cd-lock"}],
        "Condition": [{"id": "cd-lock", "settings": [{"term": {"nowAfter": "1688137200000", "nowBefore": "0"}}]}]}


def born(month=1, day=16, favorites=("char-c",)):
    """An account with a birthday, one favourite and the reliability a < b < e, d < e."""
    def edit(snapshot):
        snapshot.profile.birthMonth, snapshot.profile.birthDay = month, day
        snapshot.profile.favoriteCharacterIds.extend(favorites)
        for row, value in zip(snapshot.characters, (10, 20, 0, 20, 90)):
            row.reliability = value
    return edit


def new_kit(tmp_path, edit=born(), extra=None, **options):
    return Kit(tmp_path, tables={**tables(), **(extra or {})}, edit=edit, **options)


@pytest.fixture
def kit(tmp_path):
    return new_kit(tmp_path)


def home(kit):
    """(scenes left, rewards left) of the entry on Home, or None without an entry."""
    message = kit.schema.response_type("/api.Home/Enter").FromString(kit.routes.fill_home(b""))
    if not message.eventInfo.HasField("homeBirthdayInfo"):
        return None
    info = message.eventInfo.homeBirthdayInfo
    assert (info.bannerAssetId, info.order) == ("img_banner_l_user-birthday", BANNER_ORDER)
    return info.isRemainingUnwatched, info.isRemainingReceivableReward


def opens(reply):
    """What the client would open by itself after this reply."""
    return (reply.birthdayAdvInfo.birthdayId if reply.HasField("birthdayAdvInfo") else None,
            reply.birthdayRemindInfo.assetId if reply.HasField("birthdayRemindInfo") else None)


def comes(kit):
    return [row.birthdayAdvInfo.birthdayId for row in kit.rpc(TOP).birthdayInfos]


def watch(kit, *names, year=2027):
    for name in names:
        reply = kit.rpc(WATCH, birthdayId=f"{year}-char-{name}")
    return list(reply.unwatchAdvBirthdayIds), list(reply.receivableRewardBirthdayIds)


def received(reply):
    return [row.resourceId.split("-")[3] for row in reply.rewards]


def owned(kit):
    return [row.decorationId.split("-")[3] for row in kit.snapshot().decorations]


def rebirth(kit, month, day):
    """Change the saved date, which the game itself cannot do."""
    def change(tx):
        tx.snapshot.profile.birthMonth, tx.snapshot.profile.birthDay = month, day
    kit.mutate(change)


def test_the_whole_week_as_the_game_plays_it(kit):
    assert opens(kit.rpc(LOGIN)) == ("2027-char-c", None)
    assert watch(kit, "c") == (["2027-char-e", "2027-char-d"], ["2027-char-c"])  # Before the scene opens.
    top = kit.rpc(TOP)
    assert [(row.birthdayAdvInfo.birthdayId, row.birthdayAdvInfo.advAssetId) for row in top.birthdayInfos] == [
        ("2027-char-" + name, "userhbd_01_" + name) for name in "ced"]
    assert list(top.unwatchedAdvBirthdayIds) == ["2027-char-e", "2027-char-d"]
    assert list(top.receivableRewardBirthdayIds) == ["2027-char-c"]
    kit.rpc(LOG, birthdayId="2027-char-c", isSkip=True)
    assert home(kit) == (True, True)
    # The client logs in again when it returns to Home after a greeting. A second greeting would never end.
    assert opens(kit.rpc(LOGIN)) == (None, None)
    assert watch(kit, "e", "d") == ([], ["2027-char-c", "2027-char-e", "2027-char-d"])
    assert home(kit) == (False, True)
    before = kit.snapshot()
    reply = kit.rpc(REWARD, request_id="1")
    assert received(reply) == ["c", "e", "d"] and all(row.isNew and row.amountI64 == 1 for row in reply.rewards)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert owned(kit) == ["c", "e", "d"]
    assert home(kit) == (False, False)  # The scenes stay open for the rest of the week.
    assert comes(kit) == ["2027-char-c", "2027-char-e", "2027-char-d"]
    assert kit.state.snapshot("player")[0].endswith(UNKNOWN)
    assert kit.state.feature_state("other", "birthday", kit.schema.fingerprint) is None


def test_nothing_changes_before_the_first_scene(kit):
    kit.rpc(LOGIN)
    saved = kit.dump()
    assert opens(kit.rpc(LOGIN)) == ("2027-char-c", None)  # A login whose reply was lost.
    comes(kit)
    home(kit)
    assert kit.dump() == saved


@pytest.mark.parametrize("favorites, expected", [
    ((), ("e", "d", "b")),  # Reliability 90, then the lower order of two equal ones.
    (("char-a",), ("a", "e", "d")), (("char-new", "char-a", "char-c"), ("new", "a", "c")),
    (("char-stranger", "char-b", "char-e"), ("b", "e", "d"))])
def test_favorites_come_first_and_reliability_fills_the_three_places(tmp_path, favorites, expected):
    kit = new_kit(tmp_path, born(favorites=favorites))
    assert comes(kit) == ["2027-char-" + name for name in expected]


@pytest.mark.parametrize("owned_idols, expected", [
    (3, ("b", "a", "c")), (2, ("b", "a", "new")), (0, ("new", "e", "d"))])
def test_an_account_with_few_idols_still_fills_every_place(tmp_path, owned_idols, expected):
    def edit(snapshot):
        born(favorites=())(snapshot)
        del snapshot.characters[owned_idols:]
    # The screen cannot open with fewer than three, so idols that the account lacks come last, by their order.
    assert comes(new_kit(tmp_path, edit)) == ["2027-char-" + name for name in expected]


@pytest.mark.parametrize("favorites", ["abcde", "acde"])
def test_the_five_favorites_of_a_new_account_are_nobodys_choice(tmp_path, favorites):
    # The game can remove one of the five and save the rest, but it adds none while three or more are left.
    kit = new_kit(tmp_path, born(favorites=["char-" + name for name in favorites]))
    assert comes(kit) == ["2027-char-e", "2027-char-d", "2027-char-b"]
    kit.send(kit.application(), FAVORITES, favoriteCharacterIds=["char-b", "char-a", "char-c"])
    assert comes(kit) == ["2027-char-b", "2027-char-a", "2027-char-c"]


def test_the_idols_wear_the_basic_outfit_or_their_own(tmp_path):
    kit = new_kit(tmp_path, born(favorites=("char-a", "char-c")))
    assert [row.costumeId for row in kit.rpc(TOP).birthdayInfos] == ["cos-a-casl-00", "cos-c-day", "cos-e-day"]


def test_favorites_count_until_the_first_scene_and_never_after_it(kit):
    def favor(name):
        def change(tx):
            tx.snapshot.profile.favoriteCharacterIds[:] = ["char-" + name]
        kit.mutate(change)
    favor("a")
    assert comes(kit) == ["2027-char-a", "2027-char-e", "2027-char-d"]
    watch(kit, "a")
    favor("b")
    kit.reopen()
    assert comes(kit) == ["2027-char-a", "2027-char-e", "2027-char-d"]


def test_scenes_can_be_watched_in_any_order_and_again(kit):
    assert watch(kit, "d") == (["2027-char-c", "2027-char-e"], ["2027-char-d"])
    assert opens(kit.rpc(LOGIN)) == (None, None)
    saved = kit.dump()
    assert watch(kit, "d") == (["2027-char-c", "2027-char-e"], ["2027-char-d"])  # The reply was lost.
    assert kit.dump() == saved


@pytest.mark.parametrize("identity", ["", "char-c", "2027-char-a", "2026-char-c", "2027-char-nobody"])
def test_unknown_scenes_are_refused(kit, identity):
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, WATCH, birthdayId=identity)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LOG, birthdayId=identity)


def test_the_log_knows_only_opened_scenes(kit):
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LOG, birthdayId="2027-char-c")
    watch(kit, "c")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, LOG, birthdayId="2027-char-e")
    saved = kit.dump()
    kit.now = END  # A scene that ends after midnight is no error.
    kit.rpc(LOG, birthdayId="2027-char-c")
    assert kit.dump() == saved


def test_a_reward_is_paid_once_and_survives_a_lost_reply(kit):
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REWARD, request_id="1")
    watch(kit, "c")
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REWARD)  # Without a request identity.
    reply = kit.rpc(REWARD, request_id="1")
    assert received(reply) == ["c"]
    saved = kit.dump()
    kit.reopen()
    assert kit.rpc(REWARD, request_id="1") == reply
    assert kit.dump() == saved
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REWARD, request_id="2")
    watch(kit, "e")
    assert received(kit.rpc(REWARD, request_id="2")) == ["e"]


def test_an_owned_decoration_is_not_given_again(tmp_path):
    def edit(snapshot):
        born()(snapshot)
        for name in "ce":
            snapshot.decorations.add(decorationId=f"deco-user-birthday-{name}-01")
    kit = new_kit(tmp_path, edit)
    assert watch(kit, "c", "e") == (["2027-char-d"], [])
    assert home(kit) == (True, False)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REWARD, request_id="1")
    assert watch(kit, "d") == ([], ["2027-char-d"])
    assert received(kit.rpc(REWARD, request_id="1")) == ["d"]


@pytest.mark.parametrize("now, state", [
    (NOTICE - 1, None), (NOTICE, "notice"), (START - 1, "notice"), (START, "event"), (END - 1, "event"), (END, None)])
def test_the_week_and_the_notice_begin_and_end_at_midnight_in_japan(tmp_path, now, state):
    kit = new_kit(tmp_path, now=now)
    greeting, notice = opens(kit.rpc(LOGIN))
    assert (greeting, notice) == ("2027-char-c" if state == "event" else None,
                                  "user-birthday-advance-notice" if state == "notice" else None)
    assert (home(kit) is not None) == (state == "event")
    if state != "event":
        for path, fields in ((TOP, {}), (WATCH, {"birthdayId": "2027-char-c"}), (REWARD, {"request_id": "1"})):
            failure = kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, **fields)
            assert failure.error is ClientError.CONDITION_INVALID and failure.message == TEXTS["closed"]["ja"]


@pytest.mark.parametrize("birthday, first, last, year", [
    ((12, 29), (2027, 12, 29), (2028, 1, 4), 2027), ((1, 1), (2028, 1, 1), (2028, 1, 7), 2028),
    ((2, 29), (2027, 2, 28), (2027, 3, 6), 2027), ((2, 29), (2028, 2, 29), (2028, 3, 6), 2028),
    ((2, 28), (2028, 2, 28), (2028, 3, 5), 2028)])
def test_a_week_belongs_to_the_year_in_which_it_begins(tmp_path, birthday, first, last, year):
    assert (date(*last) - date(*first)).days == EVENT_DAYS - 1
    kit = new_kit(tmp_path, born(*birthday))
    for now, inside in ((jst_time(*first) - 1, False), (jst_time(*first), True),
                        (jst_time(*last) + DAY - 1, True), (jst_time(*last) + DAY, False)):
        kit.now = now
        assert (home(kit) is not None) is inside
        if inside:
            assert comes(kit)[0] == f"{year}-char-c"


def test_a_year_pays_once_whatever_happens_to_the_date_and_the_clock(kit):
    watch(kit, "c", "e", "d")
    kit.rpc(REWARD, request_id="1")
    rebirth(kit, 1, 14)  # Another date, in the same week and later in the same year.
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) == (False, False)
    rebirth(kit, 6, 1)
    kit.now = jst_time(2027, 6, 2)

    def favor(tx):
        tx.snapshot.profile.favoriteCharacterIds[:] = ["char-a", "char-b", "char-new"]
    kit.mutate(favor)
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) == (False, False)
    assert comes(kit) == ["2027-char-c", "2027-char-e", "2027-char-d"]
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REWARD, request_id="2")
    # A clock that runs ahead opens that year, and going back opens nothing twice.
    kit.now = jst_time(2029, 6, 1)
    assert opens(kit.rpc(LOGIN)) == ("2029-char-a", None)
    kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, WATCH, birthdayId="2027-char-c")
    watch(kit, "a", year=2029)
    assert received(kit.rpc(REWARD, request_id="3")) == ["a"]
    kit.now = jst_time(2027, 6, 3)
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) == (False, False)
    kit.now = jst_time(2028, 6, 1)
    assert opens(kit.rpc(LOGIN)) == ("2028-char-a", None)
    assert sorted(owned(kit)) == ["a", "c", "d", "e"]


def test_the_notice_is_shown_once_a_year(tmp_path):
    kit = new_kit(tmp_path, born(1, 3), now=jst_time(2026, 12, 28))
    reply = kit.rpc(LOGIN)
    notice = reply.birthdayRemindInfo
    assert (notice.assetId, notice.linkType) == ("user-birthday-advance-notice", 109)
    assert (notice.description, notice.linkTitle) == (TEXTS["notice_title"]["ja"], TEXTS["notice_button"]["ja"])
    link = notice.DESCRIPTOR.fields_by_name["linkType"].enum_type
    assert link.values_by_number[109].name == "LinkType_ProfileFavoriteCharacter"
    kit.rpc(NOTICED)
    saved = kit.dump()
    kit.rpc(NOTICED)  # The reply was lost.
    assert kit.dump() == saved
    for now in (jst_time(2026, 12, 29), jst_time(2027, 1, 2, 23)):
        kit.now = now
        assert opens(kit.rpc(LOGIN)) == (None, None)
    kit.now = jst_time(2027, 1, 3)
    assert opens(kit.rpc(LOGIN)) == ("2027-char-c", None)
    kit.now = jst_time(2027, 12, 27)
    assert opens(kit.rpc(LOGIN)) == (None, "user-birthday-advance-notice")


def test_a_notice_of_a_clock_that_ran_ahead_hides_no_other_year(tmp_path):
    kit = new_kit(tmp_path, born(1, 16), now=jst_time(2031, 1, 10))
    kit.rpc(NOTICED)
    for year in (2027, 2028, 2031):
        kit.now = jst_time(year, 1, 10)
        assert opens(kit.rpc(LOGIN)) == (None, "user-birthday-advance-notice")
        kit.rpc(NOTICED)
        assert opens(kit.rpc(LOGIN)) == (None, None)


def test_a_notice_that_is_answered_after_midnight_is_no_error(kit):
    saved = kit.dump()
    kit.rpc(NOTICED)
    assert kit.dump() == saved


def test_registering_a_birthday_opens_what_belongs_to_the_day(tmp_path):
    for month, day, expected in ((1, 16, ("2027-char-c", None)), (1, 10, ("2027-char-c", None)),
                                 (1, 20, (None, "user-birthday-advance-notice")), (1, 9, (None, None)),
                                 (7, 1, (None, None))):
        kit = new_kit(tmp_path / f"{month}-{day}", born(0, 0))
        assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) is None
        before = kit.snapshot()
        reply = kit.rpc(REGISTER, month=month, day=day)
        assert opens(reply) == expected == opens(kit.rpc(LOGIN))
        assert_reply_covers_changes(before, kit.snapshot(), reply)
        assert (kit.snapshot().profile.birthMonth, kit.snapshot().profile.birthDay) == (month, day)
        saved = kit.dump()
        assert kit.rpc(REGISTER, month=month, day=day) == reply  # The reply was lost.
        assert kit.dump() == saved
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REGISTER, month=3, day=3)
        kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, REGISTER, month=2, day=30)


@pytest.mark.parametrize("month, day", [(0, 0), (1, 0), (2, 30), (13, 16), (-1, 16), (1 << 40, 1 << 40)])
def test_a_date_that_does_not_exist_opens_nothing(tmp_path, month, day):
    kit = new_kit(tmp_path, born(month, day))
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) is None


@pytest.mark.parametrize("missing", [
    {"FunctionLock": [{"type": 32, "unlockConditionId": "cd-missing"}]},
    {"FunctionLock": [{"type": 31, "unlockConditionId": "cd-lock"}]},
    {"Decoration": masters()["Decoration"]}, {"Decoration": None}, {"Character": None}, {"Costume": None},
    {"Decoration": [{"id": f"deco-user-birthday-{name}-01"} for name in "ab"]}])
def test_the_event_stays_off_without_its_masters_or_its_function(tmp_path, missing):
    kit = new_kit(tmp_path, extra=missing)
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) is None
    for path, fields in ((TOP, {}), (WATCH, {"birthdayId": "2027-char-c"}), (REWARD, {"request_id": "1"})):
        kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, path, **fields)


def test_a_payload_of_another_version_has_no_event_and_still_logs_in(tmp_path):
    kit = new_kit(tmp_path, extra={"Decoration": None})
    (kit.master / "!version.txt").write_text("other")
    kit.reopen()
    assert opens(kit.rpc(LOGIN)) == (None, None)


@pytest.mark.parametrize("missing", [{"Decoration": [{"id": "deco-1"}]}, {"Decoration": None}, {"Character": None}])
def test_a_birthday_can_be_registered_while_the_event_is_off(tmp_path, missing):
    kit = new_kit(tmp_path, born(0, 0), missing)
    before = kit.snapshot()
    reply = kit.rpc(REGISTER, month=1, day=16)
    assert opens(reply) == (None, None)
    assert_reply_covers_changes(before, kit.snapshot(), reply)
    assert (kit.snapshot().profile.birthMonth, kit.snapshot().profile.birthDay) == (1, 16)
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REGISTER, month=3, day=3)


def test_an_unreadable_record_does_not_half_register(tmp_path):
    kit = new_kit(tmp_path, born(0, 0))
    kit.mutate(lambda tx: tx.store("birthday", good()))
    with kit.state.connect() as db:
        db.execute("UPDATE profile_feature_state SET response=? WHERE feature='birthday'", (b'{"version":2}',))
    kit.refused(RpcCode.FAILED_PRECONDITION, kit.rpc, REGISTER, month=1, day=16)


def test_the_media_account_keeps_its_own_registration(tmp_path):
    kit = new_kit(tmp_path, media_mode=True)
    assert not any(isinstance(feature, Birthdays) for feature in kit.context.features)
    assert kit.routes.handle(TOP, b"", None) is None


def test_the_whole_server_plays_the_event(kit):
    app = kit.application()
    assert opens(kit.send(app, LOGIN)) == ("2027-char-c", None)
    kit.send(app, WATCH, birthdayId="2027-char-c")
    assert kit.send(app, "/api.Home/Enter").eventInfo.homeBirthdayInfo.isRemainingReceivableReward
    assert received(kit.send(app, REWARD, request_id="7")) == ["c"]
    kit.now = END
    with pytest.raises(Exception, match="not open"):
        kit.send(app, TOP)
    assert dict(kit.error_metadata) == {"x-error-code": "3010",
                                        "x-error-message-bin": TEXTS["closed"]["ja"].encode()}


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_local_lines_follow_the_language_of_the_game(tmp_path, language):
    runtime = SimpleNamespace(language=language, reopened_conditions=frozenset(), photo_pictures=None)
    kit = new_kit(tmp_path, runtime=runtime)
    assert {row.text for row in kit.rpc(TOP).birthdayInfos} == {TEXTS["bubble"][language]}
    kit.now = NOTICE
    assert kit.rpc(LOGIN).birthdayRemindInfo.description == TEXTS["notice_title"][language]


def test_every_local_line_exists_in_every_language():
    for lines in TEXTS.values():
        assert tuple(lines) == LANGUAGES and all(lines.values())
    # The bubble has room for two short lines.
    assert all(line.count("\n") == 1 and max(map(len, line.split("\n"))) <= 8 for line in TEXTS["bubble"].values())


def good():
    return {"version": 1, "notice": 2027, "years": {"2027": {
        "idols": ["char-a", "char-b", "char-c"], "watched": ["char-b"]}}}


@pytest.mark.parametrize("change", [
    {"version": 2}, {"more": 1}, {"notice": "2027"}, {"notice": -1}, {"notice": True}, {"years": []},
    {"years": {"27": good()["years"]["2027"]}}, {"years": {"2027": []}}, {"years": {"2027": {"idols": ["a", "b", "c"]}}},
    *({"years": {"2027": {"idols": idols, "watched": watched}}} for idols, watched in (
        (["a", "b"], []), (["a", "b", "b"], []), (["a", "b", "c", "c"], []), (["a", "b", ""], []), (["a", "b", 3], []),
        ("abc", []), (["a", "b", "c"], ["d"]), (["a", "b", "c"], ["a", "a"]), (["a", "b", "c"], [["a"]])))])
def test_a_record_of_another_shape_is_refused(change):
    check_birthday(good())
    with pytest.raises(ValueError):
        check_birthday({**good(), **change})


@pytest.mark.parametrize("key", ["version", "notice", "years"])
def test_a_record_without_a_key_is_refused(key):
    document = good()
    del document[key]
    with pytest.raises(ValueError):
        check_birthday(document)


def test_a_record_with_idols_of_another_version_does_not_stop_the_login(kit):
    document = {"version": 1, "notice": 0, "years": {"2027": {"idols": ["char-a", "char-b", "char-x"], "watched": []}}}
    kit.mutate(lambda tx: tx.store("birthday", document))
    assert opens(kit.rpc(LOGIN)) == (None, None) and home(kit) is None


def test_the_original_masters_offer_twenty_idols():
    folder = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not folder:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original birthday rows")
    context = SimpleNamespace(schema=schema(), catalog=MasterCatalog(Path(folder)), state=None, profile="player")
    feature = Birthdays(context)
    assert len(feature._idols) == 20 and len({idol.order for idol in feature._idols.values()}) == 20
    costumes = context.catalog.ids("Costume")
    for name, idol in feature._idols.items():
        assert idol.costume == birthday.OUTFIT.format(name.removeprefix("char-"))
        assert costumes[idol.costume]["characterId"] == name and costumes[idol.costume]["sdAssetId"]
    assert feature._condition == "cd-function_lock-birthday"
    start, = (row["tutorialPhotoShootingCharacterIds"] for row in context.catalog.rows("Setting"))
    assert len(start) == 5  # The favourites of a new account, more than the game lets the player choose.


def test_both_resource_catalogues_hold_everything_that_the_event_names():
    archive = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not archive:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    with zipfile.ZipFile(archive) as saved:
        def read(suffix):
            name, = (entry for entry in saved.namelist() if entry.endswith(suffix))
            return saved.read(name)
        costumes = {row["id"]: row for row in json.loads(read("master-json/Costume.json"))}
        for folder in ("public-octo", "public-octo-ios"):
            manifest = read(folder + "/manifest.pb")
            names = ["img_banner_l_user-birthday", "img_dokan_free_user-birthday-advance-notice"]
            for idol in ("ai aoi chs hrk kan kkr kor ktn mei mhk ngs rei rio rui ski skr smr suz szk yu").split():
                names += [f"adv_userhbd_01_{idol}.txt", f"img_deco_full_user-birthday-{idol}-01",
                          "spi_sd_chr_cos_" + costumes[birthday.OUTFIT.format(idol)]["sdAssetId"] + ".skl"]
            assert not [name for name in names if name.encode() not in manifest]
