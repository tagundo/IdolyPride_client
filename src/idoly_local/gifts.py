"""Gift box and automatic titles of the ordinary account.

The box is the feature document ``gifts``. Official captures fix the replies, the
list and claim order, the Gift notification row and that a title with
``Emblem.autoProvideConditionId`` arrives as a gift without a deadline. The local
policies are named in docs/gift-and-ticket-gacha.md.
"""
from __future__ import annotations

from uuid import uuid4

from .conditions import DAY_MS
from .feature_context import Feature
from .grants import ACCESSORY, CARD, EMBLEM, GOLD, KINDS, STONE, Resource, write_results
from .rpc import RpcCode, RpcFailure
from .social import _validate_enums

_LIST, _RECEIVE, _HISTORY = "/api.Gift/List", "/api.Gift/Receive", "/api.Gift/ListHistory"
_STARTER = "initial_user_gift"
_NOTIFICATION = 3
_BY_LIMIT, _OTHER = 2, 999
# GiftFilterType: the resource kinds it shows. Every other kind is "Other".
_FILTERS = {1: (STONE, 16), 2: (CARD,), 3: (6, 7, 21), 4: (ACCESSORY,), 5: (GOLD,)}
_MAX = (1 << 63) - 1
HISTORY_KEPT = 100


def _check_rows(rows, time):
    if type(rows) is not list:
        raise ValueError("Gift rows must be a list")
    for row in rows:
        if (type(row) is not dict or set(row) != {"id", "kind", "resource", "amount", "posted", time}
                or type(row["id"]) is not str or not row["id"] or type(row["resource"]) is not str
                or type(row["kind"]) is not int or row["kind"] not in KINDS
                or any(type(row[key]) is not int or not low <= row[key] <= _MAX
                       for key, low in (("amount", 1), ("posted", 1), (time, 0)))):
            raise ValueError("Invalid gift row")


def check_gifts(document):
    """Refuse a gift box that this version cannot read."""
    if (set(document) != {"version", "starter", "list", "history"} or document["version"] != 1
            or type(document["starter"]) is not bool):
        raise ValueError("Unknown gift box")
    _check_rows(document["list"], "limit")
    _check_rows(document["history"], "received")
    if len({row["id"] for row in document["list"]}) != len(document["list"]):
        raise ValueError("Repeated gift identity")


def _empty():
    return {"version": 1, "starter": False, "list": [], "history": []}


def _open(box, now_ms):
    return [row for row in box["list"] if not row["limit"] or row["limit"] > now_ms]


def _posted(resources, now_ms, limit_ms=0):
    """Box rows for new gifts. Identities rise, so equal times keep the order of the reward."""
    return [{"id": identity, "kind": row.kind, "resource": row.id, "amount": row.amount, "posted": now_ms,
             "limit": limit_ms} for identity, row in zip(sorted(str(uuid4()) for _row in resources), resources)]


def post(tx, resources, days=0, *, until_ms=None):
    """Send rewards of another feature to the box of an ordinary account, for this many days or until this time.

    ``Gifts.settle`` lights the badge at the end of the same transaction. An older
    app refuses a box with a resource kind that it does not know, so send only
    kinds of the second round: no recipes, goods, story tickets or office points.
    """
    box = tx.load("gifts") or _empty()
    limit = until_ms if until_ms is not None else tx.now_ms + days * DAY_MS
    tx.store("gifts", {**box, "list": box["list"] + _posted(resources, tx.now_ms, limit)})


def _shown(rows, request):
    kinds = [kind for number in request.filters for kind in _FILTERS.get(number, ())]
    known = [kind for group in _FILTERS.values() for kind in group]
    if any(request.filters):
        rows = [row for row in rows if row["kind"] in kinds or _OTHER in request.filters and row["kind"] not in known]
    rows = sorted(rows, key=lambda row: row["id"])
    # A stable sort keeps equal times in identity order, as in the capture.
    rows.sort(key=lambda row: (row["limit"] or _MAX) if request.sortType == _BY_LIMIT else row["posted"],
              reverse=request.desc)
    return rows


