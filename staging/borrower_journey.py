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
from backend.app.activation import enable_activation
from backend.app.oidc_discovery import parse_discovery
from backend.app.staging_auth_assembly import PinnedSigningKeys
from backend.app.staging_oidc import ApprovedStagingRegistration

DSN = "postgresql://pilot:local_ci_only@127.0.0.1:5432/borrower_pilot"
if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("DATABASE_URL") != DSN
        or os.getenv("ENVIRONMENT") != "test" or not __debug__):
    raise RuntimeError("Disposable staging job required")

from core.security import authenticate_user
from database.models import Base
from database.models.person import Person
from database.models.audit_log import AuditLog
from database.models.company_staff import CompanyStaff
from database.models.origination import LoanContract, BorrowerKYCProfile
from routers import borrower_activation as activation
from sqlalchemy import text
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
from routers import auth, origination, professional_lending, borrower_portal as portal
from utils.decode_encode_token import PUBLIC_KEY

ISSUER = "https://identity.example.test"
WEB = "https://batlokoa.example.test"
HUB = "https://hub.example.test"
CLIENT = "batlokoa-staging"
COMPANY, BRANCH, BORROWER, PRODUCT, SUBJECT = [uuid4() for _ in range(5)]
os.environ.update(BORROWER_PORTAL_SIGNING_COMPANY_ID=str(COMPANY), BORROWER_PORTAL_COMPANY_ID=str(COMPANY), BORROWER_PORTAL_PRODUCT_ID=str(PRODUCT))
API = "/api/v1/me/portal"


EXCHANGE_KEY = os.urandom(32).hex()
os.environ.update(BORROWER_ACTIVATION_COMPANY_ID=str(COMPANY), BORROWER_PORTAL_EXCHANGE_KEY=EXCHANGE_KEY)


class TestIssuer:
    phone = "+26650000000"
    verified = True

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
        common = dict(sid=str(uuid4()), iss=ISSUER, sub=str(self.subject), aud=CLIENT, iat=now, nbf=now, exp=now+300)
        return httpx.Response(200, json=dict(token_type="Bearer",
            access_token=jwt.encode(dict(common, token_use="access"), self.key, algorithm="RS256"),
            id_token=jwt.encode(dict(common, token_use="id", phone_number=self.phone, phone_number_verified=self.verified, nonce=params["nonce"][0]), self.key, algorithm="RS256")))


def seed():
    assert engine.url.host == "127.0.0.1" and engine.url.database == "borrower_pilot"
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for statement in Path("hub/apps/backend/scripts/borrower_activation.sql").read_text().split(";"):
            if statement.strip():
                conn.execute(text(statement))
    with SessionLocal() as db:
        user = User(phone="50000000", password_hash="disabled", auth_user_id=None,
                    role=UserRole.BORROWER, is_active=True, is_verified=False)
        db.add_all([user, LoanCompany(id=COMPANY, name="Synthetic lender", phone="50000001",
                                      status=CompanyStatus.APPROVED, is_active=True)])
        db.flush()
        jti = str(uuid4())
        db.add(Person(user_id=user.id,first_name="Demo",last_name="Customer"))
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
        owner = User(phone="50000022",password_hash="disabled",role=UserRole.COMPANY_OWNER,
                     is_verified=True,is_active=True)
        db.add(owner)
        db.flush()
        staff_jti=str(uuid4())
        db.add_all([CompanyStaff(user_id=owner.id,company_id=COMPANY,role=UserRole.COMPANY_OWNER,is_primary=True),
                    Person(user_id=owner.id,first_name="Branch",last_name="Officer"),
                    RefreshToken(user_id=owner.id,jti=staff_jti,expires_at=datetime.now()+timedelta(hours=1))])
        db.commit()
        return owner.id, authenticate_user(owner,session_jti=staff_jti), db.query(CompanyBorrowerAccount).one().id


def submit_for_review(ref, desk, due):
    from backend.app.company_lending import Command
    with SessionLocal() as db:
        draft = db.query(DirectLoanApplication).one()
        assert draft.application_reference == ref and draft.status == "draft"
        assert draft.channel == "credit_origination" and draft.credit_committee_required
        assert draft.branch_id == BRANCH and draft.company_id == COMPANY and draft.borrower_id == BORROWER
        assert draft.first_payment_date == due and len(draft.installment_due_dates) == 3
        assert draft.loan_id is None and not db.query(ClientCompanyLoan).count()
        print("PASS: one branch draft, no credit issued")
        request = Command(target=draft.id, confirm=ref, note="Review synthetic application")
    assert desk.run("submit",request)["status"]=="submitted"
    assert desk.run("review",request)["status"]=="under_review"


