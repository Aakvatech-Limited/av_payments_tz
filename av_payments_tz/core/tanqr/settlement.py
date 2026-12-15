"""Settlement mapping independent of the acquiring transport."""

from av_payments_tz.core.contracts import ProviderError, money


def validate_mapping(mode, collection, destination, company, currency):
    """Account tuples are (bank account ID, ledger ID, company, currency)."""
    if mode == "Direct":
        if destination:
            raise ProviderError("tanqr_unexpected_sweep_account")
        return
    if mode != "Merchant Sweep" or not destination:
        raise ProviderError("tanqr_sweep_account_required")
    if collection[0] == destination[0] or collection[1] == destination[1]:
        raise ProviderError("tanqr_sweep_account_not_distinct")
    if collection[2:] != (company, currency) or destination[2:] != (company, currency):
        raise ProviderError("tanqr_sweep_scope_mismatch")


def match_sweep(debit, credit, *, merchant_account, settlement_account):
    """Only match two explicit bank-confirmed sweep legs; never infer from amount alone.

    Inputs are normalized evidence dictionaries, not arbitrary bank narrations.
    This function does not create or submit any accounting document.
    """
    if debit["kind"] != "Sweep Debit" or credit["kind"] != "Sweep Credit":
        return False
    if not debit["reference"] or debit["reference"] != credit["reference"]:
        return False
    if debit["company"] != credit["company"] or debit["currency"] != credit["currency"]:
        return False
    if merchant_account == settlement_account or (debit["account"], credit["account"]) != (
        merchant_account,
        settlement_account,
    ):
        return False
    return money(debit["amount"]) == money(credit["amount"])
