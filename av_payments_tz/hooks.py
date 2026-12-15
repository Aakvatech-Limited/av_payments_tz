app_name = "av_payments_tz"
app_title = "AV Payments TZ"
app_publisher = "Aakvatech Limited"
app_description = "Tanzanian payment integrations for ERPNext"
app_email = "info@aakvatech.com"
required_apps = ["erpnext"]

fixtures = [
    {
        "dt": "Role",
        "filters": [
            [
                "name",
                "in",
                [
                    "AV Payments Administrator",
                    "AV Payments Operator",
                    "AV Payments Auditor",
                ],
            ]
        ],
    }
]
after_install = "av_payments_tz.core.setup.install"
after_migrate = "av_payments_tz.core.setup.install"
add_to_apps_screen = [
    {
        "name": app_name,
        "title": app_title,
        "route": "/desk/av-payments",
        "has_permission": "av_payments_tz.core.access.can_open_app",
    }
]

_company_records = (
    "AV Payment Provider Configuration",
    "AV Payment Routing Rule",
    "AV Payment Transaction",
    "AV Supplier Disbursement",
    "AV Payment Attempt",
    "AV Payment Event",
    "AV Payment Reconciliation Run",
    "AV Payment Reconciliation Item",
    "AV NMB Statement Feed",
    "AV NMB Statement File",
    "AV NMB Statement Receipt",
    "AV NMB Statement Line",
    "AV Songoro Feed",
    "AV Songoro Statement Run",
    "AV Songoro Imported Line",
)
permission_query_conditions = dict.fromkeys(_company_records, "av_payments_tz.core.access.conditions")
has_permission = dict.fromkeys(_company_records, "av_payments_tz.core.access.has_company_permission")

scheduler_events = {
    "cron": {
        "*/5 * * * *": [
            "av_payments_tz.core.jobs.dispatch",
            "av_payments_tz.providers.nmb_statement.jobs.dispatch",
            "av_payments_tz.providers.tcb_songoro.jobs.dispatch",
        ],
    },
    "daily": ["av_payments_tz.core.jobs.expire_and_redact"],
}

doc_events = {
    "Bank Transaction": {
        "before_submit": "av_payments_tz.providers.tcb_songoro.reconciliation.guard_native_allocation",
        "before_update_after_submit": "av_payments_tz.providers.tcb_songoro.reconciliation.guard_native_allocation",
    },
    "Payment Entry": {"on_cancel": "av_payments_tz.core.reconciliation.payment_entry_cancelled"},
    "Payment Request": {"before_cancel": "av_payments_tz.core.payment_request.guard_cancel"},
}
doctype_js = {
    "Payment Request": ["public/js/payment_request.js", "public/js/tanqr.js"],
    "Sales Invoice": "public/js/tanqr.js",
    "AV Payment Transaction": "public/js/tanqr.js",
}
jinja = {"methods": ["av_payments_tz.core.tanqr.desk.tanqr_print_image"]}

