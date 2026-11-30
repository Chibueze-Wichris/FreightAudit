"""Find the party that is billing this document.

A freight invoice names two parties: the carrier being billed, and the
customer who receives the invoice. Templates label them inconsistently --
"Carrier", "Company Name", "Shipper", "Bill From" -- and some label neither.
When neither is labelled, the document usually still says who is being paid:
the payment details name a recipient, and the issuer's own contact block
repeats the name.

This module answers one question -- *who is billing?* -- and returns its answer
together with the evidence behind it, so the caller can show the reviewer
where the name came from.

It never guesses. When the evidence is absent or contradictory it returns
`None`, because **a wrong carrier is worse than a missing one**: a wrong
carrier matches the wrong contract, suppresses the right one, and produces
duplicate matches against a party that never billed anyone.

The interface is one function and one record:

    issuer = find_issuer(rows, grid)
    if issuer:
        issuer.name     # "Swift Logistics"
        issuer.source   # "CSV!G12" -- the cell it was read from
        issuer.basis    # "named as the payment recipient"
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .fields import cell_text, header_key

# Words that mark a name as an organisation rather than a person.
_ORGANISATION_WORDS = (
    "logistics", "freight", "transport", "transportation", "trucking", "carriers", "carrier",
    "shipping", "lines", "haulage", "express", "services", "enterprises", "supply",
    "solutions", "systems", "inc", "llc", "ltd", "limited", "corp", "corporation", "co",
    "company", "group", "partners", "brokers", "holding", "holdings", "rail", "railroad",
    "railway", "distribution", "delivery", "forwarder",
)

# Words that make a heading a heading. "FREIGHT INVOICE" contains a company
# word, but it is a title, not a company.
_TITLE_WORDS = {
    "invoice", "template", "receipt", "statement", "bill", "order", "quote", "estimate",
    "remittance", "advice", "note", "notes", "report", "summary", "detail", "details",
}

# Labels that name the party being paid. On a freight invoice the payee is
# the carrier.
_PAYEE_LABELS = {
    "recipient_name", "pay_to", "payee", "remit_to", "payment_to", "paid_to",
    "remit_to_party", "payment_recipient",
}

# Labels that name the party being billed. Never the carrier.
_CUSTOMER_LABELS = {
    "bill_to", "billed_to", "ship_to", "consignee", "sold_to", "customer", "customer_name",
    "client", "client_name", "buyer", "sold_to_party", "notify_party", "deliver_to",
}

_ADDRESS_WORDS = (
    "street", "st", "road", "rd", "avenue", "ave", "lane", "ln", "drive", "dr", "boulevard",
    "blvd", "suite", "ste", "floor", "court", "ct", "place", "pl", "way", "parade", "terrace",
)

_DOMAIN = re.compile(r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+", re.I)
_PERSON_NAME = re.compile(r"^[A-Z][a-z]+(?: [A-Z][a-z'-]+){1,2}$")


@dataclass(frozen=True)
class Issuer:
    """The party billing the document, and why we believe it."""

    name: str
    source: str
    basis: str


def find_issuer(rows: list[tuple[int, list[str]]], cell_ref) -> Issuer | None:
    """Return the party that is billing, or None when it cannot be told.

    `rows` is the document's rows as `(index, cells)`; `cell_ref` renders a
    cell reference for the evidence.
    """
    payees, customers = _named_parties(rows)
    candidates = _party_candidates(rows)
    if not candidates:
        return None

    scored = []
    for candidate in candidates:
        score, basis = _score(candidate, rows, payees, customers)
        scored.append((score, basis, candidate))

    scored.sort(key=lambda entry: (-entry[0], entry[2]["column"]))
    best_score, best_basis, best = scored[0]
    if best_score < 2:
        return None  # no real evidence
    if len(scored) > 1 and scored[1][0] == best_score:
        return None  # two parties look equally likely: refuse to choose

    return Issuer(
        name=best["name"],
        source=cell_ref(best["row"], best["column"]),
        basis=best_basis,
    )


# --------------------------------------------------------------------------
# Reading the document
# --------------------------------------------------------------------------


def _named_parties(rows: list[tuple[int, list[str]]]) -> tuple[list[str], list[str]]:
    """The names the document says are being paid, and the ones being billed."""
    payees: list[str] = []
    customers: list[str] = []
    for _index, row in rows:
        for cell in row:
            text = cell_text(cell)
            if not text or ":" not in text:
                continue
            label, _, value = text.partition(":")
            key = header_key(label)
            value = value.strip()
            if not value:
                continue
            if key in _PAYEE_LABELS:
                payees.append(value)
            elif key in _CUSTOMER_LABELS:
                customers.append(value)
    return payees, customers


def _party_candidates(rows: list[tuple[int, list[str]]]) -> list[dict]:
    """Organisation names in the document, grouped by the column they sit in."""
    candidates = []
    for index, row in rows:
        for column, cell in enumerate(row):
            text = cell_text(cell)
            if not text or not _looks_like_organisation(text):
                continue
            candidates.append({"name": text, "row": index, "column": column})
    return candidates


def _looks_like_organisation(text: str) -> bool:
    """Does this text read as a company name?"""
    if not text or re.search(r"\d", text):
        return False
    tokens = [token.strip(".,'&()").lower() for token in text.split()]
    if len(tokens) < 2:
        return False
    if tokens[-1] in _TITLE_WORDS:
        return False  # a heading, not a company
    if any(len(token) < 2 for token in tokens):
        return False
    if not _reads_as_a_name(text):
        return False  # a phrase, not a name
    return any(token in _ORGANISATION_WORDS for token in tokens[1:])


# Words that carry no capital of their own inside a name. Everything else in
# a company name is capitalised.
_NAME_CONNECTORS = {"of", "and", "the", "de", "du", "la", "le", "van", "von", "d/b/a", "&", "co"}


def _reads_as_a_name(text: str) -> bool:
    """Is this a name, or a phrase that happens to contain a company word?

    "Flat fee carrier tariff" contains "carrier", so a word list alone would
    read it as a company. But a company name does not run its words together
    in sentence case: it is written in capitals throughout ("CROSSROADS
    FREIGHT LINES") or with every word capitalised ("Swift Logistics"). A
    phrase in sentence case is a description, and a description is never the
    party being billed.
    """
    words = [word for word in re.split(r"[\s,]+", text.strip()) if word]
    if not words:
        return False
    if all(word.isupper() for word in words):
        return True  # an all-capitals name
    for word in words:
        stripped = word.strip(".,'&()")
        if not stripped:
            continue
        if stripped.lower() in _NAME_CONNECTORS:
            continue
        if not stripped[:1].isupper():
            return False  # a lower-case word in the middle: a phrase
    return True


def _score(candidate: dict, rows, payees: list[str], customers: list[str]) -> tuple[int, str]:
    """How strongly the document points at this candidate as the biller."""
    name = candidate["name"]
    key = _name_key(name)
    block = _block_values(candidate, rows)
    score = 0
    basis = ""

    if any(_name_key(payee) == key for payee in payees):
        score += 4
        basis = "named as the payment recipient"
    if any(_name_key(customer) == key for customer in customers):
        score -= 4
        basis = "named as the party being billed"

    if _publishes_own_address(name, block):
        score += 2
        if not basis:
            basis = "the party this invoice's web address belongs to"
    if _has_address(block):
        score += 1
    if _has_person(block):
        score += 1
    if not basis:
        basis = "the only party in the document that could be billing"
    return score, basis


def _block_values(candidate: dict, rows) -> list[str]:
    """The values around a candidate: its address, web address, contact."""
    row_index, column = candidate["row"], candidate["column"]
    values = []
    for index, row in rows:
        if not row_index - 3 <= index <= row_index + 3:
            continue
        for offset in range(max(0, column - 1), min(len(row), column + 3)):
            text = cell_text(row[offset])
            if text:
                values.append(text)
    return values


def _publishes_own_address(name: str, block: list[str]) -> bool:
    """Does the block carry a web address that belongs to this name?

    "Swift Logistics" with "www.swiftlogistics.com" is a company publishing
    its own address; that is evidence the block describes one organisation.
    """
    tokens = [token for token in _name_key(name).split("_") if len(token) > 2]
    if not tokens:
        return False
    for value in block:
        for domain in _DOMAIN.findall(value.lower()):
            parts = [part for part in domain.split(".") if part not in ("com", "www", "net", "org", "co")]
            for part in parts:
                if any(token in part or part in token for token in tokens):
                    return True
    return False


def _has_address(block: list[str]) -> bool:
    for value in block:
        if not re.search(r"\d", value):
            continue
        lowered = value.lower()
        if any(re.search(rf"\b{word}\b", lowered) for word in _ADDRESS_WORDS):
            return True
    return False


def _has_person(block: list[str]) -> bool:
    for value in block:
        if _PERSON_NAME.match(value.strip()):
            return True
    return False


def _name_key(value: str) -> str:
    return header_key(value)
