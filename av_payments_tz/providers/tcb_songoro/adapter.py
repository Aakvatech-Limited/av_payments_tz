"""Read-only Songoro Gateway v1.1 transport and statement controls."""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import uuid4

import requests

from av_payments_tz.core.contracts import STATEMENT, Adapter, ProviderError, money

UAT_ORIGIN = "https://uat.tcbbank.co.tz:8443"
BASE = "/api/v1/songoro/gateway"
MAX_DAYS = 31
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
MAX_ATTEMPTS = 3
REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,139}")


@dataclass(frozen=True)
class Line:
    reference: str
    booked_at: str
    valued_at: str
    direction: str
    amount: Decimal
    balance: Decimal
    narration: str

    @property
    def date(self):
        return self.booked_at[:10]

    @property
    def signed_amount(self):
        return self.amount if self.direction == "CR" else -self.amount


@dataclass(frozen=True)
class Statement:
    request_ref: str
    response_ref: str
    response_date: str
    opening: Decimal
    closing: Decimal
    lines: tuple[Line, ...]


def approved_origin(environment, production_origin):
    if environment == "UAT":
        return UAT_ORIGIN
    if environment != "Production" or not isinstance(production_origin, str):
        raise ProviderError("unapproved_origin")
    try:
        parsed = urlsplit(production_origin)
        if (
            parsed.scheme == "https"
            and re.fullmatch(r"(?:[a-z0-9-]+\.)+tcbbank\.co\.tz", parsed.hostname or "")
            and parsed.hostname != "uat.tcbbank.co.tz"
            and parsed.netloc in {parsed.hostname, f"{parsed.hostname}:{parsed.port}"}
            and not (parsed.path or parsed.query or parsed.fragment)
            and (parsed.port is None or 1 <= parsed.port <= 65535)
        ):
            return f"https://{parsed.netloc}"
    except ValueError:
        pass
    raise ProviderError("unapproved_origin")


def date_range(start, end, max_days=MAX_DAYS):
    try:
        first, last = (date.fromisoformat(str(value)) for value in (start, end))
        if (first.isoformat(), last.isoformat()) != (str(start), str(end)):
            raise ValueError
        if not 0 <= (last - first).days < max_days:
            raise ValueError
        return first, last
    except TypeError, ValueError:
        raise ProviderError("invalid_statement_window") from None


def required_text(data, field, *, maximum=140, empty=False):
    value = data.get(field)
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or (not empty and not value.strip())
        or any(ord(char) < 32 for char in value)
    ):
        raise ProviderError("missing_or_invalid_" + field)
    return value


def timestamp(data, field):
    value = required_text(data, field)
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?", value):
            raise ValueError
        datetime.fromisoformat(value)
        return value
    except ValueError:
        raise ProviderError("invalid_" + field) from None


def decimal_value(value, *, balance=False):
    try:
        if type(value) not in (int, float, Decimal):
            raise ValueError
        amount = Decimal(str(value))
        magnitude = money(abs(amount) if balance else amount, positive=not balance)
        return magnitude.copy_negate() if balance and amount < 0 else magnitude
    except InvalidOperation, ValueError:
        raise ProviderError("invalid_amount_or_precision") from None


def normalize(data, start, end, request_ref, account, currency):
    if data.get("responseCode") != "0":
        raise ProviderError(
            "bank_business_error" if isinstance(data.get("responseCode"), str) else "invalid_response_code"
        )
    if data.get("requestRef") != request_ref:
        raise ProviderError("request_correlation_mismatch")
    if (data.get("startDate"), data.get("endDate")) != (start.isoformat(), end.isoformat()):
        raise ProviderError("statement_coverage_mismatch")
    if data.get("accountNumber") != account or data.get("currency") != currency:
        raise ProviderError("statement_account_or_currency_mismatch")

    # Revision 1.1 describes a single complete response. Reject any sign of a partial/paged contract.
    pagination_fields = {
        "page",
        "pageNumber",
        "pageSize",
        "totalPages",
        "nextPage",
        "nextPageToken",
        "pagination",
        "hasMore",
        "truncated",
        "isTruncated",
        "continuationToken",
    }
    rows = data.get("transactions")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ProviderError("missing_or_oversize_transactions")
    if pagination_fields.intersection(data) or any(
        key in data and (type(data[key]) is not int or data[key] != len(rows))
        for key in ("transactionCount", "totalCount", "totalRecords")
    ):
        raise ProviderError("incomplete_or_paged_statement")

    opening = decimal_value(data.get("openingBalance"), balance=True)
    closing = decimal_value(data.get("closingBalance"), balance=True)
    lines, references = [], set()
    running = opening
    for row in rows:
        if not isinstance(row, dict):
            raise ProviderError("malformed_statement_row")
        line = Line(
            required_text(row, "transactionRef"),
            timestamp(row, "transactionDate"),
            timestamp(row, "valueDate"),
            required_text(row, "drCrInd"),
            decimal_value(row.get("amount")),
            decimal_value(row.get("runningBalance"), balance=True),
            required_text(row, "narration", maximum=2000, empty=True),
        )
        if line.reference != line.reference.strip() or line.reference.casefold() in references:
            raise ProviderError("repeated_or_invalid_transaction_reference")
        references.add(line.reference.casefold())
        if line.direction not in {"CR", "DR"} or not start.isoformat() <= line.date <= end.isoformat():
            raise ProviderError("invalid_transaction_direction_or_date")
        if lines and datetime.fromisoformat(line.booked_at) < datetime.fromisoformat(lines[-1].booked_at):
            raise ProviderError("unexpected_statement_sequence")
        running += line.signed_amount
        if running != line.balance:
            raise ProviderError("running_balance_mismatch")
        lines.append(line)

    if running != closing:
        raise ProviderError("closing_balance_mismatch")
    for field, direction in (("totalCredits", "CR"), ("totalDebits", "DR")):
        if field in data and decimal_value(data[field], balance=True) != sum(
            line.amount for line in lines if line.direction == direction
        ):
            raise ProviderError("statement_control_total_mismatch")
    return Statement(
        request_ref,
        required_text(data, "responseRef"),
        timestamp(data, "responseDate"),
        opening,
        closing,
        tuple(lines),
    )


