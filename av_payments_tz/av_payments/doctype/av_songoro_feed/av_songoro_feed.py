import frappe
from frappe.model.document import Document

from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.providers.tcb_songoro.settings import validate_feed


class AVSongoroFeed(Document):
    def validate(self):
        try:
            validate_feed(self)
        except ProviderError as exc:
            frappe.throw(f"Songoro setup: {exc.code}")
