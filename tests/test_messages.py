"""Arrived conversations and phone calls, judged by the original client's rules."""
import json
import os
from pathlib import Path
import tracemalloc
from zipfile import ZipFile

import pytest

from feature_kit import DAY, HOUR, NOON, UNKNOWN, USER, Kit, assert_reply_covers_changes, masters, schema
from idoly_local import messages
from idoly_local.application import Application
from idoly_local.catalog import FixtureStore
from idoly_local.octo_manifest import Database
from idoly_local.restored_masters import decode_table
from idoly_local.rpc import RpcCode, RpcFailure
from idoly_local.state import State

GROUPS, TIMELINE = "/api.Message/ListGroup", "/api.Message/Timeline"
SAVE, FINISH, HISTORY = "/api.Message/Save", "/api.Message/Finish", "/api.Message/SaveHistory"
CALL, RING, END = "/api.Telephone/CallHistory", "/api.Telephone/Receive", "/api.Telephone/Finishes"
RECEIVE = "/api.Message/Receive"
BAD, NOT_YET = RpcCode.INVALID_ARGUMENT, RpcCode.FAILED_PRECONDITION


def line(identity, *following, mine=False, call=""):
    return {"messageDetailId": identity, "characterId": "" if mine else "char-a", "telephoneId": call,
            "choiceText": "reply" if mine else "", "nextMessageDetailIds": list(following)}


def talk(identity, group, *lines):
    return {"id": identity, "messageGroupId": group, "type": 1, "characterId": "char-a", "details": list(lines)}


def tables(**changes):
    """Two groups, one branching talk with a call inside, and calls of every origin."""
    return {
        "Setting": [masters()["Setting"][0] | {"tutorialMessageId": "talk-tutorial"}],
        "MessageGroup": [{"id": group, "characterIds": ["char-a"]} for group in ("group-a", "group-b", "group-z")],
        "Message": [
            # The original table is sorted as text, so "10" comes before "2".
            talk("talk-branch", "group-a", line("1", "2-1", "2-2"), line("10", "11-1", "11-2"),
                 line("11-1", mine=True), line("11-2", "12", mine=True), line("12"),
                 line("2-1", "3-1", mine=True), line("2-2", "3-2", mine=True), line("3-1", "4"), line("3-2", "4"),
                 line("4", "5", call="call-inside"), line("5", "10", mine=True)),
            talk("talk-short", "group-a", line("1", "2"), line("2")),
            talk("talk-tutorial", "group-z", line("1", "2"), line("2", mine=True)),
            talk("talk-unread", "group-b", line("1")),
            talk("talk-z", "group-z", line("1"))],
        "Telephone": [{"id": identity, "messageGroupId": "group-a", "assetId": identity, "unlockConditionId": condition}
                      for identity, condition in (("call-after", "cd-short"), ("call-birthday", ""),
                                                  ("call-inside", ""), ("call-level", "cd-level"),
                                                  ("call-unread", "cd-unread"))],
        "Condition": [{"id": "cd-short", "settings": [{"finishedMessage": {"messageId": "talk-short"}}]},
                      {"id": "cd-unread", "settings": [{"finishedMessage": {"messageId": "talk-unread"}}]},
                      {"id": "cd-level", "settings": [{"finishedMessage": {"messageId": "talk-short"},
                                                       "managerLevel": {"levelGte": 1, "levelLte": 9}}]}],
        **changes}


def finished(snapshot):
    for order, identity in enumerate(("talk-tutorial", "talk-branch", "talk-short")):
        snapshot.messages.add(messageId=identity, messageStatusType=4, arrivedTime=NOON - 9 * HOUR + order)
    snapshot.messages.add(messageId="talk-unread", messageStatusType=3, arrivedTime=NOON)


