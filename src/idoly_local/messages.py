"""Show conversations that have arrived and answer their phone calls.

Everything comes from the account's own rows, so both modes share one rule: a
conversation marked Finished can be opened and replayed, and the oldest one that
is Received and not finished can be read. The media account has finished all of
them at startup (``unlock_media_messages``). In the ordinary account
``message_arrivals`` brings new ones and answers first for those in progress.
``tutorial_messages`` answers an account that has nothing but the opening
conversation, or has not finished that one while the opening tutorial still runs.

What the 6.1.1 client does with each reply (Android addresses):

* MessageTop 0x58ef138 lists ``ListGroup.infos`` and needs ``latestTimelineInfo``
  in every row. An empty ``lastMessageDetailId`` marks a group as unread.
* Only that latest row can go on; it starts after its last line (0x58d1ad0).
* MessageDetail 0x58dfda8 asks ``Timeline`` once with cursor 0 and never reads
  ``hasNext``, so one reply must hold the whole group. 0x58d0fa8 builds the screen
  from the last row to the first, hence newest first, and the first row must have
  the ``timelineId`` that ListGroup gave.
* ``selectMessageDetailIds`` picks between several replies. A single reply needs
  no entry. A ``finished`` row is never saved or finished again (0x58dbf7c).
* The history sheets show ``UserMessage`` rows with status Finished and
  ``UserTelephone`` rows with status Received or Finished, not the replies.
* A replayed conversation sends ``SaveHistory`` with every reply chosen in it.
  The screen marks the replies found in ``UserMessage.selectMessageDetailIds``.
* A call from the history sheet sends ``CallHistory`` before it plays. An unheard
  call has status Received until then. A call that rings by itself sends
  ``Receive`` while ringing and ``Finishes`` when it ends.
"""
from __future__ import annotations

from collections.abc import Mapping
from functools import cached_property, lru_cache
import json
from pathlib import Path
from sys import intern
import time
from types import MappingProxyType
from typing import NamedTuple

from google.protobuf.message import DecodeError

from .restored_masters import MasterCatalog
from .rpc import RpcCode, RpcFailure

_USER = "/api.User/Get"
_TABLES = ("Message", "MessageGroup", "Telephone")
# Message and call states share these values in the original protocol.
SCHEDULED, RECEIVED, FINISHED = 2, 3, 4
GAME_START, GAME_START_FINISHED = 1, 150
DOCUMENT = "messages"
_NANOSECONDS = 1_000_000
_LAST_ARRIVAL = ((1 << 63) - 1) // _NANOSECONDS - 1


def _fail(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, detail)


def _now_ms():
    return time.time_ns() // 1_000_000


class Talk(NamedTuple):
    """One master conversation, reduced to the order of its lines."""

    group: str
    order: int
    first: str
    following: Mapping[str, tuple[str, ...]]
    replies: frozenset[str]
    condition: str = ""
    gains: Mapping[str, tuple[str, int]] = MappingProxyType({})

    def path(self, picks, *, whole=False):
        """The lines read with these replies, up to the first branch without one.

        The earliest pick decides a branch. ``whole`` takes the first reply at
        the others and goes on to the end.
        """
        rank = {pick: index for index, pick in enumerate(picks)}
        lines = [self.first]
        for _ in self.following:
            options = self.following[lines[-1]]
            if not options or not whole and len(options) > 1 and rank.keys().isdisjoint(options):
                return lines
            lines.append(min(options, key=lambda option: rank.get(option, len(picks))))
        _fail("A master conversation has no end")

    def choices(self, lines):
        """The replies on a path that were chosen between several."""
        return [line for before, line in zip(lines, lines[1:]) if len(self.following[before]) > 1]


def _line(row):
    """Reduce a line to (identity, is a reply, call, next lines, reliability) as soon as it is read.

    The whole parsed table takes over 80 MB beside the game on a phone, and the
    process keeps half of that even after the rows are gone.
    """
    if "messageDetailId" not in row:
        return row
    speaker, gain = row.get("characterId", ""), row.get("reliability", 0)
    if type(gain) is not int or gain < 0:
        raise ValueError("Malformed reliability")
    return (intern(row["messageDetailId"]), not speaker, row.get("telephoneId", ""),
            tuple(map(intern, row.get("nextMessageDetailIds", ()))), (speaker, gain) if gain else None)


