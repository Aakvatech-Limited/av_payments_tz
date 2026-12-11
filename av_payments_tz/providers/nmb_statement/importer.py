"""Import verified statement pages atomically with receipt and line provenance."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256

import frappe
from frappe.utils import get_datetime, getdate

from av_payments_tz.core.lifecycle import key
from av_payments_tz.providers.nmb_statement import mt940
from av_payments_tz.providers.nmb_statement.settings import CONFIG, FILE, RECEIPT, validate_mapping
from av_payments_tz.providers.nmb_statement.transport import FeedError


def join_pages(pages):
    current = None
    for page in pages:
        if current is None:
            if not page.opening.final or page.page not in (0, 1):
                raise mt940.StatementError("missing_first_statement_page")
            current = page
        else:
            if (
                page.account != current.account
                or page.number != current.number
                or page.page != current.page + 1
                or page.opening.final
                or page.opening != current.closing
            ):
                raise mt940.StatementError("statement_page_sequence_or_balance_mismatch")
            current = replace(
                current,
                page=page.page,
                closing=page.closing,
                entries=current.entries + page.entries,
            )
        if current.closing.final:
            yield current
            current = None
    if current is not None:
        raise mt940.StatementError("missing_last_statement_page")


def signed_identity(entry):
    return key(
        entry.date,
        entry.value_date,
        f"{entry.amount:.2f}",
        entry.code,
        entry.customer_reference,
        entry.bank_reference,
        entry.description,
    )


def receipt_for(feed, file_doc, statement, entries):
    first_day = min((entry.date for entry in entries), default=statement.closing.date)
    receipt_name = key("nmb-statement", feed.name, statement.closing.date.year, statement.number)
    amounts = {
        "opening_balance": statement.opening.amount,
        "closing_balance": statement.closing.amount,
    }
    content_key = key(
        statement.opening.date,
        f"{statement.opening.amount:.2f}",
        statement.closing.date,
        f"{statement.closing.amount:.2f}",
        [signed_identity(entry) for entry in statement.entries],
    )
    if previous := frappe.db.get_value(RECEIPT, receipt_name, "content_fingerprint", for_update=True):
        if previous != content_key:
            raise mt940.StatementError("statement_correction_requires_review")
        return None
    if (
        entries
        and not feed.use_stable_bank_reference
        and frappe.db.get_value(
            RECEIPT,
            {
                "feed": feed.name,
                "first_entry_date": ["<=", max(entry.date for entry in entries)],
                "last_entry_date": [">=", first_day],
                "entry_count": [">", 0],
            },
            for_update=True,
        )
    ):
        raise mt940.StatementError("overlap_without_confirmed_unique_bank_references")
    return frappe.get_doc(
        dict(
            doctype=RECEIPT,
            receipt_key=receipt_name,
            feed=feed.name,
            statement_file=file_doc.name,
            company=feed.company,
            bank_account=feed.bank_account,
            currency=feed.currency,
            statement_number=statement.number,
            statement_date=statement.closing.date,
            first_entry_date=first_day,
            last_entry_date=max((entry.date for entry in entries), default=first_day),
            entry_count=len(entries),
            content_fingerprint=content_key,
            **amounts,
        )
    ).insert(ignore_permissions=True)


def validate_overlapping_rows(feed, entries):
    # Overlapping exports may add new lines, but a missing previously seen line
    # on a covered booking date requires bank review even with stable references.
    if not entries or not feed.use_stable_bank_reference:
        return
    dates = [entry.date for _, entry in entries]
    expected = {f"NMB-{key('nmb-bank-reference', feed.name, entry.bank_reference)}" for _, entry in entries}
    existing = frappe.db.get_values(
        "Bank Transaction",
        filters={
            "bank_account": feed.bank_account,
            "date": ["between", [min(dates), max(dates)]],
            "transaction_id": ["like", "NMB-%"],
        },
        fieldname="transaction_id",
        pluck=True,
        for_update=True,
    )
    if not set(existing) <= expected:
        raise mt940.StatementError("overlap_omits_previous_bank_transaction")


def import_rows(feed, receipt, entries):
    inserted = 0
    identities = set()
    for position, entry in entries:
        signature = signed_identity(entry)
        if feed.use_stable_bank_reference:
            if not entry.bank_reference or entry.bank_reference.upper() in {"NONREF", "NOTPROVIDED"}:
                raise mt940.StatementError("missing_confirmed_unique_bank_reference")
            row_key = key("nmb-bank-reference", feed.name, entry.bank_reference)
        else:
            row_key = key("nmb-statement-line", receipt.name, position)
        if row_key in identities:
            raise mt940.StatementError("duplicate_bank_reference_in_statement")
        identities.add(row_key)
        transaction_id = f"NMB-{row_key}"
        previous = frappe.db.get_value(
            "Bank Transaction",
            {"bank_account": feed.bank_account, "transaction_id": transaction_id},
            ["name", "docstatus", "date", "currency", "deposit", "withdrawal"],
            as_dict=True,
            for_update=True,
        )
        if previous:
            original = frappe.db.get_value(
                "AV NMB Statement Line", row_key, "content_fingerprint", for_update=True
            )
            if (
                not original
                or original != signature
                or previous.docstatus != 1
                or previous.date != entry.date
                or previous.currency != feed.currency
                or Decimal(str(previous.deposit or 0)) - Decimal(str(previous.withdrawal or 0))
                != entry.amount
            ):
                raise mt940.StatementError("bank_reference_conflict_requires_review")
            continue
        if frappe.db.get_value("AV NMB Statement Line", row_key, for_update=True):
            raise mt940.StatementError("previous_bank_transaction_missing")
        transaction = frappe.get_doc(
            dict(
                doctype="Bank Transaction",
                bank_account=feed.bank_account,
                company=feed.company,
                date=entry.date,
                currency=feed.currency,
                deposit=max(0, entry.amount),
                withdrawal=max(0, -entry.amount),
                transaction_id=transaction_id,
                transaction_type=entry.code,
                reference_number=(
                    entry.customer_reference
                    if entry.customer_reference.upper() != "NONREF"
                    else entry.bank_reference
                ),
                description=entry.description,
            )
        )
        transaction.insert(ignore_permissions=True)
        transaction.submit()
        frappe.get_doc(
            dict(
                doctype="AV NMB Statement Line",
                line_key=row_key,
                content_fingerprint=signature,
                company=feed.company,
                bank_account=feed.bank_account,
                receipt=receipt.name,
                statement_line=position,
                bank_transaction=transaction.name,
                value_date=entry.value_date,
            )
        ).insert(ignore_permissions=True)
        inserted += 1
    return inserted


def process_file(snapshot, data, remote_key, retry_rejected=False):
    # The worker commits between files. A locking read on MariaDB may need a
    # fresh transaction when a concurrent worker commits the receipt first.
    for _ in range(3):
        try:
            return import_file(snapshot, data, remote_key, retry_rejected)
        except frappe.QueryDeadlockError:
            frappe.db.rollback()
    raise FeedError("concurrent_import_retry_exhausted", retryable=True)


def import_file(snapshot, data, remote_key, retry_rejected):
    # Lock through each file transaction. A failed file never leaves partial bank transactions.
    feed = frappe.get_doc(CONFIG, snapshot.name, for_update=True)
    if not feed.enabled or get_datetime(feed.modified) != get_datetime(snapshot.modified):
        raise FeedError("feed_settings_changed")
    validate_mapping(feed)
    file_key = key(feed.name, sha256(data).hexdigest())
    if frappe.db.get_value(FILE, file_key, for_update=True):
        file_doc = frappe.get_doc(FILE, file_key, for_update=True)
        if file_doc.status != "Rejected" or not retry_rejected:
            return file_doc.status
    else:
        file_doc = frappe.get_doc(
            dict(
                doctype=FILE,
                file_key=file_key,
                remote_key=remote_key,
                feed=feed.name,
                company=feed.company,
                bank_account=feed.bank_account,
                currency=feed.currency,
                status="Rejected",
            )
        ).insert(ignore_permissions=True)
    frappe.db.savepoint("nmb_statement_file")
    try:
        load_file(feed, file_doc, data)
    except (mt940.StatementError, frappe.ValidationError) as error:
        frappe.db.rollback(save_point="nmb_statement_file")
        file_doc.reload()
        file_doc.status = "Rejected"
        file_doc.last_error = (
            str(error) if isinstance(error, mt940.StatementError) else "erpnext_import_validation_failed"
        )
    file_doc.save(ignore_permissions=True)
    return file_doc.status


def load_file(feed, file_doc, data):
    statements = list(join_pages(mt940.parse(data, feed.encoding)))
    if any(
        statement.account != feed.statement_account or statement.closing.currency != feed.currency
        for statement in statements
    ):
        raise mt940.StatementError("statement_account_or_currency_mismatch")
    imported = skipped = 0
    for statement in statements:
        start = getdate(feed.import_from)
        if statement.closing.date < start:
            skipped += len(statement.entries)
            continue
        entries = [(idx, row) for idx, row in enumerate(statement.entries, start=1) if row.date >= start]
        receipt = receipt_for(feed, file_doc, statement, [row for _, row in entries])
        if receipt:
            validate_overlapping_rows(feed, entries)
        count = import_rows(feed, receipt, entries) if receipt else 0
        imported += count
        skipped += len(statement.entries) - count
    file_doc.update(
        {
            "status": "Processed",
            "last_error": None,
            "imported_count": imported,
            "skipped_count": skipped,
            "latest_statement_date": max(statement.closing.date for statement in statements),
        }
    )