class Game:
    def __init__(self, tmp_path, monkeypatch, *, edit=finished, changes=None):
        self.kit = Kit(tmp_path, tables=tables(**(changes or {})), edit=edit)
        monkeypatch.setattr(messages, "_now_ms", lambda: self.kit.now)
        self.open()

    def open(self):
        self.kit.reopen()
        self.app = self.kit.application()

    def send(self, path, **fields):
        before = self.kit.snapshot()
        reply = self.kit.send(self.app, path, **fields)
        assert_reply_covers_changes(before, self.kit.snapshot(), reply)
        return reply

    def refused(self, code, path, **fields):
        return self.kit.refused(code, self.send_raw, path, **fields)

    def send_raw(self, path, **fields):
        """Skip the login of ``send``, which writes a session row."""
        body = self.kit.schema.request_type(path)(**fields).SerializeToString()
        return self.app.tutorial_messages.handle(path, body)

    def repeated(self, path, **fields):
        """Ask for something again, as the client does after a lost reply; nothing changes."""
        before = self.kit.dump()
        reply = self.kit.schema.response_type(path).FromString(self.send_raw(path, **fields))
        assert self.kit.dump() == before and not getattr(reply, "isReliabilityUp", False)
        return reply

    def calls(self):
        return {row.telephoneId: row.telephoneStatusType for row in self.kit.snapshot().telephones}


@pytest.fixture
def game(tmp_path, monkeypatch):
    return Game(tmp_path, monkeypatch)


def screen(master, info, *, latest):
    """MessageDetailScreenModel.SetMessageDetailList (0x58d1ad0) of the 6.1.1 client.

    Lines are visited by depth, then identity. Between several replies only the
    selected ones appear; every other line must continue the previous one. The
    latest row stops at its last line, and at the first one if that is empty (0x58d1f94).
    """
    lines, depth, waiting = {row["messageDetailId"]: row for row in master["details"]}, {}, []
    waiting.append((master["details"][0]["messageDetailId"], 0))
    while waiting:
        identity, level = waiting.pop()
        if identity not in depth:
            depth[identity] = level
            waiting += [(option, level + 1) for option in lines[identity]["nextMessageDetailIds"]]
    shown, options, previous = [], [], None
    for identity in sorted(depth, key=lambda key: (depth[key], key)):
        row = lines[identity]
        if not row["characterId"] and len(options) != 1:
            if identity in info.selectMessageDetailIds:
                shown.append(identity)
                previous = row
            if options[-1] == identity:
                options = row["nextMessageDetailIds"]
        elif previous is None or previous["nextMessageDetailIds"][:1] == [identity]:
            shown.append(identity)
            previous, options = row, row["nextMessageDetailIds"]
        else:
            continue
        if latest and identity == (info.lastMessageDetailId or shown[0]):
            break
    return shown


def assert_whole_talk(master, info, *, latest):
    """The client shows one unbroken path from the first line to an end."""
    lines = {row["messageDetailId"]: row["nextMessageDetailIds"] for row in master["details"]}
    shown = screen(master, info, latest=latest)
    assert shown[0] == master["details"][0]["messageDetailId"]
    assert all(after in lines[before] for before, after in zip(shown, shown[1:]))
    assert info.finished and shown[-1] == info.lastMessageDetailId and not lines[shown[-1]]
    return shown


def test_an_account_with_only_the_tutorial_keeps_every_original_reply(tmp_path, monkeypatch):
    def edit(snapshot):
        finished(snapshot)
        del snapshot.messages[1:]
        snapshot.messages[0].selectMessageDetailIds.append("2")
        snapshot.telephones.add(telephoneId="call-after", telephoneStatusType=1)

    game = Game(tmp_path, monkeypatch, edit=edit)
    service, info = game.app.tutorial_messages, game.send(GROUPS).infos[0].latestTimelineInfo
    before = game.kit.dump()
    assert info.messageId == "talk-tutorial"
    where = {"messageGroupId": "group-z", "timelineId": info.timelineId}
    requests = ((GROUPS, {}), (TIMELINE, {"messageGroupId": "group-z"}),
                (SAVE, where | {"messageDetailId": "2", "selectMessageDetailIds": ["2"]}),
                (FINISH, where | {"selectMessageDetailIds": ["2"]}), (RECEIVE, {"messageIds": ["talk-tutorial"]}))
    answers = [game.send_raw(path, **fields) for path, fields in requests]
    monkeypatch.setattr(service.messages, "handle", lambda path, plain: None)
    assert answers == [game.send_raw(path, **fields) for path, fields in requests] and None not in answers
    game.refused(NOT_YET, TIMELINE, messageGroupId="group-a")
    assert game.kit.dump() == before


