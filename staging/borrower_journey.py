"""Isolated CI only. Real FastAPI handlers, signed test issuer and two PostgreSQL schemas."""
import asyncio
import base64
import hashlib
import os
import time
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import asyncpg
import httpx
import jwt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app import auth_routes, borrower_portal
from backend.app.borrower_auth import install_borrower_auth
from backend.app.link_store import PostgresCustomerLinkStore
from backend.app.oidc_discovery import parse_discovery
from backend.app.staging_auth_assembly import PinnedSigningKeys
from backend.app.staging_oidc import ApprovedStagingRegistration

DSN = "postgresql://pilot:local_ci_only@127.0.0.1:5432/borrower_pilot"
if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("DATABASE_URL") != DSN
        or os.getenv("ENVIRONMENT") != "test" or not __debug__):
    raise RuntimeError("Disposable staging job required")

from core.security import authenticate_user
from database.models import Base
from database.models.branch import CompanyBranch
from database.models.borrower import Borrower
from database.models.client_loan_company import ClientCompanyLoan
from database.models.company import LoanCompany
from database.models.company_client import CompanyBorrowerAccount
from database.models.enums import CompanyStatus, EmploymentStatus, UserRole, LoanStatus, InstallmentStatus
from database.models.loan_product import LoanProduct
from database.models.origination import OriginationPolicy
from database.models.professional_lending import DirectLoanApplication
from database.models.repayment import RepaymentInstallment
from database.models.user import User, RefreshToken
from database.session import engine, SessionLocal, get_db
from routers import auth, borrower_portal as portal
from utils.decode_encode_token import PUBLIC_KEY

ISSUER = "https://identity.example.test"
WEB = "https://batlokoa.example.test"
HUB = "https://hub.example.test"
CLIENT = "batlokoa-staging"
COMPANY, BRANCH, BORROWER, PRODUCT, SUBJECT = [uuid4() for _ in range(5)]
os.environ.update(BORROWER_PORTAL_COMPANY_ID=str(COMPANY), BORROWER_PORTAL_PRODUCT_ID=str(PRODUCT))
API = "/api/v1/me/portal"


class TestIssuer:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.params = {}
        self.subject = SUBJECT

    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=self.key.public_key())

    async def exchange(self, request):
        assert request.method == "POST" and str(request.url) == ISSUER + "/token"
        body = parse_qs(request.content.decode())
        assert body["client_id"] == [CLIENT] and body["grant_type"] == ["authorization_code"]
        code, code_verifier, redirect_uri = [body[k][0] for k in ("code", "code_verifier", "redirect_uri")]
        params, self.params = self.params, {}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=")
        assert challenge.decode() == params["code_challenge"][0]
        assert code == "test-code" and redirect_uri == WEB + "/api/v1/auth/callback"
        now = int(time.time())
        common = dict(iss=ISSUER, sub=str(self.subject), aud=CLIENT, iat=now, nbf=now, exp=now+300)
        return httpx.Response(200, json=dict(token_type="Bearer",
            access_token=jwt.encode(dict(common, sid=str(uuid4()), token_use="access"), self.key, algorithm="RS256"),
            id_token=jwt.encode(dict(common, nonce=params["nonce"][0]), self.key, algorithm="RS256")))


