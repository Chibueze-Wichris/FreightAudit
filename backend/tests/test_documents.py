"""What the reader is holding.

An invoice reader is handed more than invoices. A marine terminal tariff, a
fuel surcharge programme, a federal supply schedule price list and a blank
government voucher all arrive at the same upload box.

The reader used to answer every one of them with the same sentence -- "PDF
text was readable but no invoice fields could be extracted" -- which reads as
a failure of the tool rather than a fact about the document. These tests pin
the naming, using the opening text of the real documents it has to survive.

The texts below are the opening lines of published US freight documents,
quoted so the classifier is tested against the words it will actually meet.
"""
import os

from app import documents

# The opening of each document, as it appears in the published file.
PORT_HOUSTON = (
    "Port of Houston Authority Tariff No. 15 January 1, 2025 Additional Rates, "
    "Rules, and Regulations Governing the Bayport Container Terminal "
    "EXECUTIVE OFFICES: 111 East Loop North - Houston, Texas 77029 USA"
)
NC_PORTS = (
    "2202 BURNETT BOULEVARD WILMINGTON, NC 28401 Marine Terminal Operator "
    "Schedule #1 (Terminal Tariff) CHARGES, RATES, RULES, AND REGULATIONS, "
    "GOVERNING DOCKAGE, WHARFAGE, HANDLING, STORAGE, HANDLING OF CONTAINERS "
    "and OTHER MISCELLANEOUS PORT SERVICES APPLICABLE AT THE PORT FACILITIES"
)
PORT_EVERGLADES = (
    "Port Everglades Terminal, LLC - Terminal Tariff Tariff: PORT EVERGLADES "
    "TERMINAL L.L.C. FMC Org Number: 019213 Tariff Number: 001 Title: PORT "
    "EVERGLADES TERMINAL L.L.C. Issue Date: 17NOV2004"
)
GSA_VOUCHER_FORM = (
    "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL VOUCHER "
    "NUMBER U.S. DEPARTMENT, BUREAU, OR ESTABLISHMENT AND LOCATION DATE "
    "VOUCHER PREPARED CONTRACT NUMBER AND DATE REQUISITION NUMBER AND DATE "
    "SCHEDULE NUMBER PAID BY DATE INVOICE RECEIVED DISCOUNT TERMS PAYEE'S "
    "ACCOUNT NUMBER GOVERNMENT B/L NUMBER SHIPPED FROM TO WEIGHT"
)
GSA_TRANSPORT_PRICE_LIST = (
    "GENERAL SERVICES ADMINISTRATION Federal Acquisition Service Authorized "
    "Federal Supply Schedule FSS Price List Online access to contract ordering "
    "information, terms and conditions, pricing, and the option to create an "
    "electronic delivery order are available through GSA Advantage!"
)
GSA_FOOD_PRICE_LIST = (
    "GENERAL SERVICES ADMINISTRATION FEDERAL ACQUISITION SERVICE AUTHORIZED "
    "FEDERAL SUPPLY SCHEDULE CATALOG/PRICE LIST Effective April 14, 2025 with "
    "Modification PS-0175 On-line access to contract ordering information, "
    "terms and conditions, up-to-date pricing"
)
FAR_VOUCHER_INSTRUCTIONS = (
    "1232.905-70 Payment documentation and process-form of invoice. (a) Under "
    "fixed-price contracts, the contracting officer shall require the "
    "contractor to submit an invoice or voucher on any form or format meeting "
    "FAR 32.905(b) requirements. (b) Under other than fixed-price contracts, "
    "the contracting officer shall require the contractor to submit the "
    "Standard Form (SF) 1034, Public Voucher for Purchases and Services Other "
    "Than Personal, and the SF 1035, Public Voucher for Purchases and "
    "Services Other Than Personal (Continuation Sheet), to request payments. "
    "The forms must be completed as required by figure 1 to this section, "
    "Instructions for Completing the SF 1034, and figure 2 to this section, "
    "Instructions for Completing the SF 1035."
)
CARGILL_ELEVATOR = (
    "CARGILL, INCORPORATED SCHEDULE OF CHARGES for TERRE HAUTE ELEVATOR "
    "Reserve, Louisiana (Terre Haute) INCLUDING CARGILL WESTWEGO ELEVATOR "
    "Westwego, Louisiana (Westwego) Licensed under the United States "
    "Warehouse Act 3-6646/9-4049/9-1370 TARIFF NO. TWENTY-THREE EFFECTIVE "
    "September 1, 2024"
)
WASHINGTON_UTC = (
    "Tariff No. 15-C (cancels Tariff No. 15-B) Rates, terms and conditions "
    "for the transportation of HOUSEHOLD GOODS between points in the state of "
    "Washington This tariff is established by Commission Order No. TV-072258 "
    "And Revised by Commission Orders No. TV-081462, TV-120835, TV-121197"
)
CANADIAN_FUEL_PROGRAM = (
    "FUEL SURCHARGE TARIFF 93000 ISSUED BY: Commercial Services Department "
    "13901 Sutton Park Drive South, Suite 270 Jacksonville, FL 32224 "
    "FUEL SURCHARGE TARIFF 93000 NAMING FUEL SURCHARGES ON LOCAL, "
    "PROPORTIONAL AND JOINT LINE RATES EFFECTIVE: March 26, 2026"
)
EVERGREEN_RATE_SHEET = (
    "Evergreen Line Service Contract Rate Sheet from ASIA to USA The rate "
    "sheet is applicable for the service contracts that have the "
    "corresponding note in the Rate Appendix to permit the application. "
    "Validity : AUG. 10, 2024 - AUG. 14, 2024"
)


