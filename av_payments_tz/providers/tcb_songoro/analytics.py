from datetime import timedelta

import frappe
from frappe.utils import get_time, getdate, now_datetime

from av_payments_tz.core.access import ADMIN, AUDITOR, OPERATOR, require_role
from av_payments_tz.providers.tcb_songoro.jobs import current_slot
from av_payments_tz.providers.tcb_songoro.settings import BANK_TRANSACTION, FEED, RUN, SOURCE, local_now

REPORT = "AV Songoro Morning Summary"
FEED_FIELDS = [
    "name",
    "company",
    "bank_account",
    "enabled",
    "schedule_enabled",
    "frequency",
    "weekly_day",
    "pull_time",
    "bank_lag_days",
    "morning_cutoff",
    "last_fetch_at",
    "import_from",
    "covered_through",
    "next_scheduled_at",
    "schedule_state",
    "last_error",
    "reconciliation_error",
]


def expected_coverage(feed, now):
    # A weekly feed is evaluated at its own most recent due day. On that day,
    # a scheduled pull may still be in progress before the agreed cutoff.
    if not feed.schedule_enabled or not feed.pull_time:
        return None, False
    slot = current_slot(feed, now)
    expected = slot.date() - timedelta(days=feed.bank_lag_days)
    if expected < getdate(feed.import_from):
        return None, False
    cutoff = max(get_time(feed.morning_cutoff), get_time(feed.pull_time))
    after_cutoff = slot.date() < now.date() or now.time() >= cutoff
    return expected, after_cutoff and (not feed.covered_through or feed.covered_through < expected)


def feeds(filters=None):
    require_role(ADMIN, OPERATOR, AUDITOR)
    return frappe.get_list(
        FEED, filters=filters, fields=FEED_FIELDS, order_by="bank_account asc", limit_page_length=0
    )


def transaction_counts(feed):
    line = frappe.qb.DocType(SOURCE)
    transaction = frappe.qb.DocType(BANK_TRANSACTION)
    from frappe.query_builder.functions import Count

    grouped = (
        frappe.qb.from_(line)
        .left_join(transaction)
        .on(
            (transaction.name == line.bank_transaction)
            & (transaction.bank_account == feed.bank_account)
            & (transaction.company == feed.company)
            & (transaction.docstatus == 1)
        )
        .select(transaction.status, Count(line.name).as_("count"))
        .where((line.feed == feed.name) & (line.company == feed.company))
        .groupby(transaction.status)
        .run(as_dict=True)
    )
    return (
        sum(row["count"] for row in grouped if row.status),
        sum(row["count"] for row in grouped if row.status == "Reconciled"),
        sum(row["count"] for row in grouped if not row.status),
    )


@frappe.whitelist()
def stale_feeds():
    now = local_now()
    return {
        "value": sum(
            expected_coverage(feed, now)[1] for feed in feeds({"enabled": 1, "schedule_enabled": 1})
        ),
        "fieldtype": "Int",
        "route": ["query-report", REPORT],
        "route_options": {"stale_only": 1},
    }


@frappe.whitelist()
def runs_by_status():
    require_role(ADMIN, OPERATOR, AUDITOR)
    rows = frappe.get_list(
        RUN,
        fields=["status", {"COUNT": "*", "as": "total"}],
        filters={
            "creation": [">=", now_datetime().date() - timedelta(days=29)],
            "source": ["!=", "Connection Check"],
        },
        group_by="status",
        order_by="status asc",
        limit_page_length=0,
    )
    return {
        "labels": [row.status for row in rows],
        "datasets": [{"name": "Songoro statement runs", "values": [int(row.total) for row in rows]}],
    }
