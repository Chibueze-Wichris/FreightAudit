"""Invoice ingestion: one deep module behind one function.

    result = parse_upload(name, bytes) -> IngestionResult

Behind that interface sit four engines and the rules that pick between them:

1. `table`     -- a flat sheet with a header row (CSV exports, XLSX exports).
2. `document`  -- a visual invoice template read by `layout.py`.
3. `pdf`       -- text-based PDF invoices (local text extraction; no OCR).
4. `ai`        -- an optional model call, used only when a local engine finds
                  nothing, and never trusted without re-derivation.

Three invariants hold for every result, whichever engine produced it. They are
what the original preview violated:

* **No row without a real amount.** `billed_total` must be > 0 and must have
  come from a document, an AI reply, or a sum of itemised amounts.
* **No fabricated identity.** A row whose carrier or reference could not be
  read is rejected, not labelled "Unknown Carrier" / the file name.
* **No silent success.** If nothing can be read, the result says why, in
  `issues`, with a hint. It never returns rows full of zeroes, and it never
  returns an empty list without an explanation.

Warnings (an ambiguous date, a total that came from a sum) travel with the row
so the review screen can show them next to the invoice.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import documents, layout, llm
from .fields import cell_text, header_key, parse_amount, parse_date, parse_percent, round_money
from .ingest_errors import IngestIssue, TooManyRows, UnreadableFile, UnsupportedFile
from .notes import CONFIRM, NOTE, UNVERIFIABLE, note, normalise

MAX_ROWS = 5000
MAX_BYTES = 25 * 1024 * 1024
SUPPORTED_EXTENSIONS = {"csv", "xlsx", "xlsm", "pdf"}

# Canonical field <- header aliases. Header lookup goes through `header_key`,
# so `Inv #`, `INV_NO`, and `invoice no` all arrive here as `inv_no`.
ALIASES: dict[str, str] = {}
for _field, _aliases in {
    "reference": [
        "invoice", "invoice_no", "invoice_number", "invoice_num", "invoice_id", "inv",
        "inv_no", "inv_number", "inv_num", "reference", "ref", "reference_no",
        "bill_no", "bill_number", "doc_no", "document_no", "invoice_hash",
        "pro", "pro_no", "pro_number", "bol", "bol_number", "load_id", "shipment_id",
    ],
    "carrier": [
        "carrier", "carrier_name", "scac", "vendor", "vendor_name", "trucker", "hauler",
        "bill_from", "supplier", "transport_company", "company",
    ],
    "invoice_date": [
        "date", "invoice_date", "inv_date", "bill_date", "ship_date", "pickup_date",
        "delivery_date", "issue_date", "issued", "issued_on",
    ],
    "billed_total": [
        "total", "billed_total", "amount", "total_amount", "invoice_total", "grand_total",
        "net_amount", "net_total", "total_due", "amount_due", "balance_due", "total_charges",
    ],
    "linehaul": [
        "linehaul", "line_haul", "base_rate", "freight_charge", "freight_charges",
        "base_freight", "freight", "transport_charge",
    ],
    "fuel_amount": [
        "fuel", "fuel_amount", "fuel_surcharge", "fsc", "fsc_amount", "fuel_charge",
        "fuel_cost", "surcharge",
    ],
    "fuel_percent": [
        "fuel_percent", "fuel_pct", "fsc_percent", "fsc_pct", "surcharge_percent",
        "fuel_rate", "fuel_index",
    ],
    "lane": ["lane", "route", "origin_destination", "service"],
    "miles": [
        "miles", "mileage", "distance", "miles_travelled", "miles_traveled",
        "trip_miles", "route_miles", "miles_hauled",
    ],
}.items():
    for _alias in _aliases:
        ALIASES[_alias] = _field

NUMERIC_FIELDS = ("billed_total", "linehaul", "fuel_amount", "fuel_percent", "miles")
DEFAULTS: dict[str, Any] = {
    "linehaul": 0.0,
    "miles": 0.0,
    "fuel_amount": 0.0,
    "fuel_percent": 0.0,
    "lane": "",
    "source_page": 1,
}


@dataclass
class IngestionResult:
    file_name: str
    engine: str
    invoices: list[dict] = field(default_factory=list)
    issues: list[IngestIssue] = field(default_factory=list)
    # File-level warnings. Each carries the kind that says what it asks of
    # the reviewer, like the notes attached to a row.
    warnings: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    truncated: bool = False

    @property
    def blocking_issues(self) -> list[IngestIssue]:
        """Every issue that stopped something from being imported."""
        return [i for i in self.issues if i.blocking]

    @property
    def file_issues(self) -> list[IngestIssue]:
        """Issues about the file as a whole, as opposed to a single row."""
        return [i for i in self.issues if i.scope == "file"]

    @property
    def row_issues(self) -> list[IngestIssue]:
        """Issues about rows that were read but could not be imported."""
        return [i for i in self.issues if i.scope == "row"]

    @property
    def partial(self) -> bool:
        return bool(self.invoices) and bool(self.row_issues)

    def review_warnings(self) -> list[dict[str, str]]:
        """Warnings about the file as a whole.

        A row's own warnings travel on that row, next to the row's numbers.
        Repeating them here as well meant every warning appeared twice: once
        in the list above the preview and once beside the invoice it was
        about. The file-level list is for the file.
        """
        seen, out = set(), []
        for warning in self.warnings:
            item = normalise(warning)
            if not item["text"] or item["text"] in seen:
                continue
            seen.add(item["text"])
            out.append(item)
        return out

    def as_dict(self) -> dict[str, Any]:
        """The API payload. Rows keep `warnings`; block-level warnings are separate."""
        return {
            "file_name": self.file_name,
            "engine": self.engine,
            "count": len(self.invoices),
            "rows": self.invoices,
            "issues": [i.as_dict() for i in self.issues],
            "file_issues": [i.as_dict() for i in self.file_issues],
            "row_issues": [i.as_dict() for i in self.row_issues],
            "warnings": self.review_warnings(),
            "notes": self.notes,
            "truncated": self.truncated,
            "partial": self.partial,
            "ai_error": llm.LAST_ERROR,
            "notice": "Preview only. Nothing is stored until you confirm the audit.",
        }


def parse_upload(name: str, content: bytes) -> IngestionResult:
    """Read an uploaded file into validated, reviewable invoice rows."""
    file_name = name or "upload"
    extension = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFile("Supported formats: CSV, XLSX, XLSM, and text-based PDF.")
    if len(content) > MAX_BYTES:
        raise IngestIssue("too_large", "Maximum file size is 25 MB.", blocking=True)
    if not content:
        raise UnreadableFile(f"{file_name} is empty.")

    result = IngestionResult(file_name=file_name, engine="none")
    try:
        if extension == "pdf":
            _read_pdf(result, content)
        else:
            _read_spreadsheet(result, content, extension)
    except (UnsupportedFile, UnreadableFile, TooManyRows, IngestIssue):
        raise
    except Exception as exc:  # a corrupt workbook should not surface as a 500
        raise UnreadableFile(f"Could not read {file_name}: {exc}") from exc

    if len(result.invoices) > MAX_ROWS:
        result.invoices = result.invoices[:MAX_ROWS]
        result.truncated = True
    return result


# --------------------------------------------------------------------------
# Spreadsheets
# --------------------------------------------------------------------------


def _read_spreadsheet(result: IngestionResult, content: bytes, extension: str) -> None:
    if extension == "csv":
        grids = [layout.grid_from_csv(content)]
    else:
        grids = layout.grids_from_xlsx(content)
        _describe_formulas(result, grids)

    chosen: tuple[str, list[dict]] | None = None
    for grid in grids:
        sniffed = layout.sniff(grid)
        readers = (
            [("table", lambda g=grid, h=sniffed.header_index: _read_table(g, h)),
             ("document", lambda g=grid: layout.read_documents(g))]
            if sniffed.kind == "table"
            else [("document", lambda g=grid: layout.read_documents(g)),
                  ("table", lambda g=grid: _read_table(g, sniffed.header_index or 0))]
        )
        for kind, reader in readers:
            if kind == "table" and sniffed.header_index is None:
                continue
            rows = reader()
            if rows:
                chosen = (kind, rows)
                break
        if chosen:
            break

    if chosen:
        kind, rows = chosen
        if kind == "document":
            result.notes.append(
                "Recognised an invoice layout (metadata block plus line items) rather than a flat "
                "table; amounts were read from the invoice's own totals."
            )
        _accept_rows(result, rows, engine=kind)

    if not result.invoices:
        result.notes = [n for n in result.notes if "Recognised an invoice layout" not in n]
        # The AI adapter is a fallback for files the local reader could not read
        # at all. If the local reader *did* read this file and rejected the row,
        # an AI read would replace a row we understand with a guess that is
        # usually worse (it drops the carrier and the line items).
        allow_document = not (chosen is not None and chosen[0] == "document")
        _fallback_to_ai(result, _grid_text(grids), grids, allow_document=allow_document)
    if not result.invoices and not result.blocking_issues:
        _explain_empty_spreadsheet(result, grids)


def _describe_formulas(result: IngestionResult, grids: list[layout.Grid]) -> None:
    """Say how the workbook's own formulas were handled."""
    formula_cells = sum(grid.formula_cells for grid in grids)
    if not formula_cells:
        return
    unevaluated = [ref for grid in grids for ref in grid.unevaluated]
    if unevaluated:
        result.warnings.append(
            note(
                f"This workbook calculates {formula_cells} of its amounts with formulas. "
                f"{len(unevaluated)} of them could not be calculated here, so those amounts may be "
                "missing until the file is opened and re-saved in Excel.",
                UNVERIFIABLE,
            )
        )
    else:
        result.notes.append(
            "Totals were calculated from the workbook's own formulas, so the file did not need "
            "to be re-saved in Excel first."
        )