class Gifts(Feature):
    """Posts the starter gift and earned titles, and pays what the player claims."""

    documents = {"gifts": check_gifts}

    def handle(self, path, plain, request_id):
        if path == _RECEIVE:
            return self.context.mutate(path, plain, self._receive, request_id=request_id, receipt=True)
        if path not in (_LIST, _HISTORY):
            return None
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        if path == _LIST:
            _validate_enums(request)
            if request.offset < 0:
                raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Gift offset must not be negative")
        box = self.context.document("gifts")
        if box is not None:
            (self._list if path == _LIST else self._list_history)(box, request, response)
        return response.SerializeToString()

    def _page(self):
        return self.context.catalog.setting()["giftDefaultFetchSize"]

    def _list(self, box, request, response):
        rows, end = _shown(_open(box, self.context.now_ms()), request), request.offset + self._page()
        response.count, response.hasNext = len(rows), end < len(rows)
        for row in rows[request.offset:end]:
            response.gifts.add(giftId=row["id"], resourceType=row["kind"], resourceId=row["resource"],
                               amount=row["amount"], postedTime=row["posted"], limitTime=row["limit"])

    @staticmethod
    def _list_history(box, request, response):
        for row in box["history"]:
            response.gifts.add(giftId=row["id"], resourceType=row["kind"], resourceId=row["resource"],
                               amount=row["amount"], postedTime=row["posted"], ReceivedTime=row["received"])

    def _receive(self, tx):
        wanted = list(tx.request.giftIds)
        if not 0 < len(wanted) <= self._page() or len(set(wanted)) != len(wanted) or "" in wanted:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "One page of different gift identities is required")
        box = tx.load("gifts") or _empty()
        found = sorted((row for row in _open(box, tx.now_ms) if row["id"] in wanted),
                       key=lambda row: (row["posted"], row["id"]))
        claimed = self._fitting(tx, found)
        names = {row["id"] for row in claimed}
        if claimed:
            write_results(self.context.grants.grant(tx, _resources(claimed)), tx.response.results)
            received = [{**{key: value for key, value in row.items() if key != "limit"}, "received": tx.now_ms}
                        for row in claimed]
            tx.store("gifts", {**box, "list": [row for row in box["list"] if row["id"] not in names],
                               "history": (received + box["history"])[:HISTORY_KEPT]})
        tx.response.receivedGiftIds.extend(row["id"] for row in claimed)
        tx.response.unreceivedGiftIds.extend(name for name in wanted if name not in names)
        # The client shows this flag as "Max limit reached". Expired gifts do not set it.
        tx.response.hasUnreceivedGift = len(claimed) < len(found)

    def _fitting(self, tx, rows):
        """The gifts that the account can take together, oldest first."""
        if self._fits(tx, rows):
            return rows
        fitting = []
        for row in rows:
            if self._fits(tx, [*fitting, row]):
                fitting.append(row)
        return fitting

    def _fits(self, tx, rows):
        try:
            self.context.grants.check(tx, _resources(rows))
        except RpcFailure:
            return False
        return True

    def fill_home(self, home, snapshot):
        box = self.context.document("gifts")
        if box is not None:
            home.hasReceivableGift = bool(_open(box, self.context.now_ms()))

    def settle(self, tx):
        """Post what became due, drop expired gifts and keep the notification right."""
        if _LIST not in self.context.schema.methods:
            return  # The minimal schema has neither gifts nor notifications.
        box = tx.load("gifts") or _empty()
        due, starter = list(self._titles(tx, box)), box["starter"]
        if not starter and (tx.starter_version or 0) > 0 and _STARTER in self.context.catalog.rewards():
            due, starter = [*self.context.grants.resources(_STARTER), *due], True
        rows = _open(box, tx.now_ms) + _posted(due, tx.now_ms)
        if due or len(rows) != len(box["list"]):
            tx.store("gifts", {**box, "starter": starter, "list": rows})
        saved = next((row for row in tx.snapshot.notifications if row.notificationType == _NOTIFICATION), None)
        if saved is None and rows:
            saved = tx.snapshot.notifications.add(notificationType=_NOTIFICATION)
        if saved is not None and saved.valid != bool(rows):
            saved.valid = bool(rows)
            tx.touch(saved)

    def _titles(self, tx, box):
        """Titles whose original condition holds and that are neither owned nor posted."""
        if not self.context.catalog.rows("Condition"):
            return
        known = {row.emblemId for row in tx.snapshot.emblems}
        known.update(row["resource"] for row in box["list"] if row["kind"] == EMBLEM)
        for title in self.context.catalog.rows("Emblem"):
            condition = title.get("autoProvideConditionId")
            if (condition and title["id"] not in known
                    and self.context.conditions.satisfied(condition, tx.snapshot, tx.now_ms)):
                yield Resource(EMBLEM, title["id"], 1)


def _resources(rows):
    return [Resource(row["kind"], row["resource"], row["amount"]) for row in rows]
