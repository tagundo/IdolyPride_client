"""Mana Nagase's diary pages and their read marks, for both accounts.

No master table lists the diary. Its 445 pages are exactly the ``img_ui_diary_YY-MM-DD``
images of the original resource catalogue, and the client opens a page image by that date.
The release order of the pages is unknown, so every page is available at once (local policy).
"""
from __future__ import annotations

from itertools import count
from typing import NamedTuple

from .feature_context import Feature
from .rpc import RpcCode, RpcFailure

_LIST = "/api.Diary/GetInfos"
_READ = "/api.Diary/Read"

_DAYS = (
    (2016, 5, "5-31"),
    (2016, 6, "1-30"),
    (2016, 7, "2 5-31"),
    (2016, 8, "1-31"),
    (2016, 9, "1-21 23-30"),
    (2016, 10, "1-31"),
    (2016, 11, "1-12 15-20 23-25 27-28"),
    (2016, 12, "4 7 11-22 24-27 30-31"),
    (2017, 1, "1 3 6-12 19-28 30"),
    (2017, 2, "2-3 5-7 9 11 14 16 19-22 27"),
    (2017, 3, "2-6 10 13-17 21-31"),
    (2017, 4, "1 3 6-7 11-13 18 21 26-27 29-30"),
    (2017, 5, "1-6 9-11 14 18-19 22 24 26 29"),
    (2017, 6, "2 5-9 14 16-19 22-24 27-28"),
    (2017, 7, "1 4-5 16-30"),
    (2017, 8, "2-4 8 10-13 16 19 22-31"),
    (2017, 9, "1-5 10 12 14-15 18-19 23 27 29-30"),
    (2017, 10, "1-9 11 17-20 25-31"),
    (2017, 11, "1-22 25 27-30"),
    (2017, 12, "1-2 4-9 11-16 18-27"),
)
# Identities run in date order. The public solis-server catalogue leaves these numbers out;
# docs/diary-support.md names that source.
_UNUSED_NUMBERS = frozenset((*range(58, 64), *range(450, 500)))


class Page(NamedTuple):
    id: str
    year: int
    month: int
    day: int

    @property
    def asset_id(self) -> str:
        return f"{self.year % 100:02}-{self.month:02}-{self.day:02}"


def _pages():
    numbers = (number for number in count(1) if number not in _UNUSED_NUMBERS)
    for year, month, days in _DAYS:
        for span in days.split():
            first, _, last = span.partition("-")
            for day in range(int(first), int(last or first) + 1):
                yield Page(f"diary-{next(numbers):03}", year, month, day)


PAGES = tuple(_pages())
_IDENTITIES = frozenset(page.id for page in PAGES)


def check_diary(document: dict) -> None:
    """Accept only a list of distinct known pages."""
    read = document.get("read")
    if (set(document) != {"version", "read"} or type(document["version"]) is not int or document["version"] != 1
            or type(read) is not list or any(type(identity) is not str for identity in read)
            or len(set(read)) != len(read) or not _IDENTITIES.issuperset(read)):
        raise ValueError("Unknown diary read marks")


def _read_pages(document: dict | None) -> frozenset[str]:
    return frozenset(document["read"]) if document is not None else frozenset()


class Diary(Feature):
    """List every page, store its read mark once and light the Home badge."""

    media = True
    home_snapshot = False
    documents = {"diary": check_diary}

    def handle(self, path, plain, request_id):
        if path == _LIST:
            return self._list(plain)
        if path == _READ:
            # The request names its target state, so a retry needs no receipt.
            return self.context.mutate(path, plain, self._read)
        return None

    def fill_home(self, home, snapshot):
        if "isRemainingDiary" in home.DESCRIPTOR.fields_by_name:  # Reduced protocols lack the diary.
            home.isRemainingDiary = len(_read_pages(self.context.document("diary"))) < len(PAGES)

    def _list(self, plain):
        self.context.request(_LIST, plain)
        read = _read_pages(self.context.document("diary"))
        response = self.context.schema.response_type(_LIST)()
        for page in PAGES:
            response.infos.add(id=page.id, year=page.year, month=page.month, day=page.day,
                               assetId=page.asset_id, isRead=page.id in read)
        response.commonResponse.SetInParent()
        return response.SerializeToString()

    def _read(self, tx):
        requested = frozenset(tx.request.diaryIds)
        if not requested:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "At least one diary page is required")
        if not requested <= _IDENTITIES:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Unknown diary page")
        read = _read_pages(tx.load("diary"))
        tx.store("diary", {"version": 1, "read": [page.id for page in PAGES if page.id in read | requested]})
