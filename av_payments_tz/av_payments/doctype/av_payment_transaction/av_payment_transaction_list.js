frappe.listview_settings["AV Payment Transaction"] = {
	onload(list) {
		if (!frappe.user.has_role(["AV Payments Administrator", "AV Payments Operator"])) return;
		list.page.add_inner_button(__("Request Collection"), () => {
			const requestId = crypto.randomUUID();
			const dialog = new frappe.ui.Dialog({
				title: __("Request Collection"),
				fields: [
					{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1 },
					{ fieldname: "sales_invoice", fieldtype: "Link", options: "Sales Invoice", label: __("Sales Invoice"), get_query: () => ({
						filters: { company: dialog.get_value("company"), docstatus: 1, is_return: 0 },
					}) },
					{ fieldname: "amount", fieldtype: "Currency", label: __("Amount"), reqd: 1 },
					{ fieldname: "payer_name", fieldtype: "Data", label: __("Payer Name"), reqd: 1 },
					{ fieldname: "mobile", fieldtype: "Data", label: __("Mobile Number"), reqd: 1 },
					{ fieldname: "payment_option", fieldtype: "Select", label: __("Payment Option"), options: ["Exact", "Partial"], reqd: 1 },
					{ fieldname: "expires_on", fieldtype: "Date", label: __("Expiry Date") },
					{ fieldname: "related_reference", fieldtype: "Data", label: __("Related Reference") },
					{ fieldname: "description", fieldtype: "Small Text", label: __("Payment Description"), reqd: 1 },
				],
				primary_action_label: __("Queue Collection"),
				async primary_action(values) {
					const result = await frappe.call({
						method: "av_payments_tz.core.api.request_collection",
						args: { ...values, request_id: requestId },
						btn: dialog.get_primary_btn(),
					});
					dialog.hide();
					frappe.set_route("Form", "AV Payment Transaction", result.message.name);
				},
			});
			dialog.show();
		});
	},
};
