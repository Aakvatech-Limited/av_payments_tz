frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["AV Collected TZS by Provider Source"] = {
	method: "av_payments_tz.core.analytics.collected_tzs_by_provider",
	filters: [],
};
