import base64
import time
from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.access import ADMIN, OPERATOR, require_company, require_role
from av_payments_tz.core.lifecycle import key
from av_payments_tz.providers.nmb_statement.importer import process_file
from av_payments_tz.providers.nmb_statement.settings import CONFIG, FILE, delivery_days, local_time
from av_payments_tz.providers.nmb_statement.transport import FeedError, connect, list_files, read_file

MAX_ATTEMPTS = 3
JOB_TIMEOUT = 240


def due(feed, now):
    if (
        not feed.enabled
        or not feed.schedule_enabled
        or now.isoweekday() not in delivery_days(feed.delivery_days)
        or now.time() < local_time(feed.delivery_time)
    ):
        return False
    return (
        not feed.attempt_date
        or getdate(feed.attempt_date) != now.date()
        or (feed.attempts < MAX_ATTEMPTS and feed.next_attempt and feed.next_attempt <= now)
    )


def dispatch():
    now = now_datetime()
    fields = [
        "name",
        "enabled",
        "schedule_enabled",
        "delivery_days",
        "delivery_time",
        "attempt_date",
        "attempts",
        "next_attempt",
    ]
    for feed in frappe.get_all(CONFIG, filters={"enabled": 1, "schedule_enabled": 1}, fields=fields):
        if due(feed, now):
            queue(feed.name, scheduled=True)


def queue(feed, scheduled):
    frappe.enqueue(
        run,
        feed_name=feed,
        scheduled=scheduled,
        queue="default",
        timeout=JOB_TIMEOUT,
        job_id=key("nmb-statement-job", feed),
        deduplicate=True,
        enqueue_after_commit=True,
    )


@frappe.whitelist(methods=["POST"])
def request_import(feed):
    doc = authorize_operator(feed)
    if not doc.enabled:
        frappe.throw("Enable the NMB Statement Feed before requesting an import.")
    queue(doc.name, scheduled=False)


def authorize_operator(feed_name):
    require_role(ADMIN, OPERATOR)
    feed = frappe.get_doc(CONFIG, feed_name)
    require_company(feed.company)
    feed.check_permission("read")
    frappe.get_doc("Bank Account", feed.bank_account).check_permission("read")
    return feed


def credentials(feed):
    try:
        value = feed.get_password("private_key_base64", raise_exception=False)
        if not value:
            raise FeedError("missing_private_key")
        secret = base64.b64decode(value, validate=True).decode("ascii")
        return secret, feed.get_password("private_key_passphrase", raise_exception=False)
    except ValueError, frappe.ValidationError:
        raise FeedError("invalid_or_unavailable_encrypted_private_key") from None


def run(feed_name, scheduled):
    # RQ deduplicates normal enqueues. The lock also protects direct workers and manual/scheduled races.
    lock = frappe.cache.lock(
        frappe.cache.make_key(key("nmb-statement-lock", feed_name)), timeout=JOB_TIMEOUT + 60
    )
    if not lock.acquire(blocking=False):
        return
    try:
        feed = frappe.get_doc(CONFIG, feed_name)
        now = now_datetime()
        if not feed.enabled or (scheduled and not due(feed, now)):
            return
        if not scheduled:
            authorize_operator(feed.name)
        perform_run(feed, now, scheduled)
    finally:
        lock.release()


def perform_run(feed, now, scheduled):
    attempt = 1 if not feed.attempt_date or getdate(feed.attempt_date) != now.date() else feed.attempts + 1
    values = {"last_checked_at": now, "last_error": None, "next_attempt": None}
    if scheduled:
        # Persist the claim so an interrupted worker consumes one attempt and can be retried.
        frappe.db.set_value(
            CONFIG,
            feed.name,
            {"attempt_date": now.date(), "attempts": attempt, "next_attempt": now + timedelta(minutes=15)},
            update_modified=False,
        )
        frappe.db.commit()
        values.update({"attempt_date": now.date(), "attempts": attempt})
    else:
        values.pop("next_attempt")
    try:
        status, counts = fetch_statements(feed, now, retry_rejected=not scheduled)
        values.update(counts)
        values["last_status"] = status
        if status == "Imported":
            values["last_successful_at"] = now_datetime()
        if status == "Statement Late" and scheduled and attempt < MAX_ATTEMPTS:
            values["next_attempt"] = now + timedelta(minutes=15)
    except FeedError as error:
        frappe.db.rollback()
        retry = error.retryable and scheduled and attempt < MAX_ATTEMPTS
        values.update(
            last_status="Retry Scheduled" if retry else "Failed",
            last_error=error.code,
        )
        if retry:
            values["next_attempt"] = now + timedelta(minutes=15)
    except frappe.ValidationError:
        frappe.db.rollback()
        values.update(last_status="Failed", last_error="erpnext_import_validation_failed")
    frappe.db.set_value(CONFIG, feed.name, values, update_modified=False)


def fetch_statements(feed, now, retry_rejected):
    processed = rejected = 0
    started = time.monotonic()
    with connect(feed, *credentials(feed)) as sftp:
        for remote in list_files(sftp, feed.remote_directory, feed.file_pattern, time.time()):
            if time.monotonic() - started > JOB_TIMEOUT - 50:
                raise FeedError("statement_feed_time_limit_exceeded")
            remote_key = key(feed.remote_directory, remote.filename)
            data = read_file(sftp, feed.remote_directory, remote)
            result = process_file(feed, data, remote_key, retry_rejected)
            frappe.db.commit()
            processed += result == "Processed"
            rejected += result == "Rejected"
    latest = frappe.db.get_value(
        FILE,
        {"feed": feed.name, "status": "Processed"},
        "latest_statement_date",
        order_by="latest_statement_date desc",
    )
    status = "Needs Review" if rejected else "Imported"
    if not rejected and (not latest or latest < now.date() - timedelta(days=feed.statement_lag_days)):
        status = "Statement Late"
    return status, {
        "last_processed_files": processed,
        "last_rejected_files": rejected,
        "latest_statement_date": latest,
    }
