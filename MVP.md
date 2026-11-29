# FreightAudit AI — MVP

What this product is, in the terms a reviewer can check. Scope is fixed and
deliberately small: detect freight invoice over-billing against approved
terms, show the arithmetic, and let a human decide.

## The problem

A freight controller receives carrier invoices and a published fuel surcharge
tariff. Reading each invoice by hand to check the fuel surcharge is slow,
and the mistakes that matter are arithmetic: a surcharge computed on the
wrong base, a flat fee missed, a rate applied before its effective date.

## The MVP

1. **Import invoice rows.** CSV, XLSX, and text-based PDF, read locally. A
   preview shows every field that was read, with the cell each came from.
2. **Read approved terms.** A published tariff PDF is read into a
   *proposed* set of terms — tariff number, effective date, rate, carriers
   covered, fuel index band. A human approves before it can flag anything.
3. **Show the arithmetic.** The preview and the stored invoice carry a
   reconciliation bridge: the line items, the discount, the subtotal, the
   tax or VAT, and the billed total, each with the cell it came from. The
   visible components add up to the visible total, or the gap is named.
4. **Audit.** Deterministic checks against approved terms: fuel percentage,
   fuel per mile plus flat fee per carload, and duplicates. Findings carry
   the rule, the billed and allowed amounts, the variance, and the evidence.
5. **Review and dispute.** Each finding shows the rule, the math, the
   contract version, and the source page. The reviewer can dismiss it or
   mark it disputed, and produce a dispute PDF.

Explicitly **not** in the MVP: sending claims, tracking claim status,
payments, multi-role access, OCR of scanned PDFs, accessorial clauses
beyond what is already implemented, and automated remediation.

## Who it is for

A finance controller or freight auditor in a single organisation, working
from a carrier export and a rate sheet, who needs to know which invoices are
worth questioning before spending time on them.

## The rules that matter

- **No fabricated values.** A row appears only when a positive billed total,
  an invoice reference, and a carrier were read from the file. Missing values
  are never defaulted to the file name, "Unknown Carrier", or today's date.
- **A formula is a value.** A template that computes its own totals is
  calculated locally, so the file need not be re-saved in Excel first.
- **A number is read the way the workbook shows it.** Values and formats are
  read together, so a total stored as `2116.125` and displayed as
  `$2,116.13` is reported as `$2,116.13`, and a rate stored as `0.05` under
  a `0.0%` format is read as `5%`.
- **Rounding matches a spreadsheet.** Halves go up. `2116.125` is `2116.13`.
- **The visible components reconcile.** When a preview shows a total, it
  shows the parts that make it up: items, discount, tax, subtotal, total,
  each with the cell it came from. If the parts do not add up, the gap is
  named and the bridge says it does not reconcile — a bridge is never bent
  to make the arithmetic work.
- **A metadata row is never a charge.** Rows are classified by their label
  before any amount is read.
- **A rule that cannot run is reported.** "No findings" is only reassuring if
  the rules actually ran; unchecked rules are shown as "Not fully checked".
- **A missing fuel figure is stated.** "This document states no fuel
  surcharge" and "this document bills no fuel" are different facts. Only
  the first is true when the figure is absent, so an absent figure is
  marked unverifiable and never shown as `$0.00`.
- **Terms are never applied retroactively.** A tariff that took effect after
  the invoice date does not govern it, and that is said out loud.
- **A mileage-based tariff stays mileage-based.** Per-mile plus a flat fee
  per carload is never converted into a percentage of linehaul.
- **AI is an adapter, never a rescue.** It is consulted only after local
  reading fails, receives extracted text only, and its output is re-derived
  by the same validation as a local read. `DISABLE_AI=1` removes it.

## How it is judged

A reviewer uploads a real carrier export and a real rate sheet, and checks:

1. Every previewed row matches the source document, field for field.
2. Every displayed total matches the source document exactly.
3. The parts shown add up to the total shown.
4. A rule that could not run is named as such, not silently skipped.
5. An invoice the system cannot read produces a clear reason, not a row of
   zeroes.

## What the reviewer should see

For the exact sample invoice, the preview shows:

```
Freight line items        $2,025.00    Invoice!H18:H22
Discount (5%)             − $101.25    Invoice!H33
Subtotal                  $1,923.75    Invoice!H34
VAT (10% of the subtotal)   $192.38    Invoice!H35
Billed total              $2,116.13    Invoice!H36
```

and the fuel column reads "not stated", because the document says nothing
about fuel.

## Status

See `WORKLOG.md` for what has been built and verified, `AGENT_NOTES.md` for
open threads, and `FEEDBACK.md` for the reviewer's notes each round.
