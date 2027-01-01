from datetime import datetime, timedelta

import frappe
from frappe.utils import get_datetime, get_time, getdate, now_datetime

from av_payments_tz.core.access import ADMIN, OPERATOR
from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_songoro.importer import (
    STALE_HISTORICAL_REVIEW,
    fetch_preview,
    import_run,
    inspect_preview,
    matching_transaction,
    transaction_for,
    validate_window,
    verify_unchanged,
)
from av_payments_tz.providers.tcb_songoro.reconciliation import reconcile_open
from av_payments_tz.providers.tcb_songoro.settings import (
    BANK_TRANSACTION,
    FEED,
    RUN,
    WEEKDAYS,
    access_feed,
    account_lock,
    digest,
    local_now,
)

JOB_TIMEOUT = 600
RETRY_MINUTES = 15
MAX_DISPATCH_ATTEMPTS = 3


def run_access(name):
    run = frappe.get_doc(RUN, name)
    run.check_permission("read")
    return run


def approve_access(feed):
    if not all(frappe.has_permission(BANK_TRANSACTION, mode) for mode in ("create", "submit")):
        frappe.throw(
            "Bank Transaction create and submit permissions are required for approval.",
            frappe.PermissionError,
        )
    if not frappe.has_permission("Company", "read", doc=feed.company):
        frappe.throw("You do not have access to this company.", frappe.PermissionError)


def queue(feed, action, **params):
    frappe.enqueue(
        execute,
        queue="long",
        timeout=JOB_TIMEOUT,
        enqueue_after_commit=True,
        deduplicate=True,
        job_id="songoro-" + digest(feed.name, action, params),
        feed_name=feed.name,
        action=action,
        **params,
    )


def user_error(exc):
    frappe.throw(f"Songoro: {exc.code}")


@frappe.whitelist(methods=["POST"])
def request_preview(feed, start_date, end_date):
    feed = access_feed(feed, roles=(ADMIN, OPERATOR))
    try:
        if not feed.enabled:
            raise ProviderError("songoro_feed_disabled")
        start, end = validate_window(feed, start_date, end_date)
    except ProviderError as exc:
        user_error(exc)
    queue(feed, "preview", start=start.isoformat(), end=end.isoformat(), actor=frappe.session.user)


@frappe.whitelist(methods=["POST"])
def check_connection(feed):
    feed = access_feed(feed, roles=(ADMIN,))
    if not feed.enabled:
        user_error(ProviderError("songoro_feed_disabled"))
    last = local_now().date() - timedelta(days=feed.bank_lag_days)
    queue(feed, "connection", start=last.isoformat(), end=last.isoformat(), actor=frappe.session.user)
    suffix = feed.statement_account[-4:] if len(feed.statement_account) > 4 else ""
    return {"account": "••••" + suffix}


@frappe.whitelist(methods=["POST"])
def approve_import(run):
    run = run_access(run)
    feed = access_feed(run.feed, roles=(ADMIN, OPERATOR))
    approve_access(feed)
    if run.status == "Imported":
        return
    if run.status != "Validated" or not feed.enabled or not feed.statement_contract_confirmed:
        user_error(ProviderError("approval_requires_confirmed_unchanged_preview"))
    queue(feed, "import", run_name=run.name, actor=frappe.session.user)


@frappe.whitelist(methods=["POST"])
def review_existing(run, reference, bank_transaction):
    run = run_access(run)
    feed = access_feed(run.feed, roles=(ADMIN, OPERATOR))
    approve_access(feed)
    frappe.get_doc(BANK_TRANSACTION, bank_transaction).check_permission("read")
    lock = account_lock(feed)
    if not lock.acquire(blocking=False):
        user_error(ProviderError("account_busy_retry_review"))
    try:
        feed = frappe.get_doc(FEED, feed.name, for_update=True)
        run = frappe.get_doc(RUN, run.name, for_update=True)
        try:
            verify_unchanged(feed, run)
            inspect_preview(run, feed, lock=True)
            row = next((row for row in run.lines if row.reference == reference), None)
            txn = transaction_for(bank_transaction, lock=True)
            if (
                not row
                or (
                    row.result not in {"Historical review", "Link existing"}
                    and row.reason != STALE_HISTORICAL_REVIEW
                )
                or not txn
                or not matching_transaction(txn, run, row)
            ):
                raise ProviderError("historical_transaction_does_not_match_row")
            row.reviewed_transaction, row.reviewed_by = bank_transaction, frappe.session.user
            inspect_preview(run, feed, lock=True)
            if row.result != "Link existing":
                raise ProviderError(row.reason or "historical_transaction_does_not_match_row")
            run.save(ignore_permissions=True)
        except ProviderError as exc:
            user_error(exc)
        frappe.db.commit()
    finally:
        lock.release()


