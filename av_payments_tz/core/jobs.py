from datetime import timedelta

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.api import has_payment_evidence, new_document
from av_payments_tz.core.configuration import (
    ATTEMPT,
    CONFIG,
    RUN,
    TRANSACTION,
    active_adapter,
    settings_for_work,
)
from av_payments_tz.core.contracts import (
    CANCEL,
    CHECKOUT,
    CREATE,
    RECONCILE,
    Collection,
    HostedCheckout,
    ProviderError,
    money,
)
from av_payments_tz.core.lifecycle import key, retry_delay, transition
from av_payments_tz.core.payment_request import PAYMENT_REQUEST, SOURCES, eligible_amount
from av_payments_tz.core.reconciliation import import_settlements
from av_payments_tz.providers.selcom.adapter import CHECKOUT_MINUTES

LEASE = timedelta(minutes=40)


def dispatch():
    try:
        settings_for_work()
    except ProviderError:
        return
    for doctype in (TRANSACTION, RUN):
        now = now_datetime()
        for status, date_field, threshold, method in (
            ("Submitted", "submitted_at", now - LEASE, recover),
            ("Queued", "next_attempt", now, process),
        ):
            names = frappe.get_all(
                doctype,
                filters={"status": status, date_field: ["<=", threshold]},
                pluck="name",
                limit=100,
                order_by=f"{date_field} asc",
            )
            for name in names:
                frappe.enqueue(
                    method,
                    doctype=doctype,
                    name=name,
                    queue="default",
                    job_id=key(method.__name__, doctype, name),
                    deduplicate=True,
                )


def process(doctype, name):
    is_collection = doctype == TRANSACTION
    # Acquire the native request and its source before AV's transaction lock.
    request = source = None
    if is_collection and (request_name := frappe.db.get_value(TRANSACTION, name, "payment_request")):
        request = frappe.get_doc(PAYMENT_REQUEST, request_name, for_update=True)
        if request.reference_doctype in SOURCES and request.reference_name:
            source = frappe.get_doc(request.reference_doctype, request.reference_name, for_update=True)
    doc = frappe.get_doc(doctype, name, for_update=True)
    if doc.status != "Queued" or doc.next_attempt > now_datetime():
        return
    operation = doc.operation if is_collection else RECONCILE
    if operation in (CREATE, CHECKOUT) and request:
        try:
            if source is None or eligible_amount(request, source) != money(doc.amount):
                raise ProviderError("payment_request_amount_changed")
        except ProviderError as error:
            doc.last_error = error.code
            transition(doc, "Failed")
            doc.save(ignore_permissions=True)
            return
    if is_collection and operation == CREATE and doc.expires_on and getdate(doc.expires_on) < getdate():
        transition(doc, "Expired")
        doc.save(ignore_permissions=True)
        return
    if operation == CANCEL and has_payment_evidence(doc.name):
        doc.last_error = "payment_evidence_before_cancellation"
        transition(doc, "Review")
        doc.save(ignore_permissions=True)
        return
    configuration = frappe.get_doc(CONFIG, doc.configuration)
    try:
        settings = settings_for_work()
        if operation in (CREATE, CHECKOUT) and request and not settings.enable_native_payment_requests:
            raise ProviderError("native_payment_requests_disabled")
        if operation == CHECKOUT and (not request or not settings.enable_hosted_checkout):
            raise ProviderError("hosted_checkout_disabled")
        adapter = active_adapter(configuration, operation, settings)
    except ProviderError as error:
        doc.last_error = error.code
        doc.next_attempt = now_datetime() + timedelta(minutes=10)
        doc.save(ignore_permissions=True)
        return
    if circuit_open(configuration.name, settings.circuit_threshold):
        doc.last_error = "circuit_open"
        doc.next_attempt = now_datetime() + timedelta(minutes=15)
        doc.save(ignore_permissions=True)
        return

    attempts_field = "retry_count" if is_collection else "attempt_count"
    attempt_no = (doc.get(attempts_field) or 0) + 1
    doc.set(attempts_field, attempt_no)
    if is_collection:
        transition(doc, "Submitted")
    else:
        doc.status = "Submitted"
    doc.submitted_at = now_datetime()
    doc.save(ignore_permissions=True)
    attempt = new_document(
        ATTEMPT,
        company=doc.company,
        configuration=configuration.name,
        trace_id=frappe.generate_hash(length=32),
        operation=operation,
        attempt_no=attempt_no,
        transaction=name if is_collection else None,
        reconciliation_run=None if is_collection else name,
        outcome="In Flight",
        request_summary=f"{operation} via registered provider",
    )
    attempt_id = attempt.name
    # Persist the claim before calling the bank. A lost worker must never replay a bank-side mutation.
    frappe.db.commit()
    try:
        result = perform(adapter, operation, doc, request=request)
        error = None
    except ProviderError as failure:
        result, error = None, failure

    doc = frappe.get_doc(doctype, name, for_update=True)
    if doc.status != "Submitted" or doc.get(attempts_field) != attempt_no:
        return

    if not error and not is_collection:
        frappe.db.savepoint("settlement_import")
        try:
            # Serialize profile imports, including overlapping date ranges.
            frappe.get_doc(CONFIG, configuration.name, for_update=True)
            doc.row_count, doc.exception_count = import_settlements(doc, configuration, adapter, result)
        except ProviderError as failure:
            frappe.db.rollback(save_point="settlement_import")
            error = failure
    if error:
        failed(doc, operation, attempt_no, settings, error)
    elif is_collection:
        transition(doc, "Pending" if operation in (CREATE, CHECKOUT) else "Cancelled")
        if operation == CHECKOUT:
            doc.checkout_url = result
            doc.checkout_expires_at = doc.submitted_at + timedelta(minutes=CHECKOUT_MINUTES)
        doc.last_error = None
    else:
        doc.status = "Completed"
        doc.finished_at = now_datetime()
        doc.last_error = None

    doc.save(ignore_permissions=True)
    finish_attempt(attempt_id, error, getattr(adapter, "diagnostics", {}))
    if error and doc.status not in ("Queued", "Pending"):
        alert(settings, doc, operation)


