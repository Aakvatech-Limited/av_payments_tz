frappe.ui.form.on("AV Songoro Feed", {
	refresh(frm) {
		if (frm.is_new()) return;
		const request = (operation, args = {}) => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the feed settings first."));
				return;
			}
			return frappe.call({
				method: "av_payments_tz.providers.tcb_songoro.jobs." + operation,
				type: "POST",
				args: { feed: frm.doc.name, ...args },
				freeze: true,
			}).then((response) => {
				frappe.show_alert({
					message: response.message?.account
						? __("Connection check queued for {0}. See Statement Runs.", [response.message.account])
						: __("Request queued. See Statement Runs for the result."),
					indicator: "blue",
				});
			});
		};

		frm.add_custom_button(__("Statement Runs"), () => {
			frappe.set_route("List", "AV Songoro Statement Run", { feed: frm.doc.name });
		});
		frm.add_custom_button(__("Matching Results"), () => {
			frappe.set_route("List", "AV Songoro Imported Line", { feed: frm.doc.name });
		});
		const admin = frappe.session.user === "Administrator" ||
			frappe.user_roles.includes("AV Payments Administrator");
		if (!frm.doc.enabled || (!admin && !frappe.user_roles.includes("AV Payments Operator"))) return;
		frm.add_custom_button(__("Fetch Preview"), () => {
			frappe.prompt([
				{ fieldname: "start_date", label: __("Start Date"), fieldtype: "Date", reqd: 1 },
				{ fieldname: "end_date", label: __("End Date"), fieldtype: "Date", reqd: 1 },
			], (values) => request("request_preview", values), __("Fetch Preview"), __("Fetch"));
		});
		if (admin) frm.add_custom_button(__("Check Connection"), () => request("check_connection"));
		if (frm.doc.automatic_matching && frappe.model.can_write("Bank Transaction") &&
			frappe.model.can_write("Payment Entry") && frappe.model.can_write("Journal Entry")) {
			frm.add_custom_button(__("Retry Matching"), () => request("request_matching"));
		}
	},
});
