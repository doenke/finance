"""Guesses the kind of a bank booking from its texts (used by CSV import, FinTS and data migrations)."""

import re
from decimal import Decimal

# Credit interest: "Zinsen für Guthaben", "Haben-Zins", "Habenzinsen", "Zinsgutschrift", "Zinszahlung" (Trade Republic) …
INTEREST = re.compile(r"zinsen f(ü|ue)r guthaben|haben-?zins|guthabenzins|zinsgutschrift|zinszahlung|zinsertrag|\binterest\b", re.IGNORECASE)

# Withheld capital income tax: "Kapitalertragsteuer", "KapESt", "Abgeltungsteuer", "Solidaritätszuschlag" next to one
# of them, "Kirchensteuer auf KapESt" … Plain "Steuer" (car tax, income tax prepayments) is deliberately not enough.
CAPITAL_TAX = re.compile(r"kapitalertr(a|ä)gs?steuer|kap\.?\s?est\b|abgeltung(s)?steuer|zinsabschlag", re.IGNORECASE)


def is_capital_tax(*texts: str) -> bool:
    return bool(CAPITAL_TAX.search(" ".join(t or "" for t in texts)))


def guess_kind(counterparty: str, purpose: str, amount: Decimal, posting_text: str = "") -> str:
    """'interest' for credited interest, 'tax' for withheld (or refunded) capital income tax, else 'other'.

    Debits are never interest income.
    """
    if is_capital_tax(counterparty, purpose, posting_text):
        return "tax"
    if amount <= 0:
        return "other"
    if "zins" in (posting_text or "").lower():
        return "interest"
    if INTEREST.search(f"{counterparty or ''} {purpose or ''}"):
        return "interest"
    return "other"
