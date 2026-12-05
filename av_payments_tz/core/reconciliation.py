import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.api import new_document
from av_payments_tz.core.configuration import ATTEMPT, ITEM, TRANSACTION
from av_payments_tz.core.contracts import ProviderError, money
from av_payments_tz.core.lifecycle import key, transition


def import_settlements(run, configuration, adapter, settlements):
    count = exceptions = 0
    seen = {}
    for row in sorted(settlements, key=lambda item: (item.reference, item.external_id)):
        if row.external_id in seen:
            if row != seen[row.external_id]:
                raise ProviderError("conflicting_bank_row")
            continue
        seen[row.external_id] = row
        if not getdate(run.from_date) <= getdate(row.settled_on) <= getdate(run.to_date):
            raise ProviderError("bank_row_outside_period")
        if not adapter.matches_account(row.account):
            exceptions += 1
            # A profile-wide response may contain another account. Never retain its financial data.
            continue
        name = frappe.db.get_value(
            TRANSACTION, {"provider_reference_key": key(configuration.name, row.reference)}, for_update=True
        )
        transaction = frappe.get_doc(TRANSACTION, name, for_update=True) if name else None
        existing = frappe.db.get_value(
            ITEM,
            key(configuration.name, row.external_id),
            [
                "reference",
                "amount",
                "currency",
                "settled_on",
                "outcome",
            ],
            as_dict=True,
            for_update=True,
        )
        if existing:
            if (
                existing.reference,
                money(existing.amount),
                existing.currency,
                getdate(existing.settled_on),
            ) != (
                row.reference,
                row.amount,
                row.currency,
                getdate(row.settled_on),
            ):
                raise ProviderError("changed_bank_row")
            exceptions += existing.outcome != "Matched"
            count += 1
            continue
        exceptions += apply_settlement(run, configuration, row, transaction) != "Matched"
        count += 1
    return count, exceptions


def apply_settlement(run, configuration, row, doc):
    outcome, detail = "Unknown Reference", "No collection exists for this reference."
    if doc:
        outcome, detail = match_collection(doc, row)
    new_document(
        ITEM,
        company=run.company,
        configuration=configuration.name,
        first_run=run.name,
        settlement_key=key(configuration.name, row.external_id),
        external_id=row.external_id,
        reference=row.reference,
        settled_on=row.settled_on,
        currency=row.currency,
        amount=str(row.amount),
        transaction=doc.name if doc else None,
        outcome=outcome,
        details=detail,
    )
    return outcome


def match_collection(doc, row):
    if doc.currency != row.currency:
        return "Currency Mismatch", "Settlement currency differs from the collection."
    if doc.status in ("Created", "Queued", "Submitted", "Cancelled", "Failed"):
        return "Manual Review", "Collection state requires operator review before matching."
    if doc.payment_entry or doc.status == "Succeeded":
        return "Manual Review", "Additional settlement arrived after the collection was complete."

    total = money(doc.settled_amount or 0, positive=False) + row.amount
    expected = money(doc.amount)
    if total > expected or (doc.payment_option == "Exact" and total != expected):
        if doc.status == "Pending":
            transition(doc, "Review")
        doc.provider_verification_status = "Exception"
        doc.last_error = "settlement_amount_mismatch"
        doc.save(ignore_permissions=True)
        return "Manual Review", "Bank amount does not match the collection terms."

    doc.settled_amount = str(total)
    doc.provider_verification_status = "Verified" if total == expected else "Partially Verified"
    if total == expected:
        transition(doc, "Succeeded")
        doc.reconciliation_status = "Reconciled"
        doc.completed_at = now_datetime()
        doc.last_error = None
    doc.save(ignore_permissions=True)
    return "Matched", None


def payment_entry_cancelled(doc, method=None):
    name = frappe.db.get_value(TRANSACTION, {"payment_entry": doc.name})
    if name:
        collection = frappe.get_doc(TRANSACTION, name, for_update=True)
        if collection.payment_entry == doc.name:
            new_document(
                ATTEMPT,
                company=collection.company,
                configuration=collection.configuration,
                transaction=name,
                trace_id=key("payment_entry_cancelled", doc.name),
                operation="Accounting Reversal",
                attempt_no=1,
                outcome="Completed",
                request_summary=f"ERPNext cancelled {doc.name}.",
                finished_at=now_datetime(),
            )
            collection.payment_entry = None
            collection.accounting_status = "Reversed"
            collection.save(ignore_permissions=True)
