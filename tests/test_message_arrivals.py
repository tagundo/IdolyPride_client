"""New conversations of the ordinary account: when they come, and what reading them brings."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, Kit, assert_reply_covers_changes, masters, quiet, schema
from idoly_local import message_arrivals as arrivals
from idoly_local import messages
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.feature_context import FeatureContext
from idoly_local.gameplay import seed_starter_profile
from idoly_local.photo_create import PhotoCreation
from idoly_local.runtime_facts import RuntimeFacts
from idoly_local.state import State
from test_messages import (BAD, CALL, FINISH, GROUPS, HISTORY, NOT_YET, RECEIVE, SAVE, TIMELINE, line, screen, talk)

LOGIN, USER = "/api.Home/Login", "/api.User/Get"
MINUTE = 60_000
JST = timezone(timedelta(hours=9))


def jst(day, hour, minute=0):
    """A JST time in January 2027, in milliseconds."""
    return round(datetime(2027, 1, day, hour, minute, tzinfo=JST).timestamp() * 1000)


def reliability(idol, amount):
    return {"id": f"cd-{idol}-{amount}", "settings": [
        {"reliability": {"characterId": "char-" + idol, "reliabilityGte": amount}}]}


def named(identity, idol, condition, *lines):
    row = talk(identity, "group-" + idol, *(lines or (line("1"),)))
    return {**row, "characterId": "char-" + idol, "unlockConditionId": condition}


def gain(row, amount, idol="char-a"):
    return {**row, "reliability": amount, "characterId": idol}


BRANCH = (line("1", "2-1", "2-2"), line("2-1", "3-1", mine=True), line("2-2", "3-2", mine=True), line("3-1", "4"),
          line("3-2", "4"), line("4", "5", call="call-inside"), line("5", "6-1", "6-2"),
          line("6-1", mine=True), gain(line("6-2", mine=True), 2, ""))


def tables(**changes):
    idols = ("a", "b", "c", "d", "e")
    return {
        "Setting": [masters()["Setting"][0] | {"tutorialMessageId": "talk-tutorial", "messageExcludeTimeStart": "0",
                                               "messageExcludeTimeEnd": "28800000"}],
        "MessageGroup": [{"id": "group-" + name, "characterIds": ["char-a"]} for name in (*idols, "vns", "z")],
        "Message": [
            named("talk-a-1", "a", "cd-a-3", *BRANCH), named("talk-a-2", "a", "cd-a-5"),
            named("talk-after", "b", "cd-after"), named("talk-b-1", "b", "cd-b-3", line("1", "2"), gain(line("2"), 2)),
            named("talk-c-1", "c", "cd-c-3"), named("talk-card", "c", "cd-story"), named("talk-d-1", "d", "cd-d-3"),
            named("talk-event", "d", ""), named("talk-over", "e", "cd-over"),
            named("talk-tutorial", "z", "cd-first", line("1", "2"), line("2", mine=True)) | {"characterId": "char-a"},
            *(named(arrivals._NOTICE + name, "vns", "cd-area") for name in ("activity-promotion", "photo-shooting"))],
        "Telephone": [{"id": identity, "messageGroupId": "group-a", "assetId": identity, "unlockConditionId": condition}
                      for identity, condition in (("call-after", "cd-after"), ("call-inside", ""))],
        "Condition": masters()["Condition"] + [
            *(reliability(name, 3) for name in idols), reliability("a", 5),
            {"id": "cd-after", "settings": [{"finishedMessage": {"messageId": "talk-a-1"}}]},
            {"id": "cd-first", "settings": [{"managerLevel": {"levelGte": 1, "levelLte": 0}}]},
            {"id": "cd-area", "settings": [{"clearArea": {"areaId": "area-main-002"}}]},
            {"id": "cd-over", "settings": [{"term": {"nowAfter": "-9000000000000", "nowBefore": "-8000000000000"}}]},
            {"id": "cd-story", "settings": [{"readStory": {"storyId": "st-card-a-3"}}]}],
        **changes}


@pytest.fixture(autouse=True)
def no_other_topic(monkeypatch):
    """Every function with a tutorial has a notice, so a new one would change these conversations."""
    quiet(monkeypatch)


class Game:
    """One account of the whole server, played through its RPCs."""

    def __init__(self, tmp_path, monkeypatch, *, edit=None, changes=None, now=NOON, **options):
        def tutorial(snapshot):
            snapshot.messages.add(messageId="talk-tutorial", messageStatusType=4, arrivedTime=1)
            (edit or (lambda value: None))(snapshot)

        self.kit = Kit(tmp_path, tables=tables(**(changes or {})), edit=tutorial, now=now, **options)
        monkeypatch.setattr(messages, "_now_ms", lambda: self.kit.now)
        self.requests = 0
        self.open()

    def open(self):
        self.kit.reopen()
        self.app = self.kit.application()

    def send(self, path, **fields):
        self.requests += 1
        before = self.kit.snapshot()
        reply = self.kit.send(self.app, path, request_id=fields.pop("request_id", str(self.requests)), **fields)
        assert_reply_covers_changes(before, self.kit.snapshot(), reply)
        return reply

    def ask(self, path, request_id="900", **fields):
        """Skip the login of ``send``, which writes a session row."""
        body = self.kit.schema.request_type(path)(**fields).SerializeToString()
        raw = self.app.features.handle(path, body, request_id) or self.app.tutorial_messages.handle(path, body)
        return self.kit.schema.response_type(path).FromString(raw)

    def refused(self, code, path, **fields):
        return self.kit.refused(code, self.ask, path, **fields)

    def gain(self, idol, amount):
        """An action that raises the reliability of an idol, for example a talk at Home."""
        def change(tx):
            row = next(row for row in tx.snapshot.characters if row.characterId == "char-" + idol)
            row.reliability = amount
            tx.touch(row)
        return self.app.features.context.mutate(LOGIN, b"", change)

    def states(self):
        return {row.messageId: row.messageStatusType for row in self.kit.snapshot().messages
                if row.messageId != "talk-tutorial"}

    def times(self):
        return {row.messageId: row.scheduledTime for row in self.kit.snapshot().messageSchedules}

    def document(self):
        return self.app.features.context.document("messages")

    def reliability(self, idol):
        return next(row.reliability for row in self.kit.snapshot().characters if row.characterId == "char-" + idol)

    def arrive(self, identity):
        """The game's own timer: it asks for a conversation as soon as that is due."""
        self.kit.now = self.times()[identity]
        return self.send(RECEIVE, messageIds=[identity])

    def where(self, group):
        info = next(row for row in self.send(GROUPS).infos if row.messageGroupId == group).latestTimelineInfo
        return {"messageGroupId": group, "timelineId": info.timelineId}

    def read(self, identity, *picks):
        """Open a conversation, answer it and reach its end."""
        group = next(row["messageGroupId"] for row in tables()["Message"] if row["id"] == identity)
        return self.send(FINISH, selectMessageDetailIds=picks, **self.where(group))


