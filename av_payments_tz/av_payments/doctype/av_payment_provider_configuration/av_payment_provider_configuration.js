frappe.ui.form.on("AV Payment Provider Configuration", {
	setup(frm) {
		frm.set_query("bank_account", () => ({
			filters: { company: frm.doc.company, is_company_account: 1, disabled: 0 },
		}));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Collections"), () => {
			frappe.route_options = { configuration: frm.doc.name };
			frappe.set_route("List", "AV Payment Transaction");
		});
		if (!frm.doc.enabled || !(frm.doc.enabled_operations || "").split("\n").includes("Reconcile")) return;
		frm.add_custom_button(__("Start Reconciliation"), () => {
			frappe.prompt([
				{ fieldname: "from_date", fieldtype: "Date", label: __("From Date"), reqd: 1 },
				{ fieldname: "to_date", fieldtype: "Date", label: __("To Date"), reqd: 1 },
			], async (values) => {
				const result = await frappe.call("av_payments_tz.core.api.start_reconciliation", {
					...values, configuration: frm.doc.name,
				});
				frappe.set_route("Form", "AV Payment Reconciliation Run", result.message);
			}, __("Start Reconciliation"), __("Queue Reconciliation"));
		});
	},
});
