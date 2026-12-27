"""Capital income tax of the household: allowance orders (Freistellungsaufträge), income per bank and tax unit,
loss pots, advance lump sum (Vorabpauschale), forecast to the end of the year, a suggestion how to split the
allowance and how much gain could still be realized tax-free.

Everything is an estimate that mimics what German banks do (§ 20, § 43a EStG, InvStG), not tax advice:

- Tax units: the married couple shares one allowance of 2 × 1,000 € (joint order); every other person has their own.
  An account belongs to the unit of its largest owner.
- Per bank and unit and calendar year, like the bank: stock losses only offset stock gains, other losses everything.
  Pots carry over to the next year (no loss certificate assumed). Then the order is used, the rest is taxed with
  25 % flat tax, 5.5 % solidarity surcharge and church tax (8/9 %, lowers the flat tax: 1 / (4 + k)).
- Funds: partial exemption (Teilfreistellung) by fund type on distributions, gains and the advance lump sum. The advance
  lump sum of year Y counts as income on the first working day of Y+1 and lowers the gain of a later sale.
- Accounts without German withholding (e.g. Dutch STAK) and crypto/precious metals (§ 23 EStG) are listed for the
  tax return instead.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import kinds
from ..models import AppState, Account, Instrument, Person, TaxExemptionOrder, Trade, Transaction
from .deposit import deposit_value
from .holdings import TradeIn, build_positions
from .series import Context
from .txkind import is_capital_tax
from .valuation import _date, _dec, cash_balance, unit_factor

ZERO = Decimal("0")
CENT = Decimal("0.01")
SETTINGS_KEY = "tax_settings"

# Basiszins (BMF, § 203 Abs. 2 BewG) at the start of the year, in percent. Negative means no advance lump sum.
BASE_RATES: dict[int, Decimal] = {
    2018: Decimal("0.87"),
    2019: Decimal("0.52"),
    2020: Decimal("0.07"),
    2021: Decimal("-0.45"),
    2022: Decimal("-0.05"),
    2023: Decimal("2.55"),
    2024: Decimal("2.29"),
    2025: Decimal("2.53"),
    2026: Decimal("3.20"),
}

# Teilfreistellung (§ 20 InvStG) by fund type.
FUND_TYPES: dict[str, tuple[str, Decimal]] = {
    "equity": ("Aktienfonds (30 %)", Decimal("0.30")),
    "mixed": ("Mischfonds (15 %)", Decimal("0.15")),
    "real_estate": ("Immobilienfonds (60 %)", Decimal("0.60")),
    "real_estate_foreign": ("Immobilienfonds Ausland (80 %)", Decimal("0.80")),
    "other": ("Sonstiger Fonds (0 %)", Decimal("0")),
}
FUND_KINDS = ("etf", "fund")
CAPITAL_KINDS = ("giro", "tagesgeld", "verrechnung", "festgeld", "depot", "stak")  # income under § 20 EStG
PRIVATE_SALE_KINDS = ("krypto", "edelmetall")  # § 23 EStG
CASH_KINDS = ("giro", "tagesgeld", "verrechnung")
FOREIGN_DEFAULT = ("stak",)  # no German withholding unless set otherwise
FOREIGN_CREDIT_CAP = Decimal("0.15")  # creditable withholding tax (DTA rate for dividends)

CATEGORIES = ("interest", "dividends", "stock_gains", "stock_losses", "other_gains", "other_losses", "vap")


def allowance_single(year: int) -> Decimal:
    """Sparer-Pauschbetrag per person (801 € until 2022, 1,000 € from 2023)."""
    return Decimal("1000") if year >= 2023 else Decimal("801")


def private_sale_limit(year: int) -> Decimal:
    """Freigrenze for private sales (§ 23 Abs. 3 EStG) per person."""
    return Decimal("1000") if year >= 2024 else Decimal("600")


def tax_rate(church: Decimal) -> Decimal:
    """Flat tax incl. solidarity surcharge and church tax at rate `church` (0, 0.08, 0.09)."""
    flat = Decimal("1") / (Decimal("4") + church)
    return flat * (Decimal("1.055") + church)


def guess_fund_type(name: str) -> str:
    n = name.lower()
    if re.search(r"immobilien|real estate|\breit|property", n):
        return "real_estate"
    if re.search(r"multi.?asset|mischfonds|balanced|lifestrategy|strateg|vermögensverwaltung|\bportfolio\b", n):
        return "mixed"
    if re.search(r"bond|anleihe|renten|treasury|govt|government|geldmarkt|money market|overnight|aggregate|corporate|€str|\bestr\b", n):
        return "other"
    return "equity"


def fund_type(inst: Instrument | None) -> str | None:
    """Fund type of an investment fund, None for anything else (stocks, bonds, certificates …)."""
    if inst is None or inst.kind not in FUND_KINDS:
        return None
    stored = (inst.details or {}).get("fund_type")
    return stored if stored in FUND_TYPES else guess_fund_type(inst.name)


def exemption(inst: Instrument | None) -> Decimal:
    ft = fund_type(inst)
    return FUND_TYPES[ft][1] if ft else ZERO


def money(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


# --- settings and units ----------------------------------------------------------------------------


def get_settings(db: Session) -> dict[str, Any]:
    row = db.get(AppState, SETTINGS_KEY)
    stored = dict(row.value) if row and row.value else {}
    persons = db.scalars(select(Person).where(Person.archived.is_(False)).order_by(Person.id)).all()
    joint = stored.get("joint_person_ids")
    if joint is None:  # default: the two persons with a login are the married couple
        with_login = [p.id for p in persons if p.user_id is not None]
        joint = with_login if len(with_login) == 2 else []
    church = {str(k): str(v) for k, v in (stored.get("church") or {}).items()}
    base_rates = {str(k): str(v) for k, v in (stored.get("base_rates") or {}).items()}
    return {"joint_person_ids": [int(i) for i in joint], "church": church, "base_rates": base_rates}


def save_settings(db: Session, joint: list[int], church: dict[str, str], base_rates: dict[str, str]) -> dict[str, Any]:
    if joint and len(set(joint)) != 2:
        raise ValueError("Gemeinsam veranlagt werden genau zwei Personen.")
    for pid in joint:
        if db.get(Person, pid) is None:
            raise ValueError("Person nicht gefunden")
    clean_church = {}
    for k, v in church.items():
        rate = Decimal(str(v))
        if rate not in (Decimal("0"), Decimal("0.08"), Decimal("0.09")):
            raise ValueError("Kirchensteuer ist 0, 8 oder 9 %.")
        clean_church[str(int(k))] = str(rate)
    clean_rates = {}
    for k, v in base_rates.items():
        if str(v).strip() == "":
            continue
        rate = Decimal(str(v).replace(",", "."))
        if not (Decimal("-5") <= rate <= Decimal("15")) or not (2018 <= int(k) <= 2100):
            raise ValueError("Ungültiger Basiszins")
        clean_rates[str(int(k))] = str(rate)
    value = {"joint_person_ids": sorted(set(joint)), "church": clean_church, "base_rates": clean_rates}
    row = db.get(AppState, SETTINGS_KEY)
    if row is None:
        db.add(AppState(key=SETTINGS_KEY, value=value))
    else:
        row.value = value
    db.commit()
    return get_settings(db)


def base_rate(settings: dict[str, Any], year: int) -> Decimal | None:
    override = settings["base_rates"].get(str(year))
    if override is not None:
        return Decimal(override)
    return BASE_RATES.get(year)


@dataclass
class Unit:
    key: str
    label: str
    person_ids: list[int]
    church: Decimal

    @property
    def persons(self) -> int:
        return max(1, len(self.person_ids))

    @property
    def rate(self) -> Decimal:
        return tax_rate(self.church)

    def allowance(self, year: int) -> Decimal:
        return allowance_single(year) * self.persons


def units(db: Session, settings: dict[str, Any]) -> dict[str, Unit]:
    persons = db.scalars(select(Person).order_by(Person.archived, Person.id)).all()
    names = {p.id: p.name for p in persons}
    church = {int(k): Decimal(v) for k, v in settings["church"].items()}
    joint = [pid for pid in settings["joint_person_ids"] if pid in names]
    out: dict[str, Unit] = {}
    if len(joint) == 2:
        rates = [church.get(pid, ZERO) for pid in joint]
        out["joint"] = Unit("joint", " & ".join(names[pid] for pid in joint), joint, sum(rates, ZERO) / 2)
    for p in persons:
        if p.id in joint or p.archived:
            continue
        out[f"p{p.id}"] = Unit(f"p{p.id}", p.name, [p.id], church.get(p.id, ZERO))
    if not out:
        out["household"] = Unit("household", "Haushalt", [], ZERO)
    return out


def unit_of(account: Account, unit_map: dict[str, Unit]) -> str:
    """The unit of the account's largest owner (joint accounts of the couple belong to the couple)."""
    for owner in sorted(account.owners, key=lambda o: (-o.share, o.person_id)):
        for u in unit_map.values():
            if owner.person_id in u.person_ids:
                return u.key
    return "joint" if "joint" in unit_map else next(iter(unit_map))


