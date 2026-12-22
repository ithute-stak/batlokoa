# Batlokoa borrower web pilot

Build with `flutter build web --release --target lib/borrower_web.dart --output build/borrower`. Serve the output at the root of the HTTPS origin used by the authentication callback. Route /api/ to the gateway, disable caching of API responses, and keep request bodies, cookies and tokens out of logs. The normal demo build remains separate.

The gateway requires the existing AuthRouteConfig and PostgresSessionStore, with subject links to the actual LoanHub borrower UUID and company. A trusted server-side bootstrap must supply these and a short-lived, revocation-aware borrower credential source. No credentials are shipped here.

```python
from backend.app.borrower_portal import configure_portal

configure_portal(app, auth=auth, company=approved_company_uuid,
                 origin=loanhub_https_origin, public_key=pinned_loan_hub_public_key,
                 token_for=vault.borrower_access_token, applications=False)
```

Use LoanHub PR #971 with BORROWER_PORTAL_COMPANY_ID set to the same company. Verify an approved company, active LSL policy and active branch-linked client account. The vault callback accepts the company and borrower UUID strings. The portal context checks active company membership even before a first loan. Never infer ownership from an ID number, phone number or browser field.

Check two different customers, another lender, revoked sessions, waived and replaced instalments, and compare balances to the ledger. Only then configure BORROWER_PORTAL_PRODUCT_ID in LoanHub and set applications=True on the isolated gateway. Test month-end dates and repeat submissions with one request ID. Verify a single WEB- draft appears in the correct branch's credit origination queue and no disbursement occurs. Staff must review dates, fees, KYC, affordability and underwriting. Disable writes by removing the product setting and setting applications=False. Remove the portal configuration to disable reads too.

## Verified staging sign-in

Use `backend.app.borrower_auth.install_borrower_auth` for an explicitly configured staging gateway. Supply the approved registration, parsed issuer discovery metadata, matching pinned signing keys, a PostgreSQL pool with migrations 001–003, and the transaction encryption key from the secret store. The registered HTTPS callback must end in `/api/v1/auth/callback`. Supply the LoanHub origin, pinned LoanHub public key and a backend vault callback. Keep applications disabled until the test lender and product are confirmed. The bootstrap uses the registered company for both the login and borrower lookup.

The Borrower staging journey workflow runs against a disposable PostgreSQL instance with synthetic clients. It exercises the signed OIDC flow and pinned LoanHub source through in-process HTTP transports. It verifies a single staff draft, then creates a separate existing loan fixture to test balances. It never approves the draft. Browser rendering, real provider registration, credential provisioning, and hosted reverse proxy behaviour still need separate acceptance tests. Do not install the staging test issuer on a public host.

## Customer access and electronic signatures

Use the dedicated customer_app factory in backend.app.borrower_auth for a separate customer origin. Give it an AuthRouteConfig with a verified issuer, an exact registered callback and a persistent revocable session store. Pass company, hub_origin, hub_public_key and token_for from trusted server configuration. Route only the customer API and the Flutter borrower build to this origin. The factory exposes sign-in, callback, logout and customer self-service. It has no staff, payout, repayment or settlement routes. Keep the staff gateway in origination mode.

The browser cannot provision credentials or associate a user with a loan. Before release, confirm the issuer registration, subject-to-borrower links, revocation handling and short-lived LoanHub credential source. Test sign-in with two separate verified accounts on the hosted origin. The isolated CI issuer and database fixtures are for testing only.

With LoanHub #975, customers can track their web requests and submitted branch applications, check balances and view current instalments. The independent applications and signing switches default to false. Signing also requires BORROWER_PORTAL_SIGNING_COMPANY_ID in LoanHub to match the configured company. Leave it unset until electronic consent wording and the intended authority of both signers have been reviewed.

1. An approved, undisbursed loan must have a generated agreement explicitly excluding any debit mandate. The customer downloads its PDF and reviews the terms.
2. The customer enters their registered full name, confirms acceptance and confirms again. A ten-minute review record is tied to the actor, LoanHub session, company, contract, version and PDF digest. An interrupted submission must be checked against the latest status before retrying.
3. Under Contracts, an authorised company manager downloads the borrower-signed version, then confirms their full name and company consent. The second signature locks the final copy. Both parties can retrieve the signed PDF. No cash or debit authority is granted.

The electronic signature is a typed-name attestation with audit records. It is not a certificate-based signature. Do not log PDFs, review IDs, session credentials or personal details. To suspend signing, clear the LoanHub signing company setting and disable signing at the customer gateway. Existing downloads remain available to verified clients.

## Branch activation

Keep the staff gateway in origination mode. Apply the LoanHub SQL in scripts/borrower_activation.sql and set BORROWER_ACTIVATION_COMPANY_ID to the configured portal lender. Generate an independent random 256-bit BORROWER_PORTAL_EXCHANGE_KEY, shared only by LoanHub and the dedicated customer gateway. Redact Authorization, X-Portal-Key, X-Identity, X-Activation, cookies and all bodies in logs. Disable activation by removing the activation company setting.

Apply backend/migrations/004_customer_grants.sql after migrations 001–003. Use an isolated provisioning pool with SELECT/INSERT on links and grants and INSERT on customer_account_link_events. Keep the session runtime role separate. Supply a dedicated Fernet key for grants. After configure_portal, call backend.app.activation.enable_activation(app, pool=provisioning_pool, exchange_key=exchange_key, encryption_key=grant_key). Pass a fail-closed token_for callback to configure_portal. Remove the old manual vault middleware. Never auto-enable applications or cash features. Purge expired encrypted grants and login transactions regularly.

Check an active borrower in person, complete KYC, confirm the account reference, issue one code and hand it to that customer privately. Reissuing invalidates the old code. Customers choose Activate my account, consent and authenticate with the same verified phone. Suspended accounts require separate review. The portal-only link leaves the global password, verification state and central account mapping untouched. Revoke access through the branch to invalidate all portal grants. Revocation reserves the mapping pending reviewed recovery. Local logout revokes the browser session. The server credential expires within 15 minutes and is replaced on the next sign-in.
