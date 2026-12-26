import re

import frappe

from av_payments_tz.core.access import require_company
from av_payments_tz.core.contracts import CREATE, TANQR, WORKER_OPERATIONS, Adapter, ProviderError, money
from av_payments_tz.core.lifecycle import key
from av_payments_tz.core.registry import ADAPTERS, PROVIDER_CATALOG, adapter_for, configured_operations

CONFIG = "AV Payment Provider Configuration"
RULE = "AV Payment Routing Rule"
SETTINGS = "AV Payments Settings"
TRANSACTION = "AV Payment Transaction"
RUN = "AV Payment Reconciliation Run"
ITEM = "AV Payment Reconciliation Item"
ATTEMPT = "AV Payment Attempt"
EVENT = "AV Payment Event"


def validate_settings(doc):
    for field, low, high in (
        ("max_attempts", 1, 10),
        ("retry_base_seconds", 30, 3600),
        ("circuit_threshold", 1, 100),
        ("redact_after_days", 7, 3650),
    ):
        if not low <= doc.get(field) <= high:
            frappe.throw(f"{doc.meta.get_label(field)} must be between {low} and {high}.")
    if doc.environment == "Production" and not doc.allow_production:
        frappe.throw("Allow Production is required to select the Production environment.")
    if doc.alert_email:
        from frappe.utils import validate_email_address

        validate_email_address(doc.alert_email, throw=True)


def validate_provider(doc):
    adapter = ADAPTERS.get(doc.adapter)
    if doc.provider_code != doc.adapter or doc.adapter not in PROVIDER_CATALOG:
        frappe.throw("Select a registered payment provider.")
    if not adapter and doc.enabled:
        frappe.throw("Provider activation requires a verified adapter.")
    doc.capabilities = "\n".join(sorted(adapter.capabilities)) if adapter else ""


