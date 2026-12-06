import frappe

from av_payments_tz.core.registry import PROVIDER_CATALOG


def install():
    for code, (name, category) in PROVIDER_CATALOG.items():
        if not frappe.db.exists("AV Payment Provider", code):
            frappe.get_doc(
                {
                    "doctype": "AV Payment Provider",
                    "provider_code": code,
                    "provider_name": name,
                    "provider_type": category,
                    "adapter": code,
                    "enabled": code == "tcb_cms",
                }
            ).insert(ignore_permissions=True)
