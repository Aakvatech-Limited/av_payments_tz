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


def resolve_checkout(token):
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
        return validated_checkout_url(request, doc, adapter)
    except ProviderError, frappe.DoesNotExistError, ValueError:
        return None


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
