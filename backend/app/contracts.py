"""Turn a rate sheet into proposed contract terms.

    propose_terms(pages, carrier) -> dict

`pages` is the rate sheet's text as `(page_number, text)`. The result is a
**proposal**: nothing in it is in force until a human confirms the numbers.

One rule governs this module: **never propose a rule the document does not
state.** A tariff that charges a mileage-based surcharge of $0.0060 per mile
plus a flat fee per carload is proposed as exactly that. It is never rounded
off into "a fuel percentage", because the percentage rule and the per-mile
rule produce different numbers and only one of them is in the document.

The reader is deterministic first: rate sheets are published documents with a
recognisable shape, and reading them locally keeps a carrier's commercial
terms off the network. The AI adapter is consulted only for sheets this reader
does not recognise.

The terms a proposal can carry:

| Term | Meaning |
|---|---|
| `fuel_percent` | a surcharge as a percentage of the linehaul |
| `fuel_percent_bands` | a surcharge published as a table: an index range and the rate for it |
| `fuel_per_mile` | a surcharge per mile travelled |
| `flat_fee` | a flat amount per load |
| `fuel_index` | the price the surcharge tracks |
| `fuel_index_threshold` | the index price at which the surcharge starts |
| `effective_date` | the day the terms start applying |
| `tariff_id` | the publication's number |
| `applies_to` | the carriers the sheet names |
"""
from __future__ import annotations

import re
from datetime import date

from . import documents
from .fields import header_key, parse_amount, parse_date, parse_percent

# Every term key a proposal may carry, and what it means when it is absent.
TERM_KEYS = (
    "fuel_percent",
    "fuel_percent_bands",
    "fuel_per_mile",
    "flat_fee",
    "fuel_index",
    "fuel_index_threshold",
    "effective_date",
    "tariff_id",
    "applies_to",
)

_FUEL_TARIFF = re.compile(r"fuel\s+surcharge\s+tariff\s+(\w+)", re.I)
_EFFECTIVE = re.compile(r"EFFECTIVE:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})")
_ISSUED = re.compile(r"ISSUED:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})")
_THRESHOLD = re.compile(r"equals or exceeds USD\$\s*([\d.]+)\s*per gallon", re.I)
_BAND = re.compile(r"(\d+\.\d{3})\s+(\d+\.\d{3})\s+\$([\d.]+)\s+\$(\d+)")
_SUBSCRIBERS = re.compile(r"^(?P<name>[A-Za-z][^\n]*?)\s+(?:\((?P<mark>[A-Z]{2,4})\)|(?P<scac>[A-Z]{2,4}))\s*$")
_PERCENT_TARIFF = re.compile(
    r"(?:fuel\s*(?:surcharge|adjustment|rate)?|fuel\s+index)[^\n%]{0,70}?(\d+(?:\.\d+)?)\s*(?:%|percent)",
    re.I,
)

# A published surcharge table has one row per index band. Two shapes are
# published in the United States and both are read here:
#
#   "At $2.90 but less than $2.95 | 27.00% | 54.00%"   (XPO CNWY 190-S)
#   "1.000 | 1.009 | 12.00% | 24.00%"                  (AACT 190-AG)
#
# The first names its bounds in words, the second states them as a pair of
# columns. A row is only a band row if it also carries a percentage, because
# a bare pair of numbers is just as likely to be a weight, a distance, or a
# page number.
_BAND_SPELLED = re.compile(
    r"\$?\s*(?P<low>\d{1,3}\.\d{2,3})\s*but\s+less\s+than\s*\$?\s*(?P<high>\d{1,3}\.\d{2,3})",
    re.I,
)
_BAND_COLUMNS = re.compile(
    r"(?<![\d.])(?P<low>\d{1,3}\.\d{3})(?![\d%])[ \t|,;]{1,8}"
    r"(?P<high>\d{1,3}\.\d{3})(?![\d%.])"
)
_RATE_IN_ROW = re.compile(r"(\d{1,3}(?:\.\d{1,2})?)\s*(?:%|\s*percent\b)", re.I)

