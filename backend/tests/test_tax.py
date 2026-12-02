from datetime import date
from decimal import Decimal as D

from finanzen.models import Account, AccountOwner, Instrument, Person, Price, Trade, Transaction
from finanzen.services import tax
from finanzen.services.txkind import guess_kind

from .conftest import login

ORIGIN = {"Origin": "https://finanzen.example.org"}
TODAY = date(2026, 12, 2)


def test_helpers():
    assert tax.tax_rate(D("0")) == D("0.26375")
    assert abs(tax.tax_rate(D("0.09")) - D("0.27995")) < D("0.00001")  # NRW
    assert tax.allowance_single(2022) == 801 and tax.allowance_single(2023) == 1000
    assert tax.guess_fund_type("iShares Core MSCI World UCITS ETF") == "equity"
    assert tax.guess_fund_type("Xtrackers II Eurozone Government Bond") == "other"
    assert tax.guess_fund_type("Vanguard LifeStrategy 60% Equity") == "mixed"
    # allowance split: 10 % buffer in 10 € steps, rest to the largest need
    assert tax.suggest({"A": D("500"), "B": D("100")}, D("2000")) == {"A": D("1890"), "B": D("110")}
    assert sum(tax.suggest({"A": D("3000"), "B": D("1000")}, D("2000")).values()) == D("2000")
    assert tax.suggest({"A": D("1500"), "B": D("88.71")}, D("2000"))["B"] == D("100")  # rounded up
    assert guess_kind("Sparkasse", "Kapitalertragsteuer 12,00 SolZ 0,66", D("-12.66")) == "tax"
    assert guess_kind("Finanzamt", "Einkommensteuer Vorauszahlung", D("-500")) == "other"


def _setup(db):
    anna, ben = db.query(Person).order_by(Person.id).all()[:2]

    def account(name, kind, institution, owners=((anna, 1),), **details):
        a = Account(name=name, kind=kind, asset_class="cash", institution=institution, details=details)
        db.add(a)
        db.flush()
        for p, share in owners:
            db.add(AccountOwner(account_id=a.id, person_id=p.id, share=D(share)))
        return a

    tg = account("Tagesgeld", "tagesgeld", "DKB")
    db.add(Transaction(account_id=tg.id, booking_date=date(2025, 12, 31), amount=D("600"), kind="interest"))
    db.add(Transaction(account_id=tg.id, booking_date=date(2026, 6, 30), amount=D("400"), kind="interest"))
    depot = account("TR Depot", "depot", "Trade Republic", owners=((anna, "0.5"), (ben, "0.5")))
    verr = account("TR Verrechnung", "verrechnung", "", owners=((anna, "0.5"), (ben, "0.5")))
    depot.settlement_account_id = verr.id
    db.add(Transaction(account_id=verr.id, booking_date=date(2025, 3, 31), amount=D("300"), kind="interest"))
    etf = Instrument(kind="etf", name="iShares Core MSCI World", isin="IE00B4L5Y983")
    stock = Instrument(kind="stock", name="Beispiel AG", isin="DE0000000001")
    db.add_all([etf, stock])
    db.flush()
    for d, close in ((date(2024, 12, 31), "110"), (date(2025, 12, 31), "120"), (date(2026, 11, 30), "130")):
        db.add(Price(instrument_id=etf.id, date=d, close=D(close)))
    db.add(Price(instrument_id=stock.id, date=date(2026, 11, 30), close=D("150")))
    t = lambda *a, **k: db.add(Trade(account_id=depot.id, **k))  # noqa: E731
    t(date=date(2024, 1, 15), type="buy", instrument_id=etf.id, quantity=D(10), price=D(100), amount=D(1000))
    t(date=date(2025, 2, 1), type="buy", instrument_id=stock.id, quantity=D(5), price=D(200), amount=D(1000), fees=D(1))
    t(date=date(2025, 6, 1), type="sell", instrument_id=stock.id, quantity=D(5), price=D(160), amount=D(800), fees=D(1))
    t(date=date(2026, 3, 1), type="sell", instrument_id=etf.id, quantity=D(5), price=D(125), amount=D(625))
    stak = account("STAK", "stak", "Stichting")
    st = Instrument(kind="stak", name="STAK Zertifikat")
    db.add(st)
    db.flush()
    db.add(Trade(account_id=stak.id, date=date(2024, 5, 1), type="buy", instrument_id=st.id, quantity=D(10), amount=D(1000)))
    db.add(Trade(account_id=stak.id, date=date(2025, 5, 1), type="dividend", instrument_id=st.id, amount=D(100)))
    db.add(Trade(account_id=stak.id, date=date(2025, 5, 1), type="tax", amount=D(15)))
    db.commit()
    return {"tg": tg, "depot": depot, "etf": etf, "stock": stock}


