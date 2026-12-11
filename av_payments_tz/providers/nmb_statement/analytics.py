import frappe
from frappe.utils import add_days, now_datetime

from av_payments_tz.core.access import ADMIN, AUDITOR, OPERATOR, require_role
from av_payments_tz.providers.nmb_statement.settings import FILE


@frappe.whitelist()
def files_by_status():
    require_role(ADMIN, OPERATOR, AUDITOR)
    rows = frappe.get_list(
        FILE,
        fields=["status", {"COUNT": "*", "as": "total"}],
        filters={"creation": [">=", add_days(now_datetime().date(), -29)]},
        group_by="status",
        order_by="status asc",
        limit_page_length=0,
    )
    return {
        "labels": [row.status for row in rows],
        "datasets": [{"name": "Statement files", "values": [int(row.total) for row in rows]}],
    }