def seed():
    assert engine.url.host == "127.0.0.1" and engine.url.database == "borrower_pilot"
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        user = User(phone="50000000", password_hash="disabled", auth_user_id=SUBJECT,
                    role=UserRole.BORROWER, is_active=True, is_verified=True)
        db.add_all([user, LoanCompany(id=COMPANY, name="Synthetic lender", phone="50000001",
                                      status=CompanyStatus.APPROVED, is_active=True)])
        db.flush()
        jti = str(uuid4())
        db.add_all([RefreshToken(user_id=user.id, jti=jti, expires_at=datetime.now()+timedelta(hours=1)),
                    Borrower(id=BORROWER, user_id=user.id, employment_status=EmploymentStatus.EMPLOYED),
                    CompanyBranch(id=BRANCH, company_id=COMPANY, name="Test", district="Maseru"),
                    OriginationPolicy(company_id=COMPANY, currency="LSL", is_active=True),
                    LoanProduct(id=PRODUCT, company_id=COMPANY, name="Pilot", min_amount=100,
                                max_amount=5000, min_term_months=1, max_term_months=6)])
        db.flush()
        db.add(CompanyBorrowerAccount(company_id=COMPANY, borrower_id=BORROWER, branch_id=BRANCH,
                                      status="active", account_reference="TEST-CLIENT"))
        db.commit()
        return authenticate_user(user, session_jti=jti)


def verify_queue_and_seed_ledger(ref, due):
    with SessionLocal() as db:
        draft = db.query(DirectLoanApplication).one()
        assert draft.application_reference == ref and draft.status == "draft"
        assert draft.channel == "credit_origination" and draft.credit_committee_required
        assert draft.branch_id == BRANCH and draft.company_id == COMPANY and draft.borrower_id == BORROWER
        assert draft.first_payment_date == due and len(draft.installment_due_dates) == 3
        assert draft.loan_id is None and not db.query(ClientCompanyLoan).count()
        print("PASS: one branch draft, no credit issued")
        # Separate existing-loan fixture. No approval or disbursement call.
        loan = ClientCompanyLoan(company_id=COMPANY, borrower_id=BORROWER, branch_id=BRANCH,
            loan_reference="TEST-LEDGER", folio_number="TEST-001", folio_company_code="TEST",
            folio_group_code="PILOT", folio_sequence=1, principal_amount=100, total_repayable=100,
            repayment_period=1, installment_amount=100, amount_paid=25, balance=75, status=LoanStatus.ACTIVE)
        loan.installments.append(RepaymentInstallment(installment_number=1, due_date=due,
            principal_due=100, total_due=100, paid_amount=25, status=InstallmentStatus.PARTIALLY_PAID))
        db.add(loan)
        db.commit()


