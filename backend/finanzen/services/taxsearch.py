"""Bookings for the tax return: search over all accounts, candidates by topic, capital income item by item.

The topics are found by keywords and are only candidates: whether and where something is deductible is
decided by the person (or the assistant together with them), not here.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import kinds
from ..models import Account, Category, Transaction
from . import tax

PURPOSE_MAX = 500
ZERO = Decimal("0")


@dataclass(frozen=True)
class Topic:
    key: str
    label: str
    direction: str  # in | out | any
    keywords: tuple[str, ...]  # start of a word, case-insensitive


# The first matching topic wins, so the specific ones come first.
TOPICS = (
    Topic("tax_payments", "Steuerzahlungen und Erstattungen", "any", ("finanzamt", "finanzkasse", "einkommensteuer", "kirchensteuer", "steuererstattung", "solidaritätszuschlag")),
    Topic("tax_advice", "Steuerberatung und Steuersoftware", "out", ("steuerberat", "lohnsteuerhilfe", "steuererklärung", "wiso", "taxfix", "smartsteuer", "buhl data", "steuersparerklärung")),
    Topic("donations", "Spenden und Mitgliedsbeiträge", "out", ("spende", "unicef", "greenpeace", "ärzte ohne grenzen", "aerzte ohne grenzen", "misereor", "brot für die welt", "caritas", "rotes kreuz", "drk", "wwf", "nabu", "sos-kinderdorf", "sos kinderdorf", "wikimedia", "förderverein", "foerderverein", "mitgliedsbeitrag", "welthungerhilfe", "johanniter", "malteser")),
    Topic("work", "Beruf: Gewerkschaft, Fortbildung, Arbeitsmittel", "out", ("gewerkschaft", "ver.di", "ig metall", "berufsverband", "kammerbeitrag", "fortbildung", "weiterbildung", "seminar", "lehrgang", "fachbuch", "fachliteratur", "bewerbung")),
    Topic("retirement", "Altersvorsorge (Riester, Basisrente, Rentenversicherung)", "out", ("riester", "rürup", "ruerup", "basisrente", "bonusrente", "altersvorsorge", "rentenversicherung", "versorgungswerk", "lebensversicherung")),
    Topic("insurance", "Versicherungen", "out", ("krankenversicherung", "krankenkasse", "pflegeversicherung", "zahnzusatz", "haftpflicht", "unfallversicherung", "berufsunfähigkeit", "berufsunfaehigkeit", "kfz-versicherung", "risikoleben", "rechtsschutz", "versicherung", "vers.-", "huk", "allianz", "axa", "debeka", "devk", "ergo", "gothaer", "provinzial", "signal iduna", "barmenia", "hansemerkur", "hanse merkur", "generali", "hdi")),
    Topic("childcare", "Kinderbetreuung und Schule", "out", ("kita", "kindertages", "kindergarten", "tagesmutter", "tagespflege", "kinderbetreuung", "elternbeitrag", "elternbeiträge", "ogs", "schulgeld", "ferienbetreuung")),
    Topic("household_services", "Handwerker und haushaltsnahe Dienste", "out", ("handwerk", "schornstein", "kaminkehrer", "bezirksschornstein", "heizungsbau", "sanitär", "sanitaer", "elektrotechnik", "elektroinstallation", "elektriker", "elektro ", "malermeister", "malerbetrieb", "dachdecker", "schreinerei", "tischlerei", "installateur", "gartenbau", "gartenpflege", "landschaftsbau", "gebäudereinigung", "gebaeudereinigung", "fensterreinigung", "reinigungsservice", "haushaltshilfe", "minijob", "winterdienst", "umzug", "wartung", "schlüsseldienst")),
    Topic("medical", "Krankheitskosten", "out", ("apotheke", "arzt", "zahnarzt", "zahnärzt", "arztpraxis", "facharzt", "praxis", "klinik", "krankenhaus", "physiotherap", "optik", "hörgeräte", "pvs", "privatärztlich", "pflegedienst", "pflegeheim")),
    Topic("property", "Immobilie: Grundbesitzabgaben, Kredit, Hausgeld", "out", ("grundsteuer", "grundbesitz", "hausgeld", "hausverwaltung", "wohngebäude", "wohngebaeude", "baufinanzierung", "immobilienkredit")),
    Topic("rent", "Mieteinnahmen", "in", ("miete", "mieteinnahme", "kaltmiete", "warmmiete", "nebenkosten")),
    Topic("salary", "Gehalt, Rente und Lohnersatz", "in", ("gehalt", "lohn", "bezüge", "bezuege", "besoldung", "rente", "elterngeld", "krankengeld", "mutterschaftsgeld", "arbeitslosengeld", "kurzarbeitergeld", "kindergeld", "familienkasse", "bundesagentur für arbeit", "honorar")),
)
TOPIC_KEYS = [t.key for t in TOPICS]
_PATTERNS = {t.key: re.compile(r"(?<![a-zäöüß])(" + "|".join(re.escape(k) for k in t.keywords) + ")", re.I) for t in TOPICS}


def _row(t: Transaction, accounts: dict[int, Account], categories: dict[int, Category]) -> dict[str, Any]:
    category = categories.get(t.category_id) if t.category_id else None
    return {
        "id": t.id,
        "date": t.booking_date,
        "amount": t.amount,
        "account_id": t.account_id,
        "account": accounts[t.account_id].name,
        "counterparty": t.counterparty,
        "purpose": (t.purpose or "")[:PURPOSE_MAX],
        "kind": t.kind,
        "category": category.name if category else None,
    }


def _maps(db: Session) -> tuple[dict[int, Account], dict[int, Category]]:
    return {a.id: a for a in db.scalars(select(Account)).all()}, {c.id: c for c in db.scalars(select(Category)).all()}


def search(
    db: Session,
    *,
    any_of: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    account_id: int | None = None,
    category_id: int | None = None,
    uncategorized: bool = False,
    kind: str | None = None,
    direction: str = "any",
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """Bookings of all accounts, newest first. A search text matches if all its words occur in payee or purpose."""
    where = []
    texts = []
    for text in any_of or []:
        words = text.split()
        if words:
            combined = Transaction.counterparty + " " + Transaction.purpose
            texts.append(and_(*[combined.icontains(w, autoescape=True) for w in words]))
    if texts:
        where.append(or_(*texts))
    if start:
        where.append(Transaction.booking_date >= start)
    if end:
        where.append(Transaction.booking_date <= end)
    if account_id is not None:
        where.append(Transaction.account_id == account_id)
    if category_id is not None:
        where.append(Transaction.category_id == category_id)
    if uncategorized:
        where.append(Transaction.category_id.is_(None))
    if kind:
        where.append(Transaction.kind == kind)
    if direction == "in":
        where.append(Transaction.amount > 0)
    elif direction == "out":
        where.append(Transaction.amount < 0)
    if amount_min is not None:
        where.append(func.abs(Transaction.amount) >= amount_min)
    if amount_max is not None:
        where.append(func.abs(Transaction.amount) <= amount_max)
    count, incoming, outgoing = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(Transaction.amount).filter(Transaction.amount > 0), ZERO),
            func.coalesce(func.sum(Transaction.amount).filter(Transaction.amount < 0), ZERO),
        ).where(*where)
    ).one()
    rows = db.scalars(select(Transaction).where(*where).order_by(Transaction.booking_date.desc(), Transaction.id.desc()).limit(limit).offset(offset)).all()
    accounts, categories = _maps(db)
    return {
        "total": count,
        "sum_in": incoming,
        "sum_out": outgoing,
        "offset": offset,
        "next_offset": offset + len(rows) if offset + len(rows) < count else None,
        "transactions": [_row(t, accounts, categories) for t in rows],
    }


def candidates(db: Session, year: int, topics: list[str] | None = None) -> dict[str, Any]:
    """Bookings of a year that may matter for the tax return, by topic, and which months each account covers."""
    accounts, categories = _maps(db)
    start, end = date(year, 1, 1), date(year, 12, 31)
    wanted = [t for t in TOPICS if not topics or t.key in topics]
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    coverage: dict[int, dict[str, Any]] = {}
    rows = db.scalars(select(Transaction).where(Transaction.booking_date >= start, Transaction.booking_date <= end).order_by(Transaction.booking_date, Transaction.id)).all()
    for t in rows:
        account = accounts[t.account_id]
        if kinds.KINDS[account.kind].mode == kinds.CASH:
            c = coverage.setdefault(t.account_id, {"months": set(), "count": 0})
            c["months"].add(t.booking_date.month)
            c["count"] += 1
        category = categories.get(t.category_id) if t.category_id else None
        if t.amount == 0 or t.kind == "transfer" or t.transfer_account_id or (category and category.kind == "internal"):
            continue
        if account.kind == "altersvorsorge":
            # entered at the contract itself; the same payment may be on a bank account as well
            if t.kind == "contribution":
                found["retirement"].append({**_row(t, accounts, categories), "matched": "Beitrag am Vertrag", "product": (account.details or {}).get("product")})
            continue
        text = f"{t.counterparty or ''} {t.purpose or ''}"
        direction = "in" if t.amount > 0 else "out"
        for topic in TOPICS:
            if topic.direction not in ("any", direction):
                continue
            match = _PATTERNS[topic.key].search(text)
            if match:
                found[topic.key].append({**_row(t, accounts, categories), "matched": match.group(1).strip().lower()})
                break
    cash = [a for a in accounts.values() if kinds.KINDS[a.kind].mode == kinds.CASH and not (a.closed and a.id not in coverage)]
    last_month = 12 if year < date.today().year else date.today().month if year == date.today().year else 0
    return {
        "year": year,
        "note": "Kandidaten nach Stichwörtern, keine Steuerberatung. Treffer prüfen; Fehlendes mit search_transactions suchen. Beiträge am Vertrag können zusätzlich als Bankbuchung auftauchen – nicht doppelt zählen.",
        "topics": [
            {
                "topic": t.key,
                "label": t.label,
                "count": len(found[t.key]),
                "sum_in": sum((r["amount"] for r in found[t.key] if r["amount"] > 0), ZERO),
                "sum_out": sum((r["amount"] for r in found[t.key] if r["amount"] < 0), ZERO),
                "transactions": found[t.key],
            }
            for t in wanted
        ],
        "coverage": [
            {
                "account_id": a.id,
                "account": a.name,
                "transactions": coverage.get(a.id, {}).get("count", 0),
                "months_without_transactions": [m for m in range(1, last_month + 1) if m not in coverage.get(a.id, {}).get("months", set())],
            }
            for a in sorted(cash, key=lambda a: a.name)
        ],
    }


CAPITAL_LABELS = {
    "interest": "Zinsen",
    "dividends": "Dividenden/Ausschüttungen",
    "stock_gains": "Aktiengewinne",
    "stock_losses": "Aktienverluste",
    "other_gains": "Sonstige Gewinne",
    "other_losses": "Sonstige Verluste",
    "vap": "Vorabpauschale",
    "withheld": "Einbehaltene Steuer",
    "private_gain": "Privates Veräußerungsgeschäft (§ 23 EStG)",
}


def capital_income(db: Session, year: int) -> dict[str, Any]:
    """The single items behind the yearly tax overview; amounts after partial exemption, as used there."""
    data = tax.collect(db)
    items = []
    for a in data.accounts:
        at = data.per_account.get(a.id)
        for i in at.items if at else []:
            if i.date.year != year:
                continue
            inst = data.ctx.instrument(i.instrument_id) if i.instrument_id else None
            items.append(
                {
                    "date": i.date,
                    "category": i.cat,
                    "label": CAPITAL_LABELS[i.cat],
                    "amount": i.amount,
                    "forecast": i.forecast,
                    "account_id": a.id,
                    "account": a.name,
                    "institution": data.institution[a.id],
                    "taxpayer": data.units[data.unit_of[a.id]].label,
                    "german_withholding": tax.withholds(a),
                    "instrument": {"name": inst.name, "isin": inst.isin} if inst else None,
                    "text": i.text[:PURPOSE_MAX],
                }
            )
    items.sort(key=lambda i: (i["date"], i["account"]))
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for i in items:
        if not i["forecast"]:
            sums[i["category"]] += i["amount"]
    return {
        "year": year,
        "note": "Steuerpflichtige Beträge nach Teilfreistellung, Verluste positiv in eigener Art. Schätzung aus den Buchungen; maßgeblich ist die Steuerbescheinigung der Bank.",
        "sums": dict(sums),
        "items": items,
    }
