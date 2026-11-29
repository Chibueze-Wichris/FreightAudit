"""Rebuild the sample invoice template as a formula-driven workbook.

`examples/someka-invoice-export.csv` is the CSV export of a freight invoice
template. That export shows what the workbook *displays*; the template itself
computes its own totals. This script rebuilds the workbook from the export,
with the amounts as the formulas the template uses, so the two paths can be
compared:

    CSV export   -> $1,923.75 subtotal, $2,116.13 total (already rounded)
    workbook     -> =SUM(...)*(1-discount), then *(1+VAT), rounded for display

That difference is the point: 2,025.00 x 0.95 x 1.10 is exactly 2,116.125,
and a spreadsheet rounds that half *up* to 2,116.13.

The numbers are written as numbers with the number formats the template uses,
because a workbook stores a value and a format separately -- and the value
alone (2,116.125) is not what the author saw (2,116.13).

Run from `backend/`:  python tools/build_sample_template.py
"""
from __future__ import annotations

import csv
import io
import os
import re

from openpyxl import Workbook
from openpyxl.styles import Font

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SOURCE = os.path.join(ROOT, "examples", "someka-invoice-export.csv")
TARGET = os.path.join(ROOT, "examples", "someka-invoice-template.xlsx")

# The cells the template computes, and the formulas it uses (1-based rows).
DISCOUNT_ROW = 33  # Discount Rate
SUBTOTAL_ROW = 34  # Sub Total
VAT_ROW = 35  # VAT Rate
TOTAL_ROW = 36  # TOTAL
ITEM_HEADER_ROW = 17
FIRST_ITEM_ROW = 18
LAST_ITEM_ROW = 22
AMOUNT_DUE_ROW = 8  # the amount-due callout beside the invoice date

MONEY_FORMAT = '$#,##0.00'
NUMBER_FORMAT = '#,##0.00'

_NUMERIC = re.compile(r"^-?\$?\d{1,3}(?:,\d{3})*(?:\.\d+)?$|^-?\d+(?:\.\d+)?$")


def _as_number(text: str):
    """A cell that holds only a number is a number in the workbook."""
    stripped = text.strip()
    if not stripped or not _NUMERIC.match(stripped):
        return None
    return float(stripped.replace("$", "").replace(",", ""))


def build() -> bytes:
    with open(SOURCE, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle))

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Invoice"

    for index, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            if not value.strip():
                continue
            cell = sheet.cell(row=index, column=column)

            if column == 8 and FIRST_ITEM_ROW <= index <= LAST_ITEM_ROW:
                cell.value = f"=C{index}*G{index}"  # qty x unit price
                cell.number_format = MONEY_FORMAT
            elif column == 3 and FIRST_ITEM_ROW <= index <= LAST_ITEM_ROW:
                number = _as_number(value)
                cell.value = int(number) if number is not None else value
                cell.number_format = "0"
            elif column == 8 and index == DISCOUNT_ROW:
                cell.value = 0.05
                cell.number_format = "0.0%"
            elif column == 8 and index == VAT_ROW:
                cell.value = 0.1
                cell.number_format = "0%"
            elif column == 8 and index == SUBTOTAL_ROW:
                cell.value = f"=SUM(H{FIRST_ITEM_ROW}:H{LAST_ITEM_ROW})*(1-H{DISCOUNT_ROW})"
                cell.number_format = MONEY_FORMAT
            elif column == 8 and index == TOTAL_ROW:
                cell.value = f"=H{SUBTOTAL_ROW}*(1+H{VAT_ROW})"
                cell.number_format = MONEY_FORMAT
            elif column == 7 and index == AMOUNT_DUE_ROW:
                cell.value = f"=H{TOTAL_ROW}"
                cell.number_format = MONEY_FORMAT
            else:
                number = _as_number(value)
                if number is None:
                    cell.value = value
                else:
                    cell.value = int(number) if number.is_integer() else number
                    cell.number_format = NUMBER_FORMAT

    sheet["C2"].font = Font(bold=True)
    sheet["C3"].font = Font(bold=True)
    sheet["C7"].font = Font(bold=True)
    for column in range(3, 9):
        sheet.cell(row=ITEM_HEADER_ROW, column=column).font = Font(bold=True)
    for column in range(1, 9):
        sheet.column_dimensions[chr(64 + column)].width = 18

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


if __name__ == "__main__":
    with open(TARGET, "wb") as handle:
        handle.write(build())
    print(f"wrote {TARGET}")
