"""Read a spreadsheet's *meaning*, not just its cells.

A carrier invoice export is usually a flat table. A carrier's Excel invoice
template is usually not: it opens with a merged title, then label/value pairs
("Invoice #" | "FR-2026-0042"), then a blank row, then an item table, then a
totals block. Treating the first row of that document as a header column set
produces rows whose every field is unknown -- which is exactly how a preview
ends up showing six identical invoices with "Unknown Carrier" and $0.00.

This module exposes two functions:

* `sniff(grid)` -- which of the two shapes does this sheet have?
* `read_documents(grid)` -- read every invoice out of the document shape.

The flat-table shape is read by `ingest.py` (it needs a different output type),
so both paths converge on the same validated invoice rows there.

Layout detection *proposes*; validation *decides*. `ingest.py` tries the shape
sniffing suggests and falls back to the other one if it yields no invoice. That
keeps one unusual template from producing silent nonsense.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from openpyxl import load_workbook

from .fields import cell_text, header_key, parse_amount, parse_date, parse_percent

MAX_SHEETS = 5
MAX_ROWS = 20000

# Header aliases used to recognise a flat table. Deliberately broader than the
# canonical map in ingest.py: layout detection only needs a hint that a row is
# a header, and false positives are corrected by validation later.
_TABLE_HINTS = {
    "invoice", "invoice_no", "invoice_number", "inv", "inv_no", "reference", "ref",
    "pro", "pro_number", "bol", "bol_number", "bill_no", "load_id", "shipment_id",
    "carrier", "carrier_name", "vendor", "vendor_name", "scac", "trucker",
    "date", "invoice_date", "inv_date", "bill_date", "ship_date",
    "total", "billed_total", "amount", "total_amount", "grand_total", "invoice_total",
    "total_due", "amount_due", "total_charges", "net_amount",
    "linehaul", "base_rate", "freight_charge", "base_freight",
    "fuel", "fuel_amount", "fuel_surcharge", "fsc", "fsc_amount", "fuel_charge",
    "fuel_percent", "fuel_pct", "fsc_percent", "lane", "route",
}

# Document-shape metadata labels. Exact match on the normalised label, because a
# loose match would turn a line item ("Fuel surcharge 25%") into a header.
_LABELS = {
    "reference": {
        "invoice", "invoice_no", "invoice_number", "invoice_num", "invoice_id", "invoice_hash",
        "inv", "inv_no", "inv_num", "reference", "ref", "reference_no", "bill_no",
        "bill_number", "pro", "pro_no", "pro_number", "bol", "bol_number", "document_no",
        "invoice_number_field",
    },
    "carrier": {
        "carrier", "carrier_name", "vendor", "vendor_name", "bill_from", "from", "company",
        "seller", "supplier", "trucker", "hauler", "transport_company", "issued_by",
    },
    "invoice_date": {
        "date", "invoice_date", "inv_date", "bill_date", "issue_date", "issued", "issued_on",
        "ship_date", "pickup_date", "delivery_date", "delivery_date_",
    },
    "billed_total": {
        "total", "grand_total", "invoice_total", "total_due", "amount_due", "balance_due",
        "total_amount", "total_charges", "net_amount", "net_total", "amount",
    },
    "linehaul": {"linehaul", "line_haul", "base_rate", "freight", "freight_charge", "base_freight"},
    "fuel_amount": {"fuel", "fuel_surcharge", "fsc", "fuel_charge", "fuel_cost"},
    "fuel_percent": {"fuel_percent", "fuel_pct", "fsc_percent", "fsc_pct", "surcharge_percent"},
    "lane": {"lane", "route", "service", "origin_destination"},
}

# Labels that identify a totals row rather than an item row.
_TOTAL_LABELS = {
    "subtotal", "sub_total", "total", "grand_total", "amount_due", "balance_due", "total_due",
    "invoice_total", "total_amount", "total_charges", "tax", "vat", "shipping", "discount",
}
_REFERENCE_PATTERN = re.compile(r"\b(?:INV|FR|PRO|BOL|BILL|FSC)[-_ ]?[A-Z]{0,3}[-_ ]?\d[\w-]*\b", re.I)
_DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")


def column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


@dataclass
class Grid:
    """A sheet reduced to text cells, plus anything worth telling the reviewer."""

    name: str
    cells: list[list[str]]
    warnings: list[str] = field(default_factory=list)

    def cell_ref(self, row: int, column: int) -> str:
        return f"{self.name}!{column_letter(column)}{row + 1}"

    def non_empty_rows(self) -> list[tuple[int, list[str]]]:
        return [(i, row) for i, row in enumerate(self.cells) if any(cell_text(c) for c in row)]


@dataclass
class Layout:
    kind: str  # "table" | "document" | "empty"
    header_index: int | None = None
    headers: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Reading bytes into grids
# --------------------------------------------------------------------------


def grids_from_xlsx(content: bytes) -> list[Grid]:
    workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    grids: list[Grid] = []
    for sheet in workbook.worksheets[:MAX_SHEETS]:
        cells = [[cell_text(v) for v in row] for row in sheet.values if row is not None]
        if len(cells) > MAX_ROWS:
            cells = cells[:MAX_ROWS]
        grids.append(Grid(name=sheet.title, cells=cells))
    workbook.close()
    return grids


def grid_from_csv(content: bytes) -> Grid:
    text = _decode(content)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [[cell_text(v) for v in row] for row in csv.reader(io.StringIO(text), dialect)]
    return Grid(name="CSV", cells=rows[:MAX_ROWS])


def grid_from_lines(text: str, name: str = "CSV") -> Grid:
    """Fallback grid for CSV text with inconsistent quoting."""
    rows = [[cell_text(v) for v in next(csv.reader([line]))] for line in text.splitlines() if line.strip()]
    return Grid(name=name, cells=rows[:MAX_ROWS])


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return content.decode("utf-8", errors="replace")


def has_formulas(content: bytes) -> bool:
    """True when the workbook stores formulas, which may lack cached results."""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
        for sheet in workbook.worksheets[:2]:
            for row in sheet.iter_rows(max_row=200):
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.startswith("="):
                        workbook.close()
                        return True
        workbook.close()
    except Exception:
        return False
    return False


# --------------------------------------------------------------------------
# Shape detection
# --------------------------------------------------------------------------


def sniff(grid: Grid) -> Layout:
    """Classify the sheet as a flat table, a visual document, or empty."""
    rows = grid.non_empty_rows()[:40]
    if not rows:
        return Layout(kind="empty")

    for index, row in rows:
        if _looks_like_header(row):
            if _has_tabular_body(grid, index):
                return Layout(kind="table", header_index=index, headers=[cell_text(c) for c in row])
    return Layout(kind="document")


def _looks_like_header(row: list[str]) -> bool:
    keys = [header_key(c) for c in row if cell_text(c)]
    known = [k for k in keys if k in _TABLE_HINTS]
    if len(known) < 2 or len(known) < len(keys) / 2:
        return False
    # A header row does not carry amounts; a line-item row does.
    return not any(parse_amount(c) not in (None, 0.0) for c in row if cell_text(c))


def _has_tabular_body(grid: Grid, header_index: int) -> bool:
    """Require data rows under the header, so a label band is not mistaken for one."""
    headers = [cell_text(c) for c in grid.cells[header_index]]
    width = sum(1 for h in headers if h)
    if width < 2:
        return False
    filled_rows = 0
    for row in grid.cells[header_index + 1 : header_index + 6]:
        filled = sum(1 for c in row if cell_text(c))
        if filled >= max(2, width // 2):
            filled_rows += 1
    return filled_rows >= 1


# --------------------------------------------------------------------------
# Document shape
# --------------------------------------------------------------------------


def read_documents(grid: Grid) -> list[dict]:
    """Read every invoice out of a visual/document-layout sheet.

    Returns raw candidate rows (canonical keys, unvalidated). Each row records
    the cell it came from so findings can cite the source. `ingest.py` runs the
    result through the same validation as any other row, so a misread here
    surfaces as an issue rather than as a fabricated invoice.
    """
    blocks = _split_blocks(grid)
    invoices = []
    for rows in blocks:
        invoice = _read_block(grid, rows)
        if invoice:
            invoices.append(invoice)
    return invoices


def _split_blocks(grid: Grid) -> list[list[tuple[int, list[str]]]]:
    """Split a sheet at each new invoice reference, so multi-invoice sheets work."""
    blocks: list[list[tuple[int, list[str]]]] = [[]]
    seen_reference = False
    for index, row in grid.non_empty_rows():
        if _is_reference_label(row):
            if seen_reference and blocks[-1]:
                blocks.append([])
            seen_reference = True
        blocks[-1].append((index, row))
    return [b for b in blocks if b]


def _is_reference_label(row: list[str]) -> bool:
    for value in row:
        key = header_key(value)
        if key and key in _LABELS["reference"]:
            return True
    return False


def _read_block(grid: Grid, rows: list[tuple[int, list[str]]]) -> dict | None:
    scalar: dict[str, object] = {}
    sources: dict[str, str] = {}
    items: list[tuple[str, float]] = []
    item_total = 0.0
    has_items = False

    for index, row in rows:
        filled = [c for c in row if cell_text(c)]
        # A label/value pair is a *sparse* row ("Invoice #" | "FR-1"). A row with
        # three or more filled cells is an item row (description, qty, rate,
        # amount) and must not be read as metadata, or `Linehaul | 1 | 1000`
        # would record a $1 linehaul.
        if len(filled) <= 2:
            for column, value in enumerate(row):
                text = cell_text(value)
                if not text:
                    continue
                target = _label_field(header_key(text))
                if not target:
                    continue
                neighbour = _neighbour_value(row, column)
                if neighbour is None:
                    continue
                if target not in scalar:
                    scalar[target] = neighbour
                    sources[target] = grid.cell_ref(index, _value_column(row, column))
                elif target == "billed_total":
                    scalar[target] = neighbour  # last total wins: grand total follows subtotal

        amount = _row_amount(row)
        if amount is not None:
            label = _row_label(row)  # raw text: "Fuel surcharge 25%" keeps its percent sign
            key = header_key(label)
            if key in _TOTAL_LABELS or key.startswith(("total", "subtotal", "grand")):
                if "billed_total" not in scalar or key.startswith("grand"):
                    scalar["billed_total"] = amount
                    sources["billed_total"] = grid.cell_ref(index, _amount_column(row))
            elif key:
                has_items = True
                item_total += amount
                items.append((label, amount))

    invoice = _assemble(grid, rows, scalar, sources, items, item_total, has_items)
    return invoice


def _label_field(key: str) -> str | None:
    for target, labels in _LABELS.items():
        if key in labels:
            return target
    return None


def _neighbour_value(row: list[str], column: int):
    """The first non-empty cell to the right of a label, if it is a value."""
    for candidate in row[column + 1 : column + 4]:
        text = cell_text(candidate)
        if not text:
            continue
        return candidate if header_key(text) not in _TABLE_HINTS or parse_amount(text) is not None else None
    return None


def _value_column(row: list[str], column: int) -> int:
    for offset, candidate in enumerate(row[column + 1 : column + 4], start=column + 1):
        if cell_text(candidate):
            return offset
    return column


def _row_label(row: list[str]) -> str:
    """The first cell that reads as words, not as a figure.

    Presence of two or more letters is the test, so "Fuel surcharge 25%" is a
    label even though a trailing number parses as an amount.
    """
    for value in row:
        text = cell_text(value)
        if text and re.search(r"[A-Za-z]{2,}", text):
            return text
    return ""


def _row_amount(row: list[str]) -> float | None:
    """The right-most amount in the row, preferring cells that are purely numeric.

    A description cell such as "Fuel surcharge 25%" contains a number but is not
    a charge, so plain numeric cells win and labelled cells are only a fallback.
    """
    texts = [cell_text(c) for c in row if cell_text(c)]
    plain = [parse_amount(t) for t in texts if not re.search(r"[A-Za-z]{2,}", t)]
    plain = [amount for amount in plain if amount is not None]
    if plain:
        return plain[-1]
    loose = [amount for amount in (parse_amount(t) for t in texts) if amount is not None]
    return loose[-1] if loose else None


def _amount_column(row: list[str]) -> int:
    for column in range(len(row) - 1, -1, -1):
        if parse_amount(row[column]) is not None:
            return column
    return len(row) - 1


def _assemble(grid, rows, scalar, sources, items, item_total, has_items) -> dict | None:
    """Turn collected metadata and item lines into one candidate invoice row."""
    reference = _as_text(scalar.get("reference")) or _search(rows, _REFERENCE_PATTERN)
    total = parse_amount(scalar.get("billed_total"))
    if total in (None, 0.0) and has_items:
        total = round(item_total, 2)
        sources.setdefault("billed_total", "sum of item amounts")

    linehaul = parse_amount(scalar.get("linehaul"))
    fuel = parse_amount(scalar.get("fuel_amount"))
    fuel_percent = parse_percent(scalar.get("fuel_percent"))
    for label, amount in items:
        key = header_key(label)
        if linehaul is None and any(hint in key for hint in ("linehaul", "freight", "base_rate")):
            linehaul = amount
        if ("fuel" in key or key.startswith("fsc")) and fuel is None:
            fuel = amount
        if fuel_percent is None and ("fuel" in key or key.startswith("fsc")):
            # The raw label still carries the billed percentage: "Fuel surcharge 25%".
            percent = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", label, re.I)
            if percent:
                fuel_percent = float(percent.group(1))

    date_text, _ = parse_date(scalar.get("invoice_date"))
    if date_text is None:
        date_text, _ = parse_date(_search(rows, _DATE_PATTERN))

    if total in (None, 0.0) and linehaul in (None, 0.0) and fuel in (None, 0.0):
        return None  # nothing financial here: not an invoice block

    return {
        "reference": reference or "",
        "carrier": _as_text(scalar.get("carrier")) or "",
        "invoice_date": date_text or "",
        "billed_total": total,
        "linehaul": linehaul,
        "fuel_amount": fuel,
        "fuel_percent": fuel_percent,
        "lane": _as_text(scalar.get("lane")) or "",
        "source_page": 1,
        "_source_cells": sources,
    }


def _as_text(value) -> str:
    text = cell_text(value)
    return text if len(text) <= 200 else text[:200]


def _search(rows, pattern) -> str | None:
    for _, row in rows:
        for value in row:
            match = pattern.search(cell_text(value))
            if match:
                return match.group(0)
    return None
