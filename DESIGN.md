# FreightAudit AI — design and engineering system

## Tokens
See `REFERENCE.md`; all UI color values derive from that baseline. Type sizes: 28, 22, 16, 14, 12 px. Spacing: 4, 8, 12, 16, 24, 32 px. Borders 1px; radii 6px controls, 10px panels.

## Interface patterns
- **Workspace navigation:** stable routes for Overview, Audits, Contracts, Claims; one active location.
- **Evidence table:** dense, sortable/filterable rows; no color-only status; source-linked detail.
- **Finding detail:** rule, billed/allowed math, contract version, source page, extraction state, reviewer decision.
- **Upload flow:** accepted formats and size stated; visible parse/validation errors; preview extracted fields before audit.
- **Destructive/financial actions:** explicit confirmation; no sending or payment hold in MVP.

## Invoice ingestion contract
`backend/app/ingest.py` is the only entry point for uploaded documents. It returns rows or a typed reason, never both halves of a lie.

- **No fabricated values.** A row is emitted only if `billed_total > 0`, and both `reference` and `carrier` were read from the file. Missing values are never defaulted to the file name, "Unknown Carrier", or today's date.
- **Shapes, not assumptions.** A sheet is classified as a flat table (header row plus invoice rows) or a document (title/metadata block, line items, totals). A visual template is one invoice, not one row per line item.
- **Numbers are re-derived.** Every amount passes through `fields.parse_amount` / `parse_percent` / `parse_date`; an AI reply is validated by the same code, so a hallucinated total cannot reach the preview.
- **A formula is a value.** A template that computes its own totals (`=B13*C13`, `=SUM(D13:D14)`) is calculated here, so the file does not have to be opened and re-saved in Excel first. A formula outside that subset is reported as such, never guessed at.
- **A metadata row is never a charge.** "Company Phone | +234 800 000 0000" is a pair, not a line item. Rows are classified before any amount is read.
- **Failures are typed, scoped, and actionable.** Issues carry `code`, `field`, `row`, `blocking`, `scope`, and `hints`. Scope `file` is about the file; scope `row` is about one row that was dropped. An unreadable file is a 4xx that explains itself, and a usable preview never shows a file-level problem.
- **A missing linehaul is said out loud.** An invoice with a total but no linehaul is flagged `unverifiable_fuel` and the note is carried into the audit, so it cannot be mistaken for a clean result.
- **A missing fuel figure is said out loud, and differently from a zero.** `fuel_stated` records whether the document stated a fuel figure at all. "This document states no fuel surcharge" and "this document bills no fuel" are different facts; only the first is true when the figure is absent. An absent figure is marked unverifiable and never rendered as `$0.00`.
- **A number is read the way the workbook shows it.** A cell stores a value and a format separately, and the format is what the author saw: `2116.125` under `$#,##0.00` *displays* `$2,116.13`, and `0.05` under `0.0%` displays `5%`. `numberformat.display_text()` renders the cell; `fields.round_half_up()` rounds it the way a spreadsheet does, so halves go up.
- **The total is bridged, not asserted.** `reconcile.build_bridge()` assembles the components from the document's own numbers — item sum, discount, subtotal, tax or VAT — and checks them. The bridge is rebuilt server-side from the components the reader found, so a bridge edited in the browser cannot become the stored truth, and the stored bridge's total is pinned to the stored billed total. An unexplained residual is shown as "Other charges (not itemised)" and clears the reconciling flag; a rate is never forced to fit.
- **Ambiguity is surfaced, not guessed.** A day/month-ambiguous date is parsed day-first and flagged in `warnings` beside the row.
- **Duplicate keys are stable.** Fingerprint = carrier + reference + total, plus date only when a date was read.
- **AI is an adapter.** `llm.ai_extractor()` is consulted only after local reading fails, and `DISABLE_AI=1` removes it entirely.

