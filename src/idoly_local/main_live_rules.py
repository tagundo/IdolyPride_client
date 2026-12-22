"""Quest rules and settlement helpers for main lives in areas 1 to 6 (item 2)."""
from __future__ import annotations

from .feature_context import Feature


class MainLiveRules(Feature):
    """Joins logins, so that accounts past an area can be repaired there.

    Quest.Start and the quest lists stay in main_live.py and quest.py.
    """
