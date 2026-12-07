"""Everything the detail page of an instrument shows: holding across all accounts, price and value history, trades."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, Instrument, Price, Trade
from .fx import FxConverter
from .performance import Aggregate, _result_dict, period_start, plain_return, sample_indices
from .returns import compute_returns
from .series import Context, day_range, position_series
from .valuation import holdings_value, position_value

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _holding(db: Session, instrument: Instrument, accounts: list[Account], on: date) -> dict | None:
    fx = FxConverter(db)
    rows = []
    quantity = cost = realized = income = ZERO
    for account in accounts:
        _, positions = holdings_value(db, account.id, on, fx)
        pos = positions.get(instrument.id)
        if pos is None:
            continue
        realized += pos.realized
        income += pos.income
        if pos.quantity == ZERO:
            continue
        quantity += pos.quantity
        cost += pos.cost
        priced = position_value(db, instrument, pos.quantity, on, fx)
        rows.append(
            {
                "account_id": account.id,
                "account": account.name,
                "quantity": pos.quantity,
                "cost": pos.cost.quantize(CENT),
                "value": priced[0] if priced else None,
            }
        )
    if not rows and realized == ZERO and income == ZERO:
        return None
    priced = position_value(db, instrument, quantity, on, fx) if quantity else None
    value = priced[0] if priced else (cost.quantize(CENT) if quantity else ZERO)
    gain = value - cost
    return {
        "quantity": quantity,
        "value": value,
        "cost": cost.quantize(CENT),
        "gain": gain.quantize(CENT),
        "gain_pct": (gain / cost).quantize(Decimal("0.0001")) if cost else None,
        "realized": realized.quantize(CENT),
        "income": income.quantize(CENT),
        "price": priced[1] if priced else None,
        "price_date": priced[2] if priced else None,
        "accounts": sorted(rows, key=lambda r: r["value"] or ZERO, reverse=True),
    }


def _position_flows(ctx: Context, accounts: list[Account], iid: int, start: date, end: date) -> tuple[list[date], list[Decimal], list[Decimal]]:
    days = day_range(start, end)
    values = [ZERO] * len(days)
    flows = [ZERO] * len(days)
    for account in accounts:
        series = position_series(ctx, account, start, end).get(iid)
        if series is None:
            continue
        for k in range(len(days)):
            values[k] += series.values[k]
            flows[k] += series.flows[k]
    return days, values, flows


def _plain(days: list[date], values: list[Decimal], flows: list[Decimal], base: date, end: date) -> dict | None:
    """Gain and return over (base, end] without extrapolation (see performance.plain_return)."""
    agg = Aggregate(days, values, flows, values, [ZERO] * len(days), {}, None)
    ratio, since = plain_return(agg, base, end)
    i = max(0, (base - days[0]).days)
    gain = values[-1] - values[i] - sum(flows[i + 1 :], ZERO)
    if ratio is None and gain == ZERO:
        return None
    return {"gain": gain.quantize(CENT), "return": ratio, "since": since}


def instrument_view(db: Session, instrument: Instrument, period: str, end: date | None = None) -> dict:
    end = end or date.today()
    trades = db.scalars(select(Trade).where(Trade.instrument_id == instrument.id).order_by(Trade.date.desc(), Trade.id.desc())).all()
    account_ids = sorted({t.account_id for t in trades})
    accounts = list(db.scalars(select(Account).where(Account.id.in_(account_ids))).all()) if account_ids else []
    names = {a.id: a.name for a in accounts}

    first_price = db.scalar(select(func.min(Price.date)).where(Price.instrument_id == instrument.id))
    first_trade = trades[-1].date if trades else None
    starts = [d for d in (first_price, first_trade) if d is not None and d <= end]
    out: dict = {
        "holding": _holding(db, instrument, accounts, end),
        "trades": [
            {
                "id": t.id,
                "account_id": t.account_id,
                "account": names.get(t.account_id, ""),
                "date": t.date,
                "type": t.type,
                "quantity": t.quantity,
                "price": t.price,
                "amount": t.amount,
                "fees": t.fees,
                "taxes": t.taxes,
                "note": t.note,
            }
            for t in trades
        ],
        "from": None,
        "to": end,
        "prices": [],
        "values": [],
        "returns": None,
        "year": None,
    }
    if not starts:
        return out
    inception = min(starts)
    base = period_start(period, end, inception)
    days = day_range(max(base, inception - timedelta(days=1)), end)
    out["from"] = days[0]

    ctx = Context(db)
    prices = ctx.price_series(instrument.id)
    closes = [prices.at(d) for d in days]
    first_close = next((k for k, c in enumerate(closes) if c is not None), len(days))
    out["prices"] = [{"date": days[k], "close": closes[k]} for k in (first_close + j for j in sample_indices(len(days) - first_close))]

    if accounts and first_trade is not None and first_trade <= end:
        # last 12 months for the key figure (a day earlier so the base day has a value)
        year_base = period_start("1Y", end, first_trade)
        ydays, yvalues, yflows = _position_flows(ctx, accounts, instrument.id, year_base, end)
        out["year"] = _plain(ydays, yvalues, yflows, year_base, end)
        _, values, flows = _position_flows(ctx, accounts, instrument.id, days[0], end)
        invested, running = [], values[0]
        for k, f in enumerate(flows):
            if k:
                running += f
            invested.append(running)
        # skip the days before the first purchase in the period, the chart would start with a flat zero line
        lead = next((k for k in range(len(days)) if values[k] != ZERO or invested[k] != ZERO), len(days))
        if lead < len(days):
            out["values"] = [
                {"date": days[k], "value": values[k], "invested": invested[k].quantize(CENT)}
                for k in (lead + j for j in sample_indices(len(days) - lead))
            ]
            out["returns"] = _result_dict(compute_returns(days, values, flows))
            out["returns"]["plain"] = _plain(days, values, flows, days[0], end)
    return out
