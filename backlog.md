# AV Payments Tanzania - Development Backlog

**App:** `av_payments_tz`  
**ERP framework:** Frappe / ERPNext v16  
**Development branch:** `version-16-hotfix`  
**Production branch:** `version-16` (future controlled promotion; no direct feature PRs)  
**Initial provider integrations:** **TCB CMS, Selcom (including Selcom Pesa), AzamPay (including AzamPesa)**  
**Last updated:** 2026-12-15
**Status convention:** `[x]` implemented with repository or test evidence; `[ ]` open. Verification requiring a live site or the bank is tracked explicitly below.

## 1. Product boundary and design decisions

- One installable Frappe app named `av_payments_tz` hosts Tanzanian bank integrations. TCB CMS is the existing baseline; sections 12–18 define the approved expanded planning scope.
- A **provider-neutral shared core** owns administration, configuration, provider registry, routing, security controls, audit, canonical payment lifecycle, reconciliation coordination, operations UI, and ERPNext integration contracts.
- Each provider gets a **self-contained module/package within the app**. **TCB CMS is the first module.** Any future bank integration can use an additional package in the same app. Split a provider into an independent app only if deployment, ownership or dependency isolation later requires it.
- Do not put TCB-specific endpoints, payload fields, tokens, mapping logic or status codes in the shared core.
- Keep `csf_tz` focused on Tanzania-wide statutory/localization concerns. Integration with `csf_tz` must be optional and explicit; avoid dependency cycles or duplicated DocTypes/hooks.
- ERPNext remains the accounting system of record. Do not silently create or submit Payment Entries on unverified messages; apply explicit permissions, company isolation and configured matching/posting policies.
- Provider API details, payment directions, authentication mechanisms and callbacks must be validated against the TCB CMS API specification before implementation. No API contract is assumed by this planning document.

## 2. Implemented module layout

```text
av_payments_tz/
  av_payments_tz/
    av_payments/              # Frappe DocTypes, Desk navigation and analytics
    core/                     # adapter contract, routing, queues, access and reconciliation
    providers/tcb_cms/        # TCB CMS wire contract and configuration
    tests/                    # contract and disposable-site checks
  docs/tcb-cms.md
  backlog.md
```

## 3. Phase 0 - App foundation and governance

- [x] Initialize repository with README.
- [x] Create `version-16-hotfix` development branch.
- [x] Create initial architecture and execution backlog.
- [x] Generate/verify valid Frappe v16 installable app scaffold (`hooks.py`, `modules.txt`, `pyproject.toml`, package layout, install metadata).
- [x] Document supported Frappe/ERPNext versions and dependency policy.
- [x] Reviewed Aakvatech `frappe-maintenance` rules. Added repository CI for contract tests, lint, dependency auditing, raw-SQL checks, conventional commits and an ERPNext site lifecycle. AV Payments TZ is outside the current central CI enrollment list.
- [x] Establish contributor instructions, changelog/versioning and release process.
- [ ] Initialize production `version-16` at the first approved promotion. The branch and promotion policy are documented in CONTRIBUTING.md.
- [x] Added a disposable-site CI job and smoke checks for install, migrate, uninstall, disable and company permissions. See verification status below.

## 4. Phase 1 - Shared core (`av_payments_tz`)

### 4.1 Administration and settings

- [x] Create a central **AV Payments Settings** Single DocType for global feature flags, operational defaults, safe retry limits and retention settings.
- [x] Create an **AV Payment Provider** registry: provider code, type (bank/MNO), active flag, adapter path/identifier, capabilities, and optional supported operations.
- [x] Create **AV Payment Provider Configuration** scoped by company and provider: enabled operations, bank account/payment mode mapping, environment (sandbox/production), routing priority, callback settings and capability overrides.
- [x] Keep provider secrets in Frappe Password/secure secret storage, not plaintext fields, logs or fixtures.
- [x] Define provider credentials segregation, rotation and environment switching.
- [x] Create an administration Workspace and role permissions for payment administrators versus operators/auditors.

### 4.2 Shared payment model

- [x] Define canonical **AV Payment Transaction** (external references, direction, purpose, amount/currency, company, provider, lifecycle state, related ERPNext document, time stamps).
- [x] Define **AV Payment Attempt / Request Log** with sanitized payload excerpts, trace IDs, retries and outcome. Decide child table vs separate DocType based on lifecycle and volume.
- [x] Define **AV Payment Event** for inbound callbacks/poll results with durable event IDs and redacted content.
- [x] Define **AV Payment Routing Rule** for company, provider, operation and priority; detect ambiguous and unavailable routes.
- [x] Define **AV Payment Reconciliation Run / Item** for matching external settlements against transactions and ERPNext entries.
- [x] Define explicit state transitions: created -> queued -> submitted -> pending -> succeeded/failed/expired, plus reconciliation and reversal handling. Confirm provider-specific mapping.
- [x] Specify idempotency keys and unique constraints for outgoing requests, callbacks, retries and ERPNext postings.
- [x] Define currencies, amount precision, timezone, company boundaries and correlation IDs.

### 4.3 Provider-neutral services

- [x] Define adapter contract (capabilities, authenticate/sign, initiate, query status, parse webhook, normalize errors, reconcile), with unsupported operations explicitly signaled.
- [x] Implement provider registry and adapter resolver.
- [x] Implement deterministic routing with explicit configuration errors and no silent fallback.
- [x] Implement queue scheduling, bounded exponential retries, timeouts, circuit-breaking policy and operator reprocessing.
- [x] Implement webhook gateway with signature/auth verification, replay protection, event deduplication and rapid acknowledgment.
- [x] Implement sanitized structured logging, immutable operational audit trail and alert thresholds.
- [x] Implement company-aware permissions and validation at every API/service boundary.
- [x] Implement reconciliation framework and exception workflow without automatic accounting write-offs.
- [x] Add operational dashboards for queues, failures, pending confirmations and unreconciled transactions using verified permission-safe data.
- [x] Map ERPNext Bank Account, Mode of Payment, Payment Entry, Sales Invoice and relevant reference documents only where applicable and confirmed.
- [x] Keep provider adapters testable with fixtures/mocks and no live secrets.

### 4.4 Navigation, analytics and operational UX

- [x] Apps/Desktop entry, Dock, module Sidebar and standard Workspace covering Setup, Operations, Exceptions and Reports.
- [x] Number Cards for permission-filtered pending, failed and unreconciled counts; display counts as numbers, amounts in correct currency.
- [x] Dashboard Charts / Sources with defined date basis and aggregation (volumes and amounts by provider/status).
- [x] Standard Dashboard and embedded Workspace visualization, with verified links and per-role access.
- [x] Verified Apps screen, Dock, Sidebar, Workspace, Number Cards, both charts and the Operations Dashboard in the browser as a payment administrator, operator and auditor.

## 5. Phase 2 - First provider: TCB CMS

**Scope:** Implement Tanzania Commercial Bank CMS as the first bank-specific adapter under `providers/tcb_cms`, using the supplied TCB CMS integration specification as the source of truth after it is reviewed and the exact contract is confirmed.

### 5.1 API contract discovery

- [x] Inventory TCB CMS API endpoints, API versions, methods, request/response schemas, authentication, signing, certificate requirements, callback mechanisms and status semantics.
- [x] Confirm supported inbound collections, outbound payments, account statements/status inquiries, bulk uploads and transfers **only if** the specification supports them.
- [ ] Obtain bank-approved test URLs and credentials. Confirm account identifiers, the reference/expiry wire format, notification authentication/registration and any rate or network restrictions.
- [x] Define field-level mappings between TCB CMS messages, canonical transactions and ERPNext documents.
- [ ] Confirm TCB settlement timing, fee and reversal handling, and bank-side duplicate, partial and failure behavior in UAT.

### 5.2 TCB CMS adapter implementation

- [x] Implement TCB-specific configuration as an extension/child of shared provider configuration, with no duplicate global settings.
- [x] Implemented the documented HTTPS and partner-credential transport and encrypted credential rotation. Notification ingress requires a trusted authenticated forwarder. Bank approval of that route remains open.
- [x] Implement HTTP transport, timeouts, error mapping, status normalization and correlation metadata.
- [x] Implement TCB callback/polling handlers **only for verified endpoints**, delegating generic verification/deduplication to the core.
- [x] Implement the first prioritized TCB business operation after API-capability confirmation.
- [x] Implement TCB reconciliation/statement mapping if exposed by the bank's approved API or file format.
- [x] Added sanitized contract examples in transport tests and an ERPNext smoke flow with mock bank replies.
- [ ] Run sandbox end-to-end tests, negative tests, reconciliation tests and accounting/UAT sign-off before enabling production.

### 5.3 Operational readiness

- [x] Prepare the [TCB onboarding, UAT and sign-off run sheet](docs/tcb-cms-uat.md).
- [x] Verify ERPNext receipt posting, idempotent linking, cancellation and GL reversal on a disposable site with simulated bank replies.
- [x] Verify callback conflict and wrong-account rejection, exact-amount mismatch review, and preservation of the original settlement when a bank row changes.

- [x] TCB setup instructions, permissions, credential handling and troubleshooting notes.
- [x] TCB-specific drilldowns linked from common operations dashboards (no duplicated global dashboards).
- [x] Added callback token checks, event and settlement deduplication, company scoping, bounded retry and controlled review/reprocessing. Repository test evidence is distinct from bank verification.
- [ ] Obtain bank and accounting sign-off. Unsupported operations are documented in `docs/tcb-cms.md`.

## 6. Future provider scope

- [x] Establish adapter onboarding checklist and compatibility/contract tests.
- Superseded by sections 12–18: Selcom and AzamPay are next; direct MNO and bank adapters follow according to approved contracts.
- [x] Keep each provider's configuration, payloads, signing, errors and reconciliation format isolated.
- [x] Review shared-core changes for backward compatibility with existing providers before merge.

## 7. Historical execution order / TCB PR batches

