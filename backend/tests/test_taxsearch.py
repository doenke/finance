"""MCP tools for the tax return: booking search, candidates by topic, capital income item by item."""

from datetime import date
from decimal import Decimal as D

import pytest

from finanzen.mcp.server import ToolError, t_get_tax_relevant_transactions, t_list_capital_income, t_search_transactions
from finanzen.models import Account, Category, Transaction, User

from .conftest import login
from .test_mcp import connect, tool
from .test_tax import _setup


@pytest.fixture
def ctx(client):
    login(client, "Anna")
    login(client, "Ben")
    with client.app.state.sessionmaker() as db:
        giro = Account(name="Giro", kind="giro", asset_class="cash", details={})
        spar = Account(name="Sparen", kind="tagesgeld", asset_class="cash", details={})
        riester = Account(name="Riester", kind="altersvorsorge", asset_class="pension", details={"product": "riester"})
        db.add_all([giro, spar, riester])
        db.flush()
        internal = db.query(Category).filter_by(kind="internal").first()
        fees = db.query(Category).filter_by(name="Steuern & Gebühren").one()

        def tx(day, amount, cp, purpose="", account=giro, **kw):
            db.add(Transaction(account_id=account.id, booking_date=day, amount=D(amount), counterparty=cp, purpose=purpose, **kw))

        tx(date(2026, 1, 5), "-50", "UNICEF Deutschland", "Spende 100% Kinder")
        tx(date(2026, 1, 6), "-80", "Müller GmbH", "Rechnung 4711 Heizungsbau, Lohnanteil 40 EUR")
        tx(date(2026, 2, 1), "-312.40", "Finanzkasse Aachen", "Einkommensteuer 2024", category_id=fees.id)
        tx(date(2026, 2, 3), "120", "Finanzkasse Aachen", "Einkommensteuer 2025 Erstattung")
        tx(date(2026, 3, 1), "-500", "Anna", "Rücklage Steuerberater", category_id=internal.id)
        tx(date(2026, 3, 2), "-9.99", "Kaufhaus", "Markita Kissen")  # "kita" within a word
        tx(date(2025, 12, 30), "-25", "UNICEF Deutschland", "Spende")
        tx(date(2026, 4, 1), "-160", "", "Beitrag", account=riester, kind="contribution")
        db.commit()
        yield db, db.query(User).first(), giro


def test_search(ctx):
    db, user, giro = ctx
    out = t_search_transactions(db, user, {"query": "spende unicef"})
    assert (out["total"], out["sum_out"], out["sum_in"], out["next_offset"]) == (2, D("-75.00"), D("0"), None)
    assert out["transactions"][0]["date"] == date(2026, 1, 5) and out["transactions"][0]["account"] == "Giro"
    assert t_search_transactions(db, user, {"query": "unicef", "year": 2026})["total"] == 1
    assert t_search_transactions(db, user, {"any_of": ["spende", "einkommensteuer"], "year": 2026})["total"] == 3
    assert t_search_transactions(db, user, {"query": "100%"})["total"] == 1  # no wildcard
    assert t_search_transactions(db, user, {"category": "Steuern & Gebühren"})["transactions"][0]["category"] == "Steuern & Gebühren"
    assert t_search_transactions(db, user, {"category": "ohne", "year": 2026, "direction": "out", "account_id": giro.id})["total"] == 3
    assert t_search_transactions(db, user, {"amount_min": 100, "amount_max": "320", "direction": "out", "account_id": giro.id})["total"] == 1
    page = t_search_transactions(db, user, {"account_id": giro.id, "limit": 3})
    assert page["total"] == 7 and page["next_offset"] == 3
    last = t_search_transactions(db, user, {"account_id": giro.id, "limit": 5, "offset": 5})
    assert len(last["transactions"]) == 2 and last["next_offset"] is None
    with pytest.raises(ToolError):
        t_search_transactions(db, user, {"account_id": 9999})


def test_tax_topics_and_gaps(ctx):
    db, user, _ = ctx
    out = t_get_tax_relevant_transactions(db, user, {"year": 2026})
    topics = {t["topic"]: t for t in out["topics"]}
    assert topics["donations"]["count"] == 1 and topics["donations"]["transactions"][0]["matched"] == "unicef"
    assert topics["household_services"]["sum_out"] == D("-80.00")
    assert (topics["tax_payments"]["sum_out"], topics["tax_payments"]["sum_in"]) == (D("-312.40"), D("120.00"))
    assert topics["retirement"]["transactions"][0]["product"] == "riester"
    assert topics["tax_advice"]["count"] == 0  # internal transfer
    assert topics["childcare"]["count"] == 0
    past = {c["account"]: c for c in t_get_tax_relevant_transactions(db, user, {"year": 2025})["coverage"]}
    assert past["Giro"]["months_without_transactions"] == list(range(1, 12)) and past["Sparen"]["transactions"] == 0
    only = t_get_tax_relevant_transactions(db, user, {"year": 2026, "topics": ["donations"]})
    assert [t["topic"] for t in only["topics"]] == ["donations"]
    for bad in ({"year": 2026, "topics": ["x"]}, {"year": 1800}):
        with pytest.raises(ToolError):
            t_get_tax_relevant_transactions(db, user, bad)


def test_capital_income_items_add_up_to_the_overview(client):
    from finanzen.services import tax

    login(client, "Anna")
    login(client, "Ben")
    with client.app.state.sessionmaker() as db:
        _setup(db)
        out = t_list_capital_income(db, db.query(User).first(), {"year": 2025})
        overview = tax.overview(db, 2025)
        for cat in ("interest", "dividends", "stock_losses", "withheld"):
            total = sum(sum((b["income"][cat] for b in u["banks"]), D(0)) + u["foreign"]["income"][cat] for u in overview["units"])
            assert out["sums"][cat] == total, cat
        loss = next(i for i in out["items"] if i["category"] == "stock_losses")
        assert (loss["amount"], loss["instrument"]["isin"], loss["institution"]) == (D("202.00"), "DE0000000001", "Trade Republic")


def test_over_mcp(client):
    tokens, _ = connect(client)
    err, out = tool(client, tokens["access_token"], "get_tax_relevant_transactions", {"year": 2026})
    assert not err and out["topics"]
    err, out = tool(client, tokens["access_token"], "search_transactions", {"query": "x"})
    assert not err and out["total"] == 0
    err, out = tool(client, tokens["access_token"], "list_capital_income", {"year": 2026})
    assert not err and out["items"] == []
