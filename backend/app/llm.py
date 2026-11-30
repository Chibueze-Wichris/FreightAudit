"""Optional AI adapter for document extraction.

`llm` is an **adapter** behind the ingestion module's seam, not a dependency of
the audit logic. Two things follow from that:

* The ingestion module imports only `ai_extractor()` and the response types
  below. Provider selection, retries, model discovery, and prompt text live
  here, where they can change without touching parsing.
* Every call is optional. When no provider is configured (or the call fails)
  the adapter returns `None` and the caller falls back to deterministic
  parsing. AI output is never trusted directly: `ingest.py` re-derives every
  number through `numbers.parse_amount` and drops rows it cannot verify.

Known extraction failure modes this adapter is written around:

* OpenRouter `:free` models answer in prose or fenced code blocks rather than
  raw JSON, so extraction is tolerant of whatever shape the reply takes.
* Free models are rate limited (HTTP 429) and the free model list churns, so
  model discovery is cached and failures move on to the next candidate.
* **Every configured provider is tried.** A deployment with both an
  OpenRouter key and a Gemini key used to call OpenRouter only, so a
  rate-limited free model on one provider stranded a perfectly good key on
  another. The providers are now tried in turn.
* `LAST_ERROR` is set per attempt so the API can explain *why* AI was skipped
  rather than reporting a generic failure.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

LAST_ERROR: str | None = None
LAST_PROVIDER: str | None = None

_FREE_MODELS_CACHE: tuple[float, list[str]] | None = None
_TIMEOUT = float(os.getenv("AI_TIMEOUT_SECONDS", "20"))
# A rate-limited provider is usually busy for a moment rather than broken, so
# one short pause is taken before moving on. Kept short: this runs inside a
# request the reviewer is waiting on.
_RATE_LIMIT_PAUSE = float(os.getenv("AI_RATE_LIMIT_PAUSE_SECONDS", "2"))
# The provider that answered last time. Tried first next time, so a reader
# does not wait through a rate-limited provider's failures on every upload.
_LAST_GOOD_PROVIDER: str | None = None

INVOICE_FIELDS = (
    "reference",
    "carrier",
    "invoice_date",
    "linehaul",
    "fuel_amount",
    "billed_total",
    "fuel_percent",
    "lane",
    "source_page",
)


def ai_extractors() -> list:
    """Every configured extraction backend, in the order they should be tried.

    Checked in order: OpenRouter, then Gemini. Read per call rather than at
    import time so tests (and deployments) can switch providers via env vars
    without restarting the process.

    Both providers are returned, not just the first: a rate-limited free
    model on one provider must not stop a working key on another from being
    used.
    """
    global LAST_ERROR, LAST_PROVIDER
    LAST_ERROR = None
    LAST_PROVIDER = None
    if _ai_disabled():
        LAST_ERROR = "AI extraction is disabled by DISABLE_AI; deterministic parsing only."
        return []
    backends = []
    if os.getenv("OPENROUTER_API_KEY"):
        backends.append(("openrouter", _openrouter))
    if os.getenv("GEMINI_API_KEY"):
        backends.append(("gemini", _gemini))
    if not backends:
        LAST_ERROR = (
            "No AI provider configured (OPENROUTER_API_KEY / GEMINI_API_KEY unset); "
            "deterministic parsing only."
        )
        return []
    # The provider that answered last time goes first. Order only changes how
    # long a failure takes to notice, never whether a provider is tried.
    if _LAST_GOOD_PROVIDER:
        backends.sort(key=lambda pair: pair[0] != _LAST_GOOD_PROVIDER)
    return [backend for _, backend in backends]


def ai_extractor():
    """The first configured extraction backend, or None.

    Kept for callers that want a single provider. `ai_extractors()` is what
    the extraction path uses, so that a failure on one provider falls through
    to the next.
    """
    backends = ai_extractors()
    return backends[0] if backends else None


def _ai_disabled() -> bool:
    """A kill switch for deployments that must not send document text anywhere."""
    return os.getenv("DISABLE_AI", "").strip().lower() in {"1", "true", "yes", "on"}


# --------------------------------------------------------------------------
# Response parsing
# --------------------------------------------------------------------------

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.I)


def parse_json_payload(text: str) -> dict | list | None:
    """Best-effort JSON from a model reply.

    Handles fenced blocks, leading prose ("Here is the JSON:"), trailing
    commentary, and the common failure of returning a single object where an
    array was asked for. Returns None rather than raising: callers treat that
    as "no AI rows" and fall back.
    """
    if not text:
        return None
    cleaned = _FENCE.sub("", text.strip())
    for candidate in (cleaned, *_embedded_candidates(cleaned)):
        try:
            return json.loads(candidate)
        except (ValueError, TypeError):
            continue
    return None


def _embedded_candidates(text: str):
    """Yield progressively narrower slices of `text` that might be the JSON."""
    for opener, closer in (("[", "]"), ("{", "}")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            yield text[start : end + 1]


def unwrap_rows(payload: dict | list | None) -> list[dict] | None:
    """Normalise a model payload to a list of invoice objects.

    Returns None when the payload has no recognisable shape -- the read
    failed. Returns an *empty* list when the payload is a well-formed
    answer that holds no invoices. The two mean different things to a
    reader: a document that contains no invoice is not a document that
    could not be read, and collapsing them makes the reader think the
    tool is broken.
    """
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("invoices", "rows", "data", "results", "line_items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [r for r in value if isinstance(r, dict)]
        if any(k in payload for k in ("reference", "billed_total", "total", "carrier")):
            return [payload]
    return None


def unwrap_mapping(payload: dict | list | None) -> dict[str, str] | None:
    """Normalise a model payload to a header -> field mapping."""
    if isinstance(payload, dict):
        for key in ("mapping", "columns", "map"):
            inner = payload.get(key)
            if isinstance(inner, dict):
                payload = inner
                break
        return {str(k): str(v) for k, v in payload.items() if isinstance(v, str)}
    return None


# --------------------------------------------------------------------------
# OpenRouter
# --------------------------------------------------------------------------


def _get_free_openrouter_models() -> list[str]:
    """The free models to try, best first.

    Free models are rate limited individually and the list churns, so several
    candidates are tried in turn. `openrouter/free` goes first: it is the
    router that picks whichever free model has capacity, and the named free
    models are exactly the ones that are busy. The named models are still
    tried after it, because the router can be busy too.
    """
    global _FREE_MODELS_CACHE
    now = time.time()
    if _FREE_MODELS_CACHE and now - _FREE_MODELS_CACHE[0] < 600:
        return _FREE_MODELS_CACHE[1]
    try:
        req = urllib.request.Request("https://openrouter.ai/api/v1/models", method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        free_ids = [m["id"] for m in data.get("data", []) if str(m.get("id", "")).endswith(":free")]
        preferred = [m for m in free_ids if "qwen" in m.lower() or "llama" in m.lower()]
        others = [m for m in free_ids if m not in preferred]
        models = ["openrouter/free"] + preferred[:4] + others[:4]
        _FREE_MODELS_CACHE = (now, models)
        return models
    except Exception:
        return ["openrouter/free"]


def _openrouter_models() -> list[str]:
    """The models to try on OpenRouter, from the environment first."""
    explicit = os.getenv("OPENROUTER_MODELS", "").strip()
    if explicit:
        return [model.strip() for model in explicit.split(",") if model.strip()]
    single = os.getenv("OPENROUTER_MODEL", "").strip()
    if single:
        return [single]
    return _get_free_openrouter_models()


def _openrouter(prompt: str) -> dict | list | None:
    global LAST_ERROR, LAST_PROVIDER, _LAST_GOOD_PROVIDER
    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        return None
    models = _openrouter_models()
    url = "https://openrouter.ai/api/v1/chat/completions"
    rate_limited = 0
    for model in models:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You reply with a single JSON value and nothing else."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "HTTP-Referer": os.getenv("PUBLIC_APP_URL", "http://localhost:3000"),
                "X-Title": "FreightAudit AI",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["choices"][0]["message"]["content"]
            parsed = parse_json_payload(text)
            if parsed is not None:
                LAST_PROVIDER = f"openrouter:{model}"
                _LAST_GOOD_PROVIDER = "openrouter"
                return parsed
            LAST_ERROR = f"OpenRouter ({model}) returned non-JSON output"
        except urllib.error.HTTPError as e:
            body = _read_body(e)
            if e.code == 429:
                # The model is busy, not broken. A short wait can clear it,
                # and the next model is tried either way.
                rate_limited += 1
                LAST_ERROR = f"OpenRouter ({model}) HTTP 429: rate limited"
                if rate_limited == 1:
                    time.sleep(_RATE_LIMIT_PAUSE)
                continue
            LAST_ERROR = f"OpenRouter ({model}) HTTP {e.code}: {body}"
            if e.code in (401, 402):
                break  # credential or credit problem: no other model will help
            if e.code == 403:
                # 403 is usually about this model (not available on the
                # account) rather than the key, so the next one is tried.
                continue
        except Exception as e:
            LAST_ERROR = f"OpenRouter ({model}) error: {e}"
    if rate_limited and rate_limited == len(models):
        LAST_ERROR = (
            f"all {len(models)} OpenRouter models were rate limited (HTTP 429). "
            "Set OPENROUTER_MODEL to a model your key has quota for, or add a "
            "provider key of your own."
        )
    return None


# --------------------------------------------------------------------------
# Gemini
# --------------------------------------------------------------------------

DEFAULT_GEMINI_MODELS = (
    # Google shuts models down rather than leaving them to fail: a model
    # that is gone answers 404 and takes the endpoint with it. These are the
    # models with no announced shutdown date, most current first.
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    # 2.5-flash-lite is not deprecated. 2.5-flash is, and only projects that
    # used it before may still call it, so it is a last resort.
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
)


def _gemini(prompt: str) -> dict | list | None:
    global LAST_ERROR, LAST_PROVIDER, _LAST_GOOD_PROVIDER
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None
    env_model = os.getenv("GEMINI_MODEL")
    explicit = os.getenv("GEMINI_MODELS", "").strip()
    if explicit:
        models = [model.strip() for model in explicit.split(",") if model.strip()]
    elif env_model:
        models = [env_model]
    else:
        models = list(DEFAULT_GEMINI_MODELS)
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    data_bytes = json.dumps(body).encode("utf-8")
    version = os.getenv("GEMINI_API_VERSION", "v1beta").strip() or "v1beta"
    for model in models:
        url = (
            f"https://generativelanguage.googleapis.com/{version}"
            f"/models/{model}:generateContent?key={api_key}"
        )
        for attempt in range(2):
            req = urllib.request.Request(
                url, data=data_bytes, headers={"Content-Type": "application/json"}, method="POST"
            )
            try:
                with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = parse_json_payload(text)
                if parsed is not None:
                    LAST_PROVIDER = f"gemini:{model}"
                    _LAST_GOOD_PROVIDER = "gemini"
                    return parsed
                LAST_ERROR = f"Gemini ({model}) returned non-JSON output"
                break
            except urllib.error.HTTPError as e:
                body = _read_body(e)
                if e.code == 429:
                    LAST_ERROR = f"Gemini ({model}) HTTP 429: rate limited"
                else:
                    LAST_ERROR = f"Gemini ({model}) HTTP {e.code}: {body}"
                if e.code in (429, 503) and attempt == 0:
                    time.sleep(_RATE_LIMIT_PAUSE)
                    continue
                if e.code in (400, 401, 403) and _is_key_problem(body):
                    # The key itself was refused. Another model will not help.
                    return None
                # Otherwise it is this model: a shut-down model answers 404,
                # and a model the project has not used answers 403. Both are
                # worth trying the next model for.
                break
            except Exception as e:
                LAST_ERROR = f"Gemini ({model}) error: {e}"
                break
    return None


def _read_body(error: urllib.error.HTTPError) -> str:
    try:
        return error.read().decode("utf-8", errors="replace")[:300]
    except Exception:
        return "<no body>"


def _is_key_problem(body: str) -> bool:
    """Does this error say the credential was refused, rather than the model?

    Gemini answers 403 both for a key the project may not use and for a model
    the project has never called. Only the first is worth giving up on; the
    second is worth trying the next model for.
    """
    lowered = (body or "").lower()
    return "api key" in lowered or "api_key" in lowered


def failure_hints(error: str | None = None) -> list[str]:
    """What the reader can do about an AI extraction failure.

    The advice depends on why it failed. Telling someone to add a key they
    have already added is worse than saying nothing.
    """
    message = (error if error is not None else LAST_ERROR) or ""
    lowered = message.lower()

    if "no ai provider configured" in lowered:
        return [
            "Configure OPENROUTER_API_KEY or GEMINI_API_KEY to extract invoice fields from PDFs.",
            "Or export the same invoices as CSV/XLSX and upload that instead.",
        ]
    if "rate limit" in lowered or "429" in lowered:
        hints = []
        if os.getenv("OPENROUTER_API_KEY"):
            hints.append(
                "The AI providers were rate limited. Set OPENROUTER_MODEL (or GEMINI_MODEL) to a "
                "model your key has quota for, or retry in a few minutes."
            )
        else:
            hints.append(
                "The AI provider was rate limited. Retry in a few minutes, or set "
                "OPENROUTER_MODEL / GEMINI_MODEL to a model with quota."
            )
        hints.append("Or export the same invoices as CSV/XLSX and upload that instead.")
        return hints
    if "401" in lowered or "402" in lowered or "403" in lowered:
        return [
            "The AI provider rejected the key or the account has no credit. Check "
            "OPENROUTER_API_KEY or GEMINI_API_KEY.",
            "Or export the same invoices as CSV/XLSX and upload that instead.",
        ]
    return [
        "The AI provider could not read this document. Try a text-based PDF, or export the "
        "same invoices as CSV/XLSX and upload that instead.",
    ]


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------


def extract_contract_terms(pages: list[tuple[int, str]], carrier: str) -> dict | None:
    snippet = "\n\n".join(f"--- PAGE {p} ---\n{txt[:4000]}" for p, txt in pages[:5])
    prompt = f"""You are a freight contract and fuel-surcharge tariff parser.