| Batch | Target | Deliverable | Status |
| --- | --- | --- | --- |
| P0 | App foundation | Frappe scaffold, CI, migration/install tests, module structure | Installed, migrated and uninstalled on a disposable site |
| C1 | Shared core | Provider registry, global configuration, roles, secure credentials | Implemented |
| C2 | Shared core | Canonical transaction/event/attempt model and adapter interface | Implemented |
| C3 | Shared core | Routing, webhook security, retries, auditing, reconciliation | Implemented; bank ingress validation open |
| C4 | Shared core | Admin navigation, Workspace, operational analytics and dashboard | Imported and verified in Desk under all three payment roles |
| T1 | TCB CMS | Specification review, API matrix and field mappings | Documented; bank contract clarifications open |
| T2 | TCB CMS | Credentials, transport, reference registration and cancellation | Implemented against v0.6 |
| T3 | TCB CMS | Notification intake, reconciliation and exception management | Implemented against v0.6 |
| T4 | TCB CMS | Tests, sandbox UAT, docs, release readiness | Contract tests pass; bank and accounting UAT open |

## 8. Definition of Done for feature PRs

Each implemented feature PR must state:
- Business requirement and actual Frappe DocTypes/fields/permissions impacted.
- Relevant navigation coverage: Desktop, Dock, Sidebar, Workspace.
- Operational analytics coverage: Number Cards, Dashboard Charts/Sources and Dashboard, or evidence that verified existing artifacts are reused.
- Tests and commands performed; CI status; import/migrate verification; role/company isolation.
- Migration/backward-compatibility plan and any known gaps.
- Security review: secrets, callbacks, TLS, idempotency, audit logging and posting authorization.
- Concrete evidence of sandbox/UAT behavior; mark untested portions pending.
- PR targets `version-16-hotfix` from a focused feature branch. Never send a new feature PR directly into `version-16`.

## 9. Historical verification and remaining gates

