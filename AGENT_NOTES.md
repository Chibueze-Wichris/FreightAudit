# Agent notes

My own working notes: what I think is true, what I am unsure of, and what I
intend to do next. This is not a summary for the reviewer — it is the
scratchpad that keeps the reasoning honest across a long session.

---

## Open threads

1. **The exact uploaded `.xlsx` is still not on disk.** The CSV export of
   it is (`examples/someka-invoice-export.csv`), and
   `examples/someka-invoice-template.xlsx` is a faithful *reconstruction*
   rebuilt from that CSV with the template's formulas and formats restored.
   Both paths now agree on every field. But the reconstruction is not the
   original bytes, and no claim about the original file's *formatting* can
   be verified from it. If the original reappears, it should be diffed
   against the reconstruction and the reconstruction replaced if they differ.

2. **`examples/sumeka-style-template.xlsx` is a synthetic fixture, not the
   user's workbook.** Inspected this round: it reads `INV-2023-008`, Swift
   Logistics, `2023-07-15`, total `2116.12`, linehaul `1800.00`, fuel
   `316.12`, lane `Lagos -> Kano`, and it now carries a reconciling bridge
   (`Line items 2116.12 → Subtotal 2116.12 → Billed total 2116.12`). Its
   total is `2116.12` because *that file* stores `2116.12` — the reader is
   reporting the file faithfully, and it is not the same document as the
   Someka export. It must never be presented as the user's invoice.

3. **The bridge's tax basis is inferred, not read.** The document says "VAT
   Rate 10%" but does not say what the 10% applies to. The bridge works out
   which basis (subtotal or line items) makes the document's own total add
   up, and labels the line accordingly. That is an inference, so the label
   names the basis explicitly ("VAT (10% of the subtotal)") rather than
   presenting the basis as if the invoice had stated it. A document that
   *did* state the basis would be better; that is a parser gap, not a
   bridge gap.

4. **The corpus PDFs are not in git.** `examples/user-uploads/` holds the
   eleven published documents the reader was tested against, and it is
   gitignored: they are large, and `SOURCES.md` already carries their
   links. Two of them *are* committed, because the tests depend on their
   exact printed figures — the blank SF 1034 and the FAR instructions,
   under `backend/tests/fixtures/vouchers/`. If the corpus is ever
   refreshed from the source links, the fixtures have to be refreshed with
   it, or the voucher tests stop testing the real form.

5. **A completed SF 1034 with charges but no GRAND TOTAL is not
   repaired.** The form bills in quantity × unit price = amount, so a
   total *could* be worked out from a line's quantity and price. I did not
   do it: a line's product is not an invoice total on a multi-row invoice,
   and a miscalculated billed total is worse than a missing one. Such a
   voucher gets the honest "Row has no billed total". If this is ever
   wanted, it needs to be done in the voucher path only, and labelled the
   way `linehaul_derived` labels a derived linehaul.

6. **The live PDF round trip has still never been run from a browser.**
   The AI providers and `vercel.app` are both unreachable from the sandbox,
   and the deployments sit behind Vercel's login. Everything in rounds 8
   and 9 was verified against the same ASGI app the deployment runs, with
   the provider's answer substituted. The provider's own behaviour is
   covered by `tests/test_llm_providers.py`, but the substitution is a
   substitution.

## Judgement calls I made

- **Render cells through their number format** rather than "read the raw
  number and round it". Reason: the format is what the author saw. A
  workbook that stores `2116.125` under `$#,##0.00` *displays* `$2,116.13`,
  so the displayed value is the fact. This also fixes the rate bug for
  free, and it matches the CSV export of the same workbook exactly — the two
  paths now agree cell for cell, which is the strongest evidence available
  that the reading is right.
- **Rebuilt the sample workbook rather than shipping the user's XLSX.** The
  uploaded `.xlsx` is no longer on disk; the CSV export of it is. So the
  workbook is regenerated from that CSV with the template's formulas and
  formats restored. It is a faithful reconstruction, not the original
  bytes — the docs must say so plainly rather than imply the original file
  is being tested.
- **Kept the fixture out of the "real samples" tests as an original.** It
  belongs next to the CSV as a *reconstruction*, labelled as such, and it
  earns its place because it exercises the formula and format paths that
  the CSV cannot.
