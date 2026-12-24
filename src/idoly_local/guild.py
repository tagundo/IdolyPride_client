"""The VENUS union without other members: choice and daily check-in.

The eight unions and the bonus for trained staff are original, and the bundled
help says that showing the union screen is the check-in, once a day from 00:00.
A union live needs other managers, so there is never a season. The reply then
has no season at all: the game shows dashes, keeps the live button closed and
lets the player change the union at any time (GuildTopScreenView.SetData
0x55cc92c, 0x55cacd4). docs/union-and-office.md lists the local rules.
"""
from __future__ import annotations

from functools import cached_property

from .card_growth import function_open
from .conditions import jst_day
from .feature_context import Feature
from .grants import GUILD_MEDAL, Resource
from .rpc import RpcCode, RpcFailure
from .staff import TABLES, upgrades

# Local rules, because no master, help text or capture holds them -----------------------------
CHECK_IN_MEDALS = 50  # A day without trained staff. The first visit of a day pays, also the one right after joining.
EMPTY_GAUGE = 11  # Both ranks of every union: no manager is in one, so the game draws both gauges empty (0x55c5864).
# ---------------------------------------------------------------------------------------------

_LIST, _JOIN, _TOP = "/api.Guild/List", "/api.Guild/Join", "/api.Guild/Top"
_LOCK, _TUTORIAL = 12, 11


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local union: " + reason)


class Guilds(Feature):
    """Answers /api.Guild/List, Join and Top."""

    emits = frozenset({"guild_check_in"})

    @cached_property
    def _ready(self) -> bool:
        return self.context.catalog.available("Guild", "TotalStaffEnhanceAdvantage", *TABLES)

    @property
    def tutorials(self):
        return frozenset((_TUTORIAL,)) if self._ready else frozenset()

    def handle(self, path, plain, request_id):
        if path not in (_LIST, _JOIN, _TOP):
            return None
        if not self._ready:
            _fail("the original tables are missing")
        if path == _LIST:
            return self._list(path, plain)
        if path == _JOIN:
            return self.context.mutate(path, plain, self._join)
        # A second visit pays nothing, so a resent first one must bring its medals again.
        return self.context.mutate(path, plain, self._top, request_id=request_id, receipt=request_id is not None)

    @staticmethod
    def _enter(tx):
        if not function_open(tx, _LOCK):
            _fail("the union is still locked")

    def _list(self, path, plain):
        """The same list for everybody. Without results of a former season the game says so (0x55c5c50)."""
        self.context.request(path, plain)
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        for row in sorted(self.context.catalog.rows("Guild"), key=lambda row: row["order"]):
            response.guilds.add(id=row["id"], weaknessRank=EMPTY_GAUGE, memberAmountRank=EMPTY_GAUGE)
        return response.SerializeToString()

    def _join(self, tx):
        self._enter(tx)
        if tx.request.guildId not in self.context.catalog.ids("Guild"):
            _fail("unknown union", RpcCode.INVALID_ARGUMENT)
        tx.snapshot.user.guildId = tx.request.guildId
        tx.touch(tx.snapshot.user)

    def _top(self, tx):
        """Check in on the first visit of a day. A clock that was moved back pays nothing."""
        self._enter(tx)
        user, total = tx.snapshot.user, tx.snapshot.totalCount
        if user.guildId not in self.context.catalog.ids("Guild"):
            _fail("choose a union first")
        if jst_day(user.lastGuildCheckTime) < jst_day(tx.now_ms):
            medals = CHECK_IN_MEDALS + CHECK_IN_MEDALS * self._bonus(tx.snapshot) // 1000
            self.context.grants.grant(tx, [Resource(GUILD_MEDAL, "", medals)])
            tx.response.rewardGuildMedalAmount = medals
            user.lastGuildCheckTime = tx.now_ms
            total.guildCheckInCount += 1
            tx.emit("guild_check_in", count=1)
            tx.touch(user, total)

    def _bonus(self, snapshot) -> int:
        """Permil for the upgrades that the staff has now, as the training screen shows it (0x55cfb48)."""
        count = upgrades(snapshot)
        return max((row["advantagePermil"] for row in self.context.catalog.rows("TotalStaffEnhanceAdvantage")
                    if row["enhanceCount"] <= count), default=0)
