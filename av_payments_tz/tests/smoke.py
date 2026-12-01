"""Bench tests for a disposable ERPNext site with allow_tests enabled."""

from secrets import randbelow
from unittest.mock import patch

import frappe
from frappe.desk.doctype.number_card.number_card import get_result
from frappe.utils import getdate, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from av_payments_tz.core import analytics, api, jobs
from av_payments_tz.core.access import ADMIN, AUDITOR, OPERATOR
from av_payments_tz.core.configuration import CONFIG, EVENT, ITEM, RUN, SETTINGS, TRANSACTION
from av_payments_tz.core.contracts import CANCEL, CREATE, RECONCILE, ProviderError
from av_payments_tz.core.webhook import notification
from av_payments_tz.providers.tcb_cms.adapter import TCBCMS


def verify_install():
    records = {
        "AV Payment Provider": ["tcb_cms"],
        "Role": [ADMIN, OPERATOR, AUDITOR],
        "DocType": [SETTINGS, CONFIG, TRANSACTION, RUN, ITEM, EVENT],
        "Dock": ["av_payments_tz"],
        "Sidebar": ["AV Payments"],
        "Workspace": ["AV Payments"],
        "Dashboard": ["AV Payment Operations"],
        "Number Card": [
            "AV Collections Pending",
            "AV Collections Failed or In Review",
            "AV Collections Unreconciled",
        ],
        "Dashboard Chart": ["AV Collections by Status", "AV Collected TZS by Provider"],
        "Dashboard Chart Source": ["AV Collections by Status Source", "AV Collected TZS by Provider Source"],
    }
    for doctype, names in records.items():
        for name in names:
            assert frappe.db.exists(doctype, name), f"Missing {doctype}: {name}"
    workspace = frappe.get_doc("Workspace", "AV Payments")
    dashboard = frappe.get_doc("Dashboard", "AV Payment Operations")
    assert {row.chart_name for row in workspace.charts} == {row.chart for row in dashboard.charts}
    assert {row.number_card_name for row in workspace.number_cards} == {row.card for row in dashboard.cards}
    for name in records["Dashboard Chart Source"]:
        assert name in frappe.get_doc("Dashboard Chart Source", name).read_config()
    assert not frappe.get_single(SETTINGS).enabled, "New sites must start disabled"


def make_configuration():
    code = "A" + frappe.generate_hash(length=4).upper()
    profile_id = str(100000 + randbelow(900000))
    company = api.new_document(
        "Company",
        company_name=f"AV Payments Test {code}",
        abbr=code,
        default_currency="TZS",
        country="United States",
        create_chart_of_accounts_based_on="Standard Template",
        chart_of_accounts="Standard",
    )
    ledger = frappe.db.get_value(
        "Account",
        {
            "company": company.name,
            "is_group": 0,
            "account_type": "Bank",
            "account_currency": "TZS",
        },
    )
    if not ledger:
        parent = frappe.db.get_value(
            "Account", {"company": company.name, "root_type": "Asset", "is_group": 1}
        )
        ledger = api.new_document(
            "Account",
            company=company.name,
            account_name=f"AV Test Bank {code}",
            parent_account=parent,
            account_type="Bank",
            account_currency="TZS",
            is_group=0,
        ).name
    bank = frappe.db.exists("Bank", "AV Payments Test Bank")
    if not bank:
        bank = api.new_document("Bank", bank_name="AV Payments Test Bank").name
    bank_account = api.new_document(
        "Bank Account",
        bank=bank,
        account_name=f"AV Test {code}",
        company=company.name,
        account=ledger,
        is_company_account=1,
    )
    mode = api.new_document(
        "Mode of Payment",
        mode_of_payment=f"AV Test {code}",
        enabled=1,
        type="Bank",
        accounts=[{"company": company.name, "default_account": ledger}],
    )
    return api.new_document(
        CONFIG,
        company=company.name,
        provider="tcb_cms",
        currency="TZS",
        environment="Sandbox",
        enabled=1,
        bank_account=bank_account.name,
        mode_of_payment=mode.name,
        routing_priority=100,
        enabled_operations="\n".join((CREATE, CANCEL, RECONCILE)),
        receive_notifications=1,
        callback_token="A" * 43,
        tcb_cms_settings=[
            {
                "api_host": "tcb.example",
                "partner_code": "MOCK",
                "profile_id": profile_id,
                "reconciliation_code": "MOCK",
                "reference_prefix": "999AV",
                "expiry_parameter": "expireDate",
                "reference_url": "https://tcb.example/ref/mock",
                "cancellation_url": "https://tcb.example/cancel/mock",
                "reconciliation_url": "https://tcb.example/recon/mock",
            }
        ],
    )


def send_notification(cfg, reference, token):
    previous = getattr(frappe.local, "request", None)
    builder = EnvironBuilder(
        method="POST",
        headers={"X-AV-Payments-Token": token},
        json={
            "status": 0,
            "param": {
                "transaction_id": "MOCK-N1",
                "reference": reference,
                "account_no": cfg.tcb_cms_settings[0].profile_id,
                "amount": "100.00",
                "currency": "TZS",
                "transaction_date": "2026-12-01T15:30:00+03:00",
            },
        },
    )
    try:
        frappe.local.request = Request(builder.get_environ())
        return notification(cfg.name)
    finally:
        frappe.local.request = previous
        builder.close()


