"""Exchange an expiring sandbox checkout link for its approved provider URL."""

import re
from hashlib import sha256
from secrets import token_urlsafe
from urllib.parse import urlsplit

import frappe
from frappe.rate_limiter import rate_limit
from werkzeug.utils import redirect
from werkzeug.wrappers import Response

from av_payments_tz.core.configuration import CONFIG, SETTINGS, TRANSACTION, active_adapter
from av_payments_tz.core.contracts import CHECKOUT, ProviderError
from av_payments_tz.core.payment_request import (
    PAYMENT_REQUEST,
    checkout_context,
    checkout_record,
    handoff_enabled,
    supported_request,
    transaction_key,
    validated_checkout_url,
)

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


@frappe.whitelist(methods=["POST"])
def issue_link(name):
    request, doc, adapter = checkout_context(name, for_update=True)
    if not handoff_enabled(frappe.get_single(SETTINGS)):
        frappe.throw("Sandbox Customer Checkout Links are disabled.")
    origin = frappe.conf.get("host_name") or ""
    try:
        parts = urlsplit(origin)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
            or re.search(r"[\s\\\x00-\x1f]", origin)
        ):
            raise ValueError
    except ValueError:
        frappe.throw("Configure the site's public HTTPS host_name before sharing checkout links.")
    try:
        validated_checkout_url(request, doc, adapter)
    except ProviderError as error:
        frappe.throw(f"The checkout link is unavailable ({error.code}).")

    token = token_urlsafe(32)
    frappe.db.set_value(TRANSACTION, doc.name, "checkout_handoff_digest", token_digest(token))
    return f"https://{parts.netloc}/av-sandbox-checkout#{token}"


def token_digest(token):
    return sha256(token.encode("ascii")).hexdigest()


@frappe.whitelist(methods=["POST"])
def revoke_link(name):
    _, doc = checkout_record(name, for_update=True)
    if not doc.checkout_handoff_digest:
        return False
    frappe.db.set_value(TRANSACTION, doc.name, "checkout_handoff_digest", None)
    return True


def resolve_handoff(token):
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
        return None
    settings = frappe.get_single(SETTINGS)
    if not handoff_enabled(settings):
        return None
    name = frappe.db.get_value(TRANSACTION, {"checkout_handoff_digest": token_digest(token)})
    if not name:
        return None
    try:
        doc = frappe.get_doc(TRANSACTION, name)
        if doc.operation != CHECKOUT or not doc.payment_request:
            return None
        request = frappe.get_doc(PAYMENT_REQUEST, doc.payment_request)
        if (
            not supported_request(request)
            or transaction_key(request) != doc.name
            or request.company != doc.company
            or request.reference_name != (doc.sales_invoice or doc.sales_order)
        ):
            return None
        configuration = frappe.get_doc(CONFIG, doc.configuration)
        if (configuration.company, configuration.provider, configuration.currency) != (
            doc.company,
            doc.provider,
            doc.currency,
        ):
            return None
        adapter = active_adapter(configuration, CHECKOUT, settings)
        destination = validated_checkout_url(request, doc, adapter)
        return request, doc, adapter, destination
    except ProviderError, frappe.DoesNotExistError, ValueError:
        return None


def resolve_checkout(token):
    context = resolve_handoff(token)
    return context[3] if context else None


def customer_message(status):
    if status in ("PENDING", "INPROGRESS"):
        return {
            "state": "waiting",
            "message": "The payment provider reports that this sandbox order is still awaiting payment.",
        }
    if status == "COMPLETED":
        return {
            "state": "completed",
            "message": (
                "The payment provider reports that this sandbox order is completed. "
                "ERPNext settlement is not yet confirmed."
            ),
        }
    if status in ("CANCELLED", "USERCANCELLED"):
        return {
            "state": "cancelled",
            "message": "The payment provider reports that this sandbox order is cancelled.",
        }
    if status == "REJECTED":
        return {
            "state": "rejected",
            "message": "The payment provider reports that this sandbox order was rejected.",
        }
    return {
        "state": "unavailable",
        "message": "Checkout status is unavailable. Ask the sender to review the Payment Request.",
    }


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=60, methods=["POST"])
def checkout_status(token):
    context = resolve_handoff(token)
    if not context:
        return customer_message(None)
    _, doc, adapter, _ = context
    try:
        return customer_message(adapter.query_status(doc.reference, doc.amount))
    except ProviderError, ValueError:
        return customer_message(None)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60, methods=["POST"])
def open_checkout():
    destination = resolve_checkout(frappe.request.form.get("token"))
    response = (
        redirect(destination, code=303)
        if destination
        else Response(
            "Checkout link unavailable. Ask the sender for a current link.", 404, mimetype="text/plain"
        )
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response
