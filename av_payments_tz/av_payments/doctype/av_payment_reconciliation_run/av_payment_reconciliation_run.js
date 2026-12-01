frappe.ui.form.on("AV Payment Reconciliation Run", {
	refresh(frm) {
		frm.add_custom_button(__("Settlements First Seen in This Run"), () => {
			frappe.route_options = { first_run: frm.doc.name };
			frappe.set_route("List", "AV Payment Reconciliation Item");
		});
	},
});