Extract fuel surcharge terms for carrier "{carrier}" from the following document text.
Return a JSON object with these keys:
- "fuel_percent": number or null (e.g. 18.5 for 18.5%, if percentage-based)
- "fuel_per_mile": number or null (USD per mile, if mileage-based)
- "flat_fee": number or null (USD flat fee per load/carload, if applicable)
- "base_diesel_price": number or null (USD per gallon base diesel price, if stated)
- "proposal_page": integer or null (1-based page number where the main fuel rate appears)
- "summary": short string describing the extracted fuel surcharge rule

Quote the figure exactly as written; do not compute or infer a rate that is not stated.

Document:
{snippet[:15000]}
"""
    res = _call(prompt)
    return res if isinstance(res, dict) else None


def map_invoice_columns(headers: list[str], sample_rows: list[dict]) -> dict[str, str] | None:
    prompt = f"""You are a freight invoice spreadsheet column mapper.
Map the spreadsheet headers to our canonical fields:
- "reference": invoice number, PRO number, BOL, or bill number
- "carrier": carrier name, vendor, or SCAC
- "invoice_date": invoice date or ship date
- "billed_total": total billed amount
- "linehaul": base freight / linehaul amount (optional)
- "fuel_amount": fuel surcharge dollar amount (optional)
- "fuel_percent": fuel surcharge percentage (optional)
- "lane": origin-destination lane (optional)

