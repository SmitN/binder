from decimal import Decimal

import pytest
from app.services import normalize as n


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("$1,234.50", "1234.50"),
        ("1234.5", "1234.50"),
        ("1234", "1234.00"),
        ("1234.", "1234.00"),
        (".5", "0.50"),
        ("(123.00)", "-123.00"),
        ("($1,000)", "-1000.00"),
        ("-45.10", "-45.10"),
        ("-$45.10", "-45.10"),
        ("$-45.10", "-45.10"),
        ("123.00-", "-123.00"),
        ("0.00", "0.00"),
        ("(0.00)", "0.00"),
        (" $ 7,000.00 ", "7000.00"),
        ("1.005", "1.01"),
        ("", None),
        ("   ", None),
        ("-", None),
        ("N/A", None),
        (None, None),
        ("abc", None),
        ("12,34a", None),
        ("1.2.3", None),
        ("--5", None),
    ],
)
def test_money(raw, expected):
    assert n.normalize_money(raw) == expected


def test_parse_money_returns_decimal():
    assert n.parse_money("$1,234.50") == Decimal("1234.50")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("123-45-6789", "123-45-6789"),
        ("123456789", "123-45-6789"),
        ("123 45 6789", "123-45-6789"),
        ("XXX-XX-6789", "XXX-XX-6789"),
        ("***-**-6789", "XXX-XX-6789"),
        ("xxxxx6789", "XXX-XX-6789"),
        ("12-3456789", None),
        ("1234-56-789", None),
        ("12345678", None),
        ("", None),
    ],
)
def test_ssn(raw, expected):
    assert n.normalize_ssn(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12-3456789", "12-3456789"),
        ("123456789", "12-3456789"),
        ("XX-XXX6789", "XX-XXX6789"),
        ("**-***6789", "XX-XXX6789"),
        ("123-45-6789", None),
        ("1-23456789", None),
        ("", None),
    ],
)
def test_ein(raw, expected):
    assert n.normalize_ein(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("123-45-6789", "123-45-6789"),
        ("12-3456789", "12-3456789"),
        ("123456789", "123456789"),
        ("XXX-XX-6789", "XXX-XX-6789"),
        ("XX-XXX6789", "XX-XXX6789"),
        ("12345", None),
        ("", None),
    ],
)
def test_tin(raw, expected):
    assert n.normalize_tin(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2025", "2025"), ("TY 2024", "2024"), (" 2023 ", "2023"), ("1899", None),
     ("2024 2025", None), ("25", None), ("", None)],
)
def test_year(raw, expected):
    assert n.normalize_year(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("01/15/2024", "2024-01-15"),
        ("1/5/2024", "2024-01-05"),
        ("01-15-2024", "2024-01-15"),
        ("2024-01-15", "2024-01-15"),
        ("Jan 5, 2024", "2024-01-05"),
        ("January 5 2024", "2024-01-05"),
        ("Sept. 30, 2024", "2024-09-30"),
        ("02/30/2024", None),
        ("1/5/24", None),
        ("Foo 5, 2024", None),
        ("", None),
    ],
)
def test_date(raw, expected):
    assert n.normalize_date(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("CA", "CA"), ("ca", "CA"), ("N.Y.", "NY"), ("California", "CA"),
     ("district of columbia", "DC"), ("Puerto Rico", "PR"), ("ZZ", None), ("", None)],
)
def test_state(raw, expected):
    assert n.normalize_state(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("X", "true"), ("x", "true"), ("✓", "true"), ("Yes", "true"), ("no", "false"),
     ("false", "false"), ("maybe", None), ("", None)],
)
def test_bool(raw, expected):
    assert n.normalize_bool(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("100%", "100.00"), ("12.5 %", "12.50"), ("0", "0.00"), ("101%", None), ("abc", None)],
)
def test_percent(raw, expected):
    assert n.normalize_percent(raw) == expected


def test_code_and_text():
    assert n.normalize_code(" d ") == "D"
    assert n.normalize_code("7 G") == "7G"
    assert n.normalize_text("  SAMPLE   BANK  ") == "SAMPLE BANK"
    assert n.normalize_text("") is None


def test_dispatch_covers_every_kind():
    from typing import get_args

    from app.schemas.doctypes import FieldKind

    for kind in get_args(FieldKind):
        assert n.normalize(kind, "") is None
    assert n.normalize("money", "$5") == "5.00"
