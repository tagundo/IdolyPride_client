"""Home.Login as one transaction, and the three standing login bonuses.

Every feature joins the same transaction through ``on_login``, so a crash can
never save half a day change. The media account keeps the older handler. The
rules and their sources are in docs/missions-login-bonus.md.
"""
from __future__ import annotations

from .conditions import jst_day
from .feature_context import Feature, Login
from .grants import write_results
from .rpc import RpcCode, RpcFailure

_LOGIN = "/api.Home/Login"
_LIST, _RECEIVE = "/api.LoginBonus/List", "/api.LoginBonus/Receive"
_DOCUMENT = "login_bonus"
_CYCLE = "login_bonus-normal-01"  # 20 days, again and again.
_OFFERED = ("login_bonus-campaign-21-0624-01", "login_bonus-campaign-21-0624-02", _CYCLE)
_NOTIFICATION = 2
_LIMITS = {"lastLoginTime": 63, "loginCount": 31, "receiveCount": 31}


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local login bonus: " + reason)


def check_login_bonus(document):
    """Accept only the document that this version writes."""
    bonuses = document.get("bonuses")
    if (set(document) != {"version", "bonuses"} or type(document["version"]) is not int
            or document["version"] != 1 or type(bonuses) is not dict):
        raise ValueError("unknown login bonus document")
    for state in bonuses.values():
        if (type(state) is not dict or set(state) != {*_LIMITS, "loginBonusTextId"}
                or type(state["loginBonusTextId"]) is not str
                or any(type(state[name]) is not int or not 0 <= state[name] < 1 << bits
                       for name, bits in _LIMITS.items())
                or state["receiveCount"] > state["loginCount"]):
            raise ValueError("invalid login bonus state")


class LoginBonuses(Feature):
    """Counts login days; the bonuses stay off when the schema or payload lacks them."""

    documents = {_DOCUMENT: check_login_bonus}

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None

    @property
    def _masters(self) -> dict:
        """The offered bonuses in display order."""
        if self._loaded is None:
            catalog, rows = self.context.catalog, {}
            if _RECEIVE in self.context.schema.methods and catalog.available(
                    "LoginBonus", "LoginBonusText", "Condition"):
                rows = catalog.ids("LoginBonus")
            self._loaded = {row["id"]: row for row in sorted(
                (rows[identity] for identity in _OFFERED if identity in rows), key=lambda row: -row["priority"])}
        return self._loaded

    def handle(self, path, plain, request_id):
        if path == _LOGIN:
            # The first login of a day resets counters that the client keeps by itself, so a repeated one must
            # bring the same rows. The client names every login (0x4726114); other callers may leave it out.
            return self.context.mutate(path, plain, self._login, request_id=request_id, receipt=request_id is not None)
        if path == _LIST and self._masters:
            return self._list(path, plain)
        if path == _RECEIVE and self._masters:
            return self.context.mutate(path, plain, self._receive, request_id=request_id, receipt=True)
        return None

    def _login(self, tx):
        user, total = tx.snapshot.user, tx.snapshot.totalCount
        login = Login(tx.now_ms, user.lastLoginTime)
        if login.first_today:
            total.loginCount += 1
            user.lastLoginTime = tx.now_ms
            tx.touch(user, total)
        if not user.gameStartTime:
            user.gameStartTime = tx.now_ms
            tx.touch(user)
        if tx.request.HasField("settingInfo"):
            tx.settings = tx.request.settingInfo.SerializeToString()
        tx.response.paidJpy.SetInParent()
        for feature in self.context.features:
            feature.on_login(tx, login)

    def on_login(self, tx, login):
        """Open the next day of every bonus that this day has not counted yet.

        Each bonus keeps its own last day, so the first login after an update
        or an import starts the cycle at once.
        """
        if not self._masters:
            return
        document = tx.load(_DOCUMENT) or {"version": 1, "bonuses": {}}
        for identity, master in self._masters.items():
            state = document["bonuses"].get(identity)
            if (state is not None and jst_day(state["lastLoginTime"]) >= jst_day(tx.now_ms)
                    or self._finished(master, state)
                    or not self.context.conditions.satisfied(master["openConditionId"], tx.snapshot, tx.now_ms)):
                continue
            days = len(master["rewardIds"])
            if state is None or state["receiveCount"] >= days:
                # The client draws one cell per day, so the counters start again.
                state = {"loginCount": 0, "receiveCount": 0, "loginBonusTextId": ""}
            document["bonuses"][identity] = {
                **state, "lastLoginTime": tx.now_ms, "loginCount": min(state["loginCount"] + 1, days),
                "loginBonusTextId": self._greeting(tx.snapshot) if identity == _CYCLE else ""}
        self._save(tx, document)

    @staticmethod
    def _finished(master, state) -> bool:
        return master["id"] != _CYCLE and state is not None and state["receiveCount"] >= len(master["rewardIds"])

    def _greeting(self, snapshot) -> str:
        """The next idol that owns the outfit of her greeting; empty when nobody does."""
        owned = {row.costumeId for row in snapshot.costumes}
        texts = [row["id"] for row in self.context.catalog.rows("LoginBonusText")
                 if row["costumeId"] in owned]
        return texts[snapshot.totalCount.loginCount % len(texts)] if texts else ""

    def _save(self, tx, document):
        """Store the counters and light the menu badge while a day can be claimed."""
        tx.store(_DOCUMENT, document)
        waiting = any(state["receiveCount"] < state["loginCount"] for identity, state in document["bonuses"].items()
                      if identity in self._masters)
        rows = tx.snapshot.notifications
        badge = next((row for row in rows if row.notificationType == _NOTIFICATION), None)
        if badge is None and waiting:
            badge = rows.add(notificationType=_NOTIFICATION)
        if badge is not None and badge.valid != waiting:
            badge.valid = waiting
            tx.touch(badge)

    def _list(self, path, plain):
        self.context.request(path, plain)
        document = self.context.document(_DOCUMENT) or {"bonuses": {}}
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        for identity, master in self._masters.items():
            state = document["bonuses"].get(identity)
            if state is not None and not self._finished(master, state):
                _write(response.infos.add().userLoginBonus, identity, state)
        return response.SerializeToString()

    def _receive(self, tx):
        master = self._masters.get(tx.request.loginBonusId)
        if master is None:
            _fail("unknown login bonus", RpcCode.INVALID_ARGUMENT)
        document = tx.load(_DOCUMENT) or {"version": 1, "bonuses": {}}
        state, rewards = document["bonuses"].get(master["id"]), master["rewardIds"]
        if (state is None or state["receiveCount"] >= min(state["loginCount"], len(rewards))
                or not self.context.conditions.satisfied(master["receiveConditionId"], tx.snapshot, tx.now_ms)):
            _fail("there is no day to receive")
        resources = self.context.grants.resources(rewards[state["receiveCount"]])
        write_results(self.context.grants.grant(tx, resources), tx.response.rewards)
        state["receiveCount"] += 1
        self._save(tx, document)
        _write(tx.response.userLoginBonus, master["id"], state)


def _write(target, identity, state):
    target.loginBonusId = identity
    for name, value in state.items():
        setattr(target, name, value)
