"""Missing depot buys taken from the settlement on the cash account."""

from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from finanzen.models import Account, Bank, BankLogin, Instrument, Price, Trade, Transaction, User
from finanzen.services import fints_sync
from finanzen.services.dedupe import remove_fints_duplicates

from .conftest import login

ORIGIN = {"Origin": "https://finanzen.example.org"}
ISIN = "LU0629459743"
DAY = date.today() - timedelta(days=6)


def purpose(day=DAY, order="000003057320100", tail=f"ISIN {ISIN} Ihr Wertpapier-Spa"):
    return f"Depot 0500000000 Wertp.Abrechn. {day:%d.%m.%Y} {order} WKN A1JA1R Gesch.Art KV UBSMSCIWLDSOCRES DLD {tail}"


@pytest.fixture
def depot(client):
    """A depot with one savings plan buy (300 + 1.50 fees); the bank has 1.619 pieces more than we do."""
    login(client)
    with client.app.state.sessionmaker() as db:
        bank = Bank(name="DKB", blz="12030000", server_url="https://fints.example.org")
        db.add(bank)
        db.flush()
        bl = BankLogin(bank_id=bank.id, user_id=db.query(User).first().id, username="x")
        db.add(bl)
        db.flush()
        giro = Account(name="Giro", kind="giro", asset_class="cash", details={}, bank_login_id=bl.id)
        acc = Account(name="Depot", kind="depot", asset_class="stocks", details={}, bank_login_id=bl.id)
        inst = Instrument(kind="etf", name="UBS World SRI", isin=ISIN, currency="EUR", price_source="auto", details={})
        db.add_all([giro, acc, inst])
        db.flush()
        last = DAY - timedelta(days=31)
        db.add(Price(instrument_id=inst.id, date=DAY, close=D("185.10"), source="onvista"))
        db.add(Trade(account_id=acc.id, instrument_id=inst.id, date=last, type="buy", quantity=D("1.6964"), price=D("176.84"), amount=D("300"), fees=D("1.50"), note="Ordernr. 2164511100"))
        # last month's settlement, there twice (CSV and FinTS)
        for shift in (0, 4):
            db.add(Transaction(account_id=giro.id, booking_date=last + timedelta(days=shift), amount=D("-301.50"), purpose=purpose(last, "000002164511100")))
        db.commit()
        yield SimpleNamespace(client=client, db=db, giro=giro, acc=acc, inst=inst)


def book(d, text, amount="-301.50"):
    d.db.add(Transaction(account_id=d.giro.id, booking_date=DAY + timedelta(days=2), amount=D(amount), counterparty="DKB AG", purpose=text))
    d.db.commit()


def sync(d, pieces="3.3154"):
    holding = SimpleNamespace(ISIN=ISIN, name="UBS", market_value=D("185.64"), valuation_date=date.today(), pieces=D(pieces), acquisitionprice=None)
    entry = {"account_id": d.acc.id, **fints_sync.apply_holdings(d.db, d.acc, [holding])}
    d.db.commit()
    fints_sync._book_settled_buys(d.db, [entry])
    return entry


def newest(d):
    return d.db.query(Trade).order_by(Trade.id.desc()).first()


@pytest.mark.parametrize("tail", [f"ISIN {ISIN} Ihr Wertpapier-Spa", "ISIN LU", f"ISIN {ISIN} Preis 185,30 EUR Stück           1,6190"])
def test_buy_is_booked_from_the_settlement(depot, tail):
    book(depot, purpose(tail=tail))
    entry = sync(depot)
    assert (entry["booked_buys"], entry["differences"]) == (1, 0)
    t = newest(depot)
    assert (t.type, t.date, t.quantity, t.amount, t.fees) == ("buy", DAY, D("1.6190"), D("300.00"), D("1.50"))
    assert t.price == D("185.2996")
    assert "3057320100" in t.note
    assert depot.acc.details["fints_differences"] == []
    again = sync(depot)
    assert again["differences"] == 0 and "booked_buys" not in again


def test_without_a_fitting_settlement_the_difference_stays(depot):
    assert sync(depot)["differences"] == 1  # only last month's settlement, which is already in the depot
    book(depot, purpose(tail="ISIN IE00B4L5Y983 Ihr Wertpapier-Spa"))  # another security
    assert sync(depot)["differences"] == 1
    assert depot.db.query(Trade).count() == 1


def test_implausible_or_ambiguous_settlements_are_not_booked(depot):
    book(depot, purpose())
    assert sync(depot, "4.9")["differences"] == 1  # two months missing: 301.50 is too little for 3.2 pieces
    book(depot, purpose(order="000003057320999"))
    assert sync(depot)["differences"] == 1  # two orders fit
    assert depot.db.query(Trade).count() == 1


def test_reconcile_prefers_the_settlement(depot):
    sync(depot)
    book(depot, purpose())
    assert depot.client.post(f"/api/accounts/{depot.acc.id}/reconcile", headers=ORIGIN).json() == {"created": 1}
    depot.db.expire_all()
    assert newest(depot).type == "buy"
    assert depot.acc.details["fints_differences"] == []


def test_same_order_number_is_one_booking_even_four_days_apart(depot):
    rows = depot.db.query(Transaction).order_by(Transaction.booking_date).all()
    rows[1].external_id = "fints:1"
    first = rows[1].booking_date
    for n, day in enumerate((first, first + timedelta(days=4))):  # same amount and payee, no common number: two bookings
        depot.db.add(Transaction(account_id=depot.giro.id, booking_date=day, amount=D("-20"), counterparty="Bäcker", purpose="Brot", external_id=f"fints:b{n}" if n else "csv:b"))
    depot.db.commit()
    assert remove_fints_duplicates(depot.db, depot.giro.id) == 1
    depot.db.commit()
    assert depot.db.query(Transaction).filter(Transaction.amount == D("-301.50")).count() == 1
