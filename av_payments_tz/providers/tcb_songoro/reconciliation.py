import json
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_songoro.importer import (
    ROW_FIELDS,
    amount,
    matching_transaction,
    row_fingerprint,
)
from av_payments_tz.providers.tcb_songoro.settings import (
    BANK_TRANSACTION,
    FEED,
    SOURCE,
    local_now,
    validate_mapping,
)

REFERENCE_FIELDS = {"Payment Entry": "reference_no", "Journal Entry": "cheque_no"}
RULE = "Exact bank reference, ledger, amount, direction and posting date"


def bank_gl_rows(doctype, voucher, ledger):
    return frappe.db.get_values(
        "GL Entry",
        {"voucher_type": doctype, "voucher_no": voucher, "account": ledger, "is_cancelled": 0},
        ["debit_in_account_currency", "credit_in_account_currency", "account_currency", "company"],
        as_dict=True,
        limit=3,
        for_update=True,
    )


def allocations(doctype, voucher, ledger, exclude=None):
    payments = frappe.qb.DocType("Bank Transaction Payments")
    transaction = frappe.qb.DocType(BANK_TRANSACTION)
    account = frappe.qb.DocType("Bank Account")
    query = (
        frappe.qb.from_(payments)
        .join(transaction)
        .on(payments.parent == transaction.name)
        .join(account)
        .on(account.name == transaction.bank_account)
        .select(payments.allocated_amount)
        .where(
            (payments.payment_document == doctype)
            & (payments.payment_entry == voucher)
            & (transaction.docstatus == 1)
            & (account.account == ledger)
        )
    )
    if exclude:
        query = query.where(transaction.name != exclude)
    return query.for_update().run(pluck=True)


def guard_native_allocation(doc, method=None):
    """Serialize native allocation against Songoro on bank ledgers using automatic matching."""
    if not doc.payment_entries:
        return
    ledger = frappe.db.get_value("Bank Account", doc.bank_account, "account")
    if not ledger:
        return
    bank_accounts = frappe.db.get_values("Bank Account", {"account": ledger}, "name", pluck=True)
    if not frappe.db.exists(
        FEED, {"bank_account": ["in", bank_accounts], "enabled": 1, "automatic_matching": 1}
    ):
        return
    previous = doc.get_doc_before_save()
    previously_allocated = (
        {(row.payment_document, row.payment_entry): row.allocated_amount for row in previous.payment_entries}
        if previous
        else {}
    )
    changed = sorted(
        (row.payment_document, row.payment_entry, row.allocated_amount)
        for row in doc.payment_entries
        if row.payment_document in REFERENCE_FIELDS
        and row.allocated_amount > 0
        and previously_allocated.get((row.payment_document, row.payment_entry)) != row.allocated_amount
    )
    for doctype, voucher, allocated in changed:
        frappe.db.get_value(doctype, voucher, "name", for_update=True)
        others = allocations(doctype, voucher, ledger, exclude=doc.name)
        if others:
            full = sum(
                abs(amount(row.debit_in_account_currency) - amount(row.credit_in_account_currency))
                for row in bank_gl_rows(doctype, voucher, ledger)
            )
            if amount(allocated) + sum(map(amount, others)) > full:
                frappe.throw(
                    "A concurrent bank reconciliation has allocated this voucher. Reload and review its remaining amount."
                )


def result(line, status, voucher=None, value=None):
    details = {
        "reconciliation_result": status,
        "reconciliation_checked_at": now_datetime(),
    }
    if voucher:
        details.update(voucher_type=voucher[0], voucher=voucher[1], matched_amount=value, matching_rule=RULE)
    frappe.db.set_value(SOURCE, line.name, details)


def matches_imported_row(feed, line, transaction):
    rows = frappe.db.get_values(
        "AV Songoro Statement Row",
        {
            "parent": line.run,
            "parenttype": "AV Songoro Statement Run",
            "parentfield": "lines",
            "source_key": line.source_key,
            "bank_transaction": line.bank_transaction,
            "result": "Imported",
        },
        list(ROW_FIELDS),
        as_dict=True,
        limit=2,
        for_update=True,
    )
    return (
        len(rows) == 1
        and row_fingerprint(rows[0]) == line.fingerprint
        and matching_transaction(transaction, feed, rows[0], exact_reference=True)
    )