Return a JSON object mapping ONLY the matching original header strings to one of the canonical field names above.
Omit headers you cannot map with confidence; never invent a header.

Headers: {json.dumps(headers)}
Sample rows: {json.dumps(sample_rows[:3], default=str)}
"""
    return unwrap_mapping(_call(prompt))


def extract_invoice_pdf(pages: list[tuple[int, str]]) -> list[dict] | None:
    snippet = "\n\n".join(f"--- PAGE {p} ---\n{txt[:5000]}" for p, txt in pages[:5])
    prompt = f"""You are a freight invoice extractor.
Extract every freight invoice from the following PDF text. One invoice usually has one
invoice number, one carrier, one date, and one total; do not emit one row per charge line.
Return a JSON array of objects, each with:
- "reference": string (invoice number / voucher number / PRO / BOL)
- "carrier": string (carrier or vendor name)
- "invoice_date": string (YYYY-MM-DD format)
- "billed_total": number (total amount billed)
- "linehaul": number (base freight charge, or null if not listed)
- "fuel_amount": number (fuel surcharge amount, or null if not listed)
- "fuel_percent": number (fuel surcharge %, or null if not listed)
- "fuel_stated": boolean (true only if the document prints a fuel surcharge figure, even $0.00; false if the document does not mention fuel)
- "lane": string (origin-destination, or "")
- "source_page": integer (1-based page number)