def perform(adapter, operation, doc, *, request=None):
    if operation == CHECKOUT:
        return adapter.create_checkout(
            HostedCheckout(
                doc.reference, doc.payer_name, request.email_to, doc.mobile, money(doc.amount), doc.currency
            )
        )
    if operation == CREATE:
        return adapter.initiate(
            Collection(
                doc.reference,
                doc.related_reference,
                doc.payer_name,
                doc.mobile,
                doc.description,
                money(doc.amount),
                doc.currency,
                doc.payment_option,
                getdate(doc.expires_on) if doc.expires_on else None,
            )
        )
    if operation == CANCEL:
        return adapter.cancel(doc.reference)
    if operation == RECONCILE:
        return adapter.reconcile(getdate(doc.from_date), getdate(doc.to_date))
    raise ProviderError("unsupported_operation")


def failed(doc, operation, attempt_no, settings, error):
    doc.last_error = error.code
    if error.retryable and not error.uncertain and attempt_no < settings.max_attempts:
        doc.status = "Queued"
        doc.next_attempt = now_datetime() + timedelta(
            seconds=retry_delay(attempt_no, settings.retry_base_seconds)
        )
    elif operation == RECONCILE:
        doc.status = "Failed"
        doc.finished_at = now_datetime()
    elif error.uncertain or error.retryable:
        transition(doc, "Review")
        if error.retryable and not error.uncertain:
            doc.last_error = "safe_retries_exhausted"
    else:
        transition(doc, "Pending" if operation == CANCEL else "Failed")


def finish_attempt(name, error, diagnostics=None):
    attempt = frappe.get_doc(ATTEMPT, name, for_update=True)
    attempt.outcome = "Failed" if error else "Completed"
    attempt.error_code = error.code if error else None
    attempt.finished_at = now_datetime()
    attempt.update(diagnostics or {})
    attempt.save(ignore_permissions=True)


def circuit_open(configuration, threshold):
    recent = frappe.get_all(
        ATTEMPT,
        filters={
            "configuration": configuration,
            "operation": ["in", [CREATE, CANCEL, RECONCILE, CHECKOUT]],
            "finished_at": [">=", now_datetime() - timedelta(minutes=15)],
            "outcome": ["in", ["Completed", "Failed"]],
        },
        fields=["outcome", "error_code"],
        order_by="finished_at desc, name desc",
        limit=threshold,
    )
    return len(recent) == threshold and all(
        row.outcome == "Failed"
        and row.error_code
        in {
            "connect_timeout",
            "transport_error",
            "read_timeout",
            "dns_resolution_error",
            "ssl_certificate_error",
            "proxy_error",
            "connection_refused",
            "connection_reset",
            "tcb_2",
            "http_429",
            "http_500",
            "http_502",
            "http_503",
            "http_504",
            "selcom_transport_error",
            "selcom_http_error",
        }
        for row in recent
    )


def recover(doctype, name):
    doc = frappe.get_doc(doctype, name, for_update=True)
    if doc.status != "Submitted" or doc.submitted_at > now_datetime() - LEASE:
        return
    settings = settings_for_work()
    operation = doc.operation if doctype == TRANSACTION else RECONCILE
    attempt_no = doc.retry_count if doctype == TRANSACTION else doc.attempt_count
    error = ProviderError("worker_lost", retryable=operation == RECONCILE, uncertain=operation != RECONCILE)
    failed(doc, operation, attempt_no, settings, error)
    doc.save(ignore_permissions=True)
    link_field = "transaction" if doctype == TRANSACTION else "reconciliation_run"
    attempt = frappe.db.get_value(
        ATTEMPT, {link_field: name, "outcome": "In Flight", "attempt_no": attempt_no}
    )
    if attempt:
        finish_attempt(attempt, error)
    if doc.status != "Queued":
        alert(settings, doc, operation)


def alert(settings, doc, operation):
    if settings.alert_email:
        frappe.sendmail(
            recipients=[settings.alert_email],
            subject="AV Payments operation requires review",
            message=f"{operation} for record {doc.name} requires review. Open the Payments Workspace for details.",
            delayed=True,
        )


def expire_and_redact():
    try:
        settings = settings_for_work()
    except ProviderError:
        return
    for name in frappe.get_all(
        TRANSACTION,
        filters={
            "status": "Pending",
            "expires_on": ["<", getdate()],
            "settled_amount": 0,
        },
        pluck="name",
        limit=500,
    ):
        doc = frappe.get_doc(TRANSACTION, name, for_update=True)
        if (
            doc.status == "Pending"
            and not doc.settled_amount
            and doc.expires_on
            and getdate(doc.expires_on) < getdate()
        ):
            transition(doc, "Expired")
            doc.save(ignore_permissions=True)
    threshold = now_datetime() - timedelta(days=settings.redact_after_days)
    filters = {
        "modified": ["<", threshold],
        "mobile": ["is", "set"],
        "status": ["in", ["Succeeded", "Expired", "Cancelled", "Failed"]],
    }
    for name in frappe.get_all(TRANSACTION, filters=filters, pluck="name", limit=500):
        doc = frappe.get_doc(TRANSACTION, name, for_update=True)
        if doc.status in ("Succeeded", "Expired", "Cancelled", "Failed") and doc.modified < threshold:
            doc.payer_name = doc.mobile = doc.description = None
            doc.save(ignore_permissions=True)
