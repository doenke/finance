import json
from datetime import UTC, date, datetime
from decimal import Decimal as D

import httpx
import pytest

from finanzen.api.prices import is_stale
from finanzen.services import prices as prices_pkg
from finanzen.services.fx import parse_ecb
from finanzen.services.prices.base import PricePoint, PriceSourceError, SearchResult
from finanzen.services.prices.yahoo import YahooSource, parse_chart

from .conftest import login

ORIGIN = {"Origin": "https://finanzen.example.org"}

CHART = {
    "chart": {
        "result": [
            {
                "meta": {"currency": "EUR", "symbol": "EUNL.DE", "exchangeTimezoneName": "Europe/Berlin"},
                # 2026-11-19 08:00 and 2026-11-20 08:00 Berlin time, plus a gap (None)
                "timestamp": [1795590000, 1795676400, 1795762800],
                "indicators": {"quote": [{"close": [101.25, None, 102.5]}]},
            }
        ],
        "error": None,
    }
}


def test_parse_chart_dates_and_gaps():
    points = parse_chart(CHART)
    assert [p.close for p in points] == [D("101.250000"), D("102.500000")]
    assert all(p.currency == "EUR" for p in points)
    assert points[0].date < points[1].date


def test_parse_chart_pence_and_error():
    data = json.loads(json.dumps(CHART))
    data["chart"]["result"][0]["meta"]["currency"] = "GBp"
    points = parse_chart(data)
    assert points[0].currency == "GBP" and points[0].close == D("1.012500")
    with pytest.raises(PriceSourceError):
        parse_chart({"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found"}}})


def test_yahoo_crumb_handshake_and_search_order():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "fc.yahoo.com":
            return httpx.Response(404, headers={"set-cookie": "A3=x; Domain=.yahoo.com; Path=/"})
        if request.url.path == "/v1/test/getcrumb":
            return httpx.Response(200, text="abc123")
        if request.url.path.startswith("/v8/finance/chart"):
            if request.url.params.get("crumb") != "abc123":
                return httpx.Response(429, text="Too Many Requests")
            return httpx.Response(200, json=CHART)
        if request.url.path == "/v1/finance/search":
            return httpx.Response(
                200,
                json={
                    "quotes": [
                        {"symbol": "IWDA.L", "exchange": "LSE", "quoteType": "ETF", "longname": "iShares Core MSCI World"},
                        {"symbol": "EUNL.DE", "exchange": "GER", "quoteType": "ETF", "longname": "iShares Core MSCI World", "exchDisp": "XETRA"},
                        {"symbol": "X=F", "exchange": "CME", "quoteType": "FUTURE"},
                    ]
                },
            )
        return httpx.Response(500)

    source = YahooSource(transport=httpx.MockTransport(handler))
    import finanzen.services.prices.yahoo as y

    y.time.sleep = lambda s: None
    points = source.history("EUNL.DE", date(2026, 11, 1), date(2026, 11, 21))
    assert len(points) == 2
    assert any("getcrumb" in c for c in calls)
    results = source.search("MSCI World")
    assert [r.symbol for r in results] == ["EUNL.DE", "IWDA.L"]


def test_ecb_parse():
    xml = """<?xml version="1.0" encoding="UTF-8"?><gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
    <Cube><Cube time="2026-11-20"><Cube currency="USD" rate="1.099"/><Cube currency="GBP" rate="0.83735"/></Cube>
    <Cube time="2026-11-19"><Cube currency="USD" rate="1.1"/></Cube></Cube></gesmes:Envelope>"""
    rows = parse_ecb(xml)
    assert (date(2026, 11, 20), "USD", D("1.099")) in rows
    assert len(rows) == 3


def test_is_stale():
    assert not is_stale(date(2026, 11, 20), 3, today=date(2026, 11, 23))  # Fri -> Mon = 1 trading day
    assert is_stale(date(2026, 11, 13), 3, today=date(2026, 11, 23))
    assert is_stale(None, 3)


