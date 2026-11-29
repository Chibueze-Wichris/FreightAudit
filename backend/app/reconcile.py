"""Explain how a billed total is made up, from the document's own numbers.

A preview that shows "$2,025.00 linehaul, $0.00 fuel, $2,116.13 total" asks
the reviewer to trust an arithmetic they cannot see. The document actually
says: items $2,025.00, less a 5% discount ($101.25), giving a subtotal of
$1,923.75, plus 10% VAT ($192.38), giving $2,116.13. Those components add
up, and a reviewer can check them at a glance.

So this module builds that bridge from what the document states, and then
checks that it reconciles. When it does not, it says so instead of adjusting
a component until the arithmetic works -- a bridge that only adds up because
a number was moved is worse than no bridge at all.

Rounding follows the spreadsheet rule (halves go up), which is what makes the
components add up exactly: 10% of $1,923.75 is $192.375, displayed as
$192.38, and $1,923.75 + $192.38 = $2,116.13 -- the total the workbook shows.
"""
from __future__ import annotations

from .fields import round_money

# Two amounts this close are the same amount. A cent is the smallest
# difference a reviewer can see.
TOLERANCE = 0.01


def build_bridge(
    items_total: float | None,
    subtotal: float | None,
    discount_rate: float | None,
    tax_rate: float | None,
    total: float | None,
    linehaul: float | None = None,
    tax_label: str = "Tax",
    evidence: dict[str, str] | None = None,
) -> dict | None:
    """Build the component bridge from the document's stated amounts.

    `items_total` is the sum of the invoice's line items, `subtotal` and
    `total` are the amounts the document itself states, and the rates are the
    percentages it states. Returns `None` when the document states too little
    to bridge (a total-only invoice has nothing to reconcile).

    `evidence` maps a line's `kind` to the cell it was read from, so a
    reviewer can open the source and check the number rather than take the
    bridge on trust.

    The result is:

        {
          "lines": [{"label": ..., "amount": ..., "kind": ..., "source": ...}, ...],
          "total": 2116.13,
          "reconciles": True,
          "notes": [...],
        }

    The `kind` tells the reader how to treat a line: `items`, `discount` and
    `tax` are additions to the total, `subtotal` is a checkpoint, and `other`
    is an amount the document does not itemise.
    """
    if total in (None, 0.0):
        return None

    evidence = evidence or {}
    gross = round_money(items_total) if items_total not in (None, 0.0) else None
    stated_subtotal = round_money(subtotal) if subtotal not in (None, 0.0) else None
    if gross is None and stated_subtotal is None:
        return None  # a total on its own: there is nothing to reconcile

    lines: list[dict] = []
    notes: list[str] = []
    added = 0.0  # the sum of the lines that are additions to the total
    explained = True  # does every part of the total have a stated cause?

    def line(label: str, amount: float, kind: str) -> dict:
        entry = {"label": label, "amount": amount, "kind": kind}
        source = evidence.get(kind)
        if source:
            entry["source"] = source
        return entry

    if gross is not None:
        label = "Freight line items" if linehaul is not None and gross == round_money(linehaul) else "Line items"
        lines.append(line(label, gross, "items"))
        added += gross

    discounted = gross
    if discount_rate and gross is not None:
        discount = round_money(gross * discount_rate / 100)
        lines.append(
            line(f"Discount ({discount_rate:g}%)", -discount, "discount")
        )
        added -= discount
        discounted = round_money(gross - discount)

    if stated_subtotal is not None:
        lines.append(line("Subtotal", stated_subtotal, "subtotal"))
        if discounted is not None and abs(stated_subtotal - discounted) > TOLERANCE:
            explained = False
            notes.append(
                f"The stated subtotal ({stated_subtotal:,.2f}) does not match the line items less "
                f"the discount ({discounted:,.2f})."
            )

    # A tax line is shown only when the arithmetic supports it. The tax may be
    # charged on the subtotal or on the gross line items; whichever makes the
    # document's own total add up is the one it uses.
    tax_line = None
    if tax_rate:
        for basis_label, basis in (("subtotal", stated_subtotal), ("line items", gross)):
            if basis is None:
                continue
            tax = round_money(basis * tax_rate / 100)
            if abs(round_money(total - (added + tax))) <= TOLERANCE:
                tax_line = (basis_label, tax)
                break
        if tax_line is not None:
            basis_label, tax = tax_line
            where = "the subtotal" if basis_label == "subtotal" else "the line items"
            lines.append(
                line(f"{tax_label} ({tax_rate:g}% of {where})", tax, "tax")
            )
            added += tax
        else:
            explained = False
            notes.append(
                f"The stated {tax_rate:g}% tax does not reconcile with the billed total, so it is "
                "not shown as a separate line."
            )

    residual = round_money(total - added)
    if abs(residual) > TOLERANCE:
        # The residual is shown so the visible components still add up to the
        # visible total, but it is labelled as unexplained and it stops the
        # bridge from claiming to reconcile.
        lines.append(
            line("Other charges (not itemised)", residual, "other")
        )
        added = round_money(total)
        explained = False
        notes.append(
            f"{residual:,.2f} of the billed total is not explained by the line items, the "
            "discount, or the tax."
        )

    # The authoritative total comes last: it is what the components have to
    # add up to, and it is the number the carrier actually billed.
    lines.append(line("Billed total", round_money(total), "total"))

    return {
        "lines": lines,
        "total": round_money(total),
        "reconciles": explained and abs(round_money(added - total)) <= TOLERANCE,
        "notes": notes,
    }