- **The bridge is rebuilt server-side at audit time, not stored as the
  browser sent it.** The row carries the *components* the reader found, so
  the API can rebuild the bridge itself. A bridge edited in the browser
  cannot become the stored truth, and the stored bridge's total is pinned to
  the stored billed total.
- **An unexplained residual is shown but does not count as reconciling.** The
  residual line is labelled "Other charges (not itemised)" so the visible
  components still add up to the visible total, but `reconciles` is `false`
  and a note says how much is unexplained. A bridge that only adds up
  because a number was moved is worse than no bridge.
- **`fuel_stated` is a separate fact from `fuel_amount`.** The document
  either states a fuel figure or it does not. `$0.00` fuel means "no fuel
  billed"; it must never be used for "the document says nothing about fuel".
- **One shared API test database.** `app.db` reads `DATABASE_URL` once, at
  first import, so per-file `setdefault` names only applied to whichever
  test module the runner imported first. Three files claimed three
  databases and all shared one. Now one explicit file, reset per module.
- **A note is graded by what it asks of the reviewer.** `confirm` (a person
  must decide something), `unverifiable` (something could not be checked
  from the document), `note` (a neutral fact about how the file was read).
  The three used to be rendered identically in amber, so a reviewer could
  not tell which one needed them. The kind travels with the text through
  the preview, into storage, and back out into the audit queue — a
  question that only exists during the upload is a question that gets
  lost.
- **The hosted-AI prompt must ask for `null`, not `0`, for an unlisted
  fuel figure.** It used to say "use 0 if not listed", which turned
  "the document says nothing about fuel" into "the document bills no
  fuel" — an unchecked invoice made to look checked. The prompt now asks
  for `null` and states the figure's absence separately from its value
  (`fuel_stated`).

- **The title region settles a document's kind; the rest only scores.** A
  rules tariff has a section on bills of lading, and the FAR instructions
  repeat the voucher's own captions. Those are evidence of what a document
  *talks about*, not of what it *is*. The first version of the classifier
  had the bill of lading outrank the tariff, and a test caught it.
- **A classification never extracts anything.** It only explains a result,
  so a wrong call produces a slightly wrong sentence rather than a wrong
  invoice. That is the whole reason a phrase matcher is safe to point at
  somebody's upload. It is the property I would give up last.
- **Every classification shows the phrases that decided it.** A call a
  reviewer cannot check is a call they cannot correct, and "the AI says it
  is a tariff" is not good enough for a document that decides whether an
  upload gets audited.
- **A document that was read and holds no invoice is not a failure.** The
  provider answering "there is no invoice here" is the correct answer, not
  an error, and it must not be dressed up as one. Conversely, a document
  that *looks* like an invoice and yielded none is a failed read — the
  provider has not read it properly.
- **A blank SF 1034 and a completed one are different documents.** The
  form's captions are the same either way, so the reader tells them apart
  by whether the page carries the payee's own figures — a voucher number
  with a value, a date next to the voucher's own date caption, or an
  amount the payee entered. The form's printed figures (the "$1.00" beside
  two equals signs, "Revised October 1987", the numbered notes at the
  foot) do not count. FAR calls the form the "process-form of invoice", so
  a completed one is a bill and is audited like one.
## Things I checked and ruled out

- `openpyxl(data_only=True)` returns `None` for formula cells with no cached
  result — the reason totals vanished from generated workbooks. Our local
  evaluator is the answer, not a re-save in Excel.
- The formula evaluator's `RecursionError` was caused by `"" in "+-"` being
  true; operator checks must use tuples.
- Choosing the right-most numeric cell is unsafe when quantity/rate columns
  exist. The item header identifies the amount column.
- `parse_percent` on the *string* `"5.0%"` gives 5.0, but on the float
  `0.05` it gives 0.05 — a bare fraction is not a percent. Formatting the
  cell first avoids the whole ambiguity.
- `_affixes()` originally stripped quoted literals along with their quotes,
  which silently dropped the `$` from every currency cell. Quoted text is
  now preserved and only the quote characters are removed.
- A bridge for an invoice whose components do not add up must not claim to
  reconcile. The first version set `added = total` after adding the
  residual, which made `reconciles` `true` for every invoice. Now an
  unexplained residual clears the flag.
