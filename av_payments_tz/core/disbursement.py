"""Prepare and approve supplier payment instructions before provider execution is available."""

import frappe
from frappe.utils import now_datetime

from av_payments_tz.core.access import ADMIN, OPERATOR, require_company, require_role
from av_payments_tz.core.contracts import money
from av_payments_tz.core.lifecycle import key

DISBURSEMENT = "AV Supplier Disbursement"


def check_unreserved_balance(invoice, amount):
    """Call while holding the Purchase Invoice lock, before approving a reservation."""
    rows = frappe.db.get_values(
        DISBURSEMENT,
        {"purchase_invoice": invoice.name, "status": "Approved"},
        ["amount"],
        for_update=True,
    )
    reserved = sum(money(value) for (value,) in rows)
    if reserved + amount > money(invoice.outstanding_amount, positive=False):
        frappe.throw("This amount exceeds the unpaid balance available after AV payout reservations.")


def snapshot(request, bank_account):
    request.check_permission("read")
    require_company(request.company)
    if (
        request.docstatus != 1
        or request.payment_request_type != "Outward"
        or request.status != "Initiated"
        or request.reference_doctype != "Purchase Invoice"
        or request.party_type != "Supplier"
    ):
        frappe.throw("Select a submitted unpaid outward Payment Request for a Purchase Invoice.")
    invoice = frappe.get_doc("Purchase Invoice", request.reference_name, for_update=True)
    invoice.check_permission("read")
    bank = frappe.get_doc("Bank Account", bank_account, for_update=True)
    bank.check_permission("read")
    if (
        invoice.docstatus != 1
        or invoice.is_return
        or invoice.get("on_hold")
        or invoice.company != request.company
        or invoice.supplier != request.party
        or invoice.currency != request.currency
        or invoice.get("party_account_currency") not in (None, "", request.currency)
        or request.get("party_account_currency") not in (None, "", request.currency)
        or bank.disabled
        or bank.is_company_account
        or bank.party_type != "Supplier"
        or bank.party != request.party
        or bank.company not in (None, "", request.company)
        or (request.bank_account and request.bank_account != bank.name)
        or not bank.bank
        or not bank.bank_account_no
    ):
        frappe.throw("The invoice and active supplier bank account must match the Payment Request.")
    try:
        amount = money(request.grand_total)
        if amount != money(request.outstanding_amount, positive=False) or amount > money(
            invoice.outstanding_amount, positive=False
        ):
            raise ValueError
    except ValueError:
        frappe.throw("The Payment Request amount must match the current unpaid balance.")
    digest = key(
        request.name,
        invoice.name,
        request.company,
        request.party,
        request.currency,
        amount,
        bank.name,
        bank.bank,
        bank.bank_account_no,
        bank.get("branch_code"),
        bank.get("iban"),
    )
    return invoice, bank, amount, digest


@frappe.whitelist(methods=["POST"])
def prepare(name, bank_account):
    from av_payments_tz.core.api import new_document

    require_role(ADMIN, OPERATOR)
    request = frappe.get_doc("Payment Request", name, for_update=True)
    invoice, bank, amount, digest = snapshot(request, bank_account)
    existing = frappe.db.get_value(DISBURSEMENT, {"payment_request": name}, for_update=True)
    if existing:
        doc = frappe.get_doc(DISBURSEMENT, existing)
        doc.check_permission("read")
        if doc.status == "Released":
            frappe.throw("This instruction was released. Use a new outward Payment Request.")
        if doc.instruction_digest != digest:
            frappe.throw("An instruction already exists for this Payment Request with different details.")
        return existing
    check_unreserved_balance(invoice, amount)
    return new_document(
        DISBURSEMENT,
        company=request.company,
        payment_request=request.name,
        purchase_invoice=invoice.name,
        supplier=request.party,
        bank_account=bank.name,
        amount=amount,
        currency=request.currency,
        instruction_digest=digest,
        prepared_by=frappe.session.user,
        status="Pending Approval",
    ).name


@frappe.whitelist(methods=["POST"])
def approve(name):
    require_role(ADMIN)
    doc = frappe.get_doc(DISBURSEMENT, name)
    doc.check_permission("read")
    require_company(doc.company)
    if doc.prepared_by == frappe.session.user:
        frappe.throw("A different payments administrator must approve this instruction.")
    request = frappe.get_doc("Payment Request", doc.payment_request, for_update=True)
    invoice, _, amount, digest = snapshot(request, doc.bank_account)
    doc = frappe.get_doc(DISBURSEMENT, name, for_update=True)
    if doc.status == "Released":
        frappe.throw("A released instruction cannot be approved.")
    if doc.instruction_digest != digest:
        frappe.throw("Payment details changed. The previous instruction cannot be approved.")
    if doc.status == "Pending Approval":
        check_unreserved_balance(invoice, amount)
        doc.status = "Approved"
        doc.approved_by = frappe.session.user
        doc.approved_at = now_datetime()
        doc.save(ignore_permissions=True)
    return doc.status


@frappe.whitelist(methods=["POST"])
def release(name, reason):
    require_role(ADMIN)
    doc = frappe.get_doc(DISBURSEMENT, name)
    doc.check_permission("read")
    require_company(doc.company)
    invoice = frappe.get_doc("Purchase Invoice", doc.purchase_invoice, for_update=True)
    invoice.check_permission("read")
    doc = frappe.get_doc(DISBURSEMENT, name, for_update=True)
    if doc.status == "Released":
        return doc.status
    if doc.status not in ("Pending Approval", "Approved"):
        frappe.throw("Only a pending or approved instruction can be released.")
    if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 500:
        frappe.throw("Enter a release reason of 10–500 characters.")
    doc.status = "Released"
    doc.released_by = frappe.session.user
    doc.released_at = now_datetime()
    doc.release_reason = reason.strip()
    doc.save(ignore_permissions=True)
    return doc.status
