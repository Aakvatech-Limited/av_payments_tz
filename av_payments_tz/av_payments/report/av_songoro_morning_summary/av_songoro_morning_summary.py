import frappe
from frappe.utils import cint, getdate

from av_payments_tz.providers.tcb_songoro.analytics import expected_coverage, feeds, transaction_counts
from av_payments_tz.providers.tcb_songoro.settings import FEED, RUN, local_now


def execute(filters=None):
    filters = frappe._dict(filters or {})
    now = local_now()
    lookup = {"company": filters.company} if filters.company else {}
    data = []
    for feed in feeds(lookup):
        expected, stale = expected_coverage(feed, now)
        if cint(filters.stale_only) and not stale:
            continue
        imported, reconciled, missing = transaction_counts(feed)
        latest = frappe.get_list(
            RUN,
            filters={"feed": feed.name, "source": ["!=", "Connection Check"]},
            fields=["name", "status", "error_code"],
            order_by="creation desc",
            limit_page_length=1,
        )
        current = latest[0] if latest else frappe._dict()
        statement_exception = feed.last_error or current.error_code
        gap = (
            (
                expected
                - (getdate(feed.covered_through) if feed.covered_through else getdate(feed.import_from))
            ).days
            if expected
            else 0
        )
        if expected and not feed.covered_through:
            gap += 1
        data.append(
            {
                **feed,
                "feed": feed.name,
                "expected_through": expected,
                "missing_days": max(gap, 0),
                "readiness": "Paused"
                if not feed.schedule_enabled
                else (
                    "Delayed"
                    if stale
                    else "Awaiting feed"
                    if gap > 0
                    else "Current"
                    if expected
                    else "Waiting"
                ),
                "imported": imported,
                "reconciled": reconciled,
                "outstanding": imported - reconciled,
                "missing_transactions": missing,
                "latest_run": current.name,
                "latest_status": current.status,
                "exception": statement_exception or feed.reconciliation_error,
                "statement_exception": statement_exception,
                "reconciliation_exception": feed.reconciliation_error,
                "banking": "Bank Reconciliation",
            }
        )

    def column(field, fieldtype="Data", options=None, width=140):
        return {
            "fieldname": field,
            "label": field.replace("_", " ").title(),
            "fieldtype": fieldtype,
            "options": options,
            "width": width,
        }

    return [
        column("bank_account", "Link", "Bank Account", 200),
        column("company", "Link", "Company"),
        column("feed", "Link", FEED),
        column("readiness"),
        column("expected_through", "Date"),
        column("covered_through", "Date"),
        column("missing_days", "Int"),
        column("imported", "Int"),
        column("reconciled", "Int"),
        column("outstanding", "Int"),
        column("missing_transactions", "Int"),
        column("latest_run", "Link", RUN),
        column("latest_status"),
        column("statement_exception", width=240),
        column("reconciliation_exception", width=240),
        column("next_scheduled_at", "Datetime"),
        column("last_fetch_at", "Datetime"),
        column("banking", width=190),
    ], data
