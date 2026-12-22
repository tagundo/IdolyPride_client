"""Ordered restored features, asked before the older handlers.

The order decides who answers first, who joins a login first, and in which
order ``settle`` runs: the lesson clock pays before missions count the finished
action, and gifts look at the conditions of automatic titles after both.
"""
from __future__ import annotations

import logging
import sqlite3

from .card_growth import CardGrowth
from .diary import Diary
from .feature_context import Feature, FeatureContext
from .gacha import Gacha
from .gifts import Gifts
from .lessons import LessonClock
from .login_bonus import LoginBonuses
from .main_live_rules import MainLiveRules
from .missions import Missions
from .rpc import RpcFailure

LOG = logging.getLogger(__name__)
FEATURES = (CardGrowth, MainLiveRules, LessonClock, LoginBonuses, Missions, Gifts, Gacha, Diary)


class FeatureRoutes:
    """Dispatch to the features that belong to this account's mode."""

    def __init__(self, schema, state, profile, master_dir, *, media_mode=False, clock=None):
        self.context = FeatureContext(schema, state, profile, master_dir, media_mode=media_mode, clock=clock)
        self.context.features = tuple(kind(self.context) for kind in FEATURES if kind.media or not media_mode)

    def handle(self, path: str, plain: bytes, request_id: str | None) -> bytes | None:
        for feature in self.context.features:
            response = feature.handle(path, plain, request_id)
            if response is not None:
                return response
        return None

    def fill_home(self, raw: bytes, main_lives=None) -> bytes:
        """Let every feature that needs it add its Home.Enter fields, and the lives while they are enabled."""
        active = [feature for feature in self.context.features if type(feature).fill_home is not Feature.fill_home]
        if main_lives is not None:
            active.append(main_lives)
        if not active:
            return raw
        home = self.context.schema.response_type("/api.Home/Enter").FromString(raw)
        # Parsing the whole account takes long with the pure-Python protobuf of the phone apps.
        snapshot = self.context.read() if any(feature.home_snapshot for feature in active) else None
        for feature in active:
            feature.fill_home(home, snapshot)
        return home.SerializeToString()

    def observe(self, path: str) -> None:
        """Report an answered RPC. Its reply is saved, so a failure is only logged."""
        for feature in self.context.features:
            if path in feature.observes:
                try:
                    feature.observe(path)
                except (RpcFailure, sqlite3.Error) as failure:
                    LOG.warning("Feature bookkeeping after %s failed: %s", path, failure)