def test_an_imported_tutorial_without_a_stored_reply_opens_to_its_end(tmp_path, monkeypatch):
    def edit(snapshot):
        finished(snapshot)
        del snapshot.messages[1:]

    game = Game(tmp_path, monkeypatch, edit=edit)
    before = game.kit.snapshot()
    info = game.send(GROUPS).infos[0].latestTimelineInfo
    assert game.send(TIMELINE, messageGroupId="group-z").infos[0] == info
    assert screen(tables()["Message"][2], info, latest=True) == ["1", "2"] and info.finished
    assert game.kit.snapshot() == before


@pytest.mark.parametrize("step", [130, 140])
def test_an_unfinished_tutorial_keeps_its_handler(tmp_path, monkeypatch, step):
    def edit(snapshot):
        finished(snapshot)
        snapshot.messages[0].messageStatusType = 3
        snapshot.tutorials[0].step = step

    game = Game(tmp_path, monkeypatch, edit=edit)
    reply = game.send(GROUPS)
    assert [row.messageGroupId for row in reply.infos] == ["group-z"] and not reply.infos[0].latestTimelineInfo.finished


@pytest.mark.parametrize("status", [None, 1, 3])
def test_an_unread_opening_talk_hides_nothing_after_the_tutorial(tmp_path, monkeypatch, status):
    """An imported account may never have finished the opening talk. One that has arrived can be read."""
    def edit(snapshot):
        finished(snapshot)
        if status is None:
            del snapshot.messages[0]
        else:
            snapshot.messages[0].messageStatusType = status

    game = Game(tmp_path, monkeypatch, edit=edit)
    messages_before = list(game.kit.snapshot().messages)
    assert [row.latestTimelineInfo.messageId for row in game.send(GROUPS).infos] == [
        "talk-short", "talk-unread"] + ["talk-tutorial"] * (status == 3)
    rows = game.send(TIMELINE, messageGroupId="group-a").infos
    assert [row.messageId for row in rows] == ["talk-short", "talk-branch"]
    assert list(game.kit.snapshot().messages) == messages_before


def test_finished_talks_missing_from_the_masters_leave_the_tutorial_its_answer(tmp_path, monkeypatch):
    def edit(snapshot):
        snapshot.messages.add(messageId="talk-tutorial", messageStatusType=3, arrivedTime=NOON)
        snapshot.messages.add(messageId="talk-removed", messageStatusType=4, arrivedTime=NOON)

    game = Game(tmp_path, monkeypatch, edit=edit)
    assert [row.latestTimelineInfo.messageId for row in game.send(GROUPS).infos] == ["talk-tutorial"]


def test_groups_list_their_newest_talk_and_an_unread_one_without_a_last_line(game):
    reply = game.send(GROUPS)
    assert [(row.messageGroupId, row.latestTimelineInfo.messageId) for row in reply.infos] == [
        ("group-a", "talk-short"), ("group-b", "talk-unread"), ("group-z", "talk-tutorial")]
    assert all(row.messageGroupId == row.latestTimelineInfo.messageGroupId for row in reply.infos)
    info = reply.infos[0].latestTimelineInfo
    assert (info.arrivedTime, info.lastMessageDetailId, info.finished) == (NOON - 9 * HOUR + 2, "2", True)
    # The single tutorial reply is not a choice, as in the official capture.
    assert not reply.infos[2].latestTimelineInfo.selectMessageDetailIds
    unread = reply.infos[1].latestTimelineInfo  # As official capture 2026-09-13_a12/00074 shows one.
    assert (unread.arrivedTime, unread.lastMessageDetailId, unread.finished) == (NOON, "", False)
    assert list(game.send(TIMELINE, messageGroupId="group-b").infos) == [unread]
    game.refused(NOT_YET, TIMELINE, messageGroupId="group-c")


@pytest.mark.parametrize("picks, last, choices", [
    ((), "", []), (("2-2",), "2-2", ["2-2"]), (("2-2", "5"), "5", ["2-2"]), (("2-2", "11-2"), "11-2", ["2-2", "11-2"])])
