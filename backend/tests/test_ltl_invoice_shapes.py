"""The invoice shape LTL carriers actually bill.

A LTL invoice is not the same as a spreadsheet of freight lines. It states a
published base rate, takes a negotiated discount off it, checks the result
against a minimum charge, and then applies fuel and accessorials to whatever
base survives. The published sample this fixture is drawn from is the
annotated invoice released with *The Complete Guide to LTL Shipping*.

Three things have to work for that shape:

* The arithmetic must be explained. The base is raised to the floor, and the
  bridge has to show that raise rather than hide it in a difference.
* The fuel must be found. It is charged on the *raised* base, so it sits
  after the minimum charge rather than among the line items.
* The identity must be read. The invoice states an invoice number *and* a
  PRO number, and the header that names the carrier and the date must stay
  attached to the rows that carry the money.
"""
import os

from app.ingest import parse_upload
from app.notes import texts

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "examples")
LTL_CSV = os.path.join(EXAMPLES, "ltl-minimum-charge-sample.csv")


def read():
    with open(LTL_CSV, "rb") as handle:
        return parse_upload("ltl-minimum-charge-sample.csv", handle.read())


def test_the_invoice_is_read():
    result = read()

    assert len(result.invoices) == 1
    row = result.invoices[0]
    assert row["carrier"] == "CROSSROADS FREIGHT LINES"
    assert row["reference"] == "INV-204471"
    assert row["billed_total"] == 320.70
    assert row["invoice_date"] == "2026-03-11"


def test_the_fuel_is_found_even_though_it_is_charged_after_the_floor():
    row = read().invoices[0]

    assert row["fuel_amount"] == 40.70
    assert row["fuel_percent"] == 22.0
    assert row["fuel_stated"] is True


def test_the_bridge_explains_the_minimum_charge():
    bridge = read().invoices[0]["bridge"]

    assert bridge["reconciles"] is True
    assert bridge["total"] == 320.70

    lines = {entry["kind"]: entry for entry in bridge["lines"]}
    # 310.00 published less the 201.50 negotiated discount.
    assert lines["items"]["amount"] == 108.50
    # The document restates that as its discounted base charge.
    assert lines["subtotal"]["amount"] == 108.50
    # The floor raises it to 185.00.
    assert lines["minimum"]["amount"] == 76.50
    # Fuel and the accessorial are charged on the raised base.
    charges = [entry for entry in bridge["lines"] if entry["kind"] == "charge"]
    assert {entry["label"]: entry["amount"] for entry in charges} == {
        "Fuel Surcharge": 40.70,
        "Liftgate Accessorial": 95.00,
    }
    assert lines["total"]["amount"] == 320.70


def test_the_difference_is_named_rather_than_left_open():
    row = read().invoices[0]

    warnings = texts(row.get("warnings") or [])
    assert any("The difference is itemised as" in text for text in warnings)
    assert not any("may not be itemised" in text for text in warnings)


def test_the_ambiguous_date_is_flagged():
    row = read().invoices[0]

    warnings = texts(row.get("warnings") or [])
    assert any("could be read as a day or a month" in text for text in warnings)


def test_a_phrase_is_not_mistaken_for_the_carrier():
    """The accessorial's description is not a party."""
    from app.parties import _looks_like_organisation

    assert _looks_like_organisation("CROSSROADS FREIGHT LINES") is True
    assert _looks_like_organisation("Swift Logistics") is True
    assert _looks_like_organisation("Flat fee carrier tariff") is False
    assert _looks_like_organisation("Below 185.00 minimum - floor applies") is False
