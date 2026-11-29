"""The coercion contract: what counts as a number, a percentage, and a date.

These are the rules every ingested row depends on, so they are asserted
directly rather than only through a file fixture.
"""
import io

import pytest
from openpyxl import Workbook

from app import llm
from app.notes import texts  # noqa: E402
from app.fields import cell_text, header_key, parse_amount, parse_date, parse_percent
from app.ingest import fingerprint, parse_upload
from app.ingest_errors import UnsupportedFile


@pytest.mark.parametrize(
    "raw,expected",
    [
        (1250, 1250.0),
        ("1250.00", 1250.0),
        ("$1,250.00", 1250.0),
        ("1 250,00", 1250.0),          # narrow space + European decimal
        ("1.250,00", 1250.0),          # European thousands
        ("(75.50)", -75.5),            # accounting negative
        ("-1,200", -1200.0),
        ("250.00 USD", 250.0),
        ("N25,000", 25000.0),
        ("25%", 25.0),
        ("", None),
        ("-", None),
        ("n/a", None),
        ("Fuel surcharge 25%", None),  # a label that happens to contain a number
        ("tbd", None),
        ("FR-9", None),               # an invoice number is not an amount
        ("INV-1001", None),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [(25, 25.0), ("25%", 25.0), ("25", 25.0), (0.25, 25.0), ("", None), ("cost", None)],
)
def test_parse_percent(raw, expected):
    assert parse_percent(raw) == expected


@pytest.mark.parametrize(
    "raw,iso,ambiguous",
    [
        ("2026-11-14", "2026-11-14", False),
        ("2026/11/14", "2026-11-14", False),
        ("11/14/2026", "2026-11-14", False),   # month-first forced by 14 > 12
        ("02/11/2026", "2026-11-02", True),    # day-first, flagged
        ("2.11.2026", "2026-11-02", True),
        ("14 Nov 2026", "2026-11-14", False),
        ("Nov 14, 2026", "2026-11-14", False),
        ("2026-11-14T09:30:00", "2026-11-14", False),
        ("14/11/26", "2026-11-14", False),   # 14 cannot be a month
        ("not a date", None, False),
        ("", None, False),
    ],
)
def test_parse_date(raw, iso, ambiguous):
    assert parse_date(raw) == (iso, ambiguous)


def test_parse_date_handles_excel_serials():
    assert parse_date(46320)[0].startswith("2026-")


def test_header_key_normalises_real_headers():
    assert header_key("Inv #") == "inv"
    assert header_key("Invoice No.") == "invoice_no"
    assert header_key("TOTAL AMOUNT") == "total_amount"
    assert header_key("Fuel Surcharge %") == "fuel_surcharge"
    assert cell_text(None) == ""
    assert cell_text(1250.0) == "1250"


def test_fingerprint_is_stable_and_ignores_missing_date_placeholder():
    a = fingerprint({"carrier": "RoadCo", "reference": "R-1", "billed_total": 100.0, "invoice_date": "2026-11-01"})
    b = fingerprint({"carrier": "roadco", "reference": "r-1", "billed_total": 100.0, "invoice_date": "2026-11-01"})
    assert a == b
    # An undated row gets a stable key rather than one seeded with today's date.
    undated = fingerprint({"carrier": "RoadCo", "reference": "R-1", "billed_total": 100.0, "invoice_date": ""})
    assert undated == fingerprint({"carrier": "RoadCo", "reference": "R-1", "billed_total": 100.0})
    assert undated != a


def test_unsupported_extension_is_rejected_by_type():
    with pytest.raises(UnsupportedFile):
        parse_upload("rates.docx", b"whatever")


def _formula_workbook(total_formula: str) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"], sheet["B1"] = "Invoice #", "FR-9"
    sheet["A2"], sheet["B2"] = "Carrier", "Northstar Freight"
    sheet["A4"], sheet["B4"] = "Total", total_formula  # no cached value on write
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_formula_only_workbook_is_calculated_locally(monkeypatch):
    """A template that computes its own totals must still be readable.

    The file was never opened in Excel, so it holds a formula and no cached
    result. The total used to be missing entirely; now it is calculated here.
    """
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])

    result = parse_upload("formulas.xlsx", _formula_workbook("=1000+250"))

    assert [r["billed_total"] for r in result.invoices] == [1250.0]
    assert result.engine == "document"
    assert not result.blocking_issues
    assert any("formula" in note.lower() for note in result.notes)


def test_unreadable_formula_totals_still_explain_themselves(monkeypatch):
    """A formula outside the supported subset is reported, never guessed at."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])

    result = parse_upload("formulas.xlsx", _formula_workbook('=VLOOKUP(A1,Sheet2!A:B,2,FALSE)'))

    assert result.invoices == []
    assert result.blocking_issues
    hints = " ".join(h for issue in result.blocking_issues for h in issue.hints)
    assert "re-save" in hints.lower() or "formula" in hints.lower()
    assert any("formula" in w.lower() for w in texts(result.warnings))
