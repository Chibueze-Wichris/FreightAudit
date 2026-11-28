# Diagnosis: the invoice preview that showed six identical $0.00 rows

**Symptom** — uploading `Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx` produced:

```
Invoice ref                                Carrier          Date        Linehaul  Fuel billed  Total
Freight-Invoice-Template-Someka-...xlsx  Unknown Carrier  2026-11-28   $0.00     $0.00        $0.00   (×6)
```

**Status** — fixed on `arena/52c810ef-freightaudit` (commit `a0b1d0c`). The same file now reads as
one invoice: `FR-2026-0042`, Northstar Freight, 2026-11-14, $1,350.00 (linehaul $1,000.00, fuel $250.00).

---

## 1. What was actually wrong

Six defects, in the order they caused the symptom. The first three together are enough to
produce the exact output above.

### 1.1 The template was read as if row 1 were a header row — *(cause)*

`parsing.py` did this for every XLSX:

```python
vals = list(ws.values)
headers = [str(x or '') for x in vals[0]]          # row 1 = "FREIGHT INVOICE" (merged)
rows = [dict(zip(headers, r)) for r in vals[1:]]   # every later row keyed by that
```

A visual invoice template is not a table. Row 1 is a merged title; rows 2–7 are label/value
metadata (`Invoice # | FR-2026-0042`); row 9 is the item header; rows 10–13 are line items;
rows 15–16 are subtotals and a total. Keying all of that by row 1 produces columns named
`FREIGHT INVOICE` and `None`, so **no cell ever mapped to a canonical field**.

### 1.2 Missing values were filled with plausible placeholders — *(cause of the displayed text)*

`normalize()` ended with `setdefault` calls:

```python
row.setdefault('reference', default_ref)        # -> the uploaded file name
row.setdefault('carrier', 'Unknown Carrier')    # -> "Unknown Carrier"
row.setdefault('invoice_date', date.today())    # -> 2026-11-28, the day of upload
row.setdefault('billed_total', 0.0)             # -> $0.00
```

This is what turned a parse failure into a *result*. Every field in the screenshot is a
placeholder, not data — including the date, which is today's date, not anything in the file.

### 1.3 Line items became invoices

Six non-empty rows contained *something*, and there was no rule requiring a row to be an
invoice. So four line items, a subtotal, and a total each became an "invoice". Six rows out.

### 1.4 The AI fallback could re-enter the same trap

The 422 guard fired only when **every** row was `$0.00`. But the fallback asked a model to map
the bogus headers (`map_invoice_columns`), and any partial mapping it returned made some rows
non-zero, passing the gate with garbage. A hallucinated total was also written straight into
the row with no re-derivation. Free OpenRouter models additionally ignore
`response_format: json_object`, and the code assumed a fenced array — failures were reported as
a generic "AI extraction failed" with no provider message.

### 1.5 Duplicate detection could not match

The fingerprint included `invoice_date`, which had defaulted to *today*. The same undated
invoice uploaded on two different days produced two different fingerprints, so duplicates
never matched. The date default was doing double damage.

### 1.6 Adjacent defects found while tracing the same path

| Where | Defect | Effect |
|---|---|---|
| `audit.py` | `invoice['source_page']` indexed directly | `KeyError` → HTTP 500 on a payload without `source_page` |
| `main.py` `run_audit` | `contract.carrier == invoice.carrier`, exact string | A contract filed as `Northstar Freight, Inc.` never matched an invoice for `NORTHSTAR FREIGHT`; the fuel check was silently skipped and the invoice looked clean |
| `main.py` `run_audit` | `int(row.get('source_page', 1))` | `"1"`/`1.5`/`None` raised `ValueError`/`TypeError` → 500 |
| `main.py` `run_audit` | no check on row totals | any client could persist a $0.00 invoice and produce a meaningless "clear" audit |
| `llm.py` | gemini `3.8-flash` / `3.5-flash` | those model ids do not exist; every Gemini call 404s |
| `parsing.py` | one unparseable numeric cell raised for the whole file | a single `n/a` cell made a 900-row import fail completely |
| `frontend` | copy said "No hosted AI is used" while PDFs used AI; contract help said extraction was deferred | reviewer could not tell what the product actually does |

## 2. Why the previous fix didn't help

The last change made the `$0.00` case raise a 422 *only when all rows were zero*. That treated
the symptom. The rows in the screenshot were not all zero **by accident of which file was
uploaded** — they were zero because every value was a placeholder. Any input that produced one
non-zero cell passed the gate. The guard also ran *after* normalization, so it could not
distinguish "the document was read and totals are genuinely zero" from "nothing was read at all".