- Contract tests cover the register, cancel, reconcile and notification payloads, TLS and hostname configuration, timeout classification, amount precision and state transitions.
- On a disposable Frappe 16.62.0 / ERPNext 16.61.0 site, verified fresh install, migration, disable, company isolation, duplicate notification handling, deduplicated partial settlements, cancellation and uninstall. The bank responses in this test were simulated.
- Verified role-based navigation and rendered Number Cards, charts and Dashboard in both Frappe chart modes on the disposable site. A real HTTP request with invalid callback credentials returned `401`.
- The GitHub contract checks and the ERPNext install, migrate and uninstall job passed on the implementation commit. [CI results](https://github.com/Aakvatech-Limited/av_payments_tz/actions/runs/46711377150)
- TCB CMS v0.6 supplies no sandbox URL or bank-side callback signing scheme. Bank-approved credentials and notification ingress, bank UAT, and accounting sign-off remain open. Global processing starts disabled.
- The production branch will be initialized at the first approved release promotion.

## 10. Reconciliation operator enhancements (2026-12-04)

- [x] REQ-REC-01: Preview saved provider configuration for a 1–31 day period without importing settlements or posting accounting entries; administrator/company access only; account-filtered totals and up to 100 normalized rows; elapsed time and safe provider error code.
- [x] REQ-REC-02: Retry existing queued or failed run through an administrator-only action; preserve cumulative attempt numbering, existing attempt records, circuit breaker and worker row locking; enqueue after commit.
- [ ] REQ-REC-03: Verify both actions on disposable site and production-approved TCB connectivity. PR #8 adds simulated-bank coverage for denied roles and companies, duplicate and conflicting rows, a transport error, retry job deduplication and attempt numbering. The parallel-worker case passed in PR #9. Production-approved connectivity remains open. Preview exposes normalized results and elapsed time only.

## 11. TCB connection settings and diagnostics

- [x] REQ-REC-04: Configurable connection/read timeout defaults of 15/60 seconds, bounded validation, diagnostic flags, and legacy zero fallback.
- [x] REQ-REC-05: Safe diagnostic metadata on worker and preview attempts; no raw URLs, credentials or bank payloads. Preserve mandatory worker audit and circuit breaker.
- [x] REQ-REC-06: Show API host, profile ID, prefix and timeout settings in the TCB child grid; exclude password fields.
- [ ] Verify clean install, upgrade, browser grid rendering and live connectivity. Transport unit tests pass on Python 3.14. PR #8 adds an installed metadata check for visible fields and excluded passwords; optional preview audit entries are isolated from the worker circuit breaker.


## 12. Expanded architecture and scope (2026-12-05)

This section supersedes earlier TCB-only scope restrictions, not completed TCB evidence. All new requirements below are open unless explicitly evidenced. This file remains the single source of truth; update each requirement with PR, commit, tests, UAT and limitations. No provider entitlement or live payment success is inferred from public documentation.

### Decisions
- One installable AV Payments TZ app; independent provider packages and shared services. ERPNext is the accounting system of record; no direct GL inserts.
- Phase 1 requires Frappe and ERPNext v16 only. Do not require frappe/payments or bwh_payments. Use provider-hosted checkout and secure AV payment instructions as feasible; integrate standard ERPNext Payment Request without assuming optional gateway fields exist.
- Prefer BWH Payments for later checkout/refund interoperability, subject to runtime and upstream contract validation. Legacy frappe/payments is an optional compatibility candidate only. No fork; do not claim official replacement. BWH Python >=3.14 and Stripe SDK conflict with legacy Payments require bench-level compatibility tests.
- Provider is the contracted API processor; channel is the underlying payment rail. Selcom Pesa and AzamPesa are channels under Selcom and AzamPay initially; direct adapters only when separately documented and contracted. Direct M-Pesa Tanzania, Airtel Money, Mixx by Yas, HaloPesa and additional banks follow.
- One execution owner per transaction; one verified accounting posting per economic receipt/disbursement; no duplicate BWH/AV financial processing.
- Phase 1 = TCB stabilization + shared core + Selcom/AzamPay inbound collections, native Payment Request, provider reconciliation and settlement controls. Phase 2 = authorized outbound payments and supplier workflow; Phase 3 = direct MNO/bank expansion and optional checkout collaboration. Outbound remains disabled until approval controls and provider UAT pass.

### Sources and evidence
- TCB CMS v0.6 supplied specification and existing docs/tcb-cms.md.
- Selcom: https://developers.selcommobile.com/ (authentication, C2B, checkout, integrated merchants, Selcom Pesa, Qwiksend, wallet cash-in, float balance).
- AzamPay Tanzania: https://developerdocs.azampay.co.tz/introduction ; https://azampay.com/products/payment-gateway ; https://azampay.com/products/checkout ; https://azampay.com/products/disbursement . Public product pages confirm service families, not exact merchant API contracts; detailed Tanzania portal schemas and reconciliation feeds remain to be obtained. Do not use third-party SDK as authoritative contract.
- BWH: https://github.com/bwhtech/bwh_payments/blob/develop/bwh_payments/base_class.py ; https://github.com/bwhtech/bwh_payments/blob/develop/pyproject.toml ; https://docs.bwh.tech/bwh-payments/get-started/overview .
- Legacy: https://github.com/frappe/payments/tree/version-16 ; ERPNext Payment Request and Bank Transaction v16 source.
- Prior architecture review inspected AV version-16-hotfix at 2b5608f41500751fe1c10ee9e7832e3d18b5218e. Existing implementation evidence in sections 1–11 is historical, not fresh live UAT.

## 13. Phase 1 — foundation and ERPNext collections

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| ARCH-001 | Partial — source committed | Provider category bank/MNO/aggregator; channel master and provider-channel mapping; company, environment, merchant account, supported currencies, limits and operations. Same channel may be reached through multiple providers. |
| ARCH-002 | Partial — source committed | Capability contracts for references, checkout, wallet push, synchronous lookup/validation, notifications, status, transaction history, settlements, beneficiary lookup, disbursement, balance, statements and refunds. Unsupported operations rejected; retain existing TCB contract compatibility. |
| ARCH-003 | Open | Separate payable intent/reference from individual economic receipts, attempts and external events; allow partial/multiple payments and customer aliases. Stable provider/configuration/environment-scoped external IDs and unique posting keys; no over-allocation. |
| ARCH-004 | Partial — source committed | Independent execution, provider verification, accounting and bank settlement statuses; distinguish collected gross amount from settled net amount. Migrate legacy TCB fields without rewriting history or asserting unverified settlement. |
| ARCH-005 | Partial — source committed | Routing by company, channel, operation, currency, amount and priority; eligible merchant configuration only. Freeze route on submission; no failover on unknown outcome; query first. Optional cost-based routing only with verified tariffs. |
| ARCH-006 | Open | Company-scoped permissions, encrypted secrets, TLS validation, allowlisted hosts, callback authentication by provider, redacted evidence, replay/conflict rejection, durable acknowledgment, bounded retries and independent collection/outbound kill switches. |
| ARCH-007 | Open | Provider-neutral reconciliation run/item sources, pagination/checkpoints, overlapping date windows, explicit completeness and retry evidence. Preserve unknown references for authorized review without leaking other merchants' data. |
| ARCH-008 | Open | Common settlement batch/item model for gross collections, refunds, charges, net payouts, bank credits and adjustments; reconcile via ERPNext Bank Transaction; statement CSV/XLSX fallback with provenance, duplicate checks and control totals. Never infer payout from order status. |
| ARCH-009 | Open | Migration and backward compatibility: preserve TCB records, references, attempt/event keys and existing receipts; test fresh install, upgrade and rollback strategy; no destructive automatic migration. |
| ERP-001 | Implemented for TCB references; verification tracked below | Native inward Payment Request against Sales Invoice/Sales Order using standard amounts, company and currency; do not require optional gateway fields; link AV intent and expose instructions/hosted link with feature flag. |
| ERP-002 | Partial — Selcom sandbox handoff and status | An authorized staff member can share or revoke an opaque link to a current sandbox order. Opening the link rechecks the Payment Request and source amount, company and currency, order expiry, and provider destination. Its customer page can request a coarse provider-verified sandbox status without exposing order or payer details and explicitly does not assert ERPNext settlement. Callback verification, provider cancellation, settlement and live UAT remain open. See the [sandbox checkout runbook](docs/sandbox-checkout.md) and ERP-002A below. |
| ERP-003 | Open | Verified receipt via standard Payment Entry APIs; customer, company, account, currency and amount validated; lock posting and invoice allocation; partial payments/advances/unallocated receipts use supported ERPNext paths; no duplicate authorization callback. |
| ERP-004 | Open | Customer reference aliases, lookup and validation for unsolicited C2B; explicit matching/review for unknown payer, stale invoice, overpayment and late receipt; no silent allocation. |
| ERP-005 | Open | POS and customer portal integration where supported; POS confirmation independent of initiation; existing e-commerce app compatibility assessed, not assumed. |
| ERP-006 | Open | Standard Payment Reconciliation and Bank Reconciliation reuse; clearing GL accounts per merchant/currency, fees and payout entries via supported Payment Entry/Journal Entry; accounting sign-off with examples. |
| TCB-001 | Open | Close existing TCB live/UAT gates in sections 5, 9–11; verify network reachability, bank-issued profile and account identifiers, callback authentication, reconciliation preview/retry, partial receipts and accounting. |

## 14. Phase 1 — Selcom and Selcom Pesa

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| SEL-001 | Open | Obtain merchant contracts, test/live endpoints, credentials, vendor identity and approved services. Implement signed transport per official Authentication section; test timestamp, ordered fields, valid/invalid signatures and TLS. |
| SEL-002 | Open | C2B lookup, synchronous validation and notification; authenticated inbound endpoints; company/reference/amount/currency checks; persist notification before acknowledgment; replay and timeout tests. |
| SEL-003 | Open | Wallet pull/USSD and C2B status query; stable external ID, normalized pending/confirmed/failed/unknown; follow documented polling guidance for ambiguous/in-progress results, never repeat uncertain debit. |
| SEL-004 | Open | Checkout create/minimal order, cancellation, hosted URL, wallet pull and Selcom Pesa push where entitled; order status/list and signed webhook; no card handling by AV. |
| SEL-005 | Open | Selcom Pesa channel mapping; separate cash-in/name lookup/status capability in outbound phase; verify whether separate product credentials or account required. |
| SEL-006 | Open | Integrated merchant validation/notification and optional POS prompt/status, till alias; merchant-specific contract, test fixtures and duplicate controls. |
| SEL-007 | Open | Recover missing receipts via available status/order history; distinguish collection evidence from payout statement; reconcile gross/net/fees via approved settlement feed or authenticated statement import. |
| SEL-008 | Open | Sandbox and controlled production UAT: success/failure, partial/late, duplicate/conflicting callback, unknown reference, timeout, reversal, wrong merchant, clearing and bank settlement; document unsupported capabilities. |

## 15. Phase 1 — AzamPay and AzamPesa

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| AZA-001 | Open | Obtain Tanzania v1 approved endpoint inventory, authentication/token lifecycle, credentials, callback verification, limits, sandbox and enabled services; distinguish AzamPay aggregator from direct AzamPesa wallet. |
| AZA-002 | Open | Implement merchant-scoped token/credential transport per approved contract, expiry/refresh, safe errors, TLS and stable external transaction IDs; never log tokens. |
| AZA-003 | Open | Mobile checkout for AzamPesa and entitled M-Pesa/Airtel/Mixx/HaloPesa channels; channel code mapping verified against Tanzania API; provider approval/pending is not proof of funds. |
| AZA-004 | Open | Hosted checkout and partner discovery where available; bank/card checkout via provider-hosted or documented authorized flow; OTP/PIN never persisted; customer return does not itself confirm payment. |
| AZA-005 | Open | Authenticate callbacks and query transaction status where approved for collections; verify amount/currency/merchant/external ID; reconcile missing callback via approved query or statement. Do not assume a disbursement status endpoint supports collections. |
| AZA-006 | Open | Obtain transaction/settlement report schema, payout references, gross/fee/net breakdown and pagination/date rules; import approved reports with control totals if API unavailable. |
| AZA-007 | Open | Sandbox and production UAT for each enabled channel, duplicate/late/unknown result, wrong merchant, partial/overpayment and ERPNext clearing/bank reconciliation. |
| AZA-008 | Open | Direct AzamPesa adapter discovery only if separately contracted API differs from AzamPay; no duplicate integration for same rail without justification. |

## 16. Phase 2 — disbursements, suppliers and financial controls

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| OUT-001 | Open | Standard outward Payment Request, Purchase Invoice, Purchase Order advance and Payment Order integration; validate actual v16 document workflow and permissions; reserve approved unpaid amounts and prevent concurrent duplicate disbursement. |
| OUT-002 | Open | Maker-checker approvals, separation of duties, immutable approved beneficiary/amount/currency/account snapshot, reapproval on change, daily/user/company limits, outbound kill switch, independent credentials and audit. |
| OUT-003 | Open | Supplier bank/wallet beneficiary master and verified lookup where available; approved changes only; no arbitrary destination from callback or browser. |
| OUT-004 | Open | Selcom Qwiksend account lookup/bank transfer/status and wallet cash-in/Selcom Pesa cash-in/name lookup/status; float balance where entitled. Verify funding and limits; no utility/IMT/VCN scope without separate approval. |
| OUT-005 | Open | AzamPay Tanzania authorized disbursement, beneficiary name lookup and disbursement status; verify source wallet, destination rails, provider code/fees and batch API availability. |
| OUT-006 | Open | TCB outbound capability discovery; do not infer from CMS collection specification. |
| OUT-007 | Open | Per-beneficiary transaction identity for batches; confirmed success only triggers standard supplier Payment Entry or approved clearing accounting; partial batch failures never resend successes; unknown outcome blocks retry. |
| OUT-008 | Open | Provider balances, funding transfers, statements and charges reconciliation; wallet/clearing GL and bank evidence; no unverified cash movement or write-offs. |
| OUT-009 | Open | Refunds and reversals with original transaction linkage, approved amount <= refundable balance, no duplicate refund, explicit accounting reversal and provider confirmation; chargebacks and disputes exception workflow. |
| OUT-010 | Open | Bulk supplier and payroll disbursement discovery/integration with approved ERPNext/HRMS workflows, privacy and permissions; no automatic salary release without separate authorization and UAT. |

## 17. Phase 3 — expansion and checkout collaboration

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| MNO-001 | Open | Direct Vodacom M-Pesa Tanzania onboarding; approved collection, status, callback, settlement and outbound contracts; do not reuse Kenyan M-Pesa credentials or currency rules. |
| MNO-002 | Open | Direct Airtel Money Tanzania onboarding under same capability contract. |
| MNO-003 | Open | Direct AzamPesa, Mixx by Yas and HaloPesa onboarding where separate merchant contracts justify; per-provider tests and accounting. |
| BANK-001 | Open | Additional bank onboarding (e.g. CRDB/NMB/NBC) subject to approved bank access; statements, balances, collection references and disbursement only where documented. See [NMB-01](#19-nmb-01--nmb-mt940-statement-import-and-erpnext-reconciliation) for NMB statement retrieval. |
| INT-001 | Open | Evaluate BWH Payments preferred collaboration: external gateway controller, multi-company profile resolution, checkout, status/refund, record_external_payment semantics, callback ownership and ERPNext linkage. One provider implementation and one posting owner. |
| INT-002 | Open | Verify exact BWH release/commit, Python, Stripe/Pydantic/Braintree and Frappe dependencies on isolated bench; evaluate coexistence with legacy Payments; no forced uninstall or migration. |
| INT-003 | Open | Legacy frappe/payments bridge only if target ERPNext workflow requires and version compatibility verified; standard Payment Gateway/Payment Request interface; no parallel credentials/account masters. |
| INT-004 | Open | External application API with scoped authentication, tenant/company authorization, idempotency, rate limits, status and webhook contract; no credential exposure. |
| INT-005 | Open | Advanced routing by verified charges, availability, amount limits and settlement preferences; fail closed on ambiguity; no silent fallback. |

## 18. Delivery, verification and release gates

| ID | Status | Requirement / acceptance criteria |
| --- | --- | --- |
| QA-001 | Open | For every feature PR: business model, role/company isolation, Desktop/Dock/Sidebar/Workspace, Number Cards, Dashboard Charts/Sources and Dashboard coverage; reuse verified artifacts or add meaningful metrics. |
| QA-002 | Open | Operational dashboard by provider/channel/company/currency: confirmed gross, pending, failures, unknown, unmatched, clearing aging, gross/net/fees, payout exceptions, outbound approval and batch status. Define dates, grain, deduplication, permissions and drilldowns. |
| QA-003 | Open | Contract fixtures and negative tests for every enabled operation; concurrent callback/posting/retry, expired token, wrong amount/account, changed row, late success, partial and duplicate events, provider outage, permissions and migration. |
| QA-004 | Partial — exact-head packaging gate implemented | Parse exact-head pyproject.toml; verify Frappe/ERPNext v16 dependency declarations, Python/Pilot compatibility, module/controller packaging, clean install, upgrade, CI and browser navigation. Apply frappe-maintenance rules and document enrollment. |
| QA-005 | Open | Provider onboarding runbooks, operator manuals with screenshots, accounting examples, support escalation and reconciliation SOP; update documentation with each feature. |
| QA-006 | Open | Production promotion only after provider and accounting sign-off, sandbox and controlled live tests, verified reconciliation totals, rollback and emergency disable. Start all new financial capabilities disabled. |

Execution order: TCB stabilization and architecture → Selcom and AzamPay inbound adapters → native Payment Request/checkout and reconciliation → settlement controls → outbound approval and disbursements → direct MNO/bank adapters → optional BWH interoperability. Each requirement row records its implementation status. Existing TCB checkmarks are retained as historical evidence. Production capabilities require the verification and approval in QA-006.

### QA-004A — Exact-head Frappe v16 packaging gate (2026-12-12)

**Status:** Engineering complete; GitHub workflow and disposable-site CI evidence are recorded in the
implementation PR. Pilot runtime validation and rendered browser navigation remain under QA-004.

- [x] **QA-004A-01:** Check out and verify the exact pull-request head before packaging tests.
- [x] **QA-004A-02:** Parse the root TOML and enforce the Frappe v16 range, valid dependency
  specifiers, literal ERPNext `required_apps`, implicit Frappe hooks behavior, and both ordered v16
  patch phases.
- [x] **QA-004A-03:** Audit tracked module packages, all JSON exports, and every standard DocType
  controller and expected class.
- [x] **QA-004A-04:** Build the wheel and verify that tracked Python and Frappe data files are
  packaged. Keep the existing clean-install, base-to-head migration, smoke-flow, and uninstall job as
  separate site evidence.
- [x] **QA-004A-05:** Document the local commands and confirm this repository remains outside the
  central CI enrollment list. The repository packaging workflow is the enforcement point for this
  batch.

### Batch 1A implementation evidence (2026-12-05)

- ARCH-001: Aggregator category added to existing provider master; channel model, merchant mapping and limits remain open. No new navigation targets introduced.
- ARCH-002: Expanded capability names and fail-closed adapter methods; TCB legacy operation values unchanged. Configuration and worker dispatch reject unimplemented operations. No new provider enabled.
- ARCH-003–009: Open; not delivered in this PR.
- Source commits af17fa0, ab98839, 2994528 and execution gating follow-up. PR/CI, fresh install, base-to-head migration and TCB regression UAT pending. Existing analytics and navigation exports unchanged; live verification required.

### Batch 1B implementation evidence

- ARCH-001: Configuration channel codes and amount limits added; master/link model and merchant-specific constraints still open.
- ARCH-004: Separate provider verification, accounting and bank settlement fields added. TCB match and manual Payment Entry link/cancel update verification/accounting; historical blank values are deliberately not interpreted as settlement evidence. Backfill and actual settlement workflow remain open.
- ARCH-005: Explicit channel, currency and amount eligibility, route validation, stable request fingerprint and stored selected channel. Existing blank configuration remains compatible for legacy requests; restricted channel requires explicit selection. Multiple channel-specific rules per configuration and live regression tests remain open.
- Other ARCH requirements, provider integration and UAT remain open. Source-only changes in PR #8; not approved for deployment.

### PR #8 follow-up evidence (2026-12-06)

- **ARCH-005:** One merchant configuration can hold separate rules for several channels and currencies. Within a configuration the most specific matching rule determines its priority, with the lowest priority number resolving equally specific rules. Unscoped route keys keep their existing identity. Added disposable-site cases for distinct channel rule keys, channel selection, amount bounds and wrong currency.
- **ARCH-006 / REQ-REC-03:** Preview uses a read without locking the configuration through the remote call. Its audit records are excluded from the worker circuit breaker. Retry coverage asserts the stable queue key, after-commit enqueue, one provider call across repeated worker invocations, and attempt numbers 1 and 2. A simultaneous worker test and live provider connectivity remain open.
- **ARCH-009 / QA-004:** The PR workflow now installs the target base on a second site, creates legacy TCB evidence with the base smoke flow, switches to the proposed revision and migrates. The post-migration check verifies the original collection, event, partial settlements and reversal audit remain present. The independent fresh install job also checks the TCB child grid metadata. Python 3.14 contract tests, lint, JavaScript syntax and the static Pilot dependency check passed locally. Use the [PR checks](https://github.com/Aakvatech-Limited/av_payments_tz/pull/8/checks) for the CI result. Pilot validation and browser-level role and grid checks remain open.
- **SEL-001 / SEL-004:** [Selcom's authentication and checkout reference](https://developers.selcommobile.com/) specifies timestamped, ordered request signing. Its minimal checkout examples differ in listed signed fields and payload field names. Confirm the merchant's signing algorithm, exact fields, approved hosts and callback verification before activating an adapter.
- **AZA-001 / AZA-006:** [AzamPay's official developer overview](https://azampay.com/developers) confirms sandbox and collection services. Obtain the Tanzania merchant endpoint schemas, callback authentication and settlement export layout to implement and verify against that contract.

### TCB CMS callback integrity

- **ARCH-006 / QA-003:** The existing TCB callback rejects duplicate JSON keys, non-finite numbers and invalid or out-of-range timestamps before recording evidence. New events recognize retries of the same instant across timezone offsets. Changed evidence still conflicts, and pre-existing fingerprints remain valid for exact replays. Python 3.14 regression tests exercise strict decoding, evidence-field changes and legacy compatibility. The normal callback handler is covered by the disposable-site CI smoke test. Keep both broader IDs open. Installed-site results, approved forwarding and bank/Finance UAT are pending at publication.

### Native ERPNext collection requests

- **ERP-001:** Enable **Native Payment Requests** in **AV Payments Settings**. An AV Payments Administrator or Operator with read access to the company, Payment Request and source can queue one reference per submitted inward Payment Request. The original ERPNext Sales Invoice or Sales Order supplies the customer, currency and available amount. Use a Payment Request without a payment gateway, then enter the payer's mobile number in **Queue AV Payment Reference**. The form offers **Open AV Collection** and **Show AV Payment Instructions** after the bank accepts the reference. Browser testing under both roles and live TCB UAT remain open.
- The setting starts disabled on fresh and upgraded sites. It controls creating and sending AV-linked references. Existing linked records remain inspectable. A changed, paid or cancelled Payment Request is checked again before dispatch. The Payment Request stays linked for audit, including after a failed collection. Existing AV payments continue using the existing queue and reports.
- **ERP-003:** A manually submitted Payment Entry linked to a native collection must match the customer and allocate the full receipt to the same source and Payment Request. Standard ERPNext entries handle financial posting. Automatic receipt creation, multi-row allocations, foreign party-account currencies and hosted checkout remain open.
- Disposable-site cases cover the flag, one-to-one linkage, invoice registration, Sales Order advances, instructions after confirmation and cancellation before dispatch. Provider responses are simulated.
- **REQ-REC-03:** The disposable-site test now holds one provider enquiry open while a second worker connects independently to the same ERPNext site and claims the same run. It checks that the workers make one enquiry, preserve attempt numbering and import each settlement once. Live TCB connectivity and sign-off remain open.

### Selcom, AzamPay and supplier payments

| Item | Implemented in this batch | Remaining |
| --- | --- | --- |
| SEL-001 / SEL-004 | Disabled Selcom registry entry, sandbox merchant mapping and encrypted credentials, HS256 signing, minimal TZS checkout, and authenticated order status enquiry. | Confirm the merchant's signing fields, test hosts, credentials, entitlements, and checkout/cancellation and reconciliation contract. |
| AZA-001 | Disabled AzamPay registry entry and company/environment merchant mapping. Activation is rejected while the adapter is unavailable. | Obtain the approved Tanzania checkout and payout specifications, test credentials, webhook verification details and settlement feed. |
| ERP-002 | Opt-in sandbox order for a native inward Payment Request. The AV worker rechecks the payable amount before creating the order, then stores the provider URL encrypted. Staff can open the order or issue an expiring customer link. The checkout status enquiry leaves payment and accounting unchanged. | Customer-facing payment status, callbacks, provider cancellation, settlement evidence and live checkout UAT. |
| OUT-001 / OUT-002 | A submitted outward Payment Request against an unpaid Purchase Invoice can produce a single supplier disbursement instruction. An independent payments administrator rechecks the merchant-independent invoice, beneficiary and amount before approving. | Provider-specific submission, cash and user limits, provider status recovery, reversals, and purchase-order advances and Payment Orders. |

**Selcom sandbox setup.** Set the site configuration lists `selcom_sandbox_api_hosts` and `selcom_sandbox_checkout_hosts` to the exact provider-approved hostnames for that environment. Enter the provider-issued merchant ID and encrypted API key and secret under **Provider Configurations**, set **Initiate Checkout** as the operation, and opt into **Enable Sandbox Hosted Checkout** and **Enable Native Payment Requests**. A staff member can queue checkout from a submitted inward Payment Request after setting its payer email. Selcom Checkout Minimal supports non-card checkout and returns a provider-hosted URL. Confirm the result and how to void an order on the sandbox merchant profile before roll-out. [Selcom API reference](https://developers.selcommobile.com/)

**AzamPay onboarding.** Record the issued merchant identifier against a disabled company/environment configuration. Use the Tanzania developer portal for the approved API schema and merchant onboarding. AzamPay's public product pages identify a hosted checkout and bank/wallet payouts. Confirm enabled channels, authentication, callback verification and payout status semantics with the merchant account before implementation. [Tanzania developer portal](https://developerdocs.azampay.co.tz/introduction) · [Hosted checkout](https://azampay.com/products/checkout) · [Disbursements](https://azampay.com/products/disbursement)

**Supplier approval.** In a submitted outward Payment Request for a Purchase Invoice, choose **Prepare AV Supplier Disbursement**, then select the supplier's existing Bank Account. The API verifies the supplier and rechecks the unpaid amount. A different AV Payments Administrator with access to the source documents can **Approve Instruction**. The Supplier Disbursement list and **AV Supplier Disbursements Pending Approval** card show company-filtered records. Approval records the decision. Provider submission and payment posting remain pending.

### Supplier payout reservations

- **OUT-001 / OUT-002:** Approved AV supplier instructions reserve their amount against the Purchase Invoice. Approval locks the invoice and checks the sum of existing approved instructions, including approvals created before this change. Pending approvals are checked against available capacity at preparation and rechecked at approval. A Payments Administrator can release a pending or approved instruction with a recorded reason. A released instruction remains visible with its audit trail. A replacement uses a new outward Payment Request.
- The reserved amount controls AV supplier instruction approvals. Manual ERPNext postings and other payment systems can change the invoice balance. The future payout submission path must recheck the reservation and payable immediately before dispatch. Payout limits, provider dispatch, idempotency for provider calls, settlement, and final payment posting remain open.
## 19. NMB-01 — NMB MT940 Statement Import and ERPNext Reconciliation

**Status:** v16 engineering delivered for review. Bank access, representative NMB files, deployment-version confirmation, Finance UAT and production rollout are pending. See [implementation PR #13](https://github.com/Aakvatech-Limited/av_payments_tz/pull/13) and the [NMB setup and operations runbook](docs/nmb-statements.md). This batch covers the statement-retrieval portion of `BANK-001`.

**Scope:** Retrieve NMB statements over SFTP and import Bank Transactions for two configured accounts, one TZS and one USD. Finance reconciles them using Banking on ERPNext v16 with existing approval controls. A target on v15 requires compatible delivery and Mint verification before activation. Payment initiation, fund transfers, additional accounts and other bank integrations are outside this batch.

| ID | Status | Work item and acceptance criteria |
| --- | --- | --- |
| NMB-01.1 | Open — bank and site inputs required | Confirm the target Frappe/ERPNext versions and installed reconciliation app, the two company Bank Account mappings, NMB's approved SFTP host and port, username, host-key fingerprint, outbound IP allowlisting, remote directory, file naming, delivery schedule and representative MT940 samples for both currencies. Confirm the approved start date for imports and how NMB identifies corrected statements, reversals and overlapping periods. Record the delivery path for the target version before implementation. |
| NMB-01.2 | Implemented for v16 | Add an NMB statement-only provider module with company-scoped settings, explicit bank account and currency mappings, and scheduling disabled by default. Store private keys, optional passphrases and other credentials in encrypted storage. Retrieve and decrypt them only when needed for authorized SFTP operations. Verify the pinned bank host key, restrict to read-only access, and fail safely for an unexpected host key, missing credentials or incorrect account configuration. Keep secrets and full account identifiers out of logs and test fixtures. |
| NMB-01.3 | Implemented for v16 | Schedule retrieval according to NMB's confirmed availability and the site timezone. Track each file and its processing state per configuration, support permission-checked retries and use bounded retries for transient failures. Handle delayed deliveries, interrupted downloads and overlapping workers without losing import progress or processing incomplete files. Keep remote files untouched. |
| NMB-01.4 | Standard MT940 implemented; bank profile pending | Parse bank-confirmed MT940 variants, including account identifier, currency, statement sequence, dates, debit/credit and reversal indicators, amounts, references, narratives and opening/closing balances. Validate statement totals and the company/account/currency mapping before import. Send malformed, mismatched or conflicting files for operator review with a reason and without partial silent imports. |
| NMB-01.5 | Implemented for v16 | Import standard ERPNext Bank Transactions as unreconciled items via supported interfaces. Preserve source statement and line provenance and use durable duplicate controls at file and transaction level, scoped to company and bank account. Verify identical reruns, renamed files, overlapping statements and concurrent retries. Preserve legitimate same-date/same-amount transactions. Flag corrections for review without silently editing imported or reconciled rows. |
| NMB-01.6 | Implemented for v16 | Show last successful run, missing/late statement or import failure, and imported, skipped and rejected counts by authorized company and account. Provide authorized operators with a route to find a failed run and retry it. Reuse existing operations views where suitable and record sanitized failure reasons and timestamps. |
| NMB-01.7 | Synthetic contract tests pass; v16 site checks in PR CI | Run fixture-driven tests for statement mapping, balances, duplicate/replay behavior, corrections, concurrent execution, interrupted retrieval, invalid host keys and permissions. On the target stack, verify install or migration and demonstrate imported entries in Mint (v15) or Banking (v16). The current `version-16-hotfix` app targets v16. If the deployment is on v15, include a compatible delivery path and v15 verification in this batch before accepting that deployment. Verify the reconciliation workflow can match imported lines to existing vouchers with current permissions. Import alone creates no payment, transfer, journal or GL entry. |
| NMB-01.8 | Open — live bank access and Finance UAT required | Verify NMB connectivity from the target host. Run a controlled scheduled import for both accounts and compare balances, transaction counts, and debit and credit totals with NMB statements. Re-run a delivered statement and confirm zero duplicate entries. Finance demonstrates reconciliation and signs off for both accounts. |
| NMB-01.9 | Open — commercial confirmation and UAT required | Deploy and enable scheduling after commercial confirmation and successful connectivity, integration testing and UAT. Confirm the first production import for both accounts. Hand over an operator runbook and orientation covering setup, daily monitoring, exception review, safe retries, key rotation, disabling the schedule and support escalation. |

**NMB-01.7 scheduled recovery verification:** The disposable v16 smoke flow exercises the dispatcher, worker and Run / Retry Import entry point with synthetic transport. It checks persistence of a completed file when the next download fails, the 15-minute retry window, deduplication on resumption and manual replay, and the absence of ledger or voucher writes. See the implementation PR for installed-site results. Deployment version, bank connectivity, bank file variants and Finance acceptance remain open under NMB-01.1, NMB-01.4 and NMB-01.7–9.

**Completion:** Link the implementation PR and test results to this batch. Close the production items once the release record includes bank connectivity evidence, Finance sign-off, first production import results and handover. Keep deployment-specific account details and bank credentials in approved private configuration and handover records.

## 20. TCB-STMT — TCB Songoro bank statements and ERPNext reconciliation

**Priority:** 0  
**Status:** Engineering implementation is available for review. Internal testing, live bank verification and production activation are pending. See the [Songoro setup and verification guide](docs/tcb-songoro-statements.md).
**Scheduled backlog eligibility:** Priority 0. Select the Songoro engineering work as one coordinated batch for one PR against `version-16-hotfix`. Include tasks `TCB-STMT-004`–`TCB-STMT-011` and `TCB-STMT-013`–`TCB-STMT-015`. Implement against the documented contract, run automated fixture and available disposable-site checks, and open the PR with the remaining verification recorded. After the PR opens, use `TCB-STMT-012` for internal testing and the controlled pilot. Track bank confirmations separately under `TCB-STMT-001`–`TCB-STMT-003` and production activation under `TCB-STMT-016`. Bank-dependent checks and production approval remain open when access or evidence is pending.

**Pilot:** One TCB Company Bank Account. Start with manual preview and approval, then verify the account's configured pull schedule, automatic import and exact-match reconciliation before production activation.

### How it will work

1. An AV Payments administrator maps one bank-authorized Songoro credential to an ERPNext Company Bank Account and its expected bank account number and currency. The statement request has no account selector. AV Payments checks the account returned by TCB on every fetch. TCB must confirm how the credential is bound to the account.
2. A finance operator selects the linked Bank Account and a date range in AV Payments and clicks **Fetch Preview**. The server obtains a bearer token through `POST /api/v1/songoro/gateway/auth/token` using `clientId` and `clientSecret`, then calls `GET /api/v1/songoro/gateway/account/statement` with `startDate`, `endDate` and a unique `requestRef`. The PDF lists the Internet UAT origin as `https://uat.tcbbank.co.tz:8443`. TCB must confirm the approved route from the actual ERPNext worker and the production origin.
3. AV Payments records the run and verifies the bank response. The preview shows the date range, opening and closing balances, credits, debits, new rows, duplicates and exceptions. Wrong account or currency, incomplete coverage and unexplained balance differences block approval. An explicit empty transaction list can pass when the confirmed contract and balances support it.
4. An authorized reviewer approves a validated run. AV Payments creates standard ERPNext Bank Transactions with the bank reference and a link back to the run. Finance uses **Bank Reconciliation** to match those records with existing Payment Entries, Journal Entries and other supported vouchers. Statement import creates bank evidence and leaves voucher creation and general ledger posting to the normal ERPNext process.
5. After pilot sign-off, an administrator sets the pull frequency and time for each linked Bank Account. Each run fetches the latest complete banking day and any missed dates, with a configurable overlap for late transactions. Validated scheduled runs automatically create ERPNext Bank Transactions and reconcile eligible existing vouchers. For morning readiness, choose a daily time after TCB makes the prior day's statement available and before Finance starts work.
6. After import, run ERPNext bank reconciliation for existing submitted Payment Entries and Journal Entries that pass the matching rules below. Leave valid but unmatched or ambiguous Bank Transactions open in the native Bank Reconciliation Tool. A morning summary links Finance to those items and separately identifies any statement window that could not be imported.

The Songoro adapter belongs in its own provider package inside AV Payments TZ. Reuse the existing `Get Statement` capability where it fits and reuse company permissions, secret handling, background jobs and audit conventions. Give statement runs their own lifecycle and account mapping. TCB CMS continues to handle collection references and collection reconciliation under its existing credentials and endpoints.

### Proposed field mapping

| Songoro field | ERPNext or import use | Validation |
| --- | --- | --- |
| `accountNumber`, `currency` | Identify the authorized Company Bank Account and denomination | Compare to configured values before staging rows. Preserve leading zeros in account numbers. |
| `transactionRef` | Original transaction identifier and bank reference | Ask TCB to confirm whether the reference is stable and unique per account, including reversals. Keep it searchable even if a different bank-issued key is needed. |
| `drCrInd`, `amount` | Proposed `CR` → Deposit, `DR` → Withdrawal | Confirm account perspective and amount-sign rules in UAT. Use decimal values at the account currency precision. |
| `transactionDate` | Proposed ERPNext Bank Transaction date | Confirm the bank timezone and Finance’s choice of date basis. Preserve the original timestamp. |
| `valueDate` | Retained source value date | Preserve separately for audit and reconciliation. |
| `narration` | ERPNext description | Restrict visibility to authorized users and keep narrations out of operational logs. |
| `runningBalance` | Row evidence and optional running balance check | Check against documented sequence and semantics once TCB confirms them. |
| `openingBalance`, `closingBalance`, response dates, `requestRef`, `responseRef` | Import run controls and audit evidence | Validate request correlation and coverage against the confirmed response contract. Verify opening + deposits − withdrawals = closing for a complete window. |

### Statement pull schedule per Bank Account

| Setting | Behavior |
| --- | --- |
| Enable scheduled pull | An administrator enables or pauses the schedule independently for each ERPNext Bank Account. |
| Frequency | Support Daily and Weekly initially. For Weekly, require a day of the week. |
| Pull time | Set a local time for the account using `Africa/Dar_es_Salaam`. Display the next scheduled run in the same timezone. |
| Missed runs | At the next available run, retrieve complete dates from the last successfully imported date, within bank API limits. Existing overlap and duplicate checks still apply. |

A scheduled pull runs the same validation, import and reconciliation workflow as the overnight pilot. A schedule change updates the next due run and preserves imported coverage and audit history. Prevent duplicate or overlapping execution for the same account, including when a retry or manual backfill is already in progress.

### Scheduled reconciliation and morning review

| Result | Scheduled action | Finance review |
| --- | --- | --- |
| One eligible voucher and one eligible statement line share a verified reference, exact remaining amount and direction, company, bank account and currency, within the configured date window | Recheck eligibility at allocation and reconcile the existing voucher through ERPNext. Record the rule, voucher and amount. | Reconciled Bank Transaction. |
| No eligible voucher, more than one candidate, repeated reference, amount mismatch or a split, combined or partially allocated payment | Import the Bank Transaction and leave it unreconciled. | Finance sees the reason and reviews or records the appropriate voucher in ERPNext. |
| Source statement fails account, coverage, duplicate-conflict or balance validation | Block the affected import window and raise an exception. | Finance sees which dates are missing and why. |

Use an exact bank or payment reference confirmed in UAT. Keep the original Songoro transaction ID for deduplication. Confirm whether TCB returns a reference that already exists on ERPNext vouchers. The documented statement schema has a transaction reference and narration, so the matching rule depends on real examples of how those values correspond to ERPNext. Where Finance posts a missing voucher later, recheck still-open imported rows within a configurable lookback or through an authorized rerun. The job leaves existing allocations in place and never creates payment or journal vouchers. Use ERPNext's supported reconciliation methods so standard clearance and allocation behavior applies.

### Execution batches

The groups below describe sequencing inside the engineering PR and the follow-up checks. Fixture-based development can start from the supplied specification. Record unresolved bank semantics as verification items and keep live operation disabled until they are confirmed.

#### TCB-STMT-01 — Confirm the bank contract and pilot setup

- **TCB-STMT-001** Obtain bank-issued UAT credentials, approved HTTPS route and production onboarding requirements. Confirm allowlisting or VPN, TLS, and reachability from the ERPNext job worker. Verify which settlement, trust or operating account the credentials actually expose.
- **TCB-STMT-002** Confirm date inclusivity, timezone, transaction ordering, size/window limits, pagination or truncation signals, latest complete banking day, history retention and late arrivals. Confirm reference format, correlation, business/HTTP errors, retry and rate limits, and whether a retry reuses the bank request reference.
- **TCB-STMT-003** Obtain sanitized, coherent samples covering debit, credit, fees, transfers, reversals, an empty day and overlapping ranges. Confirm required response fields, amount signs, account/currency, balance rules, reference uniqueness and how revised rows are represented. Finance selects the pilot account and agrees the posting-date mapping and initial import boundary. Verify bank references against real submitted Payment Entries and Journal Entries, confirm the date tolerance and morning cutoff, and capture examples that should stay unmatched.

**Exit:** Bank-confirmed contract and a coherent reference statement for the pilot. The PDF labels the operation mock, omits mandatory response guarantees and shows an inconsistent example. Its opening balance of TZS 5,000,000 less the single TZS 110,000 debit gives TZS 4,890,000, while the example closing balance is TZS 4,930,000 and the row running balance is TZS 11,000. Use that example as a rejection fixture.

#### TCB-STMT-02 — Configure Songoro and build the read-only client

- **TCB-STMT-004** Add environment-specific account configuration, encrypted credentials, explicit statement enablement and scoped roles. Restrict endpoints to approved TLS origins, including the confirmed UAT port, and configure bounded timeouts. Add a connection check with masked account diagnostics.
- **TCB-STMT-005** Implement token acquisition, short-lived token caching scoped to credentials and environment, reacquisition when expired, and the statement fetch. Validate dates and request references, enforce response bounds and classify authentication, transport, rate-limit, malformed response and bank business errors. Retry transient failures within agreed limits and redact secrets and account details from logs.
- **TCB-STMT-006** Normalize the response and row fields into a bank-statement result. Preserve bank request and response references and date range. Cover successful, empty, missing-field, malformed, wrong-account/wrong-currency and failure responses with fixtures. Run TCB CMS collection and reconciliation regression tests.

**Exit:** A scoped connection can fetch and normalize a statement in the test environment. Sandbox fixtures and UAT execution are recorded separately.

#### TCB-STMT-03 — Stage and validate statement runs

- **TCB-STMT-007** Build the manual **Fetch Preview** and persistent run/row evidence with account, requester, source, date range, references, amounts, totals, per-row results, retry history and error reasons. Restrict evidence by company and role and apply an agreed retention policy to any retained raw payloads.
- **TCB-STMT-008** Validate success, scope, completeness, required fields, control totals and balance checks. Block import for missing or repeated pages, invalid directions or dates, amount precision errors, unexplained balance differences and unresolved identity or row-data conflicts. Distinguish an explicit empty range from a missing transaction list.
- **TCB-STMT-009** Resolve stable row identity under provider, environment and bank-account scope. Detect identical replays across overlapping windows and compare candidates with existing Bank Transactions, including prior manual imports. Give finance a way to review uncertain historical matches. Treat a changed row with the same identity as an exception and preserve the original evidence.

**Exit:** Finance can preview a range with explainable row and balance counts. A failed validation creates no ERPNext Bank Transactions.

**TCB-STMT-03 / TCB-STMT-009 historical match recovery:** Finance can reopen **Review Historical Match** on the same preview after a previously selected Bank Transaction becomes ineligible. **Approve & Import** still blocks until an eligible, submitted replacement is confirmed. The disposable fixture checks cancellation, approval rejection, reselection and import without creating a Bank Transaction, voucher or ledger entry. Six mocked Songoro Desk cases and 50 Python regression tests passed on Python 3.14.11. See the engineering PR for installed verification. Keep TCB-STMT-012 open for the Finance walkthrough and bank pilot.

#### TCB-STMT-04 — Approve, import and reconcile a manual pilot

- **TCB-STMT-010** Implement permission-checked **Approve & Import** for an unchanged validated run. Recheck account mapping and deduplication at import, use a database uniqueness guarantee for stable source keys and serialize imports per account as needed. Create Bank Transactions through supported ERPNext APIs. Preserve source links and make interruption and retry safe.
- **TCB-STMT-011** Link the run to the native Bank Transaction list and Bank Reconciliation. Verify finance can match existing vouchers and review unmatched fees, reversals and transfers. Verify settlement credits from TCB CMS can be matched to existing accounting without creating another receipt. Include role and cross-company isolation tests.
- **TCB-STMT-012** After the engineering PR opens, test the full flow internally on a disposable ERPNext site with sanitized data. Verify manual import, per-account scheduling, exact-match reconciliation and Finance review. Then pilot one account for a small approved period once TCB access and coherent reference statements are available. Compare row counts, debit/credit totals and opening/closing balances with the official statement. Replay the range, import an overlap, exercise concurrent imports and interruption recovery, and test prior manual rows. Document how finance handles corrections, retries and disablement.

**Exit:** Signed-off import totals, zero duplicate Bank Transactions on replay, and successful native reconciliation with no additional accounting vouchers generated by the importer.

**TCB-STMT-012 internal engineering follow-up:** Added disposable-site fixtures using the Desk preview and approval endpoints, the real worker, a simulated statement, and the Morning Summary. They check rollback after the worker writes the Bank Transaction and its source evidence, retry of the same approval, overlapping replay, and the change from awaiting to delayed to current after a late empty statement. Record installed-site results on the implementation PR. Keep TCB-STMT-012 open for Finance walkthrough, a controlled bank pilot, and official statement comparisons. TCB-STMT-001–003 and TCB-STMT-016 remain open.

#### TCB-STMT-05 — Configure account schedules and automate import, reconciliation and morning handoff

- **TCB-STMT-013** Add an editable schedule for each Bank Account, disabled by default, with independent enablement, frequency, weekly day where applicable, and local pull time. Use a shared dispatcher to queue due accounts independently, show the last and next run, and prevent duplicate or overlapping account jobs. Test two accounts with different schedules, a schedule change, pausing and resuming, and a missed dispatch. For an enabled account, fetch the latest completed bank date, missed windows and a configurable overlap. Auto-import validated scheduled runs under the approved configuration. Track the last successful fetch and contiguous imported coverage separately, including verified empty days. Keep manual preview available for investigation and controlled backfill.
- **TCB-STMT-014** Reconcile one-to-one matches with existing submitted vouchers through ERPNext's supported reconciliation methods. Require the validated reference and matching criteria above. At allocation time recheck both the remaining bank-transaction amount and voucher availability, and serialize concurrent attempts where needed. Test repeated references, wrong account and direction, split or partial items, concurrent/manual reconciliation, retries, and a missing voucher posted after the original run. Persist reconciliation progress separately so a failed matching job can resume against already imported rows without duplicating imports or allocations.
- **TCB-STMT-015** Show a morning summary by account with statement coverage, imported, reconciled and outstanding counts, exceptions and links to ERPNext Bank Reconciliation. Add bounded retries, stale-feed alerts, pause and backfill controls. Test a late bank feed, a reconciliation worker failure, and recovery after the morning cutoff so Finance can distinguish a delayed feed from a genuine empty day.
- **TCB-STMT-016** After the engineering PR opens and internal testing passes, verify the approved production route and observe pilot scheduled cycles against the official statement. Obtain Finance sign-off and release approval before enabling the production schedule.

**TCB-STMT-05 reconciliation evidence check (TCB-STMT-014):** Before automatic matching, compare the native Bank Transaction against its recorded statement row and fingerprint. Missing or changed evidence leaves the transaction unreconciled for review. The disposable v16 worker fixture changes the native booking date within the voucher tolerance, the amount, and the direction, then restores the imported values for the existing successful matching case. Seven mocked evidence cases and 50 Python regression tests passed on Python 3.14.11. See the implementation PR for disposable-site install, migration and worker verification. Keep TCB-STMT-014 open for remaining acceptance checks and TCB-STMT-012 and TCB-STMT-016 open for the Finance walkthrough and bank pilot.

**TCB-STMT-05 scheduled matching recovery (TCB-STMT-014 and TCB-STMT-015):** The disposable v16 fixture exercises the scheduled matching worker after ERPNext writes a voucher allocation. It checks rollback of the allocation, clearance date and match evidence, the 15-minute retry window, a single allocation on recovery and the exception clearing in Morning Summary. The statement coverage and accounting record counts are checked across both attempts. Installed results are tracked on the implementation PR. Concurrent manual reconciliation, the Finance walkthrough, official statement comparison and TCB-STMT-016 remain open.

**TCB-STMT-05 native reconciliation concurrency (TCB-STMT-014):** The disposable fixture holds a native ERPNext allocation open while scheduled Songoro matching reaches a different bank transaction that would use the same voucher. It checks for one allocation, an unreconciled Songoro row with a voucher exception, and stable voucher and ledger counts. Installed verification is tracked on the implementation PR. Keep bank-pilot data comparison, the Finance walkthrough and TCB-STMT-016 open.

**TCB-STMT-05 missed-window catch-up (TCB-STMT-013):** A disposable fixture skips six daily slots, then runs the dispatcher and scheduled worker across three bounded windows with a one-day overlap. It checks contiguous coverage, duplicate suppression, the five-minute catch-up cadence, and return to the regular schedule after a confirmed empty range. Installed results are tracked on the implementation PR. The bank pilot, official statement comparisons and TCB-STMT-016 stay open.

**Exit:** Each account runs on its configured schedule. For accounts scheduled before the agreed morning cutoff, validated statement lines are imported, eligible existing vouchers are reconciled, and the remaining Bank Transactions are open for Finance. If the bank feed or job is delayed, Finance can see the affected dates and the current state. Repeat runs do not create duplicate transactions or allocations.

### Scope and repository alignment

- Track this as a dedicated Songoro statement batch series against `ARCH-002`, `ARCH-006`, `ARCH-007`, `ARCH-008` and `ERP-006`. The statement work contributes to those wider requirements. The existing `TCB-001` CMS live/UAT items have their own acceptance criteria.
- **TCB-STMT-05 / TCB-STMT-015 Morning Summary diagnostics:** The report now shows statement and reconciliation exceptions in separate columns for the same account. The disposable v16 fixture exercises a failed statement preview while scheduled matching is in retry, then verifies that matching recovery clears its own exception and a successful preview clears the statement exception. Five mocked report cases and 50 Python regression tests passed on Python 3.14.11. See the implementation PR for install, migration and worker verification. Keep TCB-STMT-015 open for the rendered Finance walkthrough and TCB-STMT-012 and TCB-STMT-016 open for the bank pilot and sign-off.
- Initial scope is account-statement retrieval and reconciliation evidence. Balance inquiry, transfers, utility and merchant payments, callbacks, automatic creation of accounting vouchers, and a new CSV/XLSX importer are outside this delivery. Finance can continue to use ERPNext's existing statement import for contingency with duplicate review on resumption.
- Proposed first engineering deliverable is one manual date-range import for a single account. Unattended import and reconciliation on each configured schedule follow finance sign-off.

### References

- [TCB Songoro Gateway API, revision 1.1, pages 3–6](https://drive.google.com/file/d/1t1WhkC-I1_6M-WMPlcbfQsqs16Ri970V/view)
- [AV Payments TZ provider contracts](https://github.com/Aakvatech-Limited/av_payments_tz/blob/version-16-hotfix/av_payments_tz/core/contracts.py)
- [ERPNext Bank Transaction](https://docs.frappe.io/erpnext/bank-transaction) and [Bank Reconciliation](https://docs.frappe.io/erpnext/bank-reconciliation)


## 21. TANQR shared engine — TANQR-CORE-01 (2026-12-11)

**Priority:** P0  
**Status:** Open; approved for scheduled engineering processing.  
**Execution:** One coordinated engineering PR against `version-16-hotfix`; include TANQR-01–08. Do not wait for live bank access to implement and test the common engine or open the PR. Record bank-dependent checks separately and keep unverified live capabilities disabled.

### Architecture and scope

- Implement one provider-neutral package under `av_payments_tz/core/tanqr/` for typed models, constants, TLV encoding/decoding, CRC, validation, rendering and integration service. No bank-specific identifiers or transport logic in this package.
- Reuse the existing provider registry, capability contract, company-scoped provider configuration, routing, AV Payment Transaction, AV Payment Attempt, audit, reconciliation and ERPNext posting controls.
- Providers supply approved merchant/acquirer identifiers, reference mappings, expiry and supported modes via adapters. Support locally generated and provider-issued payloads; never assume that a statement-only adapter supports payment collection.
- Reference: [Bank of Tanzania TANQR Code Standard](https://www.bot.go.tz/Publications/Acts%2C%20Regulations%2C%20Circulars%2C%20Guidelines/Guidelines/en/2022081908570183.pdf). Verify the applicable version, normative encoding and field semantics before treating any sample as valid. A supplied IIA Tanzania sample (TZS 1,100,000; stated CRC C2AE) is candidate test evidence only; independently validate declared TLV lengths and checksum, and obtain authoritative positive test vectors.

### Engineering tasks

- [ ] **TANQR-01 — Common engine:** Implement deterministic TLV encoder, strict decoder, nested templates, schema validation and CRC-16/CCITT-FALSE as specified. Validate lengths, character encoding, mandatory/conditional tags, duplicates, amount/currency precision and malformed inputs; preserve leading zeros and handle supported extension tags. Distinguish static/dynamic initiation from provider-enforced single use.
- [ ] **TANQR-02 — Configuration and adapter contract:** Add company/provider/environment-scoped TANQR settings, disabled by default: enablement, acquirer/merchant identifiers, merchant name/city/MCC/postal code, supported QR modes, generation mode, reference mapping and expiry policy. Validate field rules against the standard and approved provider contracts. Reuse permissions and secure storage; do not hardcode identifiers. Follow DocType design and migration governance. **Route prerequisite follow-up:** Provider Configuration validates TZS, the Create Reference operation and an implemented TANQR adapter before saving enabled TANQR. The disposable fixture covers unsupported and capability-only adapters, non-TZS routes, a valid sandbox fixture and attempted removal of Create Reference. Installed results are tracked on the implementation PR. Provider-approved mappings and UAT remain open.
- [ ] **TANQR-03 — ERPNext and rendering:** Provide a shared QR rendering service and authorized generation from Sales Invoice, Payment Request and POS Invoice where supported. Derive amount and currency server-side, validate outstanding/requested amounts, expose QR to print formats and authorized customer views, and persist immutable payload/reference snapshots against existing payment records. Keep static merchant QR separate from transaction-bound dynamic QR. Avoid exposing secrets or unrelated customer information.
- [ ] **TANQR-04 — TCB:** Integrate with the existing TCB CMS collection reference flow through the adapter capability contract. Use only verified merchant/acquirer/reference mappings; do not conflate Songoro statement retrieval with collection registration. Implement mocked contracts and explicit unsupported/disabled responses while bank confirmation remains pending.
- [ ] **TANQR-05 — NMB:** Reuse the identical engine and adapter interface. Confirm whether NMB exposes TANQR acquiring/collection capabilities beyond statement feeds. Implement capability gating and contract fixtures; do not invent APIs, merchant identifiers or reference mapping. Keep production disabled until confirmed.
- [ ] **TANQR-06 — Verification and accounting:** Bind dynamic payloads to authorized payment transactions and provider references; enforce idempotency, expiry/cancellation and safe regeneration according to provider capabilities. Use verified callbacks/polling/reconciliation for settlement; never mark paid from QR generation, scan or CRC. Reuse existing Payment Entry posting and allocation controls, duplicate prevention, amount/currency/account checks and exception review. **TANQR-CORE-01A adds installed first-use, immutable reuse, expiry/source-change rejection, no-accounting-write and normal settlement/receipt regression evidence. Approved provider callbacks, cancellation and duplicate settlement remain open.**
- [ ] **TANQR-07 — Navigation, analytics and onboarding:** Reuse and verify existing Dock, Sidebar, Workspace, Number Cards, Dashboard Charts and Dashboard; add permission-safe QR operational metrics and drilldowns where warranted (generation failures, pending confirmations, expired requests). Document setup, first generation, verification, disablement and recovery for administrators/operators/auditors. Test company isolation and first-use workflow. **TANQR-CORE-01A completes the source and installed-DB engineering path, embeds the existing TANQR card/chart in Workspace content, and verifies operator/company isolation. Rendered role views and live provider first use remain open.** The Desk action availability follow-up checks the route, permissions and collection from all three supported forms before showing **Show TANQR**. Six mocked Desk tests passed. Disposable v16 fixture assertions cover company isolation, ineligible records and the absence of adapter calls and snapshot writes during refresh. Installed verification is tracked on the PR.
- [ ] **TANQR-08 — Engineering verification:** Add authoritative golden vectors, encode/decode round trips, malformed length/checksum and nested-tag rejection, static/dynamic cases, amount precision, provider-issued payload validation, unsupported capability, retry/concurrency and duplicate settlement tests. Run TCB/NMB regressions, Python 3.14 checks, packaging/dependency gates, fresh install and upgrade migration where available. Open engineering PR with exact evidence and missing gates; keep draft where governance requires. No production activation based on simulated results. **TANQR-CORE-01A adds exact-head packaging, fresh-install, upgrade, TCB/NMB regression and installed lifecycle evidence. Authoritative provider vectors, scan testing, concurrency against an approved adapter and bank UAT remain open.**

**TANQR-CORE-01 payment-evidence guard (TANQR-06):** Desk availability, generation and authenticated print stop returning a code after an authenticated callback or linked reconciliation evidence is recorded, even if the collection still reads **Pending**. The disposable fixture replays one callback, checks all three Desk entry points and both print sources, preserves the snapshot and verifies that no Payment Entry or GL Entry is created by the callback or presentation checks. Installed results are tracked on the implementation PR. Provider-approved notification, cancellation, duplicate settlement and bank UAT remain open.

### Separate bank-dependent acceptance gates (not a blocker to starting engineering or opening the PR)

- [ ] **TANQR-UAT-01:** Confirm current TANQR rules and bank-issued merchant/acquirer identifiers, tag mappings, supported static/dynamic modes, reference registration, expiry and single-use semantics with TCB.
- [ ] **TANQR-UAT-02:** Obtain NMB acquiring/collection specification and authorization; confirm capabilities and mappings before enabling its adapter.
- [ ] **TANQR-UAT-03:** Scan approved test QR codes using compatible bank/mobile payment apps, verify displayed merchant and amount, complete sandbox settlement and reconcile to exactly one authorized ERPNext receipt. Test duplicate scans, cancellation, expiry, partial/overpayment and reversals where supported.
- [ ] **TANQR-UAT-04:** Obtain Finance and provider sign-off and explicit production enablement approval.

**Exit criteria:** A single tested shared engine is reusable by TCB, NMB and future providers without duplicated TLV/CRC/rendering code. Provider-specific live behavior remains gated until verified. Existing payment and statement processing remains backward compatible.

**Engineering PR progress (2026-12-11):** Shared strict ASCII TIPS codec, CRC, typed merchant model, opt-in adapter contract and initial unit fixtures committed on the feature branch. TANQR-01/02/08 partially implemented; TANQR-03–07 and full standard coverage remain open. No live capabilities enabled. CI, authoritative full QR vectors, installed tests and bank UAT remain pending. See `docs/tanqr.md`.


**PR #15 follow-up:** Added validated PNG renderer, disabled-by-default configuration switch, immutable transaction payload/timestamp, permission-checked Sales Invoice / Payment Request / AV Payment Transaction actions, authenticated print helper and renderer/adapter fixture tests. TANQR-03 remains partial for POS checkout, customer portal and installed verification. TANQR-02 remains partial for merchant-specific configuration; TANQR-04/05 acquiring adapters await authoritative contracts; TANQR-06 reuses the existing collection lifecycle but integration regression tests remain open; TANQR-07 QR analytics and installed first-use remain open; TANQR-08 tests added but execution evidence pending. Do not mark the batch complete.

### TANQR-CORE-01A — Installed first-use and operational visibility (2026-12-15)

**Priority:** P0 follow-up inside TANQR-CORE-01.

**Status:** Engineering implementation complete in this batch; exact-head CI and the remaining rendered/live gates are recorded on the implementation PR.

- [x] **TANQR-CORE-01A-01 — Installed first use:** On a disposable v16 site, enable a simulated acquiring adapter, generate and reuse one transaction-bound QR from the normal Payment Request/transaction entry point, and verify its immutable payload and authenticated print helper.
- [x] **TANQR-CORE-01A-02 — Isolation and accounting safety:** Verify operator role plus Company User Permission, reject a transaction in another company, changed source amount, expiry and ineligible lifecycle state, and assert generation creates no Payment Entry, GL Entry or settlement state.
- [x] **TANQR-CORE-01A-03 — Operational visibility:** Import and verify the existing TANQR Number Card, Dashboard Chart and Chart Source, embed the card and chart in Workspace content, and validate their pending-count and 30-day status semantics against generated fixture data.
- [x] **TANQR-CORE-01A-04 — Recovery and regression:** Document setup, monitoring and safe disablement; retain the immutable snapshot after disablement; correct the merged Annex static vector's merchant-template length; run TCB collection/settlement/receipt, NMB, fresh-install, base-to-head migration, packaging and uninstall checks on the exact PR head.

**Still open:** TANQR-01–08 remain open wherever the task text requires authoritative provider mappings/vectors, TCB or NMB acquiring adapters, POS/customer portal contracts, rendered role/browser evidence, compatible-app scanning, bank settlement/cancellation behavior, Finance UAT or production approval. TANQR-CX-01 remains on hold and is not part of this batch.

**TANQR-06 / TANQR-08 concurrent display verification:** A disposable v16 fixture exercises the Payment Request and AV Payment Transaction actions on separate database connections, using an authorized operator and simulated acquiring adapter. It checks one adapter invocation, identical QR responses, and persistence of the original payload and timestamp after the second request. Installed-site results are recorded on the implementation PR. Provider-side concurrency, duplicate settlement, approved vectors, and bank and Finance UAT remain open.

**TANQR-02 / TANQR-08 provider payload validation:** Local encoding requires an explicit `None` payload. Adapter contract tests cover supplied payload preservation, empty or malformed values and merchant, reference, amount and mode mismatches. The disposable v16 fixture checks rejection through Payment Request before a snapshot is stored and exercises a valid supplied QR with a store label. The QR renderer uses the library's built-in pure Python factory and no longer declares the Pillow extra flagged by the dependency audit. See the implementation PR for test results. Bank-approved mappings and vectors, compatible-app scanning and provider and Finance UAT remain open.

## 22. Merchant customer experience and extended settlement research — TANQR-CX-01 (2026-12-12)

**Priority:** Deferred / unprioritized (not P0).
**Status:** ON HOLD — research candidate only; explicitly NOT approved for engineering.
**Automation exclusion:** Do not select this batch or any of TANQR-09–19 in scheduled or unattended backlog processing, irrespective of priority, available capacity, or completion of other batches. Do not implement, create engineering PRs, or incorporate this scope into PR #15 until the owner explicitly authorizes this batch. This hold applies to the new scope below only; it does not suspend previously approved TANQR-CORE-01 (TANQR-01–08), existing merchant settlement engineering, or independently approved bank statement batches.

### Reason for deferral

Early-stage requirement based on the 2023 customer experience guideline. Current applicability, provider implementation and adoption of USSD versus mobile apps must be revalidated; do not assume USSD is universally discontinued or that 2023 requirements have been superseded. Prefer interoperable QR and current provider-supported channels. No new development or research execution is authorized at this stage.

### Candidate requirements (all deferred)

- [ ] **TANQR-09:** Merchant alias / Lipa Namba configuration, distinct from merchant ID.
- [ ] **TANQR-10:** QR and optional USSD payment instructions on Sales Invoice and Payment Request, only where currently supported.
- [ ] **TANQR-11:** Common merchant identity lookup capability using documented provider interfaces.
- [ ] **TANQR-12:** Merchant identity verification and mismatch handling.
- [ ] **TANQR-13:** Distinguish customer fees from merchant fees and invoice amounts.
- [ ] **TANQR-14:** Identify and reconcile manual Lipa Namba receipts only when reliable reference evidence exists.
- [ ] **TANQR-15:** English and Swahili payment instructions.
- [ ] **TANQR-16:** Extended cross-provider customer-journey interoperability testing.
- [ ] **TANQR-17:** Extended merchant statement retrieval and scheduling; reuse independently approved statement work, no duplicate implementation.
- [ ] **TANQR-18:** Extended merchant account sweep and fee reconciliation; reuse existing settlement work and avoid duplicate receipts.
- [ ] **TANQR-19:** Unidentified merchant receipts and exception management.

### Release from hold (requires explicit owner approval)

Revalidate the current BoT guideline and applicable TANQR-TIPS Message Guide, TIPS API Integration Guide, TIPS Operation Guide and implementation plan. Confirm actual TCB/NMB support, payment channel usage, merchant alias/reference semantics and business demand. Reconcile overlapping requirements against existing batches, remove obsolete or redundant candidates, assign priorities and obtain explicit owner approval before any engineering.

### References

- [BoT merchant payment customer experience circular, June 2023](https://www.bot.go.tz/Publications/Acts%2C%20Regulations%2C%20Circulars%2C%20Guidelines/Circulars/en/2023062016560668.pdf)
- [BoT customer experience guideline, June 2023](https://www.bot.go.tz/Publications/Acts%2C%20Regulations%2C%20Circulars%2C%20Guidelines/Guidelines/en/2023062016582893.pdf)


## 23. ERP-002A — Sandbox customer status and AV link revocation (2026-12-13)

**Priority:** Phase 1 follow-up after the merged ERP-002 customer handoff.

**Status:** Engineering complete in this batch; exact provider and Finance UAT remain open.

**Scope:** Complete the safe customer-facing portion of the existing Selcom sandbox handoff without adding provider cancellation, callbacks, settlement posting or production enablement.

- [x] **ERP-002A-01 — Customer status entry point:** Add an explicit status action to the existing signed-out sandbox checkout page. Keep the bearer token in the URL fragment and POST it only to the same-origin status method.
- [x] **ERP-002A-02 — Safe provider verification:** Revalidate the current handoff, source amount, company, currency, configuration, approved destination and expiry before querying the provider. Return only waiting, completed, cancelled, rejected or unavailable customer states; expose no order reference, amount, payer or credentials.
- [x] **ERP-002A-03 — No false settlement:** State explicitly that provider completion is not ERPNext settlement. Status checks create no Payment Entry, allocation, settlement evidence or transaction-state change.
- [x] **ERP-002A-04 — Authorized AV revocation:** Let an authorized operator revoke the current AV customer link from Payment Request. Revocation is idempotent and does not claim or attempt provider-order cancellation.
- [x] **ERP-002A-05 — Verification and handover:** Add guest, invalid/replaced/revoked token, role, expiry, source-change, provider-status and no-accounting regression coverage; update the sandbox checkout runbook. Source checks are complete. Disposable-site migration/flow, exact-head CI and rendered signed-out browser evidence are recorded on the implementation PR; keep it draft while any required evidence is pending.

**Remaining ERP-002 gates:** Confirm the merchant's exact sandbox status semantics, callback authentication and cancellation contract; implement provider cancellation only from an approved contract; verify settlement independently; complete signed-out sandbox and Finance UAT. No production activation is authorized by this batch.

## 24. ERP-003A — Finance-reviewed draft receipt preparation (2026-12-14)

**Priority:** Phase 1 accounting control after provider verification and reconciliation.

**Status:** Engineering complete in this batch; rendered role checks, live bank evidence and Finance UAT remain open.

**Scope:** Prepare an exact ERPNext Payment Entry draft from an existing verified collection without automatically saving, submitting, linking or posting it.

- [x] **ERP-003A-01 — Eligibility and locking:** Restrict preparation to authorized inbound transactions that are Succeeded, Reconciled, provider-Verified, unposted and linked to one submitted Sales Invoice or Sales Order. Lock the transaction and source during preparation and reject unresolved settlement exceptions.
- [x] **ERP-003A-02 — Standard ERPNext mapper:** Use ERPNext v16 `get_payment_entry` with the verified settled amount and configured company bank ledger. Revalidate company, customer, currency, Mode of Payment, source allocation, Payment Request and matched settlement date.
- [x] **ERP-003A-03 — Finance-controlled posting:** Return an unsaved Payment Entry with the provider reference and source allocation. Do not insert, submit, link, post GL entries or change AV accounting status. Keep the existing submitted-entry linking control as a separate action.
- [x] **ERP-003A-04 — Invoice and advance coverage:** Support one linked Sales Invoice receipt and one linked Sales Order advance through their native Payment Requests. Reject source-less collections rather than guessing a customer or allocation.
- [x] **ERP-003A-05 — Roles and company isolation:** Require the AV Payments Administrator/Operator role, company access, source read access and ERPNext Payment Entry create permission. Navigation does not grant accounting permissions.
- [x] **ERP-003A-06 — Entry point, verification and onboarding:** Add **Prepare Draft Payment Entry** to the existing AV Payment Transaction form, update the TCB CMS runbook and cover permissions, changed amounts, invoice/advance mapping, no database write and existing manual link/cancel regressions. Exact-head CI and migration evidence are recorded on the implementation PR; keep it draft while required rendered or live evidence is pending.

**Remaining ERP-003 gates:** Multi-source and partial allocation, customer advances without a Sales Order, unidentified/unallocated receipts, automated submission/posting, callback authorization, foreign party-account currencies, live provider evidence and Finance accounting sign-off remain open. No production activation is authorized by this batch.
