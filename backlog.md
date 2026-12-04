# AV Payments Tanzania - Development Backlog

**App:** `av_payments_tz`  
**ERP framework:** Frappe / ERPNext v16  
**Development branch:** `version-16-hotfix`  
**Production branch:** `version-16` (future controlled promotion; no direct feature PRs)  
**Initial provider integration:** **TCB CMS**  
**Last updated:** 2026-12-02
**Status convention:** `[x]` implemented with repository or test evidence; `[ ]` open. Verification requiring a live site or the bank is tracked explicitly below.

## 1. Product boundary and design decisions

- One installable Frappe app named `av_payments_tz` hosts Tanzanian bank integrations. TCB CMS is the active delivery scope.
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
- Additional bank integrations are deferred until requested. Mobile money is out of scope.
- [x] Keep each provider's configuration, payloads, signing, errors and reconciliation format isolated.
- [x] Review shared-core changes for backward compatibility with existing providers before merge.

## 7. Execution order / proposed PR batches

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

## 9. Verification and remaining gates

- Contract tests cover the register, cancel, reconcile and notification payloads, TLS and hostname configuration, timeout classification, amount precision and state transitions.
- On a disposable Frappe 16.62.0 / ERPNext 16.61.0 site, verified fresh install, migration, disable, company isolation, duplicate notification handling, deduplicated partial settlements, cancellation and uninstall. The bank responses in this test were simulated.
- Verified role-based navigation and rendered Number Cards, charts and Dashboard in both Frappe chart modes on the disposable site. A real HTTP request with invalid callback credentials returned `401`.
- The GitHub contract checks and the ERPNext install, migrate and uninstall job passed on the implementation commit. [CI results](https://github.com/Aakvatech-Limited/av_payments_tz/actions/runs/46711377150)
- TCB CMS v0.6 supplies no sandbox URL or bank-side callback signing scheme. Bank-approved credentials and notification ingress, bank UAT, and accounting sign-off remain open. Global processing starts disabled.
- The production branch will be initialized at the first approved release promotion.

## 10. Reconciliation operator enhancements (2026-12-04)

- [x] REQ-REC-01: Preview saved provider configuration for a 1–31 day period without importing settlements or posting accounting entries; administrator/company access only; account-filtered totals and up to 100 normalized rows; elapsed time and safe provider error code.
- [x] REQ-REC-02: Retry existing queued or failed run through an administrator-only action; preserve cumulative attempt numbering, existing attempt records, circuit breaker and worker row locking; enqueue after commit.
- [ ] REQ-REC-03: Verify both actions on disposable site and production-approved TCB connectivity; test concurrent retries, role/company isolation, duplicate rows and failure handling. Preview does not expose raw response or separate connection timing.

## 11. TCB connection settings and diagnostics

- [x] REQ-REC-04: Configurable connection/read timeout defaults of 15/60 seconds, bounded validation, diagnostic flags, and legacy zero fallback.
- [x] REQ-REC-05: Safe diagnostic metadata on worker and preview attempts; no raw URLs, credentials or bank payloads. Preserve mandatory worker audit and circuit breaker.
- [x] REQ-REC-06: Show API host, profile ID, prefix and timeout settings in the TCB child grid; exclude password fields.
- [ ] Verify unit tests, clean install, migration, grid rendering and live connectivity. Preview diagnostic audit is optional and not a settlement import.
