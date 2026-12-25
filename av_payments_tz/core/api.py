"""Desk operations. Background writes are restricted to authenticated service entry points."""

import re
from datetime import date
from time import monotonic

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.access import ADMIN, OPERATOR, require_company, require_role
from av_payments_tz.core.configuration import (
    ATTEMPT,
    CONFIG,
    EVENT,
    ITEM,
    RUN,
    TRANSACTION,
    active_adapter,
    route,
    settings_for_work,
)
from av_payments_tz.core.contracts import (
    CANCEL,
    CHECKOUT,
    CREATE,
    RECONCILE,
    RECONCILIATION_PREVIEW,
    ProviderError,
    money,
)
from av_payments_tz.core.lifecycle import key, transition


def new_document(doctype, **fields):
    return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True)


def load_for_action(doctype, name, *, roles=(ADMIN, OPERATOR), for_update=True):
    require_role(*roles)
    doc = frappe.get_doc(doctype, name, for_update=for_update)
    doc.check_permission("read")
    require_company(doc.company)
    return doc


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError, TypeError:
        frappe.throw("Enter a date in YYYY-MM-DD format.")


def checked_adapter(configuration, operation):
    try:
        return active_adapter(configuration, operation, settings_for_work())
    except ProviderError as error:
        frappe.throw(f"Payment operation is unavailable ({error.code}).")


@frappe.whitelist(methods=["POST"])
def request_collection(
    company,
    request_id,
    amount,
    payer_name,
    mobile,
    description,
    payment_option="Exact",
    sales_invoice=None,
    related_reference=None,
    expires_on=None,
    payment_channel=None,
    currency=None,
):
    return queue_collection(
        company,
        request_id,
        amount,
        payer_name,
        mobile,
        description,
        payment_option=payment_option,
        sales_invoice=sales_invoice,
        related_reference=related_reference,
        expires_on=expires_on,
        payment_channel=payment_channel,
        currency=currency,
    )