def _classify(text: str) -> documents.Classification:
    return documents.classify(text)


def test_a_terminal_tariff_is_named_as_a_tariff():
    kind = _classify(PORT_HOUSTON)

    assert kind.kind == "tariff"
    assert kind.target == documents.TERMS
    assert not kind.is_invoice


def test_a_marine_terminal_schedule_is_named_as_a_tariff():
    assert _classify(NC_PORTS).kind == "tariff"


def test_a_terminal_tariff_with_a_number_is_named_as_a_tariff():
    assert _classify(PORT_EVERGLADES).kind == "tariff"


def test_a_warehouse_schedule_of_charges_is_named_as_a_tariff():
    assert _classify(CARGILL_ELEVATOR).kind == "tariff"


def test_an_ocean_rate_sheet_is_named_as_a_tariff():
    assert _classify(EVERGREEN_RATE_SHEET).kind == "tariff"


def test_a_fuel_surcharge_tariff_is_named_as_such():
    """It is a tariff, but the fuel surcharge is the whole subject of it."""
    kind = _classify(CANADIAN_FUEL_PROGRAM)

    assert kind.kind == "fuel_surcharge_tariff"
    assert kind.target == documents.TERMS


def test_a_blank_voucher_form_is_not_an_invoice():
    """A voucher is an invoice *shape* with nothing filled into it."""
    kind = _classify(GSA_VOUCHER_FORM)

    assert kind.kind == "federal_voucher_form"
    assert not kind.is_invoice


def test_government_instructions_for_a_voucher_are_not_a_voucher():
    """The instructions repeat the form's own captions, so the title decides."""
    kind = _classify(FAR_VOUCHER_INSTRUCTIONS)

    assert kind.kind == "federal_guidance"
    assert not kind.is_invoice


def test_a_federal_supply_schedule_price_list_is_named_as_such():
    assert _classify(GSA_TRANSPORT_PRICE_LIST).kind == "federal_price_list"
    assert _classify(GSA_FOOD_PRICE_LIST).kind == "federal_price_list"


def test_a_tariff_that_mentions_bills_of_lading_is_still_a_tariff():
    """A rules tariff talks about bills of lading; it is not one."""
    text = (
        "Tariff No. 15-C Rates, terms and conditions for the transportation "
        "of HOUSEHOLD GOODS between points in the state of Washington. "
        "Section 5 Bills of Lading. Shipper must tender a clean bill of "
        "lading. Consignee must be shown as the party to whom the freight "
        "is delivered. Freight collect and freight prepaid are not both "
        "accepted. PRO Number must be shown on the shipping paperwork."
    )

    assert _classify(text).kind == "tariff"


