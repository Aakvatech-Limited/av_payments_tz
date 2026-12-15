import frappe
from frappe.model.document import Document


class AVPaymentTransaction(Document):
    def validate(self):
        previous = self.get_doc_before_save()
        if (
            previous
            and previous.tanqr_payload
            and (
                self.tanqr_payload != previous.tanqr_payload
                or self.tanqr_generated_at != previous.tanqr_generated_at
            )
        ):
            frappe.throw("The original TANQR snapshot cannot be changed.")
