from .historical import (
    download_historical,
    download_index_historical,
    download_market_historical,
)
from .intraday import download_intraday_historical, download_all_timeframes
from .indicators import add_daily_indicators, add_all_timeframe_indicators
from .live import run_live, get_live_data, get_live_indicators
from .symbols import symbols

__all__ = [
    "download_historical",
    "download_index_historical",
    "download_market_historical",
    "download_intraday_historical",
    "download_all_timeframes",
    "add_daily_indicators",
    "add_all_timeframe_indicators",
    "run_live",
    "get_live_data",
    "get_live_indicators",
    "symbols",
]

# Optional Shoonya integration (third-party SDK and xlwings are imported lazily).
from .shoonya import (
    connect as connect_shoonya,
    ShoonyaSession,
    ShoonyaWebSocket,
    resolve_instrument as resolve_shoonya_instrument,
    place_market_order as place_shoonya_market_order,
)

__all__ += [
    "connect_shoonya",
    "ShoonyaSession",
    "ShoonyaWebSocket",
    "resolve_shoonya_instrument",
    "place_shoonya_market_order",
]