def test_an_invoice_is_named_as_an_invoice():
    kind = _classify(
        "ACME TRUCKING LLC  Invoice  Invoice number 12345  Invoice date "
        "2026-03-11  Bill to: Widgets Inc  Amount due 1,250.00  Remit to "
        "ACME TRUCKING"
    )

    assert kind.kind == "invoice"
    assert kind.is_invoice


def test_the_words_that_decided_it_are_shown():
    """A classification a reviewer cannot check is a classification they
    cannot correct."""
    kind = _classify(CANADIAN_FUEL_PROGRAM)

    assert kind.evidence
    assert "FUEL SURCHARGE TARIFF" in kind.evidence[0].upper()
    assert "the text says" in documents.evidence_phrase(kind)


def test_an_unrecognised_document_is_reported_as_unrecognised():
    """A guess dressed as a fact is worse than saying nothing."""
    kind = _classify("Some notes about a shipment. It went on Tuesday.")

    assert kind.kind == "unknown"
    assert not kind.is_invoice
    assert not kind.evidence


def test_empty_text_is_unrecognised():
    assert _classify("").kind == "unknown"
    assert _classify("   \n  ").kind == "unknown"


def test_the_advice_says_where_to_go_next():
    """The reader needs more than a diagnosis."""
    tariff = _classify(PORT_HOUSTON)
    hints = documents.advice(tariff)

    assert any("Contracts" in hint for hint in hints)
    assert any("invoice" in hint.lower() for hint in hints)


def test_an_invoice_gets_no_advice_about_the_wrong_document():
    """There is nothing to correct if the document is the right kind."""
    invoice = _classify("Invoice number 12345 Bill to Widgets Amount due 10.00")

    assert documents.advice(invoice) == []


# The two rate-sheet documents kept in the repository, read as files rather
# than as quoted text. They are here because the quoted tests above can drift
# from the documents; these cannot.
def test_the_committed_ocean_tariff_is_named_as_a_tariff():
    from pypdf import PdfReader

    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "fixtures", "rate-sheets", "evergreen.pdf"
    )
    pages = [
        (index, page.extract_text() or "")
        for index, page in enumerate(PdfReader(path).pages, start=1)
    ]

    assert documents.classify(pages).kind == "tariff"


def test_the_committed_ocean_rate_sheet_is_named_as_a_rate_sheet():
    """This one states no title at all. It is a table of ports and prices,
    and it is recognised by the shape of that table."""
    from pypdf import PdfReader

    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "fixtures", "rate-sheets", "hls.pdf"
    )
    pages = [
        (index, page.extract_text() or "")
        for index, page in enumerate(PdfReader(path).pages, start=1)
    ]

    kind = documents.classify(pages)

    assert kind.kind == "ocean_rate_sheet"
    assert kind.target == documents.TERMS
    assert not kind.is_invoice


def test_a_rate_sheet_that_states_no_title_is_still_a_rate_sheet():
    """Spot rate sheets are spreadsheets of ports and prices. They announce
    nothing, and are recognised by the shape of their table."""
    kind = _classify(
        "REGULAR SVC Carrier POL POD 40HQ Validity YML ALL BASE PORT USWC 1450 "
        "Dec 01 till Dec 07 40NOR SPECIAL RATE - Subject to equipment available"
    )

    assert kind.kind == "ocean_rate_sheet"
    assert kind.target == documents.TERMS


def test_a_bill_of_lading_with_a_rate_sheet_table_is_still_a_bill_of_lading():
    """Both documents carry ports and container sizes. The one that says it
    is a bill of lading is the one that is."""
    kind = _classify(
        "BILL OF LADING Shipper: ACME Consignee: Widgets POL: Shanghai "
        "POD: Long Beach Container: 40HQ regular svc PRO number 1234 "
        "freight collect"
    )

    assert kind.kind == "bill_of_lading"


def test_an_invoice_that_quotes_a_lane_is_still_an_invoice():
    """An ocean invoice names its ports and container size too. It is the
    kind of document the app exists to audit, so it must not be swept up
    with the rate sheets."""
    kind = _classify(
        "FROST LOGISTICS\nInvoice number INV-88\nInvoice date 2026-03-11\n"
        "Bill to: Widgets Inc\nAmount due: 3,400.00\nPOL Shanghai POD Long "
        "Beach 40HQ"
    )

    assert kind.kind == "invoice"
    assert kind.is_invoice


