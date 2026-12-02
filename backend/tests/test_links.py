import httpx

from finanzen.models import Instrument
from finanzen.services.links import detail_url


def _transport(known: dict[str, str]):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        title = known.get(request.url.path, "Deutsche Börse: Aktien, Kurse, Charts und Nachrichten")
        return httpx.Response(200, text=f"<html><head><title>{title}</title></head></html>")

    return httpx.MockTransport(handler), calls


def test_detail_url_tries_types_and_remembers():
    inst = Instrument(kind="stock", name="EM ETF", isin="IE00BTJRMP35", currency="EUR", price_source="onvista", details={})
    transport, calls = _transport({"/etf/IE00BTJRMP35": "Xtrackers MSCI Emerging Markets UCITS ETF 1C ETF | A12GVR | IE00BTJRMP35 | Kurs"})
    # created as "stock" by the bank sync: the share page does not exist, the ETF page does
    assert detail_url(inst, transport) == "https://live.deutsche-boerse.com/etf/IE00BTJRMP35"
    assert calls == ["/aktie/IE00BTJRMP35", "/etf/IE00BTJRMP35"]
    assert inst.details["detail_url"].endswith("/etf/IE00BTJRMP35")
    calls.clear()
    assert detail_url(inst, transport).endswith("/etf/IE00BTJRMP35") and calls == []  # remembered


def test_detail_url_fallback_and_without_isin():
    inst = Instrument(kind="etf", name="Unbekannt", isin="XX0000000000", currency="EUR", price_source="onvista", details={})
    transport, _ = _transport({})
    assert detail_url(inst, transport) == "https://www.onvista.de/suche/?searchValue=XX0000000000"
    assert "detail_url" not in inst.details  # not remembered: try again next time
    assert detail_url(Instrument(kind="crypto", name="Bitcoin", isin=None, details={})) is None
