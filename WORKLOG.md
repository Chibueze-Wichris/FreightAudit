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
