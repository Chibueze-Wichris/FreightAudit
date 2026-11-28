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

from .fields import header_key, parse_amount, parse_date, parse_percent

# Every term key a proposal may carry, and what it means when it is absent.
TERM_KEYS = (
    "fuel_percent",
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


def propose_terms(pages: list[tuple[int, str]], carrier: str = "") -> dict:
    """Propose contract terms from a rate sheet's text.

    Always returns a proposal shape, even when nothing could be read: an
    empty proposal says so, rather than leaving the reviewer with a blank
    form and no explanation.
    """
    terms = _tariff_terms(pages, carrier)
    if terms:
        return terms

    terms = _percentage_terms(pages)
    if terms:
        return terms

    terms = _ai_terms(pages, carrier)
    if terms:
        return terms

    return {
        "review_required": True,
        "method": "none",
        "summary": (
            "No fuel surcharge terms could be read from this document. "
            "Enter the approved rate by hand, or upload a rate sheet this reader recognises."
        ),
    }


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