class FakeSource:
    name = "yahoo"
    label = "Fake"

    def __init__(self, currency="EUR"):
        self.currency = currency
        self.requested = []

    def search(self, query):
        return [SearchResult("EUNL.DE", "iShares", "XETRA", "ETF")]

    def history(self, symbol, start, end):
        self.requested.append((symbol, start, end))
        return [PricePoint(date(2026, 11, 19), D("100"), self.currency), PricePoint(date(2026, 11, 20), D("110"), self.currency)]


def test_sync_and_fx_conversion(client, monkeypatch):
    fake = FakeSource("USD")
    monkeypatch.setitem(prices_pkg.SOURCES, "yahoo", fake)
    login(client)
    depot = client.post("/api/accounts", json={"name": "Depot", "kind": "depot"}, headers=ORIGIN).json()
    apple = client.post("/api/instruments", json={"kind": "stock", "name": "Apple", "isin": "US0378331005", "price_source": "yahoo", "price_symbol": "AAPL"}, headers=ORIGIN).json()
    client.post(f"/api/accounts/{depot['id']}/trades", json={"date": "2026-11-18", "type": "buy", "instrument_id": apple["id"], "quantity": "10", "amount": "900"}, headers=ORIGIN)
    res = client.post(f"/api/prices/instruments/{apple['id']}", headers=ORIGIN)
    assert res.json() == {"updated": 2}
    from datetime import timedelta

    target = min(date(2026, 11, 8), date.today() - timedelta(days=365 * 5 + 5))  # first trade minus 10 days, at least 5 years
    assert fake.requested[0][1] == target
    # the source had no older prices: the next sync tries the old history once more, then only new days
    client.post(f"/api/prices/instruments/{apple['id']}", headers=ORIGIN)
    client.post(f"/api/prices/instruments/{apple['id']}", headers=ORIGIN)
    assert fake.requested[1][1] == target and fake.requested[2][1] == date(2026, 11, 15)
    # instrument currency follows the quote currency
    inst = next(i for i in client.get("/api/instruments").json() if i["id"] == apple["id"])
    assert inst["currency"] == "USD"
    # Without an FX rate the cost is used and the position counts as unpriced
    acc = client.get(f"/api/accounts/{depot['id']}").json()
    assert acc["missing_prices"] == 1
    # Add an ECB rate: 1 EUR = 1.10 USD
    from finanzen.models import FxRate

    with client.app.state.sessionmaker() as db:
        db.add(FxRate(currency="USD", date=date(2026, 11, 20), rate=D("1.10")))
        db.commit()
    acc = client.get(f"/api/accounts/{depot['id']}").json()
    assert acc["missing_prices"] == 0
    assert D(acc["value"]) == D("1000.00")  # 10 x 110 USD / 1.10
    pos = client.get(f"/api/accounts/{depot['id']}/positions").json()[0]
    assert D(pos["price"]) == 110 and D(pos["value"]) == D("1000.00")
    assert client.get("/api/prices/search", params={"q": "msci", "source": "yahoo"}).json()[0]["symbol"] == "EUNL.DE"
    status = client.get("/api/prices/status").json()
    assert status["schedule"]


ONVISTA_SEARCH = {"facets": [{"results": [{"entityType": "FUND", "entityValue": "16353294", "name": "Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C", "isin": "LU0290358497", "displayType": "ETF"}]}]}
ONVISTA_SNAPSHOT = {
    "quote": {"market": {"idNotation": 1}, "isoCurrency": "EUR"},
    "quoteList": {"list": [
        {"market": {"codeExchange": "SWX", "idNotation": 9}, "isoCurrency": "CHF"},
        {"market": {"codeExchange": "GAT", "idNotation": 7}, "isoCurrency": "EUR"},
        {"market": {"codeExchange": "GER", "idNotation": 18271340}, "isoCurrency": "EUR"},
    ]},
}
ONVISTA_EOD = {"isoCurrency": "EUR", "datetimeLast": [1795176000, 1795435200], "last": [150.874, 150.9]}


