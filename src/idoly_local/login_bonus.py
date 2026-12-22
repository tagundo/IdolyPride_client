"""Home.Login as one transaction, and later the login bonuses (item 3).

Every feature joins the same transaction through ``on_login``, so a crash can
never save half a day change. The media account keeps the older handler.
"""
from __future__ import annotations

from .feature_context import Feature, Login

_LOGIN = "/api.Home/Login"


class LoginBonuses(Feature):
    """Counts login days exactly like the older handler; no bonus is paid yet."""

    def handle(self, path, plain, request_id):
        if path != _LOGIN:
            return None
        return self.context.mutate(path, plain, self._login)

    def _login(self, tx):
        user, total = tx.snapshot.user, tx.snapshot.totalCount
        login = Login(tx.now_ms, user.lastLoginTime)
        if login.first_today:
            total.loginCount += 1
        user.lastLoginTime = max(login.previous_ms, tx.now_ms)
        if not user.gameStartTime:
            user.gameStartTime = tx.now_ms
        if tx.request.HasField("settingInfo"):
            tx.settings = tx.request.settingInfo.SerializeToString()
        tx.touch(user, total)
        tx.response.paidJpy.SetInParent()
        for feature in self.context.features:
            feature.on_login(tx, login)
