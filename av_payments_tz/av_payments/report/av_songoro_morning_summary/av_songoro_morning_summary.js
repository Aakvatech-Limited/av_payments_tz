frappe.query_reports["AV Songoro Morning Summary"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "stale_only", label: __("Delayed feeds only"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		if (column.fieldname === "banking" && data &&
			frappe.model.can_read("Bank Transaction")) {
			if (!frappe.model.can_read("Bank Reconciliation Tool")) {
				return `<a href="/banking">${__("Bank Reconciliation")}</a>`;
			}
			const params = new URLSearchParams({ bank_account: data.bank_account, company: data.company });
			return `<a href="/desk/bank-reconciliation-tool?${frappe.utils.escape_html(params.toString())}">${__("Bank Reconciliation Tool")}</a>`;
		}
		return default_formatter(value, row, column, data);
	},
};
