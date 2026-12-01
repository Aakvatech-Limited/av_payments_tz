from frappe.model.document import Document


class AVPaymentProvider(Document):
    def validate(self):
        from av_payments_tz.core.configuration import validate_provider

        validate_provider(self)
