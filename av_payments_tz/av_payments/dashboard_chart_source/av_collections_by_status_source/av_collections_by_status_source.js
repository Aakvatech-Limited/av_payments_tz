frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["AV Collections by Status Source"] = {
	method: "av_payments_tz.core.analytics.collections_by_status",
	filters: [],
};
