"""TCB CMS v0.6 cash collection adapter."""

import json
import re
import socket
from datetime import date, datetime
from decimal import Decimal
from time import monotonic
from urllib.parse import urlsplit

import requests

from av_payments_tz.core.contracts import (
    CANCEL,
    CREATE,
    RECONCILE,
    Adapter,
    Notification,
    ProviderError,
    Settlement,
    money,
)

ENDPOINTS = {
    CREATE: "reference_url",
    CANCEL: "cancellation_url",
    RECONCILE: "reconciliation_url",
}
PRODUCTION_HOST = "partners.tcbbank.co.tz"
RESPONSE_LIMIT = 4 * 1024 * 1024


def identifier(value):
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError("Invalid identifier")
    result = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,140}", result):
        raise ValueError("Invalid identifier")
    return result


def bank_code(value):
    if not re.fullmatch(r"[0-9]{1,3}", str(value)):
        raise ValueError("Invalid response status")
    return int(value)


def transport_error_code(error):
    if isinstance(error, requests.ConnectTimeout):
        return "connect_timeout"
    if isinstance(error, requests.ReadTimeout):
        return "read_timeout"
    if isinstance(error, requests.exceptions.SSLError):
        return "ssl_certificate_error"
    if isinstance(error, requests.exceptions.ProxyError):
        return "proxy_error"
    # urllib3 may wrap the underlying socket exception inside reason or args.
    pending, seen = [error], set()
    while pending and len(seen) < 30:
        item = pending.pop()
        if id(item) in seen or not isinstance(item, BaseException):
            continue
        seen.add(id(item))
        if isinstance(item, socket.gaierror) or type(item).__name__ == "NameResolutionError":
            return "dns_resolution_error"
        if isinstance(item, ConnectionRefusedError):
            return "connection_refused"
        if isinstance(item, ConnectionResetError):
            return "connection_reset"
        if type(item).__name__ == "ReadTimeoutError":
            return "read_timeout"
        pending.extend([item.__cause__, item.__context__, getattr(item, "reason", None), *item.args])
    return "transport_error"


