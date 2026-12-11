import unittest
from decimal import Decimal

from av_payments_tz.core.tanqr.codec import Merchant, crc, decode, encode, parse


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
        self.assertEqual(decode(encode(self.merchant, "20.50")),
                         (self.merchant, Decimal("20.50"), False, None))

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

    def test_no_dynamic_reference(self):
        with self.assertRaises(ValueError):
            encode(self.merchant, "100", dynamic=True)
