"""A document that was read and holds no invoice.

The reader used to answer every non-invoice with one sentence: "PDF text was
readable but no invoice fields could be extracted", with the hint "The AI
provider could not read this document. Try a text-based PDF".

Both halves were wrong. The provider had read the document perfectly -- it
had answered "there is no invoice here", which is a correct answer -- and
the text was text-based, so suggesting a different kind of PDF was advice
that could not help.

These tests pin the difference between three outcomes that used to look
alike:

* the read failed,
* the read succeeded and the document holds no invoice,
* the read failed on a document that *is* an invoice.
"""
import io

import pytest
from fpdf import FPDF

from app import contracts, ingest, llm

TARIFF_TEXT = (
    "Port of Houston Authority Tariff No. 15 January 1, 2025 Additional "
    "Rates, Rules, and Regulations Governing the Bayport Container Terminal"
)
VOUCHER_TEXT = (
    "1232.905-70 Payment documentation and process-form of invoice. The forms "
    "must be completed as required by figure 1 to this section, Instructions "
    "for Completing the SF 1034, and figure 2 to this section, Instructions "
    "for Completing the SF 1035."
)
INVOICE_TEXT = (
    "ACME TRUCKING LLC\nInvoice number: 12345\nInvoice date: 2026-03-11\n"
    "Bill to: Widgets Inc\nAmount due: 1,250.00"
)


