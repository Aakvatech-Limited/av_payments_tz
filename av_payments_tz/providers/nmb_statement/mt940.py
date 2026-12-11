"""Validate MT940 before writing any ERPNext records."""

import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

TAG = re.compile(r"^:([0-9]{2}[A-Z]?):(.*)$")
BALANCE = re.compile(r"([CD])(\d{6})([A-Z]{3})(\d{1,12},\d{0,2})")
ENTRY = re.compile(r"(\d{6})(\d{4})?(RC|RD|C|D)[A-Z]?(\d{1,12},\d{0,2})([A-Z][A-Z0-9]{3})([^\n]+)")
SEQUENCE = re.compile(r"([0-9]{1,5})(?:/([0-9]{1,5}))?")
FRAME = re.compile(r"(?:\{1:[^{}\r\n]+\})(?:\{2:[^{}\r\n]+\})(?:\{3:(?:\{[^{}\r\n]+\})+\})?\{4:")
TRAILER = re.compile(r"-\}(?:\{5:(?:\{[^{}\r\n]+\})+\})?")


class StatementError(ValueError):
    """A safe, fixed diagnostic code, without bank data."""


@dataclass(frozen=True)
class Balance:
    date: date
    currency: str
    amount: Decimal
    final: bool


@dataclass(frozen=True)
class Entry:
    date: date
    value_date: date
    amount: Decimal
    code: str
    customer_reference: str
    bank_reference: str
    description: str


@dataclass(frozen=True)
class Statement:
    account: str
    number: int
    page: int
    opening: Balance
    closing: Balance
    entries: tuple[Entry, ...]


def swift_date(value):
    year, month, day = (int(value[i : i + 2]) for i in (0, 2, 4))
    return date(2000 + year, month, day)


def booking_date(value_date, entry_date):
    if not entry_date:
        return value_date
    month, day = int(entry_date[:2]), int(entry_date[2:])
    candidates = []
    for year in (value_date.year - 1, value_date.year, value_date.year + 1):
        try:
            candidates.append(date(year, month, day))
        except ValueError:
            continue
    return min(candidates, key=lambda candidate: abs(candidate - value_date))


def parse_balance(tag, value):
    match = BALANCE.fullmatch(value)
    if not match:
        raise StatementError("invalid_balance")
    side, day, currency, amount = match.groups()
    return Balance(
        swift_date(day),
        currency,
        Decimal(amount.replace(",", ".")) * (-1 if side == "D" else 1),
        tag.endswith("F"),
    )


def parse_entry(value):
    first_line, _, supplementary = value.partition("\n")
    match = ENTRY.fullmatch(first_line)
    if not match:
        raise StatementError("invalid_transaction_line")
    day, entry_day, side, amount, code, reference = match.groups()
    customer_ref, _, bank_ref = reference.partition("//")
    if not customer_ref.strip() or len(customer_ref.strip()) > 16 or len(bank_ref.strip()) > 16:
        raise StatementError("invalid_transaction_reference")
    amount = Decimal(amount.replace(",", "."))
    if not amount:
        raise StatementError("zero_transaction_amount")
    value_date = swift_date(day)
    return Entry(
        booking_date(value_date, entry_day),
        value_date,
        amount * (-1 if side in ("D", "RC") else 1),
        code,
        customer_ref.strip(),
        bank_ref.strip(),
        supplementary,
    )


def records(content):
    fields = []
    for line in content.split("\n"):
        line = line.rstrip()
        if not line or FRAME.fullmatch(line) or TRAILER.fullmatch(line):
            continue
        if match := TAG.fullmatch(line):
            fields.append([*match.groups()])
        elif fields and fields[-1][0] in ("61", "86") and not line.startswith((":", "{", "-}")):
            fields[-1][1] += "\n" + line
        else:
            raise StatementError("unsupported_statement_format")
    return iter(fields)


def consume_page(fields):
    header = {}
    for expected in ("25", "28C", ("60F", "60M")):
        tag, value = next(fields)
        if tag not in ((expected,) if isinstance(expected, str) else expected):
            raise StatementError("missing_statement_header")
        header[tag] = value
    sequence = SEQUENCE.fullmatch(header["28C"])
    account = header["25"].strip()
    if not sequence or not account or len(account) > 100:
        raise StatementError("invalid_statement_identity")

    opening_tag = next(tag for tag in header if tag.startswith("60"))
    opening = parse_balance(opening_tag, header[opening_tag])
    entries = []
    for tag, value in fields:
        if tag in ("62F", "62M"):
            closing = parse_balance(tag, value)
            break
        if tag == "61":
            entries.append(parse_entry(value))
        elif tag == "86" and entries:
            entry = entries[-1]
            description = "\n".join(part for part in (entry.description, value) if part)
            entries[-1] = replace(entry, description=description)
        else:
            raise StatementError("unsupported_statement_field")
    else:
        raise StatementError("missing_closing_balance")

    number, page = sequence.groups()
    if (
        opening.currency != closing.currency
        or opening.date > closing.date
        or any(not opening.date <= entry.date <= closing.date for entry in entries)
        or opening.amount + sum(entry.amount for entry in entries) != closing.amount
    ):
        raise StatementError("statement_balance_or_dates_mismatch")
    return Statement(account, int(number), int(page or "1"), opening, closing, tuple(entries))


def parse(data, encoding):
    try:
        fields = records(data.decode(encoding).replace("\r\n", "\n").lstrip("\ufeff"))
        statements = []
        for tag, value in fields:
            if tag in ("64", "65"):
                if not statements or parse_balance(tag, value).currency != statements[-1].closing.currency:
                    raise StatementError("invalid_available_balance")
                continue
            if tag != "20" or not value.strip():
                raise StatementError("missing_statement_reference")
            statements.append(consume_page(fields))
    except StatementError:
        raise
    except ValueError, StopIteration:
        raise StatementError("invalid_or_incomplete_mt940") from None
    if not statements:
        raise StatementError("empty_statement_file")
    return statements
