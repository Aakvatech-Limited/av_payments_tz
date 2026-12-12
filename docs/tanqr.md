# TANQR-CORE-01: shared engine

Draft implementation of the ASCII TIPS-only merchant-presented profile. Based on Bank of Tanzania TANQR 2022 sections 5 and Annex 3. It intentionally rejects unimplemented network, fee, extension and Unicode templates rather than certifying arbitrary QR codes.

TCB CMS reference registration does not establish TANQR acquiring authorization. NMB statement feeds likewise do not authorize collections. Neither provider advertises Generate TANQR until its bank-issued mapping, approved merchant identifiers and reference semantics are confirmed. The shared service requires that capability and an adapter implementing tanqr_instructions(transaction), returning the approved Merchant, bill reference and optional provider-generated payload.

No accounting is performed by QR generation. Existing verified settlement and Payment Entry controls remain unchanged.

## Outstanding engineering and onboarding

Add scoped configuration, transactional immutable snapshots, approved provider adapter implementations, rendering and authorized ERPNext document actions, cancellation/expiry and amount rechecks, role-safe analytics and installed first-use tests. Do not enable production before bank acceptance. Run contract tests and disposable-site install/upgrade on Python 3.14 and Frappe/ERPNext v16.

## Desk and print setup

Install or migrate on Frappe/ERPNext v16 with Python 3.14 and the declared QR rendering dependency. Assign AV Payments Administrator or Operator and company grants. A provider must advertise Generate TANQR and implement the approved instructions contract before enabling TANQR on its existing configuration. No production adapter currently does so. Use a simulated adapter in isolated tests only.

For a submitted Sales Invoice or inward Payment Request, first obtain an existing pending exact-amount AV collection. Click AV Payments > Show TANQR on the source or transaction. The first successful generation stores an immutable payload and generation timestamp on the transaction; subsequent displays reuse it. The server rechecks source permissions, company, amount, status, expiry and route before rendering. No new payment reference or accounting entry is created. If a reference is cancelled or paid, discard previously printed copies; printed codes cannot be recalled.

For an authenticated print format, use:

```jinja
{% set qr = tanqr_print_image(doc.doctype, doc.name) %}
{% if qr %}<img src="{{ qr }}" width="180" height="180" alt="Payment QR">{% endif %}
```

This reads an existing snapshot only. Guest access is deliberately disabled; customer portal ownership and POS Invoice collection lifecycle are not implemented. Existing submitted POS invoices normally have no collectible outstanding amount; a dedicated pre-payment checkout contract is needed rather than fabricating receivables.

The enablement switch is the only new configuration input so far. Merchant mapping remains in the provider contract, not in arbitrary administrator-entered identifiers. No bank-specific acquiring calls have been invented. Existing payment transaction navigation and status-based analytics are reused at source level; QR-specific cards and charts and live role/first-use verification remain pending.