- The `$101.25` discount is not a cell in the document — the workbook
  states a *rate* (`5.0%`) and computes the subtotal with a formula. The
  bridge derives the discount amount from the stated rate; the assertion
  that `$101.25` appears in the rendered cells was wrong, and the test now
  checks what the document actually shows.
- **The PDF failure was never a provider outage.** The provider had read
  every document perfectly; it had answered "there is no invoice here",
  which is correct. `unwrap_rows` collapsed that empty list into `None`,
  so a correct answer and a failure became one event. Worth checking the
  shape of the model's reply before blaming the provider.
- **The blank SF 1034's title does not match as a literal string.** Its
  extracted text splits it across a newline ("PUBLIC VOUCHER FOR PURCHASES
  AND \nSERVICES OTHER THAN PERSONAL"), so a title marker for the form's
  name never fires on it and it is classified by score instead. It works,
  but it is one re-save away from not working.
- **"VOUCHER NUMBER" followed by "DATE VOUCHER PREPARED" is not a voucher
  number.** The first check for a filled-in voucher read the *next caption*
  as the value and reported the blank form as completed. The value now has
  to contain a digit. A test caught this; the code did not.
- **A bill of lading and an ocean rate sheet carry the same table.** Both
  name ports and container sizes. The one that says it is a bill of lading
  is the one that is — so the bill of lading is checked last, and a test
  pins that an invoice quoting a lane stays an invoice.
- **Deriving a voucher's total from quantity × unit price was left alone
  on purpose.** The shape is real, but a line's product is not an invoice
  total on a multi-row invoice, and a wrong billed total is worse than a
  missing one.

## Next

- Re-check the original `.xlsx` against the reconstruction if it reappears.
- Read the tax *basis* from the document where it is stated, rather than
  inferring it from which basis reconciles.
- Extend the bridge to invoices with accessorial charges the document does
  itemise, so "Other charges (not itemised)" can become itemised lines.
- Run the live PDF round trip from a browser signed in to Vercel. It is the
  one check rounds 7 to 9 could not make here, and it is the one that
  would confirm a real provider reads a completed SF 1034 the way the
  prompt asks it to.
- Decide whether the classifier should ever name a document it is not sure
  about. It reports "unknown" today rather than guessing, and a guess is
  the thing that would be hardest to catch later.
- If the corpus is refreshed from the source links in `SOURCES.md`, refresh
  `backend/tests/fixtures/vouchers/` with it, or the voucher tests stop
  testing the real form.

## The documents that are not invoices

The upload box is asked to read more than invoices. A marine terminal
tariff, a fuel surcharge programme, a federal supply schedule price list and
a blank government voucher all arrive at the same place, and every one of
them used to get the same sentence: "PDF text was readable but no invoice
fields could be extracted", with the hint "The AI provider could not read
this document. Try a text-based PDF".

Both halves of that were wrong. The provider had read the file perfectly --
it had answered "there is no invoice here", which is the correct answer --
and the text *was* text-based, so suggesting a different PDF was advice
that could not help.

- **An empty answer is not a failed read.** `unwrap_rows` collapsed an
  empty list into `None`, so "the document holds no invoice" and "the
  provider failed" arrived at the reader as the same event. They are now
  different answers, and they are different issues in the response.
- **A document is named, with the words that decided it.** `app/documents.py`
  classifies a document from its own text: a terminal tariff, a fuel
  surcharge tariff, a federal price list, a government voucher form,
  government instructions, a bill of lading, or an invoice. The answer
  carries the phrases it matched, so the call can be checked and corrected.
- **The title region settles it; the rest of the document only scores.** A
  rules tariff has a section on bills of lading, and the instructions for
  completing a voucher repeat the form's own captions. Those are evidence
  of what a document talks about, not of what it is.
- **A classification never extracts anything.** It only explains a result,
  so a wrong call produces a slightly wrong sentence rather than a wrong
  invoice. That is what makes a phrase-based judgement acceptable here.
- **An invoice-shaped document that could not be read is still a failed
  read.** If the document looks like an invoice and the provider found
  none, the provider has not read it properly, and the message says that
  rather than calling it "not an invoice".
- **A blank SF 1034 and a completed one are different documents.** The
  form's captions are the same either way, so the reader tells them apart
  by whether the page carries the payee's own figures — a voucher number
  with a value, a date written next to the voucher's own date caption, or
  an amount the payee entered. The form's printed figures (the "$1.00"
  beside two equals signs, "Revised October 1987", the numbered notes at
  the foot) do not count. A completed voucher is a bill — the FAR calls
  the form the "process-form of invoice" — so it is audited like one, and
  a failed read on it says what to check on the page instead of suggesting
  a different file.

