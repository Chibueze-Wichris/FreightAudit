# Feedback log

A place for the reviewer to leave notes each turn. The agent reads this file
before starting work and answers anything unanswered at the bottom of the
current turn's entry.

**How to use it:** append a block under the newest turn heading. Plain text is
fine — sentences, bullet points, a screenshot description, or a pasted error.
The agent treats anything here as an instruction to act on, not as background.

The agent updates the "Response" line of each turn it has worked on, so the
history shows what was done about what was asked.

---

## Turn 2026-11-28 — round 4: the XLSX total and the preview reconciliation

### Feedback

_Your feedback goes here._

### Response

Round 4 is complete. The two standing items from round 3 are closed:

**The `$2,116.12` total is fixed, and the fix is the spreadsheet's, not
Python's.** `backend/app/fields.py` now owns `round_half_up()` /
`round_money()`, which round halves *up* after normalising to the 15
significant digits a spreadsheet works with. `backend/app/numberformat.py`
(new) renders a cell the way Excel renders it — value and format together —
so a total stored as `2116.125` under `$#,##0.00` is reported as
`$2,116.13`, and a discount stored as `0.05` under `0.0%` is read as `5%`.
The exact invoice now shows `$2,116.13` on both the CSV and XLSX paths.

**The preview now visibly bridges the total.** `backend/app/reconcile.py`
(new) builds the component bridge from the document's own numbers and checks
it. The preview shows, with the cell each line came from:

```
Freight line items      $2,025.00    Invoice!H18:H22
Discount (5%)           − $101.25    Invoice!H33
Subtotal                $1,923.75    Invoice!H34
VAT (10% of the subtotal)  $192.38    Invoice!H35
Billed total            $2,116.13    Invoice!H36
```

The bridge is built by the reader, carried on the row, rebuilt server-side
from the components the reader found (so a bridge edited in the browser
cannot become the stored truth), persisted with the invoice, and rendered in
both the preview and the audit list.

**The fuel invariant now holds.** A document that states no fuel figure
produces an explicit "not stated" warning rather than a `$0.00` that reads
as "fuel was checked and was zero". The warning is persisted with the
invoice, so the invoice shows "Not fully checked" rather than a clean result.

**Two honest limits worth stating.** The exact uploaded `.xlsx` is no longer
on disk; `examples/someka-invoice-template.xlsx` is a faithful
*reconstruction* rebuilt from the exact CSV export with the template's own
formulas and formats, and it is labelled as such. And the historical
`examples/sumeka-style-template.xlsx` is a synthetic fixture — it is
inspected and parses correctly, but it is not the user's workbook and is
not treated as one.

**Verification.** Backend 134 passed (1 deprecation warning), pyflakes clean,
TypeScript clean, `next build` succeeded. Live HTTP run through the frontend
proxy: preview, audit, and stored bridge all show the bridge above and
`$2,116.13`.