class Library:
    """Conversations and calls of one master directory, without their texts."""

    def __init__(self, directory):
        self.directory = directory
        catalog = MasterCatalog(directory)
        groups = catalog.ids("MessageGroup", required=True)
        calls = catalog.ids("Telephone", required=True)
        self.conditions = {identity: row.get("unlockConditionId", "") for identity, row in calls.items()}
        self.talks, self.embedded = {}, {}
        for order, row in enumerate(json.loads((directory / "Message.json").read_bytes(), object_hook=_line)):
            identity, lines = row["id"], row["details"]
            following = {line: options for line, _reply, _call, options, _gain in lines}
            replies = frozenset(line for line, reply, *_rest in lines if reply)
            # A line of the player names no idol. Its reliability belongs to the one who started the talk.
            gains = {line: (gain[0] or row["characterId"], gain[1]) for line, *_rest, gain in lines if gain}
            if (identity in self.talks or row["messageGroupId"] not in groups or len(following) != len(lines)
                    or any(option not in following for options in following.values() for option in options)
                    or any(len(options) > 1 and not replies.issuperset(options) for options in following.values())):
                _fail("Malformed master conversation: " + identity)
            self.talks[identity] = Talk(row["messageGroupId"], order, lines[0][0], following, replies,
                                        row.get("unlockConditionId", ""), gains)
            for call in (call for _line, _reply, call, *_rest in lines if call):
                if call not in calls or call in self.embedded:
                    _fail("Malformed master call: " + call)
                self.embedded[call] = identity
        if not self.talks:
            _fail("Missing local master table: Message")

    @cached_property
    def sources(self):
        """Map each call to (conversation, heard): the conversation that brings it.

        A call inside a conversation was heard while reading it; in the original
        table none of them can be skipped. The others wait for a finished
        conversation. One birthday call has no source and maps to nothing.
        """
        sources = {call: (identity, True) for call, identity in self.embedded.items()}
        conditions = MasterCatalog(self.directory).ids("Condition", required=True)
        for call, condition in self.conditions.items():
            match conditions.get(condition, {}).get("settings"):
                case [{"finishedMessage": {"messageId": str(identity)}, **others}] if not others:
                    sources.setdefault(call, (identity, False))
        return sources


@lru_cache(maxsize=1)
def _load(directory, _stamp):
    try:
        return Library(directory)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        _fail("Malformed master conversations")


def library(directory):
    """Return the shared library, or None for a payload without these tables."""
    directory = Path(directory)
    if not MasterCatalog(directory).available(*_TABLES):
        return None
    source = (directory / "Message.json").stat()
    return _load(directory, (source.st_size, source.st_mtime_ns))


def _index(rows, field):
    found = {getattr(row, field): row for row in rows}
    if len(found) != len(rows):
        _fail("Local message state has ambiguous identities")
    return found


def check_messages(document):
    """Reject a feature document that this version cannot read.

    ``backlog`` holds the conversations that were already open to the account
    when they could first arrive here, ``lines`` the last line read of each
    conversation in progress. ``message_arrivals`` owns and writes both.
    """
    backlog, lines = document.get("backlog"), document.get("lines")
    if (document.get("version") != 1 or type(backlog) is not list or type(lines) is not dict
            or any(type(value) is not str or not value for value in (*backlog, *lines, *lines.values()))
            or len(set(backlog)) != len(backlog)):
        raise ValueError("unknown conversation state")


def unlock_media_messages(snapshot, master_dir, now):
    """Finish every conversation and call in a caller-owned media snapshot.

    Local policy: the gallery account has read everything. New rows arrive one
    millisecond apart up to ``now``, so master order becomes their order. Rows
    that are already finished, their times and chosen replies stay as they are.
    """
    source = library(master_dir)
    if source is None:
        return
    for rows, field, state, times, identities in (
            (snapshot.messages, "messageId", "messageStatusType", ("arrivedTime",), source.talks),
            (snapshot.telephones, "telephoneId", "telephoneStatusType", ("unlockedTime", "scheduledTime"),
             source.conditions)):
        owned = _index(rows, field)
        for arrival, identity in enumerate(identities, now - len(identities) + 1):
            row = owned.get(identity)
            if row is None:
                row = rows.add(**{field: identity})
            if getattr(row, state) < FINISHED:
                setattr(row, state, FINISHED)
                for name in times:
                    if not getattr(row, name):
                        setattr(row, name, arrival)
    waiting = [row for row in snapshot.messageSchedules if row.messageId not in source.talks]
    if len(waiting) != len(snapshot.messageSchedules):
        del snapshot.messageSchedules[:]
        snapshot.messageSchedules.extend(waiting)


def bring_calls(source, snapshot):
    """Add the calls that finished conversations bring and the account lacks.

    Local policy: a call arrives with its conversation, because no master
    states the original delay. It waits as an unheard call and does not ring.
    A call that is already scheduled keeps its time. Returns the added calls.
    """
    owned = _index(snapshot.telephones, "telephoneId")
    lacking = [call for call in source.conditions
               if call not in owned or owned[call].telephoneStatusType < SCHEDULED]
    if not lacking:
        return []
    messages, arrived = _index(snapshot.messages, "messageId"), []
    for call in lacking:
        identity, heard = source.sources.get(call, ("", False))
        message = messages.get(identity)
        if message is None or message.messageStatusType != FINISHED:
            continue
        row = owned[call] if call in owned else snapshot.telephones.add(telephoneId=call)
        row.telephoneStatusType = FINISHED if heard else RECEIVED
        row.unlockedTime = row.unlockedTime or message.arrivedTime
        row.scheduledTime = row.scheduledTime or message.arrivedTime
        arrived.append(row)
    return arrived


