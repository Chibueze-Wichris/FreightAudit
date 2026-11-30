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

---

## Turn 2026-11-28 — round 5: the reconciliation bridge and the fuel invariant

### Feedback

_Round 5's request: show the arithmetic, and stop claiming fuel that was
never stated. The preview showed a linehaul, a fuel figure and a total that
did not add up to each other, and the invoice states no fuel figure at all,
so a `$0.00` was asserting something the document never said._

### Response

Round 5 is complete.

**The arithmetic is now visible, with the cell each line came from.**
`backend/app/reconcile.py` (new) builds the component bridge from the
document's own numbers and then checks it — it uses the tax basis the
document's own total actually supports, reports a residual as "Other
charges (not itemised)" rather than forcing a rate to fit, and refuses to
show a tax line the total does not support. The bridge is rebuilt
server-side at audit time from the components the reader found, so a bridge
edited in the browser cannot become the stored truth.

**The fuel invariant holds.** A document that states no fuel figure now
produces an explicit "not stated" warning rather than a `$0.00` that reads
as "fuel was checked and was zero". The warning is persisted, so the
invoice shows "Not fully checked" rather than a clean result.

**Verification.** Backend 136 passed, 1 warning. Pyflakes clean, TypeScript
clean, `next build` succeeded. Reproduced over HTTP through the frontend
proxy: the bridge above shows `reconciles: true` and `total: 2116.13`, and
the stored audit carries the same bridge with its source cells.

---

## Turn 2026-11-29 — round 6: the published documents to test against

### Feedback

_Round 6's request: stop testing against files this project made up, and
test against the documents carriers and agencies actually publish._

### Response

Round 6 is complete. `SOURCES.md` (new) lists the US freight documents
worth testing against, each with its source link and **what it tests** — a
list of claims to check, not a list of downloads.

Three things were read and recorded:

- **The fuel surcharge table carriers actually publish.** Most US LTL
  carriers publish no percentage; they publish a table of a price index and
  the surcharge for each band. A rate expressed as a fraction of a cent —
  one-seventh of a cent per bushel per day — is not a percentage, a
  per-mile rate, or a flat fee, and the reader has to say so rather than
  invent one.
- **The invoice shape LTL carriers actually bill.** Published base rate →
  negotiated discount → minimum charge floor → fuel charged on the raised
  base.
- **The document corpus.** Marine terminal tariffs, a federal supply
  schedule price list, a blank government voucher, the FAR instructions for
  completing it, a warehouse schedule of charges, a state tariff, an ocean
  rate sheet, a fuel surcharge programme.

Every document was opened and read with `pypdf`; each was identified from
its own opening text rather than its file name. The corpus PDFs live under
`examples/user-uploads/`, which is gitignored — they are large, and
`SOURCES.md` already carries their links.

---

## Turn 2026-11-30 — round 7: the AI provider

### Feedback

_Round 7's request: the PDF path was failing, and the failure was reported
as a generic "AI extraction failed" with no way to tell whether the
provider was down or the model id had been retired._

### Response

Round 7 is complete. The PDF path no longer depends on a single provider
or a single model name.

- `backend/app/llm.py` tries **every** configured provider, not just the
  first; tries the one that worked last time first; tries OpenRouter's
  free router before the named free models; continues past a model-level
  403 to the next model; and carries the name of the provider that actually
  answered, so the reader can see who read the file.
- The extraction prompt asks for `null` — not `0` — for an unlisted fuel
  figure, so "the document says nothing about fuel" can never become "the
  document bills no fuel".

Google's own deprecation and model pages were checked before any model id
was changed: `gemini-2.0-flash` was shut down on 2026-06-01, and
`gemini-2.5-flash` is deprecated and routes to `gemini-3.5-flash-lite` on
2026-12-01.

**Verification.** Backend 180 passed, 1 warning. Pyflakes clean, frontend
TypeScript clean. PRs #17–#20 merged as `d82457d`, `dbcf0a4`, `4b53a71`,
`10b816d`; PR #21 (documentation) as `d5142d7`. Both Vercel projects
promoted, with both AI keys present in the production environment.

---

## Turn 2026-11-30 — round 8: the PDF that holds no invoice

### Feedback

_Round 8's request: diagnose and fix the PDF upload error shown with the
sample documents. The upload must distinguish "this document has no
invoice to extract" from "the AI could not read an invoice". For the
supplied corpus the app should recognise government voucher instructions
and blank voucher forms, marine terminal, rail, highway, warehouse and
carrier tariffs and rate sheets, federal price lists and terms, actual fuel
surcharge tariff programmes, and genuine invoices. A non-invoice should
produce an accurate, document-specific explanation and useful next action
rather than "The AI provider could not read this document". Classification
must not fabricate invoice rows or alter accepted invoice data._

