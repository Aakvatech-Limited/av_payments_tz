"""Disposable ERPNext v16 acceptance checks using synthetic NMB transport."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import timedelta
from io import StringIO
from threading import Event
from unittest import TestCase
from unittest.mock import patch

import frappe
import paramiko
from frappe.desk.doctype.number_card.number_card import get_result
from frappe.utils import getdate, now_datetime

from av_payments_tz.core import api
from av_payments_tz.core.access import AUDITOR, OPERATOR
from av_payments_tz.core.lifecycle import key
from av_payments_tz.providers.nmb_statement import analytics, jobs
from av_payments_tz.providers.nmb_statement.importer import process_file
from av_payments_tz.providers.nmb_statement.settings import CONFIG, FILE, RECEIPT
from av_payments_tz.tests.smoke import make_configuration
from av_payments_tz.tests.test_unit_nmb import sample


def make_feed(base, currency, stable):
    bank_account = frappe.get_doc("Bank Account", base.bank_account)
    if currency != "TZS":
        parent = frappe.db.get_value(
            "Account", {"company": base.company, "root_type": "Asset", "is_group": 1}
        )
        account = api.new_document(
            "Account",
            company=base.company,
            account_name=f"NMB {currency} fixture",
            parent_account=parent,
            account_type="Bank",
            account_currency=currency,
            is_group=0,
        )
        bank_account = api.new_document(
            "Bank Account",
            bank=bank_account.bank,
            account_name=f"NMB {currency} {base.company}",
            company=base.company,
            account=account.name,
            is_company_account=1,
        )
    public = paramiko.RSAKey.generate(2048)
    private = StringIO()
    public.write_private_key(private)
    doc = api.new_document(
        CONFIG,
        feed_title=f"NMB {currency} {base.company}",
        company=base.company,
        bank_account=bank_account.name,
        currency=currency,
        import_from=getdate() - timedelta(days=3),
        host="bank.example.test",
        port=22,
        username="test",
        host_public_key=f"{public.get_name()} {public.get_base64()}",
        private_key_base64=base64.b64encode(private.getvalue().encode()).decode(),
        statement_account="BANK-TEST-ACCOUNT",
        remote_directory="/in",
        file_pattern="*.sta",
        use_stable_bank_reference=stable,
        delivery_days=str(getdate().isoweekday()),
        delivery_time="00:01:00",
    )
    assert not doc.enabled and not doc.schedule_enabled
    doc.enabled = 1
    doc.schedule_enabled = 1
    return doc.save()


def count_bank_rows(feed):
    return frappe.db.count("Bank Transaction", {"bank_account": feed.bank_account})


def assert_same_file_serializes(feed, data):
    """Keep the first transaction uncommitted while a second connection attempts the same file."""
    site = frappe.local.site
    sites_path = frappe.local.sites_path
    entered = Event()

    def concurrent_import():
        frappe.init(site=site, sites_path=sites_path)
        frappe.connect()
        try:
            snapshot = frappe.get_doc(CONFIG, feed.name)
            entered.set()
            result = process_file(snapshot, data, key("renamed"))
            frappe.db.commit()
            return result
        finally:
            frappe.destroy()

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert process_file(feed, data, key("first")) == "Processed"
        future = pool.submit(concurrent_import)
        try:
            assert entered.wait(8)
            assert not future.done()
        finally:
            frappe.db.commit()
        assert future.result(timeout=12) == "Processed"


def verify_statement_flow():
    assert frappe.conf.allow_tests, "Run only on a disposable site with allow_tests"
    with patch.dict(frappe.conf, {"tcb_cms_sandbox_hosts": ["tcb.example"]}):
        tzs = make_feed(make_configuration(), "TZS", False)
        usd = make_feed(make_configuration(), "USD", True)
    today = getdate()
    code = today.strftime("%y%m%d")
    sync_time = now_datetime().replace(hour=12, minute=0, second=0)
    tzs_data = sample(date_code=code)
    usd_data = sample(date_code=code, currency="USD")
    frappe.db.commit()

    balance_queries = [("GL Entry", {"company": tzs.company}), ("Payment Entry", {"company": tzs.company})]
    counts_before = [frappe.db.count(doctype, filters) for doctype, filters in balance_queries]
    assert_same_file_serializes(tzs, tzs_data)
    assert count_bank_rows(tzs) == 2
    assert process_file(tzs, tzs_data.replace(b"TEST-ONLY", b"NEW-REF"), key("resend")) == "Processed"
    assert count_bank_rows(tzs) == 2
    assert process_file(tzs, sample(date_code=code, currency="USD"), key("wrong-currency")) == "Rejected"
    assert process_file(tzs, sample(date_code=code, number="18"), key("ambiguous")) == "Rejected"
    assert count_bank_rows(tzs) == 2
    assert [frappe.db.count(doctype, filters) for doctype, filters in balance_queries] == counts_before

    with (
        patch.object(jobs, "connect", return_value=nullcontext(object())),
        patch.object(jobs, "list_files", return_value=[frappe._dict(filename="bank.sta")]),
        patch.object(jobs, "read_file", return_value=usd_data),
    ):
        jobs.perform_run(usd, sync_time, scheduled=True)
    assert frappe.db.get_value(CONFIG, usd.name, "last_status") == "Imported"
    assert count_bank_rows(usd) == 2
    additional = sample(
        date_code=code,
        currency="USD",
        number="18",
        closing="8,50",
        entries=(
            f":61:{code}C10,00NTRFCREDIT//NMB001",
            ":86:Synthetic receipt",
            f":61:{code}RC2,50NTRFREVERSAL//NMB002",
            ":86:Synthetic reversal",
            f":61:{code}C1,00NTRFNEW//NMB003",
        ),
    )
    assert process_file(usd, additional, key("overlap")) == "Processed"
    assert count_bank_rows(usd) == 3
    changed = usd_data.replace(b"Synthetic receipt", b"Changed narrative")
    assert process_file(usd, changed, key("correction")) == "Rejected"
    assert count_bank_rows(usd) == 3
    assert frappe.db.count(RECEIPT, {"feed": usd.name}) == 2

    verify_native_matching(tzs, today)
    verify_roles(tzs, usd)


def verify_native_matching(feed, today):
    bank_ledger = frappe.db.get_value("Bank Account", feed.bank_account, "account")
    offset = frappe.db.get_value(
        "Account",
        {"company": feed.company, "root_type": "Asset", "account_type": "Cash", "is_group": 0},
    )
    if not offset:
        parent = frappe.db.get_value(
            "Account", {"company": feed.company, "root_type": "Asset", "is_group": 1}
        )
        offset = api.new_document(
            "Account",
            company=feed.company,
            account_name="NMB Test Cash",
            parent_account=parent,
            account_type="Cash",
            is_group=0,
        ).name
    voucher = api.new_document(
        "Journal Entry",
        company=feed.company,
        posting_date=today,
        voucher_type="Journal Entry",
        accounts=[
            {"account": bank_ledger, "debit_in_account_currency": 10},
            {"account": offset, "credit_in_account_currency": 10},
        ],
    )
    voucher.submit()
    name = frappe.db.get_value("Bank Transaction", {"bank_account": feed.bank_account, "deposit": 10})
    doc = frappe.get_doc("Bank Transaction", name)
    assert doc.docstatus == 1 and doc.status == "Unreconciled"
    doc.add_payment_entries([{"payment_doctype": "Journal Entry", "payment_name": voucher.name}])
    doc.save()
    assert doc.status == "Reconciled" and doc.unallocated_amount == 0


def verify_roles(allowed, forbidden):
    frappe.db.set_value(CONFIG, allowed.name, "last_status", "Needs Review", update_modified=False)
    for role in (OPERATOR, AUDITOR):
        user = api.new_document(
            "User",
            email=f"nmb-{role.split()[-1].lower()}-{key(allowed.name)[:12]}@example.test",
            first_name="NMB Smoke",
            send_welcome_email=0,
            user_type="System User",
            roles=[{"role": role}, {"role": "Accounts User"}],
        )
        api.new_document(
            "User Permission",
            user=user.name,
            allow="Company",
            for_value=allowed.company,
            apply_to_all_doctypes=1,
        )
        frappe.set_user(user.name)
        try:
            assert frappe.get_list(CONFIG, pluck="name") == [allowed.name]
            assert set(frappe.get_list(FILE, pluck="company")) == {allowed.company}
            assert not frappe.get_doc(CONFIG, forbidden.name).has_permission("read")
            with TestCase().assertRaises(frappe.PermissionError):
                jobs.request_import(forbidden.name)
            with patch.object(jobs, "queue") as queue:
                if role == OPERATOR:
                    jobs.request_import(allowed.name)
                    queue.assert_called_once_with(allowed.name, scheduled=False)
                else:
                    with TestCase().assertRaises(frappe.PermissionError):
                        jobs.request_import(allowed.name)
                    queue.assert_not_called()
            card = frappe.get_doc("Number Card", "AV NMB Feeds Requiring Attention")
            assert get_result(card.as_dict(), card.filters_json) == 1
            result = analytics.files_by_status()
            assert result["labels"] == ["Processed", "Rejected"]
            assert result["datasets"][0]["values"] == [2, 2]
        finally:
            frappe.set_user("Administrator")