def seed_ledger(due):
    with SessionLocal() as db:
        # Separate existing ledger history, unrelated to the new application.
        loan = ClientCompanyLoan(company_id=COMPANY, borrower_id=BORROWER, branch_id=BRANCH,
            loan_reference="TEST-LEDGER", folio_number="TEST-001", folio_company_code="TEST",
            folio_group_code="PILOT", folio_sequence=1, principal_amount=100, total_repayable=100,
            repayment_period=1, installment_amount=100, amount_paid=25, balance=75, status=LoanStatus.ACTIVE)
        loan.installments.append(RepaymentInstallment(installment_number=1, due_date=due,
            principal_due=100, total_due=100, paid_amount=25, status=InstallmentStatus.PARTIALLY_PAID))
        db.add(loan)
        db.commit()


async def verify_signing(local, browser, headers, due):
    from backend.app.company_lending import Desk, Command, Denied
    from backend.app.staff_authorization import VerifiedStaffIdentity
    with SessionLocal() as db:
        staff=User(phone="50000020",password_hash="disabled",role=UserRole.COMPANY_OWNER,
                   is_verified=True,is_active=True)
        db.add(staff)
        db.flush()
        uid=staff.id
        jti=str(uuid4())
        db.add_all([CompanyStaff(user_id=uid,company_id=COMPANY,role=UserRole.COMPANY_OWNER,is_primary=True),
                    Person(user_id=uid,first_name="Demo",last_name="Manager"),
                    RefreshToken(user_id=uid,jti=jti,expires_at=datetime.now()+timedelta(hours=1))])
        # Fixture for the external committee outcome, never a production approval path.
        application=db.query(DirectLoanApplication).one()
        assert application.status=="under_review" and application.credit_committee_required
        amount=application.requested_amount
        approved=ClientCompanyLoan(company_id=COMPANY,borrower_id=BORROWER,branch_id=BRANCH,
            direct_application_id=application.id,origination_channel=application.channel,
            loan_reference="TEST-APPROVED",folio_number="TEST-002",folio_company_code="TEST",
            folio_group_code="PILOT",folio_sequence=2,principal_amount=amount,total_repayable=amount,
            repayment_period=application.term_count,installment_amount=amount//3,amount_paid=0,
            first_payment_due=due,balance=amount,status=LoanStatus.APPROVED)
        for i,when in enumerate(application.installment_due_dates,1):
            part=amount//3 if i<3 else amount-2*(amount//3)
            approved.installments.append(RepaymentInstallment(installment_number=i,
                due_date=date.fromisoformat(when),principal_due=part,total_due=part,paid_amount=0))
        db.add(approved)
        db.flush()
        application.loan_id=approved.id
        application.status="approved"
        application.approved_amount=amount
        application.approved_at=datetime.now()
        application.approved_by_user_id=uid
        db.commit()
        loan_id=approved.id
        staff_token=authenticate_user(staff,session_jti=jti)
    with SessionLocal() as db:
        other=User(phone="50000021",password_hash="disabled",role=UserRole.BORROWER,
                   is_verified=True,is_active=True)
        db.add(other)
        db.flush()
        other_jti=str(uuid4())
        different=Borrower(user_id=other.id,employment_status=EmploymentStatus.EMPLOYED)
        db.add_all([different, RefreshToken(user_id=other.id,jti=other_jti,expires_at=datetime.now()+timedelta(hours=1))])
        db.flush()
        db.add(CompanyBorrowerAccount(company_id=COMPANY,borrower_id=different.id,branch_id=BRANCH,
                                      status="active",account_reference="TEST-OTHER"))
        db.commit()
        other_headers={"authorization":"Bearer "+authenticate_user(other,session_jti=other_jti)}
    cfg=SimpleNamespace(loanhub_origin=HUB,verifier=SimpleNamespace(_company_id=COMPANY))
    employee=VerifiedStaffIdentity(uid,COMPANY,"COMPANY_OWNER",True,frozenset([BRANCH]),True)
    desk=Desk(local,cfg,employee,SimpleNamespace(access_token=staff_token),"origination")
    contract=local.post("/api/v1/origination/loans/"+str(loan_id)+"/contract",
                        headers=desk.headers,json={"include_mandate":False})
    assert contract.status_code==201,contract.status_code
    portfolio=(await browser.get(API)).json()
    item,=portfolio["agreements"]
    tracked,=portfolio["applications"]
    assert tracked["status"]=="approved" and tracked["approved_minor"]==120055
    assert item["reference"]=="TEST-APPROVED"
    assert sum(i["due_minor"] for row in portfolio["loans"] if row["reference"]==item["reference"]
               for i in row["schedule"])==tracked["approved_minor"]
    assert item["can_sign"] and item["id"]==contract.json()["id"]
    other_view=local.get("/api/v1/borrower-portal",headers=other_headers).json()
    assert not other_view["agreements"] and not other_view["applications"] and not other_view["loans"]
    other_path="/api/v1/borrower-portal/agreements/"+item["id"]
    assert local.post(other_path+"/review",headers=other_headers).status_code==404
    review=API+"/agreements/review"
    sign=API+"/agreements/sign"
    assert (await browser.post(review,json={"id":item["id"]})).status_code==403
    assert (await browser.post(review,headers=headers,json={"id":str(uuid4())})).status_code==404
    proof=(await browser.post(review,headers=headers,json={"id":item["id"]})).json()
    assert base64.b64decode(proof["pdf"]).startswith(b"%PDF-")
    fields=dict(id=item["id"],version=item["version"],review_id=proof["review_id"],
                consent=True,signature_name="Demo Customer")
    assert local.post(other_path+"/sign",headers=other_headers,
                      json={k:v for k,v in fields.items() if k!="id"}).status_code==404
    print("PASS: different verified borrower denied portfolio crossover, PDF and signature")
    for change,status in [({"consent":False},422),({"signature_name":"Different Customer"},422),
                          ({"version":1000},409),({"review_id":str(uuid4())},409)]:
        assert (await browser.post(sign,headers=headers,json=fields|change)).status_code==status
    result=await browser.post(sign,headers=headers,json=fields)
    assert result.status_code==200,result.status_code
    row=result.json()["agreement"]
    assert row["status"]=="borrower_signed" and not row["can_sign"]
    assert (await browser.post(sign,headers=headers,json=fields)).status_code==409
    evidence=desk.run("company-review",Command(target=row["id"]))
    countersign=Command(target=row["id"],name="Demo Manager",quote=evidence["review_id"],
                        version=row["version"],confirm=row["number"],acknowledged=True)
    assert desk.run("company-sign",countersign)["status"]=="signed"
    signed=(await browser.post(review,headers=headers,json={"id":item["id"]})).json()
    assert signed["agreement"]["status"]=="signed" and signed["pdf"]!=proof["pdf"]
    with SessionLocal() as db:
        assert db.query(LoanContract).one().locked_at
        assert db.query(AuditLog).filter_by(action="agreement.electronic_signature").count()==2
        assert db.get(ClientCompanyLoan,loan_id).disbursed_at is None
        assert db.query(DirectLoanApplication).one().loan_id==loan_id==db.query(LoanContract).one().loan_id
        assert db.get(ClientCompanyLoan,loan_id).amount_paid==0
        print("PASS: same application, branch submission, review, simulated credit decision and signed loan")
    print("PASS: exact PDF, customer signature, manager countersignature, locked copy and no disbursement")


