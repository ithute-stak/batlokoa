# Batlokoa company lending

Build the employee Flutter entry point with `flutter build web --release --target lib/company_web.dart --dart-define=STAFF_LENDING_ENABLED=true`. Route /api/ to the same-origin Batlokoa gateway including its HTML, CSS and JS assets. Select Loans in the Flutter staff workspace or open Loan management from Home or Clients. The lending panel uses the same HTTPS origin and employee session. Flutter controls desktop navigation and a compact mobile section picker. Leaving Loans or signing out removes the panel. Save work before changing sections.

The existing lending screens run inside a Flutter HTML platform view. Only workspace.html allows same-origin framing. Other pages retain their existing frame restrictions. The host and panel exchange navigation keys on the frame element. They never exchange credentials, permissions or financial records. The gateway rechecks staff verification, company and branch access on every operation. An authenticated employee whose staff identity remains unverified will still see the verification requirement inside the panel.

Deploy the gateway before the Flutter web build. Keep the web build's existing attendance flags. The embedded UI omits customer KYC actions, activation codes, disbursements and repayment entry. Keep the server in origination or read mode. This integration does not change standalone service permissions.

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

## Company dashboard and portfolio

The staff workspace opens on the dashboard. Each overview request checks the employee session, staff context and verified membership once. The gateway uses that same identity for all pages within the request, with LoanHub authorization and tenant and branch checks on every page. No verification decision is cached across requests. The five overview reads together use ten authentication checks in attendance mode. Login and other requests share this budget. A temporary authentication limit returns HTTP 429 with Retry-After. The UI retries a current read once, never a write. Duplicate pages or an incomplete portfolio fail without showing partial totals. No new environment variables or migrations are needed. Keep the deployment in `origination` or `read` mode to block cash actions.

* The gateway reads `GET loans/`, `GET branches/` and, for company-wide managers only, `GET company-staff/` in batches of 100. Staff coverage counts active memberships with an active account. No staff contact information is returned. Missing directory data is labelled separately.
* The branch selector, status chart, ageing buckets and upcoming instalments open filtered loans. The portfolio supports reference and folio search, risk and channel filters, sorting, drill-down and a CSV of all matching rows. Treat downloaded CSVs as confidential. Opening a row retrieves the current scoped schedule through `GET loans/{loan_id}`.
* Outstanding sums balances on active and defaulted loans. Overdue exposure sums their positive balances flagged by LoanHub, not just the instalments in arrears. Age uses the oldest unpaid date, skipping paid, waived and superseded instalments. Unknown age means there is no qualifying past due date. Upcoming covers today through six days ahead in Lesotho.
* Review queues summarise the authorised applications and credit committee endpoints and label capped results. They are hidden when a particular branch is selected. Portfolio totals are withheld on failed, duplicate or date-crossing loan pages. LoanHub uses offset pagination, so changes during refresh are possible. Refresh before reconciling against official reports.

## Validation and coverage

Run `python -m pytest -q backend/tests/test_company_lending.py` and, with Playwright Chromium installed, `python -m scripts.check_lending_web`. Both use fixtures. These tests never issue credit or post payments against a live ledger. The dashboard and loan list calculate totals across all matching loan pages. Other list metrics describe the returned page. LoanHub limits application and contract results to the latest 500 and cases to 250. The new application selector uses the first 100 products.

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

## Assisted lending workflow

Requires LoanHub #974. Use origination mode. Keep payouts, settlement posting and repayments disabled.

1. In Clients, choose Register client. Confirm the current branch, identity, contact, declared income and outstanding debt. Explain opening fees and record explicit consent. LoanHub checks for duplicates and preserves an existing borrower's financial profile. Account creation does not verify customer login. The customer must use separate identity verification and credential setup.
2. Open Documents. Upload a private PDF, JPEG or PNG up to 5 MiB. Only validated files are available for download. Use the record reference when recording a KYC review.
3. On a new credit origination application, choose Affordability and credit score. An analyst or manager selects an effective company policy and confirms monthly net income, expenses, debt payments and the supporting evidence reference. Refresh after edits. The budget applies to this assessment only.
4. LoanHub requires credit consent and a fresh application-specific Experian score. Obtain the report through the authorised LoanHub process. The workspace never submits an external enquiry. Missing evidence blocks calculation. Follow any CDAS and other referral requirements. Review both the affordability result and advisory score before the committee decision.
5. On an approved loan with a schedule, choose Generate loan agreement. Check terms and download the LoanHub PDF. Repeating the request returns the existing agreement. This does not sign the contract or add a debit mandate.

The gateway uses GET branches/, POST company-clients/assisted-onboarding, GET company-clients/{id}/profile, POST company-clients/{id}/documents, GET company-clients/{id}/files/{file_id}/content and GET/POST origination/applications/{id}/underwriting. Contract generation and download use the existing origination routes.

## Company administration

From Company dashboard, open Branches, Staff directory or Roles and permissions.
The matrix describes Batlokoa's fixed LoanHub role mappings. Assignable refers to
the signed-in operator. A supported role still requires a verified active account,
a valid membership and any applicable branch scope. Attendance sign-in excludes
finance, treasury and collections assignments.

* A verified company owner can administer branches and supported non-owner memberships.
  Company administrators can administer branches and branch roles only.
  Owner Copy can read these directories. Branch managers can read their own branch.
  Other lending staff can view the role matrix.
* In origination or full mode, review and confirm branch creation, edits, activation
  and deactivation, membership suspension or restoration, transfers and role changes.
  These use LoanHub branches/ and company-staff/ with server-selected tenant and role.
  Existing records are read again before saving. The revision check detects stale
  reviews but LoanHub does not provide an atomic conditional write on these routes.
* Assignments require an active branch for branch roles and no branch for company
  roles. Self-edits, owner changes, headquarters reassignment or deactivation,
  global user status changes and deletion are excluded. A membership suspension
  does not disable the underlying user. Review the directory after an interrupted save.
* Add staff uses the separately gated owner account creation route. It remains hidden
  unless explicitly enabled. Created accounts still need independent verification.
  This release requires no KYC, disbursement, repayment or deployment setting changes.