def onvista_transport():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path.endswith("/search/facet"):
            return httpx.Response(200, json=ONVISTA_SEARCH)
        if request.url.path.endswith("/snapshot"):
            return httpx.Response(200, json=ONVISTA_SNAPSHOT)
        if request.url.path.endswith("/eod_history"):
            assert request.url.params["idNotation"] == "18271340"  # Xetra preferred
            return httpx.Response(200, json=ONVISTA_EOD)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler), calls


def test_onvista_adapter():
    from finanzen.services.prices import onvista

    onvista.MIN_INTERVAL = 0
    transport, calls = onvista_transport()
    src = onvista.OnvistaSource(transport=transport)
    assert src.find_by_isin("LU0290358497") == "FUND:16353294"
    points = src.history("FUND:16353294", date(2026, 11, 1), date(2026, 11, 30))
    assert [p.close for p in points] == [D("150.874000"), D("150.900000")]
    assert points[0].currency == "EUR"
    assert onvista.parse_symbol("FUND:1@2") == ("FUND", "1", 2)
    with pytest.raises(PriceSourceError):
        onvista.parse_symbol("EUNL.DE")


def test_auto_order_and_fixed_source(client, monkeypatch):
    """Automatic: the order from the settings, the first source with prices wins. Fixed: only that source."""
    from finanzen.services import sync
    from finanzen.services.prices import onvista

    onvista.MIN_INTERVAL = 0
    transport, _ = onvista_transport()
    monkeypatch.setitem(prices_pkg.SOURCES, "onvista", onvista.OnvistaSource(transport=transport))
    monkeypatch.setattr(sync, "_paused", {})

    class Blocked:
        name = "yahoo"
        label = "Yahoo"
        asked = 0

        def history(self, *a):
            Blocked.asked += 1
            raise PriceSourceError("Yahoo antwortet nicht wie erwartet (500).")

        def search(self, q):
            raise PriceSourceError("zu viele Anfragen")

    monkeypatch.setitem(prices_pkg.SOURCES, "yahoo", Blocked())
    login(client)
    assert client.put("/api/prices/chain", json={"order": ["yahoo", "onvista"]}, headers=ORIGIN).status_code == 200
    xeon = client.post("/api/instruments", json={"kind": "etf", "name": "XEON", "isin": "LU0290358497", "price_source": "auto", "details": {"yahoo_symbol": "XEON.DE"}}, headers=ORIGIN).json()
    assert client.post(f"/api/prices/instruments/{xeon['id']}", headers=ORIGIN).json() == {"updated": 2}
    inst = next(i for i in client.get("/api/instruments").json() if i["id"] == xeon["id"])
    assert inst["details"]["onvista_symbol"] == "FUND:16353294" and D(inst["last_price"]) == D("150.9")
    fetches = client.get(f"/api/prices/instruments/{xeon['id']}/fetches").json()["fetches"]
    assert fetches["yahoo"]["status"] == "error" and fetches["onvista"]["status"] == "ok"
    assert client.get(f"/api/instruments/{xeon['id']}/prices").json()[0]["source"] == "onvista"
    # fixed to Yahoo: onvista is not asked, the error says why
    fixed = client.post("/api/instruments", json={"kind": "etf", "name": "XEON fest", "isin": "LU0290358498", "price_source": "yahoo", "price_symbol": "XEON.DE"}, headers=ORIGIN).json()
    res = client.post(f"/api/prices/instruments/{fixed['id']}", headers=ORIGIN)
    assert res.status_code == 502 and "500" in res.json()["detail"]
    assert set(client.get(f"/api/prices/instruments/{fixed['id']}/fetches").json()["fetches"]) == {"yahoo"}
    assert client.post("/api/instruments", json={"kind": "etf", "name": "X", "price_source": "irgendwas"}, headers=ORIGIN).status_code == 422
    assert client.get("/api/prices/search", params={"q": "LU0290358497"}).json()[0]["symbol"] == "FUND:16353294"


