"""Provider-neutral contracts and financial values."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

CREATE = "Create Reference"
CANCEL = "Cancel Reference"
RECONCILE = "Reconcile"
RECONCILIATION_PREVIEW = "Reconciliation Preview"
CHECKOUT = "Initiate Checkout"
WALLET_PUSH = "Initiate Wallet Collection"
LOOKUP = "Lookup Payment Reference"
VALIDATE = "Validate Incoming Payment"
NOTIFY = "Receive Notification"
QUERY = "Query Payment Status"
LIST_TRANSACTIONS = "List Provider Transactions"
LIST_SETTLEMENTS = "List Provider Settlements"
BENEFICIARY = "Validate Beneficiary"
DISBURSE = "Initiate Disbursement"
BULK_DISBURSE = "Initiate Bulk Disbursement"
BALANCE = "Get Balance"
STATEMENT = "Get Statement"
REFUND = "Refund Payment"
TANQR = "Generate TANQR"

WORKER_OPERATIONS = frozenset((CREATE, CANCEL, RECONCILE, CHECKOUT))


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
class HostedCheckout:
    reference: str
    payer_name: str
    email: str
    mobile: str
    amount: Decimal
    currency: str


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

    def create_checkout(self, request):
        raise UnsupportedOperation()

    def initiate_wallet_collection(self, request):
        raise UnsupportedOperation()

    def lookup_reference(self, request):
        raise UnsupportedOperation()

    def validate_incoming_payment(self, request):
        raise UnsupportedOperation()

    def list_transactions(self, start_date, end_date):
        raise UnsupportedOperation()

    def list_settlements(self, start_date, end_date):
        raise UnsupportedOperation()

    def validate_beneficiary(self, request):
        raise UnsupportedOperation()

    def initiate_disbursement(self, request):
        raise UnsupportedOperation()

    def initiate_bulk_disbursement(self, requests):
        raise UnsupportedOperation()

    def get_balance(self):
        raise UnsupportedOperation()

    def get_statement(self, start_date, end_date):
        raise UnsupportedOperation()

    def tanqr_instructions(self, transaction):
        """Return (merchant, bill reference, payload), with None for local encoding."""
        raise UnsupportedOperation()

    def refund(self, request):
        raise UnsupportedOperation()
