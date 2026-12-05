"""onvista (unofficial JSON API, no key). Knows stocks, ETFs, funds, bonds, crypto and precious metals by ISIN.

Symbols have the form "TYPE:ID" (e.g. "FUND:16353294", "CRYPTO:BTCEUR") or "TYPE:ID@NOTATION" to pin a
trading venue. Without a notation the best EUR venue is picked (Xetra, Tradegate, Frankfurt, ...).
"""

import logging
import threading
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import httpx

from .base import PricePoint, PriceSourceError, RateLimited, SearchResult

log = logging.getLogger("finanzen.prices.onvista")

BASE = "https://api.onvista.de/api/v1"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
VENUES = ["GER", "GAT", "FRA", "TRO", "STU", "LSX", "@DE", "MUN", "BER", "DUS", "HAM", "QUO"]
BERLIN = ZoneInfo("Europe/Berlin")
INSTRUMENT_TYPES = {"STOCK", "FUND", "BOND", "CRYPTO", "PRECIOUS_METAL", "INDEX", "CURRENCY", "DERIVATIVE", "CERTIFICATE"}
MIN_INTERVAL = 1.0  # be polite: at most one request per second


def parse_symbol(symbol: str) -> tuple[str, str, int | None]:
    try:
        kind, rest = symbol.split(":", 1)
        ident, _, notation = rest.partition("@")
        return kind.upper(), ident, int(notation) if notation else None
    except ValueError as exc:
        raise PriceSourceError(f"„{symbol}“ ist kein onvista-Symbol (Form TYP:ID, z. B. FUND:16353294).") from exc


def pick_notation(snapshot: dict) -> tuple[int, str] | None:
    """Best venue: EUR quotes first, then by venue preference; falls back to the main quote."""
    quotes = (snapshot.get("quoteList") or {}).get("list") or []
    candidates = []
    for q in quotes:
        market = q.get("market") or {}
        notation = market.get("idNotation") or q.get("idNotation")
        if not notation:
            continue
        code = market.get("codeExchange") or ""
        currency = q.get("isoCurrency") or ""
        rank = (0 if currency == "EUR" else 1, VENUES.index(code) if code in VENUES else len(VENUES))
        candidates.append((rank, int(notation), currency))
    if candidates:
        candidates.sort()
        return candidates[0][1], candidates[0][2]
    main = snapshot.get("quote") or {}
    notation = main.get("idNotation") or (main.get("market") or {}).get("idNotation")
    return (int(notation), main.get("isoCurrency") or "EUR") if notation else None


def parse_history(data: dict) -> list[PricePoint]:
    currency = (data.get("isoCurrency") or "EUR").upper()
    factor = Decimal("1")
    if currency in ("GBX",):
        currency, factor = "GBP", Decimal("0.01")
    out: dict[date, PricePoint] = {}
    for ts, close in zip(data.get("datetimeLast") or [], data.get("last") or [], strict=False):
        if close is None:
            continue
        try:
            value = (Decimal(str(close)) * factor).quantize(Decimal("0.000001"))
        except InvalidOperation:
            continue
        day = datetime.fromtimestamp(ts, BERLIN).date()
        out[day] = PricePoint(day, value, currency)
    return [out[d] for d in sorted(out)]


