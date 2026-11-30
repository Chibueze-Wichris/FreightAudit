# Where to find US invoices, contracts and tariffs to test against

Documents that are genuinely different in structure, not variations on a
template. Each entry says what kind of document it is, so you know what it
tests, and whether it was opened and run through the app.

**Status key**

- **Run through the app** — the file was read by the parser and the result is
  recorded in the test suite.
- **Opened** — the document was fetched and read; the structure is confirmed.
- **Text confirmed, bytes unavailable** — the document's content was read
  through the page reader, but the sandbox cannot download the PDF binary
  (those hosts refuse direct download), so the parser was tested against a
  PDF carrying the same text.

---

## 1. LTL fuel-surcharge tariffs — the contract the app actually audits

These are the documents that decide what a fuel surcharge *should* be. They
are also where the shapes are hardest: most carriers publish a **table**, not
a percentage.

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 1 | XPO CNWY 190-S, Master Fuel Related Increase | Tariff (PDF, % band table) | https://www.xpo.com/cdn/download_files/s1/p2831/CNWY_190-S_July_2025.pdf | Text confirmed; **run through the app** |
| 2 | AAA Cooper Rules Tariff 190-AG, Item 180-10 | Tariff (PDF, index-column band table) | https://www.aaacooper.com/docs/default-source/default-document-library/tariff/RulesTariff190.pdf | Text confirmed; **run through the app** |
| 3 | Estes Express Rules Tariff | Rules tariff (PDF) | https://www.estes-express.com/dA/ea677fdb-3bfa-45fb-9ef8-511174177f84/EstesRulesTariff.pdf | Opened |
| 4 | Central Transport Rules Tariff CT100 | Rules tariff (PDF) | https://www.centraltransport.com/!downloads/ctii_rules.pdf | Opened |
| 5 | Magnum LTL 125 Rules and Special Services Tariff | Rules tariff (PDF) | https://magnumlog.com/wp-content/uploads/2023/09/Rules-Tariff-125-8-30-2023.pdf | Opened |
| 6 | R+L Carriers Freight Rules Tariff | Rules tariff (PDF) | https://www.rlcarriers.com/freight/shipping-documents/rules-tariff | Opened |
| 7 | Saia International and Offshore Rules Tariff | Rules tariff (PDF) | https://assets.ctfassets.net/kjv8gs2ccggb/4h84QoU6LUXyZGYv1EpdVu/7bce8e619ed071ed211a1e1d4ebddf94/International_and_Offshore_Rules_Tariff.pdf | Opened |
| 8 | Saia International and Offshore Market Tariff | Rate card (PDF) | https://assets.ctfassets.net/kjv8gs2ccggb/4h84QoU6LUXyZGYv1EpdVu/defbc096ad4a3b9d40b31ff620fddbda/International_and_Offshore_Market_Tariff.pdf | Opened |

**Why #5 is worth its own line:** Magnum's accessorial schedule mixes rate
units inside one table — per shipment, per CWT, per piece, per handling unit
per day, per 15 minutes, per 1,000 pounds per mile, and *4.5% of LH charges*.
Any reader that assumes one unit will misprice it.

---

## 2. Port and marine-terminal tariffs — per container, per ton, per day

No fuel percentage here. These bill by handling unit, container count, or
day, which is a different arithmetic entirely.

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 9 | Port Houston Tariff No. 15 | Terminal tariff (PDF) | https://porthouston.com/wp-content/uploads/2024/12/v2-Tariff-15.-January-1-2025-12.5.24.pdf | **Run through the app** |
| 10 | Port of Seattle Terminals Tariff No. 5 | Terminal tariff (PDF) | https://www.portseattle.org/sites/default/files/2025-11/Terminals%20Tariff%20No%205%2001.01.2026%20FINAL.pdf | Opened |
| 11 | NC Ports Marine Terminal Operator Schedule #1 | Terminal tariff (PDF) | https://ncports.com/wp-content/uploads/2024/10/Marine-Terminal-Tariffs-and-Pricing-October-2024.pdf | **Run through the app** |
| 12 | Port Everglades Terminal Tariff No. 001 | Terminal tariff (PDF) | https://cdn.prod.website-files.com/645d74e69705926c77972aad/6aa4219ebfdeb17ea099d986_TariffBasedServicesFees_2026-10-01.pdf | **Run through the app** |

---

