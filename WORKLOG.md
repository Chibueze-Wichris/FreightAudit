# Work log

What actually changed, turn by turn. Each entry lists the files touched and
the result that was verified, so the log can be read as a record of the work
rather than a list of intentions.

Format: date and round, the problem, the change, the verification.

---

## Round 3 — 2026-11-28 — real samples end to end

**Problem.** The real template export and the published tariff had to be read
locally, with no AI rescue and no invented fields.

**Change.** `parties.py` added (payee-based carrier resolution), `layout.py`
rewritten (item regions, label-driven row classification), `contracts.py`
added (deterministic tariff extraction), `audit.py` gained per-mile and
flat-fee rules plus `unchecked_rules()`. Mileage persisted end to end.
Frontend gained inline approval controls and a conditional miles preview.

**Verification.** Backend suite 103 passed, 1 deprecation warning. TypeScript
and pyflakes clean. Exact CSV produced `$2,116.13`; the tariff produced
per-mile terms with `fuel_percent=null`.

---

## Round 4 — 2026-11-28 — the XLSX total and the preview reconciliation

**Problem.** The exact XLSX path showed a total of `$2,116.12` where the
workbook shows `$2,116.13`. The visible components (`$2,025.00` linehaul,
`$0.00` fuel) did not reconcile to the displayed total, and no bridge was
offered to explain the difference.

**Root cause.** Two independent faults, both confirmed by probe:

1. *Banker's rounding.* `round(2116.125, 2)` is `2116.12` in Python; a
   spreadsheet rounds that half **up** to `2116.13`.
2. *Formats were ignored.* A workbook stores a value and a format separately.
   The stored total is `2116.125`; the cell's format (`$#,##0.00`) is what
   makes it read `$2,116.13`. Reading the raw number instead of the
   displayed one lost both the total and the rates — a discount stored as
   `0.05` under a `0.0%` format was read as `0.05%` rather than `5%`.

**Change.**

- `backend/app/fields.py` — `round_half_up()` / `round_money()`: half-up
  rounding, normalised to the 15 significant digits a spreadsheet works with,
  so binary float noise cannot tip an exact half. `normalise()` is the shared
  helper both the rounding and the formatter use.
- `backend/app/numberformat.py` — **new**. Renders a cell the way Excel
  renders it: percentages, currency, thousands separators, negative
  parentheses.
- `backend/app/layout.py` — cells are rendered through their number format;
  money rounding sites use `round_money()`.
- `backend/app/ingest.py` — billed total and money fields use `round_money()`.
- `backend/tools/build_sample_template.py` — **new**. Rebuilds the sample
  workbook from the CSV export with the template's own formulas and formats,
  so the XLSX path is tested against a workbook that computes its totals.

**Verification of the above.** The rebuilt workbook renders `$1,923.75`
subtotal and `$2,116.13` total, and parses to the same values as the exact
CSV: reference `INV-2023-008`, carrier `Swift Logistics`, date `2023-07-15`,
total `2116.13`, linehaul `2025.0`, no parsing issues.

---

## Round 5 — 2026-11-28 — the reconciliation bridge and the fuel invariant

**Problem.** Two things were still missing even with the total correct.

1. The preview showed `$2,025.00` linehaul, `$0.00` fuel, and `$2,116.13`
   total. Those three numbers do not reconcile to a reader: the invoice
   actually says items `$2,025.00` less a 5% discount (`$101.25`) gives
   `$1,923.75`, plus 10% VAT (`$192.375`, shown `$192.38`) gives `$2,116.13`.
   The bridge was never built, so the reviewer was asked to trust arithmetic
   they could not see.
2. This invoice states no fuel figure at all. Showing `$0.00` fuel says
   "fuel was checked and was zero", which is a different claim from "this
   document says nothing about fuel". The standing constraint requires the
   second to be reported as unverifiable.

**Change.**

- `backend/app/reconcile.py` — **new**. `build_bridge()` assembles the
  components from the document's own numbers, then checks them. It uses the
  tax basis the document's total actually supports (subtotal or line items),
  reports a residual as "Other charges (not itemised)" rather than forcing a
  rate to fit, and refuses to show a tax line the total does not support.
  Each line can carry the cell it was read from.
- `backend/app/layout.py` — builds the bridge from the item sum, subtotal,
  discount and tax rates, and the billed total; tracks the rate and item
  cells so each bridge line has evidence. Also carries the raw *components*
  on the row, so the API can rebuild the bridge rather than trust it.
- `backend/app/ingest.py` — carries the bridge and components onto the row,
  and adds `fuel_stated`: whether the document stated a fuel figure at all.
  A missing figure now produces an explicit unverifiable-fuel warning; the
  old warning (which fired only when *both* linehaul and fuel were absent)
  is replaced by two precise ones.
