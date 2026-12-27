"""Bench tests for a disposable ERPNext site with allow_tests enabled."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from secrets import randbelow
from threading import Event
from unittest import TestCase
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
from frappe.desk.doctype.number_card.number_card import get_result
from frappe.handler import execute_cmd
from frappe.utils import getdate, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from av_payments_tz.core import analytics, api, checkout_handoff, disbursement, jobs, payment_request
from av_payments_tz.core.access import ADMIN, AUDITOR, OPERATOR
from av_payments_tz.core.configuration import ATTEMPT, CONFIG, EVENT, ITEM, RULE, RUN, SETTINGS, TRANSACTION
from av_payments_tz.core.contracts import (
    CANCEL,
    CHECKOUT,
    CREATE,
    RECONCILE,
    RECONCILIATION_PREVIEW,
    TANQR,
    ProviderError,
    money,
)
from av_payments_tz.core.lifecycle import key
from av_payments_tz.core.registry import ADAPTERS
from av_payments_tz.core.tanqr import desk as tanqr_desk
from av_payments_tz.core.tanqr.codec import encode as encode_tanqr
from av_payments_tz.core.tanqr.codec import parse
from av_payments_tz.core.tanqr.profile import configured_merchant
from av_payments_tz.core.webhook import notification
from av_payments_tz.providers.selcom.adapter import Selcom, encode
from av_payments_tz.providers.tcb_cms.adapter import TCBCMS


class TANQRFixture(TCBCMS):
    """Acquiring fixture used only on disposable sites; production adapters stay disabled."""

    capabilities = TCBCMS.capabilities | {TANQR}

    def tanqr_instructions(self, transaction):
        merchant = configured_merchant(self.configuration)
        payload = encode_tanqr(
            merchant,
            money(transaction.amount),
            dynamic=True,
            reference=transaction.reference,
            store_label="FIXTURE-STORE",
        )
        return merchant, transaction.reference, payload


def verify_install(*, upgraded=False):
    records = {
        "AV Payment Provider": ["tcb_cms", "selcom", "azampay"],
        "Role": [ADMIN, OPERATOR, AUDITOR],
        "Dock": ["av_payments_tz"],
        "DocType": [
            SETTINGS,
            CONFIG,
            TRANSACTION,
            RUN,
            ITEM,
            EVENT,
            disbursement.DISBURSEMENT,
            "AV NMB Statement Feed",
            "AV NMB Statement File",
            "AV NMB Statement Receipt",
            "AV NMB Statement Line",
        ],
        "Sidebar": ["AV Payments"],
        "Workspace": ["AV Payments"],
        "Dashboard": ["AV Payment Operations"],
        "Number Card": [
            "AV Collections Pending",
            "AV Collections Failed or In Review",
            "AV Collections Unreconciled",
            "AV Supplier Disbursements Pending Approval",
            "AV NMB Feeds Requiring Attention",
            "AV TANQR Pending",
            "AV Songoro Delayed Feeds",
        ],
        "Dashboard Chart": [
            "AV Collections by Status",
            "AV Collected TZS by Provider",
            "AV NMB Files by Status",
            "AV TANQR by Status",
            "AV Songoro Runs by Status",
        ],
        "Dashboard Chart Source": [
            "AV Collections by Status Source",
            "AV Collected TZS by Provider Source",
            "AV NMB Files by Status Source",
            "AV TANQR by Status Source",
            "AV Songoro Runs by Status Source",
        ],
    }
    for doctype, names in records.items():
        for name in names:
            assert frappe.db.exists(doctype, name), f"Missing {doctype}: {name}"
    workspace = frappe.get_doc("Workspace", "AV Payments")
    dashboard = frappe.get_doc("Dashboard", "AV Payment Operations")
    assert {row.chart_name for row in workspace.charts} == {row.chart for row in dashboard.charts}
    assert {row.number_card_name for row in workspace.number_cards} == {row.card for row in dashboard.cards}
    blocks = json.loads(workspace.content)
    assert {block["data"]["chart_name"] for block in blocks if block["type"] == "chart"} == {
        row.chart_name for row in workspace.charts
    }
    assert {block["data"]["number_card_name"] for block in blocks if block["type"] == "number_card"} == {
        row.number_card_name for row in workspace.number_cards
    }
    for name in records["Dashboard Chart Source"]:
        assert name in frappe.get_doc("Dashboard Chart Source", name).read_config()
    grid = frappe.get_meta("AV TCB CMS Settings")
    visible = {field.fieldname for field in grid.fields if field.in_list_view}
    assert {"api_host", "profile_id", "reference_prefix", "connect_timeout", "read_timeout"} <= visible
    assert all(field.fieldtype != "Password" for field in grid.fields if field.in_list_view)
    assert not frappe.get_single(SETTINGS).enabled, "New sites must start disabled"
    assert not frappe.get_single(SETTINGS).enable_native_payment_requests
    assert not frappe.get_single(SETTINGS).enable_hosted_checkout
    assert not frappe.get_single(SETTINGS).enable_checkout_handoff
    selcom_enabled = frappe.db.get_value("AV Payment Provider", "selcom", "enabled")
    assert bool(selcom_enabled) == upgraded, "Upgrades preserve the Selcom setting from the legacy fixture"
    assert not frappe.db.get_value("AV Payment Provider", "azampay", "enabled")
    assert frappe.get_meta(TRANSACTION).get_field("payment_request").options == "Payment Request"
    assert frappe.get_meta(TRANSACTION).get_field("checkout_handoff_digest").unique


def verify_upgrade():
    assert frappe.conf.allow_tests, "Run this test on a disposable site with allow_tests"
    verify_install(upgraded=True)
    verify_legacy_evidence()
    legacy_checkout = frappe.get_doc(TRANSACTION, {"operation": CHECKOUT, "status": "Pending"})
    assert legacy_checkout.payment_request and legacy_checkout.checkout_expires_at
    assert not legacy_checkout.checkout_handoff_digest, "Revoked checkout links must remain revoked"


def verify_legacy_evidence():
    assert frappe.conf.allow_tests, "Run this test on a disposable site with allow_tests"
    companies = frappe.get_all(
        "Company", filters={"company_name": ["like", "AV Payments Test %"]}, pluck="name"
    )
    names = [key(company, CREATE, "public-payment-request") for company in companies]
    collections = frappe.get_all(TRANSACTION, filters={"name": ["in", names]}, pluck="name")
    assert len(collections) == 1, "Expected one collection posted and reversed on the base revision"
    doc = frappe.get_doc(TRANSACTION, collections[0])
    assert doc.status == "Succeeded" and doc.settled_amount == 100 and not doc.payment_entry
    assert frappe.db.count(ITEM, {"transaction": doc.name}) == 2
    assert frappe.db.count(EVENT, {"transaction": doc.name}) == 1
    assert frappe.db.count(ATTEMPT, {"transaction": doc.name, "operation": "Accounting Reversal"}) == 1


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


def send_notification(cfg, reference, token, *, duplicate_status=False, **overrides):
    previous = getattr(frappe.local, "request", None)
    payload = {
        "status": 0,
        "param": {
            "transaction_id": "MOCK-N1",
            "reference": reference,
            "account_no": cfg.tcb_cms_settings[0].profile_id,
            "amount": "100.00",
            "currency": "TZS",
            "transaction_date": "2026-12-01T15:30:00+03:00",
            **overrides,
        },
    }
    body = json.dumps(payload)
    if duplicate_status:
        body = '{"status":1,' + body[1:]
    builder = EnvironBuilder(
        method="POST",
        headers={"X-AV-Payments-Token": token},
        content_type="application/json",
        data=body,
    )
    try:
        frappe.local.request = Request(builder.get_environ())
        return notification(cfg.name)
    finally:
        frappe.local.request = previous
        builder.close()


def request(cfg, identity, payment_option="Partial"):
    return api.request_collection(
        cfg.company,
        identity,
        "100.00",
        "Example Payer",
        "255700000000",
        "Test collection",
        payment_option=payment_option,
    )


def ensure_fiscal_year(posting_date):
    if not frappe.db.exists(
        "Fiscal Year",
        {
            "year_start_date": ["<=", posting_date],
            "year_end_date": [">=", posting_date],
            "disabled": 0,
        },
    ):
        api.new_document(
            "Fiscal Year",
            year=str(posting_date.year),
            year_start_date=date(posting_date.year, 1, 1),
            year_end_date=date(posting_date.year, 12, 31),
        )


def verify_receipt(cfg, collection):
    posting_date = getdate()
    ensure_fiscal_year(posting_date)
    if not frappe.db.exists("Party Type", "Customer"):
        api.new_document("Party Type", party_type="Customer", account_type="Receivable")
    party = api.new_document("Customer", customer_name=f"AV Payer {cfg.name}", customer_type="Individual")
    receivable = frappe.db.get_value("Company", cfg.company, "default_receivable_account")
    bank_ledger = frappe.db.get_value("Bank Account", cfg.bank_account, "account")
    with TestCase().assertRaisesRegex(frappe.ValidationError, "linked Sales Invoice or Sales Order"):
        api.prepare_payment_entry(collection.name)
    receipt = api.new_document(
        "Payment Entry",
        payment_type="Receive",
        company=cfg.company,
        posting_date=posting_date,
        party_type="Customer",
        party=party.name,
        paid_from=receivable,
        paid_to=bank_ledger,
        mode_of_payment=cfg.mode_of_payment,
        paid_amount=100,
        received_amount=100,
        source_exchange_rate=1,
        target_exchange_rate=1,
        reference_no=collection.reference,
        reference_date=posting_date,
    )
    with TestCase().assertRaisesRegex(frappe.ValidationError, "submitted receipt"):
        api.link_payment_entry(collection.name, receipt.name)
    receipt.submit()
    assert frappe.db.exists(
        "GL Entry",
        {"voucher_type": "Payment Entry", "voucher_no": receipt.name, "account": bank_ledger, "debit": 100},
    )
    assert api.link_payment_entry(collection.name, receipt.name) == receipt.name
    assert api.link_payment_entry(collection.name, receipt.name) == receipt.name
    collection.reload()
    assert collection.payment_entry == receipt.name and collection.accounting_status == "Posted"
    receipt.cancel()
    assert frappe.db.exists(
        "GL Entry",
        {"voucher_type": "Payment Entry", "voucher_no": receipt.name, "account": bank_ledger, "credit": 100},
    )
    collection.reload()
    assert not collection.payment_entry and collection.status == "Succeeded"
    assert collection.accounting_status == "Reversed"
    assert frappe.db.count(ATTEMPT, {"transaction": collection.name, "operation": "Accounting Reversal"}) == 1


def verify_reconciliation_actions(cfg, other_cfg, operator, run, today, rows):
    checks = TestCase()
    original_count = frappe.db.count(ITEM, {"configuration": cfg.name})
    wrong_account = dict(rows[0], ptid="OTHER-MERCHANT", acct_no="0")
    with patch.object(TCBCMS, "post", return_value=[*rows, rows[0], wrong_account]):
        preview = api.preview_reconciliation(cfg.name, today, today)
    assert preview["success"] and preview["row_count"] == 2 and preview["total"] == "100.00"
    assert {row["amount"] for row in preview["rows"]} == {"40.00", "60.00"}
    with patch.object(TCBCMS, "post", return_value=[rows[0], dict(rows[0], amount="41.00")]):
        result = api.preview_reconciliation(cfg.name, today, today)
    assert result["error_code"] == "conflicting_bank_row"
    with patch.object(TCBCMS, "post", side_effect=ProviderError("connect_timeout")):
        result = api.preview_reconciliation(cfg.name, today, today)
    assert result["error_code"] == "connect_timeout"
    assert frappe.db.count(ITEM, {"configuration": cfg.name}) == original_count
    assert frappe.db.count(ATTEMPT, {"configuration": cfg.name, "operation": RECONCILIATION_PREVIEW}) == 3
    assert not jobs.circuit_open(cfg.name, 1), "Preview failure must not block queued work"

    frappe.set_user(operator)
    try:
        with checks.assertRaises(frappe.PermissionError):
            api.preview_reconciliation(cfg.name, today, today)
        with checks.assertRaises(frappe.PermissionError):
            api.retry_reconciliation(run)
    finally:
        frappe.set_user("Administrator")

    restricted_admin = api.new_document(
        "User",
        email=f"payments-admin-{cfg.name}@example.com",
        first_name="Payments Administrator",
        send_welcome_email=0,
        user_type="System User",
        roles=[{"role": ADMIN}],
    )
    api.new_document(
        "User Permission",
        user=restricted_admin.name,
        allow="Company",
        for_value=other_cfg.company,
        apply_to_all_doctypes=1,
    )
    frappe.set_user(restricted_admin.name)
    try:
        with checks.assertRaises(frappe.PermissionError):
            api.preview_reconciliation(cfg.name, today, today)
        with checks.assertRaises(frappe.PermissionError):
            api.retry_reconciliation(run)
    finally:
        frappe.set_user("Administrator")

    with patch("frappe.enqueue") as enqueue:
        assert api.retry_reconciliation(run) == "Queued"
        assert api.retry_reconciliation(run) == "Queued"
        first, second = enqueue.call_args_list
        assert first.kwargs["job_id"] == second.kwargs["job_id"]
        assert first.kwargs["deduplicate"] and first.kwargs["enqueue_after_commit"]
    verify_parallel_reconciliation(run, rows)
    assert frappe.db.get_value(RUN, run, "status") == "Completed"
    assert frappe.db.get_value(RUN, run, "attempt_count") == 2
    assert frappe.get_all(
        ATTEMPT, filters={"reconciliation_run": run}, pluck="attempt_no", order_by="attempt_no"
    ) == [1, 2]
    assert frappe.db.count(ITEM, {"configuration": cfg.name}) == original_count
    with checks.assertRaises(frappe.ValidationError):
        api.retry_reconciliation(run)


def verify_parallel_reconciliation(run, rows):
    site, sites_path = frappe.local.site, frappe.local.sites_path
    request_started = Event()
    release_request = Event()
    frappe.db.commit()

    def run_worker():
        frappe.init(site, sites_path=sites_path)
        try:
            frappe.connect()
            frappe.conf.tcb_cms_sandbox_hosts = ["tcb.example"]
            jobs.process(RUN, run)
            frappe.db.commit()
        finally:
            frappe.destroy()

    def respond(*args, **kwargs):
        request_started.set()
        if not release_request.wait(timeout=15):
            raise AssertionError("The competing worker did not finish while the provider request was open")
        return rows

    with patch.object(TCBCMS, "post", side_effect=respond) as post, ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run_worker)
        try:
            assert request_started.wait(timeout=15), "The first worker did not send a provider request"
            pool.submit(run_worker).result(timeout=10)
        finally:
            release_request.set()
        first.result(timeout=10)
        post.assert_called_once()
    frappe.db.commit()


def verify_channel_routing(cfg):
    checks = TestCase()
    cfg.update({"payment_channels": "test_wallet\ntest_bank", "minimum_amount": 50, "maximum_amount": 100})
    cfg.save()
    rule_values = {
        "company": cfg.company,
        "configuration": cfg.name,
        "operation": CREATE,
        "currency": cfg.currency,
    }
    wallet = api.new_document(RULE, payment_channel="test_wallet", **rule_values)
    bank = api.new_document(RULE, payment_channel="test_bank", **rule_values)
    assert wallet.route_key != bank.route_key
    for channel, amount in (("test_wallet", "50.00"), ("test_bank", "100.00")):
        identity = f"channel-request-{channel}"
        result = api.request_collection(
            cfg.company,
            identity,
            amount,
            "Test Payer",
            "255700000000",
            "Test routing",
            payment_channel=channel,
            currency="TZS",
        )
        doc = frappe.get_doc(TRANSACTION, result["name"])
        assert doc.configuration == cfg.name and doc.payment_channel == channel
    for channel, amount, currency in (
        (None, "50.00", "TZS"),
        ("unknown", "50.00", "TZS"),
        ("test_wallet", "49.99", "TZS"),
        ("test_wallet", "100.01", "TZS"),
        ("test_wallet", "50.00", "USD"),
    ):
        with checks.assertRaisesRegex(frappe.ValidationError, "no_route"):
            api.request_collection(
                cfg.company,
                "ineligible-channel-request",
                amount,
                "Test Payer",
                "255700000000",
                "Test routing",
                payment_channel=channel,
                currency=currency,
            )


def verify_native_payment_requests(cfg, operator, hidden_transaction):
    if not frappe.db.exists("Item Group", "All Item Groups"):
        api.new_document("Item Group", item_group_name="All Item Groups", is_group=1)
    if not frappe.db.exists("Item Group", "AV Test Services"):
        api.new_document(
            "Item Group", item_group_name="AV Test Services", parent_item_group="All Item Groups"
        )
    if not frappe.db.exists("UOM", "Nos"):
        api.new_document("UOM", uom_name="Nos")
    price_list = api.new_document(
        "Price List", price_list_name=f"AV Sales {cfg.name}", currency="TZS", enabled=1, selling=1, buying=1
    )
    party = api.new_document("Customer", customer_name=f"Native AV Payer {cfg.name}")
    service = api.new_document(
        "Item",
        item_code=f"AV-SVC-{cfg.name}",
        item_group="AV Test Services",
        stock_uom="Nos",
        is_stock_item=0,
    )
    sources = {}
    for fixture, doctype in (
        ("invoice", "Sales Invoice"),
        ("order", "Sales Order"),
        ("advance", "Sales Order"),
        ("checkout", "Sales Invoice"),
    ):
        source_fields = (
            {"due_date": getdate()} if doctype == "Sales Invoice" else {"delivery_date": getdate()}
        )
        source = api.new_document(
            doctype,
            company=cfg.company,
            customer=party.name,
            currency="TZS",
            conversion_rate=1,
            selling_price_list=price_list.name,
            price_list_currency="TZS",
            plc_conversion_rate=1,
            ignore_pricing_rule=1,
            items=[{"item_code": service.name, "qty": 1, "rate": 100, "delivery_date": getdate()}],
            **source_fields,
        )
        source.submit()
        sources[fixture] = make_payment_request(
            dt=doctype,
            dn=source.name,
            mute_email=True,
            submit_doc=True,
            return_doc=True,
            recipient_id="payer@example.test",
        )
    invoice = sources["invoice"]
    checks = TestCase()
    assert not payment_request.get_action(invoice.name)["can_queue"]
    with checks.assertRaisesRegex(frappe.ValidationError, "Enable Native Payment Requests"):
        payment_request.queue_reference(invoice.name, "255700000000")
    settings = frappe.get_single(SETTINGS)
    settings.enable_native_payment_requests = 1
    settings.save()
    try:
        assert payment_request.get_action(invoice.name)["can_queue"]
        collection = payment_request.queue_reference(invoice.name, "255700000000")
        name = collection["name"]
        assert payment_request.queue_reference(invoice.name, "255700000000")["name"] == name
        assert not payment_request.get_action(invoice.name)["collection"]["reference"]
        doc = frappe.get_doc(TRANSACTION, name)
        assert doc.payment_request == invoice.name and doc.sales_invoice == invoice.reference_name
        assert doc.amount == 100 and doc.currency == "TZS" and not doc.payment_entry
        with patch.object(TCBCMS, "post", return_value={"status": 0}) as post:
            jobs.process(TRANSACTION, name)
        post.assert_called_once()
        instructions = payment_request.get_action(invoice.name)["collection"]
        assert instructions["status"] == "Pending" and instructions["reference"] == doc.reference
        with checks.assertRaisesRegex(frappe.ValidationError, "Resolve the active AV collection"):
            invoice.cancel()
        verify_tanqr(cfg, invoice, doc, hidden_transaction)
        verify_prepared_receipt(cfg, invoice, doc, operator, "MOCK-NATIVE-INVOICE")

        advance_request = sources["advance"]
        advance = payment_request.queue_reference(advance_request.name, "255700000000")
        with patch.object(TCBCMS, "post", return_value={"status": 0}):
            jobs.process(TRANSACTION, advance["name"])
        advance_doc = frappe.get_doc(TRANSACTION, advance["name"])
        assert advance_doc.status == "Pending" and advance_doc.sales_order == advance_request.reference_name
        verify_prepared_receipt(cfg, advance_request, advance_doc, operator, "MOCK-NATIVE-ADVANCE")

        order = sources["order"]
        advance = payment_request.queue_reference(order.name, "255700000000")
        doc = frappe.get_doc(TRANSACTION, advance["name"])
        assert doc.payment_request == order.name and doc.sales_order == order.reference_name
        order.cancel()
        with patch.object(TCBCMS, "post") as post:
            jobs.process(TRANSACTION, doc.name)
        post.assert_not_called()
        doc.reload()
        assert doc.status == "Failed" and doc.last_error == "payment_request_ineligible"
        verify_sandbox_checkout(cfg, sources["checkout"], operator)
        verify_supplier_staging(cfg, operator, service, price_list)
    finally:
        settings.reload()
        settings.enable_native_payment_requests = 0
        settings.enable_hosted_checkout = 0
        settings.save()


def verify_tanqr(cfg, request, transaction, hidden_transaction):
    """Exercise first use, isolation, analytics and safe disablement without a live acquirer."""
    checks = TestCase()
    before_entries = frappe.db.count("Payment Entry")
    before_gl = frappe.db.count("GL Entry")
    operator = api.new_document(
        "User",
        email=f"tanqr-operator-{frappe.generate_hash(length=8)}@example.com",
        first_name="TANQR Operator",
        send_welcome_email=0,
        user_type="System User",
        roles=[{"role": OPERATOR}, {"role": "Accounts User"}],
    )
    api.new_document(
        "User Permission",
        user=operator.name,
        allow="Company",
        for_value=cfg.company,
        apply_to_all_doctypes=1,
    )
    cfg.reload()
    with patch.dict(ADAPTERS, {"tcb_cms": TANQRFixture}):
        cfg.update(
            {
                "tanqr_enabled": 1,
                "tanqr_acquirer_id": "01001",
                "tanqr_merchant_id": "12345678",
                "tanqr_mcc": "5999",
                "tanqr_merchant_name": "AV TEST MERCHANT",
                "tanqr_city": "DSM",
                "tanqr_postal_code": "12345",
            }
        )
        cfg.save()

        verify_tanqr_availability(request, transaction, hidden_transaction, operator.name)
        frappe.set_user(operator.name)
        try:
            with checks.assertRaises(frappe.PermissionError):
                tanqr_desk.show(hidden_transaction)
            with patch.object(
                TANQRFixture,
                "tanqr_instructions",
                return_value=(configured_merchant(cfg), transaction.reference, ""),
            ):
                with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_invalid_payload"):
                    tanqr_desk.show_source("Payment Request", request.name)
            assert not any(
                frappe.db.get_value(TRANSACTION, transaction.name, ["tanqr_payload", "tanqr_generated_at"])
            )
            first = verify_parallel_tanqr(request.name, transaction.name, operator.name)
            second = tanqr_desk.show(transaction.name)
            assert first == second and first["image"].startswith("data:image/png;base64,")
            assert first["amount"] == "100.00" and first["currency"] == "TZS"
            assert tanqr_desk.tanqr_print_image("Payment Request", request.name) == first["image"]
            assert analytics.tanqr_by_status() == {
                "labels": ["Pending"],
                "datasets": [{"name": "QR snapshots (last 30 days)", "values": [1]}],
            }
            card = frappe.get_doc("Number Card", "AV TANQR Pending")
            card.check_permission("read")
            assert get_result(card.as_dict(), card.filters_json) == 1
        finally:
            frappe.set_user("Administrator")

        transaction.reload()
        payload = transaction.tanqr_payload
        generated_at = transaction.tanqr_generated_at
        assert payload and generated_at
        assert parse(parse(payload)["62"])["03"] == "FIXTURE-STORE"
        assert frappe.db.count("Payment Entry") == before_entries
        assert frappe.db.count("GL Entry") == before_gl
        assert transaction.status == "Pending" and not transaction.settled_amount

        transaction.tanqr_payload = payload + "0"
        with checks.assertRaisesRegex(frappe.ValidationError, "original TANQR snapshot"):
            transaction.save()
        transaction.reload()
        assert transaction.tanqr_payload == payload and transaction.tanqr_generated_at == generated_at

        frappe.db.set_value("Payment Request", request.name, "outstanding_amount", 50)
        frappe.set_user(operator.name)
        try:
            with checks.assertRaisesRegex(frappe.ValidationError, "payment_request_amount_changed"):
                tanqr_desk.show(transaction.name)
        finally:
            frappe.set_user("Administrator")
            frappe.db.set_value("Payment Request", request.name, "outstanding_amount", 100)

        frappe.db.set_value(TRANSACTION, transaction.name, "expires_on", getdate() - timedelta(days=1))
        frappe.set_user(operator.name)
        try:
            with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_expired"):
                tanqr_desk.show(transaction.name)
            assert not tanqr_desk.is_available(TRANSACTION, transaction.name)
        finally:
            frappe.set_user("Administrator")
            frappe.db.set_value(TRANSACTION, transaction.name, "expires_on", None)

        frappe.db.set_value(TRANSACTION, transaction.name, "status", "Succeeded")
        frappe.set_user(operator.name)
        try:
            with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_transaction_ineligible"):
                tanqr_desk.show(transaction.name)
        finally:
            frappe.set_user("Administrator")
            frappe.db.set_value(TRANSACTION, transaction.name, "status", "Pending")

        frappe.set_user("Guest")
        try:
            assert not tanqr_desk.tanqr_print_image("Payment Request", request.name)
        finally:
            frappe.set_user("Administrator")

        verify_tanqr_payment_evidence(cfg, request, transaction, operator.name)
        cfg.reload()
        cfg.tanqr_enabled = 0
        cfg.save()

    frappe.set_user(operator.name)
    try:
        with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_disabled"):
            tanqr_desk.show(transaction.name)
        assert not tanqr_desk.is_available(TRANSACTION, transaction.name)
    finally:
        frappe.set_user("Administrator")
    transaction.reload()
    assert transaction.tanqr_payload == payload and transaction.tanqr_generated_at == generated_at


def verify_tanqr_availability(request, transaction, hidden_transaction, operator):
    frappe.set_user(operator)
    try:
        with patch.object(TANQRFixture, "tanqr_instructions") as acquire:
            assert tanqr_desk.is_available("Payment Request", request.name)
            assert tanqr_desk.is_available("Sales Invoice", request.reference_name)
            assert tanqr_desk.is_available(TRANSACTION, transaction.name)
            assert not tanqr_desk.is_available(TRANSACTION, hidden_transaction)
            assert not tanqr_desk.is_available(TRANSACTION, "missing-tanqr-transaction")
            assert not tanqr_desk.is_available("Sales Order", request.reference_name)
            acquire.assert_not_called()
        transaction.reload()
        assert not transaction.tanqr_payload and not transaction.tanqr_generated_at
    finally:
        frappe.set_user("Administrator")


def verify_tanqr_payment_evidence(cfg, request, transaction, operator):
    """Recorded callback evidence stops presentation while the reference remains pending."""
    before = {
        doctype: frappe.db.count(doctype, {"company": transaction.company})
        for doctype in ("Payment Entry", "GL Entry")
    }
    for _ in range(2):
        response = send_notification(cfg, transaction.reference, "A" * 43, transaction_id="MOCK-TANQR")
        assert response.status_code == 200 and response.get_json()["Status"] == 0
    assert frappe.db.count(EVENT, {"transaction": transaction.name}) == 1
    transaction.reload()
    assert (
        transaction.status == "Pending" and not transaction.settled_amount and not transaction.payment_entry
    )
    snapshot = (transaction.tanqr_payload, transaction.tanqr_generated_at)

    frappe.set_user(operator)
    checks = TestCase()
    try:
        with patch.object(TANQRFixture, "tanqr_instructions") as acquire:
            assert not tanqr_desk.is_available(TRANSACTION, transaction.name)
            with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_payment_evidence_pending"):
                tanqr_desk.show(transaction.name)
            for doctype, name in (
                ("Payment Request", request.name),
                ("Sales Invoice", request.reference_name),
            ):
                assert not tanqr_desk.is_available(doctype, name)
                with checks.assertRaisesRegex(frappe.ValidationError, "tanqr_payment_evidence_pending"):
                    tanqr_desk.show_source(doctype, name)
                assert not tanqr_desk.tanqr_print_image(doctype, name)
            acquire.assert_not_called()
    finally:
        frappe.set_user("Administrator")
    transaction.reload()
    assert (transaction.tanqr_payload, transaction.tanqr_generated_at) == snapshot
    assert all(
        frappe.db.count(doctype, {"company": transaction.company}) == count
        for doctype, count in before.items()
    )


def verify_parallel_tanqr(request_name, transaction_name, operator):
    """The Payment Request and AV transaction actions share one generation under contention."""
    site, sites_path = frappe.local.site, frappe.local.sites_path
    entered = Event()
    frappe.db.commit()

    def show_transaction():
        frappe.init(site=site, sites_path=sites_path)
        try:
            frappe.connect()
            frappe.conf.tcb_cms_sandbox_hosts = ["tcb.example"]
            frappe.set_user(operator)
            entered.set()
            result = tanqr_desk.show(transaction_name)
            frappe.db.commit()
            return result
        finally:
            frappe.destroy()

    with (
        patch.object(
            TANQRFixture,
            "tanqr_instructions",
            autospec=True,
            side_effect=TANQRFixture.tanqr_instructions,
        ) as acquire,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        first = tanqr_desk.show_source("Payment Request", request_name)
        original = frappe.db.get_value(TRANSACTION, transaction_name, ["tanqr_payload", "tanqr_generated_at"])
        assert original[0] and original[1]
        pending = pool.submit(show_transaction)
        try:
            assert entered.wait(timeout=10), "The competing TANQR request did not connect"
            assert not pending.done(), "The competing request finished before the snapshot committed"
        finally:
            frappe.db.commit()
        assert pending.result(timeout=15) == first
        acquire.assert_called_once()

    assert (
        frappe.db.get_value(TRANSACTION, transaction_name, ["tanqr_payload", "tanqr_generated_at"])
        == original
    )
    return first


def verify_prepared_receipt(cfg, request, transaction, operator, external_id):
    today = getdate().isoformat()
    row = {
        "ptid": external_id,
        "acct_no": cfg.tcb_cms_settings[0].profile_id,
        "reference": transaction.reference,
        "amount": "100.00",
        "trans_date": today + " 15:00:00.000",
    }
    with patch.object(TCBCMS, "post", return_value=[row]):
        run = api.start_reconciliation(cfg.name, today, today)
        jobs.process(RUN, run)
    transaction.reload()
    assert transaction.status == "Succeeded"
    assert transaction.reconciliation_status == "Reconciled"
    assert transaction.provider_verification_status == "Verified"

    before = frappe.db.count("Payment Entry")
    user = frappe.get_doc("User", operator)
    frappe.set_user(operator)
    try:
        with TestCase().assertRaises(frappe.PermissionError):
            api.prepare_payment_entry(transaction.name)
    finally:
        frappe.set_user("Administrator")
    frappe.db.set_value("Payment Request", request.name, "outstanding_amount", 50)
    try:
        with TestCase().assertRaisesRegex(frappe.ValidationError, "no longer matches"):
            api.prepare_payment_entry(transaction.name)
    finally:
        frappe.db.set_value("Payment Request", request.name, "outstanding_amount", 100)
    frappe.db.set_value(TRANSACTION, transaction.name, "accounting_status", "Reversed")
    try:
        with TestCase().assertRaisesRegex(frappe.ValidationError, "verified, reconciled collection"):
            api.prepare_payment_entry(transaction.name)
    finally:
        frappe.db.set_value(TRANSACTION, transaction.name, "accounting_status", "Unposted")
    user.add_roles("Accounts User")
    frappe.set_user(operator)
    try:
        entry = api.prepare_payment_entry(transaction.name)
    finally:
        frappe.set_user("Administrator")
        user.remove_roles("Accounts User")
    assert entry.is_new() and frappe.db.count("Payment Entry") == before
    assert entry.payment_type == "Receive" and entry.company == transaction.company
    assert entry.party_type == "Customer" and entry.party == request.party
    assert entry.paid_to == frappe.db.get_value("Bank Account", cfg.bank_account, "account")
    assert entry.mode_of_payment == cfg.mode_of_payment
    assert entry.paid_to_account_currency == transaction.currency
    assert entry.received_amount == transaction.settled_amount
    assert entry.reference_no == transaction.reference and getdate(entry.reference_date) == getdate()
    assert len(entry.references) == 1
    reference = entry.references[0]
    assert reference.reference_doctype == request.reference_doctype
    assert reference.reference_name == request.reference_name
    assert (
        reference.payment_request == request.name and reference.allocated_amount == transaction.settled_amount
    )
    assert transaction.name in entry.remarks
    transaction.reload()
    assert not transaction.payment_entry and transaction.accounting_status == "Unposted"


def verify_sandbox_checkout(cfg, request, operator):
    settings = frappe.get_single(SETTINGS)
    settings.enable_hosted_checkout = 1
    settings.save()
    profile = {
        "company": cfg.company,
        "bank_account": cfg.bank_account,
        "mode_of_payment": cfg.mode_of_payment,
        "environment": "Sandbox",
        "currency": "TZS",
    }
    azam = api.new_document(CONFIG, **profile, provider="azampay", merchant_id="MOCK-AZAM")
    assert not azam.enabled and not azam.enabled_operations
    checks = TestCase()
    azam.enabled = 1
    with checks.assertRaisesRegex(frappe.ValidationError, "merchant onboarding only"):
        azam.save()

    host = "checkout.selcom.example"
    url = f"https://{host}/order/mock"
    with patch.dict(
        frappe.conf,
        {
            "selcom_sandbox_api_hosts": ["sandbox.selcom.example"],
            "selcom_sandbox_checkout_hosts": [host],
        },
    ):
        provider = frappe.get_doc("AV Payment Provider", "selcom")
        provider.enabled = 1
        provider.save()
        api.new_document(
            CONFIG,
            **profile,
            provider="selcom",
            merchant_id="MOCK-SELCOM",
            enabled=1,
            enabled_operations=CHECKOUT,
            selcom_api_host="sandbox.selcom.example",
            selcom_api_key="mock-api",
            selcom_api_secret="mock-secret",
        )
        result = payment_request.queue_checkout(request.name, "255700000000")
        name = result["name"]
        assert payment_request.queue_checkout(request.name, "255700000000")["name"] == name
        with patch.object(Selcom, "send", return_value={"payment_gateway_url": encode(url)}) as send:
            jobs.process(TRANSACTION, name)
            jobs.process(TRANSACTION, name)
        send.assert_called_once()
        checkout = frappe.get_doc(TRANSACTION, name)
        assert checkout.status == "Pending" and checkout.amount == 100 and checkout.provider == "selcom"
        assert payment_request.checkout_link(request.name) == url
        assert frappe.db.get_value(TRANSACTION, name, "checkout_url") != url
        verify_checkout_handoff(request, checkout, url, operator)
        with patch.object(
            Selcom,
            "send",
            return_value={
                "order_id": checkout.reference,
                "amount": "100",
                "payment_status": "COMPLETED",
            },
        ):
            assert payment_request.checkout_status(request.name) == "COMPLETED"
        checkout.reload()
        assert checkout.status == "Pending" and not checkout.payment_entry and not checkout.settled_amount


def verify_checkout_handoff(request, checkout, provider_url, operator):
    checks = TestCase()
    settings = frappe.get_single(SETTINGS)
    with checks.assertRaisesRegex(frappe.ValidationError, "Customer Checkout Links are disabled"):
        checkout_handoff.issue_link(request.name)
    settings.enable_checkout_handoff = 1
    settings.save()
    try:
        with patch.dict(frappe.conf, {"host_name": "http://erp.example.test"}):
            with checks.assertRaisesRegex(frappe.ValidationError, "public HTTPS host_name"):
                checkout_handoff.issue_link(request.name)
        with patch.dict(frappe.conf, {"host_name": "https://erp.example.test"}):
            old_link = checkout_handoff.issue_link(request.name)
            user = frappe.get_doc("User", operator)
            user.add_roles("Accounts User")
            frappe.set_user(operator)
            try:
                assert payment_request.get_action(request.name)["can_share_checkout"]
                current_link = checkout_handoff.issue_link(request.name)
            finally:
                frappe.set_user("Administrator")
                user.remove_roles("Accounts User")
            assert current_link.startswith("https://erp.example.test/av-sandbox-checkout#")
            old_token = old_link.split("#")[1]
            current_token = current_link.split("#")[1]
            assert old_token != current_token
            assert checkout_handoff.token_digest(current_token) == frappe.db.get_value(
                TRANSACTION, checkout.name, "checkout_handoff_digest"
            )
            frappe.set_user("Guest")
            try:
                with checks.assertRaises(frappe.PermissionError):
                    checkout_handoff.issue_link(request.name)
                with checks.assertRaises(frappe.PermissionError):
                    checkout_handoff.revoke_link(request.name)
                assert not checkout_handoff.resolve_checkout(old_token)
                assert not checkout_handoff.resolve_checkout("invalid-token")
                with patch.object(
                    Selcom,
                    "send",
                    return_value={
                        "order_id": checkout.reference,
                        "amount": "100",
                        "payment_status": "COMPLETED",
                    },
                ) as status_request:
                    result = customer_checkout_status(current_token)
                status_request.assert_called_once()
                assert result == {
                    "state": "completed",
                    "message": (
                        "The payment provider reports that this sandbox order is completed. "
                        "ERPNext settlement is not yet confirmed."
                    ),
                }
                assert checkout.reference not in result["message"] and "100" not in result["message"]
                with patch.object(Selcom, "send") as status_request:
                    assert customer_checkout_status("invalid-token")["state"] == "unavailable"
                status_request.assert_not_called()
                response = redeem_checkout(current_token)
                assert response.status_code == 303 and response.location == provider_url
                assert response.headers["Cache-Control"] == "no-store"
                assert response.headers["Referrer-Policy"] == "no-referrer"
                assert current_token not in response.get_data(as_text=True)
                assert redeem_checkout(current_token, query_only=True).status_code == 404
                with checks.assertRaises(frappe.PermissionError):
                    redeem_checkout(current_token, query_only=True, method="GET")
                with checks.assertRaises(frappe.PermissionError):
                    customer_checkout_status(current_token, method="GET")
            finally:
                frappe.set_user("Administrator")

        source = frappe.get_doc(request.reference_doctype, request.reference_name)
        try:
            frappe.db.set_value(source.doctype, source.name, "outstanding_amount", 50)
            assert not checkout_handoff.resolve_checkout(current_token)
        finally:
            frappe.db.set_value(source.doctype, source.name, "outstanding_amount", source.outstanding_amount)
        with patch.dict(frappe.conf, {"selcom_sandbox_checkout_hosts": ["other.example.test"]}):
            assert not checkout_handoff.resolve_checkout(current_token)
        with patch("av_payments_tz.core.payment_request.now_datetime") as clock:
            clock.return_value = checkout.checkout_expires_at + timedelta(seconds=1)
            assert not checkout_handoff.resolve_checkout(current_token)
        assert checkout_handoff.resolve_checkout(current_token) == provider_url
        assert checkout_handoff.revoke_link(request.name)
        assert not checkout_handoff.resolve_checkout(current_token)
        assert customer_checkout_status(current_token)["state"] == "unavailable"
        assert not checkout_handoff.revoke_link(request.name)
    finally:
        settings.reload()
        settings.enable_checkout_handoff = 0
        settings.save()
    assert not checkout_handoff.resolve_checkout(current_token)


def redeem_checkout(token, *, query_only=False, method="POST"):
    builder = EnvironBuilder(
        method=method,
        data=None if query_only else {"token": token},
        query_string={"token": token} if query_only else None,
    )
    try:
        with (
            patch.object(frappe.local, "request", Request(builder.get_environ()), create=True),
            patch.object(frappe.local, "request_ip", "192.0.2.123", create=True),
            patch.object(frappe.local, "form_dict", frappe._dict(token=token), create=True),
        ):
            return execute_cmd("av_payments_tz.core.checkout_handoff.open_checkout")
    finally:
        builder.close()


def customer_checkout_status(token, *, method="POST"):
    builder = EnvironBuilder(method=method, data={"token": token})
    try:
        with (
            patch.object(frappe.local, "request", Request(builder.get_environ()), create=True),
            patch.object(frappe.local, "request_ip", "192.0.2.123", create=True),
            patch.object(frappe.local, "form_dict", frappe._dict(token=token), create=True),
        ):
            return execute_cmd("av_payments_tz.core.checkout_handoff.checkout_status")
    finally:
        builder.close()


def verify_supplier_staging(cfg, operator, service, price_list):
    if not frappe.db.exists("Supplier Group", "All Supplier Groups"):
        api.new_document("Supplier Group", supplier_group_name="All Supplier Groups", is_group=1)
    if not frappe.db.exists("Supplier Group", "AV Test Suppliers"):
        api.new_document(
            "Supplier Group",
            supplier_group_name="AV Test Suppliers",
            parent_supplier_group="All Supplier Groups",
        )
    if not frappe.db.exists("Party Type", "Supplier"):
        api.new_document("Party Type", party_type="Supplier", account_type="Payable")
    party = api.new_document(
        "Supplier",
        supplier_name=f"AV Supplier {cfg.name}",
        supplier_group="AV Test Suppliers",
    )
    invoice = api.new_document(
        "Purchase Invoice",
        company=cfg.company,
        supplier=party.name,
        currency="TZS",
        conversion_rate=1,
        buying_price_list=price_list.name,
        price_list_currency="TZS",
        plc_conversion_rate=1,
        ignore_pricing_rule=1,
        due_date=getdate(),
        items=[{"item_code": service.name, "qty": 1, "rate": 100}],
    )
    invoice.submit()
    request = make_payment_request(
        dt="Purchase Invoice",
        dn=invoice.name,
        mute_email=True,
        submit_doc=True,
        return_doc=True,
    )
    bank = api.new_document(
        "Bank Account",
        account_name=f"AV Vendor {cfg.name}",
        company=cfg.company,
        bank=frappe.db.get_value("Bank Account", cfg.bank_account, "bank"),
        bank_account_no="0001234",
        party_type="Supplier",
        party=party.name,
        is_company_account=0,
    )
    user = frappe.get_doc("User", operator)
    user.add_roles("Accounts Manager", ADMIN)
    frappe.set_user(operator)
    try:
        name = disbursement.prepare(request.name, bank.name)
        assert disbursement.prepare(request.name, bank.name) == name
        with TestCase().assertRaisesRegex(frappe.ValidationError, "different payments administrator"):
            disbursement.approve(name)
    finally:
        frappe.set_user("Administrator")
    assert disbursement.approve(name) == "Approved"
    doc = frappe.get_doc(disbursement.DISBURSEMENT, name)
    assert doc.amount == 100 and doc.prepared_by == operator and doc.approved_by == "Administrator"
    assert doc.instruction_digest and doc.bank_account == bank.name
    invoice.reload()
    with TestCase().assertRaisesRegex(frappe.ValidationError, "available after AV payout reservations"):
        disbursement.check_unreserved_balance(invoice, disbursement.money("0.01"))
    assert disbursement.approve(name) == "Approved"
    with TestCase().assertRaisesRegex(frappe.ValidationError, "release reason"):
        disbursement.release(name, "")
    assert disbursement.release(name, "Supplier payment instruction withdrawn") == "Released"
    assert disbursement.release(name, "Repeated release request") == "Released"
    doc.reload()
    assert doc.released_by == "Administrator" and doc.released_at
    assert doc.release_reason == "Supplier payment instruction withdrawn"
    assert doc.approved_by == "Administrator"
    disbursement.check_unreserved_balance(invoice, disbursement.money("100"))
    with TestCase().assertRaisesRegex(frappe.ValidationError, "released instruction cannot be approved"):
        disbursement.approve(name)
    with TestCase().assertRaisesRegex(frappe.ValidationError, "instruction was released"):
        disbursement.prepare(request.name, bank.name)


def verify_tanqr_route_configuration(cfg):
    checks = TestCase()
    merchant_fields = {
        "tanqr_enabled": 1,
        "tanqr_acquirer_id": "01001",
        "tanqr_merchant_id": "12345678",
        "tanqr_mcc": "5999",
        "tanqr_merchant_name": "AV TEST MERCHANT",
        "tanqr_city": "DSM",
        "tanqr_postal_code": "12345",
    }
    cfg.update(merchant_fields)
    with checks.assertRaisesRegex(frappe.ValidationError, "no verified TANQR acquiring capability"):
        cfg.save()

    cfg.reload()
    cfg.update(merchant_fields)
    with (
        patch.object(TCBCMS, "capabilities", TCBCMS.capabilities | {TANQR}),
        checks.assertRaisesRegex(frappe.ValidationError, "no verified TANQR acquiring capability"),
    ):
        cfg.save()

    with patch.dict(ADAPTERS, {"tcb_cms": TANQRFixture}):
        cfg.reload()
        cfg.update(merchant_fields)
        cfg.currency = "USD"
        with checks.assertRaisesRegex(frappe.ValidationError, "requires a TZS route"):
            cfg.save()

        cfg.reload()
        cfg.update(merchant_fields)
        cfg.save()
        cfg.reload()
        assert cfg.tanqr_enabled

        original_operations = cfg.enabled_operations
        cfg.enabled_operations = RECONCILE
        cfg.receive_notifications = 0
        with checks.assertRaisesRegex(frappe.ValidationError, "Create Reference enabled"):
            cfg.save()
        cfg.reload()
        assert cfg.enabled_operations == original_operations

        cfg.enabled_operations = RECONCILE
        cfg.receive_notifications = 0
        cfg.tanqr_enabled = 0
        cfg.save()
        cfg.reload()
        assert not cfg.tanqr_enabled and cfg.enabled_operations == RECONCILE

        cfg.enabled_operations = original_operations
        cfg.receive_notifications = 1
        cfg.save()


def verify_flow():
    assert frappe.conf.allow_tests, "Run this test on a disposable site with allow_tests"
    if not frappe.db.exists("Warehouse Type", "Transit"):
        api.new_document("Warehouse Type", name="Transit")
    with patch.dict(frappe.conf, {"tcb_cms_sandbox_hosts": ["tcb.example"]}):
        first = make_configuration()
        second = make_configuration()
        verify_tanqr_route_configuration(first)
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
        assert send_notification(first, reference, "A" * 43, duplicate_status=True).status_code == 400
        assert (
            send_notification(
                first, reference, "A" * 43, transaction_date="0001-01-01T00:00:00+01:00"
            ).status_code
            == 400
        )
        assert not frappe.db.exists(EVENT, {"transaction": name})
        assert send_notification(first, reference, "A" * 43).get_json()["Status"] == 0
        assert send_notification(first, reference, "A" * 43).get_json()["Status"] == 0
        assert (
            send_notification(first, reference, "A" * 43, transaction_date="2026-12-01T12:30:00Z").get_json()[
                "Status"
            ]
            == 0
        )
        assert send_notification(first, reference, "A" * 43, amount="99.00").status_code == 409
        assert send_notification(first, "OTHER-REFERENCE", "A" * 43).status_code == 409
        assert send_notification(first, reference, "A" * 43, account_no="0").status_code == 400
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
        assert doc.provider_verification_status == "Verified"
        assert doc.accounting_status == "Unposted" and doc.bank_settlement_status == "Not Established"
        assert frappe.db.count(ITEM, {"transaction": name}) == 2
        assert not doc.payment_entry
        verify_receipt(first, doc)
        with patch.object(TCBCMS, "post", return_value=[dict(rows[0], amount="41.00")]):
            run = api.start_reconciliation(first.name, today, today)
            jobs.process(RUN, run)
        assert frappe.db.get_value(RUN, run, "last_error") == "changed_bank_row"
        assert frappe.db.get_value(TRANSACTION, name, "settled_amount") == 100
        verify_reconciliation_actions(first, second, user.name, run, today, rows)
        frappe.set_user(user.name)
        try:
            assert analytics.collected_tzs_by_provider()["datasets"][0]["values"] == [100.0]
        finally:
            frappe.set_user("Administrator")

        exact = request(first, "exact-payment-request", payment_option="Exact")
        with patch.object(TCBCMS, "post", return_value={"status": 0}):
            jobs.process(TRANSACTION, exact["name"])
        with patch.object(
            TCBCMS,
            "post",
            return_value=[
                dict(rows[0], ptid="MOCK-EXACT-SHORT", reference=exact["reference"], amount="99.00"),
            ],
        ):
            run = api.start_reconciliation(first.name, today, today)
            jobs.process(RUN, run)
        exact_doc = frappe.get_doc(TRANSACTION, exact["name"])
        assert exact_doc.status == "Review"
        assert exact_doc.last_error == "settlement_amount_mismatch"
        assert not exact_doc.settled_amount and not exact_doc.payment_entry
        assert frappe.db.get_value(RUN, run, "exception_count") == 1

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

        verify_native_payment_requests(first, user.name, hidden["name"])
        verify_channel_routing(second)
        settings.reload()
        settings.enabled = 0
        settings.save()
        assert send_notification(first, reference, "A" * 43).status_code == 503
