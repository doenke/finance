"""Buys a depot is missing, taken from the settlement on the cash account.

FinTS only delivers the holdings of a depot, not its trades. The settlement of a buy however arrives as a
booking on the cash account and names trade date, order number and security (DKB):

    Depot 05… Wertp.Abrechn. 21.12.2026 000003057320100 WKN A1JA1R Gesch.Art KV … ISIN LU0629459743 …

Together with the difference between bank and own quantity this is the complete buy. It is only booked if
exactly one settlement fits; sells are left alone because the withheld tax is unknown.
"""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import kinds
from ..models import Account, Instrument, Trade, Transaction
from .valuation import latest_price

SETTLEMENT = re.compile(r"Wertp\.?\s*Abrechn\.?\s*(\d{2}\.\d{2}\.\d{4})\s+(\d{6,})", re.I)
QUANTITY = re.compile(r"Stück\s+([\d.]*\d(?:,\d+)?)", re.I)
MAX_AGE = timedelta(days=90)
TOLERANCE = Decimal("0.05")  # paid per share (incl. fees) vs. price on the trade date


def _names(purpose: str, instrument: Instrument) -> bool:
    """The purpose names this security. Banks cut the text after 140 characters, possibly within the ISIN."""
    if not instrument.isin:
        return False
    match = re.search(r"ISIN\s+([A-Z0-9]*)", purpose)
    if match is None:
        return bool(instrument.wkn) and re.search(rf"WKN\s+{re.escape(instrument.wkn)}\b", purpose) is not None
    found = match.group(1)
    if match.end() == len(purpose):
        return len(found) >= 2 and instrument.isin.startswith(found)
    return found == instrument.isin


def _known(trades: list[Trade], order: str, day: date, total: Decimal) -> bool:
    for t in trades:
        if t.external_id == f"settlement:{order}" or order.lstrip("0") in (t.note or ""):
            return True
        if abs((t.date - day).days) <= 3 and t.amount + t.fees + t.taxes == total:
            return True
    return False


def book_settled_buys(db: Session, account: Account) -> int:
    """Books the buys behind the reported differences of a depot and removes those differences."""
    details = dict(account.details or {})
    differences = details.get("fints_differences") or []
    if not any(Decimal(d["bank"]) > Decimal(d["ours"]) for d in differences):
        return 0
    if account.settlement_account_id:
        source = Account.id == account.settlement_account_id
    else:
        source = Account.bank_login_id == account.bank_login_id
    cash_ids = [a.id for a in db.scalars(select(Account).where(source)).all() if kinds.KINDS[a.kind].mode == kinds.CASH]
    bookings = db.scalars(
        select(Transaction).where(
            Transaction.account_id.in_(cash_ids),
            Transaction.amount < 0,
            Transaction.booking_date >= date.today() - MAX_AGE,
            Transaction.purpose.ilike("%Wertp%Abrechn%"),
        )
    ).all()
    remaining, booked = [], 0
    for d in differences:
        instrument = db.get(Instrument, d["instrument_id"])
        missing = Decimal(d["bank"]) - Decimal(d["ours"])
        trade = _buy(db, account, instrument, missing, d.get("price"), bookings) if instrument and missing > 0 else None
        if trade is None:
            remaining.append(d)
            continue
        db.add(trade)
        booked += 1
    if booked:
        details["fints_differences"] = remaining
        account.details = details
        db.flush()
    return booked


def _buy(db: Session, account: Account, instrument: Instrument, missing: Decimal, bank_price: str | None, bookings: list[Transaction]) -> Trade | None:
    trades = list(db.scalars(select(Trade).where(Trade.account_id == account.id, Trade.instrument_id == instrument.id, Trade.type == "buy").order_by(Trade.date.desc())).all())
    found: dict[str, tuple[date, Decimal]] = {}
    for b in bookings:
        purpose = (b.purpose or "").strip()
        match = SETTLEMENT.search(purpose)
        if match is None or not _names(purpose, instrument):
            continue
        try:
            day = datetime.strptime(match.group(1), "%d.%m.%Y").date()
        except ValueError:
            continue
        order, total = match.group(2), -b.amount
        stated = QUANTITY.search(purpose)
        if stated and Decimal(stated.group(1).replace(".", "").replace(",", ".")) != missing:
            continue
        if _known(trades, order, day, total):
            continue
        found[order] = (day, total)  # by order number: the same settlement may be there twice (CSV and FinTS)
    if len(found) != 1:
        return None
    order, (day, total) = next(iter(found.items()))
    quote = latest_price(db, instrument.id, day)
    expected = quote[0] if quote else Decimal(bank_price or 0)
    if expected <= 0 or abs(total / missing / expected - 1) > TOLERANCE:
        return None
    # the settlement only states the total; a savings plan pays the same fees every month
    same = next((t for t in trades if t.amount + t.fees == total and not t.taxes), None)
    fees = same.fees if same else Decimal("0")
    amount = total - fees
    return Trade(
        account_id=account.id,
        instrument_id=instrument.id,
        date=day,
        type="buy",
        quantity=missing,
        price=(amount / missing).quantize(Decimal("0.0001")),
        amount=amount,
        fees=fees,
        note=f"Aus der Abrechnung auf dem Konto übernommen, Ordernr. {order.lstrip('0')}",
        external_id=f"settlement:{order}",
    )
