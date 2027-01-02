"""Exercise Songoro imports and native reconciliation on a disposable ERPNext site."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import reconcile_vouchers

from av_payments_tz.av_payments.report.av_songoro_morning_summary.av_songoro_morning_summary import execute
from av_payments_tz.core import api
from av_payments_tz.core import jobs as payment_jobs
from av_payments_tz.core.access import AUDITOR, OPERATOR
from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_cms.adapter import TCBCMS
from av_payments_tz.providers.tcb_songoro import analytics, importer, jobs, reconciliation
from av_payments_tz.providers.tcb_songoro.adapter import normalize
from av_payments_tz.providers.tcb_songoro.reconciliation import reconcile_open
from av_payments_tz.providers.tcb_songoro.settings import BANK_TRANSACTION, FEED, RUN, SOURCE, local_now
from av_payments_tz.tests.smoke import ensure_fiscal_year, make_configuration, request
from av_payments_tz.tests.test_unit_songoro import statement


def make_feed(first):
    with patch.dict(frappe.conf, {"tcb_cms_sandbox_hosts": ["tcb.example"]}):
        base = make_configuration()
    frappe.db.set_value("Bank Account", base.bank_account, "bank_account_no", "001122")
    feed = api.new_document(
        FEED,
        company=base.company,
        bank_account=base.bank_account,
        statement_account="001122",
        client_id="fixture",
        client_secret="fixture-only",
        import_from=first,
        pull_time="06:00:00",
    )
    assert not feed.enabled and not feed.schedule_enabled
    feed.enabled = 1
    feed.statement_contract_confirmed = 1
    feed.automatic_matching = 1
    return feed.save()


def fixture_client(data):
    client = Mock(attempt_history=[])

    def fetch(first, last, ref):
        return normalize(
            {"requestRef": ref, **{key: val for key, val in data.items() if key != "requestRef"}},
            first,
            last,
            ref,
            "001122",
            "TZS",
        )

    client.get_statement.side_effect = fetch
    return client


def preview(feed, first, last, payload=None):
    if payload is None:
        payload = statement(str(first), str(last))
    with patch.object(importer, "client_for", return_value=fixture_client(payload)):
        return importer.fetch_preview(feed, first, last, "Manual", "Administrator")


def bank_count(feed):
    return frappe.db.count(BANK_TRANSACTION, {"bank_account": feed.bank_account})


def approve_concurrently(feed, one, two):
    site, sites_path = frappe.local.site, frappe.local.sites_path
    entered = Event()

    def second():
        frappe.init(site=site, sites_path=sites_path)
        frappe.connect()
        frappe.set_user("Administrator")
        try:
            entered.set()
            run = importer.import_run(frappe.get_doc(FEED, feed.name), two.name, "Administrator")
            frappe.db.commit()
            return run.status, run.imported_rows
        finally:
            frappe.destroy()

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert importer.import_run(feed, one.name, "Administrator").imported_rows == 1
        future = pool.submit(second)
        try:
            assert entered.wait(8)
            assert not future.done()
        finally:
            frappe.db.commit()
        assert future.result(timeout=20) == ("Imported", 0)


def verify_statement_flow():
    assert frappe.conf.allow_tests, "Run only on a disposable site with allow_tests"
    if not frappe.db.exists("Warehouse Type", "Transit"):
        api.new_document("Warehouse Type", name="Transit")
    yesterday = local_now().date() - timedelta(days=1)
    first = yesterday - timedelta(days=2)
    feed, other = make_feed(first), make_feed(first)
    counts = [
        (doctype, frappe.db.count(doctype, {"company": feed.company}))
        for doctype in ("Payment Entry", "Journal Entry", "GL Entry")
    ]
    first_run, second_run = preview(feed, first, yesterday), preview(feed, first, yesterday)
    assert first_run.status == second_run.status == "Validated"
    verify_changed_bank_ledger(feed, first_run)
    approve_concurrently(feed, first_run, second_run)
    assert bank_count(feed) == 1
    assert frappe.db.get_value(FEED, feed.name, "covered_through") == yesterday
    assert all(frappe.db.count(doctype, {"company": feed.company}) == count for doctype, count in counts)

    changed = statement(str(first), str(yesterday))
    changed["transactions"][0]["narration"] = "Bank revised the transaction"
    conflict = preview(feed, first, yesterday, changed)
    assert conflict.status == "Review" and conflict.lines[0].result == "Conflict"
    omitted = preview(feed, first, yesterday, statement(str(first), str(yesterday), lines=False))
    assert omitted.error_code == "overlap_omits_previous_transaction"
    malformed = statement(str(first), str(yesterday))
    malformed["accountNumber"] = "001123"
    assert preview(feed, first, yesterday, malformed).error_code == "statement_account_or_currency_mismatch"
    assert bank_count(feed) == 1

    legacy = api.new_document(
        BANK_TRANSACTION,
        company=other.company,
        bank_account=other.bank_account,
        currency=other.currency,
        date=first,
        withdrawal=110_000,
        reference_number="MANUAL",
    )
    legacy.submit()
    historical = preview(other, first, yesterday)
    assert historical.status == "Review" and historical.lines[0].candidate == legacy.name
    jobs.review_existing(historical.name, "LINE-1", legacy.name)
    assert importer.import_run(other, historical.name, "Administrator").imported_rows == 0
    assert bank_count(other) == 1
    assert frappe.db.exists(SOURCE, {"bank_transaction": legacy.name})
    frappe.db.commit()

    verify_historical_reselection(first, yesterday)
    verify_scheduling(feed, other, yesterday)
    verify_matching(feed, first)
    verify_roles(feed, other)
    verify_cms_credit(feed, first, yesterday)
    for doctype, name in [
        ("Report", analytics.REPORT),
        ("Number Card", "AV Songoro Delayed Feeds"),
        ("Dashboard Chart", "AV Songoro Runs by Status"),
        ("Dashboard Chart Source", "AV Songoro Runs by Status Source"),
    ]:
        assert frappe.db.exists(doctype, name), f"Missing {doctype}: {name}"
    dashboard = frappe.get_doc("Dashboard", "AV Payment Operations")
    assert "AV Songoro Runs by Status" in {row.chart for row in dashboard.charts}
    verify_action_recovery(first, yesterday)
    verify_manual_matching_concurrency(first, yesterday)
    verify_missed_schedule_catchup(yesterday)


def verify_action_recovery(first, yesterday):
    """Follow the Desk actions and worker through a rolled-back import and a safe replay."""
    feed = make_feed(first)
    voucher_counts = {
        doctype: frappe.db.count(doctype, {"company": feed.company})
        for doctype in ("Payment Entry", "Journal Entry", "GL Entry")
    }

    def run_action(method, *args):
        with patch.object(jobs, "queue") as enqueue:
            method(*args)
        enqueue.assert_called_once()
        _, action = enqueue.call_args.args
        jobs.execute(feed.name, action, **enqueue.call_args.kwargs)

    with patch.object(
        importer, "client_for", return_value=fixture_client(statement(str(first), str(yesterday)))
    ):
        run_action(jobs.request_preview, feed.name, str(first), str(yesterday))
    run = frappe.get_doc(RUN, {"feed": feed.name, "source": "Manual"})
    assert run.status == "Validated" and run.total_debits == 110_000 and run.total_credits == 0
    assert bank_count(feed) == 0

    # Coverage is calculated after the native transaction, provenance and run have been written.
    with patch.object(importer, "contiguous_coverage", side_effect=RuntimeError("fixture interruption")):
        run_action(jobs.approve_import, run.name)
    run.reload()
    assert run.status == "Validated" and run.error_code == "import_failed_retry_approval"
    assert bank_count(feed) == 0 and not frappe.db.exists(SOURCE, {"feed": feed.name})
    assert not frappe.db.get_value(FEED, feed.name, "covered_through")

    run_action(jobs.approve_import, run.name)
    run.reload()
    assert run.status == "Imported" and run.imported_rows == 1
    with patch.object(jobs, "queue") as enqueue:
        jobs.approve_import(run.name)
    enqueue.assert_not_called()
    overlap_end = first + timedelta(days=1)
    replay = preview(feed, first, overlap_end)
    assert replay.status == "Validated" and replay.duplicate_rows == 1
    run_action(jobs.approve_import, replay.name)
    assert frappe.db.get_value(RUN, replay.name, "imported_rows") == 0
    assert bank_count(feed) == frappe.db.count(SOURCE, {"feed": feed.name}) == 1
    assert all(
        frappe.db.count(doctype, {"company": feed.company}) == count
        for doctype, count in voucher_counts.items()
    )

    # The next banking day is missing until an explicit empty statement is imported.
    recovery_day = datetime.combine(yesterday + timedelta(days=2), datetime.min.time())
    before_cutoff = recovery_day.replace(hour=7)
    cutoff = recovery_day.replace(hour=8)
    with patch("av_payments_tz.providers.tcb_songoro.settings.local_now", return_value=recovery_day):
        feed.reload()
        feed.schedule_enabled = 1
        feed.overlap_days = 0
        feed.save()

    def report(at, *, stale_only=False):
        with patch(f"{execute.__module__}.local_now", return_value=at):
            return execute({"company": feed.company, "stale_only": int(stale_only)})[1]

    (waiting,) = report(before_cutoff)
    assert waiting["readiness"] == "Awaiting feed" and waiting["missing_days"] == 1
    assert not report(before_cutoff, stale_only=True)
    (delayed,) = report(cutoff, stale_only=True)
    assert delayed["readiness"] == "Delayed" and delayed["missing_days"] == 1

    missing_day = str(yesterday + timedelta(days=1))
    empty = statement(missing_day, missing_day, lines=False)
    empty.update(openingBalance=4_890_000, closingBalance=4_890_000)
    with (
        patch.object(jobs, "local_now", return_value=cutoff),
        patch.object(importer, "local_now", return_value=cutoff),
        patch.object(importer, "client_for", return_value=fixture_client(empty)),
    ):
        jobs.execute(feed.name, "scheduled")
    (recovered,) = report(cutoff)
    assert recovered["readiness"] == "Current" and recovered["missing_days"] == 0
    assert recovered["outstanding"] == 1 and not report(cutoff, stale_only=True)


def verify_historical_reselection(first, yesterday):
    feed = make_feed(first)

    def submitted_transaction(reference):
        txn = api.new_document(
            BANK_TRANSACTION,
            company=feed.company,
            bank_account=feed.bank_account,
            currency=feed.currency,
            date=first,
            withdrawal=110_000,
            reference_number=reference,
        )
        txn.submit()
        return txn

    def approve(run):
        with patch.object(jobs, "queue") as enqueue:
            jobs.approve_import(run.name)
        enqueue.assert_called_once()
        _, action = enqueue.call_args.args
        jobs.execute(feed.name, action, **enqueue.call_args.kwargs)
        return run.reload()

    original = submitted_transaction("ORIGINAL-MANUAL")
    run = preview(feed, first, yesterday)
    assert run.status == "Review" and run.lines[0].candidate == original.name
    jobs.review_existing(run.name, "LINE-1", original.name)
    assert run.reload().status == "Validated"

    original.cancel()
    replacement = submitted_transaction("REPLACEMENT-MANUAL")
    counts = {
        doctype: frappe.db.count(doctype, {"company": feed.company})
        for doctype in (BANK_TRANSACTION, "Payment Entry", "Journal Entry", "GL Entry")
    }
    assert approve(run).status == "Review"
    assert run.lines[0].reason == "reviewed_transaction_no_longer_eligible"
    assert not frappe.db.exists(SOURCE, {"feed": feed.name})
    assert not frappe.db.get_value(FEED, feed.name, "covered_through")
    with TestCase().assertRaisesRegex(frappe.ValidationError, "historical_transaction_does_not_match_row"):
        jobs.review_existing(run.name, "LINE-1", original.name)
    frappe.db.rollback()

    jobs.review_existing(run.name, "LINE-1", replacement.name)
    assert run.reload().status == "Validated" and run.lines[0].reviewed_transaction == replacement.name
    assert approve(run).status == "Imported" and run.imported_rows == 0
    assert frappe.db.get_value(SOURCE, {"run": run.name}, "bank_transaction") == replacement.name
    assert frappe.db.get_value(FEED, feed.name, "covered_through") == yesterday
    assert all(
        frappe.db.count(doctype, {"company": feed.company}) == count for doctype, count in counts.items()
    )


def verify_changed_bank_ledger(feed, run):
    ledger = frappe.db.get_value("Bank Account", feed.bank_account, "account")
    parent = frappe.db.get_value("Account", ledger, "parent_account")
    new = api.new_document(
        "Account",
        company=feed.company,
        account_name="Songoro Changed Ledger",
        parent_account=parent,
        account_type="Bank",
        account_currency=feed.currency,
        is_group=0,
    )
    frappe.db.set_value("Bank Account", feed.bank_account, "account", new.name)
    try:
        with TestCase().assertRaisesRegex(ProviderError, "statement_preview_changed_or_unavailable"):
            importer.import_run(feed, run.name, "Administrator")
        assert bank_count(feed) == 0
    finally:
        frappe.db.set_value("Bank Account", feed.bank_account, "account", ledger)
        frappe.db.commit()


def verify_scheduling(feed, other, yesterday):
    slot = datetime.combine(yesterday + timedelta(days=1), datetime.min.time()).replace(hour=7)
    with patch(
        "av_payments_tz.providers.tcb_songoro.settings.local_now", return_value=slot - timedelta(hours=2)
    ):
        feed.reload()
        feed.schedule_enabled = 1
        feed.save()
        other.reload()
        other.schedule_enabled = 1
        other.frequency = "Weekly"
        other.weekly_day = jobs.WEEKDAYS[(slot.weekday() + 1) % 7]
        other.save()
    assert feed.next_scheduled_at < slot < other.next_scheduled_at
    with patch.object(jobs, "local_now", return_value=slot), patch.object(jobs, "queue") as queued:
        jobs.dispatch()
        assert [call.args[0].name for call in queued.call_args_list] == [feed.name]
    empty = statement(str(yesterday), str(yesterday), lines=False)
    bad = {**empty, "responseCode": "99"}
    with (
        patch.object(jobs, "local_now", return_value=slot),
        patch.object(importer, "client_for", return_value=fixture_client(bad)),
    ):
        jobs.scheduled_pull(feed)
    feed.reload()
    assert feed.last_error == "bank_business_error" and feed.schedule_state == "Retry"
    feed_retry = feed.next_scheduled_at
    with (
        patch.object(jobs, "local_now", return_value=feed_retry),
        patch.object(importer, "client_for", return_value=fixture_client(empty)),
    ):
        jobs.scheduled_pull(feed)
    feed.reload()
    assert feed.schedule_state == "Current" and not feed.last_error
    assert bank_count(feed) == 1
    feed.schedule_enabled = 0
    feed.save()
    assert not feed.next_scheduled_at
    with patch("av_payments_tz.providers.tcb_songoro.settings.local_now", return_value=slot):
        feed.schedule_enabled = 1
        feed.pull_time = "07:30:00"
        feed.save()
    assert feed.next_scheduled_at == slot + timedelta(minutes=30)
    frappe.db.commit()


def verify_missed_schedule_catchup(yesterday):
    """A dispatcher outage catches up from contiguous coverage in bounded windows."""
    start = yesterday - timedelta(days=6)
    feed = make_feed(start)
    first_due = datetime.combine(start + timedelta(days=1), datetime.min.time()).replace(hour=6)
    with patch(
        "av_payments_tz.providers.tcb_songoro.settings.local_now",
        return_value=first_due - timedelta(hours=1),
    ):
        feed.schedule_enabled = 1
        feed.automatic_matching = 0
        feed.max_window_days = 3
        feed.overlap_days = 1
        feed.save()
    assert feed.next_scheduled_at == first_due and not feed.covered_through
    counts = {
        doctype: frappe.db.count(doctype, {"company": feed.company})
        for doctype in ("Payment Entry", "Journal Entry", "GL Entry")
    }

    replay_date = start + timedelta(days=2)
    windows = (
        (start, replay_date),
        (replay_date, start + timedelta(days=4)),
        (start + timedelta(days=4), yesterday),
    )
    first_tick = datetime.combine(yesterday + timedelta(days=1), datetime.min.time()).replace(hour=7)
    for index, (window_start, window_end) in enumerate(windows):
        now = first_tick + timedelta(minutes=5 * index)
        payload = statement(str(window_start), str(window_end), lines=index < 2)
        if index < 2:
            payload["transactions"][0].update(
                valueDate=f"{replay_date} 10:15:00",
                transactionDate=f"{replay_date} 10:15:00",
            )
        else:
            payload.update(openingBalance=4_890_000, closingBalance=4_890_000)

        client = fixture_client(payload)
        with (
            patch.object(jobs, "local_now", return_value=now),
            patch.object(importer, "local_now", return_value=now),
            patch.object(importer, "client_for", return_value=client),
            patch.object(jobs, "queue") as enqueue,
        ):
            jobs.dispatch()
            actions = [call.args[1] for call in enqueue.call_args_list if call.args[0].name == feed.name]
            assert actions == ["scheduled"]
            jobs.execute(feed.name, actions[0])

        client.get_statement.assert_called_once()
        assert client.get_statement.call_args.args[:2] == (window_start, window_end)
        run = frappe.get_doc(RUN, {"feed": feed.name, "start_date": window_start, "end_date": window_end})
        assert run.source == "Scheduled" and run.status == "Imported"
        assert run.imported_rows == int(index == 0) and run.duplicate_rows == int(index == 1)
        feed.reload()
        assert feed.covered_through == window_end and feed.last_fetch_at
        assert bank_count(feed) == frappe.db.count(SOURCE, {"feed": feed.name}) == 1
        if window_end < yesterday:
            assert feed.schedule_state == "Due"
            assert feed.next_scheduled_at == now + timedelta(minutes=5)

    assert not feed.last_error and feed.schedule_state == "Current"
    assert feed.next_scheduled_at == first_tick.replace(hour=6) + timedelta(days=1)
    with (
        patch.object(jobs, "local_now", return_value=now + timedelta(minutes=5)),
        patch.object(jobs, "queue") as enqueue,
    ):
        jobs.dispatch()
    assert all(call.args[0].name != feed.name for call in enqueue.call_args_list)
    assert all(
        frappe.db.count(doctype, {"company": feed.company}) == count for doctype, count in counts.items()
    )


def make_matching_journal(feed, first, value):
    ensure_fiscal_year(first)
    account = frappe.db.get_value("Bank Account", feed.bank_account, "account")
    cash = frappe.db.get_value(
        "Account",
        {"company": feed.company, "account_type": "Cash", "is_group": 0},
    )
    if not cash:
        parent = frappe.db.get_value(
            "Account", {"company": feed.company, "root_type": "Asset", "is_group": 1}
        )
        cash = api.new_document(
            "Account",
            company=feed.company,
            account_name="Songoro Test Cash",
            parent_account=parent,
            account_type="Cash",
            is_group=0,
        ).name
    voucher = api.new_document(
        "Journal Entry",
        company=feed.company,
        posting_date=first,
        voucher_type="Journal Entry",
        cheque_no="LINE-1",
        cheque_date=first,
        accounts=[
            {
                "account": account,
                "credit_in_account_currency": max(0, value),
                "debit_in_account_currency": max(0, -value),
            },
            {
                "account": cash,
                "debit_in_account_currency": max(0, value),
                "credit_in_account_currency": max(0, -value),
            },
        ],
    )
    voucher.submit()
    frappe.db.commit()
    return voucher


def verify_matching(feed, first):
    line = frappe.db.get_value(SOURCE, {"feed": feed.name}, "name")
    reconcile_open(feed.name)
    assert frappe.db.get_value(SOURCE, line, "reconciliation_result") == "No exact voucher"
    wrong_direction = make_matching_journal(feed, first, -110_000)
    reconcile_open(feed.name)
    assert (
        frappe.db.get_value(SOURCE, line, "reconciliation_result") == "Voucher differs or already allocated"
    )
    voucher = make_matching_journal(feed, first, 110_000)
    reconcile_open(feed.name)
    assert frappe.db.get_value(SOURCE, line, "reconciliation_result") == "Repeated voucher reference"
    wrong_direction.reload().cancel()
    frappe.db.commit()
    verify_changed_import_evidence(feed, line, voucher, first)
    verify_scheduled_matching(feed, line, voucher, first)


def verify_changed_import_evidence(feed, line, voucher, first):
    bank_transaction = frappe.db.get_value(SOURCE, line, "bank_transaction")
    original = {"date": first, "deposit": 0, "withdrawal": 110_000, "unallocated_amount": 110_000}
    due = datetime.combine(local_now().date(), datetime.min.time()).replace(hour=9)
    changes = (
        {"date": first + timedelta(days=1)},  # Still inside the voucher date tolerance.
        {"withdrawal": 120_000, "unallocated_amount": 120_000},
        {"deposit": 110_000, "withdrawal": 0},
    )
    try:
        for changed in changes:
            # Simulate an out-of-band change after import without changing the saved bank evidence.
            frappe.db.set_value(BANK_TRANSACTION, bank_transaction, {**original, **changed})
            frappe.db.set_value(FEED, feed.name, "match_next_at", due)
            frappe.db.commit()
            with patch.object(jobs, "local_now", return_value=due):
                jobs.execute(feed.name, "scheduled_match")
            evidence = frappe.get_doc(SOURCE, line)
            assert evidence.reconciliation_result == "Imported statement evidence differs"
            assert not evidence.voucher
            assert not frappe.get_doc(BANK_TRANSACTION, bank_transaction).payment_entries
            assert not frappe.db.get_value("Journal Entry", voucher.name, "clearance_date")
    finally:
        frappe.db.set_value(BANK_TRANSACTION, bank_transaction, original)
        frappe.db.commit()


def verify_scheduled_matching(feed, line, voucher, first):
    due = datetime.combine(local_now().date(), datetime.min.time()).replace(hour=10)
    retry_at = due + timedelta(minutes=15)
    bank_transaction = frappe.db.get_value(SOURCE, line, "bank_transaction")
    counts = {
        doctype: frappe.db.count(doctype, {"company": feed.company})
        for doctype in (BANK_TRANSACTION, SOURCE, RUN, "Payment Entry", "Journal Entry", "GL Entry")
    }
    coverage = frappe.db.get_value(FEED, feed.name, "covered_through")
    frappe.db.set_value(FEED, feed.name, {"match_next_at": due, "match_attempts": 0})
    frappe.db.commit()

    save_result = reconciliation.result

    def fail_after_match(*args):
        save_result(*args)
        if args[1] == "Matched":
            raise RuntimeError("Fixture interruption after native allocation and match evidence")

    report_clock = f"{execute.__module__}.local_now"
    with (
        patch.object(jobs, "local_now", return_value=due),
        patch.object(reconciliation, "result", side_effect=fail_after_match) as record,
    ):
        jobs.execute(feed.name, "scheduled_match")

    assert [call.args[1] for call in record.call_args_list] == ["Matched", "Worker error"]
    evidence = frappe.get_doc(SOURCE, line)
    assert evidence.reconciliation_result == "Worker error" and not evidence.voucher
    transaction = frappe.get_doc(BANK_TRANSACTION, bank_transaction)
    assert transaction.unallocated_amount == 110_000 and not transaction.payment_entries
    assert not frappe.db.get_value("Journal Entry", voucher.name, "clearance_date")
    feed.reload()
    assert feed.reconciliation_error == "matching_worker_error"
    assert feed.match_attempts == 1 and feed.match_next_at == retry_at
    with patch(report_clock, return_value=due):
        _, (summary,) = execute({"company": feed.company})
    assert summary["exception"] == "matching_worker_error"
    assert summary["readiness"] == "Current" and summary["outstanding"] == 1

    def request_preview_with_response(response):
        with patch.object(jobs, "queue") as enqueue:
            jobs.request_preview(feed.name, str(first), str(first))
        enqueue.assert_called_once()
        _, action = enqueue.call_args.args
        with patch.object(importer, "client_for", return_value=fixture_client(response)):
            jobs.execute(feed.name, action, **enqueue.call_args.kwargs)

    response = statement(str(first), str(first))
    request_preview_with_response({**response, "responseCode": "99"})
    counts[RUN] += 1
    with patch(report_clock, return_value=due):
        columns, (summary,) = execute({"company": feed.company})
    assert {"statement_exception", "reconciliation_exception"} <= {column["fieldname"] for column in columns}
    assert summary["statement_exception"] == "bank_business_error"
    assert summary["reconciliation_exception"] == "matching_worker_error"
    assert summary["exception"] == "bank_business_error"

    with (
        patch.object(jobs, "local_now", return_value=retry_at - timedelta(seconds=1)),
        patch.object(jobs, "reconcile_open") as reconcile,
    ):
        jobs.execute(feed.name, "scheduled_match")
    reconcile.assert_not_called()

    with patch.object(jobs, "local_now", return_value=retry_at):
        jobs.execute(feed.name, "scheduled_match")
        jobs.execute(feed.name, "scheduled_match")

    evidence.reload()
    assert evidence.reconciliation_result == "Matched", evidence.reconciliation_result
    assert evidence.voucher == voucher.name and evidence.matched_amount == 110_000
    transaction.reload()
    assert transaction.status == "Reconciled" and transaction.unallocated_amount == 0
    assert len(transaction.payment_entries) == 1
    assert transaction.payment_entries[0].payment_entry == voucher.name
    assert transaction.payment_entries[0].allocated_amount == 110_000
    assert frappe.db.get_value("Journal Entry", voucher.name, "clearance_date") == first
    feed.reload()
    assert not feed.reconciliation_error and not feed.match_attempts
    assert feed.match_next_at == retry_at + timedelta(days=1)
    assert feed.covered_through == coverage
    assert all(
        frappe.db.count(doctype, {"company": feed.company}) == count for doctype, count in counts.items()
    )
    with patch(report_clock, return_value=retry_at):
        _, (summary,) = execute({"company": feed.company})
    assert summary["statement_exception"] == "bank_business_error"
    assert not summary["reconciliation_exception"]
    assert summary["reconciled"] == 1 and summary["outstanding"] == 0

    request_preview_with_response(response)
    with patch(report_clock, return_value=retry_at):
        _, (summary,) = execute({"company": feed.company})
    assert summary["latest_status"] == "Validated"
    assert not summary["statement_exception"] and not summary["reconciliation_exception"]
    assert not summary["exception"] and summary["readiness"] == "Current"


def verify_manual_matching_concurrency(first, yesterday):
    """A native allocation in progress takes precedence over the scheduled candidate."""
    feed = make_feed(first)
    feed.schedule_enabled = 1
    feed.save()
    run = preview(feed, first, yesterday)
    assert importer.import_run(feed, run.name, "Administrator").imported_rows == 1
    evidence = frappe.get_doc(SOURCE, {"feed": feed.name})
    voucher = make_matching_journal(feed, first, 110_000)
    manual_row = api.new_document(
        BANK_TRANSACTION,
        company=feed.company,
        bank_account=feed.bank_account,
        currency=feed.currency,
        date=first,
        withdrawal=110_000,
        reference_number="MANUAL-FIXTURE",
    )
    manual_row.submit()
    due = local_now()
    frappe.db.set_value(FEED, feed.name, "match_next_at", due)
    frappe.db.commit()

    counts = {
        doctype: frappe.db.count(doctype, {"company": feed.company})
        for doctype in (BANK_TRANSACTION, "Payment Entry", "Journal Entry", "GL Entry")
    }
    site, sites_path = frappe.local.site, frappe.local.sites_path
    reached_candidate = Event()
    match_line = reconciliation.reconcile_line

    def track_candidate(active_feed, line):
        if line.name == evidence.name:
            reached_candidate.set()
        return match_line(active_feed, line)

    def run_scheduled_match():
        frappe.init(site=site, sites_path=sites_path)
        try:
            frappe.connect()
            frappe.set_user("Administrator")
            jobs.execute(feed.name, "scheduled_match")
        finally:
            frappe.destroy()

    with (
        patch.object(jobs, "local_now", return_value=due),
        patch.object(reconciliation, "reconcile_line", side_effect=track_candidate),
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        allocation = reconcile_vouchers(
            manual_row.name,
            json.dumps([{"payment_doctype": "Journal Entry", "payment_name": voucher.name}]),
        )
        assert allocation.status == "Reconciled"
        scheduled = pool.submit(run_scheduled_match)
        try:
            assert reached_candidate.wait(10), "Scheduled matching did not reach the imported line"
            assert not scheduled.done(), "Scheduled matching finished before the native allocation committed"
        finally:
            frappe.db.commit()
        scheduled.result(timeout=20)

    manual_row.reload()
    assert manual_row.status == "Reconciled" and manual_row.unallocated_amount == 0
    assert len(manual_row.payment_entries) == 1
    assert manual_row.payment_entries[0].payment_entry == voucher.name
    assert manual_row.payment_entries[0].allocated_amount == 110_000
    evidence.reload()
    assert evidence.reconciliation_result == "Voucher differs or already allocated"
    assert not evidence.voucher
    imported = frappe.get_doc(BANK_TRANSACTION, evidence.bank_transaction)
    assert imported.unallocated_amount == 110_000 and not imported.payment_entries
    assert not frappe.db.get_value(FEED, feed.name, "reconciliation_error")
    assert all(
        frappe.db.count(doctype, {"company": feed.company}) == count for doctype, count in counts.items()
    )


def verify_roles(feed, other):
    for role in (OPERATOR, AUDITOR):
        user = api.new_document(
            "User",
            email=f"songoro-{role.split()[-1]}-{feed.name}@example.test",
            first_name="Songoro Test",
            user_type="System User",
            send_welcome_email=0,
            roles=[{"role": role}, {"role": "Accounts User"}],
        )
        api.new_document(
            "User Permission",
            user=user.name,
            allow="Company",
            for_value=feed.company,
            apply_to_all_doctypes=1,
        )
        frappe.set_user(user.name)
        try:
            assert frappe.get_list(FEED, pluck="name") == [feed.name]
            assert set(frappe.get_list(RUN, pluck="company")) == {feed.company}
            assert {row.name for row in analytics.feeds()} == {feed.name}
            _, summary = execute()
            assert len(summary) == 1 and summary[0]["reconciled"] == 1 and summary[0]["outstanding"] == 0
            chart = analytics.runs_by_status()
            assert sum(chart["datasets"][0]["values"]) == frappe.db.count(RUN, {"feed": feed.name})
            with TestCase().assertRaises(frappe.PermissionError):
                jobs.request_preview(other.name, "2026-02-01", "2026-02-01")
            if role == AUDITOR:
                with TestCase().assertRaises(frappe.PermissionError):
                    jobs.request_preview(feed.name, "2026-02-01", "2026-02-01")
        finally:
            frappe.set_user("Administrator")


def verify_cms_credit(feed, first, yesterday):
    config = frappe.get_doc(
        "AV Payment Provider Configuration", {"company": feed.company, "provider": "tcb_cms"}
    )
    app_settings = "AV Payments Settings"
    app_enabled = frappe.db.get_single_value(app_settings, "enabled")
    frappe.db.set_single_value(app_settings, "enabled", 1)
    try:
        with patch.dict(frappe.conf, {"tcb_cms_sandbox_hosts": ["tcb.example"]}):
            collection = request(config, "songoro-cms-credit")
            with patch.object(TCBCMS, "post", return_value=[{"Status": 0}]):
                payment_jobs.process("AV Payment Transaction", collection["name"])
            bank_settlement = [
                {
                    "ptid": "SONGORO-FIXTURE-SETTLEMENT",
                    "acct_no": config.tcb_cms_settings[0].profile_id,
                    "reference": collection["reference"],
                    "amount": "100.00",
                    "trans_date": f"{first} 11:00:00.000",
                }
            ]
            with patch.object(TCBCMS, "post", return_value=bank_settlement):
                cms_run = api.start_reconciliation(config.name, str(first), str(first))
                payment_jobs.process("AV Payment Reconciliation Run", cms_run)

            if not frappe.db.exists("Party Type", "Customer"):
                api.new_document("Party Type", party_type="Customer", account_type="Receivable")
            party = api.new_document(
                "Customer", customer_name=f"Songoro CMS Payer {feed.name}", customer_type="Individual"
            )
            receipt = api.new_document(
                "Payment Entry",
                payment_type="Receive",
                company=feed.company,
                posting_date=first,
                party_type="Customer",
                party=party.name,
                paid_from=frappe.db.get_value("Company", feed.company, "default_receivable_account"),
                paid_to=frappe.db.get_value("Bank Account", feed.bank_account, "account"),
                mode_of_payment=config.mode_of_payment,
                paid_amount=100,
                received_amount=100,
                source_exchange_rate=1,
                target_exchange_rate=1,
                reference_no=collection["reference"],
                reference_date=first,
            )
            receipt.submit()
            assert api.link_payment_entry(collection["name"], receipt.name) == receipt.name
    finally:
        frappe.db.set_single_value(app_settings, "enabled", app_enabled)

    evidence = statement(str(first), str(yesterday))
    initial = evidence["transactions"][0]
    evidence["transactions"].append(
        {
            **initial,
            "transactionRef": collection["reference"],
            "drCrInd": "CR",
            "amount": 100,
            "runningBalance": 4_890_100,
        }
    )
    evidence["closingBalance"] = 4_890_100
    posting_before = frappe.db.count("GL Entry", {"company": feed.company})
    run = preview(feed, first, yesterday, evidence)
    assert run.status == "Validated"
    assert importer.import_run(feed, run.name, "Administrator").imported_rows == 1
    frappe.db.commit()
    reconcile_open(feed.name)
    bank_name = frappe.db.get_value(
        SOURCE, {"feed": feed.name, "reference": collection["reference"]}, "bank_transaction"
    )
    bank_row = frappe.get_doc(BANK_TRANSACTION, bank_name)
    assert bank_row.status == "Reconciled" and bank_row.payment_entries[0].payment_entry == receipt.name
    assert frappe.db.count("Payment Entry", {"company": feed.company}) == 1
    assert frappe.db.count("GL Entry", {"company": feed.company}) == posting_before
