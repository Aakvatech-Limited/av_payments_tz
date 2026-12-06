frappe.ui.form.on("AV Supplier Disbursement", {
	refresh(frm) {
		if (frm.doc.status !== "Pending Approval" || frm.doc.prepared_by === frappe.session.user) return;
		if (!frappe.user.has_role("AV Payments Administrator") && frappe.session.user !== "Administrator") return;
		frm.add_custom_button(__("Approve Instruction"), () => {
			frappe.confirm(__("Approve these supplier payment details for a future disbursement?"), async () => {
				await frappe.call("av_payments_tz.core.disbursement.approve", { name: frm.doc.name });
				await frm.reload_doc();
			});
		});
	},
});
