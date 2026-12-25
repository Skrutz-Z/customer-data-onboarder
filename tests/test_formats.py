from datetime import date
from decimal import Decimal

import pytest

from onboarder.formats import candidate_parsers, infer_format, try_parse
from onboarder.schema import Field

DATE = Field("d", "date")
MONEY = Field("m", "decimal")


def test_one_clear_date_settles_the_whole_column():
    guess = infer_format(["03/04/2026", "05/06/2026", "25/04/2026"], DATE)
    assert (guess.format, guess.ambiguous, guess.fit) == ("dmy", False, 1.0)
    assert infer_format(["03/04/2026", "04/25/2026"], DATE).format == "mdy"


def test_undecidable_dates_are_reported_not_guessed():
    guess = infer_format(["03/04/2026", "05/06/2026"], DATE)
    assert guess.ambiguous
    assert guess.example == "03/04/2026"


def test_dates_with_equal_day_and_month_are_not_ambiguous():
    assert not infer_format(["04/04/2026", "2026-05-06"], DATE).ambiguous


@pytest.mark.parametrize(
    "text",
    ["2026-04-03", "20260403", "2026-04-03T10:00:00Z", "3 Apr 2026", "03-Apr-26", "April 3, 2026"],
)
def test_unambiguous_dates_parse_the_same_in_both_orders(text):
    parsers = candidate_parsers(DATE)
    assert parsers["dmy"](text) == parsers["mdy"](text) == date(2026, 4, 3)


def test_impossible_date_is_rejected():
    assert try_parse(candidate_parsers(DATE)["dmy"], "31/02/2026") is None


@pytest.mark.parametrize(
    ("style", "text", "expected"),
    [
        ("1,234.50", "$1,234.50", "1234.50"),
        ("1,234.50", "(80.50)", "-80.50"),
        ("1,234.50", "12-", "-12"),
        ("1.234,50", "1.234,50 €", "1234.50"),
        ("1.234,50", "-0,5", "-0.5"),
    ],
)
def test_decimals(style, text, expected):
    assert candidate_parsers(MONEY)[style](text) == Decimal(expected)


def test_decimal_style_must_fit_the_grouping():
    assert try_parse(candidate_parsers(MONEY)["1.234,50"], "12.50") is None
    assert infer_format(["1.234", "5.678"], MONEY).ambiguous
    assert infer_format(["1.234", "5.678", "9,5"], MONEY).format == "1.234,50"


def test_enum_phone_and_boolean():
    plan = candidate_parsers(Field("p", "enum", values=("Pay As You Go",)))["default"]
    assert plan("PAY-AS-YOU-GO") == "Pay As You Go"
    phone = candidate_parsers(Field("p", "phone"))["default"]
    assert phone("+44 20 7946 0001") == "+442079460001"
    assert try_parse(phone, "1234567") is None
    assert candidate_parsers(Field("b", "boolean"))["default"]("Y") is True
