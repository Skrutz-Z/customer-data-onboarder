"""Parse values using one format per column, and say so when the format is ambiguous.

'03/04/2026' is a valid date in two conventions. Parsing cell by cell hides that, because each cell
looks fine on its own. Here the whole column is evidence: a single '25/04/2026' settles the order
for every row, and a column with no such value is reported as ambiguous.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from .schema import Field

NULLS = frozenset({"", "-", "--", "n/a", "na", "null", "none", "nil", "#n/a", "nan"})
TRUE = frozenset({"yes", "y", "true", "t", "1", "active", "enabled", "on"})
FALSE = frozenset({"no", "n", "false", "f", "0", "inactive", "disabled", "off"})
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()

Parser = Callable[[str], Any]


def is_null(value: str) -> bool:
    return value.strip().lower() in NULLS


def _year(text: str) -> int:
    return int(text) + 2000 if len(text) == 2 else int(text)


def _numeric_date(order: str) -> Parser:
    def parse(value: str) -> date:
        match = re.fullmatch(r"(\d{1,2})[/.\- ](\d{1,2})[/.\- ](\d{4}|\d{2})", value)
        if not match:
            raise ValueError("not a date")
        first, second = int(match[1]), int(match[2])
        day, month = (first, second) if order == "dmy" else (second, first)
        return date(_year(match[3]), month, day)

    return parse


def _unambiguous_date(value: str) -> date:
    """ISO dates and dates with a written month need no decision about order."""
    if match := re.fullmatch(r"(\d{4})[-/.]?(\d{2})[-/.]?(\d{2})(?:[T ]\d{2}:\d{2}.*)?", value):
        return date(int(match[1]), int(match[2]), int(match[3]))
    if match := re.fullmatch(r"(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ ,-]+(\d{4}|\d{2})", value):
        day, month, year = match.groups()
    elif match := re.fullmatch(r"([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})", value):
        month, day, year = match.groups()
    else:
        raise ValueError("not a date")
    if month.lower() not in _MONTHS:
        raise ValueError("not a date")
    return date(_year(year), _MONTHS.index(month.lower()) + 1, int(day))


def _date(order: str) -> Parser:
    numeric = _numeric_date(order)

    def parse(value: str) -> date:
        try:
            return _unambiguous_date(value)
        except ValueError:
            return numeric(value)

    return parse


def _decimal(point: str) -> Parser:
    comma = "," if point == "." else "."
    p, c = re.escape(point), re.escape(comma)
    pattern = re.compile(rf"(?:\d{{1,3}}(?:{c}\d{{3}})+|\d+)(?:{p}\d+)?")

    def parse(value: str) -> Decimal:
        text = re.sub(r"[\s\u00a0\u202f']|[$€£₹]|\b(?:USD|EUR|GBP|INR)\b", "", value)
        negative = text.startswith(("-", "(")) or text.endswith("-")
        text = text.strip("-+()")
        if not pattern.fullmatch(text):
            raise ValueError("not a number")
        number = Decimal(text.replace(comma, "").replace(point, "."))
        return -number if negative else number

    return parse


def _integer(point: str) -> Parser:
    decimal = _decimal(point)

    def parse(value: str) -> int:
        number = decimal(value)
        if number != number.to_integral_value():
            raise ValueError("not a whole number")
        return int(number)

    return parse


def _boolean(value: str) -> bool:
    text = value.lower()
    if text in TRUE:
        return True
    if text in FALSE:
        return False
    raise ValueError("not yes/no")


def _email(value: str) -> str:
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}", value):
        raise ValueError("not an email address")
    return value.lower()


def _phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15 or not re.fullmatch(r"\+?[\d\s().\-/]+", value):
        raise ValueError("not a phone number")
    # Plain numbers and dates are not phone numbers.
    if not (value.startswith("+") or len(digits) >= 10 or re.search(r"\d[\s-]\d", value)):
        raise ValueError("not a phone number")
    return ("+" if value.startswith("+") else "") + digits


def _enum(values: tuple[str, ...]) -> Parser:
    lookup = {re.sub(r"[^a-z0-9]", "", v.lower()): v for v in values}

    def parse(value: str) -> str:
        key = re.sub(r"[^a-z0-9]", "", value.lower())
        if key not in lookup:
            raise ValueError(f"not one of {', '.join(values)}")
        return lookup[key]

    return parse


def candidate_parsers(field: Field) -> dict[str, Parser]:
    """Every format a column of this type could be in. Most types have only one."""
    return {
        "text": lambda: {"default": lambda v: v},
        "integer": lambda: {"1,234": _integer("."), "1.234": _integer(",")},
        "decimal": lambda: {"1,234.50": _decimal("."), "1.234,50": _decimal(",")},
        "date": lambda: {"dmy": _date("dmy"), "mdy": _date("mdy")},
        "boolean": lambda: {"default": _boolean},
        "email": lambda: {"default": _email},
        "phone": lambda: {"default": _phone},
        "enum": lambda: {"default": _enum(field.values)},
    }[field.type]()


@dataclass(frozen=True)
class FormatGuess:
    format: str
    fit: float  # share of non-null values the format can parse
    ambiguous: bool  # another format fits equally well and gives different values
    example: str = ""
    interchangeable: bool = False  # another format gives exactly the same values


def try_parse(parser: Parser, value: str) -> Any:
    try:
        return parser(value)
    except ValueError:
        return None


def infer_format(values: list[str], field: Field) -> FormatGuess:
    values = [v.strip() for v in values if not is_null(v)]
    parsers = candidate_parsers(field)
    parsed = {name: [try_parse(p, v) for v in values] for name, p in parsers.items()}
    counts = {name: sum(r is not None for r in results) for name, results in parsed.items()}
    best = max(counts, key=counts.__getitem__)
    fit = counts[best] / len(values) if values else 0.0
    for other in parsers:
        if other != best and counts[other] == counts[best]:
            for value, a, b in zip(values, parsed[best], parsed[other], strict=True):
                if a != b:
                    return FormatGuess(best, fit, True, value)
            return FormatGuess(best, fit, False, interchangeable=True)
    return FormatGuess(best, fit, False)