- `backend/app/main.py` — persists the bridge on the invoice (new JSON
  column plus a migration), rebuilds it server-side from the components the
  reader found, and exposes it on `GET /audits`. `_clean_bridge()` drops any
  line without a real number and pins the bridge total to the billed total.
- `backend/app/models.py`, `backend/app/db.py` — `invoices.bridge` column
  and its migration.
- `frontend/app/page.tsx` — a `BridgeView` component renders the breakdown
  with its source cells; shown under each preview row and, expandably, under
  each stored invoice. A fuel figure that was not stated reads "not stated",
  not `$0.00`.
- `frontend/app/styles.css` — bridge styles using the existing tokens.
- `backend/tests/test_reconciliation.py` — **new**. 24 tests: exact-half
  rounding, percentage and currency display, the rebuilt workbook and the
  exact CSV agreeing, the bridge reconciling, the bridge refusing to force a
  tax that does not fit, and a total-only invoice having nothing to
  reconcile.
- `backend/tests/test_bridge_api.py` — **new**. 7 tests: the bridge in the
  preview, its evidence, its persistence, a browser-edited bridge being
  replaced by the rebuilt one, and the unverifiable-fuel note being stored.
- `backend/tests/test_ingest_api.py`, `test_samples_api.py`,
  `test_bridge_api.py` — the API test databases are now one explicit shared
  file. `app.db` reads `DATABASE_URL` once, when it is first imported, so
  the per-file `setdefault` names only ever applied to whichever module the
  test runner imported first.

**Verification.** Backend **136 passed**, 1 deprecation warning. Pyflakes
clean. TypeScript clean. `next build` succeeded. Live HTTP run through the
frontend proxy (Next → `/api` → FastAPI): the preview shows the bridge
above with `reconciles: true` and `total: 2116.13`; the audit stores the
same bridge with its source cells and the unverifiable-fuel note; a
total-only invoice stores the unverifiable-fuel note and shows "Not fully
checked" rather than a clean result. The CSV and the XLSX produce the same
bridge, differing only in the sheet name of the cell references
(`CSV!H18:H22` against `Invoice!H18:H22`).

---

## Round 6 — 2026-11-29 — the published corpus: what each US document tests

**Problem.** The reader had been tested against files this project had made
up. Before it could be trusted with a customer's tariff, it needed to meet
the documents carriers and agencies actually publish.

**Change.** `SOURCES.md` (new) lists the US freight documents worth testing
against, each with its source link and *what it tests* — not a list of
downloads, but a list of claims to check. Three areas were read and
recorded:

- **The fuel surcharge table carriers actually publish.** Most US LTL
  carriers publish no percentage. They publish a *table*: a price index,
  and for each band of that index, the surcharge. The record notes that a
  rate expressed as a fraction of a cent — the Cargill storage rate is
  one-seventh of a cent per bushel per day — is not a percentage, a
  per-mile rate, or a flat fee, and the reader has to say so rather than
  invent one.
- **The invoice shape LTL carriers actually bill.** Published base rate →
  negotiated discount → minimum charge floor → fuel charged on the raised
  base. The floor is its own line, and fuel on the raised base is where the
  over-billing hides.
- **The document corpus.** Marine terminal tariffs, a federal supply
  schedule price list, a blank government voucher, the FAR instructions for
  completing it, a warehouse schedule of charges, a state tariff, an ocean
  rate sheet, a fuel surcharge programme.

**Files.** `SOURCES.md` (new, and the corpus PDFs downloaded under
`examples/user-uploads/`, which is gitignored — they are large, and the
list already carries their links).

**Verification.** Every document was opened and read with `pypdf`; the
first page of each was extracted and its type identified from its own text
rather than its file name.

---

## Round 7 — 2026-11-30 — the AI provider: try every configured one (PRs #17–#21)

**Problem.** The PDF path depended on a single provider and a single model
name. When that model was retired, the path failed with a generic "AI
extraction failed" and no way to tell that the provider was fine and the
*model id* was not.

**Change.**

- `backend/app/llm.py` — try **every** configured provider, not just the
  first; try the one that worked last time first; try OpenRouter's free
  router before the named free models; continue past a model-level 403 to
  the next model; carry the name of the provider that actually answered;
  give provider-specific hints when they all fail.
- `backend/app/ingest.py` — reports which provider read the PDF, and
  distinguishes a provider failure from a document that holds no invoice.
- `backend/tests/test_llm_providers.py` (new) — the fallback order, the
  per-model continuation, and the provenance.
- `.env.example`, `AGENT_NOTES.md`.

Google's own deprecation and model pages were checked before the model ids
were changed: `gemini-2.0-flash` was shut down on 2026-06-01, and
`gemini-2.5-flash` is deprecated and routes to `gemini-3.5-flash-lite` on
2026-12-01.

**Verification.** Backend **180 passed**, 1 deprecation warning. Pyflakes
clean, frontend TypeScript clean. PRs #17–#20 merged to `main` as
`d82457d`, `dbcf0a4`, `4b53a71`, `10b816d`; PR #21 (documentation) as
`d5142d7`. Both Vercel projects promoted with both AI keys present in the
production environment.

