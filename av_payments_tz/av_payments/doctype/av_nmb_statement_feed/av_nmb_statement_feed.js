frappe.ui.form.on("AV NMB Statement Feed", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Statement Files"), () => {
			frappe.set_route("List", "AV NMB Statement File", { feed: frm.doc.name });
		});

		if (
			frm.doc.enabled &&
			(frappe.user_roles.includes("AV Payments Administrator") ||
				frappe.user_roles.includes("AV Payments Operator") ||
				frappe.session.user === "Administrator")
		) {
			frm.add_custom_button(__("Run / Retry Import"), () => {
				if (frm.is_dirty()) {
					frappe.msgprint(__("Save the feed settings before requesting an import."));
					return;
				}
				frappe.call({
					method: "av_payments_tz.providers.nmb_statement.jobs.request_import",
					type: "POST",
					args: { feed: frm.doc.name },
					freeze: true,
					callback: () => frappe.show_alert({ message: __("Statement import queued."), indicator: "blue" }),
				});
			});
		}
	},
});
