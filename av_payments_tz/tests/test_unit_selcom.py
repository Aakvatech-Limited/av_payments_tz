import base64
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock

import requests

from av_payments_tz.core.contracts import HostedCheckout, ProviderError
from av_payments_tz.providers.selcom.adapter import Selcom, allowed_url, headers


class SelcomContracts(TestCase):
    def setUp(self):
        self.transport = MagicMock()
        self.cfg = SimpleNamespace(
            environment="Sandbox",
            currency="TZS",
            merchant_id="MERCHANT-SANDBOX",
            selcom_api_host="sandbox.example.test",
            get_password=lambda name, **kwargs: {"selcom_api_key": "demo", "selcom_api_secret": "test"}[name],
        )
        self.adapter = Selcom(
            self.cfg,
            transport=self.transport,
            api_hosts=["sandbox.example.test"],
            checkout_hosts=["checkout.example.test"],
            clock=lambda: datetime.fromisoformat("2026-12-06T09:00:00+03:00"),
        )
        self.checkout = HostedCheckout(
            "AV1", "Test Customer", "test@example.test", "255700000001", Decimal("100"), "TZS"
        )

    def response(self, data):
        import json

        response = self.transport.request.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [json.dumps(data).encode()]

    def test_signature_depends_on_field_order(self):
        timestamp = "2026-12-06T09:00:00+03:00"
        a = headers("demo", "test", timestamp, {"order_id": "AV1", "amount": 100})
        b = headers("demo", "test", timestamp, {"amount": 100, "order_id": "AV1"})
        self.assertEqual(a["Signed-Fields"], "order_id,amount")
        self.assertEqual(a["Authorization"], "SELCOM ZGVtbw==")
        self.assertEqual(a["Digest-Method"], "HS256")
        self.assertEqual(a["Digest"], "Uq6MX1XZV9uHuhOMgLnFTdRMhgZgoKLEfuE611JBbWk=")
        self.assertNotEqual(a["Digest"], b["Digest"])

    def test_minimal_order_and_tls(self):
        url = "https://checkout.example.test/session/123"
        self.response(
            {
                "resultcode": "000",
                "result": "SUCCESS",
                "data": [{"payment_gateway_url": base64.b64encode(url.encode()).decode()}],
            }
        )
        self.assertEqual(self.adapter.create_checkout(self.checkout), url)
        args, options = self.transport.request.call_args
        self.assertEqual(args, ("POST", "https://sandbox.example.test/v1/checkout/create-order-minimal"))
        self.assertEqual(options["json"]["amount"], 100)
        self.assertEqual(options["json"]["order_id"], "AV1")
        self.assertEqual(options["headers"]["Signed-Fields"], ",".join(options["json"]))
        self.assertTrue(options["verify"])
        self.assertFalse(options["allow_redirects"])

    def test_provider_outage_has_uncertain_mutation(self):
        self.transport.request.side_effect = requests.ReadTimeout("sensitive provider detail")
        with self.assertRaisesRegex(ProviderError, "^selcom_transport_error$") as error:
            self.adapter.create_checkout(self.checkout)
        self.assertTrue(error.exception.uncertain)
        self.assertFalse(error.exception.retryable)

    def test_status_pins_order_and_amount(self):
        self.response(
            {
                "resultcode": "000",
                "result": "SUCCESS",
                "data": [{"order_id": "AV1", "amount": "100.00", "payment_status": "COMPLETED"}],
            }
        )
        self.assertEqual(self.adapter.query_status("AV1", Decimal("100")), "COMPLETED")
        with self.assertRaisesRegex(ProviderError, "selcom_order_status_invalid"):
            self.adapter.query_status("AV1", Decimal("101"))

    def test_non_sandbox_is_refused(self):
        self.cfg.environment = "Production"
        with self.assertRaisesRegex(ProviderError, "selcom_sandbox_tzs_only"):
            self.adapter.create_checkout(self.checkout)
        self.transport.request.assert_not_called()

    def test_unapproved_checkout_urls(self):
        hosts = {"checkout.example.test"}
        for url in (
            "http://checkout.example.test/order",
            "https://checkout.example.test@attacker.example/order",
            "https://checkout.example.test.attacker.example/order",
            "https://checkout.example.test:444/order",
            "https://checkout.example.test\\attacker.example/order",
        ):
            with self.subTest(url=url):
                self.assertFalse(allowed_url(url, hosts))
