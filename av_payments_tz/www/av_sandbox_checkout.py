import frappe

no_cache = 1
sitemap = 0


def get_context(context):
    context.checkout_csrf_token = frappe.session.data.csrf_token or ""