def test_overview(client):
    login(client, "Anna")
    login(client, "Ben")
    with client.app.state.sessionmaker() as db:
        _setup(db)
        settings = tax.get_settings(db)
        assert len(settings["joint_person_ids"]) == 2  # the two persons with a login are married by default
        tax.set_orders(db, settings, "joint", 2025, [{"institution": "DKB", "amount": "1000"}, {"institution": "Trade Republic", "amount": "1000"}])
        data25 = tax.overview(db, 2025, today=TODAY)
        data26 = tax.overview(db, 2026, today=TODAY)
        data27 = tax.overview(db, 2027, today=TODAY)

    (u,) = data25["units"]
    assert u["joint"] and u["allowance"] == 2000 and u["orders_total"] == 2000
    banks = {b["institution"]: b for b in u["banks"]}
    dkb, tr = banks["DKB"], banks["Trade Republic"]
    assert dkb["income"]["interest"] == D("600") and dkb["order_used"] == D("600") and dkb["taxable"] == 0
    # advance lump sum 2024 (charged Jan 2025): first price 100 x 2.29 % x 0.7 = 1.603 per unit x 10, 30 % exempt
    assert tr["income"]["vap"] == D("11.22")
    assert tr["income"]["interest"] == D("300")  # settlement account inherits the depot's bank
    assert tr["income"]["stock_losses"] == D("202.00") and tr["pots_out"]["stock"] == D("202.00")
    assert tr["order_used"] == D("311.22")
    # foreign STAK dividend: tax return, 15 % creditable
    assert u["foreign"]["income"]["dividends"] == D("100") and u["foreign"]["creditable"] == D("15.00")
    assert u["foreign"]["allowance_used"] == D("100.00") and u["foreign"]["tax_due"] == 0
    assert any("Anlage KAP" in h for h in u["hints"])
    rows25 = {r["instrument"]: r for r in data25["vap"]["rows"]}
    assert rows25["iShares Core MSCI World"]["vap"] == D("19.48")  # 110 x 2.53 % x 0.7 x 10

    (u,) = data26["units"]
    tr = next(b for b in u["banks"] if b["institution"] == "Trade Republic")
    # orders carry over; sale of 5 ETF units: 625 - 500 cost - 17.755 earlier advance lump sums = 107.245, 70 % taxable
    assert u["orders_since"] == 2025 and tr["order"] == D("1000")
    assert tr["income"]["other_gains"] == D("75.07") and tr["income"]["vap"] == D("13.64")
    assert tr["pots_in"]["stock"] == D("202.00")
    dkb = next(b for b in u["banks"] if b["institution"] == "DKB")
    # forecast: interest of the last 12 months (1000) for the 29 days left
    assert dkb["expected"]["interest"] == D("79.45") and dkb["projected"]["taxable_before"] == D("479.45")
    assert dkb["suggestion"] + tr["suggestion"] == D("2000")
    # estimate for 2026 (charged Jan 2027): 120 x 3.20 % x 0.7 = 2.688 per unit x 5
    est = data26["vap"]["rows"][0]
    assert est["estimate"] and est["vap"] == D("13.44") and est["taxable"] == D("9.41")
    # harvesting: 1000 order - 88.71 used at Trade Republic left, ETF gain per unit (130 - 100 - 3.551) x 0.7
    (h,) = data26["harvest"]
    assert h["institution"] == "Trade Republic" and h["free"] == D("911.29")
    pos = h["positions"][0]
    assert pos["instrument"] == "iShares Core MSCI World" and pos["all"] and pos["taxable_gain"] == D("92.57")

    tr27 = next(b for b in data27["units"][0]["banks"] if b["institution"] == "Trade Republic")
    assert tr27["expected"]["vap"] == D("9.41")


