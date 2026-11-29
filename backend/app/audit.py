"""Deterministic audit module: normalized inputs in, evidence-bearing findings out.

Everything here is a pure function of its arguments -- no I/O, no clock, no
persistence -- so each rule is testable with a literal dict. The module is also
*total*: it accepts preview payloads that omit optional fields instead of
raising `KeyError` and turning a missing page number into a 500.

Two rules exist in this pilot: exact duplicate fingerprint, and fuel
reconciliation against approved contract terms. Both are deliberately
conservative: no finding is raised when the inputs cannot support one.

A rule that cannot be applied is reported, not skipped silently. `unchecked_rules`
answers the question the reviewer actually has -- *was this invoice checked?* --
which "no findings" on its own does not.

The fuel rule follows the shape of the approved terms:

| Approved term | Expected surcharge | Needs from the invoice |
|---|---|---|
| `fuel_percent` | linehaul x percent | a linehaul |
| `fuel_per_mile` | miles x rate + flat fee | the miles travelled |
| `flat_fee` alone | the flat fee | nothing |
"""
from decimal import ROUND_HALF_UP, Decimal

from .notes import NOTE, UNVERIFIABLE, note


def cents(value) -> float:
    return float(Decimal(str(value or 0)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def audit_invoice(invoice: dict, contract: dict, prior_fingerprints: set[str]) -> list[dict]:
    out: list[dict] = []
    evidence_common = {
        "reference": invoice.get("reference"),
        "source_file": invoice.get("file_name"),
        "page": invoice.get("source_page", 1),
    }

    if invoice.get("fingerprint") and invoice["fingerprint"] in prior_fingerprints:
        out.append(
            dict(
                rule="duplicate",
                billed=cents(invoice.get("billed_total")),
                expected=0.0,
                variance=cents(invoice.get("billed_total")),
                explanation=(
                    "A prior invoice has the same normalized carrier, reference, and billed total "
                    "(and the same invoice date when one was read). Verify this is not a corrected "
                    "or reissued bill before disputing it."
                ),
                evidence={
                    **evidence_common,
                    "match_basis": "carrier + reference + billed total (+ date when read)",
                },
            )
        )

    fuel = _fuel_finding(invoice, contract, evidence_common)
    if fuel:
        out.append(fuel)
    return out


def unchecked_rules(invoice: dict, contract: dict) -> list[dict]:
    """The rules that could not be applied to this invoice, and why.

    An invoice with no findings is only reassuring if the rules actually ran.
    This says which did not, so the audit list can show "not fully checked"
    rather than a clean-looking row.

    Each note carries its kind, so a rule that could not run is read as a
    limit on what was checked rather than as a fault in the invoice.
    """
    notes: list[dict] = []
    terms = contract.get("terms") or {}
    if not terms:
        return notes

    if not _has_fuel_term(terms):
        return notes

    effective = terms.get("effective_date")
    invoice_date = invoice.get("invoice_date") or ""
    if effective and invoice_date and invoice_date < effective:
        notes.append(
            note(
                f"The approved terms took effect on {effective}, and this invoice is dated "
                f"{invoice_date}, so no approved terms were in force for it.",
                NOTE,
            )
        )
        return notes

    if terms.get("fuel_per_mile") is not None:
        if not (invoice.get("miles") or 0) > 0:
            notes.append(
                note(
                    "The approved terms charge a fuel surcharge per mile, and this invoice does "
                    "not state the miles travelled, so the surcharge could not be checked.",
                    UNVERIFIABLE,
                )
            )
        return notes

    if terms.get("fuel_percent") is not None and not (invoice.get("linehaul") or 0) > 0:
        notes.append(
            note(
                "The approved terms charge a fuel surcharge as a percentage of the linehaul, and "
                "this invoice does not state a linehaul, so the surcharge could not be checked.",
                UNVERIFIABLE,
            )
        )
    return notes


def _has_fuel_term(terms: dict) -> bool:
    return any(terms.get(key) is not None for key in ("fuel_percent", "fuel_per_mile", "flat_fee"))


def _fuel_finding(invoice: dict, contract: dict, evidence_common: dict) -> dict | None:
    """Compare the fuel billed against the approved terms."""
    terms = contract.get("terms") or {}
    percent = terms.get("fuel_percent")
    per_mile = terms.get("fuel_per_mile")
    flat_fee = terms.get("flat_fee") or 0

    linehaul = invoice.get("linehaul") or 0
    miles = invoice.get("miles") or 0
    actual = cents(invoice.get("fuel_amount") or 0)

    if percent is not None and linehaul > 0:
        rate = float(percent)
        expected = cents(linehaul * rate / 100)
        basis = "linehaul x approved fuel percent"
        detail = f"linehaul {linehaul:,.2f} at {rate:.2f}%"
        approved = f"{rate:.2f}%"
    elif per_mile is not None and miles > 0:
        rate = float(per_mile)
        expected = cents(miles * rate + float(flat_fee))
        basis = "miles x approved per-mile rate, plus the flat fee"
        detail = f"{miles:,.0f} miles at USD${rate:.4f} per mile"
        approved = f"USD${rate:.4f} per mile"
        if flat_fee:
            detail += f" plus a USD${float(flat_fee):,.2f} flat fee"
    elif percent is None and per_mile is None and flat_fee:
        expected = cents(flat_fee)
        basis = "approved flat fee per load"
        detail = f"a flat fee of USD${float(flat_fee):,.2f}"
        approved = f"USD${float(flat_fee):,.2f} flat fee"
    else:
        return None  # the terms or the invoice do not support the rule

    variance = cents(actual - expected)
    if variance <= 0.01:
        return None  # not over-billed: a variance rule raises nothing

    billed_percent = invoice.get("fuel_percent")
    if percent is not None:
        explanation = (
            f"Fuel billed at {float(billed_percent or 0):.2f}% versus the approved "
            f"contract rate of {approved}."
        )
    else:
        explanation = (
            f"Fuel billed {actual:,.2f} against the approved {approved} "
            f"({detail}), which allows {expected:,.2f}."
        )

    evidence = {
        **evidence_common,
        "contract_id": contract.get("id"),
        "contract_source": contract.get("source_name"),
        "approved_fuel_percent": float(percent) if percent is not None else None,
        "approved_fuel_per_mile": float(per_mile) if per_mile is not None else None,
        "approved_flat_fee": float(flat_fee) if flat_fee else None,
        "billed_fuel_percent": float(billed_percent or 0),
        "formula": basis,
    }
    if percent is not None:
        evidence["linehaul"] = cents(linehaul)
    if per_mile is not None:
        evidence["miles"] = float(miles)

    return dict(
        rule="fuel",
        billed=actual,
        expected=expected,
        variance=variance,
        explanation=explanation,
        evidence=evidence,
    )