def reconcile_line(feed, line):
    from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import reconcile_vouchers

    txn = frappe.get_doc(BANK_TRANSACTION, line.bank_transaction, for_update=True)
    if txn.docstatus != 1 or txn.company != feed.company or txn.bank_account != feed.bank_account:
        return result(line, "Bank Transaction changed")
    if txn.currency != feed.currency or txn.reference_number != line.reference:
        return result(line, "Bank Transaction changed")
    if not amount(txn.unallocated_amount):
        return result(line, "Matched" if line.voucher else "Already reconciled")
    signed = amount(txn.deposit) - amount(txn.withdrawal)
    if not signed or txn.payment_entries or amount(txn.unallocated_amount) != abs(signed):
        return result(line, "Partial allocation")
    if line.voucher:
        return result(line, "Previously matched; manual review")
    if not matches_imported_row(feed, line, txn):
        return result(line, "Imported statement evidence differs")

    repeated = frappe.db.get_values(
        BANK_TRANSACTION,
        {"bank_account": feed.bank_account, "reference_number": line.reference, "docstatus": 1},
        "name",
        pluck=True,
        limit=2,
        for_update=True,
    )
    if repeated != [txn.name]:
        return result(line, "Repeated statement reference")

    ledger = validate_mapping(feed)
    first = getdate(txn.date) - timedelta(days=feed.date_tolerance_days)
    last = getdate(txn.date) + timedelta(days=feed.date_tolerance_days)
    candidates = []
    for doctype, reference in REFERENCE_FIELDS.items():
        names = frappe.db.get_values(
            doctype,
            {
                "company": feed.company,
                "docstatus": 1,
                reference: line.reference,
                "posting_date": ["between", [first, last]],
            },
            "name",
            pluck=True,
            limit=11,
            order_by="name asc",
            for_update=True,
        )
        if len(names) > 10:
            return result(line, "Repeated voucher reference")
        for name in names:
            rows = bank_gl_rows(doctype, name, ledger)
            if rows:
                candidates.append((doctype, name, rows))
    if not candidates:
        return result(line, "No exact voucher")
    if len(candidates) != 1:
        return result(line, "Repeated voucher reference")
    doctype, name, rows = candidates[0]
    voucher = frappe.get_doc(doctype, name, for_update=True)
    bank_side = rows[0]
    if (
        len(rows) != 1
        or voucher.get(REFERENCE_FIELDS[doctype]) != line.reference
        or voucher.clearance_date
        or bank_side.company != feed.company
        or bank_side.account_currency != feed.currency
        or (doctype == "Journal Entry" and voucher.voucher_type == "Opening Entry")
        or amount(bank_side.debit_in_account_currency) - amount(bank_side.credit_in_account_currency)
        != signed
        or (amount(bank_side.debit_in_account_currency) and amount(bank_side.credit_in_account_currency))
        or allocations(doctype, name, ledger)
    ):
        return result(line, "Voucher differs or already allocated")

    updated = reconcile_vouchers(txn.name, json.dumps([{"payment_doctype": doctype, "payment_name": name}]))
    if (
        amount(updated.unallocated_amount) != Decimal(0)
        or len(updated.payment_entries) != 1
        or amount(updated.payment_entries[0].allocated_amount) != abs(signed)
    ):
        raise ProviderError("exact_allocation_changed")
    return result(line, "Matched", (doctype, name), abs(signed))


def reconcile_open(feed_name):
    feed = frappe.get_doc(FEED, feed_name)
    if not (feed.enabled and feed.statement_contract_confirmed and feed.automatic_matching):
        return False
    since = local_now().date() - timedelta(days=feed.match_lookback_days - 1)
    line = frappe.qb.DocType(SOURCE)
    transaction = frappe.qb.DocType(BANK_TRANSACTION)
    records = (
        frappe.qb.from_(line)
        .left_join(transaction)
        .on(transaction.name == line.bank_transaction)
        .select(line.name)
        .where((line.feed == feed.name) & (line.booking_date >= since))
        .where(line.reconciliation_result.notin(["Historical link", "Previously matched; manual review"]))
        .where((transaction.unallocated_amount > 0) | line.reconciliation_checked_at.isnull())
        .orderby(line.reconciliation_checked_at, line.booking_date, line.name)
        .limit(200)
        .run(as_dict=True)
    )
    frappe.db.commit()
    failures = False
    for record in records:
        try:
            settings = frappe.get_doc(FEED, feed_name, for_update=True)
            if not (
                settings.enabled and settings.statement_contract_confirmed and settings.automatic_matching
            ):
                frappe.db.rollback()
                return False
            line = frappe.get_doc(SOURCE, record.name, for_update=True)
            reconcile_line(settings, line)
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            frappe.clear_last_message()
            result(record, "Worker error")
            frappe.db.commit()
            failures = True
    frappe.db.set_value(
        FEED, feed_name, "reconciliation_error", "matching_worker_error" if failures else None
    )
    frappe.db.commit()
    return failures