def _read_table(grid: layout.Grid, header_index: int) -> list[dict]:
    headers = [cell_text(c) for c in grid.cells[header_index]]
    rows = []
    for index, row in enumerate(grid.cells[header_index + 1 :], start=header_index + 2):
        if not any(cell_text(c) for c in row):
            continue
        record = {headers[i]: value for i, value in enumerate(row) if i < len(headers) and cell_text(headers[i])}
        record["_row_number"] = index
        rows.append(record)
    return rows


def _grid_text(grids: list[layout.Grid]) -> str:
    lines = []
    for grid in grids:
        for row in grid.cells[:120]:
            line = ",".join(cell_text(c) for c in row).strip(",")
            if line.replace(",", "").strip():
                lines.append(line)
    return "\n".join(lines)[:15000]


def _fallback_to_ai(
    result: IngestionResult,
    raw_text: str,
    grids: list[layout.Grid],
    allow_document: bool = True,
) -> None:
    """Ask the AI adapter only after local reading has failed.

    The mapping call is attempted first: it corrects header names that the
    alias table does not know, and the amounts are then re-read locally.
    Whole-document extraction is the last resort, and only when the local
    reader found nothing at all -- `allow_document` is False when the local
    reader did read the file and the rows it read were the ones rejected.
    """
    if not raw_text.strip():
        return
    before = result.engine
    headers = _guess_header(grids)
    if headers:
        mapping = llm.map_invoice_columns(headers, _sample_rows(grids))
        if mapping:
            result.notes.append("AI mapped unrecognised column headers; amounts were re-read locally.")
            rows = _read_table_with_mapping(grids, mapping)
            if rows:
                _accept_rows(result, rows, engine="ai-columns")
                if result.invoices:
                    result.engine = "ai-columns"
                    return
    if result.invoices or not allow_document:
        return
    ai_rows = llm.extract_invoice_spreadsheet(raw_text)
    if ai_rows:
        result.notes.append(f"Local parsing found no invoice rows; rows came from an AI read ({llm.LAST_PROVIDER or 'model'}) and were validated.")
        _accept_rows(result, ai_rows, engine="ai-document")
    else:
        result.engine = before


