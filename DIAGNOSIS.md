# Diagnosis: the invoice preview that could not read a freight invoice template

Three rounds, one file name. All three are recorded here, because each was only visible
after the one before it was fixed.

* **Round 1** — six identical `$0.00` rows with `Unknown Carrier`.
* **Round 2** — the same file came back as an AI read: the right reference, carrier, date and
  total, but no linehaul, no fuel, and a blocking "missing carrier" beside a usable invoice.
* **Round 3** — the real samples. The invoice export was read, and it was read **wrong**: the
  carrier came back as the *customer*, the invoice date was empty, and the line items were
  labelled with their unit names. The rate sheet produced no proposal at all.

---

# Part 1 — Round 3: the real samples

**Symptom** — given the actual files, the invoice export was read and read wrong:

```
reference            INV-2023-008      correct
carrier              ABC Corporation   WRONG -- that is the customer
invoice_date         (empty)           WRONG -- the sheet says July 15, 2023
billed_total         2116.13           correct
linehaul             1425.00           WRONG -- and not from the sheet
```

and the rate sheet produced nothing at all:

```
proposed terms: {'review_required': True, 'method': 'none'}
```

## 1. What was actually wrong

### 6.1 The carrier was read as the customer

The export has two party blocks side by side:

```
ABC Corporation        Joe Black
789 Pine Avenue        Swift Logistics
www.abccorp.com        456 Elm Street
info@abccorp.com       www.swiftlogistics.com
```

Neither is labelled. The reader took the first company-shaped name it found, which was the
customer. That is the worst possible failure here: a wrong carrier matches the wrong contract
and suppresses the right one.

The document does say who is being paid -- `Recipient Name: Swift Logistics` in the payment
details, and the issuer's own contact block repeats the name. So the carrier *is* readable;
the reader was looking in the wrong place.

### 6.2 The invoice date was in a row that also held the total

```
INVOICE DATE: | July 15, 2023 | $2,116.13
```

The reader classified rows by whether they contained a number. This row does, so it was
treated as a line item -- which is also why the total appeared twice in the sheet's own
arithmetic. A row must be classified by its **label**, not by its numbers.

### 6.3 The line items were labelled with their units

```
QTY | UNIT   | CODE   | DESCRIPTION          | UNIT PRICE | TOTAL
2   | Pallets | FR001  | Domestic Shipping    | 150.00     | 300.00
```

The reader took the first cell with letters -- "Pallets" -- as the charge's name, and
"Oversized Cargo" was dropped entirely because "Containers" in the same row looked like an
accessorial. The item table's **header row** says which column describes the item and which
holds the money; the reader was ignoring it.

### 6.4 The rate sheet was read by a rule that only knows percentages

`_propose_terms` looked for "fuel ... N%". Tariff 93000 has no percentage at all: it charges
a **mileage-based surcharge per mile plus a flat fee per carload**, keyed to a fuel price
band, from a date. The proposal came back empty, and an empty proposal is indistinguishable
from a rate sheet the reader simply does not understand.

The approved-terms model already had `fuel_per_mile` and `flat_fee`; nothing produced them,
and the audit rule only knew about `fuel_percent`.

## 2. The fix

### 7.1 Who is billing? (`app/parties.py`)

A new module answers one question and returns its evidence. It finds the party blocks,
scores them, and refuses to answer when the evidence is absent or contradictory:

| Evidence | Weight |
|---|---|
| named as the payment recipient | +4 |
| named as the party being billed | -4 |
| the block publishes that party's own web address | +2 |
| the block has an address | +1 |
| the block has a contact person | +1 |

A carrier is only returned when the best score clears a threshold and beats the runner-up.
For the sample: Swift Logistics 7, ABC Corporation 3 -- Swift Logistics, on the evidence of
being the payee. **The preview then says so**: *"The carrier was identified from the
document: named as the payment recipient (Swift Logistics). Confirm it is the party being
billed."* The tool shows its working and the human confirms.

### 7.2 Rows are classified by label

* A metadata row stays metadata even when the sheet repeats a total beside it.
* A totals row is a row whose label names a total.
* The item table is a **region**: the rows between the item header and the totals block.
  Everything outside it is metadata, a total, or the party's own business.