def validate_configuration(doc):
    require_company(doc.company)
    operations = configured_operations(doc)
    if doc.get("tanqr_enabled"):
        candidate = ADAPTERS.get(doc.provider)
        if (
            not candidate
            or TANQR not in candidate.capabilities
            or candidate.tanqr_instructions is Adapter.tanqr_instructions
        ):
            frappe.throw("This provider has no verified TANQR acquiring capability.")
        if doc.currency != "TZS" or CREATE not in operations:
            frappe.throw("TANQR requires a TZS route with Create Reference enabled.")
        from av_payments_tz.core.tanqr.profile import configured_merchant

        try:
            configured_merchant(doc)
        except ProviderError as error:
            frappe.throw(f"Invalid TANQR configuration ({error.code}).")

    channels = (doc.payment_channels or "").splitlines()
    if any(not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", channel) for channel in channels):
        frappe.throw("Use lowercase channel codes, one per line.")
    if len(channels) != len(set(channels)):
        frappe.throw("Payment channels must be unique.")
    try:
        minimum = money(doc.minimum_amount or 0, positive=False)
        maximum = money(doc.maximum_amount or 0, positive=False)
    except ValueError:
        frappe.throw("Invalid collection amount limits.")
    if maximum and minimum > maximum:
        frappe.throw("Minimum amount must not exceed maximum amount.")
    bank = frappe.get_doc("Bank Account", doc.bank_account)
    bank.check_permission("read")
    if bank.company != doc.company or not bank.is_company_account or not bank.account or bank.disabled:
        frappe.throw("Select an active company-owned Bank Account with a ledger account.")
    account = frappe.get_doc("Account", bank.account)
    if account.company != doc.company or account.account_currency != doc.currency or account.is_group:
        frappe.throw("The bank ledger account must match the company and currency.")
    from av_payments_tz.core.tanqr.settlement import validate_mapping

    destination = None
    if doc.get("tanqr_sweep_bank_account"):
        target = frappe.get_doc("Bank Account", doc.tanqr_sweep_bank_account)
        target.check_permission("read")
        if not target.is_company_account or target.disabled or not target.account:
            frappe.throw("Select an active company-owned settlement Bank Account.")
        ledger = frappe.get_doc("Account", target.account)
        if ledger.company != target.company or ledger.is_group:
            frappe.throw("Invalid settlement ledger account.")
        destination = (target.name, ledger.name, target.company, ledger.account_currency)
    try:
        validate_mapping(
            doc.get("tanqr_settlement_mode") or "Direct",
            (bank.name, account.name, doc.company, doc.currency),
            destination,
            doc.company,
            doc.currency,
        )
    except ProviderError as error:
        frappe.throw(f"Invalid TANQR settlement mapping ({error.code}).")

    payment_mode = frappe.get_doc("Mode of Payment", doc.mode_of_payment)
    payment_mode.check_permission("read")
    if not payment_mode.enabled or not any(
        entry.company == doc.company and entry.default_account == bank.account
        for entry in payment_mode.accounts
    ):
        frappe.throw("Mode of Payment must map to this bank ledger account for the company.")

    previous = doc.get_doc_before_save()
    used = previous and (
        frappe.db.exists(TRANSACTION, {"configuration": doc.name})
        or frappe.db.exists(RUN, {"configuration": doc.name})
    )
    if used:
        for field in ("tanqr_settlement_mode", "tanqr_sweep_bank_account"):
            default = "Direct" if field == "tanqr_settlement_mode" else ""
            if (doc.get(field) or default) != (previous.get(field) or default):
                frappe.throw("Create a new configuration to change a used settlement mapping.")
        for field in ("company", "provider", "environment", "bank_account", "mode_of_payment", "currency"):
            if doc.get(field) != previous.get(field):
                frappe.throw(
                    "Create a new configuration to change the identity or ledger mapping of a used route."
                )

    if doc.provider == "azampay":
        if doc.enabled or doc.receive_notifications:
            frappe.throw("AzamPay is available for merchant onboarding only.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", doc.merchant_id or ""):
            frappe.throw("Enter the merchant identifier issued by AzamPay.")
        doc.enabled_operations = ""
        return
    adapter = adapter_for(doc, require_enabled=False)
    if (
        (doc.enabled or doc.provider == "tcb_cms") and not operations
    ) or not operations <= adapter.capabilities & WORKER_OPERATIONS:
        frappe.throw("Select operations supported by the provider adapter.")
    if doc.receive_notifications:
        if not adapter.supports_notification or CREATE not in operations:
            frappe.throw("This route cannot receive payment notifications.")
        for field in ("callback_token", "previous_callback_token"):
            token = doc.get_password(field, raise_exception=False)
            if (field == "callback_token" or token) and not re.fullmatch(
                r"[A-Za-z0-9_-]{32,128}", token or ""
            ):
                frappe.throw("Callback secrets must contain 32–128 URL-safe characters.")
        if bool(doc.get_password("previous_callback_token", raise_exception=False)) != bool(
            doc.previous_token_valid_until
        ):
            frappe.throw("Set the previous callback token and its expiry together.")
    if doc.enabled or used:
        try:
            adapter.validate_configuration(previous=previous if used else None)
            doc.profile_key = key(doc.provider, doc.environment, adapter.profile_identity())
        except ProviderError as error:
            frappe.throw(f"Invalid provider configuration ({error.code}).")
    else:
        doc.profile_key = None


def validate_route(doc):
    require_company(doc.company)
    configuration = frappe.get_doc(CONFIG, doc.configuration)
    configuration.check_permission("read")
    if configuration.company != doc.company or doc.operation not in configured_operations(configuration):
        frappe.throw("The route company and operation must match the provider configuration.")
    if doc.payment_channel and doc.payment_channel not in (configuration.payment_channels or "").splitlines():
        frappe.throw("The channel must be enabled on the provider configuration.")
    if doc.currency and doc.currency != configuration.currency:
        frappe.throw("The route currency must match the provider configuration.")
    identity = (doc.company, doc.operation, doc.configuration)
    if doc.payment_channel or doc.currency:
        # Retain unscoped keys so existing TCB rules can be saved without migration.
        identity += (doc.payment_channel or "", doc.currency or "")
    doc.route_key = key(*identity)


def settings_for_work():
    settings = frappe.get_single(SETTINGS)
    if not settings.enabled or (settings.environment == "Production" and not settings.allow_production):
        raise ProviderError("payments_disabled")
    return settings


def active_adapter(configuration, operation, settings):
    if not configuration.enabled or configuration.environment != settings.environment:
        raise ProviderError("configuration_disabled_or_wrong_environment")
    if operation not in configured_operations(configuration):
        raise ProviderError("operation_not_enabled")
    try:
        adapter = adapter_for(configuration)
    except frappe.ValidationError:
        raise ProviderError("provider_unavailable") from None
    if operation not in adapter.capabilities or operation not in WORKER_OPERATIONS:
        raise ProviderError("unsupported_operation")
    adapter.validate_configuration()
    return adapter


def route(company, operation, *, channel=None, currency=None, amount=None):
    settings = settings_for_work()
    configs = frappe.get_all(
        CONFIG,
        filters={
            "company": company,
            "enabled": 1,
            "environment": settings.environment,
        },
        fields=[
            "name",
            "enabled_operations",
            "routing_priority",
            "currency",
            "payment_channels",
            "minimum_amount",
            "maximum_amount",
        ],
    )
    rules = frappe.get_all(
        RULE,
        filters={"company": company, "operation": operation, "enabled": 1},
        fields=["configuration", "priority", "payment_channel", "currency"],
    )
    priorities = {}
    for rule in rules:
        if (rule.payment_channel and rule.payment_channel != channel) or (
            rule.currency and rule.currency != currency
        ):
            continue
        # For each merchant choose its most specific rule, then its lowest priority number.
        specificity = bool(rule.payment_channel) + bool(rule.currency)
        rank = (-specificity, rule.priority)
        if rule.configuration not in priorities or rank < priorities[rule.configuration]:
            priorities[rule.configuration] = rank
    ranked = sorted(
        (priorities[row.name][1] if rules else row.routing_priority, row.name)
        for row in configs
        if operation in (row.enabled_operations or "").splitlines()
        and (not rules or row.name in priorities)
        and (not currency or row.currency == currency)
        and (channel in row.payment_channels.splitlines() if row.payment_channels else not channel)
        and (amount is None or eligible_amount(row, amount))
    )
    if not ranked:
        raise ProviderError("no_route")
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        raise ProviderError("ambiguous_route")
    configuration = frappe.get_doc(CONFIG, ranked[0][1])
    return configuration, active_adapter(configuration, operation, settings)


def eligible_amount(configuration, amount):
    value = money(amount)
    minimum = money(configuration.minimum_amount or 0, positive=False)
    maximum = money(configuration.maximum_amount or 0, positive=False)
    return value >= minimum and (not maximum or value <= maximum)
