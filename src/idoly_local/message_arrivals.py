"""Bring new conversations to the ordinary account and let them be read.

Every conversation with an unlock condition can arrive, except the opening one,
which belongs to the tutorial. The other 868 rows of the original table have no
condition; another system starts them, so they stay away.

Captured from the official server: a conversation whose condition holds waits
until its group has none in progress, then becomes Scheduled with a time about
105 minutes ahead. When that time has come the game sends ``Receive`` and the
row becomes Received, with the scheduled time as its arrival. ``Finish`` removes
the schedule. None arrives between 00:00 and 08:00 JST (Setting).

Local policies, because the delay and the order are not in the masters:

* A conversation needs 60 to 120 minutes, always the same for one conversation,
  counted from the action that opened it or from the arrival before it. Nothing
  is planned further ahead than a day.
* What the account had opened before conversations could arrive is its backlog.
  It comes one by one, and only while no conversation is waiting or unread.
* A notice about a new function comes only where a feature can play the tutorial
  of that function, or says that the function works without it.

The game keeps its own list of planned conversations on the device (0x46262e4)
and drops one whose time has passed before it was told. ``settle`` therefore
receives a due conversation by itself, and the later ``Receive`` changes nothing.
"""
from __future__ import annotations

from functools import cached_property
import logging
from typing import NamedTuple
from zlib import crc32

from .conditions import DAY_MS, HOUR_MS, JST_MS, jst_day
from .feature_context import Feature
from .messages import (DOCUMENT, FINISHED, GAME_START, GAME_START_FINISHED, RECEIVED, SCHEDULED, Messages,
                       bring_calls, check_messages, library)
from .rpc import RpcCode, RpcFailure

LOG = logging.getLogger(__name__)
MINUTE_MS = 60_000
DELAY_MINUTES = 60, 120
# The clocks of the game and of a server on another machine may differ a little.
EARLY_MS = MINUTE_MS
_MAX_RELIABILITY = 2**31 - 1
_NOTICE = "message-vns-function-"
# Function notices in the order of their areas, with the TutorialType of the function.
# The choice of a player group has no tutorial, so its notice never comes.
NOTICES = {_NOTICE + name: tutorial for name, tutorial in (
    ("photo-shooting", 2), ("activity-promotion", 4), ("quest-contest", 6), ("division", None), ("quest-daily", 8),
    ("hierarchy", 12), ("quest-tower", 9), ("accessory-enhance", 16), ("activity-fan-event", 3), ("card-support", 10),
    ("card-reset", 19), ("activity-refresh", 5), ("photo-reroll", 15), ("pvp", 7), ("guild", 11),
    ("photo-enhance", 14), ("forum", 21))}


class Arrival(NamedTuple):
    """One conversation that can arrive. ``story`` spares judging it before that story was read."""

    identity: str
    group: str
    condition: str
    story: str


class _Elsewhere(Exception):
    """The older message handlers answer this request."""


def _refuse(detail, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, detail)