def institution_of(account: Account, by_id: dict[int, Account]) -> str:
    if account.institution.strip():
        return account.institution.strip()
    for other in by_id.values():  # settlement account of a depot: the depot's bank
        if other.settlement_account_id == account.id and other.institution.strip():
            return other.institution.strip()
    return account.name


def withholds(account: Account) -> bool:
    """Does the bank withhold German flat tax (and honour an allowance order)?"""
    value = (account.details or {}).get("tax_withholding")
    if value is None:
        return account.kind not in FOREIGN_DEFAULT
    return bool(value)


# --- orders ----------------------------------------------------------------------------------------


def effective_orders(db: Session, unit: str, year: int) -> tuple[int | None, list[TaxExemptionOrder]]:
    """Orders of a unit valid in `year` and the year they were given for (they stay valid until changed)."""
    since = db.scalar(select(TaxExemptionOrder.year).where(TaxExemptionOrder.unit == unit, TaxExemptionOrder.year <= year).order_by(TaxExemptionOrder.year.desc()).limit(1))
    if since is None:
        return None, []
    rows = db.scalars(
        select(TaxExemptionOrder).where(TaxExemptionOrder.unit == unit, TaxExemptionOrder.year == since, TaxExemptionOrder.institution != "").order_by(TaxExemptionOrder.institution)
    ).all()
    return since, list(rows)


