from frappe.model.document import Document


class AVPaymentProviderConfiguration(Document):
    def validate(self):
        from av_payments_tz.core.configuration import validate_configuration

        validate_configuration(self)