class MessageArrivals(Feature):
    """Schedules conversations in ``settle`` and answers for those in progress."""

    documents = {DOCUMENT: check_messages}

    @cached_property
    def _source(self):
        """The shared library, or None for a payload that cannot bring conversations."""
        catalog = self.context.catalog
        if not catalog.available("Setting", "Condition", "Message", "MessageGroup", "Telephone"):
            return None
        try:
            return library(catalog.directory)
        except RpcFailure as failure:  # Settling must not refuse every action for it.
            LOG.warning("No conversation can arrive: %s", failure.details)
            return None

    @cached_property
    def _shown(self):
        context = self.context
        return Messages(context.schema, context.state, context.profile, context.catalog)

    @cached_property
    def _opening(self):
        """The tutorial conversation. ``tutorial_messages`` brings it, never this feature."""
        return self.context.catalog.setting().get("tutorialMessageId")

    @cached_property
    def _arrivals(self):
        """Every conversation that can arrive, in the order in which one group gets them."""
        conditions = self.context.catalog.ids("Condition", required=True)
        notices = {identity: order for order, identity in enumerate(NOTICES)}
        found = []
        for identity, talk in self._source.talks.items():
            if talk.condition and identity != self._opening:
                match conditions.get(talk.condition, {}).get("settings"):
                    case [{"readStory": {"storyId": str(story)}}]:
                        pass
                    case _:
                        story = ""
                found.append((notices.get(identity, talk.order), Arrival(identity, talk.group, talk.condition, story)))
        return tuple(arrival for _order, arrival in sorted(found))

    # Arrivals -----------------------------------------------------------------

    def settle(self, tx):
        ready = any(row.tutorialType == GAME_START and row.step >= GAME_START_FINISHED for row in tx.snapshot.tutorials)
        if not ready or self._source is None:  # Loading the table takes a moment, so ask for it last.
            return
        rows = {row.messageId: row for row in tx.snapshot.messages}
        planned = self._receive_due(tx, rows)
        backlog = frozenset(self._document(tx)["backlog"])
        talks = self._source.talks
        busy = {talks[row.messageId].group for row in rows.values()
                if row.messageStatusType in (SCHEDULED, RECEIVED) and row.messageId in talks}
        played = frozenset().union(*(kinds for feature in self.context.features
                                     for kinds in (feature.tutorials, feature.announces)))
        free = [arrival for arrival in self._arrivals if arrival.group not in busy and (
            not arrival.identity.startswith(_NOTICE) or NOTICES.get(arrival.identity) in played)]
        new = self._unlocked(tx, (arrival for arrival in free if arrival.identity not in backlog))
        for arrival in self._one_for_each_group(new, rows):
            planned = self._plan(tx, arrival.identity, rows, planned)
        if not busy and not new:
            old = [arrival for arrival in free if arrival.identity in backlog and (
                arrival.identity not in rows or rows[arrival.identity].messageStatusType < SCHEDULED)]
            for arrival in self._one_for_each_group(old, rows)[:1]:
                self._plan(tx, arrival.identity, rows, planned)

    def _document(self, tx):
        """The saved state. Without one, everything that is open by now becomes the backlog."""
        document = tx.load(DOCUMENT)
        if document is None:
            document = {"version": 1, "lines": {},
                        "backlog": [arrival.identity for arrival in self._unlocked(tx, self._arrivals)]}
            tx.store(DOCUMENT, document)
        return document

    def _receive_due(self, tx, rows):
        """Receive what is due, and return the time of the last conversation on its way."""
        schedules = {row.messageId: row for row in tx.snapshot.messageSchedules}
        lost, planned = [], tx.now_ms
        for identity, row in rows.items():
            if row.messageStatusType != SCHEDULED or identity not in self._source.talks:
                continue
            due = schedules[identity].scheduledTime if identity in schedules else 0
            if 0 < due <= tx.now_ms:
                row.messageStatusType, row.arrivedTime = RECEIVED, due
                tx.touch(row)
            elif 0 < due <= tx.now_ms + DAY_MS:
                planned = max(planned, due)
            elif identity != self._opening:  # It has no time, or one from a clock that was set back since.
                lost.append(identity)
        for identity in lost:
            planned = self._plan(tx, identity, rows, planned)
        return planned

    def _unlocked(self, tx, arrivals):
        """The conversations among these whose condition holds and that have not been sent yet."""
        sent = {row.messageId for row in tx.snapshot.messages if row.messageStatusType >= SCHEDULED}
        read = {row.storyId for row in tx.snapshot.stories if row.statusType == 2}
        return [arrival for arrival in arrivals
                if arrival.identity not in sent and (not arrival.story or arrival.story in read)
                and self.context.conditions.satisfied(arrival.condition, tx.snapshot, tx.now_ms)]

    def _one_for_each_group(self, arrivals, rows):
        """The first conversation of each group; who has been silent longest comes first."""
        first, last = {}, {}
        for arrival in arrivals:
            first.setdefault(arrival.group, arrival)
        for identity, row in rows.items():
            talk = self._source.talks.get(identity)
            if talk is not None:
                last[talk.group] = max(last.get(talk.group, 0), row.arrivedTime)
        return sorted(first.values(), key=lambda arrival: last.get(arrival.group, 0))

    def _plan(self, tx, identity, rows, after):
        """Schedule a conversation behind the one before it; a day ahead is enough."""
        shortest, longest = DELAY_MINUTES
        due = after + (shortest + crc32(identity.encode()) % (longest - shortest + 1)) * MINUTE_MS
        setting = self.context.catalog.setting()
        midnight = jst_day(due) * DAY_MS - JST_MS
        quiet, awake = (int(setting.get("messageExcludeTime" + name, default))
                        for name, default in (("Start", 0), ("End", 8 * HOUR_MS)))
        if quiet <= due - midnight < awake:
            due = midnight + awake
        if due > tx.now_ms + DAY_MS:
            return after
        row = rows.get(identity)
        if row is None:
            row = rows[identity] = tx.snapshot.messages.add(messageId=identity)
        schedule = next((entry for entry in tx.snapshot.messageSchedules if entry.messageId == identity), None)
        if schedule is None:
            schedule = tx.snapshot.messageSchedules.add(messageId=identity)
        row.messageStatusType, schedule.scheduledTime = SCHEDULED, due
        tx.touch(row, schedule)
        return due

    # Reading ------------------------------------------------------------------

    def handle(self, path, plain, request_id):
        action = self._ACTIONS.get(path)
        if action is None or self._source is None:
            return None
        try:
            # Every request names its target. The receipt only repeats the rows of a lost reply.
            return self.context.mutate(path, plain, lambda tx: action(self, tx), request_id=request_id,
                                       receipt=action is MessageArrivals._finish and request_id is not None)
        except _Elsewhere:
            return None

    def _receive(self, tx):
        rows = {row.messageId: row for row in tx.snapshot.messages
                if row.messageStatusType >= SCHEDULED and row.messageId in self._source.talks}
        if self._shown.arrived(tx.snapshot) is None:
            rows.pop(self._opening, None)  # As long as nothing else has arrived, the tutorial answers for it.
        wanted = [rows.get(identity) for identity in dict.fromkeys(tx.request.messageIds)]
        if not wanted or None in wanted:
            raise _Elsewhere
        schedules = {row.messageId: row.scheduledTime for row in tx.snapshot.messageSchedules}
        for row in wanted:
            if row.messageStatusType == SCHEDULED:
                due = schedules.get(row.messageId, 0)
                if not 0 < due <= tx.now_ms + EARLY_MS:
                    _refuse("This conversation is not due yet")
                row.messageStatusType, row.arrivedTime = RECEIVED, due
        tx.touch(*wanted)

    def _in_progress(self, tx):
        """The requested conversation, its master and the lines that the chosen replies lead to."""
        rows = self._shown.group(tx.snapshot, tx.request.messageGroupId) or ()
        row = next((row for row in rows if row.messageStatusType != FINISHED
                    and self._shown.timeline_id(row) == tx.request.timelineId), None)
        if row is None:
            raise _Elsewhere
        talk, picks = self._source.talks[row.messageId], tx.request.selectMessageDetailIds
        if not talk.replies.issuperset(picks):
            _refuse("The chosen replies do not belong to this conversation", RpcCode.INVALID_ARGUMENT)
        lines = talk.path(picks)
        # The game may still hold a reply of another branch from an account that was open before.
        chosen = [line for line in lines if line in picks]
        if list(row.selectMessageDetailIds) != chosen:
            del row.selectMessageDetailIds[:]
            row.selectMessageDetailIds.extend(chosen)
        return row, talk, lines

    def _save(self, tx):
        row, _talk, lines = self._in_progress(tx)
        if tx.request.messageDetailId not in lines:
            _refuse("The chosen replies do not lead to this line", RpcCode.INVALID_ARGUMENT)
        document = self._document(tx)
        document["lines"][row.messageId] = tx.request.messageDetailId
        tx.store(DOCUMENT, document)
        tx.touch(row)

    def _finish(self, tx):
        """End a conversation: its reliability, its calls and all that waits for either."""
        row, talk, lines = self._in_progress(tx)
        if talk.following[lines[-1]]:
            _refuse("The conversation has not reached its end", RpcCode.INVALID_ARGUMENT)
        row.messageStatusType = FINISHED
        idols = {idol.characterId: idol for idol in tx.snapshot.characters}
        for identity, gain in (talk.gains[line] for line in lines if line in talk.gains):
            idol = idols.get(identity)
            if idol is not None:  # A group talk may include an idol who has not joined yet.
                idol.reliability = min(idol.reliability + gain, _MAX_RELIABILITY)
                tx.response.isReliabilityUp = True
                tx.touch(idol)
        for schedule in [entry for entry in tx.snapshot.messageSchedules if entry.messageId == row.messageId]:
            tx.delete("messageSchedules", schedule)
        tx.touch(row, *bring_calls(self._source, tx.snapshot))
        document = self._document(tx)
        if document["lines"].pop(row.messageId, None) is not None:
            tx.store(DOCUMENT, document)

    _ACTIONS = {"/api.Message/Receive": _receive, "/api.Message/Save": _save, "/api.Message/Finish": _finish}
