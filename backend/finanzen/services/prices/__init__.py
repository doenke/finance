"""Price sources. Each source is an adapter; more can be registered later (see SOURCES)."""

from .base import PricePoint, PriceSource, PriceSourceError, RateLimited, SearchResult
from .eodhd import EodhdSource
from .onvista import OnvistaSource
from .yahoo import YahooSource

SOURCES: dict[str, PriceSource] = {"onvista": OnvistaSource(), "yahoo": YahooSource(), "eodhd": EodhdSource()}

__all__ = ["SOURCES", "PricePoint", "PriceSource", "PriceSourceError", "RateLimited", "SearchResult"]
