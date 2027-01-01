from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import getdate, now_datetime

from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_songoro.adapter import date_range, new_reference
from av_payments_tz.providers.tcb_songoro.settings import (
    BANK_TRANSACTION,
    FEED,
    RUN,
    SOURCE,
    client_for,
    configuration_fingerprint,
    digest,
    local_now,
    validate_mapping,
)

ROW_FIELDS = ("reference", "booked_at", "valued_at", "direction", "amount", "running_balance", "narration")
STALE_HISTORICAL_REVIEW = "reviewed_transaction_no_longer_eligible"
TRANSACTION_FIELDS = (
    "name",
    "date",
    "currency",
    "company",
    "bank_account",
    "docstatus",
    "reference_number",
    "deposit",
    "withdrawal",
    "transaction_id",
)


def amount(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def movements(row):
    value = amount(row.amount)
    return (value, Decimal(0)) if row.direction == "CR" else (Decimal(0), value)


def validate_window(feed, start, end):
    first, last = date_range(start, end, feed.max_window_days)
    if first < getdate(feed.import_from) or last >= local_now().date():
        raise ProviderError("window_outside_confirmed_import_boundary")
    return first, last


def preview_fingerprint(run):
    return digest(
        run.feed,
        run.company,
        run.bank_account,
        run.currency,
        run.environment,
        run.start_date,
        run.end_date,
        run.request_ref,
        run.response_ref,
        run.response_date,
        *(
            amount(run.get(field))
            for field in ("opening_balance", "closing_balance", "total_debits", "total_credits")
        ),
        [row_evidence(row) for row in run.lines],
    )


def row_evidence(row):
    return tuple(
        amount(row.get(field)) if field in {"amount", "running_balance"} else row.get(field) or ""
        for field in ROW_FIELDS
    )


def row_fingerprint(row):
    # The running balance can change after a late arrival without changing this transaction.
    return digest(
        *(
            value
            for field, value in zip(ROW_FIELDS, row_evidence(row), strict=True)
            if field != "running_balance"
        )
    )


def fetch_preview(feed, start, end, source, requested_by):
    if not feed.enabled:
        raise ProviderError("songoro_feed_disabled")
    if source == "Connection Check":
        first, last = date_range(start, end, feed.max_window_days)
    else:
        first, last = validate_window(feed, start, end)
    run = frappe.get_doc(
        {
            "doctype": RUN,
            "feed": feed.name,
            "company": feed.company,
            "bank_account": feed.bank_account,
            "currency": feed.currency,
            "environment": feed.environment,
            "source": source,
            "requested_by": requested_by,
            "start_date": first,
            "end_date": last,
            "status": "Fetching",
            "request_ref": new_reference(),
        }
    ).insert(ignore_permissions=True)
    frappe.db.commit()
    client = None
    try:
        ledger = validate_mapping(feed)
        run.configuration_fingerprint = configuration_fingerprint(feed, ledger)
        client = client_for(feed)
        statement = client.get_statement(first, last, run.request_ref)
        run.response_ref = statement.response_ref
        run.response_date = statement.response_date
        run.opening_balance = statement.opening
        run.closing_balance = statement.closing
        run.total_debits = sum(line.amount for line in statement.lines if line.direction == "DR")
        run.total_credits = sum(line.amount for line in statement.lines if line.direction == "CR")
        run.row_count = len(statement.lines)
        if source == "Connection Check":
            run.status = "Checked"
        else:
            for line in statement.lines:
                row = run.append(
                    "lines",
                    {
                        "reference": line.reference,
                        "direction": line.direction,
                        "amount": line.amount,
                        "booked_at": line.booked_at,
                        "valued_at": line.valued_at,
                        "running_balance": line.balance,
                        "narration": line.narration,
                        "source_key": digest(
                            "tcb_songoro", feed.environment, feed.bank_account, line.reference.casefold()
                        ),
                    },
                )
                row.row_fingerprint = row_fingerprint(row)
            inspect_preview(run, feed)
            run.preview_fingerprint = preview_fingerprint(run)
        frappe.db.set_value(FEED, feed.name, "last_fetch_at", now_datetime())
    except ProviderError as exc:
        run.status, run.error_code = "Failed", exc.code
    except Exception:
        frappe.db.rollback()
        run = frappe.get_doc(RUN, run.name)
        run.status, run.error_code = "Failed", "preview_worker_error"
    finally:
        if client:
            run.retry_history = "\n".join(client.attempt_history)
            client.http.close()
    run.save(ignore_permissions=True)
    frappe.db.commit()
    return run


def matching_transaction(transaction, run, row, *, exact_reference=False):
    return (
        transaction.docstatus == 1
        and str(transaction.date) == row.booked_at[:10]
        and transaction.company == run.company
        and transaction.bank_account == run.bank_account
        and transaction.currency == run.currency
        and (amount(transaction.deposit), amount(transaction.withdrawal)) == movements(row)
        and (not exact_reference or transaction.reference_number == row.reference)
    )


def transaction_for(name, *, lock=False):
    return frappe.db.get_value(
        BANK_TRANSACTION,
        name,
        TRANSACTION_FIELDS,
        as_dict=True,
        for_update=lock,
    )


def historical_candidates(run, row, *, lock):
    filters = {"bank_account": run.bank_account, "docstatus": ["!=", 2]}
    reference_matches = frappe.db.get_values(
        BANK_TRANSACTION,
        {**filters, "reference_number": row.reference},
        "name",
        pluck=True,
        limit=2,
        for_update=lock,
    )
    deposit, withdrawal = movements(row)
    day_matches = frappe.db.get_values(
        BANK_TRANSACTION,
        {**filters, "date": row.booked_at[:10], "deposit": deposit, "withdrawal": withdrawal},
        ["name", "transaction_id"],
        as_dict=True,
        for_update=lock,
    )
    return list(
        dict.fromkeys(
            [
                *reference_matches,
                *(txn.name for txn in day_matches if not (txn.transaction_id or "").startswith("SONGORO-")),
            ]
        )
    )


def reconcile_identity(run, row, *, lock):
    previous = frappe.db.get_value(
        SOURCE,
        row.source_key,
        ["fingerprint", "bank_transaction"],
        as_dict=True,
        for_update=lock,
    )
    if previous:
        txn = transaction_for(previous.bank_transaction, lock=lock)
        if (
            not txn
            or previous.fingerprint != row.row_fingerprint
            or not matching_transaction(
                txn, run, row, exact_reference=(txn.transaction_id or "").startswith("SONGORO-")
            )
        ):
            return "Conflict", None, "changed_or_missing_prior_import"
        return "Duplicate", txn.name, None

    candidates = historical_candidates(run, row, lock=lock)
    if row.get("reviewed_transaction"):
        selected = row.reviewed_transaction
        txn = transaction_for(selected, lock=lock)
        if (
            selected in candidates
            and txn
            and matching_transaction(txn, run, row)
            and not frappe.db.get_value(SOURCE, {"bank_transaction": selected}, "name", for_update=lock)
        ):
            return "Link existing", selected, None
        return "Conflict", selected, STALE_HISTORICAL_REVIEW
    if candidates:
        return (
            "Historical review",
            candidates[0] if len(candidates) == 1 else None,
            "possible_prior_bank_transaction",
        )
    return "New", None, None


def inspect_preview(run, feed, *, lock=False):
    covered_keys = set(
        frappe.db.get_values(
            SOURCE,
            {"feed": feed.name, "booking_date": ["between", [run.start_date, run.end_date]]},
            "source_key",
            pluck=True,
            for_update=lock,
        )
    )
    run.error_code = None
    if not covered_keys.issubset({row.source_key for row in run.lines}):
        run.error_code = "overlap_omits_previous_transaction"
    reviewed = set()
    for row in run.lines:
        row.result, row.candidate, row.reason = reconcile_identity(run, row, lock=lock)
        if row.result == "Link existing":
            if row.candidate in reviewed:
                row.result, row.reason = "Conflict", "same_historical_transaction_selected_twice"
            reviewed.add(row.candidate)
    run.new_rows = sum(row.result == "New" for row in run.lines)
    run.duplicate_rows = sum(row.result in {"Duplicate", "Link existing"} for row in run.lines)
    run.exception_rows = sum(row.result in {"Conflict", "Historical review"} for row in run.lines)
    if run.exception_rows and not run.error_code:
        run.error_code = "statement_rows_require_review"
    run.status = "Review" if run.error_code else "Validated"


def verify_unchanged(feed, run):
    if not feed.enabled or not feed.statement_contract_confirmed:
        raise ProviderError("confirm_statement_contract_before_import")
    ledger = validate_mapping(feed, lock=True)
    if (
        run.status not in {"Validated", "Review"}
        or run.feed != feed.name
        or run.configuration_fingerprint != configuration_fingerprint(feed, ledger)
        or run.preview_fingerprint != preview_fingerprint(run)
        or any(row.row_fingerprint != row_fingerprint(row) for row in run.lines)
    ):
        raise ProviderError("statement_preview_changed_or_unavailable")
    validate_window(feed, run.start_date, run.end_date)


def contiguous_coverage(feed, *, lock=False):
    end = getdate(feed.import_from) - timedelta(days=1)
    windows = frappe.db.get_values(
        RUN,
        {"feed": feed.name, "status": "Imported"},
        ["start_date", "end_date"],
        as_dict=True,
        order_by="start_date asc",
        for_update=lock,
    )
    for window in windows:
        if window.start_date > end + timedelta(days=1):
            break
        end = max(end, window.end_date)
    return end if end >= getdate(feed.import_from) else None


def import_run(feed, name, approved_by):
    # Lock the feed before checking its activation state, then lock the native Bank Account.
    feed = frappe.get_doc(FEED, feed.name, for_update=True)
    run = frappe.get_doc(RUN, name, for_update=True)
    if run.status == "Imported":
        return run
    verify_unchanged(feed, run)
    inspect_preview(run, feed, lock=True)
    if run.status != "Validated":
        run.save(ignore_permissions=True)
        return run

    inserted = 0
    for row in run.lines:
        if row.result == "Duplicate":
            row.bank_transaction = row.candidate
            continue
        historical = row.result == "Link existing"
        if historical:
            row.bank_transaction = row.candidate
        else:
            deposit, withdrawal = movements(row)
            transaction = frappe.get_doc(
                {
                    "doctype": BANK_TRANSACTION,
                    "bank_account": feed.bank_account,
                    "company": feed.company,
                    "currency": feed.currency,
                    "date": row.booked_at[:10],
                    "deposit": deposit,
                    "withdrawal": withdrawal,
                    "transaction_id": f"SONGORO-{row.source_key}",
                    "reference_number": row.reference,
                    "description": row.narration,
                    "transaction_type": row.direction,
                }
            ).insert(ignore_permissions=True)
            transaction.submit()
            row.bank_transaction = transaction.name
            row.result = "Imported"
            inserted += 1

        frappe.get_doc(
            {
                "doctype": SOURCE,
                "source_key": row.source_key,
                "bank_transaction": row.bank_transaction,
                "feed": feed.name,
                "run": run.name,
                "company": run.company,
                "bank_account": run.bank_account,
                "fingerprint": row.row_fingerprint,
                "reference": row.reference,
                "booking_date": row.booked_at[:10],
                "reconciliation_result": "Historical link" if historical else "Pending",
            }
        ).insert(ignore_permissions=True)
    run.status = "Imported"
    run.imported_at = now_datetime()
    run.approved_by = approved_by
    run.imported_rows = inserted
    run.save(ignore_permissions=True)
    frappe.db.set_value(FEED, feed.name, "covered_through", contiguous_coverage(feed, lock=True))
    return run
