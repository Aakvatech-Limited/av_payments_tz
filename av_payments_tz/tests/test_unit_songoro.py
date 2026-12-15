import copy
import json
from datetime import date
from types import SimpleNamespace
from unittest import TestCase

import requests

from av_payments_tz.core.contracts import STATEMENT, ProviderError, UnsupportedOperation
from av_payments_tz.providers.tcb_songoro.adapter import UAT_ORIGIN, Songoro, approved_origin, normalize


def statement(start="2026-02-01", end="2026-02-10", ref="STMT-1", lines=True, account="001122"):
    data = {
        "responseCode": "0",
        "requestRef": ref,
        "responseRef": "RESPONSE-1",
        "responseDate": f"{end}T18:10:03",
        "startDate": start,
        "endDate": end,
        "accountNumber": account,
        "currency": "TZS",
        "openingBalance": 5_000_000,
        "closingBalance": 5_000_000,
        "transactions": [],
    }
    if lines:
        data["closingBalance"] = 4_890_000
        data["transactions"].append(
            {
                "transactionRef": "LINE-1",
                "drCrInd": "DR",
                "amount": 110000,
                "runningBalance": 4_890_000,
                "narration": "Fixture transfer",
                "valueDate": f"{start} 10:15:00",
                "transactionDate": f"{start} 10:15:00",
            }
        )
    return data


def parse(data):
    return normalize(data, date(2026, 2, 1), date(2026, 2, 10), "STMT-1", "001122", "TZS")


class Response:
    def __init__(self, status, data=None):
        self.status_code = status
        self.body = data if isinstance(data, bytes) else json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, **kwargs):
        yield self.body


class Session:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        reply = next(self.responses)
        if isinstance(reply, Exception):
            raise reply
        return reply


def client(session, **kwargs):
    return Songoro(
        SimpleNamespace(
            client_id="fixture-id",
            timeout_seconds=5,
            max_window_days=14,
            statement_account="001122",
            currency="TZS",
        ),
        UAT_ORIGIN,
        "fixture-secret",
        session=session,
        delay=lambda _: None,
        **kwargs,
    )


def token(value):
    return Response(200, {"access_token": value, "token_type": "Bearer", "expires_in": 300})