def set_orders(db: Session, settings: dict[str, Any], unit: str, year: int, orders: list[dict[str, Any]]) -> None:
    unit_map = units(db, settings)
    if unit not in unit_map:
        raise ValueError("Unbekannte Steuerpflichtige")
    clean: dict[str, tuple[Decimal, str]] = {}
    for o in orders:
        inst = str(o.get("institution") or "").strip()[:120]
        amount = money(Decimal(str(o.get("amount") or 0)))
        if not inst or amount < 0:
            raise ValueError("Bank und Betrag (nicht negativ) angeben")
        if inst.casefold() in {k.casefold() for k in clean}:
            raise ValueError(f"„{inst}“ steht doppelt in der Liste")
        clean[inst] = (amount, str(o.get("note") or "")[:500])
    total = sum((a for a, _ in clean.values()), ZERO)
    limit = unit_map[unit].allowance(year)
    if total > limit:
        raise ValueError(f"Zusammen {total} € – mehr als der Sparer-Pauschbetrag von {limit} €.")
    for row in db.scalars(select(TaxExemptionOrder).where(TaxExemptionOrder.unit == unit, TaxExemptionOrder.year == year)).all():
        db.delete(row)
    db.flush()
    if not clean:  # marker: no orders from this year on
        db.add(TaxExemptionOrder(year=year, unit=unit, institution="", amount=ZERO))
    for inst, (amount, note) in clean.items():
        db.add(TaxExemptionOrder(year=year, unit=unit, institution=inst, amount=amount, note=note))
    db.commit()


# --- income per account ----------------------------------------------------------------------------


@dataclass
class Item:
    date: date
    cat: str  # one of CATEGORIES, "withheld" or "private_gain"
    amount: Decimal
    forecast: bool = False
    instrument_id: int | None = None
    text: str = ""  # payee and purpose of a booking


@dataclass
class TaxLot:
    date: date
    quantity: Decimal
    cost: Decimal
    vap: Decimal = ZERO  # advance lump sums already taxed on this lot (before partial exemption)


@dataclass
class AccountTax:
    account: Account
    items: list[Item] = field(default_factory=list)
    vap_rows: list[dict[str, Any]] = field(default_factory=list)
    lots: dict[int, list[TaxLot]] = field(default_factory=dict)
    dividends: list[tuple[date, int, Decimal, Decimal]] = field(default_factory=list)  # date, instrument, taxable, quantity then


def _eur_price(ctx: Context, inst: Instrument, d: date) -> Decimal | None:
    p = ctx.price_series(inst.id).at(d)
    if p is None:
        return None
    f = ctx.eur_factor(inst.currency, d)
    return unit_factor(inst) * p * f if f is not None else None


def _first_price_in(ctx: Context, inst: Instrument, year: int) -> Decimal | None:
    series = ctx.price_series(inst.id)
    for d in series.dates:
        if d.year == year:
            return _eur_price(ctx, inst, d)
        if d.year > year:
            break
    return None


def _cash_items(db: Session, account: Account) -> list[Item]:
    items = []
    for t in db.scalars(select(Transaction).where(Transaction.account_id == account.id)).all():
        text = f"{t.counterparty or ''} {t.purpose or ''}".strip()
        tax_text = (t.external_id or "").endswith(":tax") or is_capital_tax(t.counterparty, t.purpose)
        if t.kind == "interest" and t.amount > 0:
            items.append(Item(t.booking_date, "interest", t.amount, text=text))
        elif t.amount < 0 and (t.kind in ("tax", "interest") or tax_text):
            items.append(Item(t.booking_date, "withheld", -t.amount, text=text))
        elif t.amount > 0 and (t.kind == "tax" or tax_text):
            items.append(Item(t.booking_date, "withheld", -t.amount, text=text))  # refund
    return items


def _deposit_items(db: Session, account: Account, today: date) -> list[Item]:
    items = _cash_items(db, account)
    if any(i.cat == "interest" for i in items):
        return items
    d = account.details or {}
    start, end = _date(d.get("start")), _date(d.get("end"))
    amount, rate = _dec(d.get("amount")), _dec(d.get("rate"))
    if start and end and amount and rate:
        interest = deposit_value(amount, rate, start, end, end) - amount
        if interest > 0:
            items.append(Item(end, "interest", interest, forecast=end > today))
    return items


