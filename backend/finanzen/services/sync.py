"""Fetch prices for instruments from their price source, plus ECB rates."""

import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from .. import cache
from ..models import AppState, Instrument, Price, PriceFetch, Trade
from .fx import sync_fx
from .prices import SOURCES, PriceSourceError, RateLimited

log = logging.getLogger("finanzen.sync")
_running = threading.Lock()

# A source that answered "too many requests" gets a break: no further requests until then (per process).
PAUSE_SECONDS = 3600
RETRIES = 2  # automatic retries of a throttled run, each after the break
_paused: dict[str, float] = {}


# Steps of the price chain. "own" is the source chosen at the instrument (onvista or Yahoo); a source already
# asked earlier in the chain is skipped. "onvista_quote" is the latest price from the onvista snapshot.
STEPS = {
    "own": "Quelle des Wertpapiers",
    "onvista": "onvista",
    "yahoo": "Yahoo Finance",
    "eodhd": "EODHD",
    "onvista_quote": "onvista – aktueller Kurs",
}
STEP_HINTS = {
    "own": "die beim Wertpapier eingestellte Quelle (onvista oder Yahoo)",
    "onvista": "Kursverlauf, Wertpapier per ISIN gesucht",
    "yahoo": "nur mit Yahoo-Symbol am Wertpapier",
    "eodhd": "Ersatzquelle, braucht EODHD_API_TOKEN",
    "onvista_quote": "nur der letzte und vorletzte Kurs, wenn sonst nichts klappt",
}
DEFAULT_CHAIN = ["own", "onvista", "yahoo", "eodhd", "onvista_quote"]
CHAIN_KEY = "price_chain"


def get_chain(db: Session) -> list[str]:
    order = get_state(db, CHAIN_KEY).get("order")
    return [s for s in order if s in STEPS] if isinstance(order, list) else list(DEFAULT_CHAIN)


def save_chain(db: Session, order: list[str]) -> list[str]:
    clean = list(dict.fromkeys(s for s in order if s in STEPS))
    if not clean:
        raise ValueError("Mindestens eine Kursquelle muss aktiv sein.")
    set_state(db, CHAIN_KEY, {"order": clean})
    return clean


def paused_until() -> dict[str, str]:
    now, wall = time.monotonic(), datetime.now(UTC)
    return {k: (wall + timedelta(seconds=v - now)).isoformat() for k, v in _paused.items() if v > now}


