"""Ordered restored features, asked before the older handlers.

The order decides who answers first, who joins a login first, and in which
order ``settle`` runs: the lesson clock pays before missions count the finished
action, gifts look at the conditions of automatic titles after both, and new
conversations are judged last, on everything the action has brought.
"""
from __future__ import annotations

import logging
import sqlite3

# Parts of the features below that nothing imports yet. The iOS app ships only what it can reach.
from . import client_master_patch, live_opponents, periods, photo_store, shop_catalog  # noqa: F401
from .accessories import Accessories
from .birthday import Birthdays
from .card_growth import CardGrowth
from .card_support import CardSupport
from .daily_live import DailyLives
from .diary import Diary
from .feature_context import Feature, FeatureContext
from .fish_heaven import FishHeaven
from .gacha import Gacha
from .gifts import Gifts
from .lessons import LessonClock
from .live_replays import LiveReplays
from .login_bonus import LoginBonuses
from .message_arrivals import MessageArrivals
from .missions import Missions
from .photo_create import PhotoCreation
from .rpc import RpcFailure
from .salary import Salaries
from .shops import CoinMarket, ExchangeBooths, Shops
from .tutorial_gates import TutorialGates
from .venus_rank import VenusRank

LOG = logging.getLogger(__name__)
FEATURES = (
    CardGrowth, CardSupport, Accessories,
    DailyLives, LiveReplays, PhotoCreation,
    TutorialGates, LessonClock, LoginBonuses, Salaries, Missions, Gifts,
    Shops, CoinMarket, ExchangeBooths, Gacha,
    VenusRank, Birthdays, FishHeaven, Diary,
    MessageArrivals,
)


class FeatureRoutes:
    """Dispatch to the features that belong to this account's mode."""

    def __init__(self, schema, state, profile, master_dir, *, media_mode=False, live_engine=None, clock=None,
                 runtime=None):
        self.context = FeatureContext(schema, state, profile, master_dir, media_mode=media_mode,
                                      live_engine=live_engine, clock=clock, runtime=runtime)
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
