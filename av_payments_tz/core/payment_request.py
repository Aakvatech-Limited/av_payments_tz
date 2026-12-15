"""Link native ERPNext inward Payment Requests to AV collection references."""

import frappe
from erpnext.accounts.doctype.payment_request.payment_request import get_amount
from frappe.utils import now_datetime, validate_email_address

from av_payments_tz.core.access import ADMIN, OPERATOR, require_company, require_role
from av_payments_tz.core.configuration import CONFIG, SETTINGS, TRANSACTION
from av_payments_tz.core.contracts import CHECKOUT, CREATE, ProviderError, money
from av_payments_tz.core.lifecycle import key

PAYMENT_REQUEST = "Payment Request"
SOURCES = ("Sales Invoice", "Sales Order")


def enabled(*, hosted=False):
    settings = frappe.get_single(SETTINGS)
    return bool(
        settings.enabled
        and settings.enable_native_payment_requests
        and (not hosted or settings.enable_hosted_checkout)
    )


def handoff_enabled(settings):
    return bool(
        settings.enabled
        and settings.environment == "Sandbox"
        and settings.enable_native_payment_requests
        and settings.enable_hosted_checkout
        and settings.enable_checkout_handoff
    )


def check_access(request):
    require_role(ADMIN, OPERATOR)
    request.check_permission("read")
    require_company(request.company)


def supported_request(request):
    return (
        request.docstatus == 1
        and request.status == "Requested"
        and request.payment_request_type == "Inward"
        and request.party_type == "Customer"
        and request.reference_doctype in SOURCES
        and request.reference_name
        and not request.get("payment_gateway_account")
        and not request.get("payment_gateway")
        and not request.get("payment_url")
        and not request.get("is_a_subscription")
        and request.get("payment_channel") != "Phone"
    )


def eligible_amount(request, source):
    if (
        not supported_request(request)
        or source.docstatus != 1
        or source.company != request.company
        or source.currency != request.currency
        or source.customer != request.party
        or request.get("party_account_currency") not in (None, "", request.currency)
        or source.get("is_return")
        or source.status in ("Closed", "On Hold", "Completed", "Cancelled")
    ):
        raise ProviderError("payment_request_ineligible")
    try:
        amount = money(request.grand_total)
        if amount != money(request.outstanding_amount, positive=False) or amount > money(
            get_amount(source), positive=False
        ):
            raise ValueError
    except ValueError:
        raise ProviderError("payment_request_amount_changed") from None
    return amount


def transaction_key(request):
    return key(request.company, CREATE, key(PAYMENT_REQUEST, request.name))


def get_collection(request, *, for_update=False):
    name = frappe.db.get_value(TRANSACTION, transaction_key(request), for_update=for_update)
    if not name:
        return None
    doc = frappe.get_doc(TRANSACTION, name)
    doc.check_permission("read")
    if doc.payment_request != request.name:
        frappe.throw("This request identifier is already in use.")
    reference = None
    if doc.operation != CHECKOUT and doc.status == "Pending" and supported_request(request):
        source = frappe.get_doc(request.reference_doctype, request.reference_name)
        source.check_permission("read")
        try:
            if eligible_amount(request, source) == money(doc.amount):
                reference = doc.reference
        except ProviderError:
            pass
    return {
        "name": doc.name,
        "status": doc.status,
        "reference": reference,
        "hosted_checkout": doc.operation == CHECKOUT,
        "customer_link_active": bool(doc.checkout_handoff_digest),
        "amount": doc.amount,
        "currency": doc.currency,
    }


@frappe.whitelist(methods=["GET"])
def get_action(name):
    request = frappe.get_doc(PAYMENT_REQUEST, name)
    check_access(request)
    return {
        "can_queue": bool(enabled() and supported_request(request)),
        "can_checkout": bool(enabled(hosted=True) and supported_request(request)),
        "can_share_checkout": handoff_enabled(frappe.get_single(SETTINGS)),
        "collection": get_collection(request),
    }


@frappe.whitelist(methods=["POST"])
def queue_reference(name, mobile):
    return queue_native(name, mobile, CREATE)


