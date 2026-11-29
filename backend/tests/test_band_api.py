"""The whole path a banded tariff takes, through the API.

A carrier publishes a table of index bands; a reviewer proposes terms from
the PDF, confirms them, and the audit then runs against an invoice. This
test walks that path, because the parts were written at different times and
the seam between them is where a reader would quietly lose the table.
"""
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_bands_api.db")
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "correct-horse-battery"
TARIFF_PDF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples", "xpo-cnwy-190s.pdf")


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def auth(client):
    client.post("/auth/register", json={"email": "bands@example.com", "password": PASSWORD})
    response = client.post("/auth/login", json={"email": "bands@example.com", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_the_tariff_is_proposed_as_a_table(client, auth):
    with open(TARIFF_PDF, "rb") as handle:
        response = client.post(
            "/contracts/propose",
            headers=auth,
            data={"carrier": "XPO"},
            files={"file": ("CNWY_190-S_July_2025.pdf", handle.read())},
        )
    assert response.status_code == 200, response.text

    contract = response.json()
    terms = contract["terms"]
    assert terms["method"] == "tariff-bands"
    assert terms["tariff_id"] == "CNWY 190-S"
    assert terms["fuel_percent"] is None
    assert len(terms["fuel_percent_bands"]) == 8
    assert contract["status"] == "draft"


def test_approving_the_table_keeps_the_bands(client, auth):
    proposed = client.get("/contracts", headers=auth).json()
    contract = proposed[0]

    response = client.post(
        f"/contracts/{contract['id']}/approve",
        headers={**auth, "Content-Type": "application/json"},
        json={"effective_date": "2025-07-14"},
    )
    assert response.status_code == 200, response.text

    approved = response.json()
    assert approved["status"] == "approved"
    assert len(approved["terms"]["fuel_percent_bands"]) == 8
    assert approved["terms"]["fuel_percent"] is None


def test_the_audit_reports_a_rate_above_every_published_rate(client, auth):
    rows = [
        {
            "reference": "INV-BAND-1",
            "carrier": "XPO",
            "invoice_date": "2025-08-04",
            "billed_total": 1950.0,
            "linehaul": 1000.0,
            "fuel_amount": 950.0,
            "fuel_percent": 95.0,
            "miles": 0.0,
            "file_name": "xpo-invoice.csv",
            "fingerprint": "fp-band-1",
        }
    ]
    response = client.post(
        "/audits",
        headers={**auth, "Content-Type": "application/json"},
        json={"file_name": "xpo-invoice.csv", "rows": rows},
    )
    assert response.status_code == 200, response.text

    audits = client.get("/audits", headers=auth).json()
    findings = [
        finding
        for audit in audits
        for finding in audit.get("findings", [])
        if finding.get("rule") == "fuel"
    ]
    assert findings, audits
    assert "above the highest rate" in findings[0]["explanation"]
