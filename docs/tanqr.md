# TANQR-CORE-01: shared engine

Draft implementation of the ASCII TIPS-only merchant-presented profile. Based on Bank of Tanzania TANQR 2022 sections 5 and Annex 3. It intentionally rejects unimplemented network, fee, extension and Unicode templates rather than certifying arbitrary QR codes.

TCB CMS reference registration does not establish TANQR acquiring authorization. NMB statement feeds likewise do not authorize collections. Neither provider advertises Generate TANQR until its bank-issued mapping, approved merchant identifiers and reference semantics are confirmed. The shared service requires that capability and an adapter implementing tanqr_instructions(transaction), returning the approved Merchant, bill reference and optional provider-generated payload.

No accounting is performed by QR generation. Existing verified settlement and Payment Entry controls remain unchanged.

## Outstanding engineering and onboarding

Add scoped configuration, transactional immutable snapshots, approved provider adapter implementations, rendering and authorized ERPNext document actions, cancellation/expiry and amount rechecks, role-safe analytics and installed first-use tests. Do not enable production before bank acceptance. Run contract tests and disposable-site install/upgrade on Python 3.14 and Frappe/ERPNext v16.