class Messages:
    """Message and Telephone RPCs for conversations that have arrived.

    An action returns whether it changed the snapshot, and the rows to send. It
    sends the rows it was asked about even without a change: the client repeats a
    request whose reply was lost, and has not seen them yet.
    """

    def __init__(self, schema, state, profile, catalog):
        self.schema, self.state, self.profile, self.catalog = schema, state, profile, catalog

    def handle(self, path, plain):
        """Return a reply, or None when the tutorial handler has to answer."""
        action = self._ACTIONS.get(path)
        if action is None or self.catalog.directory is None:
            return None
        try:
            request = self.schema.request_type(path).FromString(plain)
        except DecodeError:
            _fail("Malformed message request", RpcCode.INVALID_ARGUMENT)
        result = self.schema.response_type(path)()
        result.commonResponse.SetInParent()
        answered = False

        def mutate(raw):
            nonlocal answered
            try:
                snapshot = self.schema.response_type(_USER).FromString(raw)
            except DecodeError:
                _fail("Local profile snapshot is malformed")
            outcome = action(self, request, result, snapshot)
            answered = outcome is not None
            changed, rows = outcome or (False, ())
            for name, row in rows:
                getattr(result.commonResponse.updatedData, name).add().CopyFrom(row)
            return snapshot.SerializeToString() if changed else raw

        try:
            self.state.mutate_snapshot(self.profile, self.schema.fingerprint, mutate)
        except ValueError:
            _fail("Local profile state is missing, damaged or uses another schema")
        return result.SerializeToString() if answered else None

    @cached_property
    def _source(self):
        return library(self.catalog.directory)

    def _library(self):
        return self._source or _fail("This master payload has no message and call tables")

    def arrived(self, snapshot):
        """The rows that the screens show, oldest first, or None while only the tutorial counts.

        The client goes on only in the latest row of a group. The conversation in
        progress is therefore the last one, whenever it came, and a second one
        stays away until it is finished.
        """
        tutorial = self.catalog.rows("Setting", required=True)[0].get("tutorialMessageId")
        rows = {row.messageId: row for row in snapshot.messages if row.messageStatusType >= RECEIVED}
        opening = (tutorial not in rows or rows[tutorial].messageStatusType != FINISHED) and any(
            row.tutorialType == GAME_START and row.step < GAME_START_FINISHED for row in snapshot.tutorials)
        if opening or not rows.keys() - {tutorial} or self._source is None:
            return None
        talks, current = self._library().talks, {}
        known = sorted((row for row in rows.values() if row.messageId in talks), key=self.timeline_id)
        shown = [row for row in known if row.messageStatusType == FINISHED]
        for row in known:
            if row.messageStatusType != FINISHED:
                current.setdefault(talks[row.messageId].group, row)
        shown += current.values()
        return shown if any(row.messageId != tutorial for row in shown) else None

    def timeline_id(self, row):
        """Arrival in nanoseconds like the official server, unique through master order."""
        arrived = min(max(row.arrivedTime, 0), _LAST_ARRIVAL)
        return arrived * _NANOSECONDS + self._library().talks[row.messageId].order + 1

    def group(self, snapshot, group):
        """One group's conversations, newest first, or None without any."""
        rows = self.arrived(snapshot) or ()
        return [row for row in reversed(rows) if self._library().talks[row.messageId].group == group] or None

    def _last_line(self, talk, row):
        """Where a conversation in progress goes on; empty while it is unread."""
        document = self.state.feature_state(self.profile, DOCUMENT, self.schema.fingerprint)
        if document is not None:
            check_messages(document)
        lines = talk.path(row.selectMessageDetailIds)
        saved = document["lines"].get(row.messageId) if document is not None else None
        # Without a saved line, as after an import, the last chosen reply is where the player was.
        return saved if saved in lines else next(
            (line for line in reversed(lines) if line in row.selectMessageDetailIds), "")

    def _fill(self, info, row):
        talk, finished = self._library().talks[row.messageId], row.messageStatusType == FINISHED
        lines = talk.path(row.selectMessageDetailIds, whole=finished)
        info.messageGroupId, info.messageId, info.timelineId = talk.group, row.messageId, self.timeline_id(row)
        info.arrivedTime, info.finished = row.arrivedTime, finished
        # The time of the last line is unknown and the client never reads it.
        info.lastMessageDetailId = lines[-1] if finished else self._last_line(talk, row)
        info.selectMessageDetailIds.extend(talk.choices(lines))

    def _list_groups(self, request, result, snapshot):
        arrived = self.arrived(snapshot)
        if arrived is None:
            return None
        talks, latest = self._library().talks, {}
        for row in arrived:
            latest[talks[row.messageId].group] = row
        for group in sorted(latest):
            self._fill(result.infos.add(messageGroupId=group).latestTimelineInfo, latest[group])
        calls = bring_calls(self._library(), snapshot)
        return bool(calls), [("telephones", row) for row in snapshot.telephones]

    def _timeline(self, request, result, snapshot):
        if request.timelineId < 0:
            _fail("A valid local message timeline is required", RpcCode.INVALID_ARGUMENT)
        rows = self.group(snapshot, request.messageGroupId)
        if rows is None:
            return None
        for row in rows:
            if not request.timelineId or self.timeline_id(row) < request.timelineId:
                self._fill(result.infos.add(), row)
        return False, ()

    def _receive(self, request, result, snapshot):
        finished = {row.messageId: row for row in self.arrived(snapshot) or () if row.messageStatusType == FINISHED}
        if not request.messageIds or not finished.keys() >= set(request.messageIds):
            return None
        return False, [("messages", finished[identity]) for identity in dict.fromkeys(request.messageIds)]

    def _finish(self, request, result, snapshot):
        """Confirm a conversation that is already finished; nothing is left to store."""
        row = next((row for row in self.group(snapshot, request.messageGroupId) or ()
                    if row.messageStatusType == FINISHED and self.timeline_id(row) == request.timelineId), None)
        if row is None:
            return None
        if not self._library().talks[row.messageId].replies.issuperset(request.selectMessageDetailIds):
            _fail("The chosen replies do not belong to this conversation", RpcCode.INVALID_ARGUMENT)
        return False, [("messages", row)]

    def _save(self, request, result, snapshot):
        """Refuse to move a finished conversation back to an earlier line."""
        return None if self._finish(request, result, snapshot) is None else _fail(
            "This conversation is already finished")

    def _save_history(self, request, result, snapshot):
        """Remember replies chosen in a replay.

        Local policy: replies add up, so every branch once read stays marked. New
        ones go last and ``Talk.path`` prefers earlier ones, which keeps the
        conversation screen on the branch that was chosen first.
        """
        talk = self._library().talks.get(request.messageId)
        picks = list(dict.fromkeys(request.selectMessageDetailIds))
        if talk is None or not picks or not talk.replies.issuperset(picks):
            _fail("The chosen replies do not belong to this conversation", RpcCode.INVALID_ARGUMENT)
        row = _index(snapshot.messages, "messageId").get(request.messageId)
        if row is None or row.messageStatusType != FINISHED:
            _fail("Only a finished conversation can be read again")
        new = [pick for pick in picks if pick not in row.selectMessageDetailIds]
        row.selectMessageDetailIds.extend(new)
        return bool(new), [("messages", row)]

    def _advance(self, calls, target, snapshot):
        """Move calls that have arrived to Received or Finished, never back."""
        if not calls or not self._library().conditions.keys() >= set(calls):
            _fail("Unknown phone call", RpcCode.INVALID_ARGUMENT)
        rows = _index(bring_calls(self._library(), snapshot), "telephoneId")
        changed, owned, now = bool(rows), _index(snapshot.telephones, "telephoneId"), _now_ms()
        for call in calls:
            row = owned.get(call)
            if (row is None or row.telephoneStatusType < SCHEDULED
                    or row.telephoneStatusType == SCHEDULED and row.scheduledTime > now):
                _fail("This phone call has not arrived in this account")
            if row.telephoneStatusType < target:
                row.telephoneStatusType, changed = target, True
            rows[call] = row
        return changed, [("telephones", row) for row in rows.values()]

    def _receive_calls(self, request, result, snapshot):
        return self._advance(request.telephoneIds, RECEIVED, snapshot)

    def _finish_calls(self, request, result, snapshot):
        # isReliabilityUp stays false: the Telephone table carries no reliability.
        return self._advance(request.telephoneIds, FINISHED, snapshot)

    def _replay_call(self, request, result, snapshot):
        return self._advance([request.telephoneId], FINISHED, snapshot)

    _ACTIONS = {
        "/api.Message/ListGroup": _list_groups, "/api.Message/Timeline": _timeline,
        "/api.Message/Receive": _receive, "/api.Message/Save": _save, "/api.Message/Finish": _finish,
        "/api.Message/SaveHistory": _save_history, "/api.Telephone/Receive": _receive_calls,
        "/api.Telephone/Finishes": _finish_calls, "/api.Telephone/CallHistory": _replay_call,
    }
