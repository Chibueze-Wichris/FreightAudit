# FreightAudit AI — working MVP

A local-first, single-workspace freight audit pilot. The database persists invoice records and findings; uploaded bytes are read in memory for preview and are not stored. Claim PDFs are drafts and are never sent.

## Ingestion behaviour, in one paragraph
A file is read as either a **flat table** (header row plus invoice rows) or a **document** (title/metadata block, line-item table, totals block — the shape most Excel invoice templates use). CSV and XLSX are parsed locally; PDFs need an AI key for field extraction. A row reaches the preview only when its billed total is positive and its invoice number and carrier were read from the file — the app never fills gaps with "Unknown Carrier", the file name, today's date, or $0.00. When a file cannot be read, the response says why and what to try.

## Current supported scope
- Email/password single-user workspace initialization (first registration only; password >=12 chars).
- CSV/XLSX invoice previews with required columns `reference,carrier,invoice_date,billed_total`; optional `linehaul,fuel_amount,fuel_percent,lane`.
- Text-PDF rate sheets get a fuel-rate proposal with a page reference (AI when a key is configured, rule-based otherwise); the user must confirm/edit the percentage before approval. Manual terms entry is also available.
- Deterministic duplicate exact invoice fingerprint check and fuel amount reconciliation against approved percentage, rounded to cents.
- Finding review states and evidence-bearing dispute PDF draft download.
- Text-based invoice PDFs: field extraction requires `OPENROUTER_API_KEY` or `GEMINI_API_KEY`. Scanned/image PDFs are rejected with an explicit message; OCR is not implemented.
- Visual Excel invoice templates (title block, metadata, line items, totals) are read as one invoice per block, not one row per line item. The issuer is found by the labels templates actually use (`Company Name`, `Carrier`, `Vendor`, …) or, failing that, from the party the invoice pays. A carrier inferred that way is flagged for confirmation, because a wrong carrier matches the wrong contract.
- A line-item table is read through its own header row, so the description and the amount come from the right columns, and a metadata row stays metadata even when the sheet repeats the total beside the date.
- Published fuel surcharge tariffs are read locally: the tariff number, its effective date, the rate, the carriers it covers, and whether the rate is per mile or a percentage. A per-mile tariff is never proposed as a percentage, and the fuel rule follows the approved terms.
- Formula totals are calculated locally (`=B13*C13`, `=SUM(D13:D14)`, cell references, `SUM`/`MIN`/`MAX`/`AVERAGE`), so a template that was generated rather than filled in by hand does not have to be re-saved in Excel first. A formula outside that subset is reported by cell reference, never guessed at.
- A metadata row is never a charge: a phone number, address, or account number in the issuer block cannot be summed into a billed total.
- Ambiguous dates are read day-first and flagged for review.
- Problems are scoped: a row that could not be read is reported against that row, and a file-level problem is reported against the file. An invoice with a total but no linehaul is flagged `unverifiable_fuel`, so it cannot be mistaken for a clean audit.
- Notes are graded by what they ask of the reviewer, and shown that way: **Confirm** (a person must decide something), **Not verified** (something could not be checked from the document), and **Note** (a neutral fact about how the file was read). The grade is kept when the invoice is stored, so a "confirm the billed party" question is still a question in the audit queue.
- Editable dispute text can be exported as PDF; claims are not sent. No accessorial, date-tier, fuel-index lookup, or multi-tenant isolation.

## Run locally (PostgreSQL)
1. Start PostgreSQL 16 and create a database; or run `docker compose up --build` after copying `.env.example` to `.env` and changing both secrets.
2. Backend: `cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`; set `DATABASE_URL=postgresql+psycopg://...`, `JWT_SECRET` to a random secret, then `uvicorn app.main:app --reload --port 8000`.
3. Frontend: `cd frontend && npm install && BACKEND_URL=http://127.0.0.1:8000 npm run dev`.
4. Open `http://localhost:3000`. First-time register initializes the single account. API docs at `http://localhost:8000/docs`.

For lightweight tests, run from `backend`: `pip install -r requirements.txt pytest httpx && pytest`. The suite is offline — no provider keys are needed and no network call is made.