## 3. Government billing and federal contracts

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 13 | GSA Standard Form 1034, Public Voucher for Purchases and Services | **Government voucher** (PDF) | https://www.gsa.gov/system/files/SF1034-87c.pdf | **Run through the app** |
| 14 | GSA GS30F040BA, Transportation and Logistics terms and conditions | **Federal contract** (PDF) | https://www.gsaadvantage.gov/ref_text/GS30F040BA/GS30F040BA_Terms_and_Conditions_GS30F040BA.pdf | **Run through the app** |
| 15 | GSA GS07F175AA, Aldevra federal price list | **Federal price list + contract** (PDF) | https://www.gsaadvantage.gov/ref_text/GS07F175AA/GS07F175AA_GSASchedulePricelistTextFile_20250623.pdf | **Run through the app** |
| 16 | SF1034 / SF1035 payment instructions | Federal payment rules (PDF) | https://www.acquisition.gov/node/54106/printable/pdf | **Run through the app** |

**Why #13 matters:** SF1034 bills in *quantity × unit price = amount* with
cost-per and a continuation sheet — a government form where the money is not
in a freight-style table at all.

And why #13 is not the same thing as #16: **the blank form and the FAR
instructions are not invoices, but a completed SF 1034 is.** The FAR calls
the form the "process-form of invoice" (FAR 1232.905-70(a)), and a filled-in
one claims money in quantity × unit price = amount — it is billing evidence,
and refusing it would refuse the very document this app exists to audit.
The reader tells the two apart by whether the page carries the payee's own
figures: a voucher number with a value, a date written next to the voucher's
own date caption, or an amount the payee entered. The form's own printed
figures — the "$1.00" beside two equals signs, "Revised October 1987", the
numbered notes at the foot — are the form's, and do not count.

---

## 4. Warehouse and storage schedules

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 17 | Cargill Terre Haute Elevator, Schedule of Charges (US Warehouse Act) | **Warehouse schedule** (PDF) | https://www.bluewatershipping.com/uploads/files/3-6646%20Terre%20Haute%20Elevator%20APPROVED%2024-09-01.pdf | **Run through the app** |
| 18 | Washington UTC Tariff No. 15-C, household goods | State tariff (PDF) | https://www.utc.wa.gov/sites/default/files/2021-02/Tariff%2015-C.PDF | **Run through the app** |
| 19 | Crowley international warehousing charges | Rate card (PDF) | https://www.crowley.com/wp-content/uploads/sites/7/2021/10/Warehousing-Charges-14th-Revised-1.pdf | From search |

**Why #17 is worth its own line:** its storage rate is *one-seventh of one
cent per bushel per day*. A rate expressed as a fraction of a cent is not a
percentage, a per-mile rate, or a flat fee, and the reader says so rather
than inventing one.

---

## 5. Actual invoices and bills of lading — the billing evidence

These carry money, which the tariffs above do not.

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 20 | LearnLTL, Sample Bill of Lading | **Filled BOL** (PDF) | https://learnltl.com/resources/sample-bill-of-lading.pdf | Opened |
| 21 | LearnLTL, Annotated Sample Invoice | **Filled freight invoice** (DOCX) | https://learnltl.com/resources/sample-annotated-invoice.docx | Opened; **shape run through the app** |
| 22 | LearnLTL, Invoice Dispute Guide | Playbook (PDF) | https://learnltl.com/resources/invoice-dispute-guide.pdf | From search |
| 23 | FreightPaperwork, filled short-form LTL BOL | **Filled BOL** (page + image) | https://freightpaperwork.com/bill-of-lading-example/ | Opened |
| 24 | AgileD, freight invoice template | **Invoice template** (web) | https://agiled.app/invoice-templates/freight | From search |

**Why #21 is the most useful document in the list.** It is the shape LTL
carriers actually bill: published base rate → negotiated discount → minimum
charge floor → fuel on the raised base → accessorial → total. The
arithmetic is:

```
$310.00 published base
−$201.50 negotiated discount (65%)
= $108.50 discounted base
→ $185.00 minimum charge applies (floor)
$185.00 × 22% fuel surcharge = $40.70
+ $95.00 liftgate accessorial
= $320.70 total due
```

`examples/ltl-minimum-charge-sample.csv` reproduces that shape and
`backend/tests/test_ltl_invoice_shapes.py` holds the arithmetic.

---

## 6. Rate cards and the fuel index

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 25 | EIA Weekly Petroleum Status Report, Table 14 | **Index data** (PDF) | https://www.eia.gov/petroleum/supply/weekly/pdf/table14.pdf | Opened |
| 26 | UPS 2026 Small Business Rates | **Rate card** (PDF) | https://assets.ups.com/adobe/assets/urn:aaid:aem:55ea4f4a-4f24-4415-bed7-bb2fa19d187b/original/as/sbr-final-us-en.pdf | Opened |
| 27 | FedEx Service Guide | **Rate card** (web) | https://www.fedex.com/en-us/service-guide.html | From search |

**Note on #25:** the fuel index the LTL tariffs key to is in this table. At
the time of writing the US on-highway diesel average is well above the
$5.30 ceiling printed in XPO's table, so the "increase by 0.50% for each five
cents" clause in Note 6 is live. A band table whose top row is stale is the
kind of thing the app should make visible.