async def run():
    token = seed()
    hub = FastAPI()
    hub.include_router(auth.router, prefix="/api/v1")
    hub.include_router(portal.router, prefix="/api/v1")

    def session():
        with SessionLocal() as db:
            yield db

    hub.dependency_overrides[get_db] = session
    app = FastAPI()
    app.include_router(auth_routes.router)
    app.include_router(borrower_portal.router)
    issuer = TestIssuer()
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await pool.execute("CREATE SCHEMA pilot_links")
    for name in ("001_customer_account_links", "002_customer_sessions", "003_oidc_login_transactions"):
        sql = Path("backend/migrations", name + ".sql").read_text()
        await pool.execute(sql.replace('"public".', '"pilot_links".'))
    links = PostgresCustomerLinkStore(pool, schema="pilot_links")
    await links.bind_once(issuer=ISSUER, subject=str(SUBJECT), tenant_id=COMPANY,
                          borrower_id=BORROWER, proof_id="pilot-link", consent_reference="pilot-consent")
    registration = ApprovedStagingRegistration(
        issuer=ISSUER, client_id=CLIENT, public_origin=WEB, batlokoa_tenant_id=COMPANY,
        registered_callback=WEB+"/api/v1/auth/callback", registered_by_operator=True,
        issuer_metadata_reviewed=True, proof_of_borrower_link_reviewed=True)
    metadata = parse_discovery(dict(issuer=ISSUER, authorization_endpoint=ISSUER+"/authorize",
        token_endpoint=ISSUER+"/token", jwks_uri=ISSUER+"/keys",
        response_types_supported=["code"], code_challenge_methods_supported=["S256"],
        id_token_signing_alg_values_supported=["RS256"], token_endpoint_auth_methods_supported=["none"]),
        expected_issuer=ISSUER)
    install_borrower_auth(app, pool=pool, registration=registration, discovered=metadata,
        signing_keys=PinnedSigningKeys(ISSUER+"/keys", issuer), exchange_transport=httpx.MockTransport(issuer.exchange),
        transaction_key=Fernet.generate_key(), hub_origin=HUB, hub_public_key=PUBLIC_KEY, applications=True,
        token_for=lambda c, b: token if (c, b) == (str(COMPANY), str(BORROWER)) else None,
        schema="pilot_links")
    app.state.borrower_portal = replace(app.state.borrower_portal, transport=httpx.ASGITransport(app=hub))
    local = TestClient(hub, base_url=HUB)

    def route_get(client, url, **kwargs):
        assert url in (HUB+"/api/v1/auth/me", HUB+"/api/v1/borrower-portal/context")
        response = local.request("GET", url, headers=kwargs["headers"])
        print("LoanHub identity", urlsplit(url).path, response.status_code)
        return response

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=WEB,
            headers={"origin": WEB, "sec-fetch-site": "same-origin"}) as browser:
        async def login():
            start = await browser.get("/api/v1/auth/login")
            assert start.status_code == 303
            issuer.params = parse_qs(urlsplit(start.headers["location"]).query)
            return await browser.get("/api/v1/auth/callback",
                    params={"state":issuer.params["state"][0], "code":"test-code"})

        assert (await browser.get(API)).status_code == 401
        issuer.subject = uuid4()
        assert (await login()).status_code == 401
        issuer.subject = SUBJECT
        result = await login()
        assert result.status_code == 303 and "HttpOnly" in result.headers["set-cookie"]
        replay = await browser.get(result.request.url)
        assert replay.status_code == 401
        print("PASS: PKCE, signed OIDC, unknown subject denial, session issuance")
        with patch.object(httpx.Client, "get", route_get):
            initial = await browser.get(API)
            assert initial.status_code == 200, initial.status_code
            data = initial.json()
            assert data["loans"] == [] and data["product"]["id"] == str(PRODUCT)
            headers = {"x-csrf-token":data["csrf"]}
            due = date.today() + timedelta(days=30)
            payload = dict(request_id=str(uuid4()), product_id=str(PRODUCT), months=3,
                           purpose="Education", first_due=due.isoformat(), amount_minor=120055)
            submit = API+"/applications"
            assert (await browser.post(submit, json=payload)).status_code == 403
            assert (await browser.post(submit, json=dict(payload, borrower_id=str(uuid4())), headers=headers)).status_code == 422
            outside = await browser.post(submit, json=dict(payload, amount_minor=999999), headers=headers)
            assert outside.status_code == 422
            first = await browser.post(submit, json=payload, headers=headers)
            assert first.status_code == 200, first.status_code
            retry = await browser.post(submit, json=payload, headers=headers)
            assert retry.json() == first.json()
            assert (await browser.post(submit, json=dict(payload, months=4), headers=headers)).status_code == 409
            duplicate = await browser.post(submit, json=dict(payload, request_id=str(uuid4())), headers=headers)
            assert duplicate.status_code == 409
            verify_queue_and_seed_ledger(first.json()["application"]["reference"], due)
            snapshot = (await browser.get(API)).json()
            assert snapshot["applications"] == [first.json()["application"]]
            loan, = snapshot["loans"]
            assert loan["balance_minor"] == 7500 and loan["schedule"][0]["paid_minor"] == 2500
            print("PASS: application tracking, ledger and repayment schedule")
            with SessionLocal() as db:
                db.query(RefreshToken).update({"revoked":True})
                db.commit()
            assert (await browser.get(API)).status_code == 403
            assert (await browser.post("/api/v1/auth/logout", headers=headers)).status_code == 200
            assert (await browser.get(API)).status_code == 401
            print("PASS: LoanHub revocation and Batlokoa logout")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