def _guess_header(grids: list[layout.Grid]) -> list[str]:
    for grid in grids:
        sniffed = layout.sniff(grid)
        if sniffed.kind == "table":
            return sniffed.headers
    return []


def _sample_rows(grids: list[layout.Grid]) -> list[dict]:
    for grid in grids:
        sniffed = layout.sniff(grid)
        if sniffed.kind == "table" and sniffed.header_index is not None:
            headers = sniffed.headers
            return [
                dict(zip(headers, row))
                for row in grid.cells[sniffed.header_index + 1 : sniffed.header_index + 4]
            ]
    return []


def _read_table_with_mapping(grids: list[layout.Grid], mapping: dict[str, str]) -> list[dict]:
    out = []
    for grid in grids:
        sniffed = layout.sniff(grid)
        if sniffed.kind != "table" or sniffed.header_index is None:
            continue
        headers = [cell_text(c) for c in grid.cells[sniffed.header_index]]
        for index, row in enumerate(grid.cells[sniffed.header_index + 1 :], start=sniffed.header_index + 2):
            record = {
                headers[i]: value
                for i, value in enumerate(row)
                if i < len(headers) and cell_text(headers[i])
            }
            record["_row_number"] = index
            record["_column_map"] = mapping
            out.append(record)
    return out


