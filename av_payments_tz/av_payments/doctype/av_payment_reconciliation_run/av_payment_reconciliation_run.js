frappe.ui.form.on("AV Payment Reconciliation Run", {
	refresh(frm) {
		if (!frm.is_new() && ["Queued", "Failed"].includes(frm.doc.status) &&
			(frappe.session.user === "Administrator" || frappe.user.has_role("AV Payments Administrator"))) {
			frm.add_custom_button(__("Retry Now"), () => {
				frappe.confirm(__("Retry this reconciliation run?"), async () => {
					await frappe.call({
						method: "av_payments_tz.core.api.retry_reconciliation",
						args: { name: frm.doc.name },
						freeze: true,
					});
					await frm.reload_doc();
					frappe.show_alert(__("Reconciliation queued for processing."));
				});
			});
		}
		frm.add_custom_button(__("Settlements First Seen in This Run"), () => {
			frappe.route_options = { first_run: frm.doc.name };
			frappe.set_route("List", "AV Payment Reconciliation Item");
		});
	},
});
