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
- Visual Excel invoice templates (title block, metadata, line items, totals) are read as one invoice per block, not one row per line item. The issuer is found by the labels templates actually use (`Company Name`, `Carrier`, `Vendor`, …) or, failing that, from the name typed in the issuer block.
- Formula totals are calculated locally (`=B13*C13`, `=SUM(D13:D14)`, cell references, `SUM`/`MIN`/`MAX`/`AVERAGE`), so a template that was generated rather than filled in by hand does not have to be re-saved in Excel first. A formula outside that subset is reported by cell reference, never guessed at.
- A metadata row is never a charge: a phone number, address, or account number in the issuer block cannot be summed into a billed total.
- Ambiguous dates are read day-first and flagged for review.
- Problems are scoped: a row that could not be read is reported against that row, and a file-level problem is reported against the file. An invoice with a total but no linehaul is flagged `unverifiable_fuel`, so it cannot be mistaken for a clean audit.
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
`examples/demo-invoices.csv` is a flat table. `examples/visual-invoice-template.csv` is a visual template (title block, metadata, line items, totals) that exercises the document reader. Upload both to see the two paths; the preview panel shows which reader was used and why.

The visual template should read as **one** invoice: `FR-2026-0042`, Northstar Freight, 2026-11-14, $1,350.00, with $1,000.00 linehaul and $250.00 fuel.

## Import CSV example
```csv
reference,carrier,invoice_date,billed_total,linehaul,fuel_amount,fuel_percent,lane
INV-1001,Northstar Freight,2026-11-01,1250,1000,250,25,ABJ-LAG
```
Create an approved Northstar contract with fuel rate 20%. An audit will flag the $50 difference. Duplicate fingerprint is carrier + invoice reference + billed total, plus the invoice date when one was read (undated rows therefore still match). Review duplicates carefully: corrected or reissued invoices can be legitimate.

## Safety and limitations
Before production use: add CSRF/rate limiting, account recovery and user management, authorization policy, audit log, file retention controls, malware scanning, backups, schema migrations, robust PDF/XLSX parsing limits, contract version/effective dates, richer validation and security review. Do not treat estimated variances as recovered savings or use them to automatically withhold payment.
