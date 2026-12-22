import base64
import unittest
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from av_payments_tz.core.contracts import TANQR, Adapter, ProviderError
from av_payments_tz.core.tanqr.codec import Merchant, crc, decode, encode, parse
from av_payments_tz.core.tanqr.renderer import png_data_uri
from av_payments_tz.core.tanqr.service import issue


class TestTANQR(unittest.TestCase):
    def setUp(self):
        self.merchant = Merchant("01001", "12345678", "TEST MERCHANT", "DSM", "5999", "12345")

    def test_crc_reference(self):
        self.assertEqual(crc("123456789"), "29B1")

    def test_bot_account_example(self):
        payload = encode(self.merchant, "1100000", dynamic=True, reference="0000123")
        self.assertEqual(parse(payload)["26"], "0014tz.go.bot.tips010501001020812345678")
        self.assertEqual(decode(payload), (self.merchant, Decimal("1100000"), True, "0000123"))

    def test_static(self):
        self.assertEqual(
            decode(encode(self.merchant, "20.50")), (self.merchant, Decimal("20.50"), False, None)
        )

    def test_bot_annex_static_vector(self):
        payload = (
            "00020101021126390014tz.go.bot.tips010501001020812345678"
            "5204581453038345802TZ5914YN RESTAURANTS6006DODOMA610541000"
            "622103080011234907051100263047D47"
        )
        self.assertEqual(
            decode(payload),
            (
                Merchant("01001", "12345678", "YN RESTAURANTS", "DODOMA", "5814", "41000"),
                None,
                False,
                None,
            ),
        )

    def test_amountless_static(self):
        payload = encode(self.merchant, store_label="00112349", terminal_label="11002")
        self.assertEqual(decode(payload), (self.merchant, None, False, None))
        self.assertEqual(parse(parse(payload)["62"]), {"03": "00112349", "07": "11002"})

    def test_dynamic_requires_amount(self):
        with self.assertRaises(ValueError):
            encode(self.merchant, dynamic=True, reference="123")

    def test_malformed(self):
        for value in ("", "000201000201", "000401", "0000", "AA0201", "0002a"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse(value)

    def test_checksum(self):
        payload = encode(self.merchant, "100")
        with self.assertRaises(ValueError):
            decode(payload[:-4] + "0000")

    def test_invalid_amount(self):
        for value in ("0", "-1", "1.001", "1e2", "NaN", "10000000000000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                encode(self.merchant, value)

    def test_renderer(self):
        data = png_data_uri(encode(self.merchant, "100"))
        self.assertTrue(base64.b64decode(data.split(",", 1)[1]).startswith(b"\x89PNG\r\n\x1a\n"))

    def test_adapter_boundary(self):
        tx = SimpleNamespace(
            direction="Inbound",
            status="Pending",
            currency="TZS",
            settled_amount=0,
            operation="Create Reference",
            payment_option="Exact",
            amount=100.0,
        )
        with self.assertRaises(ProviderError):
            issue(Adapter(), tx)
        merchant = self.merchant

        class Fixture(Adapter):
            capabilities = frozenset({TANQR})

            def tanqr_instructions(self, transaction):
                return merchant, "000123", None

        payload = issue(Fixture(), tx)
        self.assertEqual(decode(payload), (merchant, Decimal("100"), True, "000123"))
        tx.status = "Cancelled"
        with self.assertRaises(ProviderError):
            issue(Fixture(), tx)

    def test_provider_payload_must_match_transaction_instructions(self):
        tx = SimpleNamespace(
            direction="Inbound",
            status="Pending",
            currency="TZS",
            settled_amount=0,
            operation="Create Reference",
            payment_option="Exact",
            amount=100,
        )
        ref = "000123"
        adapter = Mock(spec=Adapter, capabilities={TANQR})
        payload = encode(self.merchant, "100", dynamic=True, reference=ref, store_label="BRANCH-1")
        adapter.tanqr_instructions.return_value = (self.merchant, ref, payload)
        self.assertEqual(issue(adapter, tx), payload)

        cases = {
            "empty": "",
            "boolean": False,
            "bytes": payload.encode("ascii"),
            "truncated": payload[:-1],
            "static": encode(self.merchant, "100", reference=ref),
            "wrong_amount": encode(self.merchant, "101", dynamic=True, reference=ref),
            "wrong_reference": encode(self.merchant, "100", dynamic=True, reference="000124"),
            "wrong_merchant": encode(
                replace(self.merchant, merchant_id="12345679"), "100", dynamic=True, reference=ref
            ),
        }
        for scenario, invalid in cases.items():
            adapter.tanqr_instructions.return_value = (self.merchant, ref, invalid)
            with (
                self.subTest(scenario=scenario),
                self.assertRaisesRegex(ProviderError, "tanqr_invalid_payload"),
            ):
                issue(adapter, tx)

        for invalid in (None, "", " ", 123):
            adapter.tanqr_instructions.return_value = (self.merchant, invalid, None)
            with (
                self.subTest(reference=invalid),
                self.assertRaisesRegex(ProviderError, "tanqr_reference_unavailable"),
            ):
                issue(adapter, tx)

    def test_no_dynamic_reference(self):
        with self.assertRaises(ValueError):
            encode(self.merchant, "100", dynamic=True)
