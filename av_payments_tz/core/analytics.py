"""Uncached aggregates so chart data cannot cross user or company boundaries."""

import frappe
from frappe.utils import add_days, getdate

from av_payments_tz.core.access import ADMIN, AUDITOR, OPERATOR, require_role
from av_payments_tz.core.configuration import TRANSACTION


def recent_groups(date_field, group, operation, value, filters=None):
    require_role(ADMIN, OPERATOR, AUDITOR)
    filters = {
        **(filters or {}),
        date_field: [">=", add_days(getdate(), -29)],
        "direction": "Inbound",
    }
    return frappe.get_list(
        TRANSACTION,
        fields=[group, {operation: value, "as": "total"}],
        filters=filters,
        group_by=group,
        order_by=f"{group} asc",
        limit_page_length=0,
    )


@frappe.whitelist()
def collections_by_status():
    rows = recent_groups("creation", "status", "COUNT", "*")
    return {
        "labels": [row.status for row in rows],
        "datasets": [{"name": "Collections", "values": [int(row.total) for row in rows]}],
    }


@frappe.whitelist()
def collected_tzs_by_provider():
    rows = recent_groups(
        "completed_at",
        "provider",
        "SUM",
        "settled_amount",
        {"status": "Succeeded", "reconciliation_status": "Reconciled", "currency": "TZS"},
    )
    return {
        "labels": [row.provider for row in rows],
        "datasets": [{"name": "TZS", "values": [float(row.total) for row in rows]}],
    }


@frappe.whitelist()
def tanqr_by_status():
    rows = recent_groups("tanqr_generated_at", "status", "COUNT", "*")
    return {
        "labels": [row.status for row in rows],
        "datasets": [{"name": "QR snapshots (last 30 days)", "values": [int(row.total) for row in rows]}],
    }
