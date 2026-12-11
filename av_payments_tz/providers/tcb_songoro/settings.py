import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_time

from av_payments_tz.core.access import ADMIN, require_company, require_role
from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_songoro.adapter import MAX_DAYS, Songoro, approved_origin

FEED = "AV Songoro Feed"
RUN = "AV Songoro Statement Run"
SOURCE = "AV Songoro Imported Line"
BANK_TRANSACTION = "Bank Transaction"
DAR = ZoneInfo("Africa/Dar_es_Salaam")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SCHEDULE_FIELDS = ("enabled", "schedule_enabled", "frequency", "weekly_day", "pull_time", "bank_lag_days")
IDENTITY_FIELDS = ("company", "bank_account", "currency", "environment", "statement_account", "import_from")


def local_now():
    return datetime.now(DAR).replace(tzinfo=None)


def digest(*values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":"), default=str).encode()).hexdigest()


def validate_mapping(feed, *, lock=False):
    bank = frappe.db.get_value(
        "Bank Account",
        feed.bank_account,
        ["company", "bank_account_no", "is_company_account", "account", "disabled"],
        as_dict=True,
        for_update=lock,
    )
    if (
        not bank
        or bank.disabled
        or not bank.is_company_account
        or bank.company != feed.company
        or not bank.account
        or bank.bank_account_no != feed.statement_account
    ):
        raise ProviderError("invalid_company_bank_account_mapping")
    ledger = frappe.db.get_value(
        "Account",
        bank.account,
        ["company", "account_currency", "account_type", "is_group", "disabled"],
        as_dict=True,
        for_update=lock,
    )
    if (
        not ledger
        or ledger.disabled
        or ledger.company != feed.company
        or ledger.account_type != "Bank"
        or ledger.is_group
        or ledger.account_currency != feed.currency
    ):
        raise ProviderError("invalid_bank_ledger_or_currency")
    return bank.account


def origin_for(feed):
    return approved_origin(feed.environment, frappe.conf.get("songoro_production_origin"))


def configuration_fingerprint(feed, ledger):
    return digest(*(feed.get(field) for field in IDENTITY_FIELDS), ledger, origin_for(feed), feed.client_id)


def client_for(feed):
    secret = feed.get_password("client_secret", raise_exception=False)
    if not secret:
        raise ProviderError("missing_songoro_client_secret")
    return Songoro(feed, origin_for(feed), secret)


def validate_feed(feed):
    require_role(ADMIN)
    require_company(feed.company)
    frappe.get_doc("Bank Account", feed.bank_account).check_permission("read")
    validate_mapping(feed)
    origin_for(feed)
    if not re.fullmatch(r"[A-Za-z0-9-]{1,140}", feed.statement_account or ""):
        raise ProviderError("invalid_statement_account_identifier")
    if feed.currency not in ("TZS", "USD"):
        raise ProviderError("invalid_statement_currency")
    bounds = (
        ("timeout_seconds", 2, 25),
        ("max_window_days", 1, MAX_DAYS),
        ("overlap_days", 0, feed.max_window_days - 1),
        ("bank_lag_days", 1, 7),
        ("date_tolerance_days", 0, 14),
        ("match_lookback_days", 1, 90),
    )
    for field, minimum, maximum in bounds:
        if not minimum <= feed.get(field) <= maximum:
            raise ProviderError("invalid_" + field)
    if feed.schedule_enabled and (
        not feed.enabled
        or not feed.statement_contract_confirmed
        or not feed.pull_time
        or feed.frequency not in ("Daily", "Weekly")
        or (feed.frequency == "Weekly" and feed.weekly_day not in WEEKDAYS)
    ):
        raise ProviderError("schedule_requires_confirmed_enabled_feed_and_pull_time")
    try:
        if feed.pull_time:
            get_time(feed.pull_time)
        get_time(feed.morning_cutoff)
    except TypeError, ValueError:
        raise ProviderError("invalid_local_schedule_time") from None
    previous = feed.get_doc_before_save()
    if previous and any(feed.get(field) != previous.get(field) for field in IDENTITY_FIELDS):
        if frappe.db.exists(RUN, {"feed": feed.name, "source": ["!=", "Connection Check"]}):
            raise ProviderError("cannot_change_mapping_after_statement_history")
    protected = (
        "schedule_state",
        "schedule_slot",
        "schedule_attempts",
        "match_next_at",
        "match_attempts",
        "next_scheduled_at",
        "last_scheduled_at",
        "last_fetch_at",
        "covered_through",
        "last_error",
        "reconciliation_error",
    )
    for field in protected:
        feed.set(field, previous.get(field) if previous else None)
    if not previous or any(feed.get(field) != previous.get(field) for field in SCHEDULE_FIELDS):
        from av_payments_tz.providers.tcb_songoro.jobs import next_slot

        now = local_now()
        feed.schedule_attempts = 0
        feed.schedule_slot = None
        feed.match_next_at = None
        feed.match_attempts = 0
        # Establish a new schedule at its next occurrence. Missed historical dates
        # are fetched from contiguous coverage when that occurrence is dispatched.
        feed.next_scheduled_at = next_slot(feed, now) if feed.schedule_enabled else None
        feed.schedule_state = "Waiting" if feed.schedule_enabled else None


def access_feed(name, *, roles=None):
    if roles:
        require_role(*roles)
    feed = frappe.get_doc(FEED, name)
    feed.check_permission("read")
    require_company(feed.company)
    frappe.get_doc("Bank Account", feed.bank_account).check_permission("read")
    return feed


def account_lock(feed):
    return frappe.cache.lock(
        frappe.cache.make_key("av-songoro:" + digest(feed.bank_account)),
        timeout=720,
    )