---

## 7. A corpus for volume testing (not authoritative)

| # | Document | Type | Link | Status |
|---|---|---|---|---|
| 28 | Ocean carrier rate-sheet corpus (Evergreen, MSC, ONE, COSCO, HLS) | Tariffs + rate sheets (PDF/XLSX) | https://github.com/tejasladhe24/freight-rate-sheet-extractor/tree/main/documents | **Run through the app** |

The Evergreen, HLS and MSC files are kept in the repository under
`backend/tests/fixtures/rate-sheets/`. None of them carries a fuel table —
Evergreen's tariff says "rates include BAC (Bunker Charge)" — so the
correct result is *no terms*, and that is what
`backend/tests/test_published_corpus.py` asserts.

---

## What the app does with each shape today

| Shape | Behaviour |
|---|---|
| Fuel surcharge published as a band table (XPO, AAA Cooper) | Read as a table, with the index named and the rate range shown. Approved as the table. |
| Fuel surcharge as a single percentage | Read as a percentage; audited against linehaul × percent. |
| Fuel surcharge per mile plus a flat fee (tariff 93000) | Read as per mile; never rounded into a percentage. |
| Spreadsheet invoice with formulas | Formulas evaluated locally; the bridge shows items, discount, subtotal, tax, total. |
| LTL invoice with a minimum charge floor | The floor is shown as its own line; fuel charged on the raised base is found. |
| Invoice that states no fuel | Reported as "not stated", never as $0.00. |
| Document with no fuel surcharge in it | No terms proposed; the reviewer is asked to enter the rate by hand. |

---

## The acceptance run: eleven documents through the audit box

Every one of these was uploaded to the running app. None of them is an
invoice, and the app now says so — by name, with the words that decided it.

| # | Document | What it is | What the app says |
|---|---|---|---|
| 9 | Port Houston Tariff No. 15 | Terminal tariff | "a published tariff or schedule of charges" — upload under Contracts for its rates |
| 11 | NC Ports Marine Terminal Operator Schedule #1 | Terminal tariff | as above |
| 12 | Port Everglades Terminal Tariff No. 001 | Terminal tariff | as above |
| 13 | GSA Standard Form 1034, Public Voucher | Blank government voucher form | "a blank government voucher form (SF 1034)" — the form with nothing filled in, so there is nothing to audit |
| 14 | GSA GS30F040BA terms and conditions | Federal supply schedule price list | "a federal supply schedule price list" |
| 15 | GSA GS07F175AA price list | Federal supply schedule price list | as above |
| 16 | SF1034 / SF1035 payment instructions | Federal payment rules | "government instructions for completing a voucher form" — these are instructions, not a bill |
| 17 | Cargill Terre Haute Schedule of Charges | Warehouse schedule | "a published tariff or schedule of charges" |
| 18 | Washington UTC Tariff No. 15-C | State tariff | as above |
| — | Canadian fuel programme 93000 | Fuel surcharge tariff | "a fuel surcharge tariff" — its terms are proposed under Contracts, per mile |
| 28 | Evergreen rate sheet | Ocean rate sheet | "a published tariff or schedule of charges"; it publishes no fuel surcharge, so no terms are proposed |

Two things this run changed in the app:

- **A document that was read and holds no invoice is no longer reported as a
  failure.** The provider answered "there is no invoice here", which is
  correct, and the old message said the provider could not read the file
  and suggested a text-based PDF — advice that could not help, because the
  text was readable.
- **The app now names the document.** The classification is shown with the
  words that decided it, so a reviewer can check the call rather than take
  it on trust.
- **A completed SF 1034 is audited; a blank one is not.** The blank form
  and the FAR instructions are not invoices, and both now say which one
  they are and what to upload instead. A voucher that has been filled in
  is a bill, and is read as one.

## Known limits, stated plainly

- **The PDF path needs a hosted AI key.** Without `OPENROUTER_API_KEY` or
  `GEMINI_API_KEY`, only the deterministic reader runs, and a visual invoice
  PDF may not produce a row. Both keys are set on the hosted backend, and
  both providers are tried in turn: one provider being rate limited no
  longer ends the attempt.
- **Scanned PDFs are not supported.** The contract reader raises a clear
  error rather than guessing.
- **The contract reader takes text PDFs only.** Rate sheets published as
  spreadsheets are not accepted yet.
- **The hosted frontend's `BACKEND_URL` was missing.** Its `/api` rewrite
  fell back to `127.0.0.1:8000`, so the deployed app could not reach the
  backend. It now points at the deployed backend.
- **Accessorial and date-tier clauses are out of scope for this pilot.**
