# Batlokoa company lending

Build the employee Flutter entry point with `flutter build web --release --target lib/company_web.dart --dart-define=STAFF_LENDING_ENABLED=true`. Route /api/ to the same-origin Batlokoa gateway including its HTML, CSS and JS assets. Keep the employee tab open for the existing staff tools. The lending workspace opens separately and uses the existing staff session. No access token goes to the web application.

## Deployment controls

Configure the existing employee login, verified Batlokoa company, pinned LoanHub key and persistent staff session store. The gateway uses the existing pinned origin https://api.loanhub.co.ls for company deployments. Leave the unverified-owner exception off. BATLOKOA_LENDING_MODE controls the independent release.

| Value | Access |
| --- | --- |
| Unset | Disabled |
| read | Staff views, documents and reports |
| origination | Read plus application, credit committee, product, contract and due-date actions |
| cash | Read plus cash repayments, settlements and payouts |
| full | All implemented actions, subject to role and branch |

The attendance staff-context endpoint currently supports a narrower role list than LoanHub's membership endpoint. Dedicated finance, treasury and collections users need verified branch memberships on the membership path. Owner Copy cannot configure products. Branch staff cannot read the unfiltered company contract list. No committee overrides are exposed. Hosted testing must verify company membership, contract signing, prerequisites, payment reconciliation and error recovery before enabling cash operations.

## Validation and coverage

Run `python -m pytest -q backend/tests/test_company_lending.py` and, with Playwright Chromium installed, `python -m scripts.check_lending_web`. Both use fixtures. These tests never issue credit or post payments against a live ledger. The browser displays totals only for filtered rows on the displayed page. LoanHub limits application and contract results to the latest 500 and cases to 250. The new application selector uses the first 100 products.

The following method and path pairs were checked against LoanHub's public OpenAPI document on 22 December 2026. They are relative to /api/v1/. This checks route availability only. LoanHub remains the authority for permissions, business rules and posting. Keep platform administration, unrelated tenants, external payment providers, exceptional overrides and destructive reversals outside this gateway.

```text
GET loans/
GET loans/by-reference/{loan_reference}
GET loans/{loan_id}
GET company-clients
GET company-clients/{account_id}
GET loan-products/
GET loan-products/{product_id}
POST loan-products/
PATCH loan-products/{product_id}/activate
PATCH loan-products/{product_id}/deactivate
GET professional/direct-applications
GET professional/direct-applications/{application_id}
POST professional/direct-applications/{application_id}/review
POST professional/direct-applications/{application_id}/approve
POST professional/direct-applications/{application_id}/reject
POST origination/applications
GET origination/applications/{application_id}/workspace
POST origination/applications/{application_id}/submit
GET credit-committee/cases
GET credit-committee/cases/{case_id}
POST credit-committee/intake/{application_id}
POST credit-committee/cases/{case_id}/assessment
PUT credit-committee/cases/{case_id}/vote
POST credit-committee/cases/{case_id}/finalize
GET credit-committee/cases/{case_id}/credit-memo.pdf
POST origination/loans/{loan_id}/contract
GET origination/contracts
GET origination/contracts/{contract_id}/pdf
GET loans/{loan_id}/disbursement-integrity
POST loans/{loan_id}/disburse
GET loans/{loan_id}/documents/loan-information.pdf
GET loans/{loan_id}/documents/payment-history.pdf
GET loans/{loan_id}/documents/repayment-schedule.pdf
GET loans/{loan_id}/payment-slips
GET loans/{loan_id}/payment-slips/by-payment/{payment_id}.pdf
POST loans/repayments/preview
POST loans/repayments
PATCH loans/{loan_id}/installments/{installment_id}/due-date
GET loans/{loan_id}/early-settlements
POST loans/{loan_id}/early-settlements/quote
GET loans/{loan_id}/early-settlements/review
POST loans/{loan_id}/early-settlements/review/{request_id}
POST loans/{loan_id}/early-settlements/{settlement_id}/pay
GET loans/reports/loan-cash-statement.pdf
GET loans/reports/monthly-payments.pdf
```

## Client verification

Requires LoanHub #972 before enabling the review UI. Open Clients → Open → KYC review.
GET and PATCH company-clients/{account_id}/kyc-review are scoped to the active account.
Only a company owner, owner copy or administrator in origination or full mode can
record a completed review. Check the original evidence and screening results externally.
Use a case reference only. The reference is audited and does not upload documents
or perform automated verification. Escalate expired, failed, flagged and conflicting
company profiles. Refresh after a stale review. Verification does not submit or approve a loan.