class TCBCMS(Adapter):
    capabilities = frozenset(ENDPOINTS)
    supports_notification = True

    def __init__(self, configuration, *, transport=requests, sandbox_hosts=None):
        self.configuration = configuration
        self.transport = transport
        self.sandbox_hosts = sandbox_hosts
        self.diagnostics = {}

    @property
    def settings(self):
        return self.configuration.tcb_cms_settings[0]

    def setting(self, field, default):
        value = getattr(self.settings, field, None)
        return default if value is None else value

    def timeouts(self):
        values = []
        for field, default, limit in (("connect_timeout", 15, 60), ("read_timeout", 60, 120)):
            value = self.setting(field, default) or default
            try:
                number = int(value)
                if number != float(value) or not 1 <= number <= limit:
                    raise ValueError
            except (ValueError, TypeError, OverflowError):
                raise ProviderError("invalid_" + field) from None
            values.append(number)
        return tuple(values)

    def approved_host(self, hostname):
        if self.configuration.environment == "Production":
            return hostname == PRODUCTION_HOST
        hosts = self.sandbox_hosts
        if hosts is None:
            import frappe

            hosts = frappe.conf.get("tcb_cms_sandbox_hosts", [])
        return isinstance(hosts, (list, tuple)) and hostname in hosts

    def endpoint(self, operation):
        raw = self.settings.get_password(ENDPOINTS[operation], raise_exception=False)
        try:
            parts = urlsplit(raw or "")
            if (
                parts.scheme != "https"
                or parts.hostname != self.settings.api_host
                or not self.approved_host(parts.hostname)
                or parts.username
                or parts.password
                or parts.fragment
                or parts.port not in (None, 443)
                or not parts.path.strip("/")
            ):
                raise ValueError
        except ValueError:
            raise ProviderError("invalid_endpoint") from None
        return raw

    def validate_configuration(self, *, previous=None):
        if len(self.configuration.tcb_cms_settings) != 1:
            raise ProviderError("tcb_settings_required")
        row = self.settings
        self.timeouts()
        if not re.fullmatch(r"[A-Z0-9]{3,10}", row.reference_prefix or ""):
            raise ProviderError("invalid_reference_prefix")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,139}", row.profile_id or ""):
            raise ProviderError("invalid_profile_id")

        if self.configuration.currency != "TZS":
            raise ProviderError("tcb_requires_tzs")
        if previous and (
            not previous.tcb_cms_settings or row.profile_id != previous.tcb_cms_settings[0].profile_id
        ):
            raise ProviderError("tcb_used_profile_cannot_change")
        partner = row.get_password("partner_code", raise_exception=False)
        if not partner:
            raise ProviderError("partner_code_required")
        if not re.fullmatch(r"[0-9]{1,30}", row.profile_id) and not re.fullmatch(
            r"[0-9]{1,30}", partner
        ):
            raise ProviderError("invalid_partner_account_code")
        if previous and not re.fullmatch(r"[0-9]{1,30}", row.profile_id):
            old_partner = previous.tcb_cms_settings[0].get_password(
                "partner_code", raise_exception=False
            )
            if partner != old_partner:
                raise ProviderError("tcb_used_profile_cannot_change")
        for operation in (self.configuration.enabled_operations or "").splitlines():
            self.endpoint(operation)
        if RECONCILE in (self.configuration.enabled_operations or "").splitlines() and not row.get_password(
            "reconciliation_code", raise_exception=False
        ):
            raise ProviderError("reconciliation_code_required")

    def profile_identity(self):
        return self.settings.profile_id

    def new_reference(self, transaction_id):
        return self.settings.reference_prefix + transaction_id[:12].upper()

    def matches_account(self, account):
        # Legacy profiles store the numeric account in profile_id.
        profile = self.settings.profile_id
        if re.fullmatch(r"[0-9]{1,30}", profile or ""):
            return account == profile
        partner = self.settings.get_password("partner_code", raise_exception=False)
        return bool(re.fullmatch(r"[0-9]{1,30}", partner or "")) and account == partner

    def initiate(self, collection):
        payload = {
            "partnerCode": self.settings.get_password("partner_code"),
            "profileID": self.settings.profile_id,
            "reference": collection.reference,
            "name": collection.payer_name,
            "mobile": collection.mobile,
            "message": collection.description,
            "paymentOption": collection.payment_option,
            "amount": format(collection.amount, "f"),
        }
        if collection.related_reference:
            payload["relatedRef"] = collection.related_reference
        if collection.expires_on:
            payload[self.settings.expiry_parameter] = collection.expires_on.isoformat()
        self.check_status(self.post(CREATE, payload), CREATE)

    def cancel(self, reference):
        payload = {
            "partnerCode": self.settings.get_password("partner_code"),
            "acctNo": self.settings.profile_id,
            "refNo": reference,
        }
        self.check_status(self.post(CANCEL, payload, json_body=True), CANCEL)

    def reconcile(self, start_date, end_date):
        response = self.post(
            RECONCILE,
            {
                "partnerCode": self.settings.get_password("reconciliation_code"),
                "startDate": start_date.isoformat(),
                "endDate": end_date.isoformat(),
            },
        )
        if not isinstance(response, list):
            raise ProviderError("invalid_reconciliation_response")
        if (
            response
            and isinstance(response[0], dict)
            and ("Status" in response[0] or "status" in response[0])
        ):
            self.check_status(response, RECONCILE)
            raise ProviderError("invalid_reconciliation_response")
        try:
            # Reconciliation rows omit currency. TCB profiles here are TZS-only.
            return [
                Settlement(
                    identifier(row["ptid"]),
                    identifier(row["reference"]),
                    identifier(row["acct_no"]),
                    money(row["amount"]),
                    "TZS",
                    date.fromisoformat(row["trans_date"][:10]).isoformat(),
                )
                for row in response
            ]
        except TypeError, ValueError, KeyError, AttributeError:
            raise ProviderError("invalid_settlement_row") from None

    def parse_notification(self, payload):
        try:
            values = payload["param"]
            received_at = datetime.fromisoformat(values["transaction_date"])
            if bank_code(payload["status"]) != 0 or received_at.utcoffset() is None:
                raise ValueError
            if values["currency"] != "TZS":
                raise ValueError
            return Notification(
                identifier(values["transaction_id"]),
                identifier(values["reference"]),
                identifier(values["account_no"]),
                money(values["amount"]),
                "TZS",
                received_at.isoformat(),
            )
        except KeyError, ValueError, TypeError, AttributeError:
            raise ProviderError("invalid_notification") from None

    def notification_ack(self, accepted):
        return (
            {"Status": 0, "Message": "Success"}
            if accepted
            else {
                "Status": 1,
                "Message": "Invalid Reference Number",
            }
        )

    def post(self, operation, payload, *, json_body=False):
        mutating = operation != RECONCILE
        options = {"json" if json_body else "data": payload}
        timeouts = self.timeouts()
        self.diagnostics = {}
        started = monotonic()
        logging = self.setting("enable_diagnostic_logging", 1)
        if logging:
            self.diagnostics.update(api_host=self.settings.api_host, connect_timeout=timeouts[0],
                                    read_timeout=timeouts[1])
        try:
            with self.transport.post(
                self.endpoint(operation),
                **options,
                timeout=timeouts,
                allow_redirects=False,
                stream=True,
                verify=True,
            ) as response:
                if logging:
                    self.diagnostics["http_status"] = response.status_code
                if response.status_code != 200:
                    retryable = response.status_code == 429 or response.status_code >= 500
                    raise ProviderError(
                        f"http_{response.status_code}",
                        retryable=retryable and not mutating,
                        uncertain=mutating,
                    )
                body = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    body.extend(chunk)
                    if len(body) > RESPONSE_LIMIT:
                        raise ProviderError("response_too_large", uncertain=mutating)
                return json.loads(body, parse_float=Decimal)
        except requests.exceptions.RequestException as error:
            code = transport_error_code(error)
            if logging and self.setting("log_exception_details", 1):
                # Never persist exception strings: URLs can contain bank credentials.
                self.diagnostics["exception_type"] = type(error).__name__
                self.diagnostics["exception_detail"] = code
            raise ProviderError(
                code, retryable=code == "connect_timeout" or not mutating,
                uncertain=mutating and code != "connect_timeout",
            ) from None
        except (ValueError, TypeError):
            raise ProviderError("invalid_json", uncertain=mutating) from None
        finally:
            if logging:
                self.diagnostics["duration_ms"] = round((monotonic() - started) * 1000)

    @staticmethod
    def check_status(response, operation):
        if isinstance(response, list) and len(response) == 1:
            response = response[0]
        try:
            code = bank_code(response.get("Status", response.get("status")))
        except AttributeError, ValueError:
            raise ProviderError("invalid_status", uncertain=operation != RECONCILE) from None
        if code:
            transient = code == 2 or (operation == RECONCILE and code == 1)
            raise ProviderError(
                f"tcb_{code}",
                retryable=transient and operation == RECONCILE,
                uncertain=operation != RECONCILE and code not in (1, 4),
            )
