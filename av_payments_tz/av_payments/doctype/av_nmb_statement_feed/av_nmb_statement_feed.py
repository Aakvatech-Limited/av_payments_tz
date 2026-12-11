import frappe
from frappe.model.document import Document

from av_payments_tz.core.access import require_company
from av_payments_tz.providers.nmb_statement.settings import validate_feed
from av_payments_tz.providers.nmb_statement.transport import FeedError


class AVNMBStatementFeed(Document):
    def validate(self):
        require_company(self.company)
        try:
            validate_feed(self)
        except FeedError as error:
            frappe.throw(error.code.replace("_", " ").capitalize() + ".")
