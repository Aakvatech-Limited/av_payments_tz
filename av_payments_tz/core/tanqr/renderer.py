"""Render validated payment instructions without an external QR service."""

from base64 import b64encode
from io import BytesIO

from av_payments_tz.core.tanqr.codec import decode


def png_data_uri(payload):
    decode(payload)
    import qrcode
    from qrcode.image.pure import PyPNGImage

    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=4)
    qr.add_data(payload)
    qr.make(fit=True)
    stream = BytesIO()
    qr.make_image(image_factory=PyPNGImage).save(stream)
    return "data:image/png;base64," + b64encode(stream.getvalue()).decode("ascii")