def request(cfg, identity):
    return api.request_collection(
        cfg.company,
        identity,
        "100.00",
        "Example Payer",
        "255700000000",
        "Test collection",
        payment_option="Partial",
    )


def verify_flow():
    assert frappe.conf.allow_tests, "Run this test on a disposable site with allow_tests"
    if not frappe.db.exists("Warehouse Type", "Transit"):
        api.new_document("Warehouse Type", name="Transit")
    with patch.dict(frappe.conf, {"tcb_cms_sandbox_hosts": ["tcb.example"]}):
        first = make_configuration()
        second = make_configuration()
        settings = frappe.get_single(SETTINGS)
        settings.enabled = 0
        settings.save()
        try:
            request(first, "disabled-payment-request")
        except frappe.ValidationError:
            pass
        else:
            raise AssertionError("Disabled app accepted a collection")
        settings = frappe.get_single(SETTINGS)
        settings.enabled = 1
        settings.save()
        user = api.new_document(
            "User",
            email=f"payments-operator-{first.name}@example.com",
            first_name="Payments Operator",
            send_welcome_email=0,
            user_type="System User",
            roles=[{"role": OPERATOR}],
        )
        api.new_document(
            "User Permission",
            user=user.name,
            allow="Company",
            for_value=first.company,
            apply_to_all_doctypes=1,
        )
        api.new_document(
            "User Permission",
            user=user.name,
            allow="Company",
            for_value=second.company,
            apply_to_all_doctypes=0,
            applicable_for="Sales Invoice",
        )
        hidden = request(second, "hidden-payment-request")
        frappe.set_user(user.name)
        try:
            collection = request(first, "public-payment-request")
            assert collection == request(first, "public-payment-request")
            assert frappe.get_list(TRANSACTION, pluck="name") == [collection["name"]]
            assert not frappe.get_doc(TRANSACTION, hidden["name"]).has_permission("read")
            assert analytics.collections_by_status()["datasets"][0]["values"] == [1]
            card = frappe.get_doc("Number Card", "AV Collections Pending")
            card.check_permission("read")
            assert get_result(card.as_dict(), card.filters_json) == 1
        finally:
            frappe.set_user("Administrator")
        name, reference = collection["name"], collection["reference"]
        with patch.object(TCBCMS, "post", return_value=[{"Status": 0}]):
            jobs.process(TRANSACTION, name)
        assert frappe.db.get_value(TRANSACTION, name, "status") == "Pending"
        assert send_notification(first, reference, "invalid").status_code == 401
        assert send_notification(first, reference, "A" * 43).get_json()["Status"] == 0
        assert send_notification(first, reference, "A" * 43).get_json()["Status"] == 0
        assert frappe.db.count(EVENT, {"transaction": name}) == 1
        assert frappe.db.get_value(TRANSACTION, name, "status") == "Pending"

        today = getdate().isoformat()
        rows = [
            {
                "ptid": f"MOCK-P{index}",
                "acct_no": first.tcb_cms_settings[0].profile_id,
                "reference": reference,
                "amount": amount,
                "trans_date": today + " 15:00:00.000",
            }
            for index, amount in enumerate(("40.00", "60.00"))
        ]
        with patch.object(TCBCMS, "post", return_value=rows):
            for _ in range(2):
                run = api.start_reconciliation(first.name, today, today)
                jobs.process(RUN, run)
                assert frappe.db.get_value(RUN, run, "status") == "Completed"
        doc = frappe.get_doc(TRANSACTION, name)
        assert doc.status == "Succeeded" and doc.settled_amount == 100
        assert frappe.db.count(ITEM, {"transaction": name}) == 2
        assert not doc.payment_entry
        frappe.set_user(user.name)
        try:
            assert analytics.collected_tzs_by_provider()["datasets"][0]["values"] == [100.0]
        finally:
            frappe.set_user("Administrator")

        cancel = request(first, "cancel-payment-request")
        with patch.object(TCBCMS, "post", return_value={"status": 0}):
            jobs.process(TRANSACTION, cancel["name"])
            assert api.cancel_reference(cancel["name"]) == "Queued"
            jobs.process(TRANSACTION, cancel["name"])
        assert frappe.db.get_value(TRANSACTION, cancel["name"], "status") == "Cancelled"

        uncertain = request(first, "uncertain-payment-request")["name"]
        with patch.object(TCBCMS, "post", side_effect=ProviderError("connect_timeout", retryable=True)):
            jobs.process(TRANSACTION, uncertain)
        doc = frappe.get_doc(TRANSACTION, uncertain)
        assert doc.status == "Queued" and doc.retry_count == 1 and doc.next_attempt > now_datetime()
        doc.db_set("next_attempt", now_datetime())
        with patch.object(TCBCMS, "post", side_effect=ProviderError("transport_error", uncertain=True)):
            jobs.process(TRANSACTION, uncertain)
        assert frappe.db.get_value(TRANSACTION, uncertain, "status") == "Review"

        settings.reload()
        settings.enabled = 0
        settings.save()
        assert send_notification(first, reference, "A" * 43).status_code == 503