def _holdings_items(ctx: Context, account: Account, settings: dict[str, Any], today: date, foreign: bool) -> AccountTax:
    """Replays the trades FIFO like the bank: gains per sale, distributions, advance lump sums at each year end."""
    out = AccountTax(account)
    trades = ctx.db.scalars(select(Trade).where(Trade.account_id == account.id)).all()
    if not trades:
        return out
    order = {"buy": 0, "deliver_in": 0, "split": 1}
    trades = sorted(trades, key=lambda t: (t.date, order.get(t.type, 2), t.id))
    lots: dict[int, list[TaxLot]] = defaultdict(list)
    dist: dict[tuple[int, int], Decimal] = defaultdict(lambda: ZERO)  # (instrument, year) -> distribution per unit
    items = out.items

    def qty(iid: int) -> Decimal:
        return sum((lot.quantity for lot in lots[iid]), ZERO)

    def year_end(year: int) -> None:
        rate = base_rate(settings, year)
        if rate is None or rate <= 0 or foreign:
            return
        current = year >= today.year
        on = min(date(year, 12, 31), today)
        for iid, held in lots.items():
            inst = ctx.instrument(iid)
            if fund_type(inst) is None or qty(iid) <= 0:
                continue
            p_end = _eur_price(ctx, inst, on)
            p_start = _eur_price(ctx, inst, date(year - 1, 12, 31)) or _first_price_in(ctx, inst, year)
            if p_end is None or p_start is None:
                continue
            per_unit_dist = dist[(iid, year)]
            basis = p_start * rate / 100 * Decimal("0.7")
            gain = p_end - p_start + per_unit_dist
            per_unit = max(ZERO, min(basis, gain) - per_unit_dist)
            total = ZERO
            quantity = ZERO
            for lot in held:
                factor = Decimal(1) if lot.date.year < year else Decimal(13 - lot.date.month) / 12
                part = per_unit * lot.quantity * factor
                if not current:
                    lot.vap += part
                total += part
                quantity += lot.quantity
            tf = exemption(inst)
            taxable = money(total * (1 - tf))
            out.vap_rows.append(
                {
                    "year": year,
                    "account_id": account.id,
                    "instrument_id": iid,
                    "quantity": quantity,
                    "price_start": money(p_start),
                    "price_end": money(p_end),
                    "basis_per_unit": basis.quantize(Decimal("0.0001")),
                    "distribution_per_unit": per_unit_dist.quantize(Decimal("0.0001")),
                    "vap_per_unit": per_unit.quantize(Decimal("0.0001")),
                    "vap": money(total),
                    "exemption": tf,
                    "taxable": taxable,
                    "estimate": current,
                }
            )
            if taxable:
                items.append(Item(date(year + 1, 1, 2), "vap", taxable, forecast=current, instrument_id=iid))

    year = trades[0].date.year
    for t in trades:
        while t.date.year > year:
            year_end(year)
            year += 1
        inst = ctx.instrument(t.instrument_id) if t.instrument_id else None
        tf = exemption(inst)
        if t.type in ("sell", "dividend", "interest"):
            if t.taxes:
                items.append(Item(t.date, "withheld", t.taxes, instrument_id=t.instrument_id))
        if t.type in ("buy", "deliver_in") and t.instrument_id:
            cost = t.amount + (t.fees if t.type == "buy" else ZERO)
            lots[t.instrument_id].append(TaxLot(t.date, t.quantity, cost))
        elif t.type in ("sell", "deliver_out") and t.instrument_id:
            remaining = t.quantity
            net = t.amount - t.fees
            gain = ZERO
            held = lots[t.instrument_id]
            while remaining > 0 and held:
                lot = held[0]
                take = min(remaining, lot.quantity)
                share = take / lot.quantity if lot.quantity else Decimal(1)
                cost_part, vap_part = lot.cost * share, lot.vap * share
                if t.type == "sell" and t.quantity:
                    gain += net * take / t.quantity - cost_part - vap_part
                lot.quantity -= take
                lot.cost -= cost_part
                lot.vap -= vap_part
                remaining -= take
                if lot.quantity <= 0:
                    held.pop(0)
            if t.type == "sell" and gain:
                if inst is not None and inst.kind == "stock":
                    items.append(Item(t.date, "stock_gains" if gain > 0 else "stock_losses", money(abs(gain)), instrument_id=t.instrument_id))
                else:
                    taxable = money(gain * (1 - tf))
                    items.append(Item(t.date, "other_gains" if taxable > 0 else "other_losses", abs(taxable), instrument_id=t.instrument_id))
        elif t.type == "split" and t.instrument_id and t.quantity > 0:
            for lot in lots[t.instrument_id]:
                lot.quantity *= t.quantity
        elif t.type == "dividend":
            taxable = money(t.amount * (1 - tf))
            items.append(Item(t.date, "dividends", taxable, instrument_id=t.instrument_id))
            if t.instrument_id:
                q = qty(t.instrument_id)
                if q > 0:
                    dist[(t.instrument_id, t.date.year)] += t.amount / q
                out.dividends.append((t.date, t.instrument_id, taxable, q))
        elif t.type == "interest":
            items.append(Item(t.date, "interest", t.amount, instrument_id=t.instrument_id))
        elif t.type in ("tax", "advance_tax"):
            items.append(Item(t.date, "withheld", t.amount + t.taxes, instrument_id=t.instrument_id))
        elif t.type == "tax_refund":
            items.append(Item(t.date, "withheld", -t.amount, instrument_id=t.instrument_id))
    while year <= today.year:
        year_end(year)
        year += 1
    out.lots = {iid: [lot for lot in held if lot.quantity > 0] for iid, held in lots.items()}
    return out


def _forecast(db: Session, at: AccountTax, today: date) -> list[Item]:
    """Expected income from tomorrow to the end of the year (interest, dividends as in the last 12 months)."""
    account = at.account
    end = date(today.year, 12, 31)
    days_left = (end - today).days
    if days_left <= 0:
        return []
    items = []
    if account.kind in CASH_KINDS:
        rate = _dec((account.details or {}).get("rate"))
        if rate:
            balance = cash_balance(db, account.id, today).value
            expected = balance * rate / 100 * days_left / 365
        else:
            last_year = sum((i.amount for i in at.items if i.cat == "interest" and today - timedelta(days=365) < i.date <= today), ZERO)
            expected = last_year * days_left / 365
        if expected > 0:
            items.append(Item(end, "interest", money(expected), forecast=True))
    for d, iid, taxable, q_then in at.dividends:
        # paid last year after today's date: expected again, scaled to today's quantity
        if today - timedelta(days=365) < d <= end - timedelta(days=365) and d.year < today.year and q_then > 0:
            q_now = sum((lot.quantity for lot in at.lots.get(iid, [])), ZERO)
            if q_now > 0:
                items.append(Item(min(end, date(today.year, d.month, min(d.day, 28))), "dividends", money(taxable * q_now / q_then), forecast=True))
    return items


