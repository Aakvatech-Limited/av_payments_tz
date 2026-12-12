"""Strict ASCII TIPS subset; unsupported schemes and fee templates fail closed."""

import re
from binascii import crc_hqx
from dataclasses import dataclass
from decimal import Decimal

DOMAIN = "tz.go.bot.tips"
MAX_PAYLOAD = 1024


def crc(value):
    return f"{crc_hqx(value.encode('ascii'), 0xFFFF):04X}"


def numeric(value, length):
    return isinstance(value, str) and bool(re.fullmatch(rf"[0-9]{{{length}}}", value))


def tlv(tag, value):
    if not numeric(tag, 2) or not isinstance(value, str) or not 1 <= len(value) <= 99:
        raise ValueError("invalid_tlv")
    if not all(32 <= ord(char) <= 126 for char in value):
        raise ValueError("unsupported_character")
    return f"{tag}{len(value):02d}{value}"


def parse(value):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_PAYLOAD:
        raise ValueError("invalid_length")
    fields = {}
    while value:
        tag, length = value[:2], value[2:4]
        if not numeric(tag, 2) or not numeric(length, 2):
            raise ValueError("invalid_header")
        size = int(length)
        item = value[4:4 + size]
        if tag in fields or len(item) != size:
            raise ValueError("duplicate_or_truncated")
        tlv(tag, item)
        fields[tag] = item
        value = value[4 + size:]
    return fields


def amount_value(value):
    text = str(value)
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", text) or len(text) > 13:
        raise ValueError("invalid_amount")
    amount = Decimal(text)
    if amount <= 0:
        raise ValueError("invalid_amount")
    return amount


@dataclass(frozen=True)
class Merchant:
    acquirer_id: str
    merchant_id: str
    name: str
    city: str
    mcc: str
    postal_code: str

    def validate(self):
        if (
            not numeric(self.acquirer_id, 5)
            or not re.fullmatch(r"[0-9]{1,15}", self.merchant_id)
            or not numeric(self.mcc, 4)
        ):
            raise ValueError("invalid_merchant_identifier")
        for tag, value, limit in (
            ("59", self.name, 25), ("60", self.city, 15), ("61", self.postal_code, 10)
        ):
            tlv(tag, value)
            if len(value) > limit or not value.strip():
                raise ValueError("invalid_merchant_text")


def encode(merchant, amount=None, *, dynamic=False, reference=None, store_label=None, terminal_label=None):
    merchant.validate()
    if dynamic and not reference:
        raise ValueError("reference_required")
    if reference and len(reference) > 25:
        raise ValueError("reference_too_long")
    if dynamic and amount is None:
        raise ValueError("amount_required")
    value = format(amount_value(amount), "f") if amount is not None else None
    account = tlv("00", DOMAIN) + tlv("01", merchant.acquirer_id) + tlv("02", merchant.merchant_id)
    fields = [
        ("00", "01"),
        ("01", "12" if dynamic else "11"),
        ("26", account),
        ("52", merchant.mcc),
        ("53", "834"),
        ("54", value),
        ("58", "TZ"),
        ("59", merchant.name),
        ("60", merchant.city),
        ("61", merchant.postal_code),
    ]
    additional = [
        (tag, item)
        for tag, item in (("01", reference), ("03", store_label), ("07", terminal_label))
        if item is not None
    ]
    if any(len(item) > 25 for _, item in additional):
        raise ValueError("additional_data_too_long")
    if additional:
        fields.append(("62", "".join(tlv(tag, item) for tag, item in additional)))
    body = "".join(tlv(tag, item) for tag, item in fields if item is not None) + "6304"
    return body + crc(body)


def decode(payload):
    fields = parse(payload)
    if next(iter(fields)) != "00" or list(fields)[-1] != "63":
        raise ValueError("invalid_order")
    if not re.fullmatch(r"[0-9A-F]{4}", fields["63"]) or crc(payload[:-4]) != fields["63"]:
        raise ValueError("invalid_crc")
    required = {"00", "01", "26", "52", "53", "58", "59", "60", "61", "63"}
    if not required <= fields.keys() or fields.keys() - required - {"54", "62"}:
        raise ValueError("unsupported_or_missing_tag")
    if fields["00"] != "01" or fields["01"] not in ("11", "12"):
        raise ValueError("invalid_version_or_mode")
    if fields["53"] != "834" or fields["58"] != "TZ":
        raise ValueError("invalid_country_or_currency")
    account = parse(fields["26"])
    if set(account) != {"00", "01", "02"} or account["00"] != DOMAIN:
        raise ValueError("invalid_tips_account")
    merchant = Merchant(account["01"], account["02"], fields["59"], fields["60"], fields["52"], fields["61"])
    merchant.validate()
    additional = parse(fields["62"]) if "62" in fields else {}
    if set(additional) - {"01", "03", "07"} or any(len(item) > 25 for item in additional.values()):
        raise ValueError("unsupported_additional_data")
    reference = additional.get("01")
    if fields["01"] == "12" and (not reference or "54" not in fields):
        raise ValueError("reference_required")
    return merchant, amount_value(fields["54"]) if "54" in fields else None, fields["01"] == "12", reference
