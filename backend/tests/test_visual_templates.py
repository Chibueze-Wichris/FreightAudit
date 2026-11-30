"""Regression tests for the reported file: a visual freight invoice template.

The file that was uploaded is a Sumeka-style Excel invoice: a title row, an
issuer block ("Company Name", "Company Address", "Company Phone"), an invoice
block ("Invoice No", "Date Issued", "Ship From", "Ship To"), a line-item table,
and a totals block whose amounts are formulas.

What went wrong, and what these tests lock down:

* "Company Name" was not a recognised carrier label, so the row was rejected
  for a missing carrier, and the file fell through to the AI reader -- which
  returned a row with no carrier attribution and no line items.
* A row with a *rejected* candidate still surfaced a blocking issue next to
  the good row, so the preview said "1 problem reading this file" while
  showing a usable invoice.
* The phone number in the issuer block was read as a charge and summed into
  the billed total.
* Formula totals were invisible unless the file had been re-saved in Excel.
"""
import io

import pytest
from openpyxl import Workbook

from app import llm
from app.notes import texts  # noqa: E402
from app.ingest import parse_upload


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No network in tests: both AI providers behave as if unconfigured."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_get_free_openrouter_models", lambda: [])
    llm.LAST_ERROR = None
    yield


def sumeka_style_xlsx(formulas: bool = True) -> bytes:
    """A freight invoice laid out the way the reported template is.

    The totals are formulas, as they are in a template that was generated
    rather than filled in by hand: `=B13*C13` per line, `=SUM(...)` for the
    subtotal, and a reference for the amount due.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoice"
    ws.merge_cells("A1:D1")
    ws["A1"] = "FREIGHT INVOICE"

    ws["A3"], ws["B3"] = "Company Name", "Swift Logistics"
    ws["A4"], ws["B4"] = "Company Address", "12 Marina Rd, Lagos"
    ws["A5"], ws["B5"] = "Company Phone", "+234 800 000 0000"

    ws["A7"], ws["B7"] = "Invoice No", "INV-2023-008"
    ws["A8"], ws["B8"] = "Date Issued", "2023-07-15"
    ws["A9"], ws["B9"] = "Ship From", "Lagos"
    ws["A10"], ws["B10"] = "Ship To", "Kano"

    for column, label in enumerate(["DESCRIPTION", "QTY", "RATE", "AMOUNT"], start=1):
        ws.cell(row=12, column=column, value=label)

    items = [("Linehaul LAG-KAN", 1, 1800), ("Fuel surcharge", 1, 316.12)]
    for offset, (description, qty, rate) in enumerate(items):
        row = 13 + offset
        ws.cell(row=row, column=1, value=description)
        ws.cell(row=row, column=2, value=qty)
        ws.cell(row=row, column=3, value=rate)
        if formulas:
            ws.cell(row=row, column=4, value=f"=B{row}*C{row}")
        else:
            ws.cell(row=row, column=4, value=round(qty * rate, 2))

    ws["A16"] = "Subtotal"
    ws["A17"] = "TOTAL DUE"
    if formulas:
        ws["D16"] = "=SUM(D13:D14)"
        ws["D17"] = "=D16"
    else:
        ws["D16"] = 2116.12
        ws["D17"] = 2116.12

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def test_the_reported_template_is_read_locally_with_its_real_values(monkeypatch):
    """No AI, no invented fields: the row comes from the document."""
    called = []
    monkeypatch.setattr(llm, "extract_invoice_spreadsheet", lambda text: called.append(text) or [])
    monkeypatch.setattr(llm, "map_invoice_columns", lambda headers, rows: called.append("map") or None)

    result = parse_upload("Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx", sumeka_style_xlsx())

    assert not called, "the local reader must not need the AI for this file"
    assert result.engine == "document"
    assert len(result.invoices) == 1, result.as_dict()

    invoice = result.invoices[0]
    assert invoice["reference"] == "INV-2023-008"
    assert invoice["carrier"] == "Swift Logistics"
    assert invoice["invoice_date"] == "2023-07-15"
    assert invoice["billed_total"] == 2116.12
    assert invoice["linehaul"] == 1800.00
    assert invoice["fuel_amount"] == 316.12
    assert not result.blocking_issues, result.as_dict()


def test_a_phone_number_is_never_counted_as_a_charge():
    """The issuer block holds a phone number. It is not $2.348 trillion."""
    result = parse_upload("template.xlsx", sumeka_style_xlsx())

    assert result.invoices[0]["billed_total"] == 2116.12
    assert result.invoices[0]["billed_total"] < 1_000_000


def test_formula_totals_are_calculated_without_re_saving_in_excel():
    result = parse_upload("template.xlsx", sumeka_style_xlsx(formulas=True))

    assert result.invoices[0]["billed_total"] == 2116.12
    assert any("formula" in note.lower() for note in result.notes)
    assert not any("re-save" in warning.lower() for warning in result.warnings)


def test_a_good_row_is_never_shown_next_to_a_blocking_file_problem():
    """The invariant the reported preview broke: rows and file problems are
    different things, and a usable row means the file was read."""
    result = parse_upload("template.xlsx", sumeka_style_xlsx())

    file_blocking = [i for i in result.file_issues if i.blocking]
    assert not file_blocking, [i.as_dict() for i in file_blocking]


def test_a_row_that_cannot_be_read_is_reported_against_that_row_only(monkeypatch):
    """A rejected candidate must not make the file look broken."""
    called = []
    monkeypatch.setattr(llm, "extract_invoice_spreadsheet", lambda text: called.append(text) or [])

    # Same template, but the issuer block names nothing a reader can use.
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "FREIGHT INVOICE"
    ws["A3"], ws["B3"] = "Invoice No", "INV-2023-008"
    ws["A4"], ws["B4"] = "Total", 2116.12
    buffer = io.BytesIO()
    wb.save(buffer)

    result = parse_upload("template.xlsx", buffer.getvalue())

    assert result.invoices == []
    assert not called, "the AI must not replace a row the local reader rejected"
    assert result.row_issues, "the rejected row must be reported"
    assert all(issue.scope == "row" for issue in result.row_issues)
    assert any(issue.code == "missing_carrier" for issue in result.row_issues)
    # The file-level summary is separate, and it is the only blocking issue.
    assert any(issue.code == "rows_rejected" for issue in result.file_issues)


def test_an_invoice_with_no_linehaul_says_the_fuel_cannot_be_checked():
    """A total on its own cannot be reconciled against a fuel rate."""
    csv_bytes = (
        b"reference,carrier,invoice_date,billed_total\n"
        b"INV-9,Swift Logistics,2023-07-15,2116.12\n"
    )
    result = parse_upload("total-only.csv", csv_bytes)

    assert [r["reference"] for r in result.invoices] == ["INV-9"]
    assert any(issue.code == "unverifiable_fuel" for issue in result.file_issues)
    warnings = texts(result.invoices[0].get("warnings"))
    assert any("linehaul" in warning.lower() for warning in warnings)
    # It is a note, not a blocker: the invoice can still be audited.
    assert not [i for i in result.file_issues if i.blocking]


def test_an_unlabelled_company_name_is_still_found_in_the_issuer_block():
    """Some templates type the carrier's name with no label above it."""
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "FREIGHT INVOICE"
    ws["A3"] = "Swift Logistics"
    ws["A4"] = "12 Marina Rd, Lagos"
    ws["A6"], ws["B6"] = "Invoice No", "INV-2023-008"
    ws["A7"], ws["B7"] = "Date Issued", "2023-07-15"
    ws["A9"], ws["B9"] = "Linehaul LAG-KAN", 1800
    ws["A10"], ws["B10"] = "TOTAL DUE", 1800
    buffer = io.BytesIO()
    wb.save(buffer)

    result = parse_upload("template.xlsx", buffer.getvalue())

    assert result.invoices, result.as_dict()
    assert result.invoices[0]["carrier"] == "Swift Logistics"
    assert result.invoices[0]["billed_total"] == 1800.00