def test_onvista_symbol_looked_up_by_isin(client, monkeypatch):
    """Created by hand with name and ISIN only: the first sync finds the onvista symbol itself."""
    fake = FakeSource()
    fake.name = "onvista"
    fake.find_by_isin = lambda isin: "FUND:85665479" if isin == "IE00BTJRMP35" else None
    monkeypatch.setitem(prices_pkg.SOURCES, "onvista", fake)
    login(client)
    etf = client.post("/api/instruments", json={"kind": "etf", "name": "XTR.(IE)-MSCI EMERGING MARKETS", "isin": "IE00BTJRMP35", "price_source": "onvista", "price_symbol": ""}, headers=ORIGIN).json()
    assert client.post(f"/api/prices/instruments/{etf['id']}", headers=ORIGIN).json() == {"updated": 2}
    assert fake.requested[0][0] == "FUND:85665479"
    inst = next(i for i in client.get("/api/instruments").json() if i["id"] == etf["id"])
    assert inst["details"]["onvista_symbol"] == "FUND:85665479"  # remembered for the next run
    # unknown ISIN: a clear message instead of silently nothing
    other = client.post("/api/instruments", json={"kind": "etf", "name": "Unbekannt", "isin": "XX0000000000", "price_source": "onvista", "price_symbol": ""}, headers=ORIGIN).json()
    res = client.post(f"/api/prices/instruments/{other['id']}", headers=ORIGIN)
    assert res.status_code == 502 and "onvista kennt dieses Wertpapier nicht" in res.json()["detail"]
    # the nightly sync includes instruments with only an ISIN
    from finanzen.services.sync import sync_all

    with client.app.state.sessionmaker() as db:
        status = sync_all(db)
    assert status["total"] == 2 and [e["instrument"] for e in status["errors"] if e["instrument"] != "EZB-Wechselkurse"] == ["Unbekannt"]


def test_onvista_throttled_history_uses_quote(client, monkeypatch):
    """eod_history answers 429: the latest prices come from the snapshot, and the source is paused after a full refusal."""
    from finanzen.services import sync
    from finanzen.services.prices import RateLimited, onvista

    onvista.MIN_INTERVAL = 0
    snapshot = {
        **ONVISTA_SNAPSHOT,
        "quoteList": {"list": [{"market": {"codeExchange": "GER", "idNotation": 18271340}, "isoCurrency": "EUR", "last": 151.2, "datetimeLast": "2026-12-04T16:35:00.000+00:00", "previousLast": 150.9, "datetimePreviousLast": "2026-12-03T16:35:00.000+00:00"}]},
    }
    calls = []
    refuse_all = False

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/eod_history") or refuse_all:
            return httpx.Response(429, json={"errorMessage": "Too many requests", "statusCode": 429})
        return httpx.Response(200, json=snapshot)

    src = onvista.OnvistaSource(transport=httpx.MockTransport(handler))
    points = src.history("FUND:16353294", date(2026, 11, 1), date(2026, 12, 5))
    assert [(p.date, p.close) for p in points] == [(date(2026, 12, 3), D("150.900000")), (date(2026, 12, 4), D("151.200000"))]
    assert calls.count("/api/v1/instruments/FUND/16353294/snapshot") == 1  # the venue is remembered
    src.history("FUND:16353294", date(2026, 11, 1), date(2026, 12, 5))
    assert calls.count("/api/v1/instruments/FUND/16353294/snapshot") == 2  # only for the quote

    refuse_all = True
    monkeypatch.setitem(prices_pkg.SOURCES, "onvista", src)
    monkeypatch.setattr(sync, "_paused", {})
    before = len(calls)
    with pytest.raises(RateLimited):
        sync._history("onvista", "FUND:16353294", date(2026, 11, 1))
    asked = len(calls) - before
    with pytest.raises(RateLimited, match="Pause"):
        sync._history("onvista", "FUND:16353294", date(2026, 11, 1))
    assert len(calls) - before == asked  # paused: no further request