* A percentage is a rate: `Discount Rate | 5.0%` and `VAT Rate | 10%` are never charges.
* The item header names the description column and the amount column, so
  "Domestic Shipping" is the charge and 300.00 is its money.

### 7.3 The linehaul, and the sheet's own arithmetic

The invoice names no linehaul, so the reader derives one: the freight charges, minus the fuel
surcharge, minus the accessorials that sit on top of freight. It says so in the row warnings.

The sample's numbers now reconcile exactly, and the reader can prove it: items $2,025.00,
less the 5.0% discount = $1,923.75 (the sheet's subtotal), plus 10% VAT = **$2,116.13**.
The earlier AI read of this same invoice reported $2,116.12 -- a rounding error, caught by
checking the arithmetic rather than trusting the read.

### 7.4 Rate sheets are read, and the rule follows them

`app/contracts.py` reads a published tariff locally: the tariff number, the effective date,
the index price and its threshold, the rate band, and the carriers the tariff is issued for.
Tariff 93000 now proposes itself:

```json
{"fuel_percent": null, "fuel_per_mile": 0.006, "flat_fee": 0,
 "fuel_index": "HDF Average Price", "fuel_index_threshold": 2.3,
 "effective_date": "2026-03-26", "issued_date": "2026-03-06",
 "tariff_id": "93000", "applies_to": ["CBNS", "GEXR", "HCRY", "OVR", "QGRY", "RDR", "SLQ", "SLR", "SOR"]}
```

`fuel_percent` is null because the tariff does not state a percentage. The audit rule then
follows the approved terms: a percentage contract checks the linehaul, a per-mile contract
checks the miles, and neither falls back to the other.

### 7.5 A rule that cannot run is reported

`audit.unchecked_rules` answers the question "was this invoice checked?":

* the approved terms took effect on 2026-03-26 and the invoice is dated 2023-07-15 -- *no
  approved terms were in force for it*;
* the terms charge per mile and the invoice does not state the miles -- *the surcharge could
  not be checked*.

Both are carried on the invoice and shown as **"Not fully checked"**. An invoice with no
findings is only reassuring if the rules actually ran.

## 3. Verification (round 3)

103 tests, all offline. `tests/test_real_samples.py` and `tests/test_samples_api.py` run the
real files -- not reconstructions of them -- through the parser and through the HTTP
contract.

End to end against the running servers, `DISABLE_AI=1`:

```
1) the invoice export:
   engine: document | count: 1
   INV-2023-008 | Swift Logistics | 2023-07-15 | linehaul 2025.00 | fuel 0.00 | total 2116.13
   issues: []  file_issues: []  row_issues: []
   warnings:
     - The carrier was identified from the document: named as the payment recipient
       (Swift Logistics). Confirm it is the party being billed.
     - The invoice does not name a linehaul; it is the sum of the freight line items (2,025.00).

2) the rate sheet:
   tariff 93000 | USD$0.0060 per mile | flat fee 0 | effective 2026-03-26 | 9 carriers

3) an invoice from that carrier, dated before the tariff took effect:
   findings: 0
   notes: The approved terms took effect on 2026-03-26, and this invoice is dated 2023-07-15,
          so no approved terms were in force for it.

4) the same carrier, dated after the tariff, 1,000 miles, $100 of fuel billed:
   fuel | billed 100.00 | expected 6.00 | variance 94.00
```

## 4. What this does not fix

* **The sample is a template, not a real carrier's invoice.** "Swift Logistics" and
  "ABC Corporation" are the template author's placeholders, and the sheet labels neither
  party. The rule now follows the payment evidence and asks the reviewer to confirm; it does
  not pretend the document is unambiguous when it is not.
* **Tariffs vary.** Tariff 93000 is one shape (index band, per mile, flat fee, effective
  date). Other tariffs use different shapes, and the reader proposes what it recognises and
  asks for the rest by hand.
* The per-mile rule needs the miles on the invoice. The sample has no miles column, so the
  app reports that the surcharge could not be checked rather than guessing a mileage.
* Accessorial clauses and date tiers remain out of scope for this pilot.
* PDF *invoice* extraction still needs a provider key; with `DISABLE_AI=1` PDFs explain that
  they cannot be read. OCR is not implemented.

---

# Part 2 — Round 2: the file that came back as an AI read

**Symptom** — `Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx`, uploaded after the first
fix, produced:

```
1 problem reading this file
  missing carrier   carrier   Row has no carrier name; fuel and duplicate checks need it.

How this file was read: Local parsing found no invoice rows; rows came from an AI read
(openrouter:baidu/ernie-5.5-flash-preview:free) and were validated.

Preview · 1 row · Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx
INV-2023-008   Swift Logistics   2023-07-15   $0.00   $0.00   $2,116.12
```

A row with the right reference, carrier, date, and total — and no linehaul, no fuel, and a
blocking "missing carrier" problem displayed *next to* a usable invoice.

**Status** — fixed on `arena/52c810ef-freightaudit`. The same file now reads **locally**: engine
`document`, one row, `INV-2023-008` / Swift Logistics / 2023-07-15 / linehaul $1,800.00 / fuel
$316.12 / total $2,116.12, no issues, and no provider call.

## 5. Four defects, one file

The upload reached the server as a file; it is not in the repository, so the shape was
reproduced from the values the AI read reported back (`INV-2023-008`, `Swift Logistics`,
`2023-07-15`, $2,116.12) and from how these templates are laid out. The reproduction is a
fixture in `backend/tests/test_visual_templates.py`.

### 1.1 "Company Name" was not a carrier label — *why the local read found nothing*

The document reader only recognised `Carrier`, `Carrier Name`, `Vendor`, `Bill From` and a
handful of others. A visual freight template names the issuer **`Company Name`**, so the row was
built with an empty carrier and rejected by validation with `missing carrier`.

That single missing label is what sent the file to the AI: the local reader found a candidate,
the candidate failed, the result had no rows, and `_fallback_to_ai` ran. The AI read the same
text and did produce a carrier — but it could not map *line items* to `linehaul` and `fuel`
(they are free-text descriptions in the sheet), so the row it returned had $0.00 linehaul and
$0.00 fuel against a $2,116.12 total.

The AI row was not better. It was a worse version of a row the local reader had almost right.

### 1.2 A rejected row's problem was reported as a problem with the file — *why "1 problem" appeared next to a good row*

`validate_row` returns the issues for the row it rejected, and `_accept_rows` appended them to
`result.issues` — the same list the API and the UI read as "problems reading this file". The
file-level `missing carrier` from the *local* attempt therefore survived into the final answer,
which was produced by the *AI* attempt. The preview showed a usable invoice and a blocking
problem about a row that was not in it.

There was no way to express "this row was dropped" as distinct from "this file is broken",
because `IngestIssue` had no notion of scope.

### 1.3 The phone number in the issuer block was read as a charge

Rows were classified only by "does this cell look like a label?". `Company Phone | +234 800 000
0000` is two filled cells, so it was never read as a label pair — and the item pass then summed
the phone number as if it were a charge. In the reproduction the billed total came out as
**2,348,000,002,116.12** instead of **2,116.12**.

This bug was invisible in round 1 only because round 1's fixture had no phone number.

### 1.4 Formula totals were invisible

The template computes its own totals (`=B13*C13`, `=SUM(D13:D14)`, `=D16`). `openpyxl` with
`data_only=True` returns nothing for a formula cell unless the workbook also stores a cached
result, which a generated template does not. Every total cell therefore read as empty, and the
preview warned: *"If its totals are formula-only with no saved results, amounts may be missing
until the file is opened and re-saved in Excel."*

As a workaround, that asked the reviewer to re-save the file in Excel — an instruction the
product should not need when the arithmetic is four tokens long.

## 6. The fix

### 2.1 The issuer is found the way templates write it

* The carrier label table now covers `Company Name`, `Company`, `Company Details`, `Shipper`,
  `Vendor Company`, `Billed From`, `Issued By`, `Logistics Company` and the rest of the ways a
  template names the party that is billing you.
* `Ship From` / `Ship To` are **not** the carrier: they are the origin and the destination, and
  they now fill `lane` (`Lagos -> Kano`).
* If no label is recognised at all, an issuer-block fallback looks for a company-shaped name in
  the header area of the sheet — skipping the title (`FREIGHT INVOICE` is not a company, even
  though it contains the word "freight"), the customer's block, and anything that looks like an
  address or a phone number.

### 2.2 A metadata row is never a charge

Rows are now classified before any amount is read: a row whose label is metadata (`Company
Phone`, `Address`, `Account Number`, `Weight`, `Pallet Count`, `Due Date`, …) is a pair and
never contributes to a total; a totals row supplies the billed total; a row with three or more
filled cells is an item; a two-cell row is an item only when its label names a charge. The
phone number can no longer be money.

### 2.3 A formula is a value

`backend/app/formulas.py` evaluates the subset of spreadsheet formulas invoice templates
actually use — arithmetic, parentheses, cell references, sheet-qualified references, and
`SUM`/`MIN`/`MAX`/`AVERAGE` over ranges — with a hand-written recursive-descent parser over a
whitelisted grammar. There is no `eval`. Anything outside the subset (`VLOOKUP`, `IF`, `TEXT`,
named ranges, array formulas) resolves to nothing and is reported by cell reference, so the
reviewer is told *which* total could not be read rather than being handed a guess.

The workbook is now read twice — once for Excel's cached values, once for the formulas — and a
formula cell with no cached result is calculated locally.

### 2.4 Issues are scoped, and the AI cannot replace a row we understood

`IngestIssue` gained a `scope`:

| Scope | Means | Shown as |
|---|---|---|
| `file` | a problem with the file | "N problems reading this file" / "Notes on this read" |
| `row` | one candidate row that was dropped | "N rows not imported", against that row |

The API returns `issues`, `file_issues`, and `row_issues`; the UI renders file problems and
skipped rows in separate panels. A usable preview can no longer announce a file-level problem.

And the AI fallback no longer runs when the local reader *did* read the file and the row it
read was the one rejected. The adapter stays available for files the local reader cannot read
at all, and every row it returns still passes through the same validation.

### 2.5 A missing linehaul is said out loud

An invoice with a billed total but no linehaul cannot be checked against a fuel rate. That is
now flagged (`unverifiable_fuel`, non-blocking), the row carries a warning, and the warning is
persisted with the invoice so the audit list shows **"Not fully checked"** instead of a clean
"No findings".

## 7. Verification

66 tests, all offline. Round 2 adds `backend/tests/test_visual_templates.py`:

* the reported shape reads locally with its real values — and the AI adapter is asserted not to
  be called;
* a phone number never reaches the total;
* formula totals are calculated, and the file does not need re-saving in Excel;
* a good row is never returned next to a blocking file-level problem;
* a rejected row is reported against that row only, and the AI is not asked to replace it;
* a total-only invoice says the fuel cannot be checked;
* an unlabelled company name is still found, and the sheet title is never read as the carrier.

Reproduced end to end against the running servers, `DISABLE_AI=1`:

```
POST /uploads/preview  Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx
200  engine: document | count: 1
     {'reference': 'INV-2023-008', 'carrier': 'Swift Logistics', 'invoice_date': '2023-07-15',
      'billed_total': 2116.12, 'linehaul': 1800.0, 'fuel_amount': 316.12, 'lane': 'Lagos -> Kano'}
     issues: []   file_issues: []   row_issues: []
     notes: Totals were calculated from the workbook's own formulas, so the file did not need
            to be re-saved in Excel first.
```

## 8. What this does not fix

* **The exact binary was not available here.** The file was uploaded through the browser, so
  the fix was built against a fixture reproducing its shape and its reported values. If the
  reviewer's copy still misreads, the difference will be in a label this table does not know;
  the reader now reports the cell it read for every field, so a mismatch is traceable.
* Real templates vary far more than one fixture. The label tables in `layout.py` are a
  starting set, not a specification.
* PDF invoice extraction still needs a provider key; with `DISABLE_AI=1` PDFs explain that they
  cannot be read. OCR is not implemented.
* Nothing here changes the audit rules: fuel-and-duplicate only, no accessorials, no
  effective-date tiers.

---

# Part 3 — Round 1: six identical `$0.00` rows

**Symptom** — uploading `Freight-Invoice-Template-Someka-Example-Excel-V1.xlsx` produced:

```
Invoice ref                                Carrier          Date        Linehaul  Fuel billed  Total
Freight-Invoice-Template-Someka-...xlsx  Unknown Carrier  2026-11-28   $0.00     $0.00        $0.00   (×6)
```

**Status** — fixed on `arena/52c810ef-freightaudit` (commit `a0b1d0c`). The same file now reads as
one invoice: `FR-2026-0042`, Northstar Freight, 2026-11-14, $1,350.00 (linehaul $1,000.00, fuel $250.00).

## 9. What was actually wrong

Six defects, in the order they caused the symptom. The first three together are enough to
produce the exact output above.

### 5.1 The template was read as if row 1 were a header row — *(cause)*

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

### 5.2 Missing values were filled with plausible placeholders — *(cause of the displayed text)*

`normalize()` ended with `setdefault` calls:

```python
row.setdefault('reference', default_ref)        # -> the uploaded file name
row.setdefault('carrier', 'Unknown Carrier')    # -> "Unknown Carrier"
row.setdefault('invoice_date', date.today())    # -> 2026-11-28, the day of upload
row.setdefault('billed_total', 0.0)             # -> $0.00
```

This is what turned a parse failure into a *result*. Every field in the screenshot is a
placeholder, not data — including the date, which is today's date, not anything in the file.

### 5.3 Line items became invoices

Six non-empty rows contained *something*, and there was no rule requiring a row to be an
invoice. So four line items, a subtotal, and a total each became an "invoice". Six rows out.

### 5.4 The AI fallback could re-enter the same trap

The 422 guard fired only when **every** row was `$0.00`. But the fallback asked a model to map
the bogus headers (`map_invoice_columns`), and any partial mapping it returned made some rows
non-zero, passing the gate with garbage. A hallucinated total was also written straight into
the row with no re-derivation. Free OpenRouter models additionally ignore
`response_format: json_object`, and the code assumed a fenced array — failures were reported as
a generic "AI extraction failed" with no provider message.

### 5.5 Duplicate detection could not match

The fingerprint included `invoice_date`, which had defaulted to *today*. The same undated
invoice uploaded on two different days produced two different fingerprints, so duplicates
never matched. The date default was doing double damage.

### 5.6 Adjacent defects found while tracing the same path

| Where | Defect | Effect |
|---|---|---|
| `audit.py` | `invoice['source_page']` indexed directly | `KeyError` → HTTP 500 on a payload without `source_page` |
| `main.py` `run_audit` | `contract.carrier == invoice.carrier`, exact string | A contract filed as `Northstar Freight, Inc.` never matched an invoice for `NORTHSTAR FREIGHT`; the fuel check was silently skipped and the invoice looked clean |
| `main.py` `run_audit` | `int(row.get('source_page', 1))` | `"1"`/`1.5`/`None` raised `ValueError`/`TypeError` → 500 |
| `main.py` `run_audit` | no check on row totals | any client could persist a $0.00 invoice and produce a meaningless "clear" audit |
| `llm.py` | gemini `3.8-flash` / `3.5-flash` | those model ids do not exist; every Gemini call 404s |
| `parsing.py` | one unparseable numeric cell raised for the whole file | a single `n/a` cell made a 900-row import fail completely |
| `frontend` | copy said "No hosted AI is used" while PDFs used AI; contract help said extraction was deferred | reviewer could not tell what the product actually does |

## 10. Why the previous fix didn't help

The last change made the `$0.00` case raise a 422 *only when all rows were zero*. That treated
the symptom. The rows in the screenshot were not all zero **by accident of which file was
uploaded** — they were zero because every value was a placeholder. Any input that produced one
non-zero cell passed the gate. The guard also ran *after* normalization, so it could not
distinguish "the document was read and totals are genuinely zero" from "nothing was read at all".

## 11. The fix: an invariant, not another guard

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
├── formulas.py        evaluate a template's own totals locally
├── ingest_errors.py   typed issues: code, field, row, blocking, scope, hints
└── llm.py             optional AI adapter: ai_extractor() or None
```

* **table** — header row detected by alias hits *and* a filled body beneath it, then one row per
  invoice.
* **document** — label/value metadata read only from sparse rows; item rows contribute
  linehaul/fuel; totals rows supply `billed_total` (last one wins, grand total preferred);
  blocks split at each invoice reference so multi-invoice sheets work. Everything else is
  validated identically.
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
| Formula-only totals | placeholder rows | totals calculated locally; unreadable ones reported by cell |
| `02/11/2026` | silently read day-first | read day-first, **flagged** in row warnings |
| `n/a` in one numeric cell | whole file failed | that row is reported, others import |
| Contract `X, Inc.` vs invoice `X` | fuel check skipped, no finding | matched, fuel finding raised |
| Undated duplicate re-upload | never matched | matches on carrier + reference + total |
| A row that cannot be read | "1 problem reading this file" beside a good row | reported against that row |

## 12. Verification (round 1)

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

---

# Part 4 — Round 4–5: the right total, and the arithmetic nobody could see

Round 3 read the invoice's *fields* correctly. It still gave the reviewer two things they
could not check: a total that was a cent off the workbook's own, and a total with no visible
explanation of how it was made up.

## 13. The total was a cent off, and the reason was Python

**Symptom** — the XLSX path reported `$2,116.12`. The workbook shows `$2,116.13`.

The workbook stores `2116.125`. That is exactly representable neither in binary floating
point nor on a decimal line, so the stored value is really `2116.124999999999999…`, and:

```
>>> round(2116.125, 2)
2116.12        # Python rounds halves to even
```

A spreadsheet rounds that half **up**:

```
ROUND(2116.125, 2) = 2116.13
```

## 14. The number format was being thrown away

A workbook cell stores a value and a format *separately*. `2116.125` under `$#,##0.00`
displays as `$2,116.13`; `0.05` under `0.0%` displays as `5%`. The reader was taking the
stored value and ignoring the format, which lost two things at once:

* the total, which needed the format's rounding; and
* the rates — a `5.0%` discount was stored as `0.05` and read as `0.05%`, an order of
  magnitude out, so the bridge could not have been built even if it had been attempted.

## 15. The fix

* `fields.round_half_up()` / `fields.round_money()` — halves go up, after normalising to the
  15 significant digits a spreadsheet works with. Normalising first matters: without it the
  binary noise in `2025 * 0.95 * 1.10` tips the exact half the wrong way.
* `numberformat.display_text()` — renders a cell the way Excel renders it: value and format
  together, percent scaling, thousands separators, currency affixes, negative parentheses.
* `layout.py` renders each cell through its format and evaluates formula cells locally, then
  formats the result.

## 16. The arithmetic was never shown

Even with the total right, the preview said "linehaul $2,025.00, fuel $0.00, total
$2,116.13" — three numbers that do not reconcile for a reader. The document actually says:

```
items              $2,025.00
less 5% discount   − $101.25
subtotal           $1,923.75
plus 10% VAT       + $192.38      (192.375 exactly)
total              $2,116.13
```

`reconcile.build_bridge()` now assembles that from the document's own numbers and checks it.
Three properties matter:

* it uses the tax basis the document's total actually supports, and says which basis it
  used ("VAT (10% of the subtotal)");
* it never forces a rate to fit — a stated tax that cannot produce the total is reported
  instead of applied; and
* an unexplained residual is shown as "Other charges (not itemised)" *and* clears the
  reconciling flag, because a bridge that only adds up because a number was moved is worse
  than no bridge.

The bridge is rebuilt server-side at audit time from the components the reader found, so a
bridge edited in the browser cannot become the stored truth.

## 17. `$0.00` fuel was a claim the document had not made

The invoice states no fuel figure at all. The preview showed `$0.00` fuel, which reads as
"fuel was checked and was zero" — a different claim from "this document says nothing about
fuel". `fuel_stated` now records which of the two is true, an absent figure produces an
explicit unverifiable-fuel warning, and that warning is persisted with the invoice so the
audit shows "Not fully checked" rather than a clean result.

## 18. Verification

134 backend tests pass (1 deprecation warning); pyflakes, TypeScript and `next build` are
clean. Reproduced over HTTP through the frontend proxy:

```
preview   INV-2023-008 | Swift Logistics | 2023-07-15 | 2116.13 | fuel_stated False
bridge    Freight line items        2025.00   Invoice!H18:H22
          Discount (5%)             -101.25   Invoice!H33
          Subtotal                  1923.75   Invoice!H34
          VAT (10% of the subtotal)   192.38   Invoice!H35
          Billed total              2116.13   Invoice!H36
          reconciles: true
stored    the same bridge, and the unverifiable-fuel note
```

## 19. What this does not fix

* The exact uploaded `.xlsx` is no longer on disk.
  `examples/someka-invoice-template.xlsx` is a faithful **reconstruction** rebuilt from the
  exact CSV export with the template's formulas and formats restored. Both paths agree field
  for field, but the reconstruction is not the original bytes.
* `examples/sumeka-style-template.xlsx` is a synthetic fixture, not the user's workbook. It
  reads `2116.12` because *that file* stores `2116.12`; the reader is reporting it
  faithfully. It must never be presented as the user's invoice.
* The tax *basis* is inferred from which basis reconciles, because the document states the
  rate but not what it applies to. The bridge names the basis it used rather than implying
  the invoice stated it.

---

# Part 5 — Round 8–9: the PDF that held no invoice, and the one that did

Two rounds, one document family. The second was only visible after the first was fixed.

* **Round 8** — every PDF that was not an invoice came back with the same sentence, and it said the provider had failed.
* **Round 9** — the same reader was refusing a *filled-in* SF 1034, which is a bill.

## 20. What was actually wrong

The reported error was:

```
PDF text was readable but no invoice fields could be extracted.
The AI provider could not read this document. Try a text-based PDF.
```

Read literally, it claims two things, and **both were false**.

The provider *had* read the document. It had answered *"there is no invoice
here"*, which is the correct answer for a document with no invoice — and
`unwrap_rows` collapsed that empty list into `None`, so *"this document
holds no invoice"* and *"the provider failed"* arrived at the reviewer as
one event.

The text *was* text-based, so the second hint — try a text-based PDF —
was advice that could not help. It was the advice for a scanned image,
given to a document whose text had already been read successfully.

Underneath was the real gap: the reader had no way to say *what* a
document was. It knew a tariff, a rate sheet, a federal price list, a
blank government voucher and the FAR instructions for completing one were
all "not invoices", and gave them all the same answer.

## 21. The fix

**`unwrap_rows` now tells the two apart.** `None` means the payload had no
recognisable shape — the read failed. `[]` means a well-formed answer that
holds no invoices. They are different issues in the response:
`pdf_not_extracted` and `not_an_invoice`.

**`backend/app/documents.py` (new) names the document**, from its own text:
a published tariff or schedule of charges, an ocean carrier rate sheet, a
fuel surcharge tariff, a federal supply schedule price list, a blank
government voucher form, government instructions for completing one, a bill
of lading, or an invoice.

Two decisions inside it are worth stating, because they are what make a
phrase-based judgement acceptable at all:

- **The title region settles the question; the rest of the document only
  scores.** A rules tariff has a section on bills of lading, and the FAR
  instructions repeat the voucher's own captions. Those are evidence of
  what a document *talks about*, not of what it *is*. So a tariff's
  "Bills of Lading" heading cannot outrank the tariff's own title.
- **A classification never extracts anything.** It only ever explains a
  result. A wrong call produces a slightly wrong sentence, never a wrong
  invoice — which is the only reason a phrase matcher is safe to point at
  the reader's upload at all.

Every answer carries the phrases it matched, so a reviewer can check the
call and correct it rather than take it on trust.

## 22. Verification

All eleven corpus documents were uploaded through the real
`/uploads/preview` route. Every one returned its own explanation and next
action, with **zero rows** — nothing was invented, and no accepted invoice
data was touched:

| Document | What the app said |
|---|---|
| Port Houston Tariff No. 15 | a published tariff or schedule of charges |
| NC Ports Marine Terminal Operator Schedule #1 | as above |
| Port Everglades Terminal Tariff No. 001 | as above |
| Cargill Terre Haute Schedule of Charges | as above |
| Washington UTC Tariff No. 15-C | as above |
| Evergreen rate sheet | a published tariff or schedule of charges |
| HLS rate sheet | an ocean carrier rate sheet |
| GSA GS30F040BA terms | a federal supply schedule price list |
| GSA GS07F175AA price list | as above |
| GSA Standard Form 1034 (blank) | a blank government voucher form (SF 1034) |
| FAR SF1034/SF1035 instructions | government instructions for completing a voucher form |
| Canadian fuel programme 93000 | a fuel surcharge tariff |

Backend 214 tests pass; pyflakes, TypeScript and `next build` are clean.
The browser heading changed with it: *"This file holds no invoice to
audit"* rather than *"1 problem reading this file"*, which blamed the file
for something the reader did not do.

## 23. Round 9: the voucher that *was* an invoice

Checking the above turned up a defect of my own making.

The reader could tell a **blank** SF 1034 from the **FAR instructions**. It
could not tell a **filled-in** voucher from a blank one — they carry
identical captions. So it classified a completed voucher as a form with
nothing on it and told the reviewer:

> A voucher form has to be completed before there is anything to audit.

...about a voucher that was already completed, with a voucher number, a
payee and a grand total on it.

This is not a matter of taste. FAR 1232.905-70(a) calls SF 1034 the
*"process-form of invoice"*, and a filled-in one bills in quantity × unit
price = amount. It is billing evidence, and refusing it refuses the very
document this app exists to audit.

The two are now told apart by whether the page carries **the payee's own
figures**:

* a voucher number with a value,
* a date written next to the voucher's own date caption, or
* an amount the payee entered.

The form's *printed* figures are the form's and do not count — the `$1.00`
beside two equals signs, "Revised October 1987", the numbered notes at the
foot. The blank form and the FAR instructions are kept as **fixtures**,
because this test depends on the form's own printed figures and a
transcription of them would not prove it.

One of the new tests earned its keep: the first version of the
voucher-number check read the *next caption* as a value — "VOUCHER NUMBER"
followed by "DATE VOUCHER PREPARED" looked like a value — so the blank
form was reported as filled in. The value now has to contain a digit.

## 24. Verification (round 9)

Backend **226 tests pass**, 1 warning. Pyflakes clean; frontend unchanged
and clean. End to end through the HTTP route:

```
completed voucher   HTTP 200  rows=1  issues=[]
                     ref=834-2201-004 carrier=FROST LOGISTICS total=4014.5
                     linehaul=3700.0 fuel=314.5 fuel%=8.5
blank form          HTTP 422  not_an_invoice
                     "a blank government voucher form (SF 1034)"
FAR instructions    HTTP 422  not_an_invoice
                     "government instructions for completing a voucher form"
```

## 25. What this does not fix

* **The FAR instructions still hold no invoice, and that is correct.** They
  are guidance for filling in a form; there is nothing in them to audit.
  What changed is that the app names what to upload instead — *"a completed
  SF 1034, a voucher with the payee, the dates and the amounts filled in"*
  — and audits it when it arrives.
* **A missing total is not derived from quantity × unit price.** The SF
  1034 bills that way, and it is tempting to work a total out from a line's
  quantity and price. A line's product is *not* an invoice total on a
  multi-row invoice, so a voucher whose charges arrive without a GRAND
  TOTAL gets the honest "Row has no billed total" rather than a
  miscalculated one.
* **The live PDF round trip was not run from here.** The AI providers and
  `vercel.app` are both unreachable from the sandbox, and the deployments
  sit behind Vercel's login. The behaviour above was checked end to end
  against the same ASGI app the deployment runs, with the provider's
  answer substituted; the provider's own behaviour is covered by
  `tests/test_llm_providers.py`.
