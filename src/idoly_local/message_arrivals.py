"""New conversations of the ordinary account (item 2.6). Nothing is answered yet."""
from __future__ import annotations

from .feature_context import Feature


class MessageArrivals(Feature):
    """Schedules conversations in ``settle`` and takes over the message RPCs that change the account."""