def _explain_empty_spreadsheet(result: IngestionResult, grids: list[layout.Grid]) -> None:
    if all(not grid.non_empty_rows() for grid in grids):
        result.issues.append(
            IngestIssue(
                "empty_sheet",
                "The workbook has no filled cells.",
                blocking=True,
                hints=["Export the invoice sheet again, or upload the CSV version."],
            )
        )
        return
    preview = _grid_text(grids)[:400]
    result.issues.append(
        IngestIssue(
            "no_invoice_recognised",
            "No invoice could be identified in this sheet: no invoice total, invoice number, or carrier was readable.",
            blocking=True,
            hints=[
                "Include a grand total / amount due and an invoice number (or PRO/BOL) in the sheet.",
                "If the totals are formulas, open and re-save the file so Excel stores the calculated values.",
                "A flat CSV export from the carrier's portal is the most reliable input.",
            ],
        )
    )
    result.notes.append(f"First cells read: {preview}")


# --------------------------------------------------------------------------
# PDFs
# --------------------------------------------------------------------------


def _read_pdf(result: IngestionResult, content: bytes) -> None:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    pages: list[tuple[int, str]] = []
    for number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append((number, text))
    if not pages:
        raise IngestIssue(
            "scanned_pdf",
            "This PDF has no selectable text, so it is a scan or image. OCR is not enabled.",
            blocking=True,
            hints=[
                "Upload the original text-based PDF, or a CSV/XLSX export of the invoices.",
                "Invoices pasted into a text or CSV file can be audited without OCR.",
            ],
        )

    rows = llm.extract_invoice_pdf(pages)
    result.engine = "pdf"
    if rows:
        provider = llm.LAST_PROVIDER or "the AI provider"
        result.notes.append(
            f"Invoice fields were read from PDF text by {provider} and validated field by field."
        )
        _accept_rows(result, rows, engine="pdf")
        return
    if rows is not None:
        # The provider read the document and reported that it holds no
        # invoice. That is an answer, not a failure, and it is a different
        # answer from "the read failed".
        _explain_no_invoice(result, pages)
        return
    reason = llm.LAST_ERROR or "the provider returned nothing"
    result.issues.append(
        IngestIssue(
            "pdf_not_extracted",
            f"PDF text was readable but no invoice fields could be extracted ({reason}).",
            blocking=True,
            hints=llm.failure_hints(reason),
        )
    )


def _explain_no_invoice(result: IngestionResult, pages: list[tuple[int, str]]) -> None:
    """Say what the document is, when the read succeeded and found no invoice.

    A document that was read and turned out to hold no invoice is not a
    failure of the tool. The reviewer needs to know what they uploaded, and
    where to take it next.
    """
    kind = documents.classify(pages)
    provider = llm.LAST_PROVIDER or "the AI provider"
    if kind.is_invoice:
        # The document looks like an invoice, so a provider that found none
        # has not read it properly. That is a failed read, not an answer.
        reason = llm.LAST_ERROR or f"{provider} did not find an invoice in it"
        result.issues.append(
            IngestIssue(
                "pdf_not_extracted",
                f"This document looks like an invoice, but its fields could not be read ({reason}).",
                blocking=True,
                hints=llm.failure_hints(reason) + documents.read_failure_advice(kind),
            )
        )
        return

    result.notes.append(
        f"The document was read by {provider}; it holds no invoice, so there is nothing to audit."
    )
    result.issues.append(
        IngestIssue(
            "not_an_invoice",
            (
                "This document was read, but it does not contain an invoice to audit. "
                f"It looks like {kind.label} ({documents.evidence_phrase(kind)})."
            ),
            blocking=True,
            hints=documents.advice(kind),
        )
    )