@pytest.fixture
def game(tmp_path, monkeypatch):
    game = Game(tmp_path, monkeypatch)
    game.send(LOGIN)
    return game


def delay(identity):
    shortest, longest = arrivals.DELAY_MINUTES
    minutes = shortest + arrivals.crc32(identity.encode()) % (longest - shortest + 1)
    assert 60 <= minutes <= 120
    return minutes * MINUTE


def everything(snapshot):
    """A long-played account: every idol is close and every story read."""
    for row in snapshot.characters:
        row.reliability = 5
    snapshot.stories.add(storyId="st-card-a-3", statusType=2)
    snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)


def test_a_new_conversation_is_planned_with_the_action_that_opens_it(game):
    """Official capture 2026-09-13_a12/00056: status Scheduled and a time about 105 minutes ahead."""
    assert game.states() == {} and game.document() == {"version": 1, "backlog": [], "lines": {}}
    reply = game.kit.schema.response_type(LOGIN).FromString(game.gain("a", 4)).commonResponse.updatedData
    assert [(row.messageId, row.messageStatusType, row.arrivedTime) for row in reply.messages] == [("talk-a-1", 2, 0)]
    assert [(row.messageId, row.scheduledTime) for row in reply.messageSchedules] == [
        ("talk-a-1", NOON + delay("talk-a-1"))]
    # Not in the screens before its time, and never planned twice.
    assert [row.messageGroupId for row in game.send(GROUPS).infos] == ["group-z"]
    game.refused(NOT_YET, TIMELINE, messageGroupId="group-a")
    game.open()
    assert not game.send(LOGIN).commonResponse.updatedData.messages


def test_the_due_conversation_is_received_with_its_planned_time(game):
    game.gain("a", 4)
    due = game.times()["talk-a-1"]
    game.kit.now = due - 2 * MINUTE
    game.refused(NOT_YET, RECEIVE, messageIds=["talk-a-1"])
    game.kit.now = due - MINUTE // 2  # The game's clock may run a little ahead of the server's.
    row = game.send(RECEIVE, messageIds=["talk-a-1"]).commonResponse.updatedData.messages[0]
    assert (row.messageId, row.messageStatusType, row.arrivedTime) == ("talk-a-1", 3, due)
    assert game.times() == {"talk-a-1": due}  # The official account keeps it until the end.
    before = game.kit.dump()
    again = game.ask(RECEIVE, messageIds=["talk-a-1"])
    assert list(again.commonResponse.updatedData.messages) == [row]
    assert game.kit.dump() == before


def test_the_server_receives_what_the_game_could_not_ask_for(game):
    """The game forgets a plan whose time passed before it was told (0x46262e4)."""
    game.gain("a", 4)
    due = game.times()["talk-a-1"]
    game.kit.now = due + 3 * DAY
    game.open()
    row = game.send(LOGIN).commonResponse.updatedData.messages[0]
    assert (row.messageId, row.messageStatusType, row.arrivedTime) == ("talk-a-1", 3, due)
    assert game.send(RECEIVE, messageIds=["talk-a-1"]).commonResponse.updatedData.messages[0] == row


@pytest.mark.parametrize("code, wanted", [
    (NOT_YET, []), (NOT_YET, ["nothing"]), (NOT_YET, ["talk-b-1"]), (NOT_YET, ["talk-event"]),
    (NOT_YET, ["talk-a-1", "talk-b-1"]), (NOT_YET, ["talk-tutorial", "talk-c-1"])])
