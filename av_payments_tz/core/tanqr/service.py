"""Provider capability boundary: never infer TANQR entitlement from CMS or statements."""

from av_payments_tz.core.contracts import CREATE, TANQR, ProviderError, money
from av_payments_tz.core.tanqr.codec import decode, encode


def issue(adapter, transaction):
    """Only an explicitly implemented adapter can authorize a transaction-bound QR."""
    if TANQR not in adapter.capabilities:
        raise ProviderError("tanqr_unsupported")
    if (
        transaction.direction != "Inbound"
        or transaction.status != "Pending"
        or transaction.currency != "TZS"
        or transaction.settled_amount
        or transaction.operation != CREATE
        or transaction.payment_option != "Exact"
    ):
        raise ProviderError("tanqr_transaction_ineligible")
    merchant, reference, provider_payload = adapter.tanqr_instructions(transaction)
    if not isinstance(reference, str) or not reference.strip():
        raise ProviderError("tanqr_reference_unavailable")
    try:
        expected_amount = money(transaction.amount)
        payload = provider_payload
        if payload is None:
            payload = encode(merchant, expected_amount, dynamic=True, reference=reference)
        actual_merchant, amount, dynamic, actual_reference = decode(payload)
        if (actual_merchant, amount, dynamic, actual_reference) != (
            merchant,
            expected_amount,
            True,
            reference,
        ):
            raise ValueError("payload_mismatch")
    except ValueError:
        raise ProviderError("tanqr_invalid_payload") from None
    return payload
