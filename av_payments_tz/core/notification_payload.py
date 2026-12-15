"""Strict JSON decoding and replay fingerprints for payment notifications."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from av_payments_tz.core.lifecycle import key


def _unique_members(pairs):
    members = {}
    for name, value in pairs:
        if name in members:
            raise ValueError("Duplicate notification member")
        members[name] = value
    return members


def _reject_constant(_value):
    raise ValueError("Non-finite notification number")


def decode(raw):
    payload = json.loads(
        raw, parse_float=Decimal, parse_constant=_reject_constant, object_pairs_hook=_unique_members
    )
    if not isinstance(payload, dict):
        raise ValueError("Notification must be a JSON object")
    return payload


def fingerprint(event, received_at: datetime):
    return "v2:" + key(
        event.external_id,
        event.reference,
        event.account,
        event.amount,
        event.currency,
        received_at.astimezone(UTC).isoformat(),
    )


def matches_fingerprint(saved, current, event):
    if saved == current:
        return True
    # Pre-v2 events retain the original digest. Only an exact normalized legacy event can match it.
    return saved == sha256(repr(event).encode()).hexdigest()