# --------------------------------------------------------------------------
# Validation: where fabricated rows die
# --------------------------------------------------------------------------


def _accept_rows(result: IngestionResult, rows: list[dict] | None, engine: str | None = None) -> None:
    """Validate candidate rows and keep the ones that can be audited.

    A row that fails validation is dropped and the reason is recorded against
    that row (scope "row"), never as a problem with the file. A file that
    yielded rows but no usable invoice gets one file-level explanation.
    """
    if engine:
        result.engine = engine
    unverifiable: list[str] = []
    for index, raw in enumerate(rows or []):
        row_number = raw.get("_row_number")
        invoice, issues = validate_row(raw, row_number)
        result.issues.extend(issues)
        if invoice:
            result.invoices.append(invoice)
            if not invoice.get("linehaul") and not invoice.get("fuel_amount"):
                unverifiable.append(invoice["reference"])

    if rows and not result.invoices:
        first = next((i for i in result.issues if i.scope == "row"), None)
        message = (
            f"No invoice could be imported from this file: {first.message}"
            if first
            else "Every row was rejected: none carried a billed amount together with an invoice reference."
        )
        result.issues.append(
            IngestIssue(
                "rows_rejected",
                message,
                blocking=True,
                scope="file",
                hints=[
                    "Check that the sheet contains an invoice number, a carrier name, and a total.",
                    "Check that the total column contains numbers, not text or uncalculated formulas.",
                ],
            )
        )
    elif unverifiable:
        result.issues.append(
            IngestIssue(
                "unverifiable_fuel",
                (
                    f"{len(unverifiable)} invoice(s) have a billed total but no linehaul "
                    f"({', '.join(unverifiable[:3])}), so their fuel surcharge cannot be "
                    "reconciled against an approved rate."
                ),
                field="linehaul",
                blocking=False,
                scope="file",
                hints=[
                    "Upload a version of the invoice that itemises the linehaul, or enter the "
                    "linehaul by hand before auditing.",
                ],
            )
        )


