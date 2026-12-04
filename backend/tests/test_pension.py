from datetime import date
from decimal import Decimal as D
from pathlib import Path

from finanzen.models import Account, AccountOwner, Person, Valuation
from finanzen.services import pension

from .conftest import login

ORIGIN = {"Origin": "https://finanzen.example.org"}
TEXT = (Path(__file__).parent / "fixtures_rentenuebersicht.csv").read_text(encoding="utf-8-sig")


def test_parse():
    rows = pension.parse_overview(TEXT)
    assert [r.product for r in rows] == ["rente", "rente", "riester", "gesetzlich", "ruerup"]
    hdi, generali, deka, drv, basis = rows
    assert hdi.on == date(2026, 10, 1) and hdi.payout_start == date(2046, 10, 1)
    assert hdi.values["projected"] == D("171.48") and hdi.values["current"] == D("69.03") and hdi.capital == D("12554.89")
    assert generali.values["projected"] == D("297.60") and generali.values["guaranteed"] == D("262.20")
    # capital only: no pension, but the capital becomes a valuation
    assert "projected" not in deka.values and deka.capital == D("71100.71") and deka.payout_start == date(2041, 4, 1)
    # statutory: the figure without future increases, the forecast with increases only in the note
    assert drv.values["projected"] == D("2977.50") and drv.values["current"] == D("1209.86") and drv.capital is None
    assert "4.510,00 €" in drv.note
    assert basis.values["projected"] == D("168.76") and basis.on == date(2025, 12, 31)
    assert pension.product_of("Betriebliche Altersversorgung – Direktversicherung") == "bav"
    assert not pension.is_overview("Buchungstag;Betrag\n")


def test_import(client):
    login(client, "Anna")
    with client.app.state.sessionmaker() as db:
        anna = db.query(Person).order_by(Person.id).first()

        def acc(name, institution, **details):
            a = Account(name=name, kind="altersvorsorge", asset_class="pension", institution=institution, details=details)
            a.owners = [AccountOwner(person_id=anna.id, share=D(1))]
            db.add(a)
            db.flush()
            return a.id

        ids = {
            "privat": acc("HDI Privatrente", "HDI", product="rente", contract_no="40-012345678-1"),
            "basis": acc("HDI Basisrente", "HDI", product="ruerup"),
            "deka": acc("Deka-BonusRente (Riester)", "Deka / Sparkasse", product="riester", contract_no="DekaBank Depot 0123456789"),
            "drv": acc("Gesetzliche Rente Anna", "Deutsche Rentenversicherung Bund", product="gesetzlich", info_date="2026-08-06", statements=[{"date": "2026-08-06", "projected": "2965.06", "reduced_earning_capacity": "1862.87"}]),
        }
        db.add(Valuation(account_id=ids["privat"], date=date(2026, 10, 1), value=D("12554.89"), note="Leistungsübersicht"))
        db.commit()
        person_id = anna.id

    res = client.post("/api/pensions/overview/preview", json={"person_id": person_id, "text": "a;b\n1;2\n"}, headers=ORIGIN)
    assert res.status_code == 422
    res = client.post("/api/pensions/overview/preview", json={"person_id": person_id, "text": TEXT}, headers=ORIGIN)
    assert res.status_code == 200, res.text
    rows = res.json()["rows"]
    # Generali is new, everything else matches by contract number, product and company
    assert [r["account_id"] for r in rows] == [ids["privat"], None, ids["deka"], ids["drv"], ids["basis"]]
    assert rows[1]["name"] == "Generali Privatrente"

    choices = [{"line": rows[1]["line"], "account_id": None, "name": "Generali Rentenpolice"}, {"line": rows[4]["line"], "skip": True}]
    res = client.post("/api/pensions/overview/commit", json={"person_id": person_id, "text": TEXT, "choices": choices}, headers=ORIGIN)
    assert res.status_code == 200, res.text
    out = res.json()
    assert (out["updated"], out["created"], out["skipped"]) == (3, 1, 1)
    assert out["valuations"] == 1  # Deka; the HDI value of the same day is already there

    with client.app.state.sessionmaker() as db:
        drv = db.get(Account, ids["drv"]).details
        assert drv["expected_pension"] == "2977.50" and drv["current_pension"] == "1209.86" and drv["info_date"] == "2026-12-04"
        assert len(drv["statements"]) == 2 and drv["statements"][0]["reduced_earning_capacity"] == "1862.87"
        deka = db.get(Account, ids["deka"])
        assert deka.details["contract_no"] == "DekaBank Depot 0123456789" and "expected_pension" not in deka.details
        assert db.query(Valuation).filter_by(account_id=ids["deka"], date=date(2025, 12, 31)).one().value == D("71100.71")
        gen = db.query(Account).filter_by(name="Generali Rentenpolice").one()
        assert gen.details["expected_pension"] == "297.60" and gen.details["contract_no"] == "6.1234567.89"
        assert gen.details["payout_start"] == "2046-05-01" and gen.owners[0].person_id == person_id
        assert "statements" not in db.get(Account, ids["basis"]).details

    # importing again with the suggestions: nothing new except the Basisrente skipped before
    res = client.post("/api/pensions/overview/commit", json={"person_id": person_id, "text": TEXT}, headers=ORIGIN)
    assert (res.json()["created"], res.json()["updated"], res.json()["valuations"]) == (0, 5, 1)
    with client.app.state.sessionmaker() as db:
        assert len(db.get(Account, ids["drv"]).details["statements"]) == 2
    assert any(e["action"] == "Rentenübersicht importiert" for e in client.get("/api/audit").json()["items"])
