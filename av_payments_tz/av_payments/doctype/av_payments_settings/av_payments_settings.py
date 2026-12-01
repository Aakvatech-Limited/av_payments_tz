from frappe.model.document import Document


class AVPaymentsSettings(Document):
    def validate(self):
        from av_payments_tz.core.configuration import validate_settings

        validate_settings(self)