## Environment
`.env.example` lists every variable. For a fully local run leave `OPENROUTER_API_KEY` and `GEMINI_API_KEY` empty; add `DISABLE_AI=1` to guarantee no document text is ever sent to a provider.

## Try the synthetic fixture
In the app, register the single-user workspace, open **Contracts**, enter `Northstar Freight` as the carrier and upload `examples/northstar-sample-rate-sheet.pdf`. Verify the proposed 20% rate and approve it. Then go to **Audits** and preview/confirm `examples/demo-invoices.csv`. It should show a fuel variance and a possible duplicate; both records are intentionally synthetic.

## Ingestion fixtures
`examples/demo-invoices.csv` is a flat table. `examples/visual-invoice-template.csv` is a visual template (title block, metadata, line items, totals) that exercises the document reader. `examples/someka-invoice-export.csv` is a real template export — two party blocks side by side, a discount and a VAT rate, and a total that only reconciles if you apply both. `examples/someka-invoice-template.xlsx` is a **reconstruction** of that export as a formula-driven workbook (the original upload is not on disk); it exercises the formula and number-format paths the CSV cannot. `examples/fuel-surcharge-tariff-93000.pdf` is a published fuel surcharge tariff.

Upload the flat CSV and the template export to see the two paths; the preview panel shows which reader was used and why.

The template export should read as **one** invoice: `INV-2023-008`, Swift Logistics, 2023-07-15, $2,116.13, with $2,025.00 of freight lines. The carrier is read from the payment recipient, and the preview asks you to confirm it.

The preview also shows the **reconciliation bridge** — the arithmetic behind the total, with the cell each component came from:

```
Freight line items        $2,025.00    Invoice!H18:H22
Discount (5%)             − $101.25    Invoice!H33
Subtotal                  $1,923.75    Invoice!H34
VAT (10% of the subtotal)   $192.38    Invoice!H35
Billed total              $2,116.13    Invoice!H36
```

The bridge is built from the document's own numbers and then checked. If the components do not add up, the gap is named and the bridge says it does not reconcile; a rate is never bent to make the arithmetic work. The fuel column reads "not stated" on this invoice, because the document says nothing about fuel — which is not the same as billing no fuel.

The preview is a table row with an expandable detail row: the row carries what the reviewer scans (reference, carrier, date, linehaul, fuel, total) and the detail row carries the bridge and the notes. On this invoice the notes are:

```
Confirm       The carrier was identified from the document: named as the payment recipient
              (Swift Logistics). Confirm it is the party being billed.
Note          The invoice does not name a linehaul; it is the sum of the freight line items.
Not verified  Invoice INV-2023-008: this invoice states no fuel surcharge, so the fuel
              cannot be checked against the approved terms.
```

Each row is a table row, and each note says whether it needs an answer, is a limit on what could be checked, or is just a fact about how the file was read. A PDF read by hosted AI follows the same rules: the extraction prompt asks for `null` when the document states no fuel figure, because inventing a `$0.00` would make an unchecked invoice look checked.

The tariff should propose its own terms — tariff 93000, effective 2026-03-26, USD$0.0060 per mile plus a flat fee per carload — rather than a percentage of the linehaul.

## Import CSV example
```csv
reference,carrier,invoice_date,billed_total,linehaul,fuel_amount,fuel_percent,lane
INV-1001,Northstar Freight,2026-11-01,1250,1000,250,25,ABJ-LAG
```
Create an approved Northstar contract with fuel rate 20%. An audit will flag the $50 difference. Duplicate fingerprint is carrier + invoice reference + billed total, plus the invoice date when one was read (undated rows therefore still match). Review duplicates carefully: corrected or reissued invoices can be legitimate.

## Safety and limitations
Before production use: add CSRF/rate limiting, account recovery and user management, authorization policy, audit log, file retention controls, malware scanning, backups, schema migrations, robust PDF/XLSX parsing limits, contract version/effective dates, richer validation and security review. Do not treat estimated variances as recovered savings or use them to automatically withhold payment.
