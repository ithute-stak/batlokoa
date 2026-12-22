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
