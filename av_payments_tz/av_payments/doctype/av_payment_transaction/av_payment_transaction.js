frappe.ui.form.on("AV Payment Transaction", {
	refresh(frm) {
		if (!frappe.user.has_role(["AV Payments Administrator", "AV Payments Operator"])) return;
		if (frm.doc.operation !== "Initiate Checkout" && frm.doc.status === "Pending" && !frm.doc.settled_amount) {
			frm.add_custom_button(__("Cancel Bank Reference"), () => {
				frappe.confirm(__("Request cancellation of this bank reference?"), async () => {
					await frappe.call("av_payments_tz.core.api.cancel_reference", { name: frm.doc.name });
					await frm.reload_doc();
				});
			});
		}
		if (frm.doc.status === "Succeeded" && !frm.doc.payment_entry) {
			if (frm.doc.reconciliation_status === "Reconciled"
				&& frm.doc.provider_verification_status === "Verified"
				&& frm.doc.accounting_status === "Unposted"
				&& (frm.doc.sales_invoice || frm.doc.sales_order)) {
				frm.add_custom_button(__("Prepare Draft Payment Entry"), () => {
					frappe.model.open_mapped_doc({
						method: "av_payments_tz.core.api.prepare_payment_entry",
						frm,
					});
				});
			}
			frm.add_custom_button(__("Link Submitted Payment Entry"), () => {
				frappe.prompt({
					fieldname: "payment_entry", fieldtype: "Link", options: "Payment Entry",
					label: __("Payment Entry"), reqd: 1, get_query: () => ({
						filters: { company: frm.doc.company, docstatus: 1, payment_type: "Receive" },
					}),
				}, async ({ payment_entry }) => {
					await frappe.call("av_payments_tz.core.api.link_payment_entry", {
						name: frm.doc.name, payment_entry,
					});
					await frm.reload_doc();
				}, __("Link Submitted Payment Entry"));
			});
		}
		if (frm.doc.status === "Review" && frm.doc.last_error === "safe_retries_exhausted"
			&& frappe.user.has_role("AV Payments Administrator")) {
			frm.add_custom_button(__("Reprocess Safe Retry"), async () => {
				await frappe.call("av_payments_tz.core.api.reprocess_reference", { name: frm.doc.name });
				await frm.reload_doc();
			});
		}
		if (frm.doc.operation !== "Initiate Checkout" && frm.doc.status === "Review"
			&& !["settlement_amount_mismatch", "safe_retries_exhausted"].includes(frm.doc.last_error)
			&& frappe.user.has_role("AV Payments Administrator")) {
			frm.add_custom_button(__("Record Bank Reference Outcome"), () => {
				frappe.prompt([
					{ fieldname: "bank_outcome", fieldtype: "Select", label: __("Bank-Confirmed Outcome"),
						options: ["Pending", "Cancelled", "Failed"], reqd: 1 },
					{ fieldname: "evidence", fieldtype: "Small Text", label: __("Bank Ticket or Verification Evidence"), reqd: 1 },
				], async (values) => {
					await frappe.call("av_payments_tz.core.api.record_bank_reference_outcome", {
						name: frm.doc.name, ...values,
					});
					await frm.reload_doc();
				}, __("Record Bank Reference Outcome"));
			});
		}

	},
});