def test_nothing_else_can_be_received(game, code, wanted):
    game.gain("a", 4)
    game.kit.now = game.times()["talk-a-1"]
    game.refused(code, RECEIVE, messageIds=wanted)


def test_conversations_of_several_idols_come_one_after_another(game):
    for idol in ("d", "b", "a"):
        game.gain(idol, 9)
    times = game.times()
    assert times["talk-d-1"] == NOON + delay("talk-d-1")
    assert times["talk-b-1"] == times["talk-d-1"] + delay("talk-b-1")
    assert times["talk-a-1"] == times["talk-b-1"] + delay("talk-a-1")
    # One at a time for each group: the second one of the first idol waits for the first.
    assert "talk-a-2" not in times and set(game.states().values()) == {2}


def test_nothing_arrives_at_night_or_is_planned_more_than_a_day_ahead(tmp_path, monkeypatch):
    idols = [f"{number:02}" for number in range(14)]
    game = Game(tmp_path, monkeypatch, now=jst(16, 21, 30), changes={
        "MessageGroup": [{"id": "group-" + name, "characterIds": ["char-a"]} for name in ("z", *idols)], "Telephone": [
            {"id": "call-after", "messageGroupId": "group-z", "assetId": "call", "unlockConditionId": "cd-after"}],
        "Message": [named("talk-" + name, name, "cd-a-3") for name in idols] + tables()["Message"][9:10]})
    game.send(LOGIN)
    game.gain("a", 3)
    times = sorted(game.times().values())
    assert times[0] < jst(17, 0) and jst(17, 8) in times and times[-1] <= game.kit.now + DAY
    assert all(row.hour >= 8 for row in (datetime.fromtimestamp(value / 1000, JST) for value in times))
    assert all(60 * MINUTE <= later - sooner for sooner, later in zip(times, times[1:]))
    assert 8 <= len(times) < len(idols)
    # The rest follows while the first ones arrive, never more than a day ahead.
    game.kit.now = times[4]
    game.send(LOGIN)
    assert len(game.times()) > len(times) and max(game.times().values()) <= game.kit.now + DAY


@pytest.mark.parametrize("now, wanted", [
    (jst(16, 22, 30), jst(17, 8)), (jst(17, 0), jst(17, 8)), (jst(17, 6), jst(17, 8)), (jst(17, 7), None),
    (jst(16, 21, 59), None)])
def test_the_quiet_hours_of_the_original_setting(tmp_path, monkeypatch, now, wanted):
    monkeypatch.setattr(arrivals, "DELAY_MINUTES", (120, 120))
    game = Game(tmp_path, monkeypatch, now=now)
    game.send(LOGIN)
    game.gain("a", 3)
    assert game.times() == {"talk-a-1": wanted or now + 2 * HOUR}


def test_a_long_played_account_is_not_flooded(tmp_path, monkeypatch):
    """What was open before the update comes one by one, and only while nothing is unread."""
    game = Game(tmp_path, monkeypatch, edit=everything)
    login = game.send(LOGIN).commonResponse.updatedData
    assert [row.messageId for row in login.messages] == ["talk-a-1"] and len(login.messageSchedules) == 1
    backlog = {"talk-a-1", "talk-a-2", "talk-b-1", "talk-c-1", "talk-card", "talk-d-1",
               arrivals._NOTICE + "activity-promotion", arrivals._NOTICE + "photo-shooting"}
    assert set(game.document()["backlog"]) == backlog
    game.kit.now += 5 * DAY
    for _ in range(3):
        game.send(LOGIN)
    assert game.states() == {"talk-a-1": 3}
    order = []
    for _ in range(8):
        unread = [identity for identity, state in game.states().items() if state == 3]
        assert len(unread) <= 1
        order += unread
        for identity in unread:
            game.read(identity, "2-1", "6-1") if identity == "talk-a-1" else game.read(identity)
        waiting = [identity for identity, state in game.states().items() if state == 2]
        assert len(waiting) <= 1
        if waiting:
            assert game.times()[waiting[0]] >= game.kit.now + HOUR
            game.arrive(waiting[0])
    # Everybody gets a turn. The talk after the first one is new and comes before the rest.
    assert order == ["talk-a-1", "talk-after", "talk-c-1", "talk-d-1", "talk-a-2", "talk-b-1", "talk-card"]
    assert set(game.states().values()) == {4}


def test_new_conversations_come_before_the_backlog(tmp_path, monkeypatch):
    def edit(snapshot):
        everything(snapshot)
        next(row for row in snapshot.characters if row.characterId == "char-b").reliability = 0

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(LOGIN)
    assert "talk-b-1" not in game.document()["backlog"]
    game.arrive("talk-a-1")
    game.gain("b", 3)  # An unread talk of another idol does not hold it back.
    assert game.states() == {"talk-a-1": 3, "talk-b-1": 2}


