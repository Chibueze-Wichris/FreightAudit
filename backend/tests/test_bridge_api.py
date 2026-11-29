"""The reconciliation bridge through the HTTP contract.

Two things have to survive the trip from a parsed document to a stored
invoice:

* the bridge that shows how the components add up to the billed total, so a
  reviewer can see $2,025.00 of freight, the 5% discount, the $1,923.75
  subtotal, the 10% VAT and the $2,116.13 total instead of taking the total
  on trust; and
* the warning that fuel cannot be verified when the document says nothing
  about fuel, so a missing figure is never shown as $0.00.

The bridge arrives from the browser, so the API has to treat it as untrusted
input: it may keep the shape the app produced, but it must not invent an
amount.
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

from app.db import Base, engine  # noqa: E402
from app.notes import texts  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "correct-horse-battery"
EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples")
INVOICE_XLSX = os.path.join(EXAMPLES, "someka-invoice-template.xlsx")


@pytest.fixture(scope="module")
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def auth(client):
    client.post("/auth/register", json={"email": "bridge@example.com", "password": PASSWORD})
    response = client.post("/auth/login", json={"email": "bridge@example.com", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def preview_workbook(client, auth):
    with open(INVOICE_XLSX, "rb") as handle:
        response = client.post(
            "/uploads/preview",
            headers=auth,
            files={"file": ("someka-invoice-template.xlsx", handle.read())},
        )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_preview_carries_the_bridge(client, auth):
    body = preview_workbook(client, auth)

    row = body["rows"][0]
    bridge = row["bridge"]
    assert bridge, row
    assert bridge["reconciles"] is True
    assert bridge["total"] == 2116.13
    amounts = {line["kind"]: line["amount"] for line in bridge["lines"]}
    assert amounts["items"] == 2025.0
    assert amounts["discount"] == -101.25
    assert amounts["subtotal"] == 1923.75
    assert amounts["tax"] == 192.38


def test_the_bridge_lines_carry_their_evidence(client, auth):
    body = preview_workbook(client, auth)

    lines = body["rows"][0]["bridge"]["lines"]
    assert all(line.get("source") for line in lines), lines


def test_the_bridge_is_stored_with_the_invoice(client, auth):
    body = preview_workbook(client, auth)
    client.post("/audits", headers=auth, json={"file_name": "someka.xlsx", "rows": body["rows"]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "INV-2023-008"][0]
    bridge = stored["bridge"]
    assert bridge["reconciles"] is True
    assert bridge["total"] == 2116.13
    assert [line["kind"] for line in bridge["lines"]] == [
        "items",
        "discount",
        "subtotal",
        "tax",
        "total",
    ]


def test_a_client_cannot_invent_an_amount_in_the_bridge(client, auth):
    """A bridge edited in the browser is replaced by the rebuilt one.

    The row carries the components the reader found in the document, so the
    API rebuilds the bridge rather than storing whatever the browser sent.
    """
    body = preview_workbook(client, auth)
    row = dict(body["rows"][0])
    row["bridge"] = {
        "lines": [
            {"label": "Freight line items", "amount": "not a number", "kind": "items"},
            {"label": "Billed total", "amount": 99999.99, "kind": "total"},
        ],
        "total": 99999.99,
        "reconciles": True,
        "notes": [],
    }
    client.post("/audits", headers=auth, json={"file_name": "someka.xlsx", "rows": [row]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "INV-2023-008"][0]
    bridge = stored["bridge"]
    assert bridge["total"] == 2116.13, bridge
    amounts = {line["kind"]: line["amount"] for line in bridge["lines"]}
    assert amounts["items"] == 2025.0, bridge
    assert amounts["tax"] == 192.38, bridge


def test_the_stored_bridge_total_is_the_billed_total(client, auth):
    """The bridge has to describe the total that was actually billed."""
    body = preview_workbook(client, auth)
    row = dict(body["rows"][0])
    row["bridge"] = {"lines": [], "total": 1.0, "reconciles": False, "notes": []}
    client.post("/audits", headers=auth, json={"file_name": "someka.xlsx", "rows": [row]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "INV-2023-008"][0]
    assert stored["bridge"]["total"] == stored["billed_total"] == 2116.13


def test_the_preview_says_when_fuel_cannot_be_verified(client, auth):
    """The invoice states no fuel figure, so it must not be shown as $0.00."""
    body = preview_workbook(client, auth)

    row = body["rows"][0]
    warnings = " ".join(texts(row.get("warnings")))
    assert "no fuel surcharge" in warnings
    assert "not stated" in warnings


def test_a_missing_fuel_note_is_stored_with_the_invoice(client, auth):
    body = preview_workbook(client, auth)
    client.post("/audits", headers=auth, json={"file_name": "someka.xlsx", "rows": body["rows"]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "INV-2023-008"][-1]
    notes = " ".join(texts(stored["notes"]))
    assert "no fuel surcharge" in notes


def test_a_stored_note_keeps_what_it_asks_of_the_reviewer(client, auth):
    """A "confirm this" ask is still an ask once the preview is gone.

    The preview graded its notes so a reviewer could tell an open question
    from a limit on what could be checked. Storing only the words threw that
    away: the queue then showed a question and a fact in the same voice.
    """
    body = preview_workbook(client, auth)
    client.post("/audits", headers=auth, json={"file_name": "someka.xlsx", "rows": body["rows"]})

    invoices = client.get("/audits", headers=auth).json()
    stored = [i for i in invoices if i["reference"] == "INV-2023-008"][-1]
    stored_notes = stored["notes"]
    assert stored_notes, "the notes must survive the round trip"

    kinds = {n["kind"] for n in stored_notes}
    assert kinds <= {"confirm", "unverifiable", "note"}, stored_notes
    assert "confirm" in kinds, stored_notes

    by_text = " ".join(texts(stored_notes))
    assert "party being billed" in by_text
    assert "no fuel surcharge" in by_text

    fuel_note = next(n for n in stored_notes if "no fuel surcharge" in n["text"])
    assert fuel_note["kind"] == "unverifiable", fuel_note
    carrier_note = next(n for n in stored_notes if "party being billed" in n["text"])
    assert carrier_note["kind"] == "confirm", carrier_note
