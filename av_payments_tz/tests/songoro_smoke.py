"""Exercise Songoro imports and native reconciliation on a disposable ERPNext site."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from av_payments_tz.core import api
from av_payments_tz.core.access import AUDITOR, OPERATOR
from av_payments_tz.providers.tcb_songoro import analytics, importer, jobs
from av_payments_tz.providers.tcb_songoro.adapter import normalize
from av_payments_tz.providers.tcb_songoro.reconciliation import reconcile_open
from av_payments_tz.providers.tcb_songoro.settings import BANK_TRANSACTION, FEED, RUN, SOURCE, local_now
from av_payments_tz.tests.smoke import make_configuration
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
    yesterday = local_now().date() - timedelta(days=1)
    first = yesterday - timedelta(days=2)
    feed, other = make_feed(first), make_feed(first)
    counts = [
        (doctype, frappe.db.count(doctype, {"company": feed.company}))
        for doctype in ("Payment Entry", "Journal Entry", "GL Entry")
    ]
    first_run, second_run = preview(feed, first, yesterday), preview(feed, first, yesterday)
    assert first_run.status == second_run.status == "Validated"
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

    verify_scheduling(feed, other, yesterday)
    verify_matching(feed, first)
    verify_roles(feed, other)
    for doctype, name in [
        ("Report", analytics.REPORT),
        ("Number Card", "AV Songoro Delayed Feeds"),
        ("Dashboard Chart", "AV Songoro Runs by Status"),
        ("Dashboard Chart Source", "AV Songoro Runs by Status Source"),
    ]:
        assert frappe.db.exists(doctype, name), f"Missing {doctype}: {name}"
    dashboard = frappe.get_doc("Dashboard", "AV Payment Operations")
    assert "AV Songoro Runs by Status" in {row.chart for row in dashboard.charts}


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


def verify_matching(feed, first):
    account = frappe.db.get_value("Bank Account", feed.bank_account, "account")
    cash = frappe.db.get_value(
        "Account",
        {"company": feed.company, "account_type": "Cash", "is_group": 0},
    )
    assert cash
    line = frappe.db.get_value(SOURCE, {"feed": feed.name}, "name")
    reconcile_open(feed.name)
    assert frappe.db.get_value(SOURCE, line, "reconciliation_result") == "No exact voucher"
    voucher = api.new_document(
        "Journal Entry",
        company=feed.company,
        posting_date=first,
        voucher_type="Journal Entry",
        cheque_no="LINE-1",
        cheque_date=first,
        accounts=[
            {"account": account, "credit_in_account_currency": 110_000},
            {"account": cash, "debit_in_account_currency": 110_000},
        ],
    )
    voucher.submit()
    frappe.db.commit()
    reconcile_open(feed.name)
    evidence = frappe.get_doc(SOURCE, line)
    assert evidence.reconciliation_result == "Matched", evidence.reconciliation_result
    assert evidence.voucher == voucher.name and evidence.matched_amount == 110_000
    reconcile_open(feed.name)
    transaction = frappe.get_doc(BANK_TRANSACTION, evidence.bank_transaction)
    assert len(transaction.payment_entries) == 1 and transaction.status == "Reconciled"
    assert frappe.db.get_value("Journal Entry", voucher.name, "clearance_date") == first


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
            with TestCase().assertRaises(frappe.PermissionError):
                jobs.request_preview(other.name, "2026-02-01", "2026-02-01")
            if role == AUDITOR:
                with TestCase().assertRaises(frappe.PermissionError):
                    jobs.request_preview(feed.name, "2026-02-01", "2026-02-01")
        finally:
            frappe.set_user("Administrator")
