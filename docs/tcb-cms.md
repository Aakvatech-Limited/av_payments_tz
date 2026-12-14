# TCB CMS collections

The implementation follows Tanzania Commercial Bank's Cash Management Solution API v0.6. The app uses inbound collections only.

| Operation | Documented contract | App behavior |
| --- | --- | --- |
| Register reference | HTTPS POST form with partner code, collection profile, reference, payer name, mobile, description and optional amount, payment option, related reference and expiry | Queues an Exact or Partial TZS collection. Sends an amount on every registration. Uses `expireDate` by default, with an explicit `expDate` override because the PDF uses both spellings. |
| Instant payment notification | Inbound JSON POST with status and a transaction object | Requires an authenticated forwarder. Deduplicates bank transaction IDs within a profile. Records evidence only. |
| Reconcile | HTTPS POST form with `partnerCode`, `startDate` and `endDate`; response rows include `ptid`, `acct_no`, reference, gross amount and transaction date | The credential mapped to the reconciliation form's `partnerCode` is separately configured because the bank describes it as an account identifier. Identifies rows by profile and `ptid`, requires the configured collection account and treats rows as TZS. |
| Cancel | HTTPS POST with JSON `partnerCode`, `acctNo` and `refNo` | Queues cancellation of a pending reference with no recorded payment evidence. Stores the confirmed result or puts ambiguous results in Review. |

The specification provides a live endpoint host and no test URL. TCB must supply approved endpoints and credentials and confirm reference length and prefix, the expiry parameter and date format, the reconciliation credential, the meaning of the account fields, callback sending/acknowledgment, throughput limits and settlement timing. The spec does not document payouts, transfers, bulk uploads, standalone status queries, statement APIs beyond collection reconciliation, or a reversal feed. Fees are not deducted from the gross collection or posted automatically.

## Configure a company

1. Assign AV Payments roles and Company User Permissions that apply to all DocTypes. Keep ERPNext's accounting permissions in place.
2. In **AV Payment Provider Configuration** select `tcb_cms`, your company, the environment, TZS, the ERPNext company Bank Account and a Mode of Payment mapped to its ledger. Add one TCB settings row. Enter the bank profile, approved reference prefix, partner and reconciliation credentials, and complete endpoint URLs supplied by TCB. The partner and reconciliation credentials and URLs use encrypted Password fields. Keep each profile unique within its environment.
3. On a bench with bank-approved test endpoints, set `tcb_cms_sandbox_hosts` to a JSON array of approved hostnames in site configuration. The production host is the TCB partner host in the specification. Both require certificate validation, HTTPS on port 443 and no redirects.
4. Enable the configuration and list the capabilities to use, one per line. Add routing rules if a company has multiple configurations for an operation. Lower priority numbers take precedence. A tied or unavailable winning route stops the request for review.
5. In **AV Payments Settings** choose the environment and enable processing. Selecting Production also requires Allow Production. Leave this setting off until the release gate is met.
6. If TCB confirms an authentication mechanism, configure the approved ingress/forwarder to verify the sender and inject `X-AV-Payments-Token`. Its destination is `/api/method/av_payments_tz.core.webhook.notification?configuration=<configuration-id>`. Configure a high-entropy callback secret in Frappe and the forwarder. Rotate by setting a new token and, when a brief overlap is required, saving the old token and its expiry. Strip inbound copies of the forwarding header and enforce a 16 KiB request limit at ingress. Leave **Receive Notifications** off until the forwarding route is approved and tested. Reconciliation works independently.

At the existing notification endpoint, send one UTF-8 JSON object with unique field names at every level. Duplicate keys and non-finite numbers return HTTP 400. For an event accepted by this revision, a retry with the same bank transaction ID and the same evidence (including the same instant expressed with another UTC offset) returns the original outcome. Changed evidence under that ID returns HTTP 409. Events recorded by earlier revisions retain their original fingerprints. Resend the original normalized fields and timestamp offset for those events. Review the company-scoped evidence in **AV Payment Events**. Callback acceptance records evidence for reconciliation. It does not post a receipt.

## Operate and reconcile

- From **Collections**, choose **Request Collection**. An optional submitted Sales Invoice must belong to the same company and currency and have sufficient outstanding balance. Each request has a stable idempotency ID and related references must be from the same configuration. Queued collections are picked up on the next scheduler pass.
- A successful reference registration reaches Pending. Forwarded messages are evidence for troubleshooting and cancellation checks. They never create a Payment Entry or confirm settlement.
- Choose **Start Reconciliation** from the company configuration and select up to 31 calendar days. Check the run count and the Settlements list. A run's drilldown lists items first observed in that run. Overlapping imports deduplicate previously seen bank rows. Rows for other accounts contribute to the exception count without storing their details. An exact collection succeeds on the matching amount. Partial payments aggregate until the requested total is reached. Mismatches, additional amounts and changed bank rows require review.
- After bank verification and reconciliation, open the AV Payment Transaction and choose **Prepare Draft Payment Entry**. This uses ERPNext's standard Payment Entry mapper for the linked Sales Invoice or Sales Order, rechecks the customer, company, currency, amount, mapped bank ledger and Mode of Payment, then opens an unsaved draft. An AV Payments Administrator or Operator must also have ERPNext permission to create Payment Entries and read the source documents. Finance verifies, saves and submits the draft; the action itself makes no accounting entry.
- Use **Link Submitted Payment Entry** after submission. The submitted receipt must still match the collection company, mapped bank ledger, Mode of Payment, currency, received amount and single source allocation. A submitted receipt can link to one collection. Cancellation of a linked Payment Entry clears the association and records the event in Request Audit.
- Check **Request Audit** and **Notifications** for trace IDs, safe error codes and matching evidence. Safe transport failures have bounded exponential backoff, and repeated transient errors pause the route temporarily. A request with an indeterminate result goes to Review. Confirm its outcome with TCB before closing it. An accounting correction or bank reversal is handled by accounting staff and recorded against the relevant exception.
- Disable the relevant route or global processing to pause future requests. In-flight requests might already be at the bank. Do not change provider account identity on a used configuration. To rotate encrypted endpoint URLs and codes on a used profile, first confirm they refer to the same collection account.

## UAT and release evidence

Use the [TCB CMS acceptance run sheet](tcb-cms-uat.md) to record bank contract confirmations, test results and approval.

On a bank-approved test environment or supervised pilot, capture a successful Exact and Partial collection, related reference and expiry, confirmed cancellation, duplicate and invalid notification, duplicate settlement periods, and an amount mismatch. Confirm company and role isolation, timeout recovery, credential rotation, fee treatment, manual Payment Entry linking and an accounting reversal. Verify the Workspace and Dashboard render after migration. Get a bank onboarding and accounting sign-off for the environment before enabling production.

## Metrics

| Signal | Definition |
| --- | --- |
| Pending | Count of queued, submitted or pending collections |
| Failed or In Review | Count of failed collections and collections requiring review |
| Unreconciled | Count of unsettled queued, submitted, pending, review and expired collections |
| Collections by Status | Count of collections grouped by current status, created in the last 30 site calendar days |
| Collected TZS by Provider | Sum of reconciled TZS collections by provider that completed in the last 30 site calendar days |

Each metric respects Frappe document and company permissions. The Number Cards display counts. The amount chart displays TZS only and never combines currencies.