The eleven documents in `SOURCES.md` were uploaded to the running app to
check this. All eleven are named correctly. The classifier's tests quote
the real opening text of each, so the classification is pinned without
keeping five megabytes of published PDFs in the repository.

## Where the deployed app stands

PRs #17 to #24 are merged; `main` is at `d184984`. The backend is PROMOTED
at that commit — `dpl_77XBVQE9YryGzik91yhyxTUQRs2T` — and the frontend is
PROMOTED at `dpl_E5vMBuZWcbd1VB4qxuZouYUDUuh7`, which is `37def8f`: PRs #23
and #24 changed no frontend file, and Vercel only rebuilds the projects a
change touches (`enableAffectedProjectsDeployments`), so the frontend was
left alone and is already current.

The backend has both AI keys in its runtime environment. The frontend has
`BACKEND_URL`, without which its `/api` rewrite pointed at
`127.0.0.1:8000` and the deployed app could not reach the backend at all.

Two things about the deployment that are not code:

- **Both deployments are behind Vercel's deployment protection**
  (`ssoProtection: all_except_custom_domains`). Anyone who is not signed
  in to this Vercel account gets a login page instead of the app. There
  are no custom domains on either project, so nothing is exempt.
- **The AI keys are scoped to production only.** A preview deployment of
  the backend has `DATABASE_URL` and `JWT_SECRET` but neither AI key, so
  the PDF path there reports that no provider is configured. That is the
  correct message for that deployment; it is not a missing key.

Two things that could not be checked from the sandbox, and are worth
knowing before anyone reads a green run as a working deployment:

- **The providers themselves are unreachable from here**
  (`openrouter.ai` and `generativelanguage.googleapis.com` both time
  out), and the deployments are behind Vercel's login, so the live PDF
  round trip has to be run from a browser signed in to Vercel. The
  fallback logic itself is covered by `tests/test_llm_providers.py`.
- **`vercel.app` is unreachable from here** (`curl` returns `000`), so
  even the health endpoint cannot be checked from the sandbox. The
  deployment state was read from the Vercel API instead.

The PDF round trip *was* checked end to end against the real HTTP route
with `TestClient`, which is the same ASGI app the deployment runs: all
eleven published documents were uploaded through `/uploads/preview`, and
each returned its own explanation and next action with zero rows.


## The published surcharge table

Most US LTL carriers do not publish one fuel percentage. They publish a
*table*: a price index, and for each band of that index, the surcharge that
applies. XPO prints it as `At $2.90 but less than $2.95 | 27.00% | 54.00%`;
AACT prints it as a pair of index columns followed by an LTL and a TL
percentage. Both are read now, by `contracts._band_terms`.

Three decisions are worth keeping:

- **A table is not one percentage.** Which rate applies depends on the index
  price on the day the shipment moved, so the proposal carries the table
  (`fuel_percent_bands`) and leaves `fuel_percent` empty. Reducing it to a
  single number would state a rate the document does not state.
- **The audit against a table is weaker, and says so.** It can only prove
  over-billing when the billed percentage is above *every* published rate,
  because only then is it over-billed on any band. A billed rate that is one
  of the published rates is confirmed as a published rate; the band itself
  is reported as not verified, because the invoice does not carry the index
  price that selects the band.
- **A document with no fuel table must produce no terms.** The ocean carrier
  tariffs in `tests/fixtures/rate-sheets/` say "rates include BAC (Bunker
  Charge)" and carry no surcharge table. The reader returns "no fuel
  surcharge terms could be read; enter the approved rate by hand" rather
  than inventing a number, and `tests/test_published_corpus.py` holds that
  line.

