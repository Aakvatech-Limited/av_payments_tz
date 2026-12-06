import frappe

from av_payments_tz.providers.selcom.adapter import Selcom
from av_payments_tz.providers.tcb_cms.adapter import TCBCMS

PROVIDER_CATALOG = {
    "tcb_cms": ("TCB CMS", "Bank"),
    "selcom": ("Selcom", "Aggregator"),
    "azampay": ("AzamPay", "Aggregator"),
}
ADAPTERS = {"tcb_cms": TCBCMS, "selcom": Selcom}


def adapter_for(configuration, *, require_enabled=True):
    provider = frappe.get_cached_doc("AV Payment Provider", configuration.provider)
    adapter = ADAPTERS.get(provider.adapter)
    if (
        adapter is None
        or provider.provider_code != provider.adapter
        or (require_enabled and not provider.enabled)
    ):
        frappe.throw("The configured payment adapter is unavailable.")
    return adapter(configuration)


def configured_operations(configuration):
    return set(filter(None, (configuration.enabled_operations or "").splitlines()))
