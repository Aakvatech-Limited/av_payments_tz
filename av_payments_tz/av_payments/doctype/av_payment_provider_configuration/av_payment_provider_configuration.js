frappe.ui.form.on("AV Payment Provider Configuration", {
	provider(frm) {
		if (!frm.is_new()) return;
		const operations = {
			tcb_cms: "Create Reference\nCancel Reference\nReconcile",
			selcom: "Initiate Checkout",
		};
		frm.set_value("enabled_operations", operations[frm.doc.provider] || "");
	},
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
		if (frappe.session.user === "Administrator" || frappe.user.has_role("AV Payments Administrator")) {
			frm.add_custom_button(__("Preview Reconciliation"), () => {
				frappe.prompt([
					{ fieldname: "from_date", fieldtype: "Date", label: __("From Date"), reqd: 1 },
					{ fieldname: "to_date", fieldtype: "Date", label: __("To Date"), reqd: 1 },
				], async (values) => {
					if (frm.is_dirty()) {
						frappe.msgprint(__("Save the configuration before previewing."));
						return;
					}
					const { message: data } = await frappe.call({
						method: "av_payments_tz.core.api.preview_reconciliation",
						args: { ...values, configuration: frm.doc.name },
						freeze: true,
						freeze_message: __("Contacting bank"),
					});
					const esc = (value) => frappe.utils.escape_html(String(value));
					if (!data.success) {
						frappe.msgprint({ title: __("Preview Failed"), indicator: "red",
							message: esc(data.error_code) + " (" + esc(data.elapsed_ms) + " ms)" });
						return;
					}
					const dialog = new frappe.ui.Dialog({ title: __("Reconciliation Preview"), size: "large",
						fields: [{ fieldtype: "HTML", fieldname: "results" }] });
					const rows = data.rows.map(row => "<tr><td>" + esc(row.reference) +
						"</td><td>" + esc(row.date) + "</td><td>" + esc(row.amount) + "</td></tr>").join("");
					dialog.fields_dict.results.$wrapper.html(
						"<p>" + esc(__("Transactions")) + ": " + esc(data.row_count) +
						" | " + esc(__("Total")) + ": " + esc(data.currency) + " " + esc(data.total) +
						" | " + esc(data.elapsed_ms) + " ms</p><p>" +
						esc(__("Showing up to 100 rows. Nothing imported.")) +
						"</p><table class='table table-bordered'><thead><tr><th>" +
						esc(__("Reference")) + "</th><th>" + esc(__("Date")) + "</th><th>" +
						esc(__("Amount")) + "</th></tr></thead><tbody>" + rows + "</tbody></table>");
					dialog.show();
				}, __("Preview Reconciliation"), __("Preview"));
			});
		}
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
