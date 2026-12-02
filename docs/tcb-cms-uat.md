# TCB CMS acceptance tests and release

Use a TCB-approved sandbox or a pilot explicitly designated by the bank. Configure AV Payments for that environment using [TCB CMS setup](tcb-cms.md). Assign owners for bank onboarding, ERPNext operations and accounting approval before the session.

| Confirm with TCB | Record for the test session |
| --- | --- |
| Environment and access | Registration, cancellation and reconciliation endpoints. Approved collection profile, partner credential and reconciliation credential. Network rules, quotas and test payer or channel. Transfer credentials and credential-bearing URLs through the approved secret channel. |
| Reference contract | Account identifiers for each operation, approved reference prefix and length, related references, expiry key and date format, and case-sensitive Exact and Partial values. |
| Notifications | Confirm shared-token support in the `Authorization` header for this profile. Confirm the exact header syntax, acknowledgement and retry behavior, approved source restrictions and how to exercise valid and invalid deliveries. |
| Settlement | Settlement timezone and date boundaries, gross and net amounts, fees, reversals and whether a previously delivered `ptid` can change. |

If TCB confirms token authentication, configure the trusted ingress to validate the bank's `Authorization` header and replace any inbound `X-AV-Payments-Token` with the separate token configured in AV Payments. Verify rejection of missing or incorrect bank credentials before enabling notifications.

## Run sheet

Record the outcome and a redacted evidence reference for each test. Keep transaction and ERPNext document identifiers in the restricted UAT record.

| Test | Expected result |
| --- | --- |
| Exact collection | Registration reaches Pending. The callback supplies evidence. A matching bank settlement changes the collection to Succeeded once. |
| Partial collection | The first installment leaves a balance and the second reaches the requested total. Replaying an overlapping reconciliation period leaves the total unchanged. |
| Related reference and expiry | Confirm the parameters on the bank side and record how the bank handles late payments and settlement date boundaries. |
| Cancel an unpaid reference | The bank accepts cancellation and ERPNext records it. A collection with payment evidence cannot be cancelled through the app. |
| Missing, invalid and duplicate callback | Ingress rejects missing and invalid credentials. An identical valid payload creates one event. A conflicting payload with the same bank ID is rejected. |
| Bank rejection and timeout | A clear rejection displays a safe error. An indeterminate mutation requires operator review before another request. Use a bank-approved simulation for timeouts. |
| Settlement exceptions | Test mismatched amounts, out-of-scope accounts, overlapping dates and changed bank rows. Compare results with the statement. |
| Receipt and reversal | Attach a submitted ERPNext receipt to a reconciled collection and verify the bank and receivable ledgers. For a Sales Invoice, verify the allocation and outstanding balance. Cancel the receipt and verify the GL reversal, audit entry and cleared association. |
| Fees and bank reversals | Record Finance's approved treatment and verify gross versus net amounts against the statement and GL. |
| Rotation and stop control | Rotate test credentials and confirm previous callback-token overlap and expiry. Disable the route and confirm queued operations are held. |

Record the tested commit, environment, bank acceptance reference, accounting approver and date. Document any open exceptions and their disposition. Follow [the release process](../CONTRIBUTING.md) after approval. Initialize `version-16` at the approved revision and enable production processing after site configuration and the approved smoke check.