EODHD_SEARCH = [
    {"Code": "DEKAG", "Exchange": "F", "Name": "Deka-ESG Gesundheit TF", "Type": "FUND", "Currency": "EUR", "ISIN": "DE0009771980", "isPrimary": False},
    {"Code": "DE0009771980", "Exchange": "EUFUND", "Name": "Deka-ESG Gesundheit TF", "Type": "FUND", "Currency": "EUR", "ISIN": "DE0009771980", "isPrimary": True},
    {"Code": "XDEX", "Exchange": "XETRA", "Name": "Anderes Papier", "Type": "ETF", "Currency": "EUR", "ISIN": "IE0000000000"},
]


def eodhd_transport(calls, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.url.params["api_token"] == "geheim"
        if status != 200:
            return httpx.Response(status, text="API Rate Limit Exceeded")
        if request.url.path.startswith("/api/search/"):
            return httpx.Response(200, json=EODHD_SEARCH)
        if request.url.path == "/api/user":
            return httpx.Response(200, json={"apiRequests": 7, "apiRequestsDate": datetime.now(UTC).date().isoformat(), "dailyRateLimit": 20, "extraLimit": 100, "subscriptionType": "free"})
        if request.url.path.startswith("/api/eod/"):
            return httpx.Response(200, json=[{"date": "2026-12-03", "close": 101.5}, {"date": "2026-12-04", "close": 102.25}])
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_eodhd_adapter():
    from finanzen.services.prices import RateLimited
    from finanzen.services.prices.eodhd import EodhdSource, split_symbol

    calls = []
    src = EodhdSource(transport=eodhd_transport(calls))
    with pytest.raises(PriceSourceError, match="Schlüssel"):
        src.history("VWCE.XETRA", date(2026, 12, 1), date(2026, 12, 5))
    assert not calls and not src.configured
    src.configure(" geheim ")
    # Frankfurt before the fund listing (German venue first), only results with the same ISIN
    assert src.find_by_isin("DE0009771980") == "DEKAG.F@EUR"
    points = src.history("DEKAG.F@EUR", date(2026, 12, 1), date(2026, 12, 5))
    assert [(p.date, p.close, p.currency) for p in points] == [(date(2026, 12, 3), D("101.500000"), "EUR"), (date(2026, 12, 4), D("102.250000"), "EUR")]
    assert split_symbol("BTC-EUR.CC") == ("BTC-EUR.CC", "EUR") and split_symbol("TSLA.US") == ("TSLA.US", "USD")
    # quota: cached for a minute, every other call invalidates it
    calls.clear()
    assert src.usage() == {"daily_limit": 20, "used": 7, "remaining": 13, "extra": 100, "plan": "free"}
    src.usage()
    assert calls == ["/api/user"]
    src.history("DEKAG.F@EUR", date(2026, 12, 1), date(2026, 12, 5))
    src.usage()
    assert calls == ["/api/user", "/api/eod/DEKAG.F", "/api/user"]
    limited = EodhdSource(transport=eodhd_transport([], status=402))
    limited.configure("geheim")
    with pytest.raises(RateLimited, match="aufgebraucht"):
        limited.history("VWCE.XETRA", date(2026, 12, 1), date(2026, 12, 5))


def test_eodhd_fallback_in_sync(client, monkeypatch):
    """onvista refuses the history: EODHD fills in (the ISIN search is remembered), the quote is not needed."""
    from finanzen.models import Instrument, Price
    from finanzen.services import sync
    from finanzen.services.prices import RateLimited
    from finanzen.services.prices.eodhd import EodhdSource

    class Throttled(FakeSource):
        name = "onvista"

        def history(self, symbol, start, end, quote_fallback=True):
            raise RateLimited("onvista verweigert gerade den Zugriff (zu viele Anfragen).")

        def latest(self, symbol, start, end):
            raise AssertionError("EODHD comes before the quote")

    calls = []
    eodhd = EodhdSource(transport=eodhd_transport(calls))
    eodhd.configure("geheim")
    monkeypatch.setitem(prices_pkg.SOURCES, "onvista", Throttled())
    monkeypatch.setitem(prices_pkg.SOURCES, "eodhd", eodhd)
    monkeypatch.setattr(sync, "_paused", {})
    monkeypatch.setattr(sync, "sync_fx", lambda db: None)
    login(client)
    assert "eodhd" in [s["key"] for s in client.get("/api/prices/sources").json()]  # selectable once a key is set
    assert client.get("/api/prices/limits").json()["eodhd"]["remaining"] == 13
    assert client.get("/api/prices/status").json()["eodhd"] is True
    with client.app.state.sessionmaker() as db:
        inst = Instrument(kind="fund", name="Deka-ESG Gesundheit TF", isin="DE0009771980", price_source="auto", details={"onvista_symbol": "FUND:123"}, currency="EUR")
        db.add(inst)
        db.commit()
        status = sync.sync_all(db)
        assert status["updated"] == 1 and not status["errors"] and not status["throttled"]
        db.refresh(inst)
        assert inst.details["eodhd_symbol"] == "DEKAG.F@EUR"
        assert {p.source for p in db.query(Price).filter_by(instrument_id=inst.id)} == {"eodhd"}
        sync.sync_all(db)
    assert sum(c.startswith("/api/search/") for c in calls) == 1  # looked up once
    assert sum(c.startswith("/api/eod/") for c in calls) == 2
    # transparency: every step's last attempt, and where the latest price came from
    ov = client.get("/api/prices/overview").json()
    (row,) = ov["instruments"]
    assert row["last_source"] == "eodhd" and row["last_date"] == "2026-12-04"
    assert row["fetches"]["onvista"]["status"] == "paused" and "Pause" in row["fetches"]["onvista"]["message"]
    assert row["fetches"]["eodhd"]["status"] == "ok" and row["fetches"]["eodhd"]["symbol"] == "DEKAG.F@EUR"
    assert "onvista_quote" not in row["fetches"]  # not needed
    assert "onvista" in client.get("/api/prices/status").json()["paused"]
    # priorities: only EODHD -> onvista is not even asked
    res = client.put("/api/prices/chain", json={"order": ["eodhd", "nonsense", "eodhd"]}, headers=ORIGIN)
    assert res.json()["order"] == ["eodhd"] and [s["enabled"] for s in res.json()["steps"]][:2] == [True, False]
    assert client.put("/api/prices/chain", json={"order": []}, headers=ORIGIN).status_code == 422
    sync._paused.clear()
    assert client.post(f"/api/prices/instruments/{row['id']}", headers=ORIGIN).status_code == 200
    fetches = client.get(f"/api/prices/instruments/{row['id']}/fetches").json()["fetches"]
    assert fetches["onvista"]["status"] == "paused"  # unchanged from before, not asked again
    assert any(e["action"] == "Reihenfolge der Kursquellen geändert" for e in client.get("/api/audit").json()["items"])


def test_retry_only_failed(client, monkeypatch):
    from finanzen.services import sync

    seen = []
    monkeypatch.setattr(sync, "sync_fx", lambda db: None)
    monkeypatch.setattr(sync, "sync_instrument", lambda db, inst, full=False: seen.append(inst.name) or 1)
    login(client)
    with client.app.state.sessionmaker() as db:
        from finanzen.models import Instrument

        a = Instrument(kind="etf", name="A", isin="IE00B4L5Y983", price_source="onvista", price_symbol="FUND:1")
        b = Instrument(kind="etf", name="B", isin="IE00B4L5Y984", price_source="onvista", price_symbol="FUND:2")
        db.add_all([a, b])
        db.commit()
        assert sync.sync_all(db, only={b.id})["total"] == 1
    assert seen == ["B"]