@frappe.whitelist(methods=["POST"])
def queue_checkout(name, mobile):
    return queue_native(name, mobile, CHECKOUT)


def queue_native(name, mobile, operation):
    from av_payments_tz.core.api import queue_collection

    request = frappe.get_doc(PAYMENT_REQUEST, name, for_update=True)
    check_access(request)
    existing = get_collection(request, for_update=True)
    if existing:
        return existing
    if not enabled(hosted=operation == CHECKOUT):
        frappe.throw(
            "Enable Native Payment Requests and the selected collection operation in AV Payments Settings."
        )
    if not supported_request(request):
        frappe.throw("Select a submitted inward Payment Request with no payment gateway.")
    source = frappe.get_doc(request.reference_doctype, request.reference_name, for_update=True)
    source.check_permission("read")
    try:
        amount = eligible_amount(request, source)
    except ProviderError as error:
        frappe.throw(f"The Payment Request cannot be collected ({error.code}).")
    if operation == CHECKOUT and not validate_email_address(request.email_to or ""):
        frappe.throw("Set the payer email on the Payment Request before queuing checkout.")
    return queue_collection(
        request.company,
        key(PAYMENT_REQUEST, request.name),
        amount,
        source.customer_name,
        mobile,
        f"Payment Request {request.name}",
        currency=request.currency,
        sales_invoice=source.name if source.doctype == "Sales Invoice" else None,
        sales_order=source.name if source.doctype == "Sales Order" else None,
        native_request=request.name,
        operation=operation,
    )


def guard_cancel(doc, method=None):
    frappe.db.get_value(PAYMENT_REQUEST, doc.name, for_update=True)
    if frappe.db.get_value(
        TRANSACTION,
        {
            "payment_request": doc.name,
            "status": ["in", ["Submitted", "Pending", "Review", "Succeeded"]],
        },
        for_update=True,
    ):
        frappe.throw("Resolve the active AV collection before cancelling this Payment Request.")


def checkout_record(name, *, for_update=False):
    request = frappe.get_doc(PAYMENT_REQUEST, name)
    check_access(request)
    doc = frappe.get_doc(TRANSACTION, transaction_key(request), for_update=for_update)
    doc.check_permission("read")
    if doc.payment_request != request.name or doc.operation != CHECKOUT:
        frappe.throw("No hosted checkout is linked to this Payment Request.")
    frappe.get_doc(request.reference_doctype, request.reference_name).check_permission("read")
    return request, doc


def checkout_context(name, *, for_update=False):
    from av_payments_tz.core.api import checked_adapter

    request, doc = checkout_record(name, for_update=for_update)
    if not enabled(hosted=True):
        frappe.throw("Hosted checkout is disabled.")
    adapter = checked_adapter(frappe.get_doc(CONFIG, doc.configuration), CHECKOUT)
    return request, doc, adapter


@frappe.whitelist(methods=["POST"])
def checkout_link(name):
    request, doc, adapter = checkout_context(name)
    try:
        return validated_checkout_url(request, doc, adapter)
    except ProviderError as error:
        frappe.throw(f"The checkout link is unavailable ({error.code}).")


def validated_checkout_url(request, doc, adapter):
    if doc.status != "Pending" or not doc.checkout_expires_at or doc.checkout_expires_at <= now_datetime():
        raise ProviderError("checkout_link_unavailable")
    source = frappe.get_doc(request.reference_doctype, request.reference_name)
    if eligible_amount(request, source) != money(doc.amount) or request.currency != doc.currency:
        raise ProviderError("payment_request_amount_changed")
    return adapter.validate_checkout_url(doc.get_password("checkout_url", raise_exception=False))


@frappe.whitelist(methods=["POST"])
def checkout_status(name):
    _, doc, adapter = checkout_context(name)
    if doc.status not in ("Pending", "Review"):
        frappe.throw("The checkout has no provider result to verify.")
    try:
        return adapter.query_status(doc.reference, money(doc.amount))
    except ProviderError as error:
        frappe.throw(f"Unable to verify provider status ({error.code}).")
