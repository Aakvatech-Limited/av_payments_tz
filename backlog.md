# AV Payments Tanzania - Development Backlog

**App:** `av_payments_tz`  
**ERP framework:** Frappe / ERPNext v16  
**Development branch:** `version-16-hotfix`  
**Production branch:** `version-16` (future controlled promotion; no direct feature PRs)  
**Initial provider integration:** **TCB CMS**  
**Last initialized:** 2026-12-01  
**Status convention:** `[ ]` pending; `[x]` completed and verified. Everything listed below is planned, not implemented.

## 1. Product boundary and design decisions

- One installable Frappe app named `av_payments_tz` hosts reusable Tanzanian bank and mobile-network-operator integrations.
- A **provider-neutral shared core** owns administration, configuration, provider registry, routing, security controls, audit, canonical payment lifecycle, reconciliation coordination, operations UI, and ERPNext integration contracts.
- Each provider gets a **self-contained module/package within the app**. **TCB CMS is the first module.** Later banks/MNOs are additional packages, not separate installable Frappe apps by default. Split a provider into an independent app only if deployment, ownership or dependency isolation later requires it.
- Do not put TCB-specific endpoints, payload fields, tokens, mapping logic or status codes in the shared core.
- Keep `csf_tz` focused on Tanzania-wide statutory/localization concerns. Integration with `csf_tz` must be optional and explicit; avoid dependency cycles or duplicated DocTypes/hooks.
- ERPNext remains the accounting system of record. Do not silently create or submit Payment Entries on unverified messages; apply explicit permissions, company isolation and configured matching/posting policies.
- Provider API details, payment directions, authentication mechanisms and callbacks must be validated against the TCB CMS API specification before implementation. No API contract is assumed by this planning document.

## 2. Suggested module boundary (subject to inspection of generated Frappe scaffold)

```text
av_payments_tz/
  av_payments_tz/
    core/                     # provider-neutral services/contracts
      routing/
      security/
      payments/
      reconciliation/
      audit/
    providers/
      tcb_cms/                # FIRST PROVIDER: TCB CMS adapter
      # other banks/MNOs added later
    ...                       # standard Frappe modules, DocTypes, fixtures and hooks
  backlog.md
```

The exact import paths and DocType module layout will be finalized when the app scaffold exists. Preserve Frappe's generated structure and standard JSON/permission export conventions.

## 3. Phase 0 - App foundation and governance

- [x] Initialize repository with README.
- [x] Create `version-16-hotfix` development branch.
- [x] Create initial architecture and execution backlog.
- [ ] Generate/verify valid Frappe v16 installable app scaffold (`hooks.py`, `modules.txt`, `pyproject.toml`, package layout, install metadata).
- [ ] Document supported Frappe/ERPNext versions and dependency policy.
- [ ] Review Aakvatech `frappe-maintenance` CI/coding rules; configure applicable test, lint, migration, security and conventional-commit checks.
- [ ] Establish contributor instructions, changelog/versioning and release process.
- [ ] Confirm production `version-16` initialization and hotfix-to-production promotion policy when ready.
- [ ] Add tests covering fresh install, migrate, uninstall/disable and permissions.

## 4. Phase 1 - Shared core (`av_payments_tz`)

### 4.1 Administration and settings

- [ ] Create a central **AV Payments Settings** Single DocType for global feature flags, operational defaults, safe retry limits and retention settings.
- [ ] Create an **AV Payment Provider** registry: provider code, type (bank/MNO), active flag, adapter path/identifier, capabilities, and optional supported operations.
- [ ] Create **AV Payment Provider Configuration** scoped by company and provider: enabled operations, bank account/payment mode mapping, environment (sandbox/production), routing priority, callback settings and capability overrides.
- [ ] Keep provider secrets in Frappe Password/secure secret storage, not plaintext fields, logs or fixtures.
- [ ] Define provider credentials segregation, rotation and environment switching.
- [ ] Create an administration Workspace and role permissions for payment administrators versus operators/auditors.

### 4.2 Shared payment model

- [ ] Define canonical **AV Payment Transaction** (external references, direction, purpose, amount/currency, company, provider, lifecycle state, related ERPNext document, time stamps).
- [ ] Define **AV Payment Attempt / Request Log** with sanitized payload excerpts, trace IDs, retries and outcome. Decide child table vs separate DocType based on lifecycle and volume.
- [ ] Define **AV Payment Event** for inbound callbacks/poll results with durable event IDs and redacted content.
- [ ] Define **AV Payment Routing Rule** for company, provider, operation and priority; detect ambiguous and unavailable routes.
- [ ] Define **AV Payment Reconciliation Run / Item** for matching external settlements against transactions and ERPNext entries.
- [ ] Define explicit state transitions: created -> queued -> submitted -> pending -> succeeded/failed/expired, plus reconciliation and reversal handling. Confirm provider-specific mapping.
- [ ] Specify idempotency keys and unique constraints for outgoing requests, callbacks, retries and ERPNext postings.
- [ ] Define currencies, amount precision, timezone, company boundaries and correlation IDs.

### 4.3 Provider-neutral services

