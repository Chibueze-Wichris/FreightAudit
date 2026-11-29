"""API-level contract for invoice ingestion.

These tests exist because the reported bug was only visible end to end: the
parser returned rows, the endpoint returned 200, and the browser rendered
`Unknown Carrier / $0.00`. So the assertions here are on the HTTP contract:

* a readable invoice returns one row with the document's real numbers;
* an unreadable file returns a 4xx whose body says `why`, with hints;
* a fabricated AI reply can never turn into rows of zeroes.
"""
import io
import os
import sys

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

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

PASSWORD = "correct-horse-battery"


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


def invoice_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.merge_cells("A1:D1")
    sheet["A1"] = "FREIGHT INVOICE"
    sheet["A3"], sheet["B3"] = "Invoice #", "FR-2026-0100"
    sheet["A4"], sheet["B4"] = "Invoice Date", "2026-11-20"
    sheet["A5"], sheet["B5"] = "Carrier", "Northstar Freight"
    for column, label in enumerate(["DESCRIPTION", "QTY", "RATE", "AMOUNT"], start=1):
        sheet.cell(row=7, column=column, value=label)
    for offset, item in enumerate([("Linehaul", 1, 1000, 1000), ("Fuel 25%", 1, 250, 250)]):
        for column, value in enumerate(item, start=1):
            sheet.cell(row=8 + offset, column=column, value=value)
    sheet["A11"], sheet["D11"] = "TOTAL", 1250
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def upload(client, auth, name, content, content_type="application/octet-stream"):
    return client.post(
        "/uploads/preview",
        headers=auth,
        files={"file": (name, content, content_type)},
    )


def test_visual_template_previews_real_numbers(client, auth):
    response = upload(client, auth, "Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx", invoice_template())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 1, body
    assert body["engine"] == "document"
    row = body["rows"][0]
    assert row["reference"] == "FR-2026-0100"
    assert row["carrier"] == "Northstar Freight"
    assert row["invoice_date"] == "2026-11-20"
    assert row["billed_total"] == 1250.0
    assert row["linehaul"] == 1000.0
    assert row["fuel_amount"] == 250.0
    assert row["fingerprint"]


def test_flat_export_still_works_and_keeps_rows(client, auth):
    demo = open(os.path.join(os.path.dirname(__file__), "..", "..", "examples", "demo-invoices.csv"), "rb").read()
    response = upload(client, auth, "demo-invoices.csv", demo)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == "table"
    assert body["count"] == 4
    assert [r["reference"] for r in body["rows"]][:2] == ["INV-1001", "INV-1002"]
    assert all(r["billed_total"] > 0 for r in body["rows"])


def test_unreadable_file_is_a_typed_4xx_with_hints(client, auth):
    workbook = Workbook()
    workbook.active["A1"] = "Nothing to audit"
    buffer = io.BytesIO()
    workbook.save(buffer)

    response = upload(client, auth, "notes.xlsx", buffer.getvalue())

    assert response.status_code == 422, response.text
    body = response.json()["detail"]
    assert body["issues"] and body["issues"][0]["blocking"] is True
    assert body["issues"][0]["hints"]
    assert body["rows"] == []
    assert "no_invoice" in body["issues"][0]["code"]


def test_hallucinated_ai_rows_are_rejected_not_rendered(client, auth, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(
        llm,
        "extract_invoice_spreadsheet",
        lambda text: [{"reference": "", "carrier": "", "billed_total": 0, "invoice_date": "not-a-date"}],
    )
    monkeypatch.setattr(llm, "map_invoice_columns", lambda headers, rows: None)

    workbook = Workbook()
    workbook.active["A1"] = "Free text that is not an invoice"
    buffer = io.BytesIO()
    workbook.save(buffer)

    response = upload(client, auth, "garbage.xlsx", buffer.getvalue())

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["rows"] == []
    codes = {issue["code"] for issue in detail["issues"]}
    assert {"non_positive_total", "bad_amount", "missing_total"} & codes
    assert all(issue["blocking"] for issue in detail["issues"])


def test_ai_reply_in_prose_is_still_parsed(monkeypatch):
    reply = 'Here is the JSON you asked for:\n```json\n[{"reference": "A-1", "billed_total": 10}]\n```\nHope that helps.'
    assert llm.parse_json_payload(reply) == [{"reference": "A-1", "billed_total": 10}]
    assert llm.parse_json_payload('{"invoices": [{"reference": "B-2"}]}') == {"invoices": [{"reference": "B-2"}]}
    assert llm.parse_json_payload("no json at all") is None


def test_audit_rejects_rows_without_a_real_total(client, auth):
    response = client.post(
        "/audits",
        headers=auth,
        json={"file_name": "x.csv", "rows": [{"reference": "A", "carrier": "B", "billed_total": 0, "fingerprint": "f"}]},
    )
    assert response.status_code == 422
    assert "positive billed total" in response.json()["detail"]


def test_contract_matches_invoice_when_carrier_casing_and_suffix_differ(client, auth):
    """A carrier written differently must still be audited, not silently skipped."""
    created = client.post(
        "/contracts",
        headers=auth,
        json={"carrier": "Northstar Freight, Inc.", "source_name": "rate sheet", "fuel_percent": 20},
    )
    contract_id = created.json()["id"]
    client.post(f"/contracts/{contract_id}/approve", headers=auth, json={"fuel_percent": 20})

    audit = client.post(
        "/audits",
        headers=auth,
        json={
            "file_name": "mixed-case.csv",
            "rows": [
                {
                    "reference": "MIX-1",
                    "carrier": "NORTHSTAR FREIGHT",  # same carrier, different typography
                    "invoice_date": "2026-11-21",
                    "billed_total": 1250.0,
                    "linehaul": 1000.0,
                    "fuel_amount": 250.0,
                    "fuel_percent": 25.0,
                    "fingerprint": "mixed-case-1",
                }
            ],
        },
    )

    assert audit.status_code == 200, audit.text
    findings = audit.json()["findings"]
    assert [f["rule"] for f in findings] == ["fuel"], findings
    assert findings[0]["variance"] == 50.0
