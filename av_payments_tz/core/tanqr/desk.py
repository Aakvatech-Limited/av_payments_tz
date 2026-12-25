"""Authorized transaction-bound QR presentation; never posts accounting entries."""

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.access import ADMIN, OPERATOR, require_company, require_role
from av_payments_tz.core.api import has_payment_evidence
from av_payments_tz.core.configuration import CONFIG, TRANSACTION, active_adapter, settings_for_work
from av_payments_tz.core.contracts import CREATE, TANQR, ProviderError, money
from av_payments_tz.core.tanqr.codec import decode
from av_payments_tz.core.tanqr.profile import configured_merchant
from av_payments_tz.core.tanqr.renderer import png_data_uri
from av_payments_tz.core.tanqr.service import issue

SOURCES = {"Sales Invoice": "sales_invoice", "Payment Request": "payment_request"}


def check_source(tx):
    if tx.payment_request:
        from av_payments_tz.core.payment_request import eligible_amount

        request = frappe.get_doc("Payment Request", tx.payment_request)
        request.check_permission("read")
        source = frappe.get_doc(request.reference_doctype, request.reference_name)
        source.check_permission("read")
        if (
            request.company != tx.company
            or request.currency != tx.currency
            or eligible_amount(request, source) != money(tx.amount)
        ):
            raise ProviderError("tanqr_amount_changed")
    elif tx.sales_invoice:
        source = frappe.get_doc("Sales Invoice", tx.sales_invoice)
        source.check_permission("read")
        if (
            source.company != tx.company
            or source.currency != tx.currency
            or source.docstatus != 1
            or source.is_return
            or money(source.outstanding_amount, positive=False) != money(tx.amount)
        ):
            raise ProviderError("tanqr_amount_changed")
    else:
        raise ProviderError("tanqr_source_required")


def context(tx, *, for_update=False):
    tx.check_permission("read")
    require_company(tx.company)
    if tx.expires_on and getdate(tx.expires_on) < getdate():
        raise ProviderError("tanqr_expired")
    if (
        tx.status != "Pending"
        or tx.operation != CREATE
        or tx.direction != "Inbound"
        or tx.payment_option != "Exact"
        or tx.currency != "TZS"
        or tx.settled_amount
    ):
        raise ProviderError("tanqr_transaction_ineligible")
    cfg = frappe.get_doc(CONFIG, tx.configuration)
    if cfg.company != tx.company or cfg.provider != tx.provider or cfg.currency != tx.currency:
        raise ProviderError("tanqr_configuration_mismatch")
    if not cfg.get("tanqr_enabled"):
        raise ProviderError("tanqr_disabled")
    adapter = active_adapter(cfg, CREATE, settings_for_work())
    if TANQR not in adapter.capabilities:
        raise ProviderError("tanqr_unsupported")
    check_source(tx)
    if has_payment_evidence(tx.name, for_update=for_update):
        raise ProviderError("tanqr_payment_evidence_pending")
    return adapter, configured_merchant(cfg)


def snapshot(tx, adapter, merchant, *, create):
    if tx.tanqr_payload:
        actual, amount, dynamic, reference = decode(tx.tanqr_payload)
        if actual != merchant or not dynamic or amount != money(tx.amount) or not reference:
            raise ProviderError("tanqr_snapshot_mismatch")
        return tx.tanqr_payload
    if not create:
        return None
    payload = issue(adapter, tx)
    if decode(payload)[0] != merchant:
        raise ProviderError("tanqr_merchant_mismatch")
    tx.tanqr_payload = payload
    tx.tanqr_generated_at = now_datetime()
    tx.save(ignore_permissions=True)
    return payload


@frappe.whitelist(methods=["POST"])
def show(name):
    require_role(ADMIN, OPERATOR)
    tx = frappe.get_doc(TRANSACTION, name, for_update=True)
    try:
        adapter, merchant = context(tx, for_update=True)
        payload = snapshot(tx, adapter, merchant, create=True)
        return {"image": png_data_uri(payload), "amount": str(money(tx.amount)), "currency": tx.currency}
    except (ProviderError, ValueError) as error:
        frappe.throw(f"TANQR unavailable ({getattr(error, 'code', 'invalid_payload')}).")


@frappe.whitelist(methods=["POST"])
def show_source(doctype, name):
    require_role(ADMIN, OPERATOR)
    if doctype not in SOURCES:
        frappe.throw("Unsupported TANQR source.")
    transaction = pending_source_transaction(doctype, name)
    if not transaction:
        frappe.throw("Exactly one pending AV collection is required.")
    return show(transaction)


def pending_source_transaction(doctype, name):
    source = frappe.get_doc(doctype, name)
    source.check_permission("read")
    require_company(source.company)
    rows = frappe.get_list(
        TRANSACTION,
        filters={SOURCES[doctype]: name, "company": source.company, "status": "Pending", "operation": CREATE},
        pluck="name",
        limit_page_length=2,
    )
    return rows[0] if len(rows) == 1 else None


@frappe.whitelist(methods=["GET"])
def is_available(doctype: str, name: str) -> bool:
    """Check Desk eligibility without locking, contacting a provider or creating a snapshot."""
    if doctype != TRANSACTION and doctype not in SOURCES:
        return False

    original_mute = frappe.flags.mute_messages
    frappe.flags.mute_messages = True
    try:
        require_role(ADMIN, OPERATOR)
        transaction = name if doctype == TRANSACTION else pending_source_transaction(doctype, name)
        if not transaction:
            return False
        tx = frappe.get_doc(TRANSACTION, transaction)
        snapshot(tx, *context(tx), create=False)
    except frappe.DoesNotExistError, frappe.PermissionError, ProviderError, ValueError:
        return False
    finally:
        frappe.flags.mute_messages = original_mute
    return True


def tanqr_print_image(doctype, name):
    """Authenticated print helper; never creates a reference or snapshot."""
    if doctype not in SOURCES or frappe.session.user == "Guest":
        return ""
    transaction = pending_source_transaction(doctype, name)
    if not transaction:
        return ""
    tx = frappe.get_doc(TRANSACTION, transaction)
    try:
        payload = snapshot(tx, *context(tx), create=False)
        return png_data_uri(payload) if payload else ""
    except ProviderError, ValueError:
        return ""