def test_an_invoice_is_still_an_invoice_when_its_fields_are_far_down():
    """The title region is only the first page and a half. A long invoice
    puts its number further down, and the scoring pass has to find it."""
    filler = "line item description " * 200

    kind = _classify(
        f"FROST LOGISTICS\n{filler}\nInvoice number INV-9\nBill to Widgets\n"
        "Amount due 1,000.00\nPOL Shanghai POD Long Beach 40HQ"
    )

    assert kind.kind == "invoice"


# --------------------------------------------------------------------------
# The voucher: blank, or filled in
# --------------------------------------------------------------------------
#
# A completed SF 1034 is a bill. The FAR calls the form the "process-form
# of invoice" (FAR 1232.905-70(a)), and a filled-in one claims money in
# quantity x unit price = amount. A freight audit is exactly what it is
# for. A blank one is a form with nothing on it, and there is nothing to
# audit.
#
# The two carry the same captions, so the form cannot be told apart by its
# title. What tells them apart is a figure the payee put there.

VOUCHER_FIXTURES = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "fixtures", "vouchers"
)


def _pages(path: str) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    return [
        (index, page.extract_text() or "")
        for index, page in enumerate(PdfReader(path).pages, start=1)
    ]


def test_the_blank_voucher_is_not_an_invoice():
    """Read from the real published form, not from a transcription of it."""
    kind = documents.classify(
        _pages(os.path.join(VOUCHER_FIXTURES, "sf1034-blank.pdf"))
    )

    assert kind.kind == "federal_voucher_form"
    assert not kind.is_invoice
    assert kind.target == documents.NONE


def test_the_form_s_own_printed_figures_do_not_count_as_a_filled_in_voucher():
    """The blank form prints "$1.00" beside two equals signs, and its
    revision date. Those are the form's, not the payee's."""
    kind = documents.classify(
        "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL\n"
        "VOUCHER NUMBER\nDATE VOUCHER PREPARED\n"
        "PAYMENT: APPROVED FOR EXCHANGE RATE\n=$ =$1.00\n"
        "Standard Form 1034 Revised October 1987\n"
    )

    assert kind.kind == "federal_voucher_form"
    assert not kind.is_invoice


def test_a_filled_in_voucher_is_an_invoice():
    """This is the case the reader has to get right, because it is the
    difference between auditing a bill and refusing it."""
    kind = _classify(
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

    assert kind.kind == "completed_voucher"
    assert kind.is_invoice
    assert kind.target == documents.INVOICE


def test_a_filled_in_voucher_shows_the_figures_that_proved_it():
    kind = _classify(
        "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL\n"
        "VOUCHER NUMBER 834-2201-004\n"
        "GRAND TOTAL $4,014.50\n"
    )

    assert kind.evidence
    assert "4,014.50" in " ".join(kind.evidence)


def test_a_voucher_with_only_a_date_is_still_filled_in():
    """Some vouchers are completed by hand and the figures land elsewhere."""
    kind = _classify(
        "PUBLIC VOUCHER FOR PURCHASES AND SERVICES OTHER THAN PERSONAL\n"
        "DATE VOUCHER PREPARED 03/11/2026\n"
    )

    assert kind.kind == "completed_voucher"


def test_the_instructions_for_the_voucher_are_not_a_voucher():
    """Read from the real published document."""
    kind = documents.classify(
        _pages(os.path.join(VOUCHER_FIXTURES, "sf1034-instructions.pdf"))
    )

    assert kind.kind == "federal_guidance"
    assert not kind.is_invoice


def test_the_blanks_advice_says_what_to_upload():
    kind = documents.classify(
        _pages(os.path.join(VOUCHER_FIXTURES, "sf1034-blank.pdf"))
    )
    hints = documents.advice(kind)

    assert any("completed SF 1034" in hint for hint in hints)


def test_the_instructions_advice_says_what_to_upload():
    kind = documents.classify(
        _pages(os.path.join(VOUCHER_FIXTURES, "sf1034-instructions.pdf"))
    )
    hints = documents.advice(kind)

    assert any("completed SF 1034" in hint for hint in hints)
