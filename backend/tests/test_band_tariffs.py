"""A fuel surcharge published as a table of index bands.

Most US LTL carriers do not publish one fuel percentage. They publish a
*table*: a price index, and for each band of that index, the surcharge that
applies. XPO CNWY 190-S prints it as "At $2.90 but less than $2.95 | 27.00% |
54.00%"; AACT 190-AG prints it as a pair of index columns followed by an LTL
and a TL percentage.

Two things follow from that shape, and both are tested here.

First, the table cannot honestly be reduced to one percentage: which rate
applies depends on the index price on the day the shipment moved. So the
proposal carries the table, not a single number.

Second, the audit that runs against an approved table is weaker than the
audit that runs against an approved single rate, and says so. It can only
prove over-billing when the billed percentage is above every published rate,
because only then is it over-billed on any band.
"""
from app.audit import audit_invoice, unchecked_rules
from app.contracts import propose_terms

XPO_TABLE = """XPOLogistics

MASTER FUEL RELATED INCREASE

TARIFF CNWY 190-S

Effective July 14, 2025

United States Department of Energy Average Price Per Gallon | Carrier's LTL Fuel Surcharge | Carrier's Volume Fuel Surcharge
At $2.90 but less than $2.95 | 27.00% | 54.00%
At $2.95 but less than $3.00 | 27.25% | 54.50%
At $3.00 but less than $3.05 | 27.50% | 55.00%
At $4.95 but less than $5.00 | 43.75% | 87.50%
At $5.00 but less than $5.05 | 44.25% | 88.50%
At $5.10 but less than $5.15 | 45.25% | 90.50%
At $5.25 but less than $5.30 | 46.75% | 93.50%

Note 5: Fuel surcharges are based on the United States Department of Energy, Energy Information
Administration (EIA) Average Price for a gallon of diesel fuel each Tuesday.
"""

AACT_TABLE = """ITEM 180-10 Application of Fuel Surcharge

| D.O.E. Diesel Avg. ($/gal) From | Fuel Surcharge To | Fuel Surcharge LTL | Fuel Surcharge TL |
| 1.000 | 1.009 | 12.00% | 24.00% |
| 1.010 | 1.019 | 12.06% | 24.12% |
| 1.020 | 1.029 | 12.12% | 24.24% |
| 1.030 | 1.039 | 12.18% | 24.36% |
| 1.040 | 1.049 | 12.24% | 24.48% |
| 1.050 | 1.059 | 12.30% | 24.60% |
"""


def invoice(**overrides) -> dict:
    row = {
        "reference": "INV-1",
        "carrier": "XPO",
        "invoice_date": "2025-08-04",
        "billed_total": 1270.0,
        "linehaul": 1000.0,
        "fuel_amount": 270.0,
        "fuel_percent": 27.0,
        "miles": 0.0,
        "fingerprint": "fp-1",
        "file_name": "invoice.pdf",
        "source_page": 1,
    }
    row.update(overrides)
    return row


def contract(**terms) -> dict:
    return {"id": 3, "source_name": "CNWY 190-S", "terms": terms}


# ---------------------------------------------------------------------------
# Reading the table
# ---------------------------------------------------------------------------


def test_a_spelled_out_band_table_is_read():
    terms = propose_terms([(1, XPO_TABLE)], "XPO")

    assert terms["method"] == "tariff-bands"
    assert terms["tariff_id"] == "CNWY 190-S"
    assert terms["effective_date"] == "2025-07-14"
    assert terms["fuel_index"] == "U.S. DOE average price per gallon"
    assert len(terms["fuel_percent_bands"]) == 7
    assert terms["fuel_percent_bands"][0] == {"low": 2.90, "high": 2.95, "rates": [27.0, 54.0]}
    assert terms["fuel_index_threshold"] == 2.90


def test_a_column_band_table_is_read():
    terms = propose_terms([(7, AACT_TABLE)], "AAA Cooper")

    assert terms["method"] == "tariff-bands"
    assert len(terms["fuel_percent_bands"]) == 6
    assert terms["fuel_percent_bands"][0] == {"low": 1.0, "high": 1.009, "rates": [12.0, 24.0]}
    assert terms["fuel_index_threshold"] == 1.0


def test_a_band_table_is_not_reduced_to_one_percentage():
    terms = propose_terms([(1, XPO_TABLE)], "XPO")

    # One percentage would be a rate for one index price, not the table.
    assert terms["fuel_percent"] is None
    assert terms["fuel_per_mile"] is None
    assert terms["review_required"] is True


def test_a_page_with_few_band_rows_is_not_a_table():
    partial = XPO_TABLE.split("At $2.95 but less than $3.00")[0] + "At $2.95 but less than $3.00 | 27.25% | 54.50%\n"

    terms = propose_terms([(1, partial)], "XPO")

    assert terms["method"] != "tariff-bands"


def test_the_summary_names_the_index_and_the_range():
    terms = propose_terms([(1, XPO_TABLE)], "XPO")

    assert "7 index bands" in terms["summary"]
    assert "27%" in terms["summary"]
    assert "93.5%" in terms["summary"]


# ---------------------------------------------------------------------------
# Auditing against an approved table
# ---------------------------------------------------------------------------


def approved_xpo() -> dict:
    return contract(**propose_terms([(1, XPO_TABLE)], "XPO"))


def test_a_published_rate_is_confirmed_but_the_band_is_not():
    findings = audit_invoice(invoice(), approved_xpo(), set())
    notes = unchecked_rules(invoice(), approved_xpo())

    assert findings == []
    kinds = [entry["kind"] for entry in notes]
    assert "confirm" in kinds
    assert "unverifiable" in kinds
    assert any("one of the 14 rates" in entry["text"] for entry in notes)
    assert any("Which band" in entry["text"] for entry in notes)


def test_a_rate_above_every_published_rate_is_over_billed():
    findings = audit_invoice(
        invoice(fuel_percent=95.0, fuel_amount=950.0), approved_xpo(), set()
    )

    assert len(findings) == 1
    finding = findings[0]
    assert finding["rule"] == "fuel"
    assert finding["evidence"]["highest_published_rate"] == 93.5
    assert "above the highest rate" in finding["explanation"]


def test_a_rate_below_the_published_range_is_not_over_billed():
    findings = audit_invoice(
        invoice(fuel_percent=5.0, fuel_amount=50.0), approved_xpo(), set()
    )

    assert findings == []


def test_an_unpublished_rate_below_the_maximum_cannot_be_resolved():
    findings = audit_invoice(
        invoice(fuel_percent=30.10, fuel_amount=301.0), approved_xpo(), set()
    )
    notes = unchecked_rules(invoice(fuel_percent=30.10, fuel_amount=301.0), approved_xpo())

    assert findings == []
    assert any(entry["kind"] == "unverifiable" for entry in notes)
    assert any("not one of the 14 rates" in entry["text"] for entry in notes)


def test_an_invoice_without_a_percentage_says_the_fuel_was_not_checked():
    row = invoice(fuel_percent=None, fuel_amount=270.0)

    findings = audit_invoice(row, approved_xpo(), set())
    notes = unchecked_rules(row, approved_xpo())

    assert findings == []
    assert any(entry["kind"] == "unverifiable" for entry in notes)
    assert any("could not be checked" in entry["text"] for entry in notes)


def test_a_single_rate_contract_is_unaffected_by_the_table_rule():
    findings = audit_invoice(
        invoice(fuel_percent=27.0, fuel_amount=270.0), contract(fuel_percent=27), set()
    )

    assert findings == []