def _history(step: str, symbol: str, start: date) -> list:
    """Prices from one step of the chain; a step that throttles gets a break (no requests until then)."""
    name = "onvista" if step == "onvista_quote" else step
    until = _paused.get(step, 0.0)
    if until > time.monotonic():
        minutes = max(1, round((until - time.monotonic()) / 60))
        raise Paused(f"{STEPS[step]}: Pause nach „zu vielen Anfragen“, neuer Versuch in etwa {minutes} Minuten.")
    source = SOURCES[name]
    try:
        if step == "onvista_quote":
            if not hasattr(source, "latest"):
                raise PriceSourceError(f"{source.label} liefert keinen Einzelkurs.")
            return source.latest(symbol, start, date.today())
        if hasattr(source, "latest"):  # onvista: the quote is a step of its own
            return source.history(symbol, start, date.today(), quote_fallback=False)
        return source.history(symbol, start, date.today())
    except RateLimited:
        _paused[step] = time.monotonic() + PAUSE_SECONDS
        log.warning("%s throttles requests, pausing it for %d minutes", step, PAUSE_SECONDS // 60)
        raise


class Paused(RateLimited):
    """The step is in its break; nothing was asked."""


def set_state(db: Session, key: str, value: dict) -> None:
    row = db.get(AppState, key)
    if row is None:
        db.add(AppState(key=key, value=value))
    else:
        row.value = value
    db.commit()


def get_state(db: Session, key: str) -> dict:
    row = db.get(AppState, key)
    return row.value if row else {}


def onvista_symbol_for(instrument: Instrument) -> str | None:
    """onvista symbol for an instrument: remembered, from a Yahoo crypto symbol (BTC-EUR), or found by ISIN."""
    remembered = (instrument.details or {}).get("onvista_symbol")
    if remembered:
        return remembered
    if instrument.price_source == "onvista" and instrument.price_symbol:
        return instrument.price_symbol
    if instrument.price_symbol and instrument.kind == "crypto" and instrument.price_symbol.upper().endswith("-EUR"):
        return "CRYPTO:" + instrument.price_symbol.upper().replace("-", "")
    if instrument.isin:
        return SOURCES["onvista"].find_by_isin(instrument.isin)
    return None


EODHD_RECHECK_DAYS = 30  # an ISIN EODHD did not know is looked up again after this many days


def eodhd_symbol_for(db: Session, instrument: Instrument) -> str | None:
    """EODHD symbol: remembered, from a crypto symbol, or found by ISIN (one search, remembered right away)."""
    details = dict(instrument.details or {})
    if details.get("eodhd_symbol"):
        return details["eodhd_symbol"]
    if instrument.price_source == "eodhd" and instrument.price_symbol:
        return instrument.price_symbol
    for sym in (details.get("onvista_symbol"), instrument.price_symbol):
        sym = (sym or "").upper()
        if sym.startswith("CRYPTO:") and len(sym) > 10:  # onvista CRYPTO:BTCEUR
            pair = sym.split(":", 1)[1]
            return f"{pair[:-3]}-{pair[-3:]}.CC@{pair[-3:]}"
        if instrument.kind == "crypto" and "-" in sym and "." not in sym:  # Yahoo BTC-EUR
            return f"{sym}.CC@{sym.rsplit('-', 1)[1]}"
    if not instrument.isin:
        return None
    checked = details.get("eodhd_checked")
    if checked and (date.today() - date.fromisoformat(checked)).days < EODHD_RECHECK_DAYS:
        return None
    symbol = SOURCES["eodhd"].find_by_isin(instrument.isin)
    if symbol:
        details["eodhd_symbol"] = symbol
        details.pop("eodhd_checked", None)
    else:
        details["eodhd_checked"] = date.today().isoformat()
    instrument.details = details
    db.commit()  # keep the lookup even if the price request fails: the free plan counts every call
    return symbol


HISTORY_YEARS = 5  # at least this much history, so positions can be compared even if bought recently


def history_target(db: Session, instrument: Instrument) -> date:
    first_trade = db.scalar(select(func.min(Trade.date)).where(Trade.instrument_id == instrument.id))
    floor = date.today() - timedelta(days=365 * HISTORY_YEARS + 5)
    return min(first_trade - timedelta(days=10), floor) if first_trade else date.today() - timedelta(days=365 * 10)


def _start_date(db: Session, instrument: Instrument, full: bool) -> date:
    target = history_target(db, instrument)
    if full:
        return target
    first, last = db.execute(
        select(func.min(Price.date), func.max(Price.date)).where(Price.instrument_id == instrument.id, Price.source != "manual")
    ).one()
    if not last:
        return target
    # Older history missing (e.g. loaded only from a recent first trade): fetch it once.
    checked = (instrument.details or {}).get("history_from")
    if first > target + timedelta(days=7) and checked != target.isoformat():
        details = dict(instrument.details or {})
        details["history_from"] = target.isoformat()
        instrument.details = details
        return target
    return last - timedelta(days=5)


def _record(db: Session, instrument: Instrument, step: str, symbol: str, status: str, message: str = "", points: list | None = None) -> None:
    row = db.scalar(select(PriceFetch).where(PriceFetch.instrument_id == instrument.id, PriceFetch.source == step))
    now = datetime.now(UTC)
    if row is None:
        row = PriceFetch(instrument_id=instrument.id, source=step)
        db.add(row)
    row.symbol = (symbol or "")[:60]
    row.status = status
    row.message = message[:500]
    row.count = len(points or [])
    row.attempted_at = now
    if points:
        row.latest_date = points[-1].date
    if status in ("ok", "empty"):
        row.last_ok_at = now


def _symbol_for(db: Session, instrument: Instrument, step: str) -> str | None:
    own = instrument.price_source
    if step == "own":
        return instrument.price_symbol
    if step in ("onvista", "onvista_quote"):
        return instrument.price_symbol if own == "onvista" else onvista_symbol_for(instrument)
    if step == "yahoo":
        return instrument.price_symbol if own == "yahoo" else (instrument.details or {}).get("yahoo_symbol")
    if step == "eodhd":
        return eodhd_symbol_for(db, instrument)
    return None


def sync_instrument(db: Session, instrument: Instrument, full: bool = False) -> int:
    source = SOURCES.get(instrument.price_source)
    if source is None:
        return 0
    if not instrument.price_symbol:
        # e.g. created by hand with only name and ISIN: look the symbol up once (onvista by ISIN)
        if instrument.price_source != "onvista" or not instrument.isin:
            return 0
        symbol = SOURCES["onvista"].find_by_isin(instrument.isin)
        if not symbol:
            raise PriceSourceError("onvista kennt diese ISIN nicht – bitte das Wertpapier über die Suche verknüpfen.")
        instrument.price_symbol = symbol
    start = _start_date(db, instrument, full)
    primary = source.name

    errors: list[PriceSourceError] = []
    points, used = None, primary
    asked: set[str] = set()
    for step in get_chain(db):
        name = primary if step == "own" else step
        if name in asked or (name == "eodhd" and not SOURCES["eodhd"].configured):
            continue
        asked.add(name)
        record_as = name  # "own" is recorded under the real source
        symbol = ""
        try:
            symbol = _symbol_for(db, instrument, step) or ""
            if not symbol:
                _record(db, instrument, record_as, "", "no_symbol", "Kein Symbol bei dieser Quelle bekannt.")
                continue
            got = _history(name, symbol, start)
        except Paused as exc:
            errors.append(exc)
            _record(db, instrument, record_as, symbol, "paused", str(exc))
            continue
        except RateLimited as exc:
            errors.append(exc)
            _record(db, instrument, record_as, symbol, "throttled", str(exc))
            continue
        except PriceSourceError as exc:
            errors.append(exc)
            _record(db, instrument, record_as, symbol, "error", str(exc))
            continue
        _record(db, instrument, record_as, symbol, "ok" if got else "empty", "" if got else "Keine neuen Kurse.", got)
        points, used = got, name
        if name not in (primary, "onvista_quote") and f"{name}_symbol" not in (instrument.details or {}):
            details = dict(instrument.details or {})
            details[f"{name}_symbol"] = symbol
            instrument.details = details
        if name != primary:
            log.info("used %s as fallback for %s", name, instrument.price_symbol)
        break
    db.commit()  # keep the protocol even if nothing worked
    if points is None:
        messages = list(dict.fromkeys(str(e) for e in errors)) or ["Keine aktive Kursquelle kennt dieses Wertpapier."]
        error_type = RateLimited if any(isinstance(e, RateLimited) for e in errors) else PriceSourceError
        raise error_type(" · ".join(messages))
    if not points:
        return 0
    has_prices = db.scalar(select(func.count()).select_from(Price).where(Price.instrument_id == instrument.id, Price.source != "manual")) or 0
    quote_currency = points[-1].currency
    if quote_currency != instrument.currency:
        if has_prices and not full:
            raise PriceSourceError(f"Währung der Kurse ({quote_currency}) passt nicht zum Wertpapier ({instrument.currency}).")
        instrument.currency = quote_currency
    rows = [{"instrument_id": instrument.id, "date": p.date, "close": p.close, "source": used} for p in points]
    stmt = insert(Price).values(rows)
    db.execute(stmt.on_conflict_do_update(index_elements=["instrument_id", "date"], set_={"close": stmt.excluded.close, "source": stmt.excluded.source}))
    db.commit()
    cache.bump()
    return len(rows)


def overview(db: Session) -> dict:
    """Per instrument with an automatic source: every step's last attempt and where the latest price came from."""
    instruments = db.scalars(select(Instrument).where(Instrument.price_source != "manual").order_by(Instrument.name)).all()
    fetches: dict[int, dict[str, PriceFetch]] = {}
    for f in db.scalars(select(PriceFetch)).all():
        fetches.setdefault(f.instrument_id, {})[f.source] = f
    latest = {
        r.instrument_id: (r.date, r.source)
        for r in db.execute(
            select(Price.instrument_id, Price.date, Price.source).distinct(Price.instrument_id).order_by(Price.instrument_id, Price.date.desc())
        ).all()
    }
    out = []
    for inst in instruments:
        last = latest.get(inst.id)
        out.append(
            {
                "id": inst.id,
                "name": inst.name,
                "isin": inst.isin,
                "own": inst.price_source,
                "last_date": last[0] if last else None,
                "last_source": last[1] if last else None,
                "fetches": {k: fetch_out(f) for k, f in fetches.get(inst.id, {}).items()},
            }
        )
    return {"instruments": out}


def fetch_out(f: PriceFetch) -> dict:
    return {
        "source": f.source,
        "symbol": f.symbol,
        "status": f.status,
        "message": f.message,
        "count": f.count,
        "latest_date": f.latest_date,
        "attempted_at": f.attempted_at,
        "last_ok_at": f.last_ok_at,
    }


def switch_to_onvista(db: Session) -> dict:
    """Moves all Yahoo instruments that onvista knows (by ISIN or crypto symbol) to onvista."""
    switched, missing = [], []
    for instrument in db.scalars(select(Instrument).where(Instrument.price_source == "yahoo")).all():
        try:
            symbol = onvista_symbol_for(instrument)
        except PriceSourceError:
            symbol = None
        if symbol:
            instrument.price_source = "onvista"
            instrument.price_symbol = symbol
            switched.append(instrument.id)
        else:
            missing.append(instrument.name)
    db.commit()
    return {"switched": switched, "missing": missing}


def sync_all(db: Session, only: set[int] | None = None) -> dict:
    """Update ECB rates and all instruments with an automatic price source. Returns the status."""
    errors: list[dict] = []
    updated = 0
    throttled = False
    try:
        sync_fx(db)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        errors.append({"instrument": "EZB-Wechselkurse", "message": str(exc)[:200]})
    linked = Instrument.price_symbol.is_not(None) & (Instrument.price_symbol != "")
    by_isin = (Instrument.price_source == "onvista") & Instrument.isin.is_not(None)  # symbol is looked up on the first sync
    instruments = db.scalars(select(Instrument).where(Instrument.price_source != "manual", linked | by_isin)).all()
    if only is not None:  # a retry: only what failed before (saves calls, e.g. of EODHD's free plan)
        instruments = [i for i in instruments if i.id in only]
    for instrument in instruments:
        try:
            if sync_instrument(db, instrument):
                updated += 1
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            throttled = throttled or isinstance(exc, RateLimited)
            log.warning("price sync failed for %s: %s", instrument.price_symbol, exc)
            errors.append({"instrument": instrument.name, "instrument_id": instrument.id, "message": str(exc)[:300]})
    cache.bump()
    status = {"finished_at": datetime.now(UTC).isoformat(), "updated": updated, "total": len(instruments), "errors": errors, "throttled": throttled}
    set_state(db, "price_sync", status)
    return status


def run_sync_job(make_session: sessionmaker, attempt: int = 0, only: set[int] | None = None) -> None:
    if not _running.acquire(blocking=False):
        log.info("price sync already running")
        return
    status: dict = {}
    try:
        with make_session() as db:
            set_state(db, "price_sync", {**get_state(db, "price_sync"), "running": True})
            status = sync_all(db, only)
            if status.get("throttled") and attempt < RETRIES:
                # try once more after the break instead of waiting for the next scheduled run
                retry_at = datetime.now(UTC) + timedelta(seconds=PAUSE_SECONDS + 60)
                set_state(db, "price_sync", {**status, "retry_at": retry_at.isoformat()})
                failed = {e["instrument_id"] for e in status["errors"] if e.get("instrument_id")}
                timer = threading.Timer(PAUSE_SECONDS + 60, run_sync_job, args=(make_session, attempt + 1, failed))
                timer.daemon = True
                timer.start()
    except Exception:  # noqa: BLE001
        log.exception("price sync crashed")
    finally:
        _running.release()


def start_sync_in_background(make_session: sessionmaker) -> None:
    threading.Thread(target=run_sync_job, args=(make_session,), daemon=True, name="price-sync").start()


def sync_instrument_in_background(make_session: sessionmaker, instrument_id: int) -> None:
    def job() -> None:
        try:
            with make_session() as db:
                instrument = db.get(Instrument, instrument_id)
                if instrument:
                    sync_instrument(db, instrument)
        except Exception as exc:  # noqa: BLE001
            log.warning("initial price download failed: %s", exc)

    threading.Thread(target=job, daemon=True, name=f"price-{instrument_id}").start()
