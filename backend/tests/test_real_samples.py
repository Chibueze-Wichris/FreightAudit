"""Tests against the real samples, not reconstructions of them.

`examples/someka-invoice-export.csv` is the CSV export of a freight invoice
template, exactly as a reviewer would upload it. `examples/fuel-surcharge-tariff-93000.pdf`
is a published fuel surcharge tariff.

What the sample proved, and what these tests lock down:

* The carrier is **not** labelled. The sheet has two party blocks side by side:
  the customer on the left (ABC Corporation, 789 Pine Avenue, abccorp.com) and
  the issuer on the right (Joe Black, Swift Logistics, 456 Elm Street,
  swiftlogistics.com). The payee line in the payment details names Swift
  Logistics. Reading the first company-shaped name instead attributes the
  invoice to the customer -- which is worse than reading nothing, because a
  wrong carrier matches the wrong contract.
* The invoice date sits in a row that also contains the invoice total, so the
  row must be read as metadata, not as a line item.
* "Discount Rate 5.0%" and "VAT Rate 10%" are rates, not charges.
* The total is $2,116.13 (items $2,025.00 less a 5% discount, plus 10% VAT).
  An earlier AI read of this same invoice reported $2,116.12.
* The tariff is **per mile plus a flat fee per carload**, keyed to a fuel price
  band -- not a percentage of linehaul. The percentage rule cannot evaluate it.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import llm  # noqa: E402
from app.ingest import parse_upload  # noqa: E402
from app.notes import texts  # noqa: E402

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples")
INVOICE_CSV = os.path.join(EXAMPLES, "someka-invoice-export.csv")
TARIFF_PDF = os.path.join(EXAMPLES, "fuel-surcharge-tariff-93000.pdf")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])
    llm.LAST_ERROR = None
    yield


def read_invoice():
    with open(INVOICE_CSV, "rb") as handle:
        return parse_upload("someka-invoice-export.csv", handle.read())


def test_the_sample_invoice_reads_its_own_values():
    result = read_invoice()

    assert result.engine == "document", result.as_dict()
    assert len(result.invoices) == 1, result.as_dict()
    invoice = result.invoices[0]
    assert invoice["reference"] == "INV-2023-008"
    assert invoice["carrier"] == "Swift Logistics"
    assert invoice["invoice_date"] == "2023-07-15"
    assert invoice["billed_total"] == 2116.13


def test_the_carrier_is_the_payee_not_the_customer():
    """ABC Corporation is the customer; Swift Logistics is the carrier."""
    result = read_invoice()

    assert result.invoices[0]["carrier"] != "ABC Corporation"
    assert result.invoices[0]["carrier"] == "Swift Logistics"


def test_the_invoice_date_survives_a_row_that_also_holds_the_total():
    """"INVOICE DATE: | July 15, 2023 | $2,116.13" is a metadata row."""
    result = read_invoice()

    assert result.invoices[0]["invoice_date"] == "2023-07-15"


def test_rates_are_not_charges():
    """Discount Rate 5.0% and VAT Rate 10% must not be added to the invoice."""
    result = read_invoice()

    assert result.invoices[0]["billed_total"] == 2116.13
    assert not [i for i in result.file_issues if i.blocking], result.as_dict()


def test_the_sample_reads_without_an_ai_provider(monkeypatch):
    called = []
    monkeypatch.setattr(llm, "extract_invoice_spreadsheet", lambda text: called.append(text) or [])
    monkeypatch.setattr(llm, "map_invoice_columns", lambda headers, rows: called.append("map") or None)

    read_invoice()

    assert not called, "this file must be read locally"


def test_the_inferred_carrier_is_flagged_for_confirmation():
    """The carrier was read from the payment recipient, not from a label."""
    result = read_invoice()

    warnings = " ".join(texts(result.invoices[0].get("warnings")))
    assert "payment recipient" in warnings
    assert "Confirm" in warnings


def test_the_derived_linehaul_says_it_was_derived():
    """The invoice names no linehaul; the reader sums the freight lines."""
    result = read_invoice()

    assert result.invoices[0]["linehaul"] == 2025.00
    warnings = " ".join(texts(result.invoices[0].get("warnings")))
    assert "does not name a linehaul" in warnings


def test_the_flat_sample_export_still_reads_as_a_table():
    with open(os.path.join(EXAMPLES, "demo-invoices.csv"), "rb") as handle:
        result = parse_upload("demo-invoices.csv", handle.read())

    assert result.engine == "table"
    assert [r["reference"] for r in result.invoices] == ["INV-1001", "INV-1002", "INV-1001", "INV-2001"]
    assert result.invoices[0]["carrier"] == "Northstar Freight"
    assert result.invoices[0]["billed_total"] == 1250.00
    assert result.invoices[0]["linehaul"] == 1000.00
    assert result.invoices[0]["fuel_amount"] == 250.00


# ---------------------------------------------------------------------------
# The tariff
# ---------------------------------------------------------------------------


def test_the_tariff_yields_a_reviewable_proposal():
    """A rate sheet that says "tariff 93000, per mile, effective March 2026"
    must produce a proposal -- not an empty one."""
    from app.contracts import propose_terms
    from pypdf import PdfReader

    reader = PdfReader(TARIFF_PDF)
    pages = [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, 1)]

    terms = propose_terms(pages, "Cape Breton & Central Nova Scotia")

    assert terms["review_required"] is True
    assert terms["method"], terms
    assert terms["tariff_id"] == "93000"
    assert terms["effective_date"] == "2026-03-26"
    # The tariff charges per mile plus a flat fee per carload, not a percentage.
    assert terms["fuel_percent"] is None
    assert terms["fuel_per_mile"] is not None
    assert terms["fuel_index"] == "HDF Average Price"
    assert terms["proposal_page"]


def test_a_tariff_is_not_silently_treated_as_a_linehaul_percentage():
    """The approved-terms model must not claim a percentage rule for this PDF."""
    from app.contracts import propose_terms
    from pypdf import PdfReader

    reader = PdfReader(TARIFF_PDF)
    pages = [(i, page.extract_text() or "") for i, page in enumerate(reader.pages, 1)]

    terms = propose_terms(pages, "CBNS")

    assert terms["fuel_percent"] is None
    assert "per mile" in terms["summary"].lower() or "mileage" in terms["summary"].lower()
