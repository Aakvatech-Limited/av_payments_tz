"""A trusted forwarding service must authenticate the bank before forwarding any callback."""

import hmac
import json
from datetime import datetime
from decimal import InvalidOperation
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, get_system_timezone, now_datetime
from werkzeug.wrappers import Response

from av_payments_tz.core import notification_payload
from av_payments_tz.core.api import new_document
from av_payments_tz.core.configuration import CONFIG, EVENT, TRANSACTION, active_adapter, settings_for_work
from av_payments_tz.core.contracts import CREATE, ProviderError
from av_payments_tz.core.lifecycle import key

MAX_NOTIFICATION_SIZE = 16_384


def reply(payload, status=200):
    return Response(json.dumps(payload), status=status, mimetype="application/json")


def authenticated(configuration, token):
    if not token or len(token) > 128 or not token.isascii() or not configuration.receive_notifications:
        return False
    for field, eligible in (
        ("callback_token", True),
        (
            "previous_callback_token",
            configuration.previous_token_valid_until
            and get_datetime(configuration.previous_token_valid_until) >= now_datetime(),
        ),
    ):
        saved = configuration.get_password(field, raise_exception=False)
        if eligible and saved and hmac.compare_digest(token, saved):
            return True
    return False


@frappe.whitelist(allow_guest=True, methods=["POST"])
def notification(configuration=None):
    if not isinstance(configuration, str) or not configuration.isalnum() or len(configuration) > 32:
        return reply({"error": "Unauthorized"}, 401)
    if not frappe.db.exists(CONFIG, configuration):
        return reply({"error": "Unauthorized"}, 401)
    config = frappe.get_doc(CONFIG, configuration)
    if not authenticated(config, frappe.request.headers.get("X-AV-Payments-Token")):
        return reply({"error": "Unauthorized"}, 401)
    try:
        adapter = active_adapter(config, CREATE, settings_for_work())
    except ProviderError:
        return reply({"error": "Collection route unavailable"}, 503)
    if not adapter.supports_notification:
        return reply({"error": "Collection route unavailable"}, 503)
    raw = frappe.request.get_data(cache=True)
    if len(raw) > MAX_NOTIFICATION_SIZE:
        return reply({"error": "Notification too large"}, 413)
    try:
        event = adapter.parse_notification(notification_payload.decode(raw))
        instant = datetime.fromisoformat(event.received_at)
        received_at = instant.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)
        if received_at.year < 1000:
            raise ValueError("Notification timestamp is outside the database date range")
        digest = notification_payload.fingerprint(event, instant)
    except ValueError, OverflowError, RecursionError, InvalidOperation, ProviderError:
        return reply({"error": "Invalid notification"}, 400)
    if not adapter.matches_account(event.account) or config.currency != event.currency:
        return reply({"error": "Invalid collection account or currency"}, 400)

    docname = frappe.db.get_value(TRANSACTION, {"provider_reference_key": key(config.name, event.reference)})
    doc = frappe.get_doc(TRANSACTION, docname, for_update=True) if docname else None
    event_key = key(config.name, event.external_id)
    frappe.db.savepoint("payment_event")
    try:
        new_document(
            EVENT,
            event_key=event_key,
            company=config.company,
            configuration=config.name,
            transaction=doc.name if doc else None,
            reference=event.reference,
            bank_transaction_id=event.external_id,
            amount=str(event.amount),
            currency=event.currency,
            received_at=received_at,
            payload_digest=digest,
            outcome="Awaiting Bank Reconciliation" if doc else "Unknown Reference",
        )
    except frappe.DuplicateEntryError, frappe.UniqueValidationError:
        frappe.db.rollback(save_point="payment_event")
        saved = frappe.db.get_value(
            EVENT, event_key, ["payload_digest", "transaction"], as_dict=True, for_update=True
        )
        if not saved or not notification_payload.matches_fingerprint(saved.payload_digest, digest, event):
            return reply({"error": "Conflicting notification"}, 409)
        doc = saved.transaction
    return reply(adapter.notification_ack(bool(doc)))
