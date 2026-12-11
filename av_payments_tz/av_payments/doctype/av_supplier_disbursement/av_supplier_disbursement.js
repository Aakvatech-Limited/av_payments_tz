frappe.ui.form.on("AV Supplier Disbursement", {
	refresh(frm) {
		if (!frappe.user.has_role("AV Payments Administrator") && frappe.session.user !== "Administrator") return;
		if (frm.doc.status === "Pending Approval" && frm.doc.prepared_by !== frappe.session.user) {
			frm.add_custom_button(__("Approve and Reserve"), () => {
				frappe.confirm(__("Approve these details and reserve the unpaid invoice balance?"), async () => {
					await frappe.call("av_payments_tz.core.disbursement.approve", { name: frm.doc.name });
					await frm.reload_doc();
				});
			});
		}
		if (["Pending Approval", "Approved"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Release Instruction"), () => {
				frappe.prompt({
					fieldname: "reason", fieldtype: "Small Text", label: __("Reason for Release"), reqd: 1,
				}, async ({ reason }) => {
					await frappe.call("av_payments_tz.core.disbursement.release", { name: frm.doc.name, reason });
					await frm.reload_doc();
				}, __("Release Instruction"), __("Release"));
			});
		}
	},
});