- [ ] Define adapter contract (capabilities, authenticate/sign, initiate, query status, parse webhook, normalize errors, reconcile), with unsupported operations explicitly signaled.
- [ ] Implement provider registry and adapter resolver.
- [ ] Implement deterministic routing with explicit configuration errors and no silent fallback.
- [ ] Implement queue scheduling, bounded exponential retries, timeouts, circuit-breaking policy and operator reprocessing.
- [ ] Implement webhook gateway with signature/auth verification, replay protection, event deduplication and rapid acknowledgment.
- [ ] Implement sanitized structured logging, immutable operational audit trail and alert thresholds.
- [ ] Implement company-aware permissions and validation at every API/service boundary.
- [ ] Implement reconciliation framework and exception workflow without automatic accounting write-offs.
- [ ] Add operational dashboards for queues, failures, pending confirmations and unreconciled transactions using verified permission-safe data.
- [ ] Map ERPNext Bank Account, Mode of Payment, Payment Entry, Sales Invoice and relevant reference documents only where applicable and confirmed.
- [ ] Keep provider adapters testable with fixtures/mocks and no live secrets.

### 4.4 Navigation, analytics and operational UX

- [ ] Apps/Desktop entry, Dock, module Sidebar and standard Workspace covering Setup, Operations, Exceptions and Reports.
- [ ] Number Cards for permission-filtered pending, failed and unreconciled counts; display counts as numbers, amounts in correct currency.
- [ ] Dashboard Charts / Sources with defined date basis and aggregation (volumes and amounts by provider/status).
- [ ] Standard Dashboard and embedded Workspace visualization, with verified links and per-role access.
- [ ] Validate exports, imports and rendered UI on a Frappe v16 site before marking complete.

## 5. Phase 2 - First provider: TCB CMS

**Scope:** Implement Tanzania Commercial Bank CMS as the first bank-specific adapter under `providers/tcb_cms`, using the supplied TCB CMS integration specification as the source of truth after it is reviewed and the exact contract is confirmed.

### 5.1 API contract discovery

- [ ] Inventory TCB CMS API endpoints, API versions, methods, request/response schemas, authentication, signing, certificate requirements, callback mechanisms and status semantics.
- [ ] Confirm supported inbound collections, outbound payments, account statements/status inquiries, bulk uploads and transfers **only if** the specification supports them.
- [ ] Confirm sandbox/production URLs, onboarding process, account identifiers, webhook registration, rate limits and allowed IPs.
- [ ] Define field-level mappings between TCB CMS messages, canonical transactions and ERPNext documents.
- [ ] Confirm settlement timing, bank fees, reversals, duplicate callbacks and partial or failed payments.

### 5.2 TCB CMS adapter implementation

- [ ] Implement TCB-specific configuration as an extension/child of shared provider configuration, with no duplicate global settings.
- [ ] Implement authentication/signature or certificates per the verified TCB spec; support secret rotation.
- [ ] Implement HTTP transport, timeouts, error mapping, status normalization and correlation metadata.
- [ ] Implement TCB callback/polling handlers **only for verified endpoints**, delegating generic verification/deduplication to the core.
- [ ] Implement the first prioritized TCB business operation after API-capability confirmation.
- [ ] Implement TCB reconciliation/statement mapping if exposed by the bank's approved API or file format.
- [ ] Provide sample sanitized payloads, contract tests and mock server tests.
- [ ] Run sandbox end-to-end tests, negative tests, reconciliation tests and accounting/UAT sign-off before enabling production.

### 5.3 Operational readiness

- [ ] TCB setup instructions, permissions, credential handling and troubleshooting notes.
- [ ] TCB-specific drilldowns linked from common operations dashboards (no duplicated global dashboards).
- [ ] Verify callback authenticity, duplicate handling, isolation by company, retries, recovery and safe reprocessing.
- [ ] Confirm bank approval/UAT and explicitly record unsupported operations.

## 6. Phase 3 - Additional banks and MNOs (future)

- [ ] Establish adapter onboarding checklist and compatibility/contract tests.
- [ ] Add additional banks one provider at a time after TCB core and interfaces stabilize.
- [ ] Add MNO payment rails using the same common transaction/router model, while respecting differing payment initiation and callback patterns.
- [ ] Keep each provider's configuration, payloads, signing, errors and reconciliation format isolated.
- [ ] Review shared-core changes for backward compatibility with existing providers before merge.

## 7. Execution order / proposed PR batches

| Batch | Target | Deliverable | Status |
| --- | --- | --- | --- |
| P0 | App foundation | Frappe scaffold, CI, migration/install tests, module structure | Pending |
| C1 | Shared core | Provider registry, global configuration, roles, secure credentials | Pending |
| C2 | Shared core | Canonical transaction/event/attempt model and adapter interface | Pending |
| C3 | Shared core | Routing, webhook security, retries, auditing, reconciliation | Pending |
| C4 | Shared core | Admin navigation, Workspace, operational analytics and dashboard | Pending |
| T1 | TCB CMS | Specification review, API matrix and field mappings | Pending |
| T2 | TCB CMS | Credentials/transport and first approved API business flow | Pending |
| T3 | TCB CMS | Callback/status handling, reconciliation and exception management | Pending |
| T4 | TCB CMS | Tests, sandbox UAT, docs, release readiness | Pending |
| F1+ | Future providers | Other banks/MNOs one integration at a time | Not started |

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

## 9. Current status

**Repository initialized. Architecture and development work are not yet implemented.**  
**First planned functional provider:** TCB CMS.  
**Next recommended delivery:** P0 (app scaffold) followed by C1 (shared administration and provider configuration), then T1 (TCB API contract verification).  