def test_an_imported_official_account_keeps_its_waiting_rows(tmp_path, monkeypatch):
    """Shape of official capture 2026-09-13_a12: one unread talk, the others of its group Unlocked without a time."""
    def edit(snapshot):
        everything(snapshot)
        for identity, state in (("talk-a-1", 3), ("talk-a-2", 1), ("talk-b-1", 1)):
            time = NOON - DAY if state == 3 else 0
            snapshot.messages.add(messageId=identity, messageStatusType=state, arrivedTime=time)
            snapshot.messageSchedules.add(messageId=identity, scheduledTime=time)

    game = Game(tmp_path, monkeypatch, edit=edit, starter_version=0)
    before = game.kit.snapshot()
    reply = game.send(LOGIN).commonResponse.updatedData
    after = game.kit.snapshot()
    assert not reply.messages and not reply.messageSchedules
    assert (after.messages, after.messageSchedules) == (before.messages, before.messageSchedules)
    game.read("talk-a-1", "2-1", "6-1")
    assert game.states() == {"talk-a-1": 4, "talk-a-2": 1, "talk-b-1": 1, "talk-after": 2}
    game.arrive("talk-after")
    game.read("talk-after")
    game.arrive("talk-c-1")
    game.read("talk-c-1")
    game.arrive("talk-d-1")
    game.read("talk-d-1")
    assert game.states()["talk-a-2"] == 2 and len([row for row in game.kit.snapshot().messages
                                                   if row.messageId == "talk-a-2"]) == 1


@pytest.mark.parametrize("time", [None, 0, NOON + 400 * DAY])
def test_a_plan_without_a_usable_time_gets_a_new_one(tmp_path, monkeypatch, time):
    """The clock of the phone may have been far ahead for a while."""
    def edit(snapshot):
        snapshot.messages.add(messageId="talk-b-1", messageStatusType=2)
        if time is not None:
            snapshot.messageSchedules.add(messageId="talk-b-1", scheduledTime=time)

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(LOGIN)
    assert game.times() == {"talk-b-1": NOON + delay("talk-b-1")}
    game.gain("a", 3)
    assert game.times()["talk-a-1"] == game.times()["talk-b-1"] + delay("talk-a-1")


def test_a_closed_period_an_event_and_the_opening_talk_never_arrive(tmp_path, monkeypatch):
    game = Game(tmp_path, monkeypatch, edit=lambda snapshot: snapshot.messages.pop())
    game.send(LOGIN)
    for idol in ("d", "e"):
        game.gain(idol, 900)
    assert game.states() == {"talk-d-1": 2} and game.document()["backlog"] == []


@pytest.mark.parametrize("named", ["tutorials", "announces"])
def test_function_notices_need_a_function_that_can_be_played(tmp_path, monkeypatch, named):
    game = Game(tmp_path, monkeypatch)
    game.send(LOGIN)
    game.gain("a", 0)

    def clear(tx):
        tx.snapshot.areas.add(areaId="area-main-002", clearQuestCount=1)
        tx.touch(tx.snapshot.areas[-1])

    game.app.features.context.mutate(LOGIN, b"", clear)
    assert game.states() == {}
    monkeypatch.setattr(PhotoCreation, named, frozenset({2, 46, 48}))  # As while the game can save photos.
    game.send(LOGIN)
    assert game.states() == {arrivals._NOTICE + "photo-shooting": 2}


@pytest.mark.parametrize("step", [0, 130, 140])
def test_nothing_arrives_during_the_opening_tutorial(tmp_path, monkeypatch, step):
    def edit(snapshot):
        everything(snapshot)
        snapshot.tutorials[0].step = step

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(LOGIN)
    assert game.states() == {} and game.document() is None


# Reading -------------------------------------------------------------------

def arrived(tmp_path, monkeypatch, **options):
    game = Game(tmp_path, monkeypatch, **options)
    game.send(LOGIN)
    game.gain("a", 3)
    game.arrive("talk-a-1")
    return game