def validate_row(raw: dict, row_number: int | None = None) -> tuple[dict | None, list[IngestIssue]]:
    """Coerce and check one candidate row.

    Returns `(invoice, issues)`. `invoice` is None when the row cannot be
    audited; the issues say exactly which field failed, so the reviewer sees
    "row 7: billed_total is text" instead of a silently zeroed invoice.
    """
    issues: list[IngestIssue] = []
    mapped = _map_fields(raw)
    if not mapped:
        return None, issues  # not an invoice-shaped row at all: skip silently

    def issue(code: str, message: str, field: str | None, blocking: bool = True):
        # Scope "row": this problem is about one candidate row. It must never
        # be reported as a problem with the file, or a good preview looks broken.
        issues.append(
            IngestIssue(code, message, field=field, row=row_number, blocking=blocking, scope="row")
        )

    invoice: dict[str, Any] = {}
    # Notes the reader already knows about (a carrier inferred from the
    # payment recipient, a linehaul derived from the line items). Each one
    # carries its kind, so the preview can tell a question that needs an
    # answer from a fact that does not.
    warnings: list[dict[str, str]] = [
        {**normalise(item), "text": normalise(item)["text"][:300]}
        for item in (raw.get("_warnings") or [])
        if normalise(item)["text"]
    ]

    billed = parse_amount(mapped.get("billed_total"))
    if billed is None:
        if "billed_total" in mapped:
            issue("bad_amount", f"Billed total {mapped['billed_total']!r} is not a number.", "billed_total")
        else:
            issue("missing_total", "Row has no billed total.", "billed_total")
        return None, issues
    if billed <= 0:
        issue("non_positive_total", "Billed total must be greater than zero.", "billed_total")
        return None, issues
    # Round the way a spreadsheet does: halves go up. `round()` uses banker's
    # rounding, which turned a $2,116.13 invoice into $2,116.12.
    invoice["billed_total"] = round_money(billed)

    reference = _text(mapped.get("reference"))
    if not reference or reference.lower() in {"none", "nan", "n/a"}:
        issue("missing_reference", "Row has no invoice reference (invoice #, PRO, or BOL).", "reference")
        return None, issues
    invoice["reference"] = reference

    carrier = _text(mapped.get("carrier"))
    if not carrier or carrier.lower() in {"none", "nan", "n/a", "unknown carrier", "unknown"}:
        issue("missing_carrier", "Row has no carrier name; fuel and duplicate checks need it.", "carrier")
        return None, issues
    invoice["carrier"] = carrier

    parsed_date, ambiguous = parse_date(mapped.get("invoice_date"))
    if parsed_date is None:
        issue(
            "missing_date",
            "Row has no readable invoice date.",
            "invoice_date",
            blocking=False,
        )
        warnings.append(
            note(
                f"Invoice {reference}: no readable date. Duplicate detection will use the reference and total only.",
                UNVERIFIABLE,
            )
        )
    else:
        invoice["invoice_date"] = parsed_date
        if ambiguous:
            warnings.append(
                note(
                    f"Invoice {reference}: date {mapped.get('invoice_date')!r} is ambiguous (day/month); "
                    f"read as {parsed_date}. Confirm before disputing.",
                    CONFIRM,
                )
            )

    for field_name in ("linehaul", "fuel_amount", "fuel_percent", "miles"):
        if field_name not in mapped:
            invoice[field_name] = DEFAULTS[field_name]
            continue
        parser = parse_percent if field_name == "fuel_percent" else parse_amount
        value = parser(mapped[field_name])
        if value is None:
            issue(
                "bad_number",
                f"{field_name} value {mapped[field_name]!r} is not a number.",
                field_name,
                blocking=False,
            )
            value = DEFAULTS[field_name]
        invoice[field_name] = round(value, 4) if field_name == "fuel_percent" else round_money(value)

    # Did the document state a fuel figure at all? "No fuel was billed" and
    # "this invoice says nothing about fuel" are different facts, and only the
    # first one is a zero. A missing figure has to be reported as unverifiable
    # rather than shown as $0.00.
    #
    # The local readers know this from the document: they only produce a fuel
    # field when they found one. The AI reader is asked to say so explicitly,
    # because it is the only one that cannot tell "absent" from "zero" on its
    # own -- and "0 if not listed" is exactly how a $0.00 that was never on
    # the invoice gets invented.
    if "fuel_stated" in raw:
        fuel_stated = bool(raw["fuel_stated"])
    else:
        fuel_stated = "fuel_amount" in mapped or "fuel_percent" in mapped
    invoice["fuel_stated"] = fuel_stated

    if invoice["fuel_percent"] > 100:
        warnings.append(
            note(
                f"Invoice {reference}: fuel surcharge {invoice['fuel_percent']}% is above 100%; check the column.",
                UNVERIFIABLE,
            )
        )
    if not fuel_stated:
        # The document says nothing about fuel. That is not the same as billing
        # no fuel: any fuel in the total is simply unverifiable, and saying so
        # beats a clean-looking audit that checked nothing.
        warnings.append(
            note(
                f"Invoice {reference}: this invoice states no fuel surcharge, so the fuel cannot be "
                "verified from the document. A $0.00 fuel figure here would mean 'not stated', "
                "not 'no fuel billed'.",
                UNVERIFIABLE,
            )
        )
    if not invoice["linehaul"]:
        warnings.append(
            note(
                f"Invoice {reference}: no linehaul was read, so the fuel surcharge cannot be "
                "reconciled against an approved rate.",
                UNVERIFIABLE,
            )
        )
    bridge = mapped.get("_bridge") or raw.get("_bridge")
    if invoice["linehaul"] and invoice["fuel_amount"] and invoice["billed_total"]:
        implied = invoice["linehaul"] + invoice["fuel_amount"]
        if abs(implied - invoice["billed_total"]) > 0.02:
            # When the bridge itemises the difference, the reviewer should be
            # told what it is made of, not warned that it might be missing.
            itemised = _bridge_extras(bridge, implied)
            if itemised:
                warnings.append(
                    note(
                        f"Invoice {reference}: linehaul + fuel ({implied:,.2f}) is less than the billed "
                        f"total ({invoice['billed_total']:,.2f}). The difference is itemised as "
                        f"{itemised}.",
                        NOTE,
                    )
                )
            else:
                warnings.append(
                    note(
                        f"Invoice {reference}: linehaul + fuel ({implied:,.2f}) differs from the billed total "
                        f"({invoice['billed_total']:,.2f}); other charges may not be itemised.",
                        NOTE,
                    )
                )

    invoice["lane"] = _text(mapped.get("lane"))
    invoice["source_page"] = _coerce_page(mapped.get("source_page"))
    invoice["source_cells"] = mapped.get("_source_cells") or raw.get("_source_cells") or {}
    if row_number is not None:
        invoice["source_cells"] = {**invoice["source_cells"], "row": row_number}
    bridge = mapped.get("_bridge") or raw.get("_bridge")
    if bridge:
        invoice["bridge"] = bridge

    components = mapped.get("_components") or raw.get("_components")
    if components:
        invoice["components"] = components
    # A linehaul the reader worked out from the freight lines is not the same
    # as a linehaul the invoice named, and the row has to say which it is.
    invoice["linehaul_derived"] = bool(raw.get("_linehaul_derived"))
    if warnings:
        invoice["warnings"] = warnings
    invoice["fingerprint"] = fingerprint(invoice)
    return invoice, issues