async def run():
    from backend.app.company_lending import Desk, Command, Denied
    from backend.app.staff_authorization import VerifiedStaffIdentity
    uid, staff_token, account_id = seed()
    hub = FastAPI()
    hub.include_router(origination.router,prefix="/api/v1")
    hub.include_router(professional_lending.router,prefix="/api/v1")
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
    activation.ISSUER, activation.AUDIENCE = ISSUER, CLIENT
    activation.signing_keys = lambda: issuer
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await pool.execute("CREATE SCHEMA pilot_links")
    for name in ("001_customer_account_links", "002_customer_sessions", "003_oidc_login_transactions", "004_customer_grants"):
        sql = Path("backend/migrations", name + ".sql").read_text()
        await pool.execute(sql.replace('"public".', '"pilot_links".'))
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
        transaction_key=Fernet.generate_key(), hub_origin=HUB, hub_public_key=PUBLIC_KEY, applications=True, signing=True,
        token_for=lambda c, b: None,
        schema="pilot_links")
    app.state.borrower_portal = replace(app.state.borrower_portal, transport=httpx.ASGITransport(app=hub))
    enable_activation(app, pool=pool, schema="pilot_links", exchange_key=EXCHANGE_KEY,
                      encryption_key=Fernet.generate_key(), transport=httpx.ASGITransport(app=hub))
    local = TestClient(hub, base_url=HUB)
    cfg=SimpleNamespace(loanhub_origin=HUB,verifier=SimpleNamespace(_company_id=COMPANY))
    employee=VerifiedStaffIdentity(uid,COMPANY,"COMPANY_OWNER",True,frozenset([BRANCH]),True)
    desk=Desk(local,cfg,employee,SimpleNamespace(access_token=staff_token),"origination")
    command=Command(target=account_id,confirm="TEST-CLIENT",acknowledged=True)
    def blocked(op):
        try:
            desk.run(op,command)
        except Denied:
            return
        raise AssertionError(op)
    for op in ["issue-access","disburse","repay","settle"]:
        blocked(op)
    with SessionLocal() as db:
        db.add(BorrowerKYCProfile(company_id=COMPANY,borrower_id=BORROWER,status="verified",
               reviewed_by_user_id=uid,reviewed_at=datetime.now(),identity_verified=True,
               address_verified=True,phone_verified=True))
        db.commit()
    old=desk.run("issue-access",command)["activation_code"]
    code=desk.run("issue-access",command)["activation_code"]
    assert old!=code
    assert local.post("/api/v1/borrower-portal/exchange").status_code==403

    def route_get(client, url, **kwargs):
        assert url in (HUB+"/api/v1/auth/me", HUB+"/api/v1/borrower-portal/context")
        response = local.request("GET", url, headers=kwargs["headers"])
        print("LoanHub identity", urlsplit(url).path, response.status_code)
        return response

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=WEB,
            headers={"origin": WEB, "sec-fetch-site": "same-origin"}) as browser:
        async def login(ticket=None):
            if ticket:
                start = await browser.post("/api/v1/auth/activate", json={"code":ticket,"consent":True})
                assert start.status_code == 200 and ticket not in start.text
                url = start.json()["location"]
            else:
                start = await browser.get("/api/v1/auth/login")
                assert start.status_code == 303
                url = start.headers["location"]
            issuer.params = parse_qs(urlsplit(url).query)
            return await browser.get("/api/v1/auth/callback",
                    params={"state":issuer.params["state"][0], "code":"test-code"})

        assert (await browser.get(API)).status_code == 401
        issuer.subject = uuid4()
        assert (await login()).status_code == 401
        issuer.subject = SUBJECT
        assert (await browser.post("/api/v1/auth/activate",json={"code":code,"consent":False})).status_code==422
        assert (await browser.post("/api/v1/auth/activate",json={"code":code,"consent":True},
                                   headers={"origin":"https://other.example.test"})).status_code==403
        assert (await login(old)).status_code==401
        issuer.verified=False
        assert (await login(code)).status_code==401
        issuer.verified=True
        issuer.phone="50000099"
        assert (await login(code)).status_code==401
        issuer.phone="50000000"
        assert not await pool.fetchval("SELECT count(*) FROM pilot_links.customer_account_links")
        result = await login(code)
        assert result.status_code==303 and "bp1_" not in str(result.headers)
        assert (await login(code)).status_code==401
        with SessionLocal() as db:
            customer=db.query(User).filter_by(phone="50000000").one()
            assert not customer.is_verified and customer.auth_user_id is None
            assert db.execute(text("SELECT count(*) FROM borrower_portal_links WHERE code_hash IS NULL AND linked_at IS NOT NULL")).scalar()==1
        blocked("issue-access")
        assert await pool.fetchval("SELECT count(*) FROM pilot_links.customer_account_links")==1
        assert await pool.fetchval("SELECT count(*) FROM pilot_links.customer_grants")==1
        print("PASS: reviewed branch activation, verified phone, single-use code and encrypted provisioning")
        result = await login()
        assert result.status_code == 303 and "HttpOnly" in result.headers["set-cookie"]
        replay = await browser.get(result.request.url)
        assert replay.status_code == 401
        print("PASS: PKCE, signed OIDC, unknown subject denial, session issuance")
        with patch.object(httpx.Client, "get", route_get):
            initial = await browser.get(API)
            assert initial.status_code == 200, initial.status_code
            data = initial.json()
            assert 0 < data["expires_in"] <= 900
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
            submit_for_review(first.json()["application"]["reference"],desk,due)
            seed_ledger(due)
            snapshot = (await browser.get(API)).json()
            tracked, = snapshot["applications"]
            assert tracked["reference"]==first.json()["application"]["reference"]
            assert tracked["status"]=="under_review" and tracked["submitted_at"] and tracked["reviewed_at"]
            loan, = snapshot["loans"]
            assert loan["balance_minor"] == 7500 and loan["schedule"][0]["paid_minor"] == 2500
            print("PASS: application tracking, ledger and repayment schedule")
            await verify_signing(local, browser, headers, due)
            with SessionLocal() as db:
                db.query(BorrowerKYCProfile).one().fraud_flag=True
                db.commit()
            assert (await browser.get(API)).status_code==403
            with SessionLocal() as db:
                db.query(BorrowerKYCProfile).one().fraud_flag=False
                db.commit()
            assert (await browser.get(API)).status_code==200
            assert desk.run("revoke-access",command)["status"]=="revoked"
            assert (await login()).status_code==401
            assert (await browser.get(API)).status_code == 403
            assert (await browser.post("/api/v1/auth/logout", headers=headers)).status_code == 200
            assert (await browser.get(API)).status_code == 401
            print("PASS: LoanHub revocation and Batlokoa logout")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(run())
