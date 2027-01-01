frappe.ui.form.on("AV Songoro Statement Run", {
	refresh(frm) {
		const request = (operation, args = {}) => frappe.call({
			method: "av_payments_tz.providers.tcb_songoro.jobs." + operation,
			type: "POST", args: { run: frm.doc.name, ...args }, freeze: true,
		});
		if (frm.doc.status === "Imported") {
			frm.add_custom_button(__("Matching Results"), () => {
				frappe.set_route("List", "AV Songoro Imported Line", { run: frm.doc.name });
			});
		}
		if (frappe.model.can_read("Bank Transaction")) {
			frm.add_custom_button(__("Bank Transactions"), () => {
				frappe.set_route("List", "Bank Transaction", {
					bank_account: frm.doc.bank_account,
					date: ["between", [frm.doc.start_date, frm.doc.end_date]],
				});
			});
		}
		if (frappe.model.can_read("Bank Transaction")) {
			frm.add_custom_button(__("Bank Reconciliation"), () => {
				if (!frappe.model.can_read("Bank Reconciliation Tool")) {
					window.location.assign("/banking");
					return;
				}
				frappe.set_route("Form", "Bank Reconciliation Tool", "Bank Reconciliation Tool", {
					company: frm.doc.company, bank_account: frm.doc.bank_account,
					bank_statement_from_date: frm.doc.start_date, bank_statement_to_date: frm.doc.end_date,
				});
			});
		}
		const allowed = frappe.session.user === "Administrator" ||
			frappe.user_roles.some((role) => ["AV Payments Administrator", "AV Payments Operator"].includes(role));
		if (!allowed || !frappe.model.can_create("Bank Transaction") ||
			!frappe.model.can_submit("Bank Transaction")) return;
		if (frm.doc.status === "Validated") {
			frm.add_custom_button(__("Approve & Import"), () => {
				frappe.confirm(__("Import the validated rows as Bank Transactions?"), () => {
					request("approve_import").then(() => frappe.show_alert({
						message: __("Import queued. Reload this run to see the result."), indicator: "blue",
					}));
				});
			});
		}
		const historical_rows = frm.doc.lines.filter((line) =>
			["Historical review", "Link existing"].includes(line.result) ||
			line.reason === "reviewed_transaction_no_longer_eligible"
		);
		if (["Review", "Validated"].includes(frm.doc.status) && historical_rows.length) {
			frm.add_custom_button(__("Review Historical Match"), () => {
				const references = historical_rows.map((line) => line.reference);
				frappe.prompt([
					{ fieldname: "reference", label: __("Bank Reference"), fieldtype: "Select",
						options: references, reqd: 1 },
					{ fieldname: "bank_transaction", label: __("Existing Bank Transaction"), fieldtype: "Link",
						options: "Bank Transaction", reqd: 1,
						get_query: () => ({ filters: { bank_account: frm.doc.bank_account, docstatus: 1 } }) },
				], (values) => request("review_existing", values).then(() => frm.reload_doc()),
				__("Confirm Existing Transaction"), __("Confirm Match"));
			});
		}
	},
});