# --- yearly computation ----------------------------------------------------------------------------


def _empty() -> dict[str, Decimal]:
    return {c: ZERO for c in (*CATEGORIES, "withheld")}


def _settle(income: dict[str, Decimal], stock_pot: Decimal, other_pot: Decimal, order: Decimal) -> dict[str, Decimal]:
    """Bank logic for one year: loss pots, allowance order, taxable rest."""
    stock = income["stock_gains"] - income["stock_losses"] - stock_pot
    stock_pot_out = max(ZERO, -stock)
    stock = max(ZERO, stock)
    positive = income["interest"] + income["dividends"] + income["other_gains"] + income["vap"]
    total = positive + stock - income["other_losses"] - other_pot
    other_pot_out = max(ZERO, -total)
    before = max(ZERO, total)
    used = min(before, order)
    return {"stock_pot": stock_pot_out, "other_pot": other_pot_out, "taxable_before": before, "order_used": used, "taxable": before - used}


@dataclass
class Data:
    settings: dict[str, Any]
    units: dict[str, Unit]
    accounts: list[Account]
    per_account: dict[int, AccountTax]
    forecast: dict[int, list[Item]]
    unit_of: dict[int, str]
    institution: dict[int, str]
    ctx: Context


def collect(db: Session, today: date | None = None) -> Data:
    today = today or date.today()
    settings = get_settings(db)
    unit_map = units(db, settings)
    accounts = list(db.scalars(select(Account).order_by(Account.sort_order, Account.id)).all())
    by_id = {a.id: a for a in accounts}
    ctx = Context(db)
    per_account: dict[int, AccountTax] = {}
    forecast: dict[int, list[Item]] = {}
    for a in accounts:
        if a.kind in CAPITAL_KINDS:
            mode = kinds.KINDS[a.kind].mode
            if mode == kinds.HOLDINGS:
                at = _holdings_items(ctx, a, settings, today, foreign=not withholds(a))
            elif mode == kinds.DEPOSIT:
                at = AccountTax(a, _deposit_items(db, a, today))
            else:
                at = AccountTax(a, _cash_items(db, a))
            per_account[a.id] = at
            if not a.closed:
                forecast[a.id] = _forecast(db, at, today)
        elif a.kind in PRIVATE_SALE_KINDS:
            trades = db.scalars(select(Trade).where(Trade.account_id == a.id)).all()
            positions = build_positions([TradeIn(t.date, t.type, t.instrument_id, t.quantity, t.amount, t.fees, t.taxes, t.id) for t in trades])
            items = [Item(s.date, "private_gain", s.short_gain, instrument_id=p.instrument_id) for p in positions.values() for s in p.sales if s.short_gain]
            per_account[a.id] = AccountTax(a, items)
    return Data(
        settings,
        unit_map,
        accounts,
        per_account,
        forecast,
        {a.id: unit_of(a, unit_map) for a in accounts},
        {a.id: institution_of(a, by_id) for a in accounts},
        ctx,
    )


def _bank_years(data: Data, unit: str, bank_key: str, accounts: list[Account], until: int, today: date) -> dict[int, dict[str, Any]]:
    """Per year: income, pots and allowance use at one bank, the current year also projected to its end."""
    by_year: dict[int, dict[str, Decimal]] = defaultdict(_empty)
    for a in accounts:
        for i in data.per_account[a.id].items:
            if not i.forecast:
                by_year[i.date.year][i.cat] += i.amount
    years = sorted(set(by_year) | {until})
    first = min(years)
    stock_pot = other_pot = ZERO
    run_rate, run_pots = _empty(), (ZERO, ZERO)
    out: dict[int, dict[str, Any]] = {}
    for y in range(first, until + 1):
        income = by_year.get(y, _empty())
        _, rows = effective_orders(data.ctx.db, unit, y)
        order = next((r.amount for r in rows if r.institution.casefold() == bank_key), ZERO)
        settled = _settle(income, stock_pot, other_pot, order)
        entry: dict[str, Any] = {"income": income, "pots_in": {"stock": stock_pot, "other": other_pot}, "order": order, **settled}
        if y == today.year:
            expected = _empty()
            for a in accounts:
                for i in data.per_account[a.id].items:
                    if i.forecast and i.date.year == y:
                        expected[i.cat] += i.amount
                for i in data.forecast.get(a.id, []):
                    expected[i.cat] += i.amount
            projected = {k: income[k] + expected[k] for k in income}
            entry["expected"] = expected
            entry["projected"] = _settle(projected, stock_pot, other_pot, order)
            run_rate = projected
        elif y == today.year + 1:
            # next year: the advance lump sum charged in January plus this year's interest and dividends again
            expected = _empty()
            for a in accounts:
                for i in data.per_account[a.id].items:
                    if i.forecast and i.date.year == y:
                        expected[i.cat] += i.amount
            expected["interest"] += run_rate["interest"]
            expected["dividends"] += run_rate["dividends"]
            entry["expected"] = expected
            entry["projected"] = _settle(expected, run_pots[0], run_pots[1], order)
        out[y] = entry
        if y == today.year:
            run_pots = (entry["projected"]["stock_pot"], entry["projected"]["other_pot"])
        stock_pot, other_pot = settled["stock_pot"], settled["other_pot"]
    return out


def _round_down10(v: Decimal) -> Decimal:
    return (v / 10).to_integral_value(rounding=ROUND_DOWN) * 10