def test_the_sheet_title_is_never_read_as_the_carrier():
    """"FREIGHT INVOICE" contains the word freight; it is not a company."""
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "FREIGHT INVOICE"
    ws["A3"], ws["B3"] = "Invoice No", "INV-2023-008"
    ws["A4"], ws["B4"] = "Total", 1800
    buffer = io.BytesIO()
    wb.save(buffer)

    result = parse_upload("template.xlsx", buffer.getvalue())

    assert result.invoices == []
    assert any(issue.code == "missing_carrier" for issue in result.row_issues)


@pytest.mark.parametrize("order", ["company_first", "carrier_first"])
def test_a_specific_carrier_label_beats_a_generic_company_block(order):
    """A template may print both; the carrier is the one it names as such."""
    rows = [("Company Name", "Template Owner Ltd"), ("Carrier", "Northstar Freight")]
    if order == "carrier_first":
        rows.reverse()

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "FREIGHT INVOICE"
    for offset, (label, value) in enumerate(rows, start=3):
        ws.cell(row=offset, column=1, value=label)
        ws.cell(row=offset, column=2, value=value)
    ws["A6"], ws["B6"] = "Invoice No", "INV-2023-008"
    ws["A7"], ws["B7"] = "Total", 1800
    buffer = io.BytesIO()
    wb.save(buffer)

    result = parse_upload("template.xlsx", buffer.getvalue())

    assert result.invoices, result.as_dict()
    assert result.invoices[0]["carrier"] == "Northstar Freight"
