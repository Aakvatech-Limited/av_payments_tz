# TANQR-CORE-01: shared engine

Draft implementation of the ASCII TIPS-only merchant-presented profile. Based on Bank of Tanzania TANQR 2022 sections 5 and Annex 3. It intentionally rejects unimplemented network, fee, extension and Unicode templates rather than certifying arbitrary QR codes.

TCB CMS reference registration does not establish TANQR acquiring authorization. NMB statement feeds likewise do not authorize collections. Neither provider advertises Generate TANQR until its bank-issued mapping, approved merchant identifiers and reference semantics are confirmed. The shared service requires that capability and an adapter implementing `tanqr_instructions(transaction)`, returning the approved Merchant, bill reference and optional provider-generated payload. Return `None` explicitly to request local encoding. A supplied payload must be a valid dynamic QR matching the merchant, amount and reference. Empty or invalid payloads are rejected before an image or snapshot is created.

No accounting is performed by QR generation. Existing verified settlement and Payment Entry controls remain unchanged. AV Payments uses the QR library's pure Python PNG renderer and does not require Pillow for QR images.

## Current engineering boundary

The app now has company/provider/environment-scoped TANQR settings, immutable transaction snapshots, PNG rendering, authorized Sales Invoice / Payment Request / AV Payment Transaction actions, cancellation/expiry/amount rechecks, and permission-filtered operational analytics. The exact first-use flow is exercised on a disposable Frappe/ERPNext v16 site with a simulated acquiring adapter. No production adapter advertises TANQR and no bank-specific identifiers are shipped.

Still required before live use: bank-approved merchant/acquirer identifiers and tag mappings, provider adapter implementation, approved positive vectors, compatible-app scanning, sandbox settlement, Finance UAT and explicit production approval. POS Invoice and customer portal flows remain open because their collection and ownership contracts are not yet defined.

## Desk and print setup

Install or migrate on Frappe/ERPNext v16 with Python 3.14 and the declared QR rendering dependency. Assign AV Payments Administrator or Operator plus the required Company User Permission. Users opening TANQR from a Payment Request or Sales Invoice also need the standard ERPNext role that grants read access to that source, such as Accounts User. Configure the existing provider route and company Bank Account first. TANQR starts disabled. To save a configuration with **Enable TANQR**, select **TZS** and enable **Create Reference**. The provider must advertise **Generate TANQR** and implement the instructions contract. Enter the bank-issued acquirer ID, merchant ID, MCC, registered name, city and postal code. Clear **Enable TANQR** before removing **Create Reference** from the route. No production adapter currently does so; use a simulated adapter only on disposable test sites.

For a submitted Sales Invoice or inward Payment Request, first obtain an existing pending exact-amount AV collection. Open the source or its AV Payment Transaction. Form refresh checks whether you have access and whether the collection and provider route are eligible. This check skips provider calls and leaves the transaction untouched. When eligible, click **AV Payments > Show TANQR**. The first successful generation stores an immutable payload and generation timestamp on the transaction. Subsequent displays reuse it.

If the action is missing, check source read access, Company User Permission, the AV Payments role, and whether the source has exactly one visible pending collection. Check the transaction amount and expiry, the company Bank Account, provider capabilities, and the TANQR and global enablement settings. Refresh the form after resolving the issue.

On selection, the server rechecks source permissions, company, amount, status, expiry and route before rendering. No new payment reference or accounting entry is created. If a reference is cancelled or paid, discard previously printed copies; printed codes cannot be recalled.

If the server records an authenticated payment notification or a linked reconciliation row, **Show TANQR** and the print helper stop offering the code even while the collection is **Pending**. Keep the original snapshot for audit and follow the normal reconciliation workflow to verify the payment before preparing a Payment Entry. Discard any copies already shared or printed.

The AV Payments Workspace and Operations Dashboard show **AV TANQR Pending** and **AV TANQR by Status**. The card counts generated snapshots whose collection status is **Pending**, including those with evidence awaiting reconciliation. The chart groups snapshots generated in the last 30 days by the current transaction status, using `tanqr_generated_at` as its date basis. Both use normal AV Payment Transaction permissions and Company User Permissions; they are operational indicators, not proof of settlement.

For an authenticated print format, use:

```jinja
{% set qr = tanqr_print_image(doc.doctype, doc.name) %}
{% if qr %}<img src="{{ qr }}" width="180" height="180" alt="Payment QR">{% endif %}
```

This reads an existing snapshot only. Guest access is deliberately disabled; customer portal ownership and POS Invoice collection lifecycle are not implemented. Existing submitted POS invoices normally have no collectible outstanding amount; a dedicated pre-payment checkout contract is needed rather than fabricating receivables.

To disable safely, clear **Enable TANQR** on the provider configuration. Existing snapshots remain immutable for audit but the Desk action and print helper stop returning the QR. This does not cancel a provider reference or invalidate printed copies; follow the provider's approved cancellation process when available. Review the pending card and status chart for stale snapshots, and use the normal collection reconciliation and Payment Entry controls for verified settlement.

## Verify simultaneous display requests

On a disposable ERPNext v16 site with `allow_tests` enabled, run `bench --site <disposable-site> execute av_payments_tz.tests.smoke.verify_flow`. The simulated acquiring adapter exercises the Payment Request and AV Payment Transaction actions on separate database connections. Both should return the same QR while the adapter runs once and the stored payload and timestamp remain unchanged. Bank-side behavior and settlement require separate provider testing.