def object_without_duplicates(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


class Songoro(Adapter):
    capabilities = frozenset({STATEMENT})

    def __init__(self, config, origin, secret, *, session=None, clock=monotonic, delay=sleep):
        self.config = config
        self.origin = origin
        self.secret = secret
        self.http = session or requests.Session()
        self.http.trust_env = False
        self.clock = clock
        self.delay = delay
        self.token = None
        self.expires = 0
        self.attempt_history = []

    def request(self, method, path, **kwargs):
        for attempt in range(MAX_ATTEMPTS):
            try:
                return self.read_response(method, path, **kwargs)
            except ProviderError as exc:
                self.attempt_history.append(f"{path.rsplit('/', 1)[-1]}: {exc.code}")
                if not exc.retryable or attempt == MAX_ATTEMPTS - 1:
                    raise
                self.delay(2**attempt)

    def read_response(self, method, path, **kwargs):
        deadline = self.clock() + self.config.timeout_seconds
        try:
            with self.http.request(
                method,
                self.origin + BASE + path,
                timeout=(min(5, self.config.timeout_seconds), self.config.timeout_seconds),
                stream=True,
                allow_redirects=False,
                **kwargs,
            ) as response:
                status = response.status_code
                if status in {401, 403} or (path == "/auth/token" and status == 400):
                    code = (
                        "token_expired"
                        if status == 401 and path != "/auth/token"
                        else "authentication_failed"
                    )
                    raise ProviderError(code)
                if status == 429:
                    raise ProviderError("rate_limited")
                if status in {408, 500, 502, 503, 504}:
                    raise ProviderError("transient_bank_http_error", retryable=True)
                if status != 200:
                    raise ProviderError("unexpected_bank_http_status")
                body = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise ProviderError("statement_response_too_large")
                    if self.clock() > deadline:
                        raise ProviderError("bank_timeout", retryable=True)
            data = json.loads(body, parse_float=Decimal, object_pairs_hook=object_without_duplicates)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except requests.exceptions.SSLError:
            raise ProviderError("bank_tls_error") from None
        except requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError:
            raise ProviderError("bank_transport_error", retryable=True) from None
        except requests.RequestException:
            raise ProviderError("bank_transport_error") from None
        except ValueError, RecursionError, InvalidOperation:
            raise ProviderError("malformed_bank_json") from None

    def access_token(self):
        if not self.token or self.clock() >= self.expires:
            data = self.request(
                "POST", "/auth/token", json={"clientId": self.config.client_id, "clientSecret": self.secret}
            )
            token = required_text(data, "access_token", maximum=8192)
            if required_text(data, "token_type").lower() != "bearer" or not re.fullmatch(
                r"[A-Za-z0-9._~+/=-]+", token
            ):
                raise ProviderError("malformed_access_token")
            lifetime = data.get("expires_in")
            if type(lifetime) is not int or lifetime < 1:
                raise ProviderError("invalid_token_expiry")
            self.token, self.expires = token, self.clock() + max(0, min(lifetime, 300) - 15)
        return self.token

    def get_statement(self, start_date, end_date, request_ref=None):
        start, end = date_range(start_date, end_date, self.config.max_window_days)
        ref = request_ref or new_reference()
        if not isinstance(ref, str) or not REFERENCE.fullmatch(ref):
            raise ProviderError("invalid_request_reference")
        params = {"startDate": start.isoformat(), "endDate": end.isoformat(), "requestRef": ref}
        for refresh in (False, True):
            try:
                data = self.request(
                    "GET",
                    "/account/statement",
                    params=params,
                    headers={"Authorization": "Bearer " + self.access_token()},
                )
                return normalize(data, start, end, ref, self.config.statement_account, self.config.currency)
            except ProviderError as exc:
                if refresh or exc.code != "token_expired":
                    raise
                self.token = None


def new_reference():
    return f"AV-STMT-{uuid4().hex.upper()}"