---

## Round 8 — 2026-11-30 — naming a document that holds no invoice (PR #22)

**Problem.** Every non-invoice got the same answer:

> PDF text was readable but no invoice fields could be extracted.
> The AI provider could not read this document. Try a text-based PDF.

Both halves were wrong. The provider had read the file perfectly — it had
answered *"there is no invoice here"*, which is the correct answer — and the
text *was* text-based, so suggesting a different PDF was advice that could
not help. The reader could not tell "this document has no invoice" from
"the AI could not read an invoice".

**Change.**

- `backend/app/documents.py` (new) — classifies a document from its own
  text: a published tariff or schedule of charges, an ocean carrier rate
  sheet, a fuel surcharge tariff, a federal supply schedule price list, a
  blank government voucher form, government instructions for completing
  one, a bill of lading, or an invoice. It never extracts anything; it only
  explains a result, and it shows the phrases that decided it so the call
  can be checked and corrected.
- `backend/app/llm.py` — `unwrap_rows` now distinguishes `None` (the read
  failed) from `[]` (a well-formed answer holding no invoices).
- `backend/app/ingest.py` — the two are different issues now:
  `not_an_invoice` and `pdf_not_extracted`. A document that looks like an
  invoice and yielded none is still reported as a failed read.
- `backend/app/contracts.py` — an empty terms proposal names the kind of
  document it was reading.
- `backend/tests/test_documents.py`, `backend/tests/test_not_an_invoice.py`
  (new).
- `frontend/app/preview.tsx` — the upload panel's problem block moved here
  and got its own heading: *"This file holds no invoice to audit"* rather
  than *"1 problem reading this file"*, which blamed the file for
  something the reader did not do.
- `frontend/scripts/render-issues.mjs` (new) — renders that block without a
  browser.

**Verification.** Backend **214 passed**, 1 warning. Pyflakes clean;
frontend `tsc --noEmit` and `next build` clean. All eleven corpus
documents were uploaded through the real `/uploads/preview` route: each
returned its own explanation and next action, with zero rows. PR #22 merged
as `37def8f`; both Vercel projects promoted.

---

## Round 9 — 2026-11-30 — auditing a completed SF 1034 instead of refusing it (PR #23)

**Problem.** Found while checking round 8's output. The reader could tell
a *blank* SF 1034 from the FAR instructions for completing one. It could
not tell a **filled-in** voucher from a blank one — they carry identical
captions. So it told the reviewer:

> A voucher form has to be completed before there is anything to audit.

...about a voucher that was already completed, with a voucher number, a
payee and a grand total on it. The FAR calls SF 1034 the *"process-form of
invoice"* (FAR 1232.905-70(a)) and it bills in quantity × unit price =
amount, so a filled-in one is billing evidence — refusing it refuses the
very document this app exists to audit.

**Change.**

- `backend/app/documents.py` — a completed voucher is now classified as an
  invoice. The two are told apart by whether the page carries the payee's
  own figures: a voucher number with a value, a date written next to the
  voucher's own date caption, or an amount the payee entered. The form's
  *printed* figures are the form's and do not count — the `$1.00` beside
  two equals signs, "Revised October 1987", the numbered notes at the foot.
  A failed read on a voucher now says what to check on the page (voucher
  number, payee's name, grand total) instead of suggesting a different
  file.
- `backend/app/llm.py` — the extraction prompt now says what the voucher's
  fields mean, so the model reads the GRAND TOTAL as the total, the
  voucher number as the reference and the payee as the carrier.
- `backend/tests/fixtures/vouchers/` — the blank form and the FAR
  instructions, kept as files rather than transcriptions, because the
  filled-in test depends on the form's own printed figures.
- `backend/tests/test_documents.py`, `backend/tests/test_not_an_invoice.py`.

**Verification.** Backend **226 passed**, 1 warning. Pyflakes clean;
frontend unchanged and clean. End to end through the HTTP route: a
completed voucher returns `HTTP 200` with one row
(`ref=834-2201-004 carrier=FROST LOGISTICS total=4014.5 linehaul=3700.0
fuel=314.5 fuel%=8.5`); the blank form and the FAR instructions still say
they hold no invoice, and now name what to upload instead. PR #23 merged as
`4f6f188`, PR #24 (documentation) as `d184984`; backend production promoted
as `dpl_77XBVQE9YryGzik91yhyxTUQRs2T`.

**One thing deliberately not done.** The SF 1034 bills in quantity × unit
price = amount, and it is tempting to derive a missing total from a line's
quantity and price. A line's product is *not* an invoice total on a
multi-row invoice, so it was left alone: a voucher whose charges arrive
without a GRAND TOTAL gets the honest "Row has no billed total", not a
miscalculated one.
