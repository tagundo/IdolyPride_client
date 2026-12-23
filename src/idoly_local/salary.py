"""The monthly salary of the ordinary account.

Every month with a login has one payslip in the document ``salary``. It follows
the account until the last day of the month begins, and at noon of that day it
can be paid. The original help, screen texts and masters give the period, the
measured values and the amounts. The local policies, above all free stones for
the original paid ones, are named in docs/salary-and-venus-rank.md.
"""
from __future__ import annotations

import re

from .conditions import DAY_MS, HOUR_MS, jst_day
from .feature_context import Feature
from .grants import STONE, Resource
from .periods import jst_date, jst_time
from .rpc import RpcCode, RpcFailure

_LIST, _PAY = "/api.Salary/GetPayslip", "/api.Salary/Pay"
_DOCUMENT = "salary"
_CONTEST = 2  # AreaType of the high-score live.
_KEPT = 12  # The client never asks for more months (0x43a36c0).
# SalaryDetailType: the measured value of a payslip and what it pays. Nothing in this server
# or in an imported account knows work hours (2), union lives (3) or fan event scores (6).
_PARTS = {1: ("managerLevel", "basicSalary"), 4: ("totalCardLevel", "cardLevelBonus"),
          5: ("totalFanAmount", "fanAmountBonus"), 8: ("totalContestScore", "contestScoreBonus"),
          9: ("hierarchyPoint", "hierarchyGradeBonus")}
_PAID = tuple(paid for _value, paid in _PARTS.values())
_OFFICE = ("archiveCompanyPoint", "archiveCompanyPointCoefficientPermil")
_GRADE = "hierarchyDetailGradeId"
_LONG = ("totalFanAmount", "totalContestScore", "hierarchyPoint")
_NUMBERS = {name: 1 << (63 if name in _LONG else 31) for names in (*_PARTS.values(), _OFFICE) for name in names}
_MONTH = re.compile(r"(19[7-9]\d|[2-8]\d{3})(0[1-9]|1[0-2])")


def _period(month):
    """Begin of a month like "202701" and of its last day, which is payday and no longer counts."""
    year, number = int(month[:4]), int(month[4:])
    return jst_time(year, number), jst_time(year, number + 1) - DAY_MS


def _total(slip):
    """What GetTotalDiamondPayments (0x4795c90) adds up on the screen."""
    return sum(slip[name] for name in _PAID)


def check_salary(document):
    """Accept only the document that this version writes."""
    months = document.get("months")
    if (set(document) != {"version", "months"} or type(document["version"]) is not int
            or document["version"] != 1 or type(months) is not dict):
        raise ValueError("unknown salary document")
    for month, row in months.items():
        slip = row.get("slip") if type(row) is dict else None
        if (_MONTH.fullmatch(month) is None or type(slip) is not dict or set(row) != {"paid", "slip"}
                or type(row["paid"]) is not bool or set(slip) != {"loginTimes", _GRADE, *_NUMBERS}
                or any(type(slip[name]) is not int or not 0 <= slip[name] < limit for name, limit in _NUMBERS.items())
                or type(slip[_GRADE]) is not str or type(slip["loginTimes"]) is not list):
            raise ValueError("invalid payslip")
        begin, last_day = _period(month)
        # The payslip has no cell for another day (0x52628cc).
        if any(type(time) is not int or not begin <= time < last_day for time in slip["loginTimes"]):
            raise ValueError("invalid login time")