def test_a_conversation_goes_on_where_it_was_left(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    where, master = game.where("group-a"), tables()["Message"][0]

    def shown():
        info = game.send(GROUPS).infos[0].latestTimelineInfo
        assert game.send(TIMELINE, messageGroupId="group-a").infos[0] == info and not info.finished
        return info.lastMessageDetailId, list(info.selectMessageDetailIds), screen(master, info, latest=True)

    assert shown() == ("", [], ["1"])
    game.send(SAVE, messageDetailId="1", **where)
    assert shown() == ("1", [], ["1"])
    # As official capture 2026-09-14_a12r/00088: the reply, then the line that answered it.
    game.send(SAVE, messageDetailId="3-2", selectMessageDetailIds=["2-2"], **where)
    game.open()
    assert shown() == ("3-2", ["2-2"], ["1", "2-2", "3-2"])
    before = game.kit.dump()
    game.ask(SAVE, messageDetailId="3-2", selectMessageDetailIds=["2-2"], **where)
    assert game.kit.dump() == before
    assert game.document()["lines"] == {"talk-a-1": "3-2"} and game.reliability("a") == 3
    game.send(FINISH, selectMessageDetailIds=["2-2", "6-1"], **where)
    assert game.document()["lines"] == {}


def test_the_end_pays_reliability_once_and_brings_the_calls(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    where = game.where("group-a")
    fields = {"selectMessageDetailIds": ["2-2", "6-2"], **where}
    reply = game.send(FINISH, request_id="800", **fields)
    updated = reply.commonResponse.updatedData
    # The gain stands on a line of the player, so it belongs to the idol who wrote first.
    assert reply.isReliabilityUp
    assert [(row.characterId, row.reliability) for row in updated.characters] == [("char-a", 5)]
    assert [row.messageId for row in reply.commonResponse.deletedData.messageSchedules] == ["talk-a-1"]
    assert {row.telephoneId: row.telephoneStatusType for row in updated.telephones} == {
        "call-inside": 4, "call-after": 3}
    rows = {row.messageId: row for row in updated.messages}
    assert (rows["talk-a-1"].messageStatusType, list(rows["talk-a-1"].selectMessageDetailIds)) == (4, ["2-2", "6-2"])
    # What it opens is planned in the same reply: the idol's second talk and the one that waited for this end.
    assert {identity: row.messageStatusType for identity, row in rows.items()} == {
        "talk-a-1": 4, "talk-after": 2, "talk-a-2": 2}
    before = game.kit.snapshot()
    assert game.ask(FINISH, request_id="800", **fields) == reply
    late = game.send(FINISH, **fields)  # The same request with another identity.
    assert not late.isReliabilityUp
    assert [row.messageStatusType for row in late.commonResponse.updatedData.messages] == [4]
    game.open()
    assert game.kit.snapshot() == before and game.times().keys() == {"talk-after", "talk-a-2"}
    game.send(CALL, telephoneId="call-after")


def test_a_branch_without_reliability_pays_none(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    reply = game.read("talk-a-1", "2-1", "6-1")
    assert not reply.isReliabilityUp and not reply.commonResponse.updatedData.characters and game.reliability("a") == 3


def test_a_group_talk_pays_the_idols_who_have_joined(tmp_path, monkeypatch):
    lines = (gain(line("1", "2"), 2, "char-new"), gain(line("2", "3"), 2, "char-b"), gain(line("3"), 1, "char-b"))
    game = arrived(tmp_path, monkeypatch, changes={
        "Message": [named("talk-a-1", "a", "cd-a-3", *lines), *tables()["Message"][9:10]],
        "Telephone": tables()["Telephone"][:1]})
    assert [(row.characterId, row.reliability) for row in
            game.read("talk-a-1").commonResponse.updatedData.characters] == [("char-b", 3)]


@pytest.mark.parametrize("path, code, fields", [
    (SAVE, BAD, {"messageDetailId": "3-1", "selectMessageDetailIds": ["2-2"]}),
    (SAVE, BAD, {"messageDetailId": "3-1"}), (SAVE, BAD, {"messageDetailId": "nothing"}), (SAVE, BAD, {}),
    (SAVE, BAD, {"messageDetailId": "1", "selectMessageDetailIds": ["1"]}),
    (SAVE, NOT_YET, {"messageDetailId": "1", "timelineId": 1}),
    (SAVE, NOT_YET, {"messageDetailId": "1", "messageGroupId": "group-b"}),
    (FINISH, BAD, {}), (FINISH, BAD, {"selectMessageDetailIds": ["2-1"]}),
    (FINISH, BAD, {"selectMessageDetailIds": ["6-1"]}), (FINISH, BAD, {"selectMessageDetailIds": ["2-1", "6-9"]}),
    (FINISH, NOT_YET, {"selectMessageDetailIds": ["2-1", "6-1"], "timelineId": 1})])
def test_a_wrong_line_reply_or_talk_changes_nothing(tmp_path, monkeypatch, path, code, fields):
    game = arrived(tmp_path, monkeypatch)
    game.refused(code, path, **{**game.where("group-a"), **fields})


def test_a_reply_that_the_device_kept_from_another_account_cannot_block_a_talk(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    game.read("talk-a-1", "2-2", "2-1", "6-1")
    row = next(row for row in game.kit.snapshot().messages if row.messageId == "talk-a-1")
    assert list(row.selectMessageDetailIds) == ["2-2", "6-1"]


def test_titles_and_missions_of_a_talk_arrive_with_its_end(tmp_path, monkeypatch):
    mission = {"id": "ms-talk", "categoryType": 3, "missionType": 4, "targetIds": ["cd-after"], "viewConditionId": "",
               "eventMissionId": "", "companyEnjoyCharacterId": "", "companyEnjoyCharacterMissionCategoryType": 0,
               "companyTrustMissionCategoryType": 0,
               "progresses": [{"threshold": "1", "rewardSetId": "rd_auto;stone;;30"}]}
    game = arrived(tmp_path, monkeypatch, changes={"EventMission": [], "Mission": [mission], "Emblem": [
        *masters()["Emblem"], {"id": "emb-talk", "autoProvideConditionId": "cd-after"}]})
    updated = game.read("talk-a-1", "2-1", "6-1").commonResponse.updatedData
    assert [(row.missionId, row.statusType) for row in updated.missions] == [("ms-talk", 2)]
    assert [row.resourceId for row in game.send("/api.Gift/List").gifts] == ["emb-talk"]


def test_a_finished_talk_can_be_read_again_with_other_replies(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    where = game.where("group-a")
    game.read("talk-a-1", "2-1", "6-1")
    game.refused(NOT_YET, SAVE, messageDetailId="1", **where)
    game.send(HISTORY, messageId="talk-a-1", selectMessageDetailIds=["2-2", "6-2"])
    assert game.reliability("a") == 3


# State ---------------------------------------------------------------------

def test_other_rows_unknown_fields_and_the_other_account_survive(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    game.read("talk-a-1", "2-1", "6-1")
    raw, _schema = game.kit.state.snapshot("player")
    other = game.kit.schema.response_type(USER).FromString(game.kit.state.snapshot("other")[0])
    assert UNKNOWN in raw and [row.messageId for row in other.messages] == ["talk-tutorial"]


def test_a_full_reliability_stays_within_its_field(tmp_path, monkeypatch):
    game = arrived(tmp_path, monkeypatch)
    game.gain("a", 2**31 - 2)
    game.read("talk-a-1", "2-1", "6-2")
    assert game.reliability("a") == 2**31 - 1


@pytest.mark.parametrize("document", [
    {}, {"version": 2, "backlog": [], "lines": {}}, {"version": 1, "backlog": {}, "lines": {}},
    {"version": 1, "backlog": []}, {"version": 1, "backlog": [1], "lines": {}},
    {"version": 1, "backlog": [""], "lines": {}},
    {"version": 1, "backlog": ["a", "a"], "lines": {}}, {"version": 1, "backlog": [], "lines": {"a": 1}},
    {"version": 1, "backlog": [], "lines": {"a": ""}}])
def test_an_unreadable_document_is_refused(document):
    with pytest.raises(ValueError):
        messages.check_messages(document)


def test_the_state_travels_with_an_account_and_an_import_starts_over(tmp_path, monkeypatch):
    game = Game(tmp_path, monkeypatch, edit=everything)
    game.send(LOGIN)
    game.arrive("talk-a-1")
    game.send(SAVE, messageDetailId="1", **game.where("group-a"))
    document, bundle = game.document(), game.kit.state.account_snapshot("player")[0]
    target = State(tmp_path / "second.db")
    target.replace_account("player", bundle)
    assert target.feature_state("player", "messages", game.kit.schema.fingerprint) == document
    # A bare snapshot holds no document: what is open by then is the backlog, not a flood of new talks.
    target.save_snapshot("player", game.kit.state.snapshot("player")[0], game.kit.schema.fingerprint)
    monkeypatch.setattr(game.kit, "state", target)
    game.kit.state.path = target.path
    game.open()
    game.send(LOGIN)
    assert game.states() == {"talk-a-1": 3} and len(game.document()["backlog"]) == len(document["backlog"]) - 1


def test_a_save_before_any_login_does_not_turn_the_backlog_into_news(tmp_path, monkeypatch):
    def edit(snapshot):
        everything(snapshot)
        snapshot.messages.add(messageId="talk-a-1", messageStatusType=3, arrivedTime=NOON)

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(SAVE, messageDetailId="1", **game.where("group-a"))
    assert "talk-b-1" in game.document()["backlog"] and game.states() == {"talk-a-1": 3}


@pytest.mark.parametrize("missing", ["Message", "Telephone", "MessageGroup"])
def test_without_the_tables_the_account_is_left_alone(tmp_path, monkeypatch, missing):
    game = Game(tmp_path, monkeypatch, edit=everything, changes={missing: None})
    game.send(LOGIN)
    assert game.states() == {} and game.document() is None


def test_a_damaged_table_does_not_lock_the_player_out(tmp_path, monkeypatch, caplog):
    game = Game(tmp_path, monkeypatch, edit=everything, changes={"Message": [{"id": "talk"}]})
    game.send(LOGIN)
    game.send(LOGIN)
    assert game.states() == {} and caplog.text.count("No conversation can arrive") == 1


def test_the_media_account_has_no_arrivals(tmp_path, monkeypatch):
    kit = Kit(tmp_path, tables=tables(), edit=everything, media_mode=True)
    assert not any(isinstance(feature, arrivals.MessageArrivals) for feature in kit.context.features)


# Original data ------------------------------------------------------------

@pytest.fixture(scope="module")
def original():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory or not (Path(directory) / "Message.json").is_file():
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to a complete original master-json directory")
    return Path(directory)


def test_which_original_conversations_can_arrive(original):
    context = FeatureContext(schema(), None, "player", original)
    feature = arrivals.MessageArrivals(context)
    found = feature._arrivals
    rows = {row["id"]: row for row in json.loads((original / "Message.json").read_text())}
    assert len(rows) == 1854 and len(found) == 985  # All with a condition but the opening one.
    assert all(not context.conditions.unsupported(arrival.condition) for arrival in found)
    assert sum(bool(arrival.story) for arrival in found) == 308
    notices = [arrival.identity for arrival in found if arrival.group == "message_group_vns"]
    assert notices == list(arrivals.NOTICES)  # Every notice is known and comes in the order of the areas.
    areas = [rows[identity]["unlockConditionId"] for identity in notices]
    assert areas == sorted(areas)
    functions = {row["type"] for row in json.loads((original / "Tutorial.json").read_text())}
    assert {tutorial for tutorial in arrivals.NOTICES.values() if tutorial} <= functions


def test_every_original_conversation_can_be_read_to_an_end(original):
    """Follow the first and the last reply of every branch, as Finish does."""
    source, gained = messages.library(original), {}
    for identity, talk_ in source.talks.items():
        for choose in (min, max):
            picks = []
            while talk_.following[talk_.path(picks)[-1]]:
                picks.append(choose(talk_.following[talk_.path(picks)[-1]]))
            path = talk_.path(picks)
            assert set(picks) <= set(path) <= talk_.following.keys() and path == talk_.path(picks, whole=True)
            if talk_.condition:
                gains = [talk_.gains[entry][1] for entry in path if entry in talk_.gains]
                gained.setdefault(identity, set()).add(sum(gains))
    amounts = [value for values in gained.values() for value in values]
    assert len(gained) == 986 and set(amounts) == {0, 2, 4}
    assert sum(values == {2} for values in gained.values()) == 960
    assert sum(values == {0} for values in gained.values()) == 24


class Original:
    """The whole server on the original masters, with one account."""

    def __init__(self, tmp_path, master, raw, now, starter_version=0):
        kit = self.kit = object.__new__(Kit)
        kit.schema, kit.now, kit.master, kit.media_mode, kit.runtime = schema(), now, master, False, RuntimeFacts()
        kit.state, self.requests = State(tmp_path / "state.db"), 0
        kit.state.save_snapshot("player", raw, kit.schema.fingerprint, starter_version=starter_version)
        self.app = Application(kit.schema, kit.state, FixtureStore(tmp_path / "none", kit.schema), "player",
                               master_dir=master)
        self.app.features.context.now_ms = lambda: kit.now
        self.talks = messages.library(master).talks

    send, states, times, document = Game.send, Game.states, Game.times, Game.document

    def open_talks(self):
        return [row.messageId for row in self.kit.snapshot().messages if row.messageStatusType in (2, 3)]

    def talk_at_home(self, idol):
        """A first Home talk, which pays 5 reliability."""
        read = {row.homeTalkId for row in self.kit.snapshot().homeTalks}
        rows = json.loads((self.kit.master / "HomeTalk.json").read_text())
        return self.send("/api.Home/ReadTalk", homeTalkId=next(
            row["homeTalkId"] for row in rows if row["characterId"] == idol and row["reliability"] == 5
            and row["homeTalkId"] not in read and not row["cardId"] and not row["conditionId"]))

    def read(self, identity, *, save=True):
        """Take the first reply everywhere, save the lines as the game does, and finish."""
        group, talk_, picks = self.talks[identity].group, self.talks[identity], []
        info = next(row for row in self.send(GROUPS).infos if row.messageGroupId == group).latestTimelineInfo
        assert (info.messageId, info.lastMessageDetailId, info.finished) == (identity, "", False)
        where = {"messageGroupId": group, "timelineId": info.timelineId}
        while talk_.following[talk_.path(picks)[-1]]:
            picks.append(talk_.following[talk_.path(picks)[-1]][0])
            if save and talk_.following[picks[-1]]:
                self.send(SAVE, messageDetailId=picks[-1], selectMessageDetailIds=picks, **where)
                shown = self.send(TIMELINE, messageGroupId=group).infos[0]
                assert (shown.lastMessageDetailId, shown.timelineId) == (picks[-1], info.timelineId)
        return self.send(FINISH, selectMessageDetailIds=picks, **where)

    def play(self, days):
        """Play through the coming days as the game does: receive what is due and read it at once."""
        arrived, end = [], self.kit.now + days * DAY
        while True:
            coming = {identity: self.times()[identity] for identity, state in self.states().items() if state == 2}
            if not coming or min(coming.values()) > end:
                self.kit.now = max(self.kit.now, end)
                return arrived
            identity = min(coming, key=coming.get)
            self.kit.now = coming[identity]
            row = self.send(RECEIVE, messageIds=[identity]).commonResponse.updatedData.messages[0]
            assert row.messageStatusType == 3 and row.arrivedTime == self.kit.now
            arrived.append((self.kit.now, identity))
            self.read(identity, save=False)


def official(name):
    folder = os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not folder:
        pytest.skip("Set IDOLY_OFFICIAL_USER_GET_DIR to decoded official User.Get files")
    for path in sorted(Path(folder).glob("*.bin")):
        snapshot = schema().response_type(USER).FromString(path.read_bytes())
        waiting = {row.messageId for row in snapshot.messages if row.messageStatusType == 1}
        smr = "message-story-smr-000-001" in {row.messageId for row in snapshot.messages}
        if (name == "first" and waiting and not smr) or (name == "second" and smr) or (
                name == "fresh" and not snapshot.messages):
            return snapshot
    pytest.skip("This official User.Get is not among the files")


@pytest.mark.parametrize("name, unread", [("first", 2), ("second", 3)])
def test_the_official_accounts_agree_with_the_rule_and_are_not_flooded(original, tmp_path, name, unread):
    """Two captures of one account that had cleared areas 1 to 9."""
    snapshot = official(name)
    now = snapshot.user.lastLoginTime
    game = Original(tmp_path, original, snapshot.SerializeToString(), now)
    # The official server had made a row of exactly those whose condition holds.
    context = game.app.features.context
    holds = {arrival.identity for arrival in context.features[-1]._arrivals
             if context.conditions.satisfied(arrival.condition, snapshot, now)}
    assert holds == {row.messageId for row in snapshot.messages} - {"message-skr-tutorial-001"}
    before = game.kit.snapshot()
    for _ in range(3):  # Three days in a row without reading anything.
        updated = game.send(LOGIN).commonResponse.updatedData
        assert not updated.messages and not updated.messageSchedules
        game.kit.now += DAY
    after = game.kit.snapshot()
    assert (after.messages, after.messageSchedules) == (before.messages, before.messageSchedules)
    assert len(game.open_talks()) == unread and len(game.document()["backlog"]) == 11
    infos = [row.latestTimelineInfo for row in game.send(GROUPS).infos]
    assert [row.messageId for row in infos if not row.finished] == [
        identity for identity in sorted(game.open_talks())]
    assert all((row.lastMessageDetailId == "") == (not row.finished) for row in infos)


def test_the_captured_talk_plans_the_captured_conversation(original, tmp_path):
    """Capture 2026-09-13_a12/00052 to 00056: Sumire reaches reliability 6, and her first talk is planned."""
    snapshot = official("first")
    game = Original(tmp_path, original, snapshot.SerializeToString(), snapshot.user.lastLoginTime)
    game.send(LOGIN)
    updated = game.talk_at_home("char-smr").commonResponse.updatedData
    assert [(row.messageId, row.messageStatusType, row.arrivedTime) for row in updated.messages] == [
        ("message-story-smr-000-001", 2, 0)]
    assert HOUR <= updated.messageSchedules[0].scheduledTime - game.kit.now <= 2 * HOUR


def test_reading_everything_lets_the_official_backlog_come_one_by_one(original, tmp_path):
    snapshot = official("second")
    game = Original(tmp_path, original, snapshot.SerializeToString(), snapshot.user.lastLoginTime)
    game.app.features.context.features[0].tutorials = frozenset(range(1, 50))  # As if every function were restored.
    game.send(LOGIN)
    ages = {row.characterId: row.reliability for row in snapshot.characters}
    for identity in game.open_talks():
        game.read(identity)
    raised = {row.characterId: row.reliability - ages[row.characterId] for row in game.kit.snapshot().characters}
    assert {idol: gain_ for idol, gain_ in raised.items() if gain_} == {"char-rui": 2, "char-smr": 2}
    assert len(game.open_talks()) == 1
    arrived_ = game.play(30)
    assert [identity.removeprefix(arrivals._NOTICE) for _time, identity in arrived_] == [
        name.removeprefix(arrivals._NOTICE) for name, tutorial in arrivals.NOTICES.items()
        if name in game.document()["backlog"] and tutorial]
    assert all(later - sooner >= HOUR for (sooner, _a), (later, _b) in zip(arrived_, arrived_[1:]))


def test_a_long_played_original_account_gets_one_conversation_at_a_time(original, tmp_path):
    snapshot = official("second")
    owned = {row.characterId for row in snapshot.characters}
    for row in json.loads((original / "Character.json").read_text()):
        if row["id"] not in owned:
            snapshot.characters.add(characterId=row["id"], activityLevel=1)
    for row in snapshot.characters:
        row.reliability = 600
    read = {row.storyId for row in snapshot.stories}
    for row in json.loads((original / "Story.json").read_text()):
        if row["id"] not in read:
            snapshot.stories.add(storyId=row["id"], statusType=2)
    for row in snapshot.messages:
        row.messageStatusType = max(row.messageStatusType, 4 * (row.messageStatusType == 3))
    game = Original(tmp_path, original, snapshot.SerializeToString(), snapshot.user.lastLoginTime)
    updated = game.send(LOGIN).commonResponse.updatedData
    assert len(updated.messages) == len(updated.messageSchedules) == 1 and len(game.document()["backlog"]) > 750
    came = game.play(4)
    assert 25 <= len(came) <= 50 and len({game.talks[identity].group for _time, identity in came[:20]}) == 20
    assert all(8 <= datetime.fromtimestamp(time / 1000, JST).hour for time, _identity in came)
    assert len(game.open_talks()) == 1


def test_a_new_local_account_gets_its_first_conversations_by_playing(original, tmp_path):
    state = State(tmp_path / "seed.db")
    seed_starter_profile(state, schema(), "player", original)
    snapshot = schema().response_type(USER).FromString(state.snapshot("player")[0])
    snapshot.tutorials[0].step, snapshot.user.tutorialClearedTime = 150, NOON
    game = Original(tmp_path, original, snapshot.SerializeToString(), NOON, starter_version=5)
    game.send(LOGIN)
    assert game.states() == {} and game.document()["backlog"] == []
    for row in snapshot.characters[:4]:
        game.talk_at_home(row.characterId)
    planned = game.states()
    assert len(planned) == 4 and set(planned.values()) == {2}
    came = game.play(2)
    assert [identity for _time, identity in came] == sorted(planned, key=lambda identity: dict(
        (name, time) for time, name in came)[identity])
    assert {row.reliability for row in game.kit.snapshot().characters if row.reliability} == {7}
    calls = game.kit.snapshot().telephones
    assert {messages.library(original).sources[row.telephoneId][0] for row in calls} <= set(planned)
