"""What kind of document is this?

An invoice reader is asked to read more than invoices. A marine terminal
tariff, a fuel surcharge programme, a federal supply schedule price list and
a blank government voucher all arrive at the same upload box, and each of
them means something different to the reviewer:

* a tariff or price list has no invoice to audit, but it may carry the fuel
  terms the reviewer wants to approve;
* a government voucher is an invoice *shape* with nothing filled into it;
* a bill of lading is evidence that a shipment moved, not a bill for it.

The reader used to answer all of them with one sentence -- "no invoice
fields could be extracted" -- which reads as a failure of the tool rather
than a fact about the document. This module names the document, from the
document's own text, so the reader can be told what it is holding.

Two things this module deliberately does not do:

* **It extracts nothing.** The classification only ever explains a result.
  A wrong call produces a slightly wrong sentence, never a wrong invoice.
* **It does not guess silently.** Every answer names the words that
  decided it, so a reviewer can see the basis and correct it.

How a document is named
-----------------------

Two passes, because a document states its own kind twice and the two
statements are not equally trustworthy.

* The **title region** -- the opening of the document, where a tariff
  says "Tariff No. 15" and a bill of lading says "BILL OF LADING" -- is
  decisive. A phrase found there settles the question on its own.
* Everywhere else, phrases are **scored**. A tariff may mention bills of
  lading in its rules, and a set of government instructions for completing
  a voucher form repeats the form's own captions; those mentions are
  evidence of what the document talks about, not of what it is.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# What the reader should *do* with a document of this kind.
INVOICE = "invoice"  # it is a bill, and can be audited
TERMS = "terms"  # it publishes rates, and may carry fuel terms
NONE = "none"  # there is nothing in it to audit


@dataclass(frozen=True)
class Classification:
    """What a document appears to be, and the words that say so."""

    kind: str
    label: str
    target: str
    evidence: tuple[str, ...]

    @property
    def is_invoice(self) -> bool:
        return self.target == INVOICE

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "target": self.target,
            "evidence": list(self.evidence),
        }


@dataclass(frozen=True)
class _Kind:
    kind: str
    label: str
    target: str
    title_markers: tuple[str, ...]
    markers: tuple[tuple[str, int], ...]
    # Patterns that must *all* be present before this kind is considered at
    # all. A kind that needs no single decisive phrase says so through the
    # shape of its own table, and each of those parts has to be there.
    require: tuple[str, ...] = ()


# Ordered by how specific each kind is: the more specific kind is checked
# first, so it settles the question when both could match. An invoice is
# checked before a tariff because an invoice may cite the tariff it was
# billed under, and calling that invoice a tariff would be the worse
# mistake -- it is the kind of document the app is here to audit.
_KINDS: tuple[_Kind, ...] = (
    _Kind(
        kind="federal_guidance",
        label="government instructions for completing a voucher form",
        target=NONE,
        title_markers=(r"instructions for completing",),
        markers=(
            (r"instructions for completing", 8),
            (r"parent topic", 5),
            (r"shall be completed in accordance with", 5),
            (r"federal acquisition regulation", 4),
            (r"\bfar\b\s*\d", 3),
            (r"figure\s+\d\s+to\s+\d", 3),
        ),
    ),
    _Kind(
        kind="federal_price_list",
        label="a federal supply schedule price list",
        target=TERMS,
        # A blank voucher form mentions "Federal supply schedule" in passing,
        # in the middle of a sentence. A price list announces itself.
        title_markers=(
            r"authorized federal supply schedule",
            r"catalog\s*/\s*price list",
            r"gsa advantage",
        ),
        markers=(
            (r"authorized federal supply schedule", 7),
            (r"gsa advantage", 5),
            (r"multiple award schedule", 5),
            (r"federal acquisition service", 4),
            (r"catalog\s*/\s*price list", 5),
            (r"federal supply schedule", 2),
            (r"price list", 2),
        ),
    ),
    _Kind(
        kind="federal_voucher_form",
        label="a blank government voucher form (SF 1034)",
        target=NONE,
        title_markers=(r"public voucher for purchases and services",),
        markers=(
            (r"public voucher for purchases and services", 8),
            (r"standard form \(sf\)\s*10?34", 8),
            (r"sf\s*10?3[45]", 4),
            (r"voucher number", 4),
            (r"date voucher prepared", 4),
            (r"payee'?s name and address", 4),
            (r"total amount claimed", 3),
            (r"articles or services", 2),
        ),
    ),
    _Kind(
        kind="fuel_surcharge_tariff",
        label="a fuel surcharge tariff",
        target=TERMS,
        title_markers=(r"fuel surcharge tariff", r"fuel surcharge program"),
        markers=(
            (r"fuel surcharge tariff", 8),
            (r"fuel surcharge program", 7),
            (r"fuel surcharge", 4),
            (r"diesel price index", 4),
            (r"fuel index", 3),
        ),
    ),
    _Kind(
        kind="invoice",
        label="an invoice",
        target=INVOICE,
        title_markers=(
            r"invoice number",
            r"invoice no\.?\s*#",
            r"invoice date",
            r"amount due",
            r"bill to",
            r"remit to",
            r"invoice total",
            r"(?im)^\s*invoice\s*$",
        ),
        markers=(
            (r"invoice number", 6),
            (r"invoice no\.?\s*#?\s*\w", 6),
            (r"invoice date", 5),
            (r"bill to", 5),
            (r"amount due", 5),
            (r"balance due", 4),
            (r"remit to", 4),
            (r"invoice total", 4),
            (r"total invoice", 4),
        ),
    ),
    _Kind(
        kind="tariff",
        label="a published tariff or schedule of charges",
        target=TERMS,
        title_markers=(
            r"tariff no\.?\s*[0-9]+",
            r"rules tariff",
            r"schedule of charges",
            r"terminal tariff",
            r"rate sheet",
        ),
        markers=(
            (r"rules tariff", 6),
            (r"schedule of charges", 6),
            (r"terminal tariff", 6),
            (r"marine terminal", 5),
            (r"tariff no\.?\s*[0-9]+", 5),
            (r"rates, rules,? and regulations", 5),
            (r"charges, rates,? rules", 5),
            (r"tariff number", 4),
            (r"container terminal", 4),
            (r"rate sheet", 4),
            (r"warehouse act", 4),
            (r"household goods", 3),
            (r"elevator", 2),
        ),
    ),
    # A spot rate sheet from an ocean carrier states no title at all. It is a
    # spreadsheet of origins, destinations, equipment and validity dates, so
    # the only way to recognise it is by the shape of its table: port of
    # loading, port of discharge, and a container size. All three have to be
    # there, because any one of them on its own means very little.
    _Kind(
        kind="ocean_rate_sheet",
        label="an ocean carrier rate sheet",
        target=TERMS,
        title_markers=(),
        require=(
            r"\bpol\b",
            r"\bpod\b",
            r"\b\d{2}\s*(?:hq|nor|gp|dc)\b|\b20\s*gp\b|\b45\s*hq\b",
        ),
        markers=(
            (r"\bregular svc\b", 4),
            (r"\b\d{2}\s*(?:hq|nor|gp|dc)\b", 4),
            (r"\b20\s*gp\b", 4),
            (r"\b45\s*hq\b", 4),
            (r"\bbase port\b", 2),
            (r"\bpol\b", 1),
            (r"\bpod\b", 1),
        ),
    ),
    # A bill of lading is checked last of all. A rules tariff has a section
    # on bills of lading, and a carrier invoice may carry the number of the
    # bill it is for; a document that calls itself a bill of lading is the
    # one that is not one of those.
    _Kind(
        kind="bill_of_lading",
        label="a bill of lading",
        target=NONE,
        title_markers=(r"bill of lading",),
        markers=(
            (r"bill of lading", 8),
            (r"bol number", 5),
            (r"consignee", 4),
            (r"pro number", 4),
            (r"shipper", 3),
            (r"freight collect", 3),
        ),
    ),
)

_UNKNOWN = Classification(
    kind="unknown",
    label="a document of a kind this reader does not recognise",
    target=NONE,
    evidence=(),
)

# --------------------------------------------------------------------------
# A blank voucher and a filled-in voucher
# --------------------------------------------------------------------------
#
# A blank SF 1034 carries nothing but its captions. A completed one carries
# the payee's own data: a voucher number, the dates, and the amounts being
# claimed. The FAR itself calls the form the "process-form of invoice"
# (FAR 1232.905-70(a)), and a completed one bills in quantity x unit price
# = amount, so it is billing evidence and it must be auditable.
#
# What tells the two apart is a figure the payee put there. The figures
# printed on the blank form -- the "$1.00" beside two equals signs, "Revised
# October 1987", the numbered notes at the foot -- are the form's own, and
# are not a sign that anyone has written on it.

# Any decimal number, with or without a currency sign.
_ANY_AMOUNT = re.compile(r"(?<![\w.])\d[\d,]*\.\d{2}(?![\d])")
# The form's printed discount and advance fields.
_FORM_PRINTED_AMOUNT = re.compile(r"=\s*\$?\s*1\.00")
# A voucher number that carries a value.
_VOUCHER_NUMBER_CAPTION = re.compile(
    r"voucher\s+(?:number|no\.?|#)\s*[:#]?\s*([A-Z0-9][A-Z0-9\-/]{0,15})", re.I
)
# A date written next to one of the voucher's own date captions.
_VOUCHER_DATED = re.compile(
    r"(?:date\s+voucher\s+prepared|date\s+invoice\s+received|date\s+of\s+delivery)"
    r"[^\n]{0,80}?\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
    re.I,
)


def _voucher_number_value(text: str) -> str | None:
    """The value written in the voucher's number box, if there is one.

    On a blank form the next caption stands in that box, so the value has
    to look like a number and not like the form's own wording.
    """
    match = _VOUCHER_NUMBER_CAPTION.search(text)
    if not match:
        return None
    value = match.group(1)
    if not any(character.isdigit() for character in value):
        return None
    return " ".join(f"voucher number {value}".split())


def _voucher_is_filled_in(text: str) -> tuple[str, ...]:
    """Does this voucher carry the payee's own data?

    Returns the phrases that say so, so the answer can be shown rather
    than asserted. An empty result means the form is still blank.
    """
    evidence: list[str] = []

    # A figure the payee wrote, as opposed to the form's printed "$1.00".
    stripped = _FORM_PRINTED_AMOUNT.sub(" ", text)
    for match in _ANY_AMOUNT.finditer(stripped):
        evidence.append(" ".join(match.group(0).split()))
        break

    number = _voucher_number_value(text)
    if number:
        evidence.append(number)

    dated = _VOUCHER_DATED.search(text)
    if dated:
        evidence.append(" ".join(dated.group(0).split()))

    return tuple(evidence[:_MAX_EVIDENCE])

# How much of the document is read as its title.
_TITLE_CHARS = 1400
_MAX_EVIDENCE = 4


def classify(pages: list[tuple[int, str]] | str) -> Classification:
    """Name the document from its own text.

    `pages` is the usual ``(page number, text)`` list; a bare string is
    accepted for callers that hold only the text. The answer is a
    `Classification`, never a guess dressed as a fact: an unrecognised
    document is reported as unrecognised.
    """
    text = pages if isinstance(pages, str) else "\n".join(t for _, t in pages)
    if not text.strip():
        return _UNKNOWN

    head = text[:_TITLE_CHARS]
    for kind in _KINDS:
        for pattern in kind.title_markers:
            match = re.search(pattern, head, re.I)
            if match:
                return _refine(_from(kind, match.group(0), text), text)

    best: tuple[int, _Kind, list[str]] = (0, _KINDS[-1], [])
    for kind in _KINDS:
        if kind.require and not all(
            re.search(pattern, text, re.I) for pattern in kind.require
        ):
            continue
        score = 0
        evidence: list[str] = []
        for pattern, weight in kind.markers:
            match = re.search(pattern, text, re.I)
            if not match:
                continue
            score += weight
            phrase = " ".join(match.group(0).split())
            if phrase and phrase not in evidence:
                evidence.append(phrase)
        if score > best[0]:
            best = (score, kind, evidence)

    score, kind, evidence = best
    if score == 0:
        return _UNKNOWN
    return _refine(
        Classification(
            kind=kind.kind,
            label=kind.label,
            target=kind.target,
            evidence=tuple(evidence[:_MAX_EVIDENCE]),
        ),
        text,
    )


def _refine(classification: Classification, text: str) -> Classification:
    """Separate a blank voucher form from a completed one.

    The two carry the same captions, so the form cannot be told apart by
    its title. A completed SF 1034 is a bill -- the FAR calls the form the
    "process-form of invoice" -- and it has to be audited like one. A
    blank one has nothing in it but its captions.
    """
    if classification.kind != "federal_voucher_form":
        return classification
    filled = _voucher_is_filled_in(text)
    if not filled:
        return classification
    return Classification(
        kind="completed_voucher",
        label="a completed government voucher (SF 1034)",
        target=INVOICE,
        evidence=filled,
    )


def _from(kind: _Kind, phrase: str, text: str) -> Classification:
    """A classification decided by one phrase in the title region."""
    evidence = [" ".join(phrase.split())]
    for pattern, _weight in kind.markers:
        if pattern in kind.title_markers:
            continue
        match = re.search(pattern, text, re.I)
        if match:
            other = " ".join(match.group(0).split())
            if other and other not in evidence:
                evidence.append(other)
        if len(evidence) >= _MAX_EVIDENCE:
            break
    return Classification(
        kind=kind.kind,
        label=kind.label,
        target=kind.target,
        evidence=tuple(evidence[:_MAX_EVIDENCE]),
    )


def evidence_phrase(classification: Classification) -> str:
    """The words that decided a classification, as one readable clause."""
    if not classification.evidence:
        return ""
    quoted = ", ".join(f'"{phrase}"' for phrase in classification.evidence[:3])
    return f"the text says {quoted}"


# What to tell the reader about a document of each kind. The advice belongs
# next to the classification it describes, so the two cannot drift apart.
# Each list is complete: it says what the document is, and where to go next.
_ADVICE: dict[str, tuple[str, ...]] = {
    "tariff": (
        "A tariff or schedule of charges publishes rates; it has no invoice to audit.",
        "If you want its rates approved for auditing, upload it under Contracts instead.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "fuel_surcharge_tariff": (
        "A fuel surcharge tariff publishes a rate; it has no invoice to audit.",
        "If you want its fuel terms approved, upload it under Contracts instead.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "federal_price_list": (
        "A federal supply schedule price list publishes contract rates; it has no invoice to audit.",
        "If you want its rates approved for auditing, upload it under Contracts instead.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "federal_voucher_form": (
        "This is a blank SF 1034: the form with nothing filled in, so there is nothing to audit.",
        "Upload a completed SF 1034 -- a voucher with the payee, the dates and the amounts filled in -- and the freight on it will be audited.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "federal_guidance": (
        "These are the instructions for completing SF 1034 and SF 1035, not a bill.",
        "Upload a completed SF 1034 -- a voucher with the payee, the dates and the amounts filled in -- and the freight on it will be audited.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "bill_of_lading": (
        "A bill of lading is evidence that a shipment moved, not a bill for it.",
        "Upload the carrier invoice to audit what was billed.",
    ),
    "ocean_rate_sheet": (
        "A rate sheet publishes rates for a sailing window; it has no invoice to audit.",
        "If you want its rates approved for auditing, upload it under Contracts instead.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
    "unknown": (
        "This document does not look like an invoice, so there is nothing in it to audit.",
        "Upload the carrier invoice or the carrier's invoice export to audit what was billed.",
    ),
}


def advice(classification: Classification) -> list[str]:
    """What the reader can do about a document of this kind."""
    if classification.is_invoice:
        return []
    return list(_ADVICE.get(classification.kind, _ADVICE["unknown"]))


# What to tell the reader when a document that *is* an invoice could not be
# read. The generic failure advice says "try a different file", which is
# wrong here: the file is right and the read failed. These say what to
# check on the page instead.
_READ_FAILURE_ADVICE: dict[str, tuple[str, ...]] = {
    "completed_voucher": (
        "If this is a completed SF 1034, check that the voucher number, the payee's name and the grand total could be read.",
        "A voucher that fills in quantity x unit price = amount needs all three to be legible.",
    ),
}


def read_failure_advice(classification: Classification) -> list[str]:
    """Advice for a document that is an invoice the reader could not read."""
    return list(_READ_FAILURE_ADVICE.get(classification.kind, ()))
