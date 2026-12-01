frappe.ui.form.on("AV Payment Reconciliation Item", {
	refresh(frm) {
		if (frm.doc.outcome === "Matched" || frm.doc.reviewed_at
			|| !frappe.user.has_role("AV Payments Administrator")) return;
		frm.add_custom_button(__("Record Exception Disposition"), () => {
			frappe.prompt({
				fieldname: "resolution", fieldtype: "Small Text", label: __("Verified Disposition"), reqd: 1,
			}, async ({ resolution }) => {
				await frappe.call("av_payments_tz.core.api.resolve_settlement_exception", {
					name: frm.doc.name, resolution,
				});
				await frm.reload_doc();
			}, __("Record Exception Disposition"));
		});
	},
});