def queue_collection(
    company,
    request_id,
    amount,
    payer_name,
    mobile,
    description,
    *,
    payment_option="Exact",
    sales_invoice=None,
    related_reference=None,
    expires_on=None,
    payment_channel=None,
    currency=None,
    native_request=None,
    sales_order=None,
    operation=CREATE,
):
    require_role(ADMIN, OPERATOR)
    require_company(company)
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,80}", request_id or ""):
        frappe.throw("A stable request ID with 16–80 letters, digits, underscores or hyphens is required.")
    if not payer_name or len(payer_name) > 140 or not description or len(description) > 500:
        frappe.throw("Payer name and a collection description are required.")
    if not re.fullmatch(r"[0-9]{9,15}", mobile or ""):
        frappe.throw("Enter a mobile number with 9–15 digits.")
    if payment_option not in ("Exact", "Partial"):
        frappe.throw("Select Exact or Partial payment.")
    try:
        amount = money(amount)
    except ValueError as error:
        frappe.throw(str(error))
    expires_on = parse_date(expires_on) if expires_on else None
    request_key = key(company, CREATE, request_id)
    fingerprint = key(
        amount, payer_name, mobile, description, payment_option, sales_invoice, related_reference, expires_on
    )
    if payment_channel is not None and (
        not isinstance(payment_channel, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", payment_channel)
    ):
        frappe.throw("Invalid payment channel.")
    if currency is not None and (not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
        frappe.throw("Invalid currency.")
    if payment_channel or currency:
        fingerprint = key(fingerprint, payment_channel, currency)
    if native_request:
        fingerprint = key(fingerprint, native_request, sales_order)
    if operation == CHECKOUT:
        fingerprint = key(fingerprint, CHECKOUT)
    existing = frappe.db.exists(TRANSACTION, request_key)
    if existing:
        return existing_request(existing, fingerprint)
    if expires_on and expires_on < getdate():
        frappe.throw("The expiry date must be today or later.")
    try:
        configuration, adapter = route(
            company, operation, channel=payment_channel, currency=currency, amount=amount
        )
    except ProviderError as error:
        frappe.throw(f"Unable to route this collection ({error.code}).")
    if sales_invoice:
        invoice = frappe.get_doc("Sales Invoice", sales_invoice, for_update=True)
        invoice.check_permission("read")
        if (
            invoice.company != company
            or invoice.currency != configuration.currency
            or invoice.docstatus != 1
            or invoice.is_return
            or (not native_request and amount > money(invoice.outstanding_amount, positive=False))
        ):
            frappe.throw("The collection must match a submitted invoice and its outstanding amount.")
        active = frappe.db.get_value(
            TRANSACTION,
            {
                "sales_invoice": sales_invoice,
                "status": ["in", ["Queued", "Submitted", "Pending", "Review"]],
            },
            for_update=True,
        )
        if active:
            if frappe.db.get_value(TRANSACTION, request_key, for_update=True):
                return existing_request(request_key, fingerprint)
            frappe.throw("This invoice already has an active collection.")
    if sales_order and frappe.db.get_value(
        TRANSACTION,
        {"sales_order": sales_order, "status": ["in", ["Queued", "Submitted", "Pending", "Review"]]},
        for_update=True,
    ):
        frappe.throw("This order already has an active collection.")
    if related_reference:
        related = frappe.db.get_value(
            TRANSACTION,
            {
                "configuration": configuration.name,
                "reference": related_reference,
            },
        )
        if not related:
            frappe.throw("The related reference must belong to the same provider configuration.")
        frappe.get_doc(TRANSACTION, related).check_permission("read")
    reference = adapter.new_reference(request_key)
    frappe.db.savepoint("payment_request")
    try:
        doc = new_document(
            TRANSACTION,
            name=request_key,
            request_key=request_key,
            request_fingerprint=fingerprint,
            company=company,
            provider=configuration.provider,
            configuration=configuration.name,
            reference=reference,
            related_reference=related_reference,
            provider_reference_key=key(configuration.name, reference),
            direction="Inbound",
            status="Queued",
            purpose="Sales Invoice" if sales_invoice else "Collection",
            amount=str(amount),
            currency=configuration.currency,
            settled_amount="0",
            payer_name=payer_name,
            mobile=mobile,
            description=description,
            sales_invoice=sales_invoice,
            sales_order=sales_order,
            payment_request=native_request,
            payment_option=payment_option,
            expires_on=expires_on,
            operation=operation,
            next_attempt=now_datetime(),
            reconciliation_status="Unreconciled",
            payment_channel=payment_channel,
            provider_verification_status="Unverified",
            accounting_status="Unposted",
            bank_settlement_status="Not Established",
        )
    except frappe.DuplicateEntryError, frappe.UniqueValidationError:
        frappe.db.rollback(save_point="payment_request")
        if frappe.db.get_value(TRANSACTION, request_key, for_update=True):
            return existing_request(request_key, fingerprint)
        raise
    return {"name": doc.name, "reference": doc.reference, "status": doc.status}


def existing_request(name, fingerprint):
    doc = frappe.get_doc(TRANSACTION, name, for_update=True)
    doc.check_permission("read")
    if doc.request_fingerprint != fingerprint:
        frappe.throw("The request ID was already used with different collection details.")
    return {"name": doc.name, "reference": doc.reference, "status": doc.status}


def has_payment_evidence(name, *, for_update=True):
    return any(
        frappe.db.get_value(doctype, {"transaction": name}, for_update=for_update)
        for doctype in (EVENT, ITEM)
    )


@frappe.whitelist(methods=["POST"])
def cancel_reference(name):
    doc = load_for_action(TRANSACTION, name)
    if doc.operation == CANCEL and doc.status in ("Queued", "Submitted", "Cancelled"):
        return doc.status
    if doc.status != "Pending" or doc.settled_amount or has_payment_evidence(doc.name):
        frappe.throw("Cancellation requires a pending reference with no payment evidence.")
    checked_adapter(frappe.get_doc(CONFIG, doc.configuration), CANCEL)
    transition(doc, "Queued")
    doc.operation = CANCEL
    doc.retry_count = 0
    doc.next_attempt = now_datetime()
    doc.last_error = None
    doc.save(ignore_permissions=True)
    return doc.status


@frappe.whitelist(methods=["POST"])
def start_reconciliation(configuration, from_date, to_date):
    cfg = load_for_action(CONFIG, configuration, roles=(ADMIN,))
    checked_adapter(cfg, RECONCILE)
    start, end = parse_date(from_date), parse_date(to_date)
    if not 0 <= (end - start).days < 31:
        frappe.throw("Select a reconciliation period of 1–31 days.")
    run = frappe.db.get_value(
        RUN,
        {
            "configuration": cfg.name,
            "from_date": start,
            "to_date": end,
            "status": ["in", ["Queued", "Submitted"]],
        },
        for_update=True,
    )
    if run:
        return run
    doc = new_document(
        RUN,
        company=cfg.company,
        configuration=cfg.name,
        from_date=start,
        to_date=end,
        status="Queued",
        next_attempt=now_datetime(),
    )
    return doc.name


@frappe.whitelist(methods=["POST"])
def reprocess_reference(name):
    doc = load_for_action(TRANSACTION, name, roles=(ADMIN,))
    if doc.status != "Review" or doc.last_error != "safe_retries_exhausted":
        frappe.throw(
            "Only exhausted safe retries can be reprocessed. Resolve indeterminate bank results with TCB."
        )
    if doc.settled_amount or has_payment_evidence(doc.name):
        frappe.throw("Reconcile existing payment evidence before reprocessing this reference.")
    checked_adapter(frappe.get_doc(CONFIG, doc.configuration), doc.operation)
    transition(doc, "Queued")
    doc.retry_count = 0
    doc.last_error = None
    doc.next_attempt = now_datetime()
    doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def link_payment_entry(name, payment_entry):
    require_role(ADMIN, OPERATOR)
    entry = frappe.get_doc("Payment Entry", payment_entry, for_update=True)
    entry.check_permission("read")
    entry.check_permission("write")
    doc = load_for_action(TRANSACTION, name)
    if doc.payment_entry == payment_entry:
        return doc.payment_entry
    if doc.payment_entry or doc.status != "Succeeded" or doc.reconciliation_status != "Reconciled":
        frappe.throw("Only a reconciled collection without a linked Payment Entry can be posted manually.")
    if frappe.db.exists(
        ITEM,
        {
            "transaction": doc.name,
            "outcome": ["!=", "Matched"],
            "reviewed_at": ["is", "not set"],
        },
    ):
        frappe.throw("Resolve settlement exceptions before linking an entry.")
    if frappe.db.exists(TRANSACTION, {"payment_entry": entry.name}):
        frappe.throw("This Payment Entry is already linked to a collection.")
    cfg = frappe.get_doc(CONFIG, doc.configuration)
    bank_ledger = frappe.db.get_value("Bank Account", cfg.bank_account, "account")
    if (
        entry.docstatus != 1
        or entry.company != doc.company
        or entry.payment_type != "Receive"
        or entry.paid_to != bank_ledger
        or entry.mode_of_payment != cfg.mode_of_payment
        or entry.paid_to_account_currency != doc.currency
        or money(entry.received_amount) != money(doc.settled_amount)
    ):
        frappe.throw(
            "The submitted receipt must match the collection company, bank account, mode, currency and amount."
        )
    if doc.sales_invoice and (
        len(entry.references) != 1
        or entry.references[0].reference_doctype != "Sales Invoice"
        or entry.references[0].reference_name != doc.sales_invoice
        or money(entry.references[0].allocated_amount) != money(doc.settled_amount)
    ):
        frappe.throw(
            "The Payment Entry must allocate the full collection to its single linked Sales Invoice."
        )
    if doc.payment_request:
        request = frappe.get_doc("Payment Request", doc.payment_request)
        if (
            entry.party_type != "Customer"
            or entry.party != request.party
            or len(entry.references) != 1
            or entry.references[0].reference_doctype != request.reference_doctype
            or entry.references[0].reference_name != request.reference_name
            or entry.references[0].payment_request != request.name
            or money(entry.references[0].allocated_amount) != money(doc.settled_amount)
        ):
            frappe.throw("The receipt must allocate the full collection to the linked Payment Request.")
    doc.payment_entry = entry.name
    doc.accounting_status = "Posted"
    doc.save(ignore_permissions=True)
    return entry.name


@frappe.whitelist(methods=["POST"])
def prepare_payment_entry(source_name, target_doc=None):
    """Return an unsaved ERPNext receipt for a verified collection source."""
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

    doc = load_for_action(TRANSACTION, source_name)
    if (
        doc.direction != "Inbound"
        or doc.status != "Succeeded"
        or doc.reconciliation_status != "Reconciled"
        or doc.provider_verification_status != "Verified"
        or doc.accounting_status != "Unposted"
        or doc.payment_entry
    ):
        frappe.throw("Prepare a receipt only for a verified, reconciled collection without a Payment Entry.")
    if frappe.db.exists(
        ITEM,
        {
            "transaction": doc.name,
            "outcome": ["!=", "Matched"],
            "reviewed_at": ["is", "not set"],
        },
    ):
        frappe.throw("Resolve settlement exceptions before preparing a Payment Entry.")

    source_doctype = "Sales Invoice" if doc.sales_invoice else "Sales Order" if doc.sales_order else None
    source_name = doc.sales_invoice or doc.sales_order
    if not source_doctype or not source_name:
        frappe.throw("A linked Sales Invoice or Sales Order is required to prepare a Payment Entry.")
    source = frappe.get_doc(source_doctype, source_name, for_update=True)
    source.check_permission("read")
    settled_amount = money(doc.settled_amount)
    if source.docstatus != 1 or source.company != doc.company or source.currency != doc.currency:
        frappe.throw("The collection source no longer matches its company, customer or currency.")

    payment_request = frappe.get_doc("Payment Request", doc.payment_request) if doc.payment_request else None
    if payment_request:
        payment_request.check_permission("read")
        if (
            payment_request.docstatus != 1
            or payment_request.payment_request_type != "Inward"
            or payment_request.party_type != "Customer"
            or payment_request.reference_doctype != source_doctype
            or payment_request.reference_name != source.name
            or payment_request.company != doc.company
            or payment_request.currency != doc.currency
            or payment_request.party != source.customer
            or money(payment_request.outstanding_amount) != settled_amount
        ):
            frappe.throw("The linked Payment Request no longer matches the verified collection.")

    cfg = frappe.get_doc(CONFIG, doc.configuration)
    bank_ledger = frappe.db.get_value("Bank Account", cfg.bank_account, "account")
    if not bank_ledger:
        frappe.throw("Configure a company Bank Account before preparing a Payment Entry.")
    settlements = frappe.get_all(
        ITEM,
        filters={"transaction": doc.name, "outcome": "Matched"},
        fields=["settled_on"],
        order_by="settled_on desc",
        limit=1,
    )
    if not settlements:
        frappe.throw("Matched settlement evidence is required before preparing a Payment Entry.")

    entry = get_payment_entry(
        source_doctype,
        source.name,
        party_amount=settled_amount,
        bank_account=bank_ledger,
        bank_amount=settled_amount,
        reference_date=settlements[0].settled_on,
        created_from_payment_request=bool(payment_request),
    )
    entry.mode_of_payment = cfg.mode_of_payment
    entry.reference_no = doc.reference
    entry.reference_date = settlements[0].settled_on
    entry.remarks = (
        f"Prepared from AV Payment Transaction {doc.name}. "
        "Verify, save and submit this receipt before linking it to the collection."
    )
    if payment_request:
        for reference in entry.references:
            reference.payment_request = payment_request.name

    if (
        entry.company != doc.company
        or entry.payment_type != "Receive"
        or entry.party_type != "Customer"
        or entry.party != source.customer
        or entry.paid_to != bank_ledger
        or entry.paid_to_account_currency != doc.currency
        or entry.mode_of_payment != cfg.mode_of_payment
        or money(entry.received_amount) != settled_amount
        or len(entry.references) != 1
        or entry.references[0].reference_doctype != source_doctype
        or entry.references[0].reference_name != source.name
        or money(entry.references[0].allocated_amount) != settled_amount
        or (payment_request and entry.references[0].payment_request != payment_request.name)
    ):
        frappe.throw("ERPNext could not prepare a receipt that exactly matches this collection.")
    return entry


@frappe.whitelist(methods=["POST"])
def resolve_settlement_exception(name, resolution):
    item = load_for_action(ITEM, name, roles=(ADMIN,))
    if item.outcome == "Matched" or item.reviewed_at:
        frappe.throw("Only open settlement exceptions can be resolved.")
    if not resolution or not 10 <= len(resolution.strip()) <= 500:
        frappe.throw("Describe the verified disposition in 10–500 characters.")
    item.resolution = resolution.strip()
    item.reviewed_at = now_datetime()
    item.reviewed_by = frappe.session.user
    item.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def record_bank_reference_outcome(name, bank_outcome, evidence):
    """Resolve uncertain mutations only after an operator obtains a response from the bank."""
    doc = load_for_action(TRANSACTION, name, roles=(ADMIN,))
    if (
        doc.operation == CHECKOUT
        or doc.status != "Review"
        or doc.last_error in ("settlement_amount_mismatch", "safe_retries_exhausted")
    ):
        frappe.throw("This collection does not have an indeterminate bank reference result.")
    if bank_outcome not in ("Pending", "Cancelled", "Failed"):
        frappe.throw("Select the outcome confirmed by the bank.")
    if not evidence or not 10 <= len(evidence.strip()) <= 500:
        frappe.throw("Enter a bank ticket or other verification evidence in 10–500 characters.")
    if bank_outcome != "Pending" and (doc.settled_amount or has_payment_evidence(doc.name)):
        frappe.throw("Resolve the payment evidence before closing the collection.")
    new_document(
        ATTEMPT,
        company=doc.company,
        configuration=doc.configuration,
        transaction=doc.name,
        trace_id=frappe.generate_hash(length=32),
        operation="Bank Outcome Review",
        attempt_no=1,
        outcome=bank_outcome,
        request_summary=evidence.strip(),
        finished_at=now_datetime(),
    )
    transition(doc, bank_outcome)
    doc.last_error = None
    doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def preview_reconciliation(configuration, from_date, to_date):
    """Read-only enquiry using the saved provider credentials."""
    cfg = load_for_action(CONFIG, configuration, roles=(ADMIN,), for_update=False)
    adapter = checked_adapter(cfg, RECONCILE)
    start, end = parse_date(from_date), parse_date(to_date)
    if not 0 <= (end - start).days < 31:
        frappe.throw("Select a reconciliation period of 1–31 days.")

    def audit_preview(error=None):
        setting = getattr(adapter, "setting", lambda field, default: default)
        if not setting("log_preview_attempts", 1):
            return
        new_document(
            ATTEMPT,
            company=cfg.company,
            configuration=cfg.name,
            trace_id=frappe.generate_hash(length=32),
            operation=RECONCILIATION_PREVIEW,
            attempt_no=1,
            outcome="Failed" if error else "Completed",
            error_code=error,
            request_summary="Read-only reconciliation preview",
            finished_at=now_datetime(),
            **getattr(adapter, "diagnostics", {}),
        )

    started = monotonic()
    try:
        rows = adapter.reconcile(start, end)
    except ProviderError as error:
        audit_preview(error.code)
        return {
            "success": False,
            "error_code": error.code,
            "elapsed_ms": round((monotonic() - started) * 1000),
        }
    seen = {}
    for row in rows:
        if not adapter.matches_account(row.account):
            continue
        if row.external_id in seen and seen[row.external_id] != row:
            audit_preview("conflicting_bank_row")
            return {
                "success": False,
                "error_code": "conflicting_bank_row",
                "elapsed_ms": round((monotonic() - started) * 1000),
            }
        if not start <= getdate(row.settled_on) <= end:
            audit_preview("bank_row_outside_period")
            return {
                "success": False,
                "error_code": "bank_row_outside_period",
                "elapsed_ms": round((monotonic() - started) * 1000),
            }
        seen[row.external_id] = row
    audit_preview()
    return {
        "success": True,
        "elapsed_ms": round((monotonic() - started) * 1000),
        "row_count": len(seen),
        "total": str(sum(row.amount for row in seen.values())),
        "currency": cfg.currency,
        "rows": [
            {"reference": row.reference, "date": row.settled_on, "amount": str(row.amount)}
            for row in list(seen.values())[:100]
        ],
    }


@frappe.whitelist(methods=["POST"])
def retry_reconciliation(name):
    """Queue the existing run immediately without resetting its audit sequence."""
    from av_payments_tz.core.jobs import process

    doc = load_for_action(RUN, name, roles=(ADMIN,))
    if doc.status not in ("Queued", "Failed"):
        frappe.throw("Only queued or failed reconciliation runs can be retried.")
    checked_adapter(frappe.get_doc(CONFIG, doc.configuration), RECONCILE)
    doc.status = "Queued"
    doc.next_attempt = now_datetime()
    doc.finished_at = None
    doc.save(ignore_permissions=True)
    frappe.enqueue(
        process,
        doctype=RUN,
        name=doc.name,
        queue="default",
        job_id=key("process", RUN, doc.name),
        deduplicate=True,
        enqueue_after_commit=True,
    )
    return doc.status
