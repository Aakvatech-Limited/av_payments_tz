import frappe

from av_payments_tz.core.contracts import CANCEL, CREATE, RECONCILE


def install():
    if not frappe.db.exists("AV Payment Provider", "tcb_cms"):
        frappe.get_doc(
            {
                "doctype": "AV Payment Provider",
                "provider_code": "tcb_cms",
                "provider_name": "TCB CMS",
                "provider_type": "Bank",
                "adapter": "tcb_cms",
                "enabled": 1,
                "capabilities": "\n".join((CREATE, CANCEL, RECONCILE)),
            }
        ).insert(ignore_permissions=True)
