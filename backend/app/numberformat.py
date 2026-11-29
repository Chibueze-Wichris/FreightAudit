"""Render a spreadsheet cell the way Excel displays it.

A workbook does not store what a cell *shows*: it stores a number plus a number
format. `2116.125` shown with `$#,##0.00` is displayed as `$2,116.13`, and
`0.05` shown with `0.0%` is displayed as `5.0%`. Reading a workbook without its
formats therefore reads numbers the author never saw, and two real invoices
were misread that way:

* a total of $2,116.13 became $2,116.12, because the stored value 2116.125
  was rounded with Python's banker's rounding instead of the half-up rule
  every spreadsheet uses; and
* a 5% discount rate became 0.05%, because the stored fraction 0.05 was read
  as if it were already a percentage.

So the formats are read alongside the values, and the cell text is rendered
the way Excel would render it. `formulas.py` evaluates formula cells locally;
this module decides what the result of that evaluation *looks like*.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .fields import cell_text, round_half_up as _round_half_up

_CURRENCY_CHARS = "$€£¥₦₹₽₩"
# Characters that are part of the numeric skeleton of a format.
_NUMERIC_CHARS = "0#?,.%"

_BRACKETED = re.compile(r"\[[^\]]*\]")
_QUOTED = re.compile(r'"[^"]*"')


def round_half_up(value: float | int | Decimal, places: int = 2) -> Decimal:
    """Round to `places` decimals the way a spreadsheet does: halves go up.

    Python's `round()` uses banker's rounding, so `round(2116.125, 2)` is
    2116.12 while Excel's `ROUND(2116.125, 2)` is 2116.13. The value is first
    normalised to Excel's 15 significant digits, which removes the binary
    float noise that otherwise tips an exact half down the wrong way.
    """
    return Decimal(str(_round_half_up(value, places)))


def display_text(value, number_format: str | None = None) -> str:
    """The text Excel would show in a cell holding `value` with `number_format`."""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return cell_text(value)

    section = _section_for(value, number_format)
    if section is None:
        return _general_text(value)
    if "@" in section:  # a text placeholder: the number is shown as text
        return _general_text(value)

    cleaned = _BRACKETED.sub("", section)
    cleaned = _QUOTED.sub("", cleaned)

    is_percent = "%" in cleaned
    core = "".join(ch for ch in cleaned if ch in _NUMERIC_CHARS)
    if not any(ch in core for ch in "0#?"):
        return _general_text(value)

    if "." in core:
        whole, _, fraction = core.partition(".")
        decimals = sum(1 for ch in fraction if ch in "0#?")
    else:
        whole, decimals = core, 0
    use_thousands = "," in whole

    amount = Decimal(str(value))
    if is_percent:
        amount = amount * 100
    amount = round_half_up(amount, decimals)

    text = f"{amount:,.{decimals}f}" if use_thousands else f"{amount:.{decimals}f}"
    if is_percent:
        text += "%"

    prefix, suffix = _affixes(section)
    if value < 0 and section is not None and _is_negative_section(section):
        text = f"({text})"
    else:
        text = f"-{text}" if amount < 0 else text
    return f"{prefix}{text}{suffix}".strip()


def _section_for(value, number_format: str | None) -> str | None:
    """The format section that applies to this value (positive;negative;zero)."""
    if not number_format or number_format.strip().lower() == "general":
        return None
    sections = number_format.split(";")
    if value < 0 and len(sections) > 1:
        return sections[1]
    if not value and len(sections) > 2:
        return sections[2]
    return sections[0]


def _is_negative_section(section: str) -> bool:
    return "(" in section and ")" in section


def _affixes(section: str) -> tuple[str, str]:
    """The literal text before and after the number in a format section.

    A quoted literal is part of the text: `"$"#,##0.00` shows a dollar sign.
    The quotes are removed but the characters they protect are kept, because
    stripping them would drop the currency symbol from every invoice.
    """
    cleaned = _BRACKETED.sub("", section)
    cleaned = _QUOTED.sub(lambda match: match.group(0)[1:-1], cleaned)
    first = next((i for i, ch in enumerate(cleaned) if ch in "0#?"), len(cleaned))
    last = max((i for i, ch in enumerate(cleaned) if ch in "0#?"), default=0)
    prefix = cleaned[:first].strip()
    suffix = cleaned[last + 1 :].strip()
    prefix = prefix.replace("%", "").strip()
    suffix = suffix.replace("%", "").strip()
    return prefix, suffix


def _general_text(value: float | int | Decimal) -> str:
    """How a cell with the General format shows a number."""
    number = float(value)
    if number.is_integer() and abs(number) < 1e15:
        return str(int(number))
    text = repr(number)
    if "e" in text or "E" in text:
        try:
            text = format(Decimal(text), "f")
        except InvalidOperation:
            pass
    return text