class SongoroTest(TestCase):
    def test_read_only_and_approved_origins(self):
        bank = client(Session())
        self.assertEqual(bank.capabilities, {STATEMENT})
        for operation in (bank.get_balance, lambda: bank.reconcile(None, None)):
            with self.assertRaises(UnsupportedOperation):
                operation()
        self.assertEqual(approved_origin("UAT", None), UAT_ORIGIN)
        self.assertEqual(
            approved_origin("Production", "https://bank.tcbbank.co.tz"), "https://bank.tcbbank.co.tz"
        )
        for value in (
            None,
            "http://bank.tcbbank.co.tz",
            "https://uat.tcbbank.co.tz:8443",
            "https://bank.tcbbank.co.tz@evil.example",
            "https://bank.tcbbank.co.tz/api",
            "https://bank.tcbbank.co.tz.example",
            "https://bank.tcbbank.co.tz:",
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ProviderError, "unapproved_origin"):
                approved_origin("Production", value)

    def test_normalizes_debit_credit_and_empty(self):
        data = statement()
        debit = data["transactions"][0]
        credit = {
            **debit,
            "transactionRef": "LINE-2",
            "drCrInd": "CR",
            "amount": 15,
            "runningBalance": 4_890_015,
        }
        data["transactions"].append(credit)
        data.update(closingBalance=4_890_015, totalDebits=110_000, totalCredits=15, transactionCount=2)
        result = parse(data)
        self.assertEqual([row.signed_amount for row in result.lines], [-110_000, 15])
        self.assertEqual(result.lines[0].date, "2026-02-01")
        self.assertEqual(result.response_ref, "RESPONSE-1")
        self.assertEqual(parse(statement(lines=False)).lines, ())

    def test_pdf_example_and_other_unsafe_statements(self):
        cases = [
            ("statement_account_or_currency_mismatch", {"accountNumber": "1122"}, {}),
            ("statement_account_or_currency_mismatch", {"currency": "USD"}, {}),
            ("request_correlation_mismatch", {"requestRef": "OTHER"}, {}),
            ("statement_coverage_mismatch", {"endDate": "2026-02-11"}, {}),
            ("bank_business_error", {"responseCode": "42"}, {}),
            ("invalid_response_code", {"responseCode": None}, {}),
            ("missing_or_oversize_transactions", {"transactions": None}, {}),
            ("incomplete_or_paged_statement", {"totalPages": 2}, {}),
            ("incomplete_or_paged_statement", {"hasMore": True}, {}),
            ("incomplete_or_paged_statement", {"transactionCount": 2}, {}),
            ("missing_or_invalid_responseRef", {"responseRef": None}, {}),
            ("closing_balance_mismatch", {"closingBalance": 4_930_000}, {}),
            ("running_balance_mismatch", {"closingBalance": 4_930_000}, {"runningBalance": 11_000}),
            ("invalid_transaction_direction_or_date", {}, {"drCrInd": "D"}),
            ("invalid_transaction_direction_or_date", {}, {"transactionDate": "2026-03-01T00:00:00"}),
            ("invalid_valueDate", {}, {"valueDate": "yesterday"}),
            ("invalid_amount_or_precision", {}, {"amount": -110000}),
            ("invalid_amount_or_precision", {}, {"amount": 110000.001}),
            ("invalid_amount_or_precision", {}, {"amount": float("nan")}),
            ("statement_control_total_mismatch", {"totalDebits": 109_000}, {}),
        ]
        for error, envelope, row in cases:
            with (
                self.subTest(error=error, envelope=envelope, row=row),
                self.assertRaisesRegex(ProviderError, error),
            ):
                data = statement()
                data["transactions"][0].update(row)
                data.update(envelope)
                parse(data)
        data = statement()
        row = copy.deepcopy(data["transactions"][0])
        row.update(transactionRef="line-1", runningBalance=4_780_000)
        data["transactions"].append(row)
        with self.assertRaisesRegex(ProviderError, "repeated_or_invalid_transaction_reference"):
            parse(data)

    def test_transport_retry_token_lifetime_and_401(self):
        clock = [0]
        session = Session(
            token("first"),
            Response(502),
            Response(401),
            token("second"),
            Response(200, statement()),
            Response(200, statement()),
            token("third"),
            Response(200, statement()),
        )
        bank = client(session, clock=lambda: clock[0])
        for now in [0, 100, 299]:
            clock[0] = now
            self.assertEqual(bank.get_statement("2026-02-01", "2026-02-10", "STMT-1").closing, 4_890_000)
        calls = [call[2] for call in session.calls if call[0] == "GET"]
        self.assertEqual(
            [call["headers"]["Authorization"] for call in calls],
            ["Bearer first", "Bearer first", "Bearer second", "Bearer second", "Bearer third"],
        )
        self.assertTrue(all(call["params"]["requestRef"] == "STMT-1" for call in calls))
        self.assertTrue(all(not call[2]["allow_redirects"] for call in session.calls))
        self.assertEqual(
            bank.attempt_history, ["statement: transient_bank_http_error", "statement: token_expired"]
        )

    def test_transport_classification_and_response_limit(self):
        for replies, error in [
            ((Response(400),), "authentication_failed"),
            ((Response(429),), "rate_limited"),
            ((Response(302),), "unexpected_bank_http_status"),
            ((Response(200, b'{"x":1,"x":2}'),), "malformed_bank_json"),
            ((Response(200, b"!" * (2 * 1024 * 1024 + 1)),), "statement_response_too_large"),
            ((requests.exceptions.SSLError("hidden"),), "bank_tls_error"),
            ((requests.Timeout("hidden"),) * 3, "bank_transport_error"),
        ]:
            with self.subTest(error=error), self.assertRaisesRegex(ProviderError, f"^{error}$"):
                client(Session(*replies)).get_statement("2026-02-01", "2026-02-10", "STMT-1")
        for dates, ref in [
            (("2026-02-11", "2026-02-01"), "X"),
            (("2026-02-01", "2026-03-01"), "X"),
            (("2026-02-01", "2026-02-10"), "illegal & reference"),
        ]:
            with self.subTest(dates=dates, ref=ref), self.assertRaises(ProviderError):
                client(Session()).get_statement(*dates, ref)
