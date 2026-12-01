import frappe

ADMIN = "AV Payments Administrator"
OPERATOR = "AV Payments Operator"
AUDITOR = "AV Payments Auditor"


def can_open_app():
    return frappe.session.user == "Administrator" or bool(
        {ADMIN, OPERATOR, AUDITOR} & set(frappe.get_roles())
    )


def company_names(user):
    from frappe.permissions import get_user_permissions

    permissions = get_user_permissions(user).get("Company", [])
    # A grant limited to another DocType does not authorize payment operations.
    return sorted({entry["doc"] for entry in permissions if not entry.get("applicable_for")})


def conditions(user=None, doctype=None):
    user = user or frappe.session.user
    if user == "Administrator":
        return ""
    companies = company_names(user)
    if not companies:
        return "1 = 0"
    field = f"`tab{doctype}`.`company`" if doctype else "company"
    return f"{field} in ({', '.join(frappe.db.escape(company) for company in companies)})"


def has_company_permission(doc, user=None, ptype=None):
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    companies = company_names(user)
    return doc.company in companies


def require_role(*allowed):
    if frappe.session.user != "Administrator" and not set(allowed).intersection(frappe.get_roles()):
        frappe.throw("You do not have access to this payment operation.", frappe.PermissionError)


def require_company(company):
    companies = company_names(frappe.session.user) if frappe.session.user != "Administrator" else []
    if (frappe.session.user != "Administrator" and company not in companies) or not frappe.has_permission(
        "Company", "select", doc=company
    ):
        frappe.throw("You do not have access to this company.", frappe.PermissionError)
