"""Refusals that the game can tell apart.

A plain ``RpcFailure`` reaches the player as one general error. The 6.1.1 client
also reads three metadata keys of a failed reply (CreateApiError 0x6dddc08): a
number that lets the calling screen react by itself, the button of the dialog,
and a text. Use this where a screen has such a reaction, for example the coin
market that reloads its stock. ``rpc.py`` is frozen, hence the subclass.
"""
from __future__ import annotations

from enum import IntEnum

from .rpc import RpcFailure

ACTIONS = frozenset(("", "title", "home", "retry", "store", "continue_dialog", "continue_toast", "none"))


class ClientError(IntEnum):
    """The ErrorCode numbers of the client that a local handler can mean."""

    DATE_CHANGED = 1003
    OPPONENT_NOT_FOUND = 3002
    CONDITION_INVALID = 3010
    RESOURCE_NOT_ENOUGH = 3011
    MARKET_ITEM_EXPIRED = 3013
    MARKET_RESET_EXPIRED = 3014
    LIVE_RESULT_NOT_FOUND = 3019
    PVP_SEASON_NOT_OPENED = 3020
    FUNCTION_LOCKED = 3022


class ClientRefusal(RpcFailure):
    """An RpcFailure with the client's own error number; ``details`` stays in the log."""

    def __init__(self, code, details, error: ClientError, *, action: str = "", message: str = ""):
        super().__init__(code, details)
        if action not in ACTIONS:
            raise ValueError("Unknown client error action: " + action)
        self.error, self.action, self.message = ClientError(error), action, message

    @property
    def metadata(self) -> tuple[tuple[str, str | bytes], ...]:
        """gRPC metadata of the failed reply; a transport encodes the ``-bin`` value."""
        rows = (("x-error-code", str(int(self.error))), ("x-error-action", self.action),
                ("x-error-message-bin", self.message.encode("utf-8")))
        return tuple(row for row in rows if row[1])
