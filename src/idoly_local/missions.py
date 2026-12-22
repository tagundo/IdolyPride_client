"""Mission list, claims, progress and beginner missions (item 3).

``settle`` is the mission event sink. It sees every action that goes through
FeatureContext.mutate, together with ``tx.events``, before the reply is built.
"""
from __future__ import annotations

from .feature_context import Feature


class Missions(Feature):
    """Not restored yet; events are accepted and ignored."""
