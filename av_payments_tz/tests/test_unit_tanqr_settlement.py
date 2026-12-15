import unittest

from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.core.tanqr.settlement import match_sweep, validate_mapping


class TestMerchantSettlement(unittest.TestCase):
    def test_mapping(self):
        merchant = ("MERCHANT", "Merchant - C", "C", "TZS")
        main = ("MAIN", "Main - C", "C", "TZS")
        validate_mapping("Direct", merchant, None, "C", "TZS")
        validate_mapping("Merchant Sweep", merchant, main, "C", "TZS")
        for target in (
            None,
            merchant,
            ("MAIN", "Merchant - C", "C", "TZS"),
            ("MAIN", "Main - D", "D", "TZS"),
            ("MAIN", "Main - C", "C", "USD"),
        ):
            with self.subTest(target=target), self.assertRaises(ProviderError):
                validate_mapping("Merchant Sweep", merchant, target, "C", "TZS")
        with self.assertRaises(ProviderError):
            validate_mapping("Direct", merchant, main, "C", "TZS")

    def test_sweep_evidence(self):
        debit = dict(
            kind="Sweep Debit",
            account="MERCHANT",
            reference="S-001",
            company="C",
            currency="TZS",
            amount="998000",
        )
        credit = dict(debit, kind="Sweep Credit", account="MAIN")

        def matches(row):
            return match_sweep(debit, row, merchant_account="MERCHANT", settlement_account="MAIN")

        self.assertTrue(matches(credit))
        for changes in (
            {"kind": "Customer Receipt"},
            {"reference": "S-002"},
            {"company": "D"},
            {"currency": "USD"},
            {"account": "OTHER"},
            {"amount": "1000000"},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(matches(dict(credit, **changes)))
