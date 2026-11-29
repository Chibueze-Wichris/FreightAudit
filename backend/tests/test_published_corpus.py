"""Real published documents, run through the reader.

The fixtures here are documents that actually exist in the wild: an ocean
carrier's tariff, and an ocean rate sheet published as a spreadsheet. They
are not invoices, and the reader is not expected to find a fuel surcharge in
them. What is being tested is the part that matters more: the reader must
not invent terms.

A tariff that says "rates include BAC (Bunker Charge)" has no fuel surcharge
table in it. The correct answer is not a percentage and not a per-mile rate.
It is "this document does not state a fuel surcharge; enter the approved rate
by hand." A reader that quietly produces a number here is worse than one
that produces nothing, because the number would be approved and then used to
judge real invoices.
"""
import os

from app.contracts import propose_terms
from app.ingest import parse_upload

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "rate-sheets")
OCEAN_TARIFF = os.path.join(FIXTURES, "evergreen.pdf")
OCEAN_RATE_SHEET = os.path.join(FIXTURES, "hls.xlsx")
SHORT_TARIFF = os.path.join(FIXTURES, "hls.pdf")


def pages_of(path: str) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    return [(index, page.extract_text() or "") for index, page in enumerate(reader.pages, start=1)]


def test_an_ocean_tariff_without_a_fuel_table_invents_nothing():
    terms = propose_terms(pages_of(OCEAN_TARIFF), "Evergreen")

    assert terms["method"] == "none"
    assert terms["fuel_percent"] is None
    assert terms["fuel_per_mile"] is None
    assert terms["flat_fee"] is None
    assert terms["fuel_percent_bands"] is None
    assert "Enter the approved rate by hand" in terms["summary"]
    assert terms["review_required"] is True


def test_a_short_ocean_tariff_also_invents_nothing():
    terms = propose_terms(pages_of(SHORT_TARIFF), "HLS")

    assert terms["method"] == "none"
    assert terms["fuel_percent"] is None
    assert terms["fuel_percent_bands"] is None


def test_a_rate_sheet_spreadsheet_is_not_mistaken_for_an_invoice():
    with open(OCEAN_RATE_SHEET, "rb") as handle:
        result = parse_upload("hls.xlsx", handle.read())

    # A rate sheet has no carrier invoice in it. The reader must say so
    # rather than produce rows with a made-up carrier and a made-up total.
    for row in result.invoices:
        assert row.get("billed_total") is None or row.get("billed_total") > 0
        assert row.get("carrier") not in ("", "Unknown Carrier", None) or not row.get("billed_total")
    assert result.invoices == [] or result.issues