@frappe.whitelist(methods=["POST"])
def request_matching(feed):
    feed = access_feed(feed, roles=(ADMIN, OPERATOR))
    check_match_access(feed)
    queue(feed, "match", actor=frappe.session.user)


def check_match_access(feed):
    if not (feed.enabled and feed.statement_contract_confirmed and feed.automatic_matching):
        user_error(ProviderError("automatic_matching_disabled"))
    if not all(
        frappe.has_permission(doctype, "write")
        for doctype in (BANK_TRANSACTION, "Payment Entry", "Journal Entry")
    ):
        frappe.throw(
            "Bank Transaction, Payment Entry and Journal Entry write permissions are required.",
            frappe.PermissionError,
        )


def next_slot(feed, now):
    day = now.date()
    pull = get_time(feed.pull_time)
    if feed.frequency == "Weekly":
        day += timedelta(days=(WEEKDAYS.index(feed.weekly_day) - day.weekday()) % 7)
    due = datetime.combine(day, pull)
    period = timedelta(days=7 if feed.frequency == "Weekly" else 1)
    return due if due > now else due + period


def current_slot(feed, now):
    day = now.date()
    if feed.frequency == "Weekly":
        day -= timedelta(days=(day.weekday() - WEEKDAYS.index(feed.weekly_day)) % 7)
    due = datetime.combine(day, get_time(feed.pull_time))
    period = timedelta(days=7 if feed.frequency == "Weekly" else 1)
    return due if due <= now else due - period


def scheduled_window(feed, slot):
    latest = slot.date() - timedelta(days=feed.bank_lag_days)
    boundary = getdate(feed.import_from)
    coverage = getdate(feed.covered_through) if feed.covered_through else boundary - timedelta(days=1)
    first_missing = coverage + timedelta(days=1)
    if latest < boundary or (first_missing > latest and not feed.overlap_days):
        return None
    start = max(boundary, min(first_missing, latest + timedelta(days=1)) - timedelta(days=feed.overlap_days))
    return start, min(latest, start + timedelta(days=feed.max_window_days - 1))


def dispatch():
    now = local_now()
    feeds = frappe.get_all(
        FEED,
        filters={"enabled": 1, "schedule_enabled": 1, "statement_contract_confirmed": 1},
        fields=["name", "next_scheduled_at", "match_next_at", "automatic_matching"],
        limit_page_length=0,
    )
    for feed in feeds:
        if feed.next_scheduled_at and get_datetime(feed.next_scheduled_at) <= now:
            queue(feed, "scheduled")
        if feed.automatic_matching and feed.match_next_at and get_datetime(feed.match_next_at) <= now:
            queue(feed, "scheduled_match")