def test_a_talk_without_a_saved_line_goes_on_after_the_last_reply(tmp_path, monkeypatch, picks, last, choices):
    """It is the latest row of its group even if another one arrived later, and hides a second one."""
    def edit(snapshot):
        finished(snapshot)
        snapshot.messages[1].messageStatusType = 3
        snapshot.messages[1].selectMessageDetailIds.extend(picks)
        snapshot.messages.add(messageId="talk-later", messageStatusType=3, arrivedTime=NOON)

    rows = tables()["Message"] + [talk("talk-later", "group-a", line("1"))]
    game = Game(tmp_path, monkeypatch, edit=edit, changes={"Message": rows})
    info = game.send(GROUPS).infos[0].latestTimelineInfo
    assert (info.messageId, info.lastMessageDetailId) == ("talk-branch", last)
    assert list(info.selectMessageDetailIds) == choices
    infos = game.send(TIMELINE, messageGroupId="group-a").infos
    assert infos[0] == info and [row.messageId for row in infos] == ["talk-branch", "talk-short"]
    if last:
        assert screen(rows[0], info, latest=True)[-1] == last


def test_one_timeline_reply_holds_the_whole_group_newest_first(game):
    latest = game.send(GROUPS).infos[0].latestTimelineInfo
    reply = game.send(TIMELINE, messageGroupId="group-a")
    assert [row.messageId for row in reply.infos] == ["talk-short", "talk-branch"] and not reply.hasNext
    assert reply.infos[0] == latest
    newer, older = (row.timelineId for row in reply.infos)
    assert newer > older > 0
    assert [row.messageId for row in game.send(TIMELINE, messageGroupId="group-a", timelineId=newer).infos] == [
        "talk-branch"]
    assert not game.send(TIMELINE, messageGroupId="group-a", timelineId=older).infos
    game.refused(BAD, TIMELINE, messageGroupId="group-a", timelineId=-1)


def test_talks_without_an_arrival_time_still_have_distinct_timelines(tmp_path, monkeypatch):
    def edit(snapshot):
        finished(snapshot)
        for row in snapshot.messages:
            row.arrivedTime = 0

    game = Game(tmp_path, monkeypatch, edit=edit)
    reply = game.send(TIMELINE, messageGroupId="group-a")
    assert [row.messageId for row in reply.infos] == ["talk-short", "talk-branch"]
    assert reply.infos[0].timelineId > reply.infos[1].timelineId > 0


@pytest.mark.parametrize("picks, path", [
    ((), ["1", "2-1", "3-1", "4", "5", "10", "11-1"]),
    (("2-2",), ["1", "2-2", "3-2", "4", "5", "10", "11-1"]),
    (("2-1", "5", "11-2"), ["1", "2-1", "3-1", "4", "5", "10", "11-2", "12"]),
    # Later additions of the history screen do not replace the first reading.
    (("2-2", "11-2", "2-1", "11-1"), ["1", "2-2", "3-2", "4", "5", "10", "11-2", "12"]),
])
def test_the_client_shows_the_stored_branch_of_a_finished_talk(tmp_path, monkeypatch, picks, path):
    def edit(snapshot):
        finished(snapshot)
        snapshot.messages[1].selectMessageDetailIds.extend(picks)

    game = Game(tmp_path, monkeypatch, edit=edit)
    info = game.send(TIMELINE, messageGroupId="group-a").infos[1]
    for latest in (False, True):
        assert assert_whole_talk(tables()["Message"][0], info, latest=latest) == path


