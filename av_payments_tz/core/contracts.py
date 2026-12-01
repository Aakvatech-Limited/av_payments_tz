"""Provider-neutral contracts and financial values."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

CREATE = "Create Reference"
CANCEL = "Cancel Reference"
RECONCILE = "Reconcile"


class ProviderError(Exception):
    def __init__(self, code, *, retryable=False, uncertain=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.uncertain = uncertain


class UnsupportedOperation(ProviderError):
    def __init__(self):
        super().__init__("unsupported_operation")


def money(value, *, positive=True, places=2):
    try:
        amount = Decimal(str(value))
        rounded = amount.quantize(Decimal(1).scaleb(-places))
        if not amount.is_finite() or rounded != amount or abs(amount) >= 10**12:
            raise ValueError
        if amount < 0 or (positive and amount == 0):
            raise ValueError
        return rounded
    except InvalidOperation, ValueError, TypeError:
        raise ValueError("Invalid monetary amount") from None


@dataclass(frozen=True)
class Collection:
    reference: str
    related_reference: str | None
    payer_name: str
    mobile: str
    description: str
    amount: Decimal
    currency: str
    payment_option: str
    expires_on: date | None


@dataclass(frozen=True)
class Notification:
    external_id: str
    reference: str
    account: str
    amount: Decimal
    currency: str
    received_at: str


@dataclass(frozen=True)
class Settlement:
    external_id: str
    reference: str
    account: str
    amount: Decimal
    currency: str
    settled_on: str


class Adapter:
    capabilities = frozenset()
    supports_notification = False

    def validate_configuration(self, *, previous=None):
        raise UnsupportedOperation()

    def profile_identity(self):
        raise UnsupportedOperation()

    def new_reference(self, transaction_id):
        raise UnsupportedOperation()

    def matches_account(self, account):
        raise UnsupportedOperation()

    def initiate(self, collection):
        raise UnsupportedOperation()

    def cancel(self, reference):
        raise UnsupportedOperation()

    def parse_notification(self, payload):
        raise UnsupportedOperation()

    def notification_ack(self, accepted):
        raise UnsupportedOperation()

    def reconcile(self, start_date, end_date):
        raise UnsupportedOperation()

    def query_status(self, reference):
        raise UnsupportedOperation()
