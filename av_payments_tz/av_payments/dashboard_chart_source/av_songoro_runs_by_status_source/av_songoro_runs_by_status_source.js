frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["AV Songoro Runs by Status Source"] = {
	method: "av_payments_tz.providers.tcb_songoro.analytics.runs_by_status",
	filters: [],
};
