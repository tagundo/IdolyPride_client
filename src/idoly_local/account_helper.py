# SPDX-License-Identifier: AGPL-3.0-or-later
"""Help with an ordinary account: resources for its gift box, and parts of it from the start.

Resources go the way of every other reward. They wait in the gift box of the game, and its own
limits apply when they are claimed (gifts.py, grants.py). A part that starts again gets what a new
account has there; everything else of the account stays. ``account_manager`` keeps a restore
point of the account before that.
"""
from __future__ import annotations

from typing import NamedTuple

from .grants import GOLD, ITEM, MANAGER_EXP, STONE, Resource

MOST, AT_ONCE = 99_999_999, 20  # Of one resource, and resources of one call.
_PLAIN = (STONE, GOLD, MANAGER_EXP)  # Without an identity.
_READ, _UNREAD = 2, 1  # StoryStatusType
# AreaType: the main lives, the high score lives and the daily lives; the tower and the EX towers.
_LIVES, _TOWERS = (1, 2, 3), (4, 5)


class Part(NamedTuple):
    """``fields`` of the snapshot, ``documents`` and ``tables`` that are as in a new account again."""
    fields: tuple = ()
    documents: tuple = ()
    tables: tuple = ()
    areas: tuple = ()  # Kinds of areas whose clears and scores go.


PARTS = {
    "stories": Part(),  # Every story stays open, and is unread.
    "messages": Part(("messages", "messageSchedules", "telephones"), ("messages",)),
    "love": Part(("loves",), (), ("profile_love_progress",)),
    "lives": Part((), ("live_records", "contest"), (), _LIVES),
    "tower": Part((), ("tower",), (), _TOWERS),
    "missions": Part(("missions",), ("missions",)),
    "shops": Part((), ("shops", "exchange", "market")),
}


def _take(snapshot, fresh, field):
    snapshot.ClearField(field)
    getattr(snapshot, field).MergeFrom(getattr(fresh, field))


def _restart_lives(snapshot, fresh, kinds, catalog):
    areas = {row["id"] for row in catalog.rows("Area", required=True) if row["type"] in kinds}
    quests = {row["id"] for row in catalog.rows("Quest", required=True) if row["areaId"] in areas}
    for field, name, gone in (("areas", "areaId", areas), ("quests", "questId", quests)):
        rows = getattr(snapshot, field)
        for at in range(len(rows) - 1, -1, -1):
            if getattr(rows[at], name) in gone:
                del rows[at]
        rows.extend(row for row in getattr(fresh, field) if getattr(row, name) in gone)


def _restart_messages(snapshot, fresh, catalog):
    """The conversation of the opening stays: the tutorial brings it, and that is over."""
    opening = catalog.setting().get("tutorialMessageId")
    kept = [type(row).FromString(row.SerializeToString()) for row in snapshot.messages if row.messageId == opening]
    for field in PARTS["messages"].fields:
        _take(snapshot, fresh, field)
    if kept and not any(row.messageId == opening for row in snapshot.messages):
        snapshot.messages.extend(kept)


def restarted(bundle, parts, fresh, schema, catalog):
    """A copy of an account bundle whose ``parts`` are as in ``fresh``, the bundle of a new account."""
    if type(parts) is not list or not parts or len(set(parts)) != len(parts) or not set(parts) <= PARTS.keys():
        raise ValueError("account_parts_invalid")
    message = schema.response_type("/api.User/Get")
    (row,), (new,) = bundle["tables"]["snapshots"], fresh["tables"]["snapshots"]
    snapshot, start = message.FromString(row["response"]), message.FromString(new["response"])
    tables, documents, emptied = dict(bundle["tables"]), set(), set()
    for name in parts:
        part = PARTS[name]
        if name == "stories":
            for story in snapshot.stories:
                if story.statusType == _READ:
                    story.statusType = _UNREAD
        elif name == "messages":
            _restart_messages(snapshot, start, catalog)
        else:
            for field in part.fields:
                _take(snapshot, start, field)
        if part.areas:
            _restart_lives(snapshot, start, part.areas, catalog)
        documents.update(part.documents)
        emptied.update(part.tables)
    tables["snapshots"] = [{**row, "response": snapshot.SerializeToString()}]
    for table in emptied:
        tables[table] = []
    tables["profile_feature_state"] = [row for row in tables["profile_feature_state"] if row["feature"] not in documents]
    return {**bundle, "tables": tables}


def _resources(entries):
    if type(entries) is not list or not 0 < len(entries) <= AT_ONCE:
        raise ValueError("account_items_invalid")
    found = []
    for entry in entries:
        if (type(entry) is not dict or set(entry) != {"kind", "id", "amount"} or type(entry["kind"]) is not int
                or type(entry["id"]) is not str or type(entry["amount"]) is not int or not 0 < entry["amount"] <= MOST
                or (entry["kind"] in _PLAIN) == bool(entry["id"]) or entry["kind"] not in (*_PLAIN, ITEM)):
            raise ValueError("account_items_invalid")
        found.append(Resource(entry["kind"], entry["id"], entry["amount"]))
    return found


class Helper:
    """What can be sent to one ordinary account, and the sending."""

    def __init__(self, schema, state, profile, master_dir):
        from .feature_routes import FeatureRoutes
        self.context = FeatureRoutes(schema, state, profile, master_dir).context

    def _names(self, translate):
        try:
            return translate("Item")
        except Exception:  # Also those of a platform's AES. The Japanese names are always there.
            return {}

    def items(self, translate):
        """Everything that the gift box can bring: [{kind, id, name, amount that the account has}]."""
        from .grants import _EXPIRY
        from .rpc import RpcFailure
        snapshot, names = self.context.glance(), self._names(translate)
        owned = {}
        for row in snapshot.items:
            owned[row.itemId] = owned.get(row.itemId, 0) + row.amount
        gold = next((row.amount for row in snapshot.points if row.pointType == 1), 0)
        found = [{"kind": STONE, "id": "", "name": "", "owned": snapshot.balance.freeBalance + snapshot.balance.paidBalance},
                 {"kind": GOLD, "id": "", "name": "", "owned": gold},
                 {"kind": MANAGER_EXP, "id": "", "name": "", "owned": snapshot.user.managerExp}]
        for row in sorted(self.context.catalog.rows("Item", required=True), key=lambda row: (row.get("order") or 0, row["id"])):
            if not row["id"].startswith("item-") or not row.get("name"):
                continue
            try:
                self.context.grants._check(Resource(ITEM, row["id"], 1))
            except RpcFailure:
                continue
            days = _EXPIRY.search(row.get("description") or "")
            found.append({"kind": ITEM, "id": row["id"], "name": names.get(row["id"]) or row["name"],
                          "owned": owned.get(row["id"], 0), **({"days": int(days[1])} if days else {})})
        return found

    def give(self, entries):
        """Send resources to the gift box, where they wait without a deadline."""
        from .gifts import post
        from .rpc import RpcFailure
        resources = _resources(entries)

        def change(tx):
            self.context.grants.check(tx, resources)
            post(tx, resources, until_ms=0)

        try:
            self.context.mutate("/api.Gift/List", b"", change)
        except RpcFailure:
            raise ValueError("account_items_refused") from None
