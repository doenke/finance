"""Fetch prices for instruments from their price source, plus ECB rates."""

import logging
import threading
import time
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from .. import cache
from ..models import AppState, Instrument, Price, Trade
from .fx import sync_fx
from .prices import SOURCES, PriceSourceError, RateLimited

log = logging.getLogger("finanzen.sync")
_running = threading.Lock()

# A source that answered "too many requests" gets a break: no further requests until then (per process).
PAUSE_SECONDS = 3600
RETRIES = 2  # automatic retries of a throttled run, each after the break
_paused: dict[str, float] = {}


def _history(name: str, symbol: str, start: date) -> list:
    until = _paused.get(name, 0.0)
    if until > time.monotonic():
        minutes = max(1, round((until - time.monotonic()) / 60))
        raise RateLimited(f"{SOURCES[name].label} hat zu viele Anfragen gemeldet – Pause, neuer Versuch in etwa {minutes} Minuten.")
    try:
        return SOURCES[name].history(symbol, start, date.today())
    except RateLimited:
        _paused[name] = time.monotonic() + PAUSE_SECONDS
        log.warning("%s throttles requests, pausing it for %d minutes", name, PAUSE_SECONDS // 60)
        raise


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
    source_name = source.name
    try:
        points = _history(source.name, instrument.price_symbol, start)
    except PriceSourceError:
        # Fallback: onvista by ISIN (or crypto symbol), so one blocked source does not leave gaps.
        if source.name == "onvista":
            raise
        try:
            fallback = onvista_symbol_for(instrument)
        except PriceSourceError:
            fallback = None
        if not fallback:
            raise
        points = _history("onvista", fallback, start)
        source_name = "onvista"
        details = dict(instrument.details or {})
        details["onvista_symbol"] = fallback
        instrument.details = details
        log.info("used onvista as fallback for %s", instrument.price_symbol)
    if not points:
        return 0
    has_prices = db.scalar(select(func.count()).select_from(Price).where(Price.instrument_id == instrument.id, Price.source != "manual")) or 0
    quote_currency = points[-1].currency
    if quote_currency != instrument.currency:
        if has_prices and not full:
            raise PriceSourceError(f"Währung der Kurse ({quote_currency}) passt nicht zum Wertpapier ({instrument.currency}).")
        instrument.currency = quote_currency
    rows = [{"instrument_id": instrument.id, "date": p.date, "close": p.close, "source": source_name} for p in points]
    stmt = insert(Price).values(rows)
    db.execute(stmt.on_conflict_do_update(index_elements=["instrument_id", "date"], set_={"close": stmt.excluded.close, "source": stmt.excluded.source}))
    db.commit()
    cache.bump()
    return len(rows)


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


def sync_all(db: Session) -> dict:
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
    for instrument in instruments:
        try:
            if sync_instrument(db, instrument):
                updated += 1
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            throttled = throttled or isinstance(exc, RateLimited)
            log.warning("price sync failed for %s: %s", instrument.price_symbol, exc)
            errors.append({"instrument": instrument.name, "message": str(exc)[:200]})
    cache.bump()
    status = {"finished_at": datetime.now(UTC).isoformat(), "updated": updated, "total": len(instruments), "errors": errors, "throttled": throttled}
    set_state(db, "price_sync", status)
    return status


def run_sync_job(make_session: sessionmaker, attempt: int = 0) -> None:
    if not _running.acquire(blocking=False):
        log.info("price sync already running")
        return
    status: dict = {}
    try:
        with make_session() as db:
            set_state(db, "price_sync", {**get_state(db, "price_sync"), "running": True})
            status = sync_all(db)
            if status.get("throttled") and attempt < RETRIES:
                # try once more after the break instead of waiting for the next scheduled run
                retry_at = datetime.now(UTC) + timedelta(seconds=PAUSE_SECONDS + 60)
                set_state(db, "price_sync", {**status, "retry_at": retry_at.isoformat()})
                timer = threading.Timer(PAUSE_SECONDS + 60, run_sync_job, args=(make_session, attempt + 1))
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