# The index a table tracks, read from the words around the column headings.
_INDEX_NAMES = (
    (re.compile(r"d\.?o\.?e\.?[^|\n]{0,30}diesel", re.I), "D.O.E. average diesel price"),
    (re.compile(r"d\.?o\.?e\.?\s*(?:u\.?s\.?\s*)?(?:on-?highway\s*)?(?:national\s*)?average[^|\n]{0,40}diesel", re.I), "D.O.E. average diesel price"),
    (re.compile(r"department of energy[^|\n]{0,60}average price[^|\n]{0,40}gallon", re.I), "U.S. DOE average price per gallon"),
    (re.compile(r"(?:eia|energy information administration)[^|\n]{0,60}average price[^|\n]{0,40}gallon", re.I), "EIA average price per gallon"),
    (re.compile(r"average price per gallon", re.I), "average price per gallon"),
)
_TARIFF_NUMBER = re.compile(r"\btariff\s+(?:no\.?\s*)?([A-Z]{2,5}[-\s]?\d+[-\w.]*)", re.I)
_EFFECTIVE_ANY = re.compile(r"effective\s+(?:on\s+)?([A-Za-z]+\s+\d{1,2},?\s+\d{4})", re.I)
_ISSUED_ANY = re.compile(r"issued\s+(?:on\s+)?([A-Za-z]+\s+\d{1,2},?\s+\d{4})", re.I)


def propose_terms(pages: list[tuple[int, str]], carrier: str = "") -> dict:
    """Propose contract terms from a rate sheet's text.

    Always returns a proposal shape, even when nothing could be read: an
    empty proposal says so, rather than leaving the reviewer with a blank
    form and no explanation.
    """
    terms = _tariff_terms(pages, carrier)
    if terms:
        return terms

    terms = _band_terms(pages)
    if terms:
        return terms

    terms = _percentage_terms(pages)
    if terms:
        return terms

    terms = _ai_terms(pages, carrier)
    if terms:
        return terms

    return {
        **{key: None for key in TERM_KEYS},
        "review_required": True,
        "method": "none",
        "summary": _no_terms_summary(pages),
    }


def _no_terms_summary(pages: list[tuple[int, str]]) -> str:
    """Explain an empty proposal, and say what the document turned out to be.

    "No fuel surcharge terms could be read" is true of every document this
    reader does not recognise, and on its own it tells the reviewer nothing
    about the file they uploaded. Naming the kind of document does.
    """
    kind = documents.classify(pages)
    summary = "No fuel surcharge terms could be read from this document."
    if kind.kind != "unknown":
        summary += f" It looks like {kind.label}."
    summary += (
        " Enter the approved rate by hand, or upload a rate sheet this reader recognises."
    )
    return summary


# --------------------------------------------------------------------------
# The deterministic tariff reader
# --------------------------------------------------------------------------


def _tariff_terms(pages: list[tuple[int, str]], carrier: str) -> dict | None:
    """Read a published fuel surcharge tariff.

    The shape it recognises: a tariff number, an effective date, an index
    price with a threshold, a matrix of index bands, and the carriers the
    tariff is issued for.
    """
    text = "\n".join(page_text for _number, page_text in pages)
    tariff = _FUEL_TARIFF.search(text)
    if not tariff:
        return None

    tariff_id = tariff.group(1).strip()
    effective = _date_text(_EFFECTIVE.search(text))
    issued = _date_text(_ISSUED.search(text))

    threshold_match = _THRESHOLD.search(text)
    threshold = parse_amount(threshold_match.group(1)) if threshold_match else None
    index_name = "HDF Average Price" if "HDF Average Price" in text else None

    band = None
    band_page = None
    for number, page_text in pages:
        for match in _BAND.finditer(page_text):
            low = float(match.group(1))
            per_mile = parse_amount(match.group(3))
            flat_fee = parse_amount(match.group(4))
            if per_mile is None:
                continue
            if threshold is not None and abs(low - threshold) < 0.0005:
                band = (per_mile, flat_fee or 0.0)
                band_page = number
                break
            if band is None and per_mile > 0:
                band = (per_mile, flat_fee or 0.0)
                band_page = number
        if band and threshold is not None and band_page == number:
            break

    if band is None:
        return None  # a tariff with no readable rate is not a usable proposal

    per_mile, flat_fee = band
    subscribers = _subscribing_carriers(text)
    applies_to = [entry["code"] for entry in subscribers]
    terms = {
        "fuel_percent": None,
        "fuel_per_mile": per_mile,
        "flat_fee": flat_fee,
        "fuel_index": index_name,
        "fuel_index_threshold": threshold,
        "effective_date": effective,
        "issued_date": issued,
        "tariff_id": tariff_id,
        "applies_to": applies_to,
        "applies_to_names": [entry["name"] for entry in subscribers],
        "proposal_page": band_page,
        "review_required": True,
        "method": "tariff",
    }
    terms["summary"] = _tariff_summary(terms, carrier, subscribers)
    return terms


