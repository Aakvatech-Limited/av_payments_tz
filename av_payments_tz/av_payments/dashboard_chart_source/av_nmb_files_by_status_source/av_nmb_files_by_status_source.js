frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["AV NMB Files by Status Source"] = {
	method: "av_payments_tz.providers.nmb_statement.analytics.files_by_status",
	filters: [],
};
