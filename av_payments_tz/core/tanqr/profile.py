"""Map approved company/provider configuration to the common merchant model."""

from av_payments_tz.core.contracts import ProviderError
from av_payments_tz.core.tanqr.codec import Merchant


def configured_merchant(configuration):
    merchant = Merchant(
        configuration.tanqr_acquirer_id or "",
        configuration.tanqr_merchant_id or "",
        configuration.tanqr_merchant_name or "",
        configuration.tanqr_city or "",
        configuration.tanqr_mcc or "",
        configuration.tanqr_postal_code or "",
    )
    try:
        merchant.validate()
    except ValueError:
        raise ProviderError("tanqr_invalid_merchant_configuration") from None
    return merchant
