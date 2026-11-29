"""The fuel rule, in the shapes an approved contract can actually take.

The percentage rule ("linehaul x percent") is one shape. A published tariff
like Fuel Surcharge Tariff 93000 is another: a mileage-based surcharge per
mile plus a flat fee per carload, keyed to a fuel price band and only in force
from a date. The rule follows the approved terms; it never substitutes one
shape for another.

The second half of this file is the rule that matters most for trust: when a
rule cannot be applied, the audit says so. "No findings" on an invoice whose
fuel was never checked is a lie told by omission.
"""
from app.audit import audit_invoice, unchecked_rules


def invoice(**overrides) -> dict:
    row = {
        "reference": "INV-1",
        "carrier": "Cape Breton & Central Nova Scotia",
        "invoice_date": "2026-04-15",
        "billed_total": 2116.13,
        "linehaul": 2025.0,
        "fuel_amount": 0.0,
        "fuel_percent": 0.0,
        "miles": 0.0,
        "fingerprint": "fp-1",
    }
    row.update(overrides)
    return row


def contract(**terms) -> dict:
    return {"id": 1, "source_name": "tariff 93000", "terms": terms}


def test_a_percentage_contract_checks_the_linehaul():
    findings = audit_invoice(
        invoice(linehaul=1000.0, fuel_amount=250.0, fuel_percent=25.0),
        contract(fuel_percent=20),
        set(),
    )

    assert [f["rule"] for f in findings] == ["fuel"]
    assert findings[0]["expected"] == 200.0
    assert findings[0]["variance"] == 50.0


def test_a_per_mile_contract_checks_the_miles():
    """The surcharge allowed is the miles x the rate, plus the flat fee."""
    findings = audit_invoice(
        invoice(miles=1000, fuel_amount=100.0),
        contract(fuel_per_mile=0.006, flat_fee=25),
        set(),
    )

    assert [f["rule"] for f in findings] == ["fuel"]
    assert findings[0]["expected"] == 31.0  # 1000 miles x $0.006 + $25 flat
    assert findings[0]["variance"] == 69.0
    assert "per mile" in findings[0]["explanation"]


def test_a_surcharge_under_the_approved_rate_raises_nothing():
    """The rule is conservative: it raises over-billing, not under-billing."""
    findings = audit_invoice(
        invoice(miles=1000, fuel_amount=10.0),
        contract(fuel_per_mile=0.006, flat_fee=25),
        set(),
    )

    assert findings == []


def test_a_per_mile_contract_never_uses_the_linehaul():
    """The per-mile rule must not fall back to a percentage of the linehaul."""
    findings = audit_invoice(
        invoice(linehaul=1000.0, miles=1000, fuel_amount=20.0),
        contract(fuel_per_mile=0.006),
        set(),
    )

    assert findings, "the rule should still apply when the miles are stated"
    assert findings[0]["expected"] == 6.0  # 1000 miles x $0.006, not 1000 x any percent


def test_a_rule_that_cannot_be_applied_is_reported():
    """Per-mile terms, an invoice with no miles: say the check was skipped."""
    notes = unchecked_rules(invoice(miles=0), contract(fuel_per_mile=0.006))

    assert notes, "a rule that cannot run must be reported"
    assert "per mile" in notes[0]["text"]
    assert "miles" in notes[0]["text"]
    assert notes[0]["kind"] == "unverifiable", "a rule that could not run is a limit, not a fault"


def test_a_percentage_contract_without_a_linehaul_is_reported():
    notes = unchecked_rules(invoice(linehaul=0), contract(fuel_percent=20))

    assert notes
    assert "linehaul" in notes[0]["text"]


def test_terms_that_take_effect_later_do_not_apply_to_an_earlier_invoice():
    """Tariff 93000 took effect on 2026-03-26; a 2023 invoice predates it."""
    notes = unchecked_rules(
        invoice(invoice_date="2023-07-15", miles=1000),
        contract(fuel_per_mile=0.006, effective_date="2026-03-26"),
    )

    assert notes
    assert "2026-03-26" in notes[0]["text"]
    assert "2023-07-15" in notes[0]["text"]


def test_terms_in_force_on_the_invoice_date_are_checked():
    notes = unchecked_rules(
        invoice(invoice_date="2026-04-15", miles=1000),
        contract(fuel_per_mile=0.006, effective_date="2026-03-26"),
    )

    assert notes == []


def test_a_contract_with_no_fuel_terms_reports_nothing():
    assert unchecked_rules(invoice(), contract()) == []
    assert unchecked_rules(invoice(), {"terms": {}}) == []


def test_a_duplicate_is_still_raised_whatever_the_fuel_rule_does():
    findings = audit_invoice(invoice(fingerprint="same"), contract(fuel_percent=20), {"same"})

    assert [f["rule"] for f in findings] == ["duplicate"]
    assert findings[0]["variance"] == 2116.13


def test_a_per_mile_finding_cites_its_evidence():
    findings = audit_invoice(
        invoice(miles=1000, fuel_amount=100.0),
        contract(fuel_per_mile=0.006, flat_fee=25),
        set(),
    )

    evidence = findings[0]["evidence"]
    assert evidence["approved_fuel_per_mile"] == 0.006
    assert evidence["approved_fuel_percent"] is None
    assert evidence["miles"] == 1000.0
    assert "per-mile" in evidence["formula"]