def suggest(needs: dict[str, Decimal], allowance: Decimal) -> dict[str, Decimal]:
    """Splits the allowance by expected taxable income per bank (10 € steps, 10 % buffer, rest to the largest)."""
    needs = {k: max(ZERO, v) for k, v in needs.items()}
    if not needs:
        return {}
    want = {k: (v * Decimal("1.1") / 10).to_integral_value(rounding=ROUND_CEILING) * 10 for k, v in needs.items()}
    total = sum(want.values(), ZERO)
    if total <= allowance:
        out = dict(want)
    else:
        out = {k: _round_down10(allowance * v / total) for k, v in want.items()}
    rest = allowance - sum(out.values(), ZERO)
    if rest > 0:
        top = max(needs, key=lambda k: (needs[k], k))
        out[top] += rest
    return out


def _bank_label(names: list[str]) -> str:
    return sorted(names, key=lambda n: (-len(n), n))[0] if names else ""


def overview(db: Session, year: int, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    data = collect(db, today)
    settings = data.settings
    instruments: dict[int, Instrument] = {}
    result_units = []
    hints: list[dict[str, str]] = []
    for unit in data.units.values():
        rate = unit.rate
        own = [a for a in data.accounts if data.unit_of[a.id] == unit.key]
        capital = [a for a in own if a.kind in CAPITAL_KINDS]
        banks: dict[str, list[Account]] = defaultdict(list)
        names: dict[str, list[str]] = defaultdict(list)
        foreign: list[Account] = []
        for a in capital:
            if not withholds(a):
                foreign.append(a)
                continue
            key = data.institution[a.id].casefold()
            banks[key].append(a)
            names[key].append(data.institution[a.id])
        since, orders = effective_orders(db, unit.key, year)
        for o in orders:  # banks with an order but no account (yet)
            names[o.institution.casefold()].append(o.institution)
            banks.setdefault(o.institution.casefold(), [])
        bank_rows = []
        for key, accounts in banks.items():
            years = _bank_years(data, unit.key, key, accounts, max(year, today.year), today)
            e = years.get(year)
            if e is None:
                continue
            has_data = any(v for v in e["income"].values()) or e["order"] or any(v for v in (e.get("expected") or {}).values())
            if not has_data:
                continue
            proj = e.get("projected")
            row = {
                "institution": _bank_label(names[key]),
                "accounts": [{"id": a.id, "name": a.name} for a in accounts],
                "order": e["order"],
                "income": {k: money(v) for k, v in e["income"].items()},
                "expected": {k: money(v) for k, v in (e.get("expected") or {}).items()} or None,
                "pots_in": {k: money(v) for k, v in e["pots_in"].items()},
                "pots_out": {"stock": money(e["stock_pot"]), "other": money(e["other_pot"])},
                "taxable_before": money(e["taxable_before"]),
                "order_used": money(e["order_used"]),
                "taxable": money(e["taxable"]),
                "tax_estimate": money(e["taxable"] * rate),
                "withheld": money(e["income"]["withheld"]),
                "projected": {k: money(v) for k, v in proj.items()} if proj else None,
                "hints": [],
            }
            need = (proj or e)["taxable_before"]
            row["need"] = money(need)
            if year < today.year and e["income"]["withheld"] > 0 and e["order"] > e["order_used"]:
                row["hints"].append("Steuer einbehalten, obwohl der Auftrag nicht ausgeschöpft ist – prüf die Jahressteuerbescheinigung.")
            if proj and year == today.year and proj["taxable_before"] > e["order"]:
                row["hints"].append(f"Der Auftrag reicht voraussichtlich nicht: erwartet {money(proj['taxable_before'])} € steuerpflichtig.")
            bank_rows.append(row)
        bank_rows.sort(key=lambda r: (-r["order"], -r["need"], r["institution"].casefold()))
        if year >= today.year and any(r["need"] > r["order"] for r in bank_rows):
            for r in bank_rows:  # only worth moving if another bank needs more
                if r["order"] > 0 and r["need"] < r["order"] / 2:
                    r["hints"].append("Ein großer Teil des Auftrags bleibt voraussichtlich ungenutzt – woanders wird er gebraucht.")
        allowance = unit.allowance(year)
        orders_total = sum((r["order"] for r in bank_rows), ZERO)
        used = sum((r["order_used"] for r in bank_rows), ZERO)
        if year >= today.year:
            proposal = suggest({r["institution"]: r["need"] for r in bank_rows if r["need"] > 0}, allowance)
            for r in bank_rows:
                r["suggestion"] = proposal.get(r["institution"], ZERO)
        # Income at foreign accounts (no German withholding): goes into the tax return.
        f_income = _empty()
        for a in foreign:
            for i in data.per_account[a.id].items:
                if not i.forecast and i.date.year == year:
                    f_income[i.cat] += i.amount
        f_positive = f_income["interest"] + f_income["dividends"] + f_income["other_gains"] + f_income["stock_gains"] + f_income["vap"]
        f_net = max(ZERO, f_positive - f_income["other_losses"] - f_income["stock_losses"])
        f_credit_cap = money(f_income["dividends"] * FOREIGN_CREDIT_CAP)
        # Private sales (§ 23 EStG)
        private = sum((i.amount for a in own if a.kind in PRIVATE_SALE_KINDS for i in data.per_account[a.id].items if i.date.year == year), ZERO)
        taxable_banks = sum((r["taxable"] for r in bank_rows), ZERO)
        unused = max(ZERO, allowance - used)
        offset_banks = min(unused, taxable_banks)
        offset_foreign = min(unused - offset_banks, f_net)
        foreign_tax_due = max(ZERO, (f_net - offset_foreign) * rate - min(f_income["withheld"], f_credit_cap))
        refund = money(offset_banks * rate)
        loss_banks = [r for r in bank_rows if r["pots_out"]["other"] > 0 or r["pots_out"]["stock"] > 0]
        gain_banks = [r for r in bank_rows if r["taxable"] > 0]
        unit_hints = []
        if refund > 0:
            unit_hints.append(f"Bei den Banken bleiben {money(unused)} € Pauschbetrag ungenutzt, anderswo wurde Steuer fällig: über die Anlage KAP gibt es etwa {refund} € zurück.")
        if loss_banks and gain_banks and {r['institution'] for r in loss_banks} != {r['institution'] for r in gain_banks}:
            names_l = ", ".join(r["institution"] for r in loss_banks)
            unit_hints.append(
                f"Verluste bei {names_l} und steuerpflichtige Erträge bei einer anderen Bank: mit einer Verlustbescheinigung (bis 15.12. beantragen) lassen sie sich in der Steuererklärung verrechnen."
            )
        if f_positive:
            unit_hints.append("Erträge ohne deutschen Steuerabzug (z. B. STAK) gehören in die Anlage KAP; die ausländische Quellensteuer wird bis 15 % angerechnet.")
        if private:
            limit = private_sale_limit(year) * unit.persons
            unit_hints.append(
                f"Private Veräußerungsgewinne (Krypto, Edelmetall) innerhalb eines Jahres: {money(private)} € – Freigrenze {private_sale_limit(year)} € je Person"
                + (" (bis dahin steuerfrei)." if private <= limit else "; darüber ist der ganze Gewinn steuerpflichtig (Anlage SO).")
            )
        result_units.append(
            {
                "key": unit.key,
                "label": unit.label,
                "person_ids": unit.person_ids,
                "joint": unit.key == "joint",
                "church": unit.church,
                "rate": unit.rate.quantize(Decimal("0.00001")),
                "allowance": allowance,
                "orders_since": since,
                "orders_total": orders_total,
                "order_used": used,
                "unused": unused,
                "banks": bank_rows,
                "foreign": {
                    "accounts": [{"id": a.id, "name": a.name} for a in foreign],
                    "income": {k: money(v) for k, v in f_income.items()},
                    "net": money(f_net),
                    "allowance_used": money(offset_foreign),
                    "creditable": money(min(f_income["withheld"], f_credit_cap)),
                    "tax_due": money(foreign_tax_due),
                },
                "private_sales": money(private),
                "private_sale_limit": private_sale_limit(year),
                "refund_estimate": refund,
                "hints": unit_hints,
            }
        )
        hints.extend({"unit": unit.label, "text": h} for h in unit_hints)
    # Advance lump sums of the year (charged at the start of the next) and the funds involved.
    vap_rows = []
    for at in data.per_account.values():
        for row in at.vap_rows:
            if row["year"] == year:
                inst = instruments.setdefault(row["instrument_id"], data.ctx.instrument(row["instrument_id"]))
                unit = data.units[data.unit_of[at.account.id]]
                vap_rows.append(
                    {
                        **row,
                        "account": at.account.name,
                        "instrument": inst.name,
                        "isin": inst.isin,
                        "fund_type": fund_type(inst),
                        "unit": unit.label,
                        "institution": data.institution[at.account.id],
                        "tax_estimate": money(row["taxable"] * unit.rate),
                    }
                )
    vap_rows.sort(key=lambda r: (r["account"], r["instrument"]))
    return {
        "year": year,
        "today": today,
        "current": year == today.year,
        "base_rate": base_rate(settings, year),
        "allowance_single": allowance_single(year),
        "settings": settings,
        "units": result_units,
        "vap": {"year": year, "charged_on": date(year + 1, 1, 2), "base_rate": base_rate(settings, year), "rows": vap_rows, "total": sum((r["vap"] for r in vap_rows), ZERO), "taxable": sum((r["taxable"] for r in vap_rows), ZERO)},
        "harvest": harvest(data, today) if year == today.year else [],
        "funds": funds(db, data),
        "institutions": sorted({data.institution[a.id] for a in data.accounts if a.kind in CAPITAL_KINDS and withholds(a)}, key=str.casefold),
        "years": list(range(first_year(data, today), today.year + 2)),
        "fund_types": {k: v[0] for k, v in FUND_TYPES.items()},
    }


def first_year(data: Data, today: date) -> int:
    years = [i.date.year for at in data.per_account.values() for i in at.items if not i.forecast]
    return min(years) if years else today.year


def funds(db: Session, data: Data) -> list[dict[str, Any]]:
    """Investment funds held or traded in a capital account, with their (guessed) type for the partial exemption."""
    ids = set()
    for at in data.per_account.values():
        ids |= set(at.lots)
        ids |= {r["instrument_id"] for r in at.vap_rows}
    out = []
    for iid in ids:
        inst = data.ctx.instrument(iid)
        ft = fund_type(inst)
        if ft is None:
            continue
        stored = (inst.details or {}).get("fund_type") in FUND_TYPES
        out.append({"instrument_id": iid, "name": inst.name, "isin": inst.isin, "fund_type": ft, "guessed": not stored, "exemption": FUND_TYPES[ft][1]})
    out.sort(key=lambda f: f["name"].casefold())
    return out


def set_fund_type(db: Session, instrument_id: int, value: str | None) -> Instrument:
    inst = db.get(Instrument, instrument_id)
    if inst is None:
        raise LookupError("Wertpapier nicht gefunden")
    if inst.kind not in FUND_KINDS:
        raise ValueError("Teilfreistellung gibt es nur für ETFs und Fonds.")
    details = dict(inst.details or {})
    if value:
        if value not in FUND_TYPES:
            raise ValueError("Unbekannte Fondsart")
        details["fund_type"] = value
    else:
        details.pop("fund_type", None)
    inst.details = details
    db.commit()
    return inst


def harvest(data: Data, today: date) -> list[dict[str, Any]]:
    """How much gain could still be realized tax-free this year (FIFO, partial exemption, prior advance lump sums)."""
    out = []
    for unit in data.units.values():
        own = [a for a in data.accounts if data.unit_of[a.id] == unit.key and a.kind in ("depot",) and withholds(a) and not a.closed]
        by_bank: dict[str, list[Account]] = defaultdict(list)
        for a in own:
            by_bank[data.institution[a.id].casefold()].append(a)
        for key, accounts in by_bank.items():
            all_accounts = [a for a in data.accounts if data.unit_of[a.id] == unit.key and a.kind in CAPITAL_KINDS and withholds(a) and data.institution[a.id].casefold() == key]
            e = _bank_years(data, unit.key, key, all_accounts, today.year, today)[today.year]
            proj = e["projected"]
            free = (e["order"] - proj["order_used"]) + proj["other_pot"]
            if free < 1:
                continue
            positions = []
            for a in accounts:
                for iid, lots in data.per_account[a.id].lots.items():
                    inst = data.ctx.instrument(iid)
                    price = _eur_price(data.ctx, inst, today) if inst else None
                    if not lots or price is None:
                        continue
                    tf = exemption(inst)
                    stock = inst.kind == "stock"
                    budget = free
                    qty = gain = ZERO
                    for lot in lots:
                        if lot.quantity <= 0:
                            continue
                        per_unit = (price - lot.cost / lot.quantity - lot.vap / lot.quantity) * (1 - tf)
                        if per_unit <= 0:
                            qty += lot.quantity
                            gain += per_unit * lot.quantity
                            budget -= per_unit * lot.quantity
                            continue
                        take = min(lot.quantity, budget / per_unit)
                        take = take.quantize(Decimal("0.001"), rounding=ROUND_DOWN)
                        qty += take
                        gain += per_unit * take
                        budget -= per_unit * take
                        if take < lot.quantity:
                            break
                    held = sum((lot.quantity for lot in lots), ZERO)
                    if gain >= 1 and qty > 0:
                        positions.append(
                            {
                                "account_id": a.id,
                                "account": a.name,
                                "instrument_id": iid,
                                "instrument": inst.name,
                                "stock": stock,
                                "price": money(price),
                                "held": held,
                                "quantity": qty,
                                "proceeds": money(qty * price),
                                "taxable_gain": money(gain),
                                "all": qty >= held,
                            }
                        )
            if positions:
                positions.sort(key=lambda p: -p["taxable_gain"])
                usable = min(free, sum((p["taxable_gain"] for p in positions), ZERO))
                out.append({"unit": unit.label, "unit_key": unit.key, "institution": _bank_label([data.institution[a.id] for a in accounts]), "free": money(free), "tax_saved": money(usable * unit.rate), "positions": positions})
    return out


def export_csv(db: Session, year: int) -> str:
    """Yearly overview per bank for the tax return (Anlage KAP), German number format."""
    data = overview(db, year)

    def n(v: Any) -> str:
        return f"{Decimal(v):.2f}".replace(".", ",")

    head = [
        "Steuerpflichtige", "Bank", "Zinsen", "Dividenden/Ausschüttungen", "Aktiengewinne", "Aktienverluste", "Sonstige Gewinne",
        "Sonstige Verluste", "Vorabpauschale", "Verlusttopf Aktien (Ende)", "Verlusttopf sonstige (Ende)", "Freistellungsauftrag",
        "Pauschbetrag genutzt", "Steuerpflichtig", "Steuer geschätzt", "Steuer einbehalten",
    ]
    lines = [";".join(head)]
    for u in data["units"]:
        for r in u["banks"]:
            i = r["income"]
            lines.append(";".join([
                u["label"], r["institution"], n(i["interest"]), n(i["dividends"]), n(i["stock_gains"]), n(i["stock_losses"]), n(i["other_gains"]),
                n(i["other_losses"]), n(i["vap"]), n(r["pots_out"]["stock"]), n(r["pots_out"]["other"]), n(r["order"]), n(r["order_used"]),
                n(r["taxable"]), n(r["tax_estimate"]), n(r["withheld"]),
            ]))
        f = u["foreign"]
        if any(f["income"].values()):
            i = f["income"]
            lines.append(";".join([
                u["label"], "Ohne deutschen Steuerabzug", n(i["interest"]), n(i["dividends"]), n(i["stock_gains"]), n(i["stock_losses"]), n(i["other_gains"]),
                n(i["other_losses"]), n(i["vap"]), "", "", "", n(f["allowance_used"]), n(f["net"]), n(f["tax_due"]), n(i["withheld"]),
            ]))
    return "\r\n".join(lines) + "\r\n"
