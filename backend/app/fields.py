"""Field-level coercion for invoice ingestion.

Invoice files disagree about almost everything: currency symbols, thousands
separators (`1,250` vs `1.250`), accounting negatives (`(75.50)`), percent
suffixes, Excel serial dates, native datetimes, and at least six date orders.
This module hides all of that behind four functions so the parser never
contains a format special case.

Design rule: **no coercion ever invents a value.** A field that cannot be read
returns `None`; the caller decides whether that is a blocking problem (a
missing total) or an expected gap (a missing lane).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

# Amount parsing ------------------------------------------------------------

_CURRENCY_CHARS = "$€£¥₦₹"
# Only these tokens may be stripped from a money string. Stripping any letters
# would turn an invoice number such as "FR-9" into the amount -9.00.
_CURRENCY_CODES = r"(?:USD|NGN|EUR|GBP|CAD|AUD|KES|ZAR|GHS|CNY|JPY|INR|N|R|US\$)"
_EMPTY_TOKENS = {"", "-", "--", "—", "n/a", "na", "none", "null", "nil", "tbd", "unknown"}


def parse_amount(value) -> float | None:
    """Parse a monetary value, or return None if it is not one.

    Accepts ints, floats, Decimal, numeric strings, `$1,250.00`, `1.250,00`,
    `1 250,00`, `(75.50)` (negative), `250.00 USD`, `-1,200`, `25%` -> 25.0.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip().replace("\u00a0", " ").replace("\u2212", "-")
    if text.lower() in _EMPTY_TOKENS:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1].strip()

    text = text.replace("%", "").strip()
    for ch in _CURRENCY_CHARS:
        text = text.replace(ch, "")
    text = text.strip()
    # Tolerate a short currency code next to the number ("USD 1,250", "N25,000"),
    # but reject anything wordier: "Fuel surcharge 25%" must not parse as 25.
    text = re.sub(rf"^{_CURRENCY_CODES}\s*", "", text, flags=re.I)
    text = re.sub(rf"\s*{_CURRENCY_CODES}$", "", text, flags=re.I)
    if re.search(r"[A-Za-z]", text):
        return None
    text = text.replace(" ", "")
    if not text:
        return None

    if text.startswith("-"):
        negative, text = True, text[1:]
    elif text.startswith("+"):
        text = text[1:]

    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):  # 1.250,00 -> European
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = _resolve_commas(text)

    if not re.fullmatch(r"\d+(\.\d+)?|\.\d+", text):
        return None
    number = float(text)
    return -number if negative else number


def normalise(value: float | Decimal | int | str) -> Decimal:
    """The value as a spreadsheet would hold it: 15 significant digits.

    A spreadsheet works with 15 significant digits and no more, so anything
    beyond that is noise from binary floating point. `2025 * 0.95 * 1.10`
    lands on 2116.1249999999995 in binary floating point, which rounds down to
    2116.12 and makes a correct invoice look wrong by a cent.
    """
    try:
        if isinstance(value, Decimal):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return Decimal(f"{float(value):.15g}")
        return Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return Decimal(0)


def round_half_up(value: float | Decimal | int | str, places: int = 2) -> float:
    """Round to `places` decimals the way a spreadsheet does: halves go up.

    Python's built-in `round()` uses banker's rounding, so `round(2116.125, 2)`
    is 2116.12 while Excel's `ROUND(2116.125, 2)` is 2116.13. An invoice total
    read from a workbook must match the number the workbook's author saw, so
    every money value we derive uses half-up rounding here.

    The value is first normalised to the 15 significant digits a spreadsheet
    works with, which removes the binary float noise that would otherwise tip
    an exact half (2025 * 0.95 * 1.10 lands on 2116.1249999999995 in binary
    floating point) down the wrong way.
    """
    number = normalise(value)
    try:
        return float(number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return float(number)


def round_money(value: float | Decimal | int | str) -> float:
    """Round a monetary value to cents, spreadsheet style. See `round_half_up`."""
    return round_half_up(value, 2)


def _resolve_commas(text: str) -> str:
    """Decide whether commas in `text` are thousands separators or a decimal mark."""
    parts = text.split(",")
    if len(parts) > 2:  # 1,234,567
        return text.replace(",", "")
    whole, frac = parts
    if len(frac) == 3 and whole and whole.isdigit() and len(whole) <= 3:
        return text.replace(",", "")  # 1,250
    if frac.isdigit():  # 1250,50
        return f"{whole}.{frac}"
    return text.replace(",", "")


def parse_percent(value) -> float | None:
    """Parse a surcharge percentage. `25%`, `0.25`, `25` all mean 25 percent."""
    amount = parse_amount(value)
    if amount is None:
        return None
    if isinstance(value, str) and "%" in value:
        return amount
    # A bare fraction such as 0.25 is a ratio, not a percent.
    if isinstance(value, (int, float)) and 0 < value < 1:
        return round(value * 100, 4)
    return amount


# Date parsing --------------------------------------------------------------

_SEPARATORS = re.compile(r"[-/.\s]+")
_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1
    )
}


