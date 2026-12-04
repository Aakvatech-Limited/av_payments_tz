import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import requests

from av_payments_tz.core.contracts import CANCEL, CREATE, RECONCILE, Collection, ProviderError, money
from av_payments_tz.core.lifecycle import key, retry_delay, transition
from av_payments_tz.providers.tcb_cms.adapter import TCBCMS


class TestTCBCMS(unittest.TestCase):
    def setUp(self):
        secrets = {
            "partner_code": "TEST-PARTNER",
            "reconciliation_code": "TEST-ACCOUNT",
            "reference_url": "https://bank.example/reference/test",
            "cancellation_url": "https://bank.example/cancellation/test",
            "reconciliation_url": "https://bank.example/reconciliation/test",
        }
        self.profile = SimpleNamespace(
            api_host="bank.example",
            profile_id="00123000",
            reference_prefix="999TEST",
            expiry_parameter="expireDate",
            get_password=lambda name, **kwargs: secrets.get(name),
        )
        self.config = SimpleNamespace(
            tcb_cms_settings=[self.profile],
            currency="TZS",
            environment="Sandbox",
            enabled_operations="\n".join((CREATE, CANCEL, RECONCILE)),
        )
        self.transport = MagicMock()
        self.adapter = TCBCMS(self.config, transport=self.transport, sandbox_hosts=["bank.example"])
        self.collection = Collection(
            "999TEST4567",
            "999TEST1234",
            "Example Payer",
            "255700000000",
            "Invoice payment",
            Decimal("350000.00"),
            "TZS",
            "Partial",
            date(2030, 5, 1),
        )

    def respond(self, body, status=200):
        response = self.transport.post.return_value.__enter__.return_value
        response.status_code = status
        response.iter_content.return_value = [body.encode()]

    def test_reference_and_partial_payload(self):
        self.respond('[{"Status":0,"Message":"Success"}]')
        self.adapter.validate_configuration()
        self.adapter.initiate(self.collection)
        request = self.transport.post.call_args
        self.assertEqual(request.args[0], "https://bank.example/reference/test")
        self.assertEqual(
            request.kwargs["data"],
            {
                "partnerCode": "TEST-PARTNER",
                "profileID": "00123000",
                "reference": "999TEST4567",
                "relatedRef": "999TEST1234",
                "name": "Example Payer",
                "mobile": "255700000000",
                "message": "Invoice payment",
                "amount": "350000.00",
                "paymentOption": "Partial",
                "expireDate": "2030-05-01",
            },
        )
        self.assertEqual(request.kwargs["timeout"], (15, 60))
        self.assertIs(request.kwargs["verify"], True)
        self.assertIs(request.kwargs["allow_redirects"], False)

    def test_configurable_timeouts_and_diagnostics(self):
        self.profile.connect_timeout = 25
        self.profile.read_timeout = 90
        self.respond("[]")
        self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertEqual(self.transport.post.call_args.kwargs["timeout"], (25, 90))
        self.assertEqual(self.adapter.diagnostics["http_status"], 200)
        self.profile.enable_diagnostic_logging = 0
        self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertEqual(self.adapter.diagnostics, {})
        self.profile.connect_timeout = 61
        with self.assertRaises(ProviderError):
            self.adapter.validate_configuration()

    def test_exception_diagnostics_do_not_expose_credentials(self):
        self.transport.post.side_effect = requests.ConnectTimeout("secret URL")
        with self.assertRaises(ProviderError):
            self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertEqual(self.adapter.diagnostics["exception_type"], "ConnectTimeout")
        self.assertNotIn("secret URL", str(self.adapter.diagnostics))
        self.profile.log_exception_details = 0
        with self.assertRaises(ProviderError):
            self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertNotIn("exception_type", self.adapter.diagnostics)

    def test_cancel_json(self):
        self.respond('{"status":0,"message":"Success"}')
        self.adapter.cancel("999TEST4567")
        self.assertEqual(
            self.transport.post.call_args.kwargs["json"],
            {
                "partnerCode": "TEST-PARTNER",
                "acctNo": "00123000",
                "refNo": "999TEST4567",
            },
        )

    def test_bank_reconciliation(self):
        self.respond(
            '[{"ptid":"R1","acct_no":"00123000","reference":"999TEST4567",'
            '"amount":"150000.00","trans_date":"2030-05-02 15:30:00.000"}]'
        )
        rows = self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertEqual(
            self.transport.post.call_args.kwargs["data"],
            {
                "partnerCode": "TEST-ACCOUNT",
                "startDate": "2030-05-01",
                "endDate": "2030-05-03",
            },
        )
        self.assertEqual(
            (rows[0].external_id, rows[0].currency, rows[0].amount, rows[0].settled_on),
            ("R1", "TZS", Decimal("150000.00"), "2030-05-02"),
        )

    def test_notification_requires_timezone_and_currency(self):
        payload = {
            "status": 0,
            "param": {
                "transaction_id": "N1",
                "reference": "999TEST4567",
                "account_no": "00123000",
                "amount": "350000.00",
                "currency": "TZS",
                "transaction_date": "2030-05-02T15:30:00+0300",
            },
        }
        event = self.adapter.parse_notification(payload)
        self.assertEqual(event.received_at, "2030-05-02T15:30:00+03:00")
        self.assertTrue(self.adapter.matches_account(event.account))
        payload["param"]["transaction_date"] = "2030-05-02T15:30:00"
        with self.assertRaises(ProviderError):
            self.adapter.parse_notification(payload)
        self.assertEqual(self.adapter.notification_ack(False)["Status"], 1)

    def test_read_timeout_never_replays_a_mutation(self):
        self.transport.post.side_effect = requests.ReadTimeout("endpoint must not appear in error")
        with self.assertRaises(ProviderError) as error:
            self.adapter.initiate(self.collection)
        self.assertEqual(error.exception.code, "read_timeout")
        self.assertTrue(error.exception.uncertain)
        self.assertFalse(error.exception.retryable)
        with self.assertRaises(ProviderError) as error:
            self.adapter.reconcile(date(2030, 5, 1), date(2030, 5, 3))
        self.assertTrue(error.exception.retryable)
        self.assertFalse(error.exception.uncertain)

    def test_connect_timeout_is_safe_to_retry(self):
        self.transport.post.side_effect = requests.ConnectTimeout()
        with self.assertRaises(ProviderError) as error:
            self.adapter.initiate(self.collection)
        self.assertTrue(error.exception.retryable)
        self.assertFalse(error.exception.uncertain)

    def test_http_redirect_and_invalid_status_are_uncertain(self):
        for response, status in (("redirect", 302), ('{"status":null}', 200), ("{", 200)):
            with self.subTest(status=status, response=response):
                self.respond(response, status)
                with self.assertRaises(ProviderError) as error:
                    self.adapter.cancel("REF")
                self.assertTrue(error.exception.uncertain)

    def test_configuration_rejects_unapproved_host_and_cleartext(self):
        for endpoint in (
            "http://bank.example/ref",
            "https://other.example/ref",
            "https://other.example@bank.example/ref",
            "https://bank.example:8080/ref",
        ):
            with self.subTest(endpoint=endpoint):
                self.profile.get_password = lambda *args, **kwargs: endpoint
                with self.assertRaises(ProviderError):
                    self.adapter.endpoint(CREATE)
        self.transport.post.assert_not_called()


class TestContracts(unittest.TestCase):
    def test_amount_validation(self):
        self.assertEqual(money("3000.03"), Decimal("3000.03"))
        self.assertEqual(money(0, positive=False), 0)
        for invalid in ("0", "-1", "1.011", "NaN", "Infinity", "1e12", None):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                money(invalid)

    def test_reconciliation_transition_and_retry_cap(self):
        transaction = SimpleNamespace(status="Pending")
        transition(transaction, "Succeeded")
        with self.assertRaises(ValueError):
            transition(transaction, "Cancelled")
        self.assertEqual([retry_delay(attempt, 300) for attempt in (1, 2, 3, 20)], [300, 600, 1200, 3600])
        self.assertNotEqual(key("value", None), key("value", "None"))
