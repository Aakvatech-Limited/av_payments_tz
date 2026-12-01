from frappe.model.document import Document


class AVPaymentRoutingRule(Document):
    def validate(self):
        from av_payments_tz.core.configuration import validate_route

        validate_route(self)
