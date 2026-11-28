"""Unit tests for the local formula evaluator.

Invoice templates compute their own totals. `openpyxl` only returns a value for
a formula cell when the workbook also stores a cached result, which a
generated template does not. These tests pin the subset that is evaluated, and
the boundary beyond which nothing is guessed.
"""
import pytest

from app.formulas import FormulaBook, _Parser


def book(**cells) -> FormulaBook:
    """Build a one-sheet book: `book(a1=1, b2="=A1*2")`."""
    b = FormulaBook()
    for ref, value in cells.items():
        column = ord(ref[0].upper()) - 65
        row = int(ref[1:]) - 1
        if isinstance(value, str) and value.startswith("="):
            b.formulas[("Sheet1", row, column)] = value
        else:
            b.values[("Sheet1", row, column)] = value
    return b


def evaluate(formula: str, **cells) -> float | None:
    b = book(**cells)
    b.formulas[("Sheet1", 0, 0)] = formula
    return b.numeric("Sheet1", 0, 0)


def test_arithmetic_and_parentheses():
    assert evaluate("=1000+250") == 1250
    assert evaluate("=2*(3+4)") == 14
    assert evaluate("=1000+250-100") == 1150
    assert evaluate("=-50+10") == -40
    assert evaluate("=1000/4") == 250


def test_cell_references_including_a_formula_cell():
    b = book(a1=1800, b1="=A1*2")
    assert b.numeric("Sheet1", 0, 1) == 3600


def test_ranges_and_functions():
    b = book(a1=100, a2=250, a3=650)
    b.formulas[("Sheet1", 0, 1)] = "=SUM(A1:A3)"
    b.formulas[("Sheet1", 1, 1)] = "=MAX(A1:A3)"
    b.formulas[("Sheet1", 2, 1)] = "=AVERAGE(A1:A3)"
    assert b.numeric("Sheet1", 0, 1) == 1000
    assert b.numeric("Sheet1", 1, 1) == 650
    assert b.numeric("Sheet1", 2, 1) == 1000 / 3


def test_a_formula_that_refers_to_another_formula_cell():
    b = book(a1=2, b1=3, c1="=A1*B1", d1="=C1*10")
    assert b.numeric("Sheet1", 0, 2) == 6
    assert b.numeric("Sheet1", 0, 3) == 60


def test_unsupported_formulas_resolve_to_nothing_and_are_reported():
    b = book(a1="VLOOKUP")
    b.formulas[("Sheet1", 0, 1)] = "=VLOOKUP(A1,Sheet2!A:B,2,FALSE)"
    assert b.numeric("Sheet1", 0, 1) is None
    assert b.unevaluated, "an unreadable formula must be reported, not guessed"


def test_a_cyclic_reference_does_not_hang():
    b = FormulaBook()
    b.formulas[("Sheet1", 0, 0)] = "=A2"
    b.formulas[("Sheet1", 1, 0)] = "=A1"
    assert b.numeric("Sheet1", 0, 0) is None


def test_division_by_zero_is_reported_not_raised():
    b = book(a1=0)
    b.formulas[("Sheet1", 0, 1)] = "=1/A1"
    assert b.numeric("Sheet1", 0, 1) is None
    assert b.unevaluated


def test_an_empty_formula_is_not_an_error():
    b = FormulaBook()
    b.formulas[("Sheet1", 0, 0)] = "="
    assert b.numeric("Sheet1", 0, 0) is None


def test_the_parser_refuses_anything_outside_the_whitelist():
    """The grammar is a whitelist; there is no `eval` behind it."""
    b = book()
    with pytest.raises(Exception):
        _Parser("=SUM(", b, "Sheet1").parse()
    with pytest.raises(Exception):
        _Parser("=__import__('os')", b, "Sheet1").parse()
    with pytest.raises(Exception):
        _Parser("=A1 A2", b, "Sheet1").parse()
