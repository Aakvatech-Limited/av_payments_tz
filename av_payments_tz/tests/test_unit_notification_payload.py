from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from unittest import TestCase

from av_payments_tz.core import notification_payload
from av_payments_tz.core.contracts import Notification


class NotificationPayloadTests(TestCase):
    def setUp(self):
        self.event = Notification(
            "MOCK-ID", "MOCK-REF", "1234", Decimal("100.00"), "TZS", "2026-12-01T15:30:00+03:00"
        )

    def fingerprint(self, event):
        return notification_payload.fingerprint(event, datetime.fromisoformat(event.received_at))

    def test_decode_preserves_decimal_and_allows_field_reuse_in_separate_objects(self):
        self.assertEqual(
            notification_payload.decode(b'{"amount":0.10,"param":{"amount":1.001}}'),
            {"amount": Decimal("0.10"), "param": {"amount": Decimal("1.001")}},
        )

    def test_rejects_ambiguous_or_invalid_json(self):
        for raw in (
            b'{"status":1,"status":0}',
            b'{"param":{"amount":10,"amoun\\u0074":100}}',
            b'{"param":{"amount":NaN}}',
            b'{"param":{"amount":Infinity}}',
            b'{"param":{"amount":-Infinity}}',
            b'[{"status":0}]',
            b'{"param":',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                notification_payload.decode(raw)

    def test_replay_fingerprint_uses_the_instant_and_all_evidence_fields(self):
        saved = self.fingerprint(self.event)
        equivalent = replace(self.event, received_at="2026-12-01T12:30:00Z")
        self.assertTrue(
            notification_payload.matches_fingerprint(saved, self.fingerprint(equivalent), equivalent)
        )
        for revision in (
            {"external_id": "MOCK-OTHER"},
            {"reference": "MOCK-OTHER"},
            {"account": "5678"},
            {"amount": Decimal("101.00")},
            {"currency": "USD"},
            {"received_at": "2026-12-01T12:30:01Z"},
        ):
            with self.subTest(revision=revision):
                event = replace(self.event, **revision)
                self.assertFalse(
                    notification_payload.matches_fingerprint(saved, self.fingerprint(event), event)
                )

    def test_legacy_digest_still_accepts_the_original_event_only(self):
        saved = sha256(repr(self.event).encode()).hexdigest()
        self.assertTrue(
            notification_payload.matches_fingerprint(saved, self.fingerprint(self.event), self.event)
        )
        equivalent_offset = replace(self.event, received_at="2026-12-01T12:30:00Z")
        self.assertFalse(
            notification_payload.matches_fingerprint(
                saved, self.fingerprint(equivalent_offset), equivalent_offset
            )
        )