def test_api_orders_settings_and_export(client):
    login(client, "Anna")
    login(client, "Ben")
    with client.app.state.sessionmaker() as db:
        ids = _setup(db)
        etf_id = ids["etf"].id
        anna = db.query(Person).order_by(Person.id).first().id
    res = client.put("/api/tax/orders", json={"year": 2026, "unit": "joint", "orders": [{"institution": "DKB", "amount": "2500"}]}, headers=ORIGIN)
    assert res.status_code == 422 and "Sparer-Pauschbetrag" in res.json()["detail"]
    res = client.put("/api/tax/orders", json={"year": 2026, "unit": "joint", "orders": [{"institution": "DKB", "amount": "801"}, {"institution": "Trade Republic", "amount": "1199"}]}, headers=ORIGIN)
    assert res.status_code == 200, res.text
    assert client.get("/api/tax", params={"year": 2026}).json()["units"][0]["orders_total"] == "2000.00"
    res = client.put("/api/tax/settings", json={"joint_person_ids": [], "church": {str(anna): "0.09"}, "base_rates": {"2027": "3,1"}}, headers=ORIGIN)
    assert res.status_code == 200 and res.json()["base_rates"] == {"2027": "3.1"}
    data = client.get("/api/tax", params={"year": 2026}).json()
    assert len(data["units"]) == 2 and abs(D(data["units"][0]["rate"]) - D("0.27995")) < D("0.0001")
    assert client.put("/api/tax/settings", json={"church": {str(anna): "0.05"}}, headers=ORIGIN).status_code == 422
    res = client.put(f"/api/tax/funds/{etf_id}", json={"fund_type": "mixed"}, headers=ORIGIN)
    assert res.json() == {"instrument_id": etf_id, "fund_type": "mixed", "guessed": False}
    csv = client.get("/api/tax/export.csv", params={"year": 2025})
    assert csv.status_code == 200 and "Vorabpauschale" in csv.text and "Trade Republic" in csv.text
    log = client.get("/api/audit").json()
    assert any(e["action"] == "Freistellungsaufträge geändert" for e in log["items"])


def test_mcp_and_notifications(client, monkeypatch):
    from finanzen.config import Settings
    from finanzen.mcp.server import t_get_tax_overview, t_set_exemption_orders
    from finanzen.models import User
    from finanzen.services import notify

    login(client, "Anna")
    login(client, "Ben")
    with client.app.state.sessionmaker() as db:
        _setup(db)
        user = db.query(User).first()
        out = t_set_exemption_orders(db, user, {"year": 2026, "orders": [{"institution": "DKB", "amount": 450}, {"institution": "Trade Republic", "amount": 1550}]})
        assert out["unit"] == "Anna & Ben" and len(out["orders"]) == 2
        data = t_get_tax_overview(db, user, {"year": 2026})
        assert "funds" not in data and data["units"][0]["orders_total"] == D("2000")
        user.email = "anna@example.org"
        db.commit()
    s = client.app.state.settings
    settings = Settings(**{**s.__dict__, "smtp_host": "mail.example.org", "smtp_from": "f@example.org"})
    sent = []
    monkeypatch.setattr(notify, "mail_sender", lambda settings, to, subject, text, html=None: sent.append(subject))
    with client.app.state.sessionmaker() as db:
        for u in db.query(User).all():
            notify.set_prefs(db, u.id, {"tax_allowance": {"email": True}, "tax_year_end": {"email": True}})
        users = db.query(User).all()
        # DKB: 400 interest so far + forecast 79.45 against a 450 € order -> "reicht nicht"; then the December checklist
        assert notify.check_tax(db, settings, users, TODAY) == 4
        assert notify.check_tax(db, settings, users, TODAY) == 0  # nothing twice
    assert "Finanzen: Freistellungsauftrag DKB: reicht voraussichtlich nicht" in sent
    assert "Finanzen: Steuern zum Jahresende" in sent