def scheduled_pull(feed):
    now = local_now()
    if not (
        feed.enabled
        and feed.schedule_enabled
        and feed.statement_contract_confirmed
        and feed.next_scheduled_at
    ):
        return
    if get_datetime(feed.next_scheduled_at) > now:
        return
    slot = current_slot(feed, now)
    attempts = (
        feed.schedule_attempts if feed.schedule_slot and get_datetime(feed.schedule_slot) == slot else 0
    )
    window = scheduled_window(feed, slot)
    error = None
    covered = True
    if window:
        try:
            run = fetch_preview(feed, *window, "Scheduled", "Administrator")
            error = run.error_code
            if run.status == "Validated":
                settings = frappe.get_doc(FEED, feed.name, for_update=True)
                if not settings.schedule_enabled or get_datetime(settings.next_scheduled_at) != get_datetime(
                    feed.next_scheduled_at
                ):
                    frappe.db.rollback()
                    return
                imported = import_run(settings, run.name, "Administrator")
                error = imported.error_code
                if imported.status == "Imported":
                    coverage = frappe.db.get_value(FEED, feed.name, "covered_through")
                    covered = bool(coverage and coverage >= slot.date() - timedelta(days=feed.bank_lag_days))
                frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            frappe.clear_last_message()
            error = "scheduled_worker_error"

    settings = frappe.get_doc(FEED, feed.name, for_update=True)
    if not settings.schedule_enabled or get_datetime(settings.next_scheduled_at) != get_datetime(
        feed.next_scheduled_at
    ):
        return
    next_time = next_slot(settings, now)
    if error:
        attempts += 1
        if attempts < MAX_DISPATCH_ATTEMPTS:
            next_time = min(next_time, now + timedelta(minutes=RETRY_MINUTES))
    elif not covered:
        attempts = 0
        next_time = now + timedelta(minutes=5)
    else:
        attempts = 0
    match_due = not error and settings.automatic_matching
    frappe.db.set_value(
        FEED,
        feed.name,
        {
            "schedule_slot": slot,
            "schedule_attempts": attempts,
            "schedule_state": ("Retry" if attempts < MAX_DISPATCH_ATTEMPTS else "Delayed")
            if error
            else ("Current" if covered else "Due"),
            "next_scheduled_at": next_time,
            "last_scheduled_at": now,
            "last_error": error,
            **({"match_next_at": now, "match_attempts": 0} if match_due else {}),
        },
    )


def scheduled_match(feed):
    now = local_now()
    if not (
        feed.enabled
        and feed.schedule_enabled
        and feed.statement_contract_confirmed
        and feed.automatic_matching
    ):
        return
    if not feed.match_next_at or get_datetime(feed.match_next_at) > now:
        return
    failed = reconcile_open(feed.name)
    attempts = (feed.match_attempts or 0) + 1 if failed else 0
    next_match = (
        now + timedelta(minutes=RETRY_MINUTES)
        if failed and attempts < MAX_DISPATCH_ATTEMPTS
        else now + timedelta(days=1)
    )
    frappe.db.set_value(
        FEED,
        feed.name,
        {
            "match_next_at": next_match,
            "match_attempts": attempts if attempts < MAX_DISPATCH_ATTEMPTS else 0,
        },
    )


def execute(feed_name, action, *, actor=None, start=None, end=None, run_name=None):
    # A final database transaction protects import. The Redis lock spans HTTP and
    # commits so manual, scheduled and reconcile jobs can't overlap on one account.
    previous_user = frappe.session.user
    if actor:
        frappe.set_user(actor)
    else:
        frappe.set_user("Administrator")
    try:
        feed = access_feed(feed_name, roles=(ADMIN,) if action == "connection" else (ADMIN, OPERATOR))
        lock = account_lock(feed)
        if not lock.acquire(blocking=True, blocking_timeout=30):
            if run_name:
                frappe.db.set_value(RUN, run_name, "error_code", "account_busy_retry_approval")
            return
        try:
            feed = access_feed(feed_name, roles=(ADMIN,) if action == "connection" else (ADMIN, OPERATOR))
            stale = frappe.db.get_values(
                RUN,
                {
                    "feed": feed.name,
                    "status": "Fetching",
                    "creation": ["<", now_datetime() - timedelta(seconds=JOB_TIMEOUT + 120)],
                },
                "name",
                pluck=True,
            )
            if stale:
                frappe.db.set_value(
                    RUN, {"name": ["in", stale]}, {"status": "Failed", "error_code": "preview_interrupted"}
                )
            if action in {"connection", "preview"}:
                fetch_preview(
                    feed, start, end, "Connection Check" if action == "connection" else "Manual", actor
                )
            elif action == "import":
                run_access(run_name)
                approve_access(feed)
                try:
                    import_run(feed, run_name, actor)
                except Exception as exc:
                    frappe.db.rollback()
                    frappe.clear_last_message()
                    frappe.db.set_value(
                        RUN,
                        run_name,
                        "error_code",
                        exc.code if isinstance(exc, ProviderError) else "import_failed_retry_approval",
                    )
            elif action == "scheduled":
                scheduled_pull(feed)
            elif action == "scheduled_match":
                scheduled_match(feed)
            elif action == "match":
                check_match_access(feed)
                reconcile_open(feed.name)
            frappe.db.commit()
        finally:
            lock.release()
    finally:
        frappe.set_user(previous_user)
