"""Deterministic audit module: normalized inputs in, evidence-bearing findings out.

Everything here is a pure function of its arguments -- no I/O, no clock, no
persistence -- so each rule is testable with a literal dict. The module is also
*total*: it accepts preview payloads that omit optional fields instead of
raising `KeyError` and turning a missing page number into a 500.

Two rules exist in this pilot: exact duplicate fingerprint, and fuel
reconciliation against an approved contract percentage. Both are deliberately
conservative: no finding is raised when the inputs cannot support one.
"""
from decimal import ROUND_HALF_UP, Decimal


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

    terms = contract.get("terms") or {}
    rate = terms.get("fuel_percent")
    linehaul = invoice.get("linehaul") or 0
    if rate is not None and linehaul > 0:
        expected = cents(linehaul * float(rate) / 100)
        actual = cents(invoice.get("fuel_amount") or 0)
        variance = cents(actual - expected)
        if variance > 0.01:
            billed_percent = invoice.get("fuel_percent")
            out.append(
                dict(
                    rule="fuel",
                    billed=actual,
                    expected=expected,
                    variance=variance,
                    explanation=(
                        f"Fuel billed at {float(billed_percent or 0):.2f}% versus the approved "
                        f"contract rate of {float(rate):.2f}%."
                    ),
                    evidence={
                        **evidence_common,
                        "contract_id": contract.get("id"),
                        "contract_source": contract.get("source_name"),
                        "linehaul": cents(linehaul),
                        "approved_fuel_percent": float(rate),
                        "billed_fuel_percent": float(billed_percent or 0),
                        "formula": "linehaul x approved fuel percent",
                    },
                )
            )
    return out