class OnvistaSource:
    name = "onvista"
    label = "onvista"

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()
        self._last = 0.0
        self._notations: dict[str, int] = {}  # symbol -> picked venue, so the snapshot is asked once per run

    def _get(self, path: str, params: dict | None = None) -> dict:
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=20.0, transport=self._transport)
            wait = self._last + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                res = self._client.get(f"{BASE}{path}", params=params)
            except httpx.HTTPError as exc:
                raise PriceSourceError("onvista ist nicht erreichbar.") from exc
            finally:
                self._last = time.monotonic()
        if res.status_code == 429:
            raise RateLimited("onvista verweigert gerade den Zugriff (zu viele Anfragen).")
        try:
            data = res.json()
        except ValueError as exc:
            raise PriceSourceError(f"onvista antwortet nicht wie erwartet ({res.status_code}).") from exc
        if res.status_code != 200:
            if data.get("errorCode") == 4007:
                return {}
            raise PriceSourceError(f"onvista meldet: {data.get('displayErrorMessage') or res.status_code}")
        return data

    def search(self, query: str) -> list[SearchResult]:
        data = self._get("/instruments/search/facet", {"searchValue": query})
        results = []
        for facet in data.get("facets") or []:
            for r in facet.get("results") or []:
                if r.get("entityType") not in INSTRUMENT_TYPES:
                    continue
                results.append(
                    SearchResult(
                        symbol=f"{r['entityType']}:{r['entityValue']}",
                        name=r.get("name") or "",
                        exchange=r.get("isin") or r.get("wkn") or "",
                        type=r.get("displayType") or r.get("entitySubType") or r.get("entityType") or "",
                    )
                )
        return results

    def find_by_isin(self, isin: str) -> str | None:
        for r in self.search(isin):
            if r.exchange == isin:
                return r.symbol
        return None

    def _notation(self, kind: str, ident: str, symbol: str, notation: int | None) -> tuple[int, dict | None]:
        if notation is None:
            notation = self._notations.get(symbol)
        if notation is not None:
            return notation, None
        snapshot = self._get(f"/instruments/{kind}/{ident}/snapshot")
        picked = pick_notation(snapshot)
        if picked is None:
            raise PriceSourceError("onvista hat für dieses Wertpapier keinen Handelsplatz.")
        self._notations[symbol] = picked[0]
        return picked[0], snapshot

    def latest(self, symbol: str, start: date, end: date) -> list[PricePoint]:
        """Latest and previous price from the snapshot (works while the history is throttled)."""
        kind, ident, notation = parse_symbol(symbol)
        notation, snapshot = self._notation(kind, ident, symbol, notation)
        if snapshot is None:
            snapshot = self._get(f"/instruments/{kind}/{ident}/snapshot")
        return [p for p in quote_points(snapshot, notation) if start <= p.date <= end]

    def history(self, symbol: str, start: date, end: date, quote_fallback: bool = True) -> list[PricePoint]:
        kind, ident, notation = parse_symbol(symbol)
        notation, snapshot = self._notation(kind, ident, symbol, notation)
        try:
            data = self._get(
                f"/instruments/{kind}/{ident}/eod_history",
                {"idNotation": notation, "range": "MAX", "startDate": start.isoformat()},
            )
        except RateLimited:
            if not quote_fallback:
                raise
            # The history is throttled more strictly than the quote: keep at least the latest prices.
            if snapshot is None:
                snapshot = self._get(f"/instruments/{kind}/{ident}/snapshot")
            points = [p for p in quote_points(snapshot, notation) if start <= p.date <= end]
            if not points:
                raise
            log.info("onvista history throttled, used the current quote for %s", symbol)
            return points
        return [p for p in parse_history(data) if start <= p.date <= end]


def _day(value: str | None) -> date | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(BERLIN).date() if value else None
    except ValueError:
        return None


def quote_points(snapshot: dict, notation: int) -> list[PricePoint]:
    """Latest and previous price of a venue from the snapshot (fallback while the history is throttled)."""
    quotes = [q for q in (snapshot.get("quoteList") or {}).get("list") or [] if (q.get("market") or {}).get("idNotation") == notation]
    quote = quotes[0] if quotes else snapshot.get("quote") or {}
    currency = (quote.get("isoCurrency") or "EUR").upper()
    factor = Decimal("1")
    if currency == "GBX":
        currency, factor = "GBP", Decimal("0.01")
    out: dict[date, PricePoint] = {}
    for value_key, time_key in (("previousLast", "datetimePreviousLast"), ("last", "datetimeLast")):
        day, value = _day(quote.get(time_key)), quote.get(value_key)
        if day is None or value is None:
            continue
        try:
            out[day] = PricePoint(day, (Decimal(str(value)) * factor).quantize(Decimal("0.000001")), currency)
        except InvalidOperation:
            continue
    return [out[d] for d in sorted(out)]
