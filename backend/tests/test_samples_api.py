"""The real samples, end to end through the API.

`examples/someka-invoice-export.csv` and `examples/fuel-surcharge-tariff-93000.pdf`
are the artifacts a reviewer actually uploads. These tests drive them through
the HTTP contract: preview the invoice, propose terms from the tariff, approve
them, and audit the invoice against them.

The last case is the one that matters most. A tariff that took effect after the
invoice was written, and an invoice that does not state its miles, both mean
the fuel rule cannot run -- and the audit must say so rather than reporting
"no findings".
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# One shared API test database. `app.db` reads this once, when it is first
# imported, so a per-file name would only apply to whichever module the
# test runner happened to import first. Each module resets the schema
# in its own fixture, so the files cannot see each other's rows.
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_api.db")
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production")

from app import llm  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.notes import texts  # noqa: E402

PASSWORD = "correct-horse-battery"
EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples")
INVOICE_CSV = os.path.join(EXAMPLES, "someka-invoice-export.csv")
TARIFF_PDF = os.path.join(EXAMPLES, "fuel-surcharge-tariff-93000.pdf")


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def auth(client):
    client.post("/auth/register", json={"email": "ap@example.com", "password": PASSWORD})
    response = client.post("/auth/login", json={"email": "ap@example.com", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])
    llm.LAST_ERROR = None
    yield


def preview_sample(client, auth):
    with open(INVOICE_CSV, "rb") as handle:
        response = client.post(
            "/uploads/preview",
            headers=auth,
            files={"file": ("Freight-Invoice-Template-Someka-Example-Excel-V1-Invoice.csv", handle.read())},
        )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_sample_invoice_previews_its_own_values(client, auth):
    body = preview_sample(client, auth)

    assert body["engine"] == "document"
    assert body["count"] == 1
    row = body["rows"][0]
    assert row["reference"] == "INV-2023-008"
    assert row["carrier"] == "Swift Logistics"
    assert row["invoice_date"] == "2023-07-15"
    assert row["billed_total"] == 2116.13
    assert row["linehaul"] == 2025.0
    assert body["issues"] == []


def test_the_tariff_proposes_the_rate_it_states(client, auth):
    with open(TARIFF_PDF, "rb") as handle:
        response = client.post(
            "/contracts/propose",
            headers=auth,
            data={"carrier": "CBNS"},
            files={"file": ("CANADIAN_FUEL_PROGRAM_93000_EFF_03-26-26.pdf", handle.read())},
        )

    assert response.status_code == 200, response.text
    terms = response.json()["terms"]
    assert terms["tariff_id"] == "93000"
    assert terms["fuel_per_mile"] == 0.006
    assert terms["flat_fee"] == 0
    assert terms["effective_date"] == "2026-03-26"
    assert terms["fuel_percent"] is None, "a per-mile tariff is not a percentage"
    assert "CBNS" in terms["applies_to"]
    assert terms["review_required"] is True


def test_an_invoice_older_than_the_tariff_says_the_rule_did_not_run(client, auth):
    """The sample invoice is dated 2023; the tariff took effect in 2026."""
    contract = client.post(
        "/contracts/propose",
        headers=auth,
        data={"carrier": "CBNS"},
        files={"file": ("tariff.pdf", open(TARIFF_PDF, "rb").read())},
    ).json()
    client.post(
        f"/contracts/{contract['id']}/approve",
        headers=auth,
        json={
            "fuel_per_mile": contract["terms"]["fuel_per_mile"],
            "flat_fee": contract["terms"]["flat_fee"],
            "effective_date": contract["terms"]["effective_date"],
        },
    )

    row = {
        "reference": "CB-OLD-1",
        "carrier": "CBNS",
        "invoice_date": "2023-07-15",
        "billed_total": 2116.13,
        "linehaul": 2025.0,
        "fuel_amount": 0.0,
        "fuel_percent": 0.0,
        "miles": 0.0,
        "fingerprint": "cb-old-1",
    }
    audit = client.post("/audits", headers=auth, json={"file_name": "cb.csv", "rows": [row]})
    assert audit.status_code == 200, audit.text
    assert audit.json()["finding_count"] == 0

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "CB-OLD-1"][0]
    assert stored["notes"], "a rule that could not run must be reported"
    assert "2026-03-26" in texts(stored["notes"])[0]


def test_a_per_mile_contract_checks_the_miles_of_an_invoice(client, auth):
    row = {
        "reference": "CB-NEW-1",
        "carrier": "CBNS",
        "invoice_date": "2026-04-15",
        "billed_total": 2116.13,
        "linehaul": 2025.0,
        "fuel_amount": 100.0,
        "fuel_percent": 0.0,
        "miles": 1000.0,
        "fingerprint": "cb-new-1",
    }
    response = client.post("/audits", headers=auth, json={"file_name": "cb.csv", "rows": [row]})

    assert response.status_code == 200, response.text
    findings = response.json()["findings"]
    assert [f["rule"] for f in findings] == ["fuel"]
    assert findings[0]["expected"] == 6.0  # 1000 miles x $0.006
    assert findings[0]["variance"] == 94.0
    assert findings[0]["evidence"]["miles"] == 1000.0


def test_an_invoice_without_miles_says_the_surcharge_could_not_be_checked(client, auth):
    row = {
        "reference": "CB-NOMILES-1",
        "carrier": "CBNS",
        "invoice_date": "2026-04-15",
        "billed_total": 2116.13,
        "linehaul": 2025.0,
        "fuel_amount": 0.0,
        "fuel_percent": 0.0,
        "miles": 0.0,
        "fingerprint": "cb-nomiles-1",
    }
    client.post("/audits", headers=auth, json={"file_name": "cb.csv", "rows": [row]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "CB-NOMILES-1"][0]
    assert stored["notes"], "the rule could not run and must say so"
    assert "miles" in texts(stored["notes"])[0]
