import posixpath
import re
from datetime import time

import frappe
from frappe.utils import get_time

from av_payments_tz.providers.nmb_statement.transport import FeedError, host_key

CONFIG = "AV NMB Statement Feed"
FILE = "AV NMB Statement File"
RECEIPT = "AV NMB Statement Receipt"


def validate_mapping(feed):
    account = frappe.db.get_value(
        "Bank Account",
        feed.bank_account,
        ["company", "account", "is_company_account", "disabled"],
        as_dict=True,
    )
    if (
        not account
        or account.company != feed.company
        or not account.is_company_account
        or not account.account
    ):
        raise FeedError("invalid_company_bank_account")
    ledger = frappe.db.get_value(
        "Account", account.account, ["company", "account_currency", "account_type", "is_group"], as_dict=True
    )
    if (
        not ledger
        or ledger.company != feed.company
        or ledger.account_currency != feed.currency
        or ledger.account_type != "Bank"
        or ledger.is_group
    ):
        raise FeedError("invalid_bank_ledger_or_currency")


def validate_feed(feed):
    validate_mapping(feed)
    host_key(feed.host_public_key)
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", feed.host):
        raise FeedError("invalid_bank_host")
    if not 1 <= feed.port <= 65535:
        raise FeedError("invalid_bank_port")
    if (
        not feed.remote_directory.startswith("/")
        or posixpath.normpath(feed.remote_directory) != feed.remote_directory
        or feed.remote_directory.startswith("//")
        or any(ord(character) < 32 for character in feed.remote_directory)
    ):
        raise FeedError("invalid_remote_directory")
    if not feed.file_pattern or "/" in feed.file_pattern or "\\" in feed.file_pattern:
        raise FeedError("invalid_file_pattern")
    if not 0 <= feed.statement_lag_days <= 7:
        raise FeedError("invalid_expected_statement_lag")
    if feed.schedule_enabled and (not feed.enabled or not feed.delivery_days or not feed.delivery_time):
        raise FeedError("schedule_requires_enabled_feed_and_delivery_window")
    delivery_days(feed.delivery_days)
    if feed.delivery_time:
        try:
            local_time(feed.delivery_time)
        except TypeError, ValueError:
            raise FeedError("invalid_delivery_time") from None
    if feed.enabled and not feed.private_key_base64:
        raise FeedError("missing_private_key")
    previous = feed.get_doc_before_save()
    identity = ("bank_account", "company", "currency", "statement_account", "use_stable_bank_reference")
    if (
        previous
        and any(feed.get(field) != previous.get(field) for field in identity)
        and frappe.db.exists(RECEIPT, {"feed": feed.name})
    ):
        raise FeedError("cannot_change_existing_import_identity")


def delivery_days(value):
    if not value:
        return set()
    parts = [part.strip() for part in value.split(",")]
    if any(part not in "1234567" or len(part) != 1 for part in parts):
        raise FeedError("invalid_delivery_days")
    return {int(part) for part in parts}


def local_time(value):
    result = get_time(value)
    if not isinstance(result, time):
        raise ValueError("Invalid delivery time")
    return result
