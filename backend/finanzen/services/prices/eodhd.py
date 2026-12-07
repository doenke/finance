"""EODHD (eodhd.com, API key in EODHD_API_TOKEN). Its place in the chain is set by the user.

Symbols have the form "CODE.EXCHANGE@CURRENCY" (e.g. "VWCE.XETRA@EUR", "DE0009771980.EUFUND@EUR",
"BTC-EUR.CC@EUR"): the end-of-day endpoint does not tell the currency, the search does.
The free plan has 20 calls per day: a search (once per instrument, remembered) and each price request cost one.
"""

import logging
import threading
import time
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import httpx

from .base import PricePoint, PriceSourceError, RateLimited, SearchResult

log = logging.getLogger("finanzen.prices.eodhd")

BASE = "https://eodhd.com/api"
# German venues first, then other EUR exchanges
EXCHANGE_ORDER = ["XETRA", "F", "STU", "MU", "BE", "DU", "HM", "AS", "PA", "MI", "BR", "VI", "LSE", "SW", "US"]
CURRENCY_BY_EXCHANGE = {"XETRA": "EUR", "F": "EUR", "STU": "EUR", "MU": "EUR", "BE": "EUR", "DU": "EUR", "HM": "EUR", "AS": "EUR", "PA": "EUR", "MI": "EUR", "BR": "EUR", "VI": "EUR", "US": "USD", "SW": "CHF"}


def split_symbol(symbol: str) -> tuple[str, str]:
    ticker, _, currency = symbol.partition("@")
    if "." not in ticker:
        raise PriceSourceError(f"„{symbol}“ ist kein EODHD-Symbol (Form CODE.BÖRSE, z. B. VWCE.XETRA).")
    exchange = ticker.rsplit(".", 1)[1].upper()
    if not currency:
        if exchange == "CC" and "-" in ticker:
            currency = ticker.rsplit(".", 1)[0].split("-")[-1]
        else:
            currency = CURRENCY_BY_EXCHANGE.get(exchange, "EUR")
    return ticker, currency.upper()


class EodhdSource:
    name = "eodhd"
    label = "EODHD"

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()
        self.token = ""
        self._usage: tuple[float, dict] | None = None

    def configure(self, token: str) -> None:
        self.token = (token or "").strip()
        self._usage = None

    def usage(self, max_age: float = 60.0) -> dict:
        """Calls left today and extra calls (the user endpoint costs no API call).

        EODHD resets the daily counter at midnight GMT, but only with the first request after it:
        a counter from an earlier day therefore means nothing has been used today.
        """
        now = time.monotonic()
        if self._usage and now - self._usage[0] < max_age:
            return self._usage[1]
        data = self._get("/user")
        if not isinstance(data, dict):
            raise PriceSourceError("EODHD antwortet nicht wie erwartet.")

        def num(key: str) -> int | None:
            try:
                return int(float(data.get(key)))
            except (TypeError, ValueError):
                return None

        limit, used, extra = num("dailyRateLimit"), num("apiRequests") or 0, num("extraLimit") or 0
        counted_on = str(data.get("apiRequestsDate") or "")[:10]
        if counted_on != datetime.now(UTC).date().isoformat():
            used = 0
        out = {
            "daily_limit": limit,
            "used": used,
            "remaining": max(0, limit - used) if limit is not None else None,
            "extra": extra,
            "plan": data.get("subscriptionType") or "",
        }
        self._usage = (now, out)
        return out

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def _get(self, path: str, params: dict | None = None):
        if not self.token:
            raise PriceSourceError("Für EODHD ist kein Schlüssel eingerichtet (EODHD_API_TOKEN).")
        with self._lock:
            if self._client is None:
                self._client = httpx.Client(headers={"Accept": "application/json"}, timeout=20.0, transport=self._transport)
            self._usage = None  # every call changes the counter
            try:
                res = self._client.get(f"{BASE}{path}", params={**(params or {}), "api_token": self.token, "fmt": "json"})
            except httpx.HTTPError as exc:
                raise PriceSourceError("EODHD ist nicht erreichbar.") from exc
        if res.status_code == 402:
            raise RateLimited("EODHD: Die Abrufe für heute sind aufgebraucht.")
        if res.status_code == 429:
            raise RateLimited("EODHD verweigert gerade den Zugriff (zu viele Anfragen).")
        if res.status_code in (401, 403):
            raise PriceSourceError("EODHD lehnt den Schlüssel ab oder der Tarif umfasst diese Daten nicht.")
        if res.status_code == 404:
            raise PriceSourceError("EODHD kennt dieses Wertpapier nicht.")
        if res.status_code != 200:
            raise PriceSourceError(f"EODHD antwortet nicht wie erwartet ({res.status_code}).")
        try:
            return res.json()
        except ValueError as exc:
            raise PriceSourceError("EODHD antwortet nicht wie erwartet.") from exc

    def _results(self, query: str) -> list[dict]:
        data = self._get(f"/search/{quote(query.strip(), safe='')}", {"limit": 30})
        return [r for r in data if isinstance(r, dict) and r.get("Code") and r.get("Exchange")] if isinstance(data, list) else []

    def search(self, query: str) -> list[SearchResult]:
        return [
            SearchResult(symbol=f"{r['Code']}.{r['Exchange']}@{(r.get('Currency') or 'EUR').upper()}", name=r.get("Name") or r["Code"], exchange=r.get("ISIN") or r["Exchange"], type=r.get("Type") or "")
            for r in sorted(self._results(query), key=_rank)
        ]

    def find_by_isin(self, isin: str) -> str | None:
        results = [r for r in self._results(isin) if (r.get("ISIN") or "").upper() == isin.upper()]
        if not results:
            return None
        best = sorted(results, key=_rank)[0]
        return f"{best['Code']}.{best['Exchange']}@{(best.get('Currency') or 'EUR').upper()}"

    def history(self, symbol: str, start: date, end: date) -> list[PricePoint]:
        ticker, currency = split_symbol(symbol)
        data = self._get(f"/eod/{quote(ticker, safe='.-')}", {"from": start.isoformat(), "to": end.isoformat(), "period": "d"})
        factor = Decimal("1")
        if currency == "GBX":
            currency, factor = "GBP", Decimal("0.01")  # London quotes in pence
        out: dict[date, PricePoint] = {}
        for row in data if isinstance(data, list) else []:
            try:
                day = date.fromisoformat(str(row.get("date"))[:10])
                close = row.get("close")
                if close is None:
                    continue
                value = (Decimal(str(close)) * factor).quantize(Decimal("0.000001"))
            except (ValueError, InvalidOperation):
                continue
            if start <= day <= end and value > 0:
                out[day] = PricePoint(day, value, currency)
        return [out[d] for d in sorted(out)]


def _rank(r: dict) -> tuple:
    exchange = (r.get("Exchange") or "").upper()
    return (
        0 if (r.get("Currency") or "").upper() == "EUR" else 1,
        EXCHANGE_ORDER.index(exchange) if exchange in EXCHANGE_ORDER else len(EXCHANGE_ORDER),
        0 if r.get("isPrimary") else 1,
    )
