import base64
import stat
import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import paramiko

from av_payments_tz.providers.nmb_statement import mt940, transport


def sample(
    date_code="261210",
    account="BANK-TEST-ACCOUNT",
    currency="TZS",
    number="17",
    opening="0,00",
    closing="7,50",
    entries=None,
):
    if entries is None:
        entries = (
            f":61:{date_code}C10,00NTRFCREDIT//NMB001",
            ":86:Synthetic receipt",
            f":61:{date_code}RC2,50NTRFREVERSAL//NMB002",
            ":86:Synthetic reversal",
        )
    lines = [
        ":20:TEST-ONLY",
        f":25:{account}",
        f":28C:{number}",
        f":60F:C{date_code}{currency}{opening}",
        *entries,
        f":62F:C{date_code}{currency}{closing}",
    ]
    return ("\r\n".join(lines) + "\r\n").encode()


class MT940Tests(unittest.TestCase):
    def test_reversal_balances_currency_narrative_and_dates(self):
        (statement,) = mt940.parse(sample(currency="USD"), "utf-8")
        self.assertEqual(statement.closing.amount, Decimal("7.50"))
        self.assertEqual(statement.closing.currency, "USD")
        self.assertEqual(statement.entries[1].amount, Decimal("-2.50"))
        self.assertEqual(statement.entries[0].description, "Synthetic receipt")
        self.assertEqual(statement.entries[0].date, date(2026, 12, 10))
        self.assertEqual(mt940.booking_date(date(2026, 12, 31), "0102"), date(2027, 1, 2))

    def test_swift_envelope_and_multiple_statements(self):
        framed = (
            b"{1:F01BANKTESTXXXX0000000000}{2:I940BANKTESTXXXXN}{4:\r\n"
            + sample()
            + b":64:C261210TZS7,50\r\n-}{5:{CHK:TEST}}\r\n"
        )
        statements = mt940.parse(framed + sample(number="18"), "utf-8")
        self.assertEqual([statement.number for statement in statements], [17, 18])

    def test_rejects_bad_totals_missing_closing_and_unrecognized_fields(self):
        invalid = (
            (sample(closing="20,00"), "statement_balance_or_dates_mismatch"),
            (sample().split(b":62")[0], "missing_closing_balance"),
            (sample().replace(b":61:", b":92:"), "unsupported_statement_field"),
            (sample().replace(b"261210", b"261232"), "invalid_or_incomplete_mt940"),
        )
        for data, message in invalid:
            with self.subTest(message=message), self.assertRaisesRegex(mt940.StatementError, message):
                mt940.parse(data, "utf-8")

    def test_preserves_two_equivalent_lines_and_debit_reversal(self):
        entries = [":61:261210RD3,75NTRFNONREF", ":61:261210C3,75NTRFNONREF"]
        (statement,) = mt940.parse(sample(entries=entries), "utf-8")
        self.assertEqual([row.amount for row in statement.entries], [Decimal("3.75"), Decimal("3.75")])


class SFTPTests(unittest.TestCase):
    def setUp(self):
        self.identity = paramiko.RSAKey.generate(2048)
        stream = StringIO()
        self.identity.write_private_key(stream, password="test-only")
        self.secret = stream.getvalue()
        self.settings = SimpleNamespace(
            host="bank.example.test",
            port=2222,
            username="fixture",
            host_public_key=f"{self.identity.get_name()} {self.identity.get_base64()}",
        )

    @patch.object(paramiko, "SSHClient")
    def test_pins_host_key_and_disables_ambient_authentication(self, client_class):
        client = client_class.return_value.__enter__.return_value
        with transport.connect(self.settings, self.secret, "test-only"):
            pass
        client.get_host_keys.return_value.add.assert_called_once_with(
            "[bank.example.test]:2222", "ssh-rsa", self.identity
        )
        self.assertIsInstance(client.set_missing_host_key_policy.call_args.args[0], paramiko.RejectPolicy)
        kwargs = client.connect.call_args.kwargs
        self.assertFalse(kwargs["look_for_keys"])
        self.assertFalse(kwargs["allow_agent"])
        self.assertEqual(kwargs["pkey"], self.identity)

    @patch.object(paramiko, "SSHClient")
    def test_wrong_host_key_closes_connection_and_never_opens_sftp(self, client_class):
        client = client_class.return_value.__enter__.return_value
        supplied = paramiko.RSAKey.generate(2048)
        client.connect.side_effect = paramiko.BadHostKeyException(self.settings.host, supplied, self.identity)
        with self.assertRaisesRegex(transport.FeedError, "bank_host_key_mismatch"):
            with transport.connect(self.settings, self.secret, "test-only"):
                self.fail("A mismatched host must not return an SFTP session")
        client.open_sftp.assert_not_called()
        client_class.return_value.__exit__.assert_called_once()

    def test_rejects_malformed_host_key_and_wrong_private_key_passphrase(self):
        public = base64.b64encode(b"invalid").decode()
        with self.assertRaisesRegex(transport.FeedError, "invalid_host_key"):
            transport.host_key(f"ssh-rsa {public}")
        with self.assertRaisesRegex(transport.FeedError, "invalid_private_key"):
            transport.private_key(self.secret, "wrong")

    def test_incomplete_download_is_retryable_and_symlinks_are_filtered(self):
        data = sample()
        entry = SimpleNamespace(filename="stmt.sta", st_mode=stat.S_IFREG, st_mtime=100, st_size=len(data))
        link = SimpleNamespace(filename="link.sta", st_mode=stat.S_IFLNK, st_mtime=100, st_size=len(data))
        sftp = MagicMock()
        sftp.listdir_iter.return_value = iter([link, entry])
        self.assertEqual(transport.list_files(sftp, "/in", "*.sta", 600), [entry])
        sftp.lstat.return_value = entry
        sftp.open.return_value.__enter__.return_value = BytesIO(data[:-10])
        with self.assertRaisesRegex(transport.FeedError, "remote_file_changed") as caught:
            transport.read_file(sftp, "/in", entry)
        self.assertTrue(caught.exception.retryable)
        sftp.open.return_value.__enter__.return_value = BytesIO(data)
        self.assertEqual(transport.read_file(sftp, "/in", entry), data)
        sftp.open.assert_called_with("/in/stmt.sta", "rb")
