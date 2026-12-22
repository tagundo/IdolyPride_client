"""Free shop items, the coin market and the exchange booths (item 2.3). Nothing is answered yet."""
from __future__ import annotations

from .feature_context import Feature


class Shops(Feature):
    """For /api.Shop/List, ListItem and Purchase. Never an item that costs money or paid stones."""


class CoinMarket(Feature):
    """For /api.Market/ListItem, Purchase and Reset."""


class ExchangeBooths(Feature):
    """For /api.Exchange/List and Execute."""