### Response

Round 8 is complete.

**An empty answer is not a failed read.** `unwrap_rows` collapsed an empty
list into `None`, so "this document holds no invoice" and "the provider
failed" arrived at the reviewer as one event. They are different answers,
and now different issues in the response (`not_an_invoice` and
`pdf_not_extracted`).

**The document is named, with the words that decided it.** A new
`backend/app/documents.py` classifies a document from its own text and
shows the phrases it matched, so the call can be checked and corrected
rather than taken on trust.

**The title region settles it; the rest of the document only scores.** A
rules tariff has a section on bills of lading, and the FAR instructions
repeat the voucher's own captions — those are evidence of what a document
*talks about*, not of what it *is*.

**A classification never extracts anything.** It only explains a result,
so a wrong call produces a slightly wrong sentence rather than a wrong
invoice. That is what makes a phrase-based judgement acceptable here at
all.

**An invoice-shaped document the provider could not read is still a failed
read.** If the document looks like an invoice and the provider found none,
the provider has not read it properly, and the message says that rather
than calling it "not an invoice".

**Verification.** Backend 214 passed, 1 warning. Pyflakes clean; frontend
`tsc --noEmit` and `next build` clean. All eleven corpus documents were
uploaded through the real `/uploads/preview` route: each returned its own
explanation and next action with zero rows. The browser heading changed to
*"This file holds no invoice to audit"* rather than *"1 problem reading
this file"*, which blamed the file for something the reader did not do.
PR #22 merged as `37def8f`; both Vercel projects promoted.

---

## Turn 2026-11-30 — round 9: the voucher that was an invoice

### Feedback

> Now the audit returns **This file holds no invoice to audit**
>
> - **not an invoice** This document was read, but it does not contain an
>   invoice to audit. It looks like government instructions for completing
>   a voucher form (the text says "Instructions for Completing", "Parent
>   topic", "shall be completed in accordance with").
>   - These are instructions for completing a form, not a bill.
>   - Upload the completed invoice or voucher to audit what was billed.

### Response

Round 9 is complete, and it found a defect of my own making.

**For that file, the app is right.** `16_SF1034_SF1035_payment_instructions.pdf`
is the FAR guidance for completing SF 1034 and SF 1035. It contains no
amounts and no bill, so there is genuinely nothing in it to audit. It now
says so by name instead of blaming the reader.

**But a *completed* SF 1034 was being refused.** The reader could tell a
blank form from the FAR instructions; it could not tell a **filled-in**
voucher from a blank one, because they carry identical captions. So it
told the reviewer *"A voucher form has to be completed before there is
anything to audit"* — about a voucher that was already completed, with a
voucher number, a payee and a grand total on it.

FAR 1232.905-70(a) calls SF 1034 the *"process-form of invoice"*, and a
filled-in one bills in quantity × unit price = amount. It is billing
evidence, and refusing it refuses the very document this app exists to
audit.

The two are now told apart by whether the page carries **the payee's own
figures**: a voucher number with a value, a date written next to the
voucher's own date caption, or an amount the payee entered. The form's
*printed* figures are the form's and do not count — the `$1.00` beside two
equals signs, "Revised October 1987", the numbered notes at the foot.

A completed voucher is now classified as an invoice and audited:

```
HTTP 200  rows=1  issues=[]
ref=834-2201-004 carrier=FROST LOGISTICS total=4014.5 linehaul=3700.0 fuel=314.5 fuel%=8.5
```

And if the provider cannot read it, the message says what to check on the
page — the voucher number, the payee's name, the grand total — instead of
suggesting a different file, which is wrong when the file is right and the
read failed. The extraction prompt now also says what the voucher's fields
mean, so the model reads the GRAND TOTAL as the total, the voucher number
as the reference and the payee as the carrier.

**One of the new tests earned its keep.** The first voucher-number check
read the *next caption* as a value — "VOUCHER NUMBER" followed by "DATE
VOUCHER PREPARED" looked like a value — so the blank form was reported as
filled in. The value now has to contain a digit.

**One thing deliberately not done.** The SF 1034 bills in quantity × unit
price = amount, and deriving a missing total from a line's quantity and
price is tempting. A line's product is *not* an invoice total on a
multi-row invoice, so a voucher whose charges arrive without a GRAND
TOTAL gets the honest "Row has no billed total", not a miscalculated one.

**Verification.** Backend 226 passed, 1 warning. Pyflakes clean; frontend
unchanged and clean. PR #23 merged as `4f6f188`, PR #24 (documentation) as
`d184984`; backend production promoted as
`dpl_77XBVQE9YryGzik91yhyxTUQRs2T`.
