"""Regression tests for invoice ingestion.

The bug these lock down: a visual invoice template (Someka-style XLSX: title
block, merged cells, blank rows, a line-item table, a totals block) was parsed
as if row 1 were a header row. Every cell then failed to map to a canonical
field, and `normalize()` silently filled in the gaps:

    reference    = file name
    carrier      = "Unknown Carrier"
    invoice_date = today
    billed_total = 0.00

The preview therefore showed plausible-looking invoice rows that were entirely
fabricated. These tests assert the invariant that replaces it: **a row is only
emitted when its values came from the document, and every row carries a real
billed amount**; anything else is reported as a typed issue instead.
"""
import io
from datetime import date, datetime

import pytest
from openpyxl import Workbook

from app import llm
from app.ingest import parse_upload


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No network in tests: both AI providers behave as if unconfigured."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])
    llm.LAST_ERROR = None
    yield


def someka_like_xlsx() -> bytes:
    """A freight invoice sheet laid out the way a visual Excel template is.

    Row 1 is a merged title, rows 2-6 are metadata, row 8 is the item header,
    rows 9-12 are line items, rows 14-16 are totals. Only a human sees that
    structure; a `csv.DictReader`-style "row 1 is the header" read does not.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice"
    ws.merge_cells("A1:D1")
    ws["A1"] = "FREIGHT INVOICE"
    ws.merge_cells("A2:D2")
    ws["A2"] = "Someka Example Template"

    ws["A4"], ws["B4"] = "Invoice #", "FR-2026-0042"
    ws["A5"], ws["B5"] = "Invoice Date", datetime(2026, 11, 14)
    ws["A6"], ws["B6"] = "Carrier", "Northstar Freight"
    ws["A7"], ws["B7"] = "Lane", "ABJ-LAG"

    header_row = 9
    for col, label in enumerate(["DESCRIPTION", "QTY", "RATE", "AMOUNT"], start=1):
        ws.cell(row=header_row, column=col, value=label)

    items = [
        ("Linehaul ABJ-LAG", 1, 1000.00, 1000.00),
        ("Fuel surcharge 25%", 1, 250.00, 250.00),
        ("Loading", 1, 75.00, 75.00),
        ("Documentation", 1, 25.00, 25.00),
    ]
    for i, item in enumerate(items):
        for col, value in enumerate(item, start=1):
            ws.cell(row=header_row + 1 + i, column=col, value=value)

    ws["A15"], ws["D15"] = "SUBTOTAL", 1350.00
    ws["A16"], ws["D16"] = "TOTAL", 1350.00

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def flat_csv() -> bytes:
    return (
        b"inv_no,vendor_name,inv_date,total_amount,base_rate,fsc_amount,lane\n"
        b"INV-1001,Northstar Freight,2026-11-01,1250.00,1000.00,250.00,ABJ-LAG\n"
        b"INV-1002,Northstar Freight,2026-11-02,1200.00,1000.00,200.00,ABJ-KAN\n"
    )


def test_visual_template_is_read_as_one_invoice_not_zero_rows():
    result = parse_upload("Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx", someka_like_xlsx())

    assert result.engine.startswith("document"), result.as_dict()
    assert len(result.invoices) == 1, result.as_dict()
    invoice = result.invoices[0]
    assert invoice["reference"] == "FR-2026-0042"
    assert invoice["carrier"] == "Northstar Freight"
    assert invoice["invoice_date"] == "2026-11-14"
    assert invoice["billed_total"] == 1350.00
    assert invoice["linehaul"] == 1000.00
    assert invoice["fuel_amount"] == 250.00


def test_no_row_ever_carries_a_fabricated_field():
    result = parse_upload("template.xlsx", someka_like_xlsx())
    for invoice in result.invoices:
        assert invoice["billed_total"] > 0, invoice
        assert invoice["carrier"] != "Unknown Carrier", invoice
        assert invoice["reference"] != "template.xlsx", invoice
        assert invoice["invoice_date"] != date.today().isoformat(), invoice


def test_flat_table_still_yields_one_row_per_invoice_with_aliases():
    result = parse_upload("carrier-export.csv", flat_csv())

    assert result.engine == "table"
    assert [r["reference"] for r in result.invoices] == ["INV-1001", "INV-1002"]
    assert result.invoices[0]["carrier"] == "Northstar Freight"
    assert result.invoices[0]["invoice_date"] == "2026-11-01"
    assert result.invoices[0]["billed_total"] == 1250.00
    assert result.invoices[0]["fuel_amount"] == 250.00
    assert not result.issues


def test_unreadable_sheet_reports_a_typed_issue_instead_of_inventing_zero_rows():
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Notes"
    ws["A2"] = "No invoice data here"
    buf = io.BytesIO()
    wb.save(buf)

    result = parse_upload("notes.xlsx", buf.getvalue())

    assert result.invoices == []
    assert result.blocking_issues, "an unreadable file must explain itself"


def test_bad_numeric_cell_is_an_issue_not_a_whole_file_500():
    csv_bytes = (
        b"reference,carrier,invoice_date,billed_total\n"
        b"INV-1,Northstar Freight,2026-11-01,not-a-number\n"
        b"INV-2,Northstar Freight,2026-11-02,900.00\n"
    )
    result = parse_upload("mixed.csv", csv_bytes)

    assert [r["reference"] for r in result.invoices] == ["INV-2"]
    assert any(i.field == "billed_total" for i in result.issues)


def test_currency_and_european_numbers_parse_without_error():
    csv_bytes = (
        b"reference,carrier,invoice_date,billed_total\n"
        b'INV-1,Northstar Freight,2026-11-01,"$1,250.00"\n'
        b'INV-2,Northstar Freight,02/11/2026,"(75.50)"\n'
    )
    result = parse_upload("money.csv", csv_bytes)

    assert result.invoices[0]["billed_total"] == 1250.00
    assert result.invoices[0]["invoice_date"] == "2026-11-01"


def test_ai_fallback_cannot_reintroduce_fabricated_rows(monkeypatch):
    """The reported failure: a hallucinated column map made every row $0.00.

    The gate must reject those rows no matter which engine produced them.
    """
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(
        llm,
        "map_invoice_columns",
        lambda headers, rows: {"FREIGHT INVOICE": "reference", "None": "carrier"},
    )
    monkeypatch.setattr(llm, "extract_invoice_spreadsheet", lambda text: None)

    result = parse_upload("template.xlsx", someka_like_xlsx())

    for invoice in result.invoices:
        assert invoice["billed_total"] > 0
        assert invoice["carrier"] != "Unknown Carrier"
    # Either the local parser still wins, or the AI rows were rejected with a reason.
    assert result.invoices or result.issues