def _tariff_summary(terms: dict, carrier: str, subscribers: list[dict]) -> str:
    parts = [f"Fuel surcharge tariff {terms['tariff_id']}"]
    if terms.get("effective_date"):
        parts.append(f"effective {terms['effective_date']}")
    rate = terms.get("fuel_per_mile")
    if rate is not None:
        parts.append(f"USD${rate:.4f} per mile")
    if terms.get("flat_fee"):
        parts.append(f"plus a USD${terms['flat_fee']:.0f} flat fee per carload")
    if terms.get("fuel_index"):
        parts.append(f"from an {terms['fuel_index']} of USD${terms['fuel_index_threshold']:.2f} per gallon")
    summary = ", ".join(parts) + "."

    if subscribers:
        codes = [entry["code"] for entry in subscribers]
        summary += f" The tariff is issued for {len(codes)} named carriers ({', '.join(codes[:4])}"
        summary += " and others)." if len(codes) > 4 else ")."
        if carrier and not _carrier_is_listed(carrier, subscribers):
            summary += f" '{carrier}' is not among them; check the tariff applies to this carrier."
    summary += (
        " The rate depends on the index price on the shipment date, so confirm the band "
        "before approving it."
    )
    return summary


def _subscribing_carriers(text: str) -> list[dict]:
    """The carriers a tariff is issued for, read from its subscriber list.

    The list is a column of "name ... SCAC". The column heading ("RAILROAD
    SCAC") looks like a row, and the paragraph after the list wraps onto a
    line ending in an uppercase word ("... October's HDF"), so both are
    filtered out rather than mistaken for carriers.
    """
    marker = text.upper().find("SUBSCRIBING CARRIERS")
    if marker < 0:
        return []
    section = text[marker : marker + 3000]
    carriers: list[dict] = []
    for line in section.splitlines():
        line = line.strip()
        if not line or line.upper().startswith("SUBSCRIBING CARRIERS"):
            continue
        match = _SUBSCRIBERS.match(line)
        code = name = None
        if match:
            code = match.group("scac") or match.group("mark")
            name = match.group("name").strip(" -,")
        if code and name and not name.isupper() and not _looks_like_sentence(name):
            carriers.append({"name": name, "code": code})
            continue
        if len(line) > 80 or _looks_like_sentence(line):
            break  # the list has ended and the prose has started
    return carriers


def _looks_like_sentence(text: str) -> bool:
    """Is this text a sentence rather than a name?

    "St. Lawrence & Atlantic Railroad" is a name; "based. (e.g., the Mileage-Base
    Fuel Surcharge ... HDF" is a wrapped sentence that ends in something that
    looks like a SCAC. The difference is the full stop: in a name it closes an
    abbreviation ("St.", "Inc."), in a sentence it ends a word.
    """
    for match in re.finditer(r"(\S+)\.\s", text):
        word = match.group(1)
        if re.fullmatch(r"[A-Z][a-z]{0,4}", word):
            continue  # an abbreviation, not the end of the sentence
        return True
    return False


def _carrier_is_listed(carrier: str, applies_to: list[dict]) -> bool:
    key = header_key(carrier)
    if not key:
        return True
    for entry in applies_to:
        if header_key(entry["code"]) == key or header_key(entry["name"]) == key:
            return True
    return False


def _date_text(match) -> str | None:
    if not match:
        return None
    parsed, _ambiguous = parse_date(match.group(1))
    return parsed


# --------------------------------------------------------------------------
# The published surcharge table
# --------------------------------------------------------------------------

# A table is only believed once it has enough consecutive rows to be a table
# rather than a coincidence. Every US carrier's fuel table runs to dozens of
# rows; five is well below the smallest published table and well above the
# number of chance matches in a rules tariff.
_MIN_BAND_ROWS = 5


def _band_terms(pages: list[tuple[int, str]]) -> dict | None:
    """Read a surcharge published as a table of index bands.

    The published US shape is a table, not a single rate: the carrier names a
    price index, and each row gives the surcharge for the range the index
    falls in. That cannot honestly be reduced to one percentage, because the
    percentage depends on the index price on the day the shipment moved.

    So the proposal carries the table itself, and says which index it is
    keyed to. The reviewer approves the table; the audit then asks whether the
    rate billed is one the tariff publishes.
    """
    for number, page_text in pages:
        rows = _band_rows(page_text)
        if len(rows) < _MIN_BAND_ROWS:
            continue

        bands = [{"low": low, "high": high, "rates": rates} for low, high, rates in rows]
        index_name = _index_name(page_text)
        tariff_id = _tariff_number(page_text)
        effective = _date_text(_EFFECTIVE_ANY.search(page_text))
        issued = _date_text(_ISSUED_ANY.search(page_text))

        published = sorted({rate for _low, _high, rates in rows for rate in rates})
        terms = {
            "fuel_percent": None,
            "fuel_percent_bands": bands,
            "fuel_per_mile": None,
            "flat_fee": None,
            "fuel_index": index_name,
            "fuel_index_threshold": bands[0]["low"],
            "effective_date": effective,
            "issued_date": issued,
            "tariff_id": tariff_id,
            "applies_to": [],
            "applies_to_names": [],
            "proposal_page": number,
            "review_required": True,
            "method": "tariff-bands",
        }
        terms["summary"] = _bands_summary(terms, published)
        return terms
    return None


