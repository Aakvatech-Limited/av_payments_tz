frappe.ui.form.on("AV Payment Provider", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Collections"), () => {
			frappe.route_options = { provider: frm.doc.name };
			frappe.set_route("List", "AV Payment Transaction");
		});
	},
});