def _pdf(text: str) -> bytes:
    """A small text-based PDF carrying `text`."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(190, 6, text)
    buffer = io.BytesIO()
    pdf.output(buffer)
    return buffer.getvalue()


@pytest.fixture
def provider(monkeypatch):
    """Stand in for the hosted model, with the answer it gave."""

    def _set(rows, provider_name="gemini:gemini-3.8-flash", error=None):
        monkeypatch.setattr(llm, "extract_invoice_pdf", lambda pages: rows)
        monkeypatch.setattr(llm, "LAST_PROVIDER", provider_name)
        monkeypatch.setattr(llm, "LAST_ERROR", error)

    return _set


def test_an_empty_answer_is_not_a_failed_read():
    """The two are different answers, and collapsing them lies to the reader."""
    assert llm.unwrap_rows([]) == []
    assert llm.unwrap_rows({"invoices": []}) == []
    assert llm.unwrap_rows(None) is None
    assert llm.unwrap_rows({"unexpected": "shape"}) is None


def test_a_document_with_no_invoice_is_named_for_what_it_is(provider):
    provider([])

    result = ingest.parse_upload("tariff.pdf", _pdf(TARIFF_TEXT))

    codes = [issue.code for issue in result.issues]
    assert codes == ["not_an_invoice"]
    message = result.issues[0].message
    assert "does not contain an invoice to audit" in message
    assert "published tariff or schedule of charges" in message
    # The words that decided it are shown, so the call can be checked.
    assert "Tariff No. 15" in message


def test_a_document_with_no_invoice_is_not_reported_as_a_failed_read(provider):
    provider([])

    result = ingest.parse_upload("tariff.pdf", _pdf(TARIFF_TEXT))

    issue = result.issues[0]
    assert "could not read" not in issue.message
    assert not any("could not read" in hint for hint in issue.hints)


def test_a_document_with_no_invoice_is_not_reported_as_a_scan(provider):
    """The text was readable; suggesting a different PDF cannot help."""
    provider([])

    result = ingest.parse_upload("tariff.pdf", _pdf(TARIFF_TEXT))

    assert not any("text-based PDF" in hint for hint in result.issues[0].hints)


def test_the_reader_is_told_where_to_take_the_document(provider):
    provider([])

    result = ingest.parse_upload("tariff.pdf", _pdf(TARIFF_TEXT))

    hints = result.issues[0].hints
    assert any("Contracts" in hint for hint in hints)
    assert any("invoice" in hint.lower() for hint in hints)


def test_the_provider_that_read_it_is_named(provider):
    provider([])

    result = ingest.parse_upload("tariff.pdf", _pdf(TARIFF_TEXT))

    assert any("gemini:gemini-3.8-flash" in note for note in result.notes)


def test_government_instructions_are_named_as_instructions(provider):
    provider([])

    result = ingest.parse_upload("instructions.pdf", _pdf(VOUCHER_TEXT))

    assert result.issues[0].code == "not_an_invoice"
    assert "instructions for completing a voucher form" in result.issues[0].message


def test_a_failed_read_is_still_reported_as_a_failed_read(provider):
    provider(None, error="OpenRouter (some/model) HTTP 429: rate limited")

    result = ingest.parse_upload("invoice.pdf", _pdf(INVOICE_TEXT))

    assert [issue.code for issue in result.issues] == ["pdf_not_extracted"]
    assert "rate limited" in result.issues[0].message


def test_a_failed_read_does_not_tell_someone_to_add_a_key_they_have(provider):
    provider(None, error="OpenRouter (some/model) HTTP 429: rate limited")

    result = ingest.parse_upload("invoice.pdf", _pdf(INVOICE_TEXT))

    assert not any(
        hint.startswith("Configure OPENROUTER_API_KEY") for hint in result.issues[0].hints
    )


def test_an_invoice_that_could_not_be_read_is_not_called_something_else(provider):
    """The document is an invoice, so a provider that found none has not read
    it properly. That is a failed read, not an answer."""
    provider([])

    result = ingest.parse_upload("invoice.pdf", _pdf(INVOICE_TEXT))

    assert [issue.code for issue in result.issues] == ["pdf_not_extracted"]
    assert "looks like an invoice" in result.issues[0].message


def test_the_contract_path_names_the_document_too():
    """The same document, read by the other reader, is explained the same way."""
    pages = [(1, TARIFF_TEXT)]

    terms = contracts.propose_terms(pages, "")

    assert terms["review_required"] is True
    assert terms["fuel_percent"] is None
    assert "published tariff or schedule of charges" in terms["summary"]


def test_an_unrecognised_document_is_not_named_as_something():
    pages = [(1, "Some notes about a shipment. It went on Tuesday.")]

    summary = contracts.propose_terms(pages, "")["summary"]

    assert "No fuel surcharge terms could be read" in summary
    assert "looks like" not in summary


# --------------------------------------------------------------------------
# The voucher that has been filled in
# --------------------------------------------------------------------------
#
# A completed SF 1034 is a bill. The FAR calls the form the "process-form
# of invoice" (FAR 1232.905-70(a)), and it claims money in quantity x unit
# price = amount. Refusing it would refuse the very document this app
# exists to audit.

COMPLETED_VOUCHER = (
    "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL\n"
    "VOUCHER NUMBER 834-2201-004\n"
    "DATE VOUCHER PREPARED 2026-03-11\n"
    "DATE INVOICE RECEIVED 2026-03-12\n"
    "ARTICLES OR SERVICES QUANTITY UNIT PRICE COST PER AMOUNT\n"
    "Freight, LTL, Chicago IL to Denver CO 2 1,850.00 1,850.00 3,700.00\n"
    "Fuel surcharge 8.5% 1,850.00 314.50 314.50\n"
    "GRAND TOTAL $4,014.50\n"
    "PAYEE'S NAME AND ADDRESS: FROST LOGISTICS LLC, Chicago IL\n"
)


def test_a_filled_in_voucher_is_audited(provider):
    provider(
        [
            {
                "reference": "834-2201-004",
                "carrier": "FROST LOGISTICS",
                "invoice_date": "2026-03-11",
                "billed_total": 4014.50,
                "linehaul": 3700.00,
                "fuel_amount": 314.50,
                "fuel_percent": 8.5,
                "fuel_stated": True,
                "lane": "Chicago-Denver",
                "source_page": 1,
            }
        ]
    )

    result = ingest.parse_upload("sf1034.pdf", _pdf(COMPLETED_VOUCHER))

    assert len(result.invoices) == 1
    assert result.invoices[0]["reference"] == "834-2201-004"
    assert result.invoices[0]["billed_total"] == 4014.50
    assert not result.issues


def test_a_filled_in_voucher_the_provider_could_not_read_is_a_failed_read(provider):
    """It holds an invoice, so a provider that found none has not read it.
    That is a failed read, not "there is no invoice here"."""
    provider([])

    result = ingest.parse_upload("sf1034.pdf", _pdf(COMPLETED_VOUCHER))

    assert [issue.code for issue in result.issues] == ["pdf_not_extracted"]
    assert "looks like an invoice" in result.issues[0].message


def test_a_filled_in_voucher_that_could_not_be_read_says_what_to_check(provider):
    """The generic advice -- "try a different file" -- is wrong here. The
    file is right and the read failed."""
    provider([])

    result = ingest.parse_upload("sf1034.pdf", _pdf(COMPLETED_VOUCHER))

    hints = result.issues[0].hints
    assert any("SF 1034" in hint for hint in hints)
    assert any("voucher number" in hint.lower() for hint in hints)


def test_a_blank_voucher_is_still_not_an_invoice(provider):
    """The other half of the same form."""
    provider([])

    result = ingest.parse_upload(
        "sf1034.pdf",
        _pdf(
            "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL\n"
            "VOUCHER NUMBER\nDATE VOUCHER PREPARED\nPAYEE'S NAME AND ADDRESS\n"
            "ARTICLES OR SERVICES QUANTITY UNIT PRICE COST PER AMOUNT\n"
            "=$ =$1.00\nStandard Form 1034 Revised October 1987\n"
        ),
    )

    assert [issue.code for issue in result.issues] == ["not_an_invoice"]
    assert any("completed SF 1034" in hint for hint in result.issues[0].hints)