On an SF 1034 government voucher the total is the GRAND TOTAL, the reference is the
voucher number, the carrier is the payee's name, and the charge lines are
quantity x unit price = amount.

Copy figures exactly as printed. Do not add charges that are not in the text.
A fuel surcharge the document does not print is null, not 0: a 0 would claim
"no fuel was billed" when the document says nothing about fuel at all.
If the document contains no invoice at all -- a tariff, a rate sheet, a price
list, a blank form, or a bill of lading -- return []. An empty array is the
answer to "there is no invoice here"; it is not an error, and it must not be
returned as one.

Document:
{snippet[:15000]}
"""
    return unwrap_rows(_call(prompt))


def extract_invoice_spreadsheet(raw_text: str) -> list[dict] | None:
    prompt = f"""You are a freight invoice extractor.
The text below is a spreadsheet, possibly a *visual invoice template* with a title block,
metadata fields, blank rows, a line-item table, and a totals block rather than one flat table.

Rules:
- Emit ONE object per invoice. If the sheet is a single invoice, return an array with one object.
- Take "billed_total" from the grand total / total / balance due for the whole invoice.
- Take "linehaul" from the base freight charge and "fuel_amount" from the fuel surcharge, if itemised.
- "reference", "carrier", and "invoice_date" come from the header/metadata block, not from line items.
- Copy figures exactly as printed. Do not invent values, and do not compute totals that are absent.
- If the text contains no invoice at all, return [].

