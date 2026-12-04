"""Pension statements: history per contract and the import of the Digitale Rentenübersicht (CSV export).

The export of rentenuebersicht.de ("Vorsorgeansprüche exportieren") has one row per contract with German numbers
and dates. Per row we keep a statement in details.statements (the newest sets expected/current pension and
payout start) and, where the provider states one, the capital at the reference date as a valuation.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import cache, kinds
from ..models import Account, AccountOwner, Person, Valuation
from .retirement import PRODUCT_LABELS

SOURCE = "Digitale Rentenübersicht"
CENT = Decimal("0.01")
STATEMENT_KEYS = ("projected", "current", "guaranteed", "projected_adjusted", "reduced_earning_capacity", "lump_sum", "guaranteed_capital", "capital")

# required columns: recognizes the file
_REQUIRED = ("Unternehmensbezeichnung", "Produktart", "Stichtag Wertangaben")


def save_statement(db: Session, account: Account, entry: dict) -> dict:
    """Adds or merges a statement (same date: newer values win) and updates the current figures. No commit."""
    details = dict(account.details or {})
    history = list(details.get("statements", []))
    old = next((h for h in history if h.get("date") == entry["date"]), None)
    if old is not None:
        history.remove(old)
        note = old.get("note") or entry.get("note")
        entry = {**old, **entry}
        if note:
            entry["note"] = note
    history.append(entry)
    history.sort(key=lambda h: h["date"])
    details["statements"] = history
    if history[-1] is entry:  # only the newest statement sets the current figures
        if entry.get("projected"):
            details["expected_pension"] = entry["projected"]
        if entry.get("current"):
            details["current_pension"] = entry["current"]
        if entry.get("payout_start"):
            details["payout_start"] = entry["payout_start"]
        details["info_date"] = entry["date"]
    account.details = details
    return details


# --- Digitale Rentenübersicht ---------------------------------------------------------------------------------


@dataclass
class Row:
    line: int
    company: str
    institution: str
    contract_no: str
    product_type: str
    product_name: str
    product: str
    on: date | None
    payout_start: date | None
    values: dict[str, Decimal] = field(default_factory=dict)
    capital: Decimal | None = None  # current capital (Stand Kapital) -> valuation
    note: str = ""
    error: str = ""


def _num(text: str) -> Decimal | None:
    t = (text or "").strip().replace("€", "").replace(" ", "")
    if not t:
        return None
    try:
        return Decimal(t.replace(".", "").replace(",", ".")).quantize(CENT)
    except InvalidOperation:
        return None


def _date(text: str) -> date | None:
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*", text or "")
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    try:
        return date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None


def product_of(product_type: str, name: str = "") -> str:
    """Maps the Produktart of the overview to our contract products."""
    t = f"{product_type} {name}".lower()
    if "gesetzliche renten" in t or "regelaltersrente" in t:
        return "gesetzlich"
    if "riester" in t:
        return "riester"
    if "basis-rente" in t or "basisrente" in t or "rürup" in t or "ruerup" in t or re.search(r"10\s*abs(atz|\.)?\s*1\s*nr\.?\s*2", t):
        return "ruerup"
    if re.search(r"betrieb|direktversicherung|pensionskasse|pensionsfonds|unterstützungskasse|direktzusage|zusatzversorgung|öffentlichen dienst|\bvbl\b", t):
        return "bav"
    if "bauspar" in t:
        return "bauspar"
    if "lebensversicherung" in t and "rente" not in t:
        return "leben"
    if "altersvorsorge" in t or "rente" in t:
        return "rente"
    return "other"


def is_overview(text: str) -> bool:
    head = text.lstrip("﻿").split("\n", 1)[0]
    return all(c in head for c in _REQUIRED)


def parse_overview(text: str) -> list[Row]:
    text = text.lstrip("﻿")
    if not is_overview(text):
        raise ValueError("Das ist kein Export der Digitalen Rentenübersicht (Spalten „Unternehmensbezeichnung“, „Produktart“, „Stichtag Wertangaben“ fehlen).")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    rows: list[Row] = []
    for i, r in enumerate(reader, start=2):
        g = lambda k: (r.get(k) or "").strip()  # noqa: E731
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue
        product_type, product_name = g("Produktart"), g("Produktbezeichnung")
        product = product_of(product_type, product_name)
        interval = g("Intervall Rentenangabe").lower()
        factor = Decimal(1) / 12 if "jahr" in interval else Decimal(1)

        def pension(key: str) -> Decimal | None:
            v = _num(g(key))
            return (v * factor).quantize(CENT) if v else None

        guaranteed = pension("Garantiert erreichbare Rente")
        forecast = pension("Prognostiziert erreichbare Rente")
        values: dict[str, Decimal] = {}
        if product == "gesetzlich":
            # DRV: the guaranteed figure is the projection without future pension increases (as in the
            # Renteninformation); the forecast assumes increases and is kept for information only.
            if guaranteed:
                values["projected"] = guaranteed
            if forecast:
                values["projected_adjusted"] = forecast
        else:
            if forecast or guaranteed:
                values["projected"] = forecast or guaranteed
            if guaranteed:
                values["guaranteed"] = guaranteed
        current = pension("Garantiert erreichte Rente") or pension("Prognostiziert erreichte Rente")
        if current:
            values["current"] = current
        lump = _num(g("Prognostiziert erreichbarer Einmalbetrag")) or _num(g("Garantiert erreichbarer Einmalbetrag"))
        if lump:
            values["lump_sum"] = lump
        gcap = _num(g("Garantiert erreichter Kapitalwert"))
        if gcap:
            values["guaranteed_capital"] = gcap
        capital = _num(g("Stand Kapital")) or None
        if capital:
            values["capital"] = capital
        on = _date(g("Stichtag Wertangaben"))
        row = Row(
            line=i,
            company=g("Unternehmensbezeichnung"),
            institution=g("Bezeichnung der Gesellschaft / Marke / Firma") or g("Unternehmensbezeichnung"),
            contract_no=g("Aktenzeichen / Ordnungsbegriff"),
            product_type=product_type,
            product_name=product_name,
            product=product,
            on=on,
            payout_start=_date(g("Leistungsbeginn Rente")) or _date(g("Leistungsbeginn Einmalbetrag")),
            values=values,
            capital=capital if product != "gesetzlich" else None,
        )
        parts = [f"{SOURCE}, Stand {on.strftime('%d.%m.%Y')}" if on else SOURCE]
        if product_name:
            parts.append(product_name)
        if values.get("projected_adjusted"):
            parts.append(f"mit Rentenanpassungen {_money(values['projected_adjusted'])}")
        if values.get("lump_sum"):
            parts.append(f"Einmalbetrag {_money(values['lump_sum'])}")
        if values.get("guaranteed_capital"):
            parts.append(f"garantiertes Kapital {_money(values['guaranteed_capital'])}")
        row.note = " · ".join(parts)
        if on is None:
            row.error = "Stichtag fehlt"
        elif not (values.get("projected") or values.get("current") or capital):
            row.error = "Keine Werte"
        rows.append(row)
    if not rows:
        raise ValueError("Die Datei enthält keine Verträge.")
    return rows


def _money(v: Decimal) -> str:
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


def _alnum(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (text or "").lower())


def _words(text: str) -> set[str]:
    generic = {"ag", "se", "gmbh", "deutschland", "deutsche", "lebensversicherung", "versicherung", "bank", "girozentrale", "und", "der", "die"}
    return {w for w in re.findall(r"[a-zäöüß0-9]{3,}", (text or "").lower()) if w not in generic}


def _contract_match(a: str, b: str) -> bool:
    """Same contract number, ignoring separators; one may contain the other (e.g. depot number in a longer reference)."""
    a, b = _alnum(a), _alnum(b)
    if len(a) < 6 or len(b) < 6:
        return False
    if a == b or a in b or b in a:
        return True
    da, db_ = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return min(len(da), len(db_)) >= 8 and (da in db_ or db_ in da)


def _score(account: Account, row: Row) -> int:
    d = account.details or {}
    if row.contract_no and _contract_match(d.get("contract_no") or "", row.contract_no):
        return 100
    same_product = d.get("product") == row.product
    if same_product and row.product == "gesetzlich":
        return 50
    company = _words(f"{row.company} {row.institution}")
    own = _words(f"{account.name} {account.institution}")
    # "DekaBank" ~ "Deka", "HDI" = "HDI"
    shared = any(a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a))) for a in company for b in own)
    if not shared:
        return 0
    if d.get("product") not in (None, "", "other") and not same_product:
        return 0  # another kind of contract at the same company
    if d.get("contract_no") and row.contract_no:
        return 0  # a different contract number is another contract
    return 20 + (10 if same_product else 0)


def match(db: Session, person_id: int, rows: list[Row]) -> list[int | None]:
    """Suggests an existing contract of the person for each row (None: create a new one)."""
    accounts = [
        a
        for a in db.scalars(select(Account).where(Account.kind == "altersvorsorge", Account.closed.is_(False))).all()
        if any(o.person_id == person_id for o in a.owners)
    ]
    pairs = sorted(((_score(a, r), i, a.id) for i, r in enumerate(rows) for a in accounts), reverse=True)
    out: list[int | None] = [None] * len(rows)
    used: set[int] = set()
    for score, i, aid in pairs:
        if score < 20 or out[i] is not None or aid in used:
            continue
        out[i] = aid
        used.add(aid)
    return out


def default_name(row: Row, person: str) -> str:
    if row.product == "gesetzlich":
        return f"Gesetzliche Rente {person}"
    brand = (row.institution or row.company).split()[0] if (row.institution or row.company) else ""
    label = PRODUCT_LABELS.get(row.product, "Vorsorge")
    if row.product == "rente":
        label = "Privatrente"
    return f"{brand} {label}".strip()[:120]


def row_out(row: Row) -> dict:
    return {
        "line": row.line,
        "company": row.company,
        "institution": row.institution,
        "contract_no": row.contract_no,
        "product_type": row.product_type,
        "product_name": row.product_name,
        "product": row.product,
        "product_label": PRODUCT_LABELS.get(row.product, row.product),
        "date": row.on,
        "payout_start": row.payout_start,
        "projected": row.values.get("projected"),
        "current": row.values.get("current"),
        "capital": row.capital,
        "note": row.note,
        "error": row.error,
    }


def preview(db: Session, text: str, person_id: int) -> dict:
    person = db.get(Person, person_id)
    if person is None:
        raise LookupError("Person nicht gefunden")
    rows = parse_overview(text)
    suggestion = match(db, person_id, rows)
    out = []
    for row, aid in zip(rows, suggestion):
        item = row_out(row)
        item["account_id"] = aid
        item["name"] = default_name(row, person.name)
        if aid is not None:
            a = db.get(Account, aid)
            info = (a.details or {}).get("info_date")
            item["newer_exists"] = bool(info and row.on and info > row.on.isoformat())
        out.append(item)
    return {"person_id": person_id, "rows": out}


def commit(db: Session, text: str, person_id: int, choices: dict[int, dict]) -> dict:
    """choices: line -> {"account_id": id | None (new) , "skip": bool, "name": str}. Rows without a choice use the suggestion."""
    person = db.get(Person, person_id)
    if person is None:
        raise LookupError("Person nicht gefunden")
    rows = parse_overview(text)
    suggestion = match(db, person_id, rows)
    result = {"updated": 0, "created": 0, "skipped": 0, "valuations": 0, "accounts": []}
    for row, suggested in zip(rows, suggestion):
        choice = choices.get(row.line, {"account_id": suggested})
        if choice.get("skip") or row.error:
            result["skipped"] += 1
            continue
        aid = choice.get("account_id")
        if aid is not None:
            account = db.get(Account, int(aid))
            if account is None or account.kind != "altersvorsorge":
                raise ValueError(f"Zeile {row.line}: Vertrag nicht gefunden")
            result["updated"] += 1
        else:
            account = Account(
                name=(choice.get("name") or default_name(row, person.name)).strip()[:120],
                kind="altersvorsorge",
                asset_class=kinds.KINDS["altersvorsorge"].asset_class,
                institution=row.institution[:120],
                details={"product": row.product},
            )
            account.owners = [AccountOwner(person_id=person_id, share=Decimal(1))]
            db.add(account)
            db.flush()
            result["created"] += 1
        details = dict(account.details or {})
        details.setdefault("product", row.product)
        if row.contract_no and not details.get("contract_no"):
            details["contract_no"] = row.contract_no[:120]
        account.details = details
        entry: dict = {"date": row.on.isoformat(), "source": "rentenuebersicht"}
        for key in STATEMENT_KEYS:
            if row.values.get(key) is not None:
                entry[key] = str(row.values[key])
        if row.payout_start:
            entry["payout_start"] = row.payout_start.isoformat()
        entry["note"] = row.note[:500]
        save_statement(db, account, entry)
        if row.capital is not None and row.capital > 0:
            v = db.scalar(select(Valuation).where(Valuation.account_id == account.id, Valuation.date == row.on))
            if v is None:
                db.add(Valuation(account_id=account.id, date=row.on, value=row.capital, note=f"{SOURCE}: Stand Kapital"))
                result["valuations"] += 1
            elif v.value != row.capital:
                v.value = row.capital
                v.note = f"{SOURCE}: Stand Kapital"
                result["valuations"] += 1
        result["accounts"].append({"account_id": account.id, "name": account.name})
    db.commit()
    cache.bump()
    return result