The empty proposal now carries every term key as `None`, so the shape of a
proposal does not depend on whether anything was read.

## The LTL invoice shape

A LTL invoice is not a spreadsheet of freight lines. It states a published
base rate, takes a negotiated discount off it, checks the result against a
minimum charge, and applies fuel and accessorials to whatever base
survives. `examples/ltl-minimum-charge-sample.csv` is that shape, drawn
from the annotated invoice published with *The Complete Guide to LTL
Shipping*.

Four things had to change to read it, and each is a decision worth keeping.

- **A minimum charge is a floor, not a charge.** The document states the
  base the charges are applied to. Where that base sits above the discounted
  subtotal, the difference is the floor being applied, and the bridge shows
  it as its own line (`kind: minimum`) instead of hiding it in a residual.
  `tests/test_ltl_invoice_shapes.py` holds the arithmetic.
- **A row that restates the rows above it is a checkpoint.** "Discounted
  Base Charge" is the base the discount produced, not another charge. It is
  the subtotal, and it is not added to the line items.
- **A charge after the floor is still a charge.** Fuel is charged on the
  *raised* base, so it sits after the minimum charge rather than among the
  line items. It is kept apart from the items that made the base, and the
  fuel is looked for in both groups.
- **A document may state more than one identifier.** An invoice number *and*
  a PRO number are the same invoice. The sheet was being split at the second
  reference label, which separated the header naming the carrier and the
  date from the rows carrying the money. A reference label now starts a new
  invoice only once the current one has been closed by its total.

Two smaller fixes came out of the same document:

- **A phrase is not a party.** "Flat fee carrier tariff" contains
  "carrier", so a word list read it as a company name. A company name does
  not run its words together in sentence case: it is written in capitals
  throughout, or with every word capitalised.
- **The document usually says how it writes its dates.** A date whose first
  number is above 12 can only be month-first. When the document does not
  say, the US convention is used and the reviewer is told the date was a
  judgment call.

## Which AI provider answers

The PDF path is the only part of the reader that talks to someone else's
service, and it is the part that fails. A deployment had both an OpenRouter
key and a Gemini key set, and it called OpenRouter only. Every free
OpenRouter model was rate limited (HTTP 429), so the extraction failed with
a message that blamed the model — while a working Gemini key sat unused.

- **A configured provider is a promise to try it.** `ai_extractors()` used
  to return the first configured backend, so one provider's bad day was the
  end of the attempt. It now returns every configured provider and each is
  tried in turn. A failure on one is not a failure of the extraction.
- **Rate limited is not broken.** A 429 gets one short pause and a retry,
  then the next model, then the next provider. The message says "rate
  limited" instead of passing the provider's error blob through.
- **A failure report should name everything it tried.** When every provider
  has failed, the error names all of them. "OpenRouter failed" alone would
  have sent the reader looking at the wrong key.
- **Advice has to match the failure.** The hint under a failed extraction
  used to say "configure OPENROUTER_API_KEY" no matter what had gone wrong,
  which told someone to add a key they had already added. Missing
  configuration, rate limiting, a rejected key, and an unreadable document
  are four different problems with four different answers.
- **The model list is configuration, not code.** `OPENROUTER_MODELS` and
  `GEMINI_MODELS` take a comma-separated list, so a key that has quota for
  one model is not held hostage by another that does not.
- **Which provider answered is worth saying out loud.** The result names
  it, so "the fallback worked" is visible rather than inferred.
- **Try the provider that worked last time first.** The order is a latency
  decision, not a correctness one: every provider is still tried. But a
  reader should not wait through one provider's rate-limit failures on
  every upload once another provider has proved it can answer.
- **A shut-down model is not a slow model.** Google takes a model off
  completely when it is retired: `gemini-2.0-flash` has been shut down since
  June 2026, and `gemini-2.5-flash` is deprecated and callable only by
  projects that used it before. A fallback that names a dead model is a
  fallback that fails, so the default list names models with no announced
  shutdown date, and the list is configuration so it can be corrected
  without a code change.
- **A 403 is often about the model, not the key.** Gemini answers 403 both
  for a key the project may not use and for a model the project has never
  called. Giving up on the whole provider for one model would throw away
  the models after it, so the error body decides: only a complaint about
  the key itself ends the provider.