## Engineering decisions
- Next.js App Router frontend; FastAPI backend; SQLAlchemy persistence with PostgreSQL in deployment and SQLite for local tests.
- One external audit interface accepts normalized invoice and approved contract terms and returns findings with deterministic evidence. Rule implementations are pure functions; persistence, parsing, and PDF generation are adapters behind separate modules.
- Uploads are parsed locally. The optional AI adapter receives extracted *text* only when a local reader finds nothing, and never for the deterministic CSV/XLSX path; `DISABLE_AI=1` disables it. Scanned/image PDFs fail clearly rather than silently inventing data.
- Invoice ingestion is preview-then-confirm. Contract extraction is proposed, not active, until a human approves terms.
- Auth is single-workspace email/password; secrets are environment variables. No default credentials.
- Decisions to resolve with real fixtures: rate-sheet formats, fuel index source and exact effective-date conventions, duplicate-key policy, accessorial clauses, role model, retention policy, and deployment storage.

## Decision log
- 2026-11-28: **The total is bridged, not asserted.** A preview showing "$2,025.00 linehaul, $0.00 fuel, $2,116.13 total" asks the reviewer to trust arithmetic they cannot see. The document actually says items $2,025.00 less a 5% discount ($101.25) gives $1,923.75, plus 10% VAT ($192.375, shown $192.38) gives $2,116.13. The bridge is built from the document's own numbers, each line carrying the cell it came from, and it is checked: if the parts do not add up the gap is named and the bridge says it does not reconcile. The bridge is rebuilt server-side at audit time from the components the reader found, so a bridge edited in the browser cannot become the stored truth.
- 2026-11-28: **A number is read the way the workbook shows it.** A cell stores a value and a format separately, and the format is what the author saw. Reading the raw number lost both the total (a stored `2116.125` under `$#,##0.00` displays `$2,116.13`) and the rates (a discount stored as `0.05` under `0.0%` was read as `0.05%` rather than `5%`). Rounding follows the spreadsheet rule -- halves go up -- after normalising to the 15 significant digits a spreadsheet works with, so binary float noise cannot tip an exact half. The exact invoice now reads `$2,116.13` on both the CSV and XLSX paths.
- 2026-11-28: Real samples in hand (a template export, a published fuel surcharge tariff). Three changes: a row is classified by its **label**, not by its numbers, so a date row that repeats the total stays metadata; a line-item table is read through its **own header row**, so the description and the amount come from the right columns; and the **party the invoice pays** is the carrier when no party is labelled -- flagged for confirmation, because a wrong carrier matches the wrong contract.
- 2026-11-28: The fuel rule follows the approved terms. A percentage contract checks the linehaul; a per-mile contract checks the miles. A tariff is never proposed as a percentage because it is not one. Terms that took effect after the invoice was written do not apply to it, and that is reported.
- 2026-11-28: **A rule that cannot run is reported.** `audit.unchecked_rules` answers "was this invoice checked?" -- an invoice with no findings is only reassuring if the rules actually ran. Unchecked rules are carried on the invoice and shown as "Not fully checked".
- 2026-11-28: Visual invoice templates are read locally, in full. Three changes: the carrier label table now covers how templates actually name the issuer ("Company Name", "Company Details", "Shipper", "Vendor Company"), with an issuer-block fallback for a name typed without a label; a formula total is *calculated* here rather than requiring a re-save in Excel; and a metadata row is never a charge (a phone number in the issuer block used to be summed into the billed total). The AI adapter no longer replaces a row the local reader read and rejected.
- 2026-11-28: Issues are scoped. A problem with one row is reported against that row; a problem with the file is reported against the file. A preview can no longer show a usable invoice and announce "1 problem reading this file" at the same time.
- 2026-11-28: Ingestion rewritten around `ingest.py` (see contract above). Root cause of the "Unknown Carrier / $0.00 / 6 identical rows" preview: a visual Excel template was read as if row 1 were a header row, then missing fields were defaulted. Rows can no longer be fabricated.
- 2026-11-23: MVP agreed as audit + editable dispute PDF; no claim sending/tracking.
- 2026-11-23: deterministic duplicate and fuel checks first; nuanced accessorial rules deferred.
- 2026-11-23: local-only document processing; CSV/XLSX and text PDFs first; scanned OCR deferred.
- 2026-11-23: Finance/controller primary user; deployable single-org pilot; hosted UI + PostgreSQL.
