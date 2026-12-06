"""Selcom Tanzania minimal hosted checkout, with sandbox credentials only."""

import base64
import binascii
import hmac
import json
import re
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from av_payments_tz.core.contracts import CHECKOUT, Adapter, ProviderError, money

CHECKOUT_MINUTES = 30
MAX_RESPONSE_BYTES = 64 * 1024
ORDER_STATES = frozenset(("PENDING", "INPROGRESS", "COMPLETED", "CANCELLED", "USERCANCELLED", "REJECTED"))


def encode(value):
    return base64.b64encode(value.encode()).decode("ascii")


def headers(api_key, secret, timestamp, payload):
    signing_string = "&".join(
        [f"timestamp={timestamp}", *(f"{key}={value}" for key, value in payload.items())]
    )
    digest = hmac.digest(secret.encode(), signing_string.encode(), "sha256")
    return {
        "Authorization": f"SELCOM {encode(api_key)}",
        "Timestamp": timestamp,
        "Digest-Method": "HS256",
        "Digest": base64.b64encode(digest).decode("ascii"),
        "Signed-Fields": ",".join(payload),
        "Accept": "application/json",
    }


def allowed_url(url, hosts):
    if not isinstance(url, str) or len(url) > 2000 or re.search(r"[\s\x00-\x20\\\\]", url):
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.netloc.lower() in hosts
            and parsed.hostname == parsed.netloc.lower()
            and not parsed.fragment
        )
    except ValueError:
        return False


class Selcom(Adapter):
    capabilities = frozenset((CHECKOUT,))

    def __init__(self, configuration, *, transport=requests, api_hosts=None, checkout_hosts=None, clock=None):
        if api_hosts is None or checkout_hosts is None:
            import frappe

            api_hosts = frappe.conf.get("selcom_sandbox_api_hosts")
            checkout_hosts = frappe.conf.get("selcom_sandbox_checkout_hosts")
        self.configuration = configuration
        self.transport = transport
        self.api_hosts = (
            frozenset(api_hosts) if isinstance(api_hosts, (list, tuple, set, frozenset)) else frozenset()
        )
        self.checkout_hosts = (
            frozenset(checkout_hosts)
            if isinstance(checkout_hosts, (list, tuple, set, frozenset))
            else frozenset()
        )
        self.clock = clock or (lambda: datetime.now(ZoneInfo("Africa/Dar_es_Salaam")))

    def validate_configuration(self, *, previous=None):
        cfg = self.configuration
        if cfg.environment != "Sandbox" or cfg.currency != "TZS":
            raise ProviderError("selcom_sandbox_tzs_only")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", cfg.merchant_id or ""):
            raise ProviderError("selcom_merchant_required")
        if cfg.selcom_api_host not in self.api_hosts or not self.checkout_hosts:
            raise ProviderError("selcom_host_not_approved")
        if not allowed_url(f"https://{cfg.selcom_api_host}", self.api_hosts):
            raise ProviderError("selcom_host_not_approved")
        for field in ("selcom_api_key", "selcom_api_secret"):
            if not cfg.get_password(field, raise_exception=False):
                raise ProviderError("selcom_credentials_required")
        if previous and (cfg.merchant_id, cfg.selcom_api_host) != (
            previous.merchant_id,
            previous.selcom_api_host,
        ):
            raise ProviderError("selcom_merchant_identity_changed")

    def profile_identity(self):
        return self.configuration.merchant_id

    def new_reference(self, transaction_id):
        return "AV" + transaction_id[:24].upper()

    def create_checkout(self, request):
        amount = money(request.amount)
        if request.currency != "TZS" or amount != amount.to_integral_value():
            raise ProviderError("selcom_whole_tzs_required")
        if any(
            not isinstance(value, str) or not value or re.search(r"[&\x00-\x1f]", value)
            for value in (request.email, request.payer_name, request.mobile)
        ):
            raise ProviderError("selcom_buyer_details_invalid")
        payload = {
            "vendor": self.profile_identity(),
            "order_id": request.reference,
            "buyer_email": request.email,
            "buyer_name": request.payer_name,
            "buyer_phone": request.mobile,
            "amount": int(amount),
            "currency": request.currency,
            "no_of_items": 1,
            "expiry": CHECKOUT_MINUTES,
        }
        entry = self.send("POST", "/v1/checkout/create-order-minimal", payload)
        try:
            url = base64.b64decode(entry["payment_gateway_url"], validate=True).decode("utf-8")
        except binascii.Error, KeyError, TypeError, UnicodeError:
            raise ProviderError("selcom_checkout_response_invalid", uncertain=True) from None
        return self.validate_checkout_url(url)

    def validate_checkout_url(self, url):
        if not allowed_url(url, self.checkout_hosts):
            raise ProviderError("selcom_checkout_url_not_approved", uncertain=True)
        return url

    def query_status(self, reference, amount):
        entry = self.send("GET", "/v1/checkout/order-status", {"order_id": reference})
        try:
            valid = entry.get("order_id") == reference and money(entry.get("amount")) == amount
        except ValueError:
            valid = False
        status = entry.get("payment_status")
        if not valid or not isinstance(status, str) or status not in ORDER_STATES:
            raise ProviderError("selcom_order_status_invalid")
        return status

    def send(self, method, path, payload):
        cfg = self.configuration
        self.validate_configuration()
        mutating = method == "POST"
        authorization = headers(
            cfg.get_password("selcom_api_key"),
            cfg.get_password("selcom_api_secret"),
            self.clock().isoformat(timespec="seconds"),
            payload,
        )
        try:
            with self.transport.request(
                method,
                f"https://{cfg.selcom_api_host}{path}",
                headers=authorization,
                timeout=(10, 25),
                verify=True,
                allow_redirects=False,
                stream=True,
                **{"json" if mutating else "params": payload},
            ) as response:
                if response.status_code != 200:
                    raise ProviderError("selcom_http_error", uncertain=mutating)
                body = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise ProviderError("selcom_response_too_large", uncertain=mutating)
                result = json.loads(body)
        except requests.exceptions.RequestException, ValueError:
            raise ProviderError("selcom_transport_error", uncertain=mutating) from None
        if (
            not isinstance(result, dict)
            or result.get("resultcode") != "000"
            or result.get("result") != "SUCCESS"
        ):
            raise ProviderError("selcom_result_unconfirmed", uncertain=mutating)
        data = result.get("data")
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise ProviderError("selcom_response_invalid", uncertain=mutating)
        return data[0]