def _band_rows(page_text: str) -> list[tuple[float, float, list[float]]]:
    """The band rows in a page of text, in the order they are printed.

    Two printed shapes are read: a spelled-out range ("At $2.90 but less than
    $2.95") and a pair of index columns ("1.000  1.009"). Either way the row
    must also carry a percentage, and the range must be a plausible price.
    """
    rows: list[tuple[float, float, list[float]]] = []
    for line in page_text.splitlines():
        spelled = _BAND_SPELLED.search(line)
        columns = _BAND_COLUMNS.search(line)
        match = spelled or columns
        if not match:
            continue

        try:
            low = float(match.group("low"))
            high = float(match.group("high"))
        except ValueError:
            continue
        if not (0.50 <= low < high <= 20.0):
            continue

        # The rates are everything after the range. A spelled row may carry
        # words ("At $2.90 but less than $2.95 | 27.00% | 54.00%"), so the
        # tail is taken from the end of the range rather than from the line.
        tail = line[match.end() :]
        rates = [float(value) for value in _RATE_IN_ROW.findall(tail)]
        rates = [rate for rate in rates if 0 < rate <= 100]
        if not rates:
            continue

        rows.append((low, high, rates))
    return rows


def _index_name(page_text: str) -> str | None:
    """The price index a surcharge table is keyed to."""
    for pattern, name in _INDEX_NAMES:
        if pattern.search(page_text):
            return name
    return None


def _tariff_number(page_text: str) -> str | None:
    match = _TARIFF_NUMBER.search(page_text)
    return match.group(1).strip() if match else None


def _bands_summary(terms: dict, published: list[float]) -> str:
    bands = terms.get("fuel_percent_bands") or []
    index = terms.get("fuel_index") or "the index price"
    parts = [
        f"Fuel surcharge published as a table of {len(bands)} index bands, read from page "
        f"{terms.get('proposal_page')}"
    ]
    if terms.get("tariff_id"):
        parts.append(f"in tariff {terms['tariff_id']}")
    if terms.get("effective_date"):
        parts.append(f"effective {terms['effective_date']}")
    summary = ", ".join(parts) + "."
    summary += (
        f" The rate is keyed to {index} and runs from {published[0]:g}% to {published[-1]:g}% "
        f"across {len(published)} published rates."
    )
    summary += (
        " Which band applies depends on the index price on the shipment date, so confirm the "
        "band before approving it."
    )
    return summary


# --------------------------------------------------------------------------
# Other rate sheets
# --------------------------------------------------------------------------


def _percentage_terms(pages: list[tuple[int, str]]) -> dict | None:
    """A rate sheet that states a fuel surcharge as a percentage."""
    for number, text in pages:
        match = _PERCENT_TARIFF.search(text)
        if not match:
            continue
        percent = parse_percent(match.group(1))
        if percent is None:
            continue
        return {
            "fuel_percent": percent,
            "fuel_per_mile": None,
            "flat_fee": None,
            "proposal_page": number,
            "review_required": True,
            "method": "rule",
            "summary": (
                f"Fuel surcharge of {percent:g}% of the linehaul, read from page {number}. "
                "Confirm the rate and its effective date before approving it."
            ),
        }
    return None


def _ai_terms(pages: list[tuple[int, str]], carrier: str) -> dict | None:
    """Ask the AI adapter about a rate sheet this reader does not recognise."""
    from . import llm

    proposed = llm.extract_contract_terms(pages, carrier)
    if not proposed:
        return None

    terms: dict = {key: None for key in TERM_KEYS}
    for key in TERM_KEYS:
        if key in proposed and proposed[key] is not None:
            terms[key] = proposed[key]
    for key in ("fuel_percent", "fuel_per_mile", "flat_fee", "fuel_index_threshold"):
        if terms.get(key) is not None:
            terms[key] = parse_amount(terms[key])
    if not any(terms.get(key) is not None for key in ("fuel_percent", "fuel_per_mile", "flat_fee")):
        return None

    terms["review_required"] = True
    terms["method"] = "ai"
    terms.setdefault("summary", "Proposed by the AI adapter; verify every number against the source page.")
    return terms


def today() -> str:
    return date.today().isoformat()