def test_a_replay_adds_its_replies_and_keeps_the_first_branch(game):
    first = game.send(TIMELINE, messageGroupId="group-a").infos[1]
    row = game.send(HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-2", "5"]).commonResponse.updatedData
    assert list(row.messages[0].selectMessageDetailIds) == ["2-2", "5"]
    game.send(HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-1", "5", "11-2"])
    game.open()
    stored = next(row for row in game.kit.snapshot().messages if row.messageId == "talk-branch")
    assert list(stored.selectMessageDetailIds) == ["2-2", "5", "2-1", "11-2"] and stored.messageStatusType == 4
    info = game.send(TIMELINE, messageGroupId="group-a").infos[1]
    assert list(info.selectMessageDetailIds) == ["2-2", "11-2"] and info.timelineId == first.timelineId
    again = game.repeated(HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-1"])
    assert list(again.commonResponse.updatedData.messages) == [stored]


@pytest.mark.parametrize("code, message, picks", [
    (BAD, "talk-branch", ["2-9"]), (BAD, "talk-branch", ["1"]), (BAD, "talk-branch", []), (BAD, "nothing", ["2"]),
    (BAD, "talk-unread", ["2-1"]), (NOT_YET, "talk-later", ["2"]), (NOT_YET, "talk-new", ["2"])])
def test_a_replay_of_foreign_or_unread_lines_is_refused(tmp_path, monkeypatch, code, message, picks):
    def edit(snapshot):
        finished(snapshot)
        snapshot.messages.add(messageId="talk-new", messageStatusType=3, arrivedTime=NOON)

    game = Game(tmp_path, monkeypatch, edit=edit)
    rows = tables()["Message"] + [talk(identity, "group-b", line("1", "2"), line("2", mine=True))
                                  for identity in ("talk-later", "talk-new")]
    (game.kit.master / "Message.json").write_text(json.dumps(rows))
    game.open()
    game.refused(code, HISTORY, messageId=message, selectMessageDetailIds=picks)


def test_a_finished_talk_cannot_be_saved_back_or_finished_again(game):
    newest = game.send(GROUPS).infos[0].latestTimelineInfo
    where = {"messageGroupId": "group-a", "timelineId": newest.timelineId}
    stored = {row.messageId: row for row in game.kit.snapshot().messages}
    both = ["talk-short", "talk-branch"]
    for path, fields, named in ((FINISH, where, both[:1]), (RECEIVE, {"messageIds": both}, both)):
        rows = game.repeated(path, **fields).commonResponse.updatedData.messages
        assert list(rows) == [stored[identity] for identity in named]
    game.refused(NOT_YET, SAVE, messageDetailId="1", **where)
    game.refused(BAD, FINISH, selectMessageDetailIds=["2-1"], **where)
    game.refused(NOT_YET, FINISH, messageGroupId="group-a", timelineId=newest.timelineId + 1)
    game.refused(NOT_YET, RECEIVE, messageIds=["talk-short", "talk-later"])


def test_finished_talks_bring_exactly_their_own_calls(game):
    reply = game.send(GROUPS)
    # Heard while reading, or waiting after it. A birthday, a second condition
    # and an unfinished talk give no answer, so those calls stay away.
    assert game.calls() == {"call-after": 3, "call-inside": 4}
    assert len(reply.commonResponse.updatedData.telephones) == 2
    row = next(row for row in game.kit.snapshot().telephones if row.telephoneId == "call-after")
    assert row.unlockedTime == row.scheduledTime == NOON - 9 * HOUR + 2
    # The client asks again when the first reply was lost, and still needs both calls.
    assert game.repeated(GROUPS) == reply


def test_an_unheard_call_is_heard_once_from_the_history_sheet(game):
    reply = game.send(CALL, telephoneId="call-after")
    sent = sorted((row.telephoneId, row.telephoneStatusType) for row in reply.commonResponse.updatedData.telephones)
    assert sent == sorted(game.calls().items()) == [("call-after", 4), ("call-inside", 4)]
    game.open()
    for path, fields in ((CALL, {"telephoneId": "call-after"}), (RING, {"telephoneIds": ["call-after"]}),
                         (END, {"telephoneIds": ["call-inside", "call-after", "call-inside"]})):
        rows = game.repeated(path, **fields).commonResponse.updatedData.telephones
        assert [(row.telephoneId, row.telephoneStatusType) for row in rows] == [
            (call, 4) for call in dict.fromkeys(fields.get("telephoneIds", ["call-after"]))]


@pytest.mark.parametrize("call", ["call-birthday", "call-level", "call-unread"])
def test_calls_without_a_finished_source_are_refused_as_a_whole(game, call):
    game.refused(NOT_YET, CALL, telephoneId=call)
    for path in (RING, END):
        game.refused(NOT_YET, path, telephoneIds=["call-after", call])
        game.refused(BAD, path, telephoneIds=["call-after", "nothing"])
        game.refused(BAD, path)


def test_an_imported_schedule_rings_at_its_own_time(tmp_path, monkeypatch):
    def edit(snapshot):
        finished(snapshot)
        for call in ("call-after", "call-birthday"):
            snapshot.telephones.add(telephoneId=call, telephoneStatusType=2, unlockedTime=7, scheduledTime=NOON + HOUR)
        snapshot.telephones.add(telephoneId="call-level", telephoneStatusType=1)

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(GROUPS)
    assert game.calls() == {"call-after": 2, "call-birthday": 2, "call-level": 1, "call-inside": 4}
    game.refused(NOT_YET, RING, telephoneIds=["call-after"])
    game.refused(NOT_YET, CALL, telephoneId="call-level")
    game.kit.now += HOUR
    game.send(RING, telephoneIds=["call-after"])
    assert game.calls()["call-after"] == 3 and game.calls()["call-birthday"] == 2
    game.send(END, telephoneIds=["call-after", "call-birthday"])
    assert game.calls()["call-after"] == game.calls()["call-birthday"] == 4
    assert {(row.unlockedTime, row.scheduledTime) for row in game.kit.snapshot().telephones
            if row.telephoneId in ("call-after", "call-birthday")} == {(7, NOON + HOUR)}


def test_an_imported_call_that_was_only_unlocked_arrives_now(tmp_path, monkeypatch):
    def edit(snapshot):
        finished(snapshot)
        snapshot.telephones.add(telephoneId="call-after", telephoneStatusType=1, unlockedTime=7)

    game = Game(tmp_path, monkeypatch, edit=edit)
    game.send(GROUPS)
    row = game.kit.snapshot().telephones[0]
    assert (row.telephoneStatusType, row.unlockedTime, row.scheduledTime) == (3, 7, NOON - 9 * HOUR + 2)


def test_an_account_before_its_first_talk_is_told_why(tmp_path, monkeypatch):
    game = Game(tmp_path, monkeypatch, edit=None)
    game.refused(NOT_YET, CALL, telephoneId="call-after")
    game.refused(NOT_YET, HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-1"])


def test_other_rows_and_unknown_fields_survive(game):
    game.send(CALL, telephoneId="call-after")
    game.send(HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-1"])
    raw, _schema = game.kit.state.snapshot("player")
    after = game.kit.snapshot()
    other = game.kit.schema.response_type(USER).FromString(game.kit.state.snapshot("other")[0])
    assert raw.endswith(UNKNOWN) and not other.telephones
    del after.telephones[:]
    del after.messages[1].selectMessageDetailIds[:]
    assert after.SerializeToString() == other.SerializeToString() + UNKNOWN


def test_messages_and_the_other_features_keep_each_others_rows(tmp_path, monkeypatch):
    """Messages save the snapshot by themselves; missions, titles and gifts settle on their own actions."""
    mission = {"id": "ms-talk", "categoryType": 3, "missionType": 4, "targetIds": ["cd-short"], "viewConditionId": "",
               "eventMissionId": "", "companyEnjoyCharacterId": "", "companyEnjoyCharacterMissionCategoryType": 0,
               "companyTrustMissionCategoryType": 0,
               "progresses": [{"threshold": "1", "rewardSetId": "rd_auto;stone;;30"}]}
    game = Game(tmp_path, monkeypatch, changes={
        "Condition": masters()["Condition"] + tables()["Condition"], "EventMission": [], "Mission": [mission],
        "Emblem": masters()["Emblem"] + [{"id": "emb-" + name, "autoProvideConditionId": "cd-" + name}
                                         for name in ("short", "unread")]})
    before = game.kit.dump()
    game.open()
    assert game.kit.dump() == before  # A start alone changes no ordinary account.
    login = game.send("/api.Home/Login").commonResponse.updatedData
    assert [(row.missionId, row.statusType) for row in login.missions] == [("ms-talk", 2)] and not login.telephones
    game.send(GROUPS)
    game.send(HISTORY, messageId="talk-branch", selectMessageDetailIds=["2-2"])
    game.send(CALL, telephoneId="call-after")
    titles = game.send("/api.Gift/List").gifts
    assert [(row.resourceType, row.resourceId) for row in titles] == [(17, "emb-short")]
    game.send("/api.Mission/Receive", request_id="2", missionIds=["ms-talk"])
    game.send("/api.Gift/Receive", request_id="3", giftIds=[titles[0].giftId])
    messages_sent = game.send(GROUPS).commonResponse
    game.kit.now += DAY
    game.open()
    game.send("/api.Home/Login")
    saved = game.kit.snapshot()
    assert [field.name for field, _rows in messages_sent.updatedData.ListFields()] == ["telephones"]
    assert not game.send("/api.Gift/List").gifts
    assert game.calls() == {"call-after": 4, "call-inside": 4}
    assert list(saved.messages[1].selectMessageDetailIds) == ["2-2"]
    assert [row.statusType for row in saved.missions if row.missionId == "ms-talk"] == [4]
    assert "emb-short" in {row.emblemId for row in saved.emblems}


def test_the_whole_conversation_table_is_never_in_memory(tmp_path):
    """Beside the game on a phone the parsed original table would take over 80 MB."""
    lines = [line(str(number), str(number + 1)) | {"text": f"line {number}"} for number in range(1, 60)]
    rows = [talk(f"talk-{number:03}", "group-a", *lines, line("60")) for number in range(100)]
    kit = Kit(tmp_path, tables=tables(Message=rows, Telephone=[tables()["Telephone"][1]]))

    def peak(read):
        tracemalloc.start()
        try:
            found = read()
            return found, tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    found, condensed = peak(lambda: messages.library(kit.master))
    _rows, whole = peak(lambda: json.loads((kit.master / "Message.json").read_bytes()))
    assert len(found.talks) == 100 and len(found.talks["talk-099"].following) == 60
    assert condensed < whole * 0.6


@pytest.mark.parametrize("change", [
    {"MessageGroup": [{"id": "group-a"}]},
    {"Message": []},
    {"Message": tables()["Message"] + [talk("talk-z", "group-z", line("1"))]},
    {"Message": [talk("talk-tutorial", "group-z")]},
    {"Message": [talk("talk-tutorial", "group-z", line("1", "2"))]},
    {"Message": [talk("talk-tutorial", "group-z", line("1", "2", "3"), line("2", mine=True), line("3"))]},
    {"Message": [talk("talk-tutorial", "group-z", line("1", call="call-unknown"))]},
    {"Message": [{"id": "talk-tutorial", "messageGroupId": "group-z", "details": [{}]}]},
    {"Telephone": []}])
def test_a_damaged_master_changes_nothing(tmp_path, monkeypatch, change):
    game = Game(tmp_path, monkeypatch)
    for table, rows in change.items():
        (game.kit.master / (table + ".json")).write_text(json.dumps(rows))
    game.open()
    game.refused(NOT_YET, CALL, telephoneId="call-after")
    with pytest.raises(RpcFailure):  # The media start asks without a request around it.
        messages.library(game.kit.master)


def test_a_conversation_without_an_end_is_an_error_not_a_hang():
    loop = messages.Talk("group", 0, "1", {"1": ("2",), "2": ("1",)}, frozenset())
    with pytest.raises(RpcFailure):
        loop.path(())


def test_the_gallery_finishes_everything_once_and_keeps_what_exists(tmp_path):
    kit = Kit(tmp_path, tables=tables())
    snapshot = kit.snapshot()
    snapshot.messages.add(messageId="talk-branch", messageStatusType=4, arrivedTime=5, selectMessageDetailIds=["2-2"])
    snapshot.messages.add(messageId="talk-tutorial", messageStatusType=3, arrivedTime=6)
    snapshot.messages.add(messageId="talk-removed", messageStatusType=3)
    snapshot.messages.add(messageId="talk-short", messageStatusType=4)
    for identity in ("talk-tutorial", "talk-removed"):
        snapshot.messageSchedules.add(messageId=identity, scheduledTime=6)
    messages.unlock_media_messages(snapshot, kit.master, NOON)
    rows = {row.messageId: row for row in snapshot.messages}
    assert {identity: row.messageStatusType for identity, row in rows.items()} == {
        "talk-branch": 4, "talk-short": 4, "talk-tutorial": 4, "talk-unread": 4, "talk-z": 4, "talk-removed": 3}
    assert (rows["talk-branch"].arrivedTime, rows["talk-tutorial"].arrivedTime) == (5, 6)
    assert list(rows["talk-branch"].selectMessageDetailIds) == ["2-2"]
    # No reply is claimed for a talk that this account has never read.
    assert not any(row.selectMessageDetailIds for key, row in rows.items() if key != "talk-branch")
    assert rows["talk-short"].arrivedTime == 0
    assert rows["talk-unread"].arrivedTime == NOON - 1 and rows["talk-z"].arrivedTime == NOON
    assert [row.messageId for row in snapshot.messageSchedules] == ["talk-removed"]
    assert {row.telephoneId for row in snapshot.telephones} == {row["id"] for row in tables()["Telephone"]}
    assert {row.telephoneStatusType for row in snapshot.telephones} == {4}
    raw = snapshot.SerializeToString()
    messages.unlock_media_messages(snapshot, kit.master, NOON + HOUR)
    assert snapshot.SerializeToString() == raw


def test_a_payload_without_conversations_keeps_the_gallery_as_it_was(tmp_path):
    kit = Kit(tmp_path)
    snapshot = kit.snapshot()
    raw = snapshot.SerializeToString()
    messages.unlock_media_messages(snapshot, kit.master, NOON)
    assert snapshot.SerializeToString() == raw


# Original data ------------------------------------------------------------

@pytest.fixture(scope="module")
def original():
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory or not (Path(directory) / "Message.json").is_file():
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to a complete original master-json directory")
    return Path(directory)


def test_every_original_call_has_one_known_origin_except_one_birthday(original):
    source = messages.library(original)
    heard = {call for call, (_talk, inside) in source.sources.items() if inside}
    assert (len(source.talks), len(source.conditions), len(source.sources), len(heard)) == (1854, 549, 548, 260)
    assert set(source.conditions) - set(source.sources) == {"tel-hbd-mei-21-0707"}
    # "Heard" is only true when no choice of replies can leave the call out.
    rows = {row["id"]: row for row in json.loads((original / "Message.json").read_text())}
    for call, identity in source.embedded.items():
        following = source.talks[identity].following
        inside = next(row["messageDetailId"] for row in rows[identity]["details"] if row["telephoneId"] == call)
        reached, waiting = {inside}, [source.talks[identity].first]
        while waiting:
            current = waiting.pop()
            if current not in reached:
                reached.add(current)
                assert following[current], "This conversation can end without its call"
                waiting += following[current]


def test_the_media_account_reads_every_original_talk_and_call(original, tmp_path):
    from idoly_local.media_runtime import prepare_media_profile
    state, protocol = State(tmp_path / "media.db"), schema()
    scenes = prepare_media_profile(state, protocol, "media", original)
    saved = state.snapshot("media")
    prepare_media_profile(state, protocol, "media", original)
    assert state.snapshot("media") == saved
    kit = object.__new__(Kit)
    kit.schema, kit.state = protocol, state
    app = Application(protocol, state, FixtureStore(tmp_path / "none", protocol), "player", master_dir=original,
                      media_mode=True, photo_scene_access=scenes)
    state.save_snapshot("player", saved[0], saved[1])
    rows = {row["id"]: row for row in json.loads((original / "Message.json").read_text())}
    shown = set()
    groups = kit.send(app, GROUPS).infos
    for group in groups:
        infos = kit.send(app, TIMELINE, messageGroupId=group.messageGroupId).infos
        assert infos[0] == group.latestTimelineInfo
        for index, info in enumerate(infos):
            assert rows[info.messageId]["messageGroupId"] == group.messageGroupId
            assert_whole_talk(rows[info.messageId], info, latest=not index)
            shown.add(info.messageId)
    assert shown == set(rows) and len(groups) == 39
    calls = [row["id"] for row in decode_table("Telephone")]
    assert {row.telephoneId for row in protocol.response_type(USER).FromString(saved[0]).telephones} == set(calls)
    for call in calls[::50]:
        assert [row.telephoneId for row in kit.send(app, CALL, telephoneId=call).commonResponse.updatedData.telephones
                ] == [call]
    assert state.snapshot("player") == saved


def test_every_call_has_a_voice_clip_in_both_resource_catalogues():
    path = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not path:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    # AssetNames.Telephone.GetVo (0x5019e70) joins this prefix and assetId.
    wanted = {"sud_vo_phone_" + row["assetId"] for row in decode_table("Telephone")}
    assert len(wanted) == 549
    with ZipFile(path) as archive:
        for platform in ("public-octo", "public-octo-ios"):
            bundles = Database.FromString(archive.read(f"data/{platform}/manifest.pb")).assetBundleList
            clips = {row.name: row for row in bundles if row.name.startswith("sud_vo_phone_")}
            assert set(clips) == wanted
            assert all(row.size > 0 and row.md5 and row.objectName and row.generation for row in clips.values())
