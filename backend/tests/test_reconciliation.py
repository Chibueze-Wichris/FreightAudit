"""Tests for the money rounding, the display format, and the bridge.

The exact invoice is $2,116.13. Its arithmetic is $2,025.00 less a 5%
discount ($101.25) gives $1,923.75, plus 10% VAT ($192.375, shown as $192.38)
gives $2,116.13. Two things have to hold for that number to be honest:

* The rounding has to be the spreadsheet's, not Python's. `round(2116.125, 2)`
  is 2116.12 because Python rounds halves to even; a spreadsheet shows
  2116.13. An invoice that is off by a cent is still an invoice that does not
  reconcile.
* The components have to be shown. A total on its own asks the reviewer to
  trust arithmetic they cannot see, and a bridge that only adds up because a
  number was moved is worse than no bridge at all.

The bridge also has to be honest when it cannot be built. A total-only
invoice has nothing to reconcile, and a stated tax rate that does not support
the billed total must not be forced into the bridge to make it fit.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import layout  # noqa: E402
from app.fields import normalise, round_half_up, round_money  # noqa: E402
from app.ingest import parse_upload  # noqa: E402
from app.notes import texts  # noqa: E402
from app.numberformat import display_text  # noqa: E402
from app.reconcile import build_bridge  # noqa: E402

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples")
INVOICE_CSV = os.path.join(EXAMPLES, "someka-invoice-export.csv")
INVOICE_XLSX = os.path.join(EXAMPLES, "someka-invoice-template.xlsx")


# ---------------------------------------------------------------------------
# Rounding
# ---------------------------------------------------------------------------


def test_an_exact_half_rounds_up_like_a_spreadsheet():
    """2116.125 is $2,116.13 in a spreadsheet, not $2,116.12."""
    assert round_half_up(2116.125, 2) == 2116.13
    assert round(2116.125, 2) == 2116.12, "Python rounds halves to even"


def test_the_tax_line_rounds_up_to_the_cent():
    """10% of $1,923.75 is $192.375, which is shown as $192.38."""
    assert round_half_up(1923.75 * 10 / 100, 2) == 192.38


def test_money_rounds_two_places():
    assert round_money(2116.125) == 2116.13
    assert round_money(2025) == 2025.0
    assert round_money(0) == 0.0


def test_rounding_ignores_the_float_noise_that_float_arithmetic_adds():
    """0.1 + 0.2 is 0.30000000000000004; money is 0.30."""
    assert round_money(0.1 + 0.2) == 0.30


# ---------------------------------------------------------------------------
# Display format
# ---------------------------------------------------------------------------


def test_a_number_displays_with_separators():
    """A cell with no format is shown in the General style: no separators."""
    assert display_text(2116.13, None) == "2116.13"
    assert display_text(2025.0, None) == "2025"
    assert display_text(2025.0, "#,##0") == "2,025"


def test_a_percentage_displays_as_a_percentage():
    assert display_text(0.05, "0.0%") == "5.0%"
    assert display_text(0.1, "0%") == "10%"


def test_a_currency_displays_with_its_affixes():
    assert display_text(2116.13, '"$"#,##0.00') == "$2,116.13"
    assert display_text(1923.75, '"$"#,##0.00') == "$1,923.75"


def test_display_keeps_a_percentage_from_being_read_as_a_dollar_amount():
    """A cell formatted as a percent holds 0.05, not 5.00."""
    assert display_text(0.05, "0.0%") == "5.0%"
    assert display_text(0.05, None) == "0.05"


def test_display_rounds_half_up_like_the_sheet_it_comes_from():
    assert display_text(2116.125, '"$"#,##0.00') == "$2,116.13"


def test_normalise_keeps_fifteen_significant_digits():
    """Excel shows 15 significant digits; beyond that it shows zeros."""
    assert float(normalise(1.23456789012345678)) == 1.23456789012346


# ---------------------------------------------------------------------------
# The bridge
# ---------------------------------------------------------------------------


def test_the_bridge_adds_up_for_the_exact_invoice():
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=10.0,
        total=2116.13,
        linehaul=2025.00,
    )

    assert bridge is not None
    assert bridge["reconciles"] is True
    assert bridge["total"] == 2116.13
    amounts = {line["kind"]: line["amount"] for line in bridge["lines"]}
    assert amounts["items"] == 2025.00
    assert amounts["discount"] == -101.25
    assert amounts["subtotal"] == 1923.75
    assert amounts["tax"] == 192.38


def test_the_bridge_names_the_tax_the_way_the_document_does():
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=10.0,
        total=2116.13,
        tax_label="VAT",
    )

    labels = [line["label"] for line in bridge["lines"]]
    assert any(label.startswith("VAT (10%") for label in labels), labels


def test_the_bridge_reports_a_total_that_does_not_add_up():
    """The components must not be bent to make the total work."""
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=10.0,
        total=2200.00,
    )

    assert bridge["reconciles"] is False
    assert any("not explained" in note for note in bridge["notes"]), bridge["notes"]


def test_the_bridge_refuses_to_force_a_tax_that_does_not_fit():
    """A stated 10% tax that cannot produce the total is reported, not applied."""
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=10.0,
        total=2500.00,
    )

    kinds = [line["kind"] for line in bridge["lines"]]
    assert "tax" not in kinds, bridge["lines"]
    assert any("does not reconcile" in note for note in bridge["notes"]), bridge["notes"]


def test_the_bridge_uses_the_tax_basis_the_total_supports():
    """Tax on the line items is used when that is what makes the total work."""
    bridge = build_bridge(
        items_total=1000.00,
        subtotal=None,
        discount_rate=None,
        tax_rate=10.0,
        total=1100.00,
    )

    assert bridge["reconciles"] is True
    labels = [line["label"] for line in bridge["lines"]]
    assert any("of the line items" in label for label in labels), labels


def test_a_total_only_invoice_has_nothing_to_reconcile():
    """No items and no subtotal means there is no bridge to build."""
    assert build_bridge(
        items_total=None,
        subtotal=None,
        discount_rate=None,
        tax_rate=None,
        total=2116.13,
    ) is None


# ---------------------------------------------------------------------------
# Fuel that was not stated
# ---------------------------------------------------------------------------


def read_csv_text(text):
    return parse_upload("invoices.csv", text.encode())


def test_an_invoice_that_states_no_fuel_says_so():
    """"This document says nothing about fuel" is not "no fuel billed"."""
    result = read_csv_text(
        "Reference,Carrier,Date,Linehaul,Total\n"
        "INV-Z-1,Acme Freight,2023-07-15,1000.00,1000.00\n"
    )

    invoice = result.invoices[0]
    assert invoice["fuel_stated"] is False
    warnings = " ".join(texts(invoice.get("warnings")))
    assert "no fuel surcharge" in warnings
    assert "not stated" in warnings


def test_every_note_carries_the_kind_it_asks_for():
    """A note that needs an answer is not the same as a neutral fact.

    The invoice preview used to render all three of its notes identically in
    amber, so a reviewer could not tell which one needed them.
    """
    from app.ingest import parse_upload

    with open(INVOICE_XLSX, "rb") as handle:
        result = parse_upload("someka-invoice-template.xlsx", handle.read())

    notes = result.invoices[0]["warnings"]
    assert all(n["kind"] in ("confirm", "unverifiable", "note") for n in notes), notes

    by_text = " ".join(texts(notes))
    assert "Confirm it is the party being billed" in by_text
    assert "does not name a linehaul" in by_text
    assert "no fuel surcharge" in by_text

    # The carrier needs a person to answer; the derived linehaul is a fact.
    carrier_note = next(n for n in notes if "party being billed" in n["text"])
    linehaul_note = next(n for n in notes if "does not name a linehaul" in n["text"])
    fuel_note = next(n for n in notes if "no fuel surcharge" in n["text"])
    assert carrier_note["kind"] == "confirm"
    assert linehaul_note["kind"] == "note"
    assert fuel_note["kind"] == "unverifiable"


def test_an_invoice_that_states_zero_fuel_is_not_flagged():
    """A document that says $0.00 fuel has said no fuel was billed."""
    result = read_csv_text(
        "Reference,Carrier,Date,Linehaul,Fuel Amount,Total\n"
        "INV-Z-2,Acme Freight,2023-07-15,1000.00,0.00,1000.00\n"
    )

    invoice = result.invoices[0]
    assert invoice["fuel_stated"] is True
    assert invoice["fuel_amount"] == 0.0
    assert "no fuel surcharge" not in " ".join(texts(invoice.get("warnings")))


def test_an_ai_read_that_says_no_fuel_is_not_shown_as_zero():
    """The AI is asked for null, not 0, when the document has no fuel line.

    A 0 here would claim "no fuel was billed" when the document says nothing
    about fuel at all -- the same lie the local readers avoid.
    """
    from app.ingest import IngestionResult, _accept_rows

    result = IngestionResult(file_name="invoice.pdf", engine="pdf")
    _accept_rows(
        result,
        [
            {
                "reference": "INV-PDF-1",
                "carrier": "Acme Freight",
                "invoice_date": "2023-07-15",
                "billed_total": 1000.0,
                "linehaul": 1000.0,
                "fuel_amount": None,
                "fuel_percent": None,
                "fuel_stated": False,
                "fingerprint": "pdf-1",
            }
        ],
        engine="pdf",
    )

    invoice = result.invoices[0]
    assert invoice["fuel_stated"] is False
    warnings = " ".join(texts(invoice.get("warnings")))
    assert "no fuel surcharge" in warnings


def test_a_file_level_warning_is_graded_too():
    """A note about the file says the same thing a note about a row does.

    The file-level list and the row-level list are read in the same panel,
    so a note that needs an answer cannot look like a neutral fact in one
    of them and a question in the other.
    """
    from app.ingest import IngestionResult

    result = IngestionResult(file_name="book.xlsx", engine="document")
    result.warnings.append(
        {
            "text": "This workbook calculates 12 of its amounts with formulas.",
            "kind": "unverifiable",
        }
    )

    file_warnings = result.review_warnings()
    assert file_warnings, "the file-level warning must survive"
    assert file_warnings[0]["kind"] == "unverifiable"
    assert file_warnings[0]["text"].startswith("This workbook calculates")

    # A row's own warnings belong to that row, not to the file list.
    result.invoices.append({"reference": "INV-1", "warnings": [{"text": "row note", "kind": "note"}]})
    assert [w["text"] for w in result.review_warnings()] == [
        "This workbook calculates 12 of its amounts with formulas."
    ]


def test_the_bridge_keeps_its_evidence():
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=10.0,
        total=2116.13,
        evidence={"items": "Invoice!H18:H22", "subtotal": "Invoice!H34"},
    )

    sources = {line["kind"]: line.get("source") for line in bridge["lines"]}
    assert sources["items"] == "Invoice!H18:H22"
    assert sources["subtotal"] == "Invoice!H34"


def test_the_bridge_marks_an_amount_the_document_does_not_itemise():
    bridge = build_bridge(
        items_total=2025.00,
        subtotal=1923.75,
        discount_rate=5.0,
        tax_rate=None,
        total=2116.13,
    )

    labels = [line["label"] for line in bridge["lines"]]
    assert "Other charges (not itemised)" in labels, labels


# ---------------------------------------------------------------------------
# The rebuilt workbook
# ---------------------------------------------------------------------------


def read_xlsx():
    with open(INVOICE_XLSX, "rb") as handle:
        return parse_upload("someka-invoice-template.xlsx", handle.read())


def read_csv():
    with open(INVOICE_CSV, "rb") as handle:
        return parse_upload("someka-invoice-export.csv", handle.read())


def test_the_rebuilt_workbook_reads_the_same_as_the_exact_csv():
    """The workbook and the CSV export are the same invoice in two formats."""
    xlsx = read_xlsx().invoices[0]
    csv = read_csv().invoices[0]

    assert xlsx["reference"] == csv["reference"] == "INV-2023-008"
    assert xlsx["carrier"] == csv["carrier"] == "Swift Logistics"
    assert xlsx["invoice_date"] == csv["invoice_date"] == "2023-07-15"
    assert xlsx["billed_total"] == csv["billed_total"] == 2116.13
    assert xlsx["linehaul"] == csv["linehaul"] == 2025.00


def test_the_rebuilt_workbook_reads_without_a_blocking_issue():
    result = read_xlsx()

    assert not [i for i in result.file_issues if i.blocking], result.as_dict()
    assert not [i for i in result.row_issues if i.blocking], result.as_dict()


def test_the_rebuilt_workbook_carries_a_reconciling_bridge():
    result = read_xlsx()

    bridge = result.invoices[0].get("bridge")
    assert bridge, result.invoices[0]
    assert bridge["reconciles"] is True
    assert bridge["total"] == 2116.13
    amounts = {line["kind"]: line["amount"] for line in bridge["lines"]}
    assert amounts["items"] == 2025.00
    assert amounts["discount"] == -101.25
    assert amounts["subtotal"] == 1923.75
    assert amounts["tax"] == 192.38


def test_the_bridge_lines_point_at_the_cells_they_came_from():
    result = read_xlsx()

    sources = [line.get("source") for line in result.invoices[0]["bridge"]["lines"]]
    assert all(source for source in sources), sources


def test_the_exact_csv_also_carries_a_bridge():
    """The CSV export is the same invoice, so it bridges the same way."""
    result = read_csv()

    bridge = result.invoices[0].get("bridge")
    assert bridge, result.invoices[0]
    assert bridge["reconciles"] is True
    assert bridge["total"] == 2116.13


def test_the_workbook_shows_the_total_the_spreadsheet_shows():
    """The rendered cell text is what a reviewer sees in Excel."""
    with open(INVOICE_XLSX, "rb") as handle:
        grids = layout.grids_from_xlsx(handle.read())

    text = " ".join(cell for grid in grids for row in grid.cells for cell in row)
    assert "$2,116.13" in text
    assert "$1,923.75" in text
    assert "5.0%" in text
    assert "10%" in text