class Salaries(Feature):
    """Measures the running month, shows the payslips and pays each one once."""

    documents = {_DOCUMENT: check_salary}

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None

    @property
    def _tables(self):
        """Pay steps by kind, the high-score lives and the office setting; None while a master is missing."""
        if self._loaded is None:
            catalog, contests = self.context.catalog, set()
            if _PAY in self.context.schema.methods and catalog.available(
                    "Salary", "CompanySalarySetting", "Area", "Condition"):
                contests = {quest for area in catalog.rows("Area") if area["type"] == _CONTEST
                            for quest in area["questIds"]}
            self._loaded = ()
            if contests:
                steps = {}
                for row in catalog.rows("Salary"):
                    steps.setdefault(row["type"], []).append((int(row["threshold"]), int(row["amount"])))
                self._loaded = steps, contests, catalog.rows("CompanySalarySetting")[0]
        return self._loaded or None

    def handle(self, path, plain, request_id):
        if path not in (_LIST, _PAY):
            return None
        if not self._tables:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local salary: the original tables are missing")
        # The request names the month, so a repeated one needs no stored reply.
        return self._list(path, plain) if path == _LIST else self.context.mutate(path, plain, self._pay)

    def on_login(self, tx, login):
        # A clock that was moved back attends nothing: the month may have been paid and forgotten long ago.
        self._measure(tx, attended=jst_day(tx.now_ms) >= jst_day(login.previous_ms))

    def settle(self, tx):
        self._measure(tx)

    def _measure(self, tx, attended=False):
        """Bring the payslip of the running month up to date; the first login begins it."""
        if not self._tables:
            return
        year, number, _day = jst_date(tx.now_ms)
        month = f"{year}{number:02}"
        if tx.now_ms >= _period(month)[1]:
            return
        document = tx.load(_DOCUMENT) or {"version": 1, "months": {}}
        row = document["months"].get(month)
        if row is None and not attended or row is not None and row["paid"]:
            return  # A clock that was moved back must not reopen a paid month.
        times = list(row["slip"]["loginTimes"]) if row is not None else []
        if attended and jst_day(tx.now_ms) not in map(jst_day, times):
            times.append(tx.now_ms)
        slip = self._slip(tx.snapshot, times, tx.now_ms)
        if row is not None and slip == row["slip"]:
            return
        months = {**document["months"], month: {"paid": False, "slip": slip}}
        kept = sorted(months)[-_KEPT:]
        tx.store(_DOCUMENT, {**document, "months": {name: entry for name, entry in months.items()
                                                    if name in kept or not entry["paid"] and _total(entry["slip"])}})

    def _slip(self, snapshot, times, now_ms):
        """The fields of the client's Payslip that this account can fill.

        ``mostGrownCharacterId`` has no known meaning and stays empty: the screen
        then shows any owned idol (0x43a6f3c).
        """
        steps, contests, office = self._tables
        hierarchy = snapshot.hierarchy
        points = hierarchy.currentFixedPoint + hierarchy.currentVariablePoint
        values = {
            "managerLevel": snapshot.user.managerLevel, "totalCardLevel": sum(row.level for row in snapshot.cards),
            "totalFanAmount": sum(row.lightFanAmount + row.middleFanAmount + row.heavyFanAmount
                                  for row in snapshot.characters),
            "totalContestScore": sum(row.highestScore for row in snapshot.quests if row.questId in contests),
            "hierarchyPoint": points}
        slip = {"loginTimes": times, **dict.fromkeys(_OFFICE, 0), **values}
        for kind, (value, paid) in _PARTS.items():
            slip[paid] = max((step for step in steps.get(kind, ()) if step[0] <= values[value]), default=(0, 0))[1]
        slip["basicSalary"] *= len(times)
        if self.context.conditions.satisfied(office["functionUnlockConditionId"], snapshot, now_ms):
            # GetTotalPointPayments (0x4795cd0) rounds every part down by itself.
            permil = office["pointCoefficientPermil"]
            slip.update(zip(_OFFICE, (sum(slip[name] * permil // 1000 for name in _PAID), permil)))
        try:
            slip[_GRADE] = self.context.catalog.hierarchy_grade(points, hierarchy.bestDetailGradeId)
        except RpcFailure:
            slip[_GRADE] = ""  # The screens accept it (0x43a744c); a login must not fail here.
        return slip

    def _write(self, target, month, slip):
        """Fill a Payslip message; the days are derived, so that they cannot disagree."""
        begin, last_day = _period(month)
        target.year, target.month, target.loginDays = int(month[:4]), int(month[4:]), len(slip["loginTimes"])
        past = jst_day(min(self.context.now_ms(), last_day - 1)) - jst_day(begin) + 1
        target.absenceDays = max(past - target.loginDays, 0)
        for name, value in slip.items():
            if name == "loginTimes":
                target.loginTimes.extend(value)
            else:
                setattr(target, name, value)

    def _list(self, path, plain):
        """The payslips that exist, oldest first: the screens open their last one (0x43a4124)."""
        request = self.context.request(path, plain)
        document = self.context.document(_DOCUMENT) or {"months": {}}
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        for month in sorted(document["months"].keys() & {str(number) for number in request.yearMonths}):
            self._write(response.payslips.add(), month, document["months"][month]["slip"])
        return response.SerializeToString()

    @staticmethod
    def _due(month, row, now_ms):
        return not row["paid"] and _total(row["slip"]) > 0 and now_ms >= _period(month)[1] + 12 * HOUR_MS

    def fill_home(self, home, snapshot):
        """The oldest unpaid salary opens the payday overlay, which asks for it (0x55eccac)."""
        document = self.context.document(_DOCUMENT) if self._tables else None
        for month, row in sorted((document or {"months": {}})["months"].items()):
            if self._due(month, row, self.context.now_ms()):
                self._write(home.payslip, month, row["slip"])
                return

    def office_points(self) -> int:
        """What the payslip of the running month brings the office; its salary button shows this (0x5354fd8)."""
        year, number, _day = jst_date(self.context.now_ms())
        document = self.context.document(_DOCUMENT) if self._tables else None
        row = document["months"].get(f"{year}{number:02}") if document is not None else None
        return row["slip"][_OFFICE[0]] if row is not None else 0

    def _pay(self, tx):
        document, month = tx.load(_DOCUMENT), f"{tx.request.year:04}{tx.request.month:02}"
        row = document["months"].get(month) if document is not None and _MONTH.fullmatch(month) else None
        if row is None:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local salary: there is no payslip for this month")
        slip, user, company = row["slip"], tx.snapshot.user, tx.snapshot.company
        if not row["paid"]:
            if not self._due(month, row, tx.now_ms):
                raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local salary: there is nothing to pay yet")
            # A full balance must not stop Home, which asks again at every visit.
            self.context.grants.grant(tx, [Resource(STONE, "", _total(slip))], truncate=True)
            user.highestSalary = max(user.highestSalary, _total(slip))
            company.salaryPoint += slip["archiveCompanyPoint"]
            row["paid"] = True
            tx.store(_DOCUMENT, document)
        # A resent request finds the month paid and gets the same facts again, without another payment.
        tx.touch(tx.snapshot.balance, user, *([company] if slip["archiveCompanyPoint"] else ()))
        self._write(tx.response.payslip, month, slip)
