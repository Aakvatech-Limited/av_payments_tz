# AV Payments Tanzania

`av_payments_tz` is a Frappe/ERPNext v16 app for Tanzanian payment providers. The shared core handles routing, queueing, audit, reconciliation and Desk operations. TCB CMS is the first adapter and supports inbound collection references in TZS.

## Installation

Use matching Frappe and ERPNext v16 branches on Python 3.14. The app uses the native Dock and Sidebar model introduced in Frappe 16.50. The source was checked against Frappe 16.62. ERPNext is required. The app has no dependency on `csf_tz`.

```bash
bench get-app --branch version-16-hotfix https://github.com/Aakvatech-Limited/av_payments_tz.git
bench --site <site> install-app av_payments_tz
bench --site <site> migrate
```

Open **AV Payments** from Desk. The app starts disabled. Assign one of the roles below and grant Company User Permissions that apply to all DocTypes to each non-Administrator user.

| Role | Access |
| --- | --- |
| AV Payments Administrator | Configure providers and routes, start reconciliation, resolve exceptions and review audit |
| AV Payments Operator | Request and cancel references, view settlement results and link authorized ERPNext receipts |
| AV Payments Auditor | Read transactions, reconciliation and operational audit records |

ERPNext permissions apply independently when using Company, Sales Invoice, Bank Account, Mode of Payment or Payment Entry records.

- [TCB CMS setup, mappings and UAT](docs/tcb-cms.md)
- [Contributing and releases](CONTRIBUTING.md)
- [Backlog and verification status](backlog.md)

- [NMB statement feeds and reconciliation](docs/nmb-statements.md)
- [TCB Songoro statements and reconciliation](docs/tcb-songoro-statements.md)
