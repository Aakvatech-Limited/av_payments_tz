# Contributing

Open feature and fix PRs against `version-16-hotfix` with conventional commit subjects. Keep provider-specific fields, wire formats and status codes in the provider package. Use permission-aware Frappe ORM queries, encrypted Password fields and sanitized audit messages. Tests must run with fixtures or fake transport credentials.

For a new provider, document the bank contract, operations, environment, callback authentication, stable identifiers, retry safety, currencies and accounting boundaries. Implement the `Adapter` contract, register its adapter class and a provider record, and ship the appropriate provider configuration fields. Test each supported operation, explicit rejection of unsupported operations, route isolation, replay behavior and backward compatibility with existing adapters. Add the provider after the preceding integration passes its release gate.

## Checks

```bash
python -m unittest discover -s av_payments_tz/tests -p 'test_unit*.py'
ruff check av_payments_tz
ruff format --check av_payments_tz
```

Use an isolated ERPNext v16 site to verify install and migration. Set `allow_tests` only on a disposable site before running `av_payments_tz.tests.smoke.verify_flow`; that check creates companies and test transaction records. Review the Desk app, Dock, Sidebar, Workspace, cards, and Dashboard as a user in each application role. CI runs the installation and API workflow with a simulated bank.

## Releases

Update the version in `pyproject.toml` and `av_payments_tz/__init__.py` together, and add a changelog entry. Promote an approved hotfix revision to `version-16` after CI, migration and bank/accounting UAT pass. The initial production branch and release tag are created during that promotion. Disable payment processing in settings to pause workloads without removing audit records. App uninstall removes app-owned data and should follow a backup on a real site.
