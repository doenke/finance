"""Links to external detail pages (prices, charts, key data) of an instrument."""

import logging
import re

import httpx

from ..models import Instrument

log = logging.getLogger(__name__)

BOERSE = "https://live.deutsche-boerse.com"
# The page path depends on the type of security; the ISIN alone is enough after it.
_PATHS = {"stock": "aktie", "etf": "etf", "fund": "fonds", "bond": "anleihe", "certificate": "zertifikat", "metal": "etc"}
_ORDER = ["etf", "aktie", "fonds", "anleihe", "etc", "zertifikat", "etn"]
_TITLE = re.compile(r"<title>([^<]*)</title>", re.IGNORECASE)


def _fallback(isin: str) -> str:
    return f"https://www.onvista.de/suche/?searchValue={isin}"


def _shows(client: httpx.Client, url: str, isin: str) -> bool:
    """The page exists if its title names the ISIN (unknown pages show the generic start title)."""
    try:
        res = client.get(url)
    except httpx.HTTPError:
        return False
    m = _TITLE.search(res.text[:20000]) if res.status_code == 200 else None
    return bool(m and isin in m.group(1))


def detail_url(instrument: Instrument, transport: httpx.BaseTransport | None = None) -> str | None:
    """Deutsche Börse page of the instrument (found once by trying the types, then remembered in details)."""
    isin = (instrument.isin or "").strip().upper()
    if not isin or instrument.kind in ("crypto", "stak"):
        return None
    remembered = (instrument.details or {}).get("detail_url")
    if remembered:
        return remembered
    first = _PATHS.get(instrument.kind)
    paths = ([first] if first else []) + [p for p in _ORDER if p != first]
    found = None
    with httpx.Client(timeout=8, follow_redirects=True, transport=transport, headers={"User-Agent": "Mozilla/5.0 (finanzen)"}) as client:
        for path in paths:
            url = f"{BOERSE}/{path}/{isin}"
            if _shows(client, url, isin):
                found = url
                break
    if found is None:
        log.info("no Deutsche Börse page for %s", isin)
        return _fallback(isin)  # not remembered: maybe the page comes later
    instrument.details = {**(instrument.details or {}), "detail_url": found}
    return found