def _map_fields(raw: dict) -> dict[str, Any]:
    """Resolve a document row's columns to canonical fields.

    Accepts raw headers (from a table), already-canonical keys (from the
    layout reader), and an AI column mapping supplied as `_column_map`.
    """
    mapping = raw.get("_column_map") or {}
    mapped: dict[str, Any] = {}
    for key, value in raw.items():
        if str(key).startswith("_") or key == "warnings":
            continue
        target = None
        if key in DEFAULTS or key in ("reference", "carrier", "invoice_date", "billed_total"):
            target = key
        elif str(key) in mapping:
            target = mapping[str(key)]
        else:
            target = ALIASES.get(header_key(key))
        if not target:
            continue
        if cell_text(value) == "":
            continue
        mapped[target] = value
    if raw.get("_source_cells"):
        mapped["_source_cells"] = raw["_source_cells"]
    if raw.get("_bridge"):
        mapped["_bridge"] = raw["_bridge"]
    if raw.get("_components"):
        mapped["_components"] = raw["_components"]
    return mapped


def _text(value) -> str:
    text = cell_text(value)
    return re.sub(r"\s+", " ", text)[:200]


def _bridge_extras(bridge: dict | None, implied: float) -> str:
    """The bridge lines that make up the difference between the money named
    on the invoice and the total it billed.

    Only used when the bridge reconciles: then these lines are the whole of
    the difference, and naming them is more use to a reviewer than a warning
    that something might be missing.
    """
    if not bridge or not bridge.get("reconciles"):
        return ""
    parts: list[str] = []
    for entry in bridge.get("lines") or []:
        kind = entry.get("kind")
        if kind not in ("minimum", "charge", "tax", "other"):
            continue
        amount = float(entry.get("amount") or 0)
        if abs(amount) < 0.01:
            continue
        label = entry.get("label") or kind
        parts.append(f"{label} ({amount:,.2f})")
    return "; ".join(parts)


def _coerce_page(value) -> int:
    number = parse_amount(value)
    if number is None or number < 1:
        return 1
    return int(number)


def fingerprint(invoice: dict) -> str:
    """Duplicate key: carrier + reference + total, plus the date only when known.

    Including a missing date as "today" (the old behaviour) created a new
    fingerprint for the same invoice on every upload, so duplicates could never
    match. Omitting it deliberately widens matching for undated rows.
    """
    import hashlib

    parts = [
        invoice["carrier"].casefold(),
        invoice["reference"].casefold(),
        f"{invoice['billed_total']:.2f}",
    ]
    if invoice.get("invoice_date"):
        parts.append(invoice["invoice_date"])
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


# Kept for callers that only want the rows.
def normalize(raw: dict, column_map: dict[str, str] | None = None, default_ref: str = "") -> dict:
    invoice, issues = validate_row({**raw, "_column_map": column_map or {}})
    if not invoice:
        raise issues[0] if issues else UnreadableFile("Row could not be read as an invoice.")
    return invoice


def today() -> str:
    return date.today().isoformat()