Each object must have these keys:
- "reference": string (invoice number / PRO / BOL)
- "carrier": string (carrier, logistics company, or vendor name)
- "invoice_date": string (YYYY-MM-DD format)
- "billed_total": number (grand total / total amount billed)
- "linehaul": number (base freight charge, or null if not listed)
- "fuel_amount": number (fuel surcharge amount, or null if not listed)
- "fuel_percent": number (fuel surcharge %, or null if not listed)
- "fuel_stated": boolean (true only if the sheet prints a fuel surcharge figure, even $0.00; false if the sheet does not mention fuel)
- "lane": string (origin-destination, or "")

Spreadsheet text:
{raw_text[:15000]}
"""
    return unwrap_rows(_call(prompt))


def _call(prompt: str) -> dict | list | None:
    """Run the prompt against every configured provider until one answers.

    A provider that fails does not end the attempt: the next one is tried.
    Only when every configured provider has failed is the failure reported,
    and then the report names all of them, so the reader is told what was
    tried rather than only the last failure.
    """
    global LAST_ERROR
    failures: list[str] = []
    for extractor in ai_extractors():
        payload = extractor(prompt)
        if payload is not None:
            LAST_ERROR = None
            return payload
        if LAST_ERROR:
            failures.append(LAST_ERROR)
    if failures:
        LAST_ERROR = " | ".join(failures)
    return None