def parse_date(value, day_first: bool | None = None) -> tuple[str | None, bool]:
    """Return `(iso_date, ambiguous)` for a date-ish value.

    `ambiguous` is True when the text could be read day-first or month-first
    (e.g. `02/11/2026`). The value is parsed day-first, which is the convention
    in this workspace's locale; the caller surfaces a warning so a reviewer can
    correct it rather than silently trusting the guess.

    `day_first` is what the document itself says about its own dates: `False`
    when the document writes them month-first, which is how US invoices are
    written. It only matters for a date that is ambiguous on its own.
    """
    if value is None or isinstance(value, bool):
        return None, False
    if isinstance(value, datetime):
        return value.date().isoformat(), False
    if isinstance(value, date):
        return value.isoformat(), False
    if isinstance(value, (int, float)):  # Excel serial day count
        serial = _from_excel_serial(float(value))
        return (serial, False) if serial else (None, False)

    text = str(value).strip()
    if not text or text.lower() in _EMPTY_TOKENS:
        return None, False
    # Drop a trailing time ("2026-11-14 09:30" / "2026-11-14T09:30Z") but never
    # split a space-separated date ("14 Nov 2026") at its first space.
    text = re.sub(r"[T ]\d{1,2}:\d{2}(:\d{2})?(\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$", "", text)

    iso = _parse_iso(text)
    if iso:
        return iso, False
    named = _parse_named_month(text)
    if named:
        return named, False
    return _parse_numeric(text, day_first)


def date_order(values) -> bool | None:
    """Whether the numeric dates in a document read month-first or day-first.

    A date like `03/11/2026` cannot be resolved on its own. The document can
    usually resolve it: a date whose first number is above 12 can only be
    month-first, and a date whose second number is above 12 can only be
    day-first. US invoices write their dates month-first.

    Returns `True` for month-first, `False` for day-first, and `None` when
    the document does not say.
    """
    month_first = False
    day_first = False
    for value in values:
        text = str(value or "").strip()
        parts = [part for part in _SEPARATORS.split(text) if part]
        if len(parts) != 3 or not all(part.isdigit() for part in parts):
            continue
        if len(parts[0]) == 4:
            continue
        first, second = int(parts[0]), int(parts[1])
        if first > 12 and second <= 12:
            month_first = True
        elif second > 12 and first <= 12:
            day_first = True
    if month_first and not day_first:
        return True
    if day_first and not month_first:
        return False
    return None



def _parse_iso(text: str) -> str | None:
    match = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if not match:
        return None
    year, month, day = (int(g) for g in match.groups())
    return _iso(year, month, day)


def _parse_named_month(text: str) -> str | None:
    match = re.fullmatch(
        r"(\d{1,2})[\s-]*([A-Za-z]{3,9})[\s,-]*(\d{2,4})", text
    ) or re.fullmatch(
        r"([A-Za-z]{3,9})[\.\s-]*(\d{1,2})[,\s-]*(\d{2,4})", text
    )
    if not match:
        return None
    groups = match.groups()
    if groups[0].isdigit():
        day, month_name, year = groups[0], groups[1], groups[2]
    else:
        month_name, day, year = groups
    month = _MONTHS.get(month_name[:3].lower())
    if not month:
        return None
    return _iso(_full_year(int(year)), month, int(day))


def _parse_numeric(text: str, day_first: bool | None = None) -> tuple[str | None, bool]:
    parts = [p for p in _SEPARATORS.split(text) if p]
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None, False
    first, second, third = (int(p) for p in parts)
    if len(parts[0]) == 4:  # tolerate YYYY/MM/DD as well as YYYY-MM-DD
        return _iso(first, second, third), False
    year = _full_year(third)
    if first > 12 and second <= 12:
        iso = _iso(year, second, first)
        return iso, iso is None
    if second > 12 and first <= 12:
        iso = _iso(year, first, second)
        return iso, iso is None
    if day_first is False:
        # The document writes its dates month-first.
        return _iso(year, first, second), True
    return _iso(year, second, first), True  # day-first by locale; caller warns


def _full_year(year: int) -> int:
    if year >= 100:
        return year
    return 2000 + year if year < 70 else 1900 + year


def _iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _from_excel_serial(serial: float) -> str | None:
    if not 20000 <= serial <= 80000:  # outside Excel's plausible window
        return None
    try:
        return (date(1899, 12, 30) + timedelta(days=int(serial))).isoformat()
    except (OverflowError, ValueError):
        return None


# Text helpers --------------------------------------------------------------


def cell_text(value) -> str:
    """Render a cell as trimmed text without turning None into 'None'."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def carrier_key(value) -> str:
    """Identity of a carrier for matching a contract to an invoice.

    Invoice files write "NORTHSTAR FREIGHT", "Northstar Freight ", and
    "Northstar Freight, Inc." for the same carrier. Exact string comparison
    silently found no contract, so the fuel check was skipped and the invoice
    looked clean. Legal suffixes and punctuation are dropped here so
    `main.run_audit` matches on intent rather than typography.
    """
    text = header_key(value)
    for suffix in ("_inc", "_llc", "_ltd", "_limited", "_corp", "_corporation", "_co", "_plc", "_gmbh"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return re.sub(r"_+", "_", text).strip("_")


def header_key(value) -> str:
    """Normalise a header or label to `snake_case` for alias lookup."""
    text = cell_text(value).lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def split_label(text) -> tuple[str | None, str | None]:
    """Split a cell that carries a label, and sometimes its value too.

    Returns `(label, inline_value)`:

    * "INVOICE DATE:"      -> ("INVOICE DATE", None) -- the value is beside it
    * "Recipient Name: X"  -> ("Recipient Name", "X") -- the value is inside it
    * "Invoice No"         -> (None, None) -- a plain label cell
    * "789 Pine Avenue"    -> (None, None) -- not a label at all

    A colon that is not a label separator ("12:30") is left alone: the label
    part must still read as words.
    """
    if not text:
        return None, None
    stripped = text.strip()
    if stripped.endswith(":"):
        label = stripped[:-1].strip()
        return (label or None), None
    if ":" in stripped:
        label, _, value = stripped.partition(":")
        label = label.strip()
        value = value.strip()
        if label and re.search(r"[A-Za-z]{2,}", label):
            return label, (value or None)
    return None, None