## 3. The fix: an invariant, not another guard

The rule that replaces the guard, enforced for every engine:

> A row reaches the preview only if `billed_total > 0`, and both `reference` and `carrier`
> were read from the file. Anything less is a typed issue, not a row.

Placeholders are gone entirely: no default reference, no "Unknown Carrier", no default date.
Missing optional fields are `0`/`""`, which is honest for a lane and a percentage.

### New structure — one deep module behind one function

```
parse_upload(name, bytes) -> IngestionResult        backend/app/ingest.py
├── layout.py          sniff(cells) -> "table" | "document"; read_documents()
├── fields.py          parse_amount / parse_percent / parse_date / carrier_key
├── ingest_errors.py   typed issues: code, field, row, blocking, hints
└── llm.py             optional AI adapter: ai_extractor() or None
```

* **table** — header row detected by alias hits *and* a filled body beneath it, then one row per
  invoice.
* **document** — label/value metadata read only from sparse rows (≤2 filled cells, so
  `Linehaul | 1 | 1000` is an item, not a $1 linehaul); item rows contribute linehaul/fuel;
  totals rows supply `billed_total` (last one wins, grand total preferred); blocks split at each
  invoice reference so multi-invoice sheets work. Everything else is validated identically.
* **ai** — consulted only after local reading fails; its rows pass through the *same*
  `validate_row`, so a hallucinated total is dropped with a reason. Tolerant JSON extraction
  handles prose and fenced blocks; `DISABLE_AI=1` removes the adapter.
* **pdf** — text extraction locally; scanned PDFs raise a specific issue with hints rather than
  guessing.

### Behaviour changes a reviewer should expect

| Input | Before | Now |
|---|---|---|
| Visual XLSX/CSV template | 6 rows, all placeholders | 1 row with the document's real numbers |
| Unreadable sheet | 6 placeholder rows | `422` + `no_invoice_recognised` + 3 hints |
| Formula-only totals | placeholder rows | issue explaining that totals need re-saving in Excel |
| `02/11/2026` | silently read day-first | read day-first, **flagged** in row warnings |
| `n/a` in one numeric cell | whole file failed | that row is reported, others import |
| Contract `X, Inc.` vs invoice `X` | fuel check skipped, no finding | matched, fuel finding raised |
| Undated duplicate re-upload | never matched | matches on carrier + reference + total |

## 4. Verification

57 tests, all offline (no keys, no network): the reported file's exact shape, a title-block CSV,
multi-invoice sheets, formula-only workbooks, currency/European/accounting negatives, six date
orders, prose-wrapped AI JSON, hallucinated AI rows, `KeyError`-free audit payloads, and the
HTTP contract through `TestClient`.

Reproduced end to end against running servers, with `DISABLE_AI=1` (no provider involvement):

```
1) reported file (visual XLSX template):
   engine: document | rows: 1
   {'reference': 'FR-2026-0042', 'carrier': 'Northstar Freight', 'invoice_date': '2026-11-14',
    'billed_total': 1350.0, 'linehaul': 1000.0, 'fuel_amount': 250.0, 'fuel_percent': 25.0}
   warnings: linehaul + fuel (1,250.00) differs from the billed total (1,350.00); other charges may not be itemised.

2) audit (contract carrier filed as "Northstar Freight, Inc."):
   invoices: 1 findings: 2 variance: 1400.0
   fuel | Fuel billed at 25.00% versus the approved contract rate of 20.00%.

3) unreadable file:
   status 422  no_invoice_recognised -> No invoice could be identified in this sheet...
   hint: Include a grand total / amount due and an invoice number (or PRO/BOL) in the sheet.
```

## 5. What this does not fix

Stated plainly, because the honest preview is the point of the change.

* **The Sumeka sample may still not read fully.** The public template is built on formulas; if
  its workbook stores no cached values, openpyxl sees empty total cells. The app now *says so*
  instead of inventing rows. Re-saving the file in Excel is the workaround; formula evaluation
  is not implemented.
* Real Excel templates vary far more than one fixture. The label tables in `layout.py` are a
  starting set, not a specification.
* PDF invoice extraction still needs a provider key; with `DISABLE_AI=1` PDFs explain that they
  cannot be read. OCR is not implemented.
* Nothing here changes the audit rules: fuel-and-duplicate only, no accessorials, no
  effective-date tiers.
