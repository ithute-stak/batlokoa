"""Disposable PostgreSQL test. All HTTP traffic stays inside the process."""
import os
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
from secrets import token_urlsafe

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app import company_lending, staff_login_routes
from backend.app.loanhub_staff_verifier import LoanHubStaffVerifier
from backend.app.staff_login_routes import StaffLoginConfig, StagingStaffSessionStore, CSRF_COOKIE

DSN = "postgresql://pilot:local_ci_only@127.0.0.1:5432/borrower_pilot"
if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("DATABASE_URL") != DSN
        or os.getenv("ENVIRONMENT") != "test" or not __debug__):
    raise RuntimeError("Disposable staging job required")

from core.security import hash_password
from database.models import Base
from database.models.branch import CompanyBranch
from database.models.client_loan_company import ClientCompanyLoan
from database.models.repayment import RepaymentInstallment
from database.models.enums import LoanStatus, InstallmentStatus
from decimal import Decimal
from database.models.borrower import Borrower
from database.models.company import LoanCompany
from database.models.company_staff import CompanyStaff
from database.models.company_client import CompanyBorrowerAccount
from database.models.enums import CompanyStatus, EmploymentStatus, UserRole
from database.models.loan_product import LoanProduct
from database.models.origination import OriginationPolicy, BorrowerKYCProfile
from database.models.person import Person
from database.models.professional_lending import DirectLoanApplication
from database.models.user import User
from database.session import engine, SessionLocal, get_db
from routers import branches, auth, company_clients, loan_products, loans, origination, professional_lending, credit_committee
from utils.decode_encode_token import PUBLIC_KEY

WEB = "https://batlokoa.example.test"
HUB = "https://hub.example.test"
company, branch, borrower = uuid4(), uuid4(), uuid4()
password = token_urlsafe(20)


def seed():
    assert engine.url.host == "127.0.0.1" and engine.url.database == "borrower_pilot"
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        staff = User(phone="50000010", password_hash=hash_password(password),
                     role=UserRole.COMPANY_OWNER, is_verified=True)
        client = User(phone="50000011", password_hash="disabled",role=UserRole.BORROWER,is_verified=True)
        db.add_all([staff,client,LoanCompany(id=company,name="Test lender",phone="50000012",
                    status=CompanyStatus.APPROVED,is_active=True)])
        db.flush()
        db.add_all([CompanyStaff(company_id=company,user_id=staff.id,role=UserRole.COMPANY_OWNER,is_primary=True),
                    Person(user_id=client.id,first_name="Test",last_name="Client",date_of_birth=date(1990,1,1)),
                    Borrower(id=borrower,user_id=client.id,consent_to_credit_checks=True,employment_status=EmploymentStatus.EMPLOYED),
                    CompanyBranch(id=branch,company_id=company,name="Test",district="Maseru"),
                    OriginationPolicy(company_id=company,currency="LSL",require_kyc_verified=True),
                    LoanProduct(company_id=company,name="Study",min_amount=100,max_amount=5000,
                                min_term_months=1,max_term_months=6)])
        db.flush()
        db.add(CompanyBorrowerAccount(company_id=company,borrower_id=borrower,branch_id=branch,
                                      status="active",account_reference="TEST-CLIENT"))
        db.commit()


def session():
    with SessionLocal() as db:
        yield db


def run():
    seed()
    hub = FastAPI()
    for module in (branches,auth,company_clients,loan_products,loans,origination,professional_lending,credit_committee):
        hub.include_router(module.router,prefix="/api/v1")
    hub.dependency_overrides[get_db]=session
    local=TestClient(hub,base_url=HUB)

    def transport(req):
        assert req.url.host=="hub.example.test"
        response=local.request(req.method,str(req.url),content=req.content,headers=dict(req.headers))
        print(req.method,req.url.path,response.status_code)
        return httpx.Response(response.status_code,content=response.content,
                              headers={"Content-Type":response.headers.get("content-type","")})

    api=httpx.Client(transport=httpx.MockTransport(transport))
    app=FastAPI()
    app.include_router(staff_login_routes.router)
    app.include_router(company_lending.router)
    verifier=LoanHubStaffVerifier(origin=HUB,public_key=PUBLIC_KEY,batlokoa_company_id=company,
                                  client=api,company_lending=True,use_staff_context=True)
    app.state.staff_login_config=StaffLoginConfig(WEB,HUB,verifier,StagingStaffSessionStore(),api)
    app.state.lending_mode="origination"
    with TestClient(app,base_url=WEB,headers={"origin":WEB,"sec-fetch-site":"same-origin"}) as client:
        login=client.post("/api/v1/staff/login",json={"phone":"50000010","password":password})
        assert login.status_code==200 and "access_token" not in login.json()
        client.headers["x-csrf-token"]=client.cookies[CSRF_COOKIE]

        def call(op,expected=200,**data):
            res=client.post("/api/v1/staff/lending/"+op,json=data)
            assert res.status_code==expected,(op,res.status_code)
            return res.json()

        assert call("access")["wide"]
        with SessionLocal() as db:
            db.query(User).filter_by(phone="50000010").one().is_verified=False
            db.commit()
        for op in ("access","verify-kyc","issue-access"):
            assert call(op,403)=={"code":"STAFF_IDENTITY_UNVERIFIED"}
        with SessionLocal() as db:
            assert not db.query(BorrowerKYCProfile).count()
            db.query(User).filter_by(phone="50000010").one().is_verified=True
            db.commit()
        assert call("access")["wide"]
        print("PASS: attendance session retained, unverified manager denied KYC and activation")
        person,=call("clients",search="Test")["rows"]
        branch_row,=call("branches")["rows"]
        registration=dict(branch_id=branch_row["id"],national_id="000000000019",first_name="Demo",
            last_name="Applicant",gender="female",phone="50000018",date_of_birth="1991-01-01",
            district="Maseru",physical_address="Sample road",employment_status="employed",
            employer_name="Example",monthly_income="7500",existing_loan_total="0",
            consent_to_share_profile=True,consent_to_credit_checks=True)
        created=call("register",registration=registration,acknowledged=True)
        assert "national_id" not in created and created["status"]=="active"
        call("register",409,registration=registration,acknowledged=True)
        with SessionLocal() as db:
            old=User(phone="50000017",password_hash="unused",role=UserRole.BORROWER,is_verified=True)
            db.add(old)
            db.flush()
            db.add(Person(user_id=old.id,first_name="Existing",last_name="Applicant",
                          national_id="000000000017",date_of_birth=date(1991,1,1)))
            existing=Borrower(user_id=old.id,employment_status=EmploymentStatus.EMPLOYED,
                              consent_to_share_profile=True,consent_to_credit_checks=True,
                              employer_name="Preserve",monthly_income=4000)
            db.add(existing)
            db.flush()
            existing_id=existing.id
            db.commit()
        linked=dict(registration,national_id="000000000017")
        call("register",409,registration=linked,acknowledged=True)
        call("register",registration=dict(linked,phone="50000017"),acknowledged=True)
        with SessionLocal() as db:
            preserved=db.get(Borrower,existing_id)
            assert preserved.employer_name=="Preserve" and preserved.monthly_income==4000
        from io import BytesIO
        from reportlab.pdfgen.canvas import Canvas
        stream=BytesIO()
        page=Canvas(stream)
        page.drawString(50,500,"Synthetic evidence")
        page.save()
        upload=client.post("/api/v1/staff/lending/upload/"+created["id"]+"/payslip",
            headers={"content-type":"application/pdf","x-account-reference":created["account_reference"]},
            content=stream.getvalue())
        assert upload.status_code==200,upload.status_code
        stored,=call("documents",target=created["id"])["rows"]
        assert stored["id"]==upload.json()["id"]
        response=client.post("/api/v1/staff/lending/document",json=dict(target=created["id"],quote=stored["id"]))
        assert response.content==stream.getvalue()
        call("document",403,target=person["id"],quote=stored["id"])
        print("PASS: new client, duplicate rejection, private file round trip and account isolation")
        product,=call("products")["rows"]
        assert "borrower_id" not in person
        assert not call("loans")["rows"]
        draft=call("create",target=person["id"],product=product["id"],confirm=person["account_reference"],
                   amount="1050.50",note="Books",dates=[str(date.today()+timedelta(days=n)) for n in (30,60,90)])
        assert draft["status"]=="draft"
        args=dict(target=draft["id"],confirm=draft["application_reference"])
        call("submit",409,**args)
        print("PASS: verified staff sign-in, directory, product, branch draft and KYC rejection")
        review=call("kyc",target=person["id"])
        assert review["status"]=="not_started" and review["eligible"]
        checks=dict(target=person["id"],confirm=person["account_reference"],revision=review["revision"],
                    evidence="SYNTHETIC-CASE-1",identity_verified=True,address_verified=True,
                    phone_verified=True,screening_clear=True)
        call("verify-kyc",422,**dict(checks,phone_verified=False))
        call("verify-kyc",409,**dict(checks,revision="stale"))
        with SessionLocal() as db:
            db.add(BorrowerKYCProfile(company_id=company,borrower_id=borrower,
                                      status="under_review",fraud_flag=True,dependants=2,
                                      verification_notes="Preserve prior notes"))
            db.commit()
        flagged=call("kyc",target=person["id"])
        assert not flagged["eligible"] and "verification_notes" not in flagged
        call("verify-kyc",409,**dict(checks,revision=flagged["revision"]))
        with SessionLocal() as db:
            profile=db.query(BorrowerKYCProfile).filter_by(borrower_id=borrower).one()
            assert profile.fraud_flag
            profile.fraud_flag=False
            db.commit()
        call("verify-kyc",409,**checks)
        checks["revision"]=call("kyc",target=person["id"])["revision"]
        assert call("verify-kyc",**checks)["status"]=="verified"
        call("verify-kyc",409,**checks)
        from database.models.audit_log import AuditLog
        with SessionLocal() as db:
            audit=db.query(AuditLog).filter_by(action="company_client.kyc_verified",company_id=company).one()
            assert audit.event_data["evidence_reference"]==checks["evidence"]
            profile=db.query(BorrowerKYCProfile).filter_by(borrower_id=borrower).one()
            assert profile.reviewed_by_user_id==audit.user_id and profile.reviewed_at
            assert profile.dependants==2 and profile.verification_notes=="Preserve prior notes"
            profile.expires_at=datetime.now(timezone.utc).replace(tzinfo=None)-timedelta(days=1)
            db.commit()
        assert call("kyc",target=person["id"])["status"]=="expired"
        call("submit",409,**args)
        other=uuid4()
        with SessionLocal() as db:
            db.add(LoanCompany(id=other,name="Other test lender",phone="50000019",
                               status=CompanyStatus.APPROVED,is_active=True))
            db.flush()
            profile=db.query(BorrowerKYCProfile).filter_by(borrower_id=borrower).one()
            profile.expires_at=None
            profile.company_id=other
            db.commit()
        call("kyc",409,target=person["id"])
        call("verify-kyc",409,**checks)
        call("submit",409,**args)
        with SessionLocal() as db:
            profile=db.query(BorrowerKYCProfile).filter_by(borrower_id=borrower).one()
            assert profile.company_id==other
            profile.company_id=company
            db.commit()
        print("PASS: risk flags, expiry, profile preservation and cross-company isolation")
        print("PASS: manager KYC verification, audit, incomplete checks and replay rejection")
        # This account has no KYC row yet. Exercise the insert and a separate read.
        fresh=call("kyc",target=created["id"])
        assert fresh["status"]=="not_started" and fresh["revision"].endswith("/new")
        request=dict(checks,target=created["id"],confirm=created["account_reference"],
                     revision=fresh["revision"],evidence="SYNTHETIC-FIRST-SAVE")
        saved=call("verify-kyc",**request)
        confirmed=call("kyc",target=created["id"])
        assert saved==confirmed and confirmed["status"]=="verified" and confirmed["reviewed_at"]
        assert confirmed["revision"]!=fresh["revision"]
        call("verify-kyc",409,**request)
        with SessionLocal() as db:
            events=db.query(AuditLog).filter_by(action="company_client.kyc_verified",company_id=company).all()
            assert sum(e.event_data["client_id"]==created["id"] for e in events)==1
        print("PASS: first KYC insert, independent read, audit and replay rejection")
        assert call("submit",**args)["status"]=="submitted"
        assert call("review",note="Reviewed by the test branch",**args)["status"]=="under_review"
        assert call("applications")["rows"][0]["id"]==draft["id"]
        from database.models.lending_operations import CreditBureauEnquiry, CreditDecisionPolicy
        from database.models.origination import OriginationIntegrationConfiguration
        with SessionLocal() as db:
            db.add(CreditDecisionPolicy(company_id=company,name="Example",status="active"))
            db.commit()
        budget=call("underwriting",target=draft["id"])
        checks=dict(**args,policy_id=budget["policies"][0]["id"],revision=budget["revision"],
                    verified_income="7500",household_expenses="2000",existing_debt_installments="500",
                    evidence="CASE-1234",acknowledged=True)
        call("score",409,**checks)
        with SessionLocal() as db:
            now=datetime.now(timezone.utc).replace(tzinfo=None)
            db.add(OriginationIntegrationConfiguration(company_id=company,provider="experian",is_enabled=True))
            db.add(CreditBureauEnquiry(company_id=company,borrower_id=borrower,application_id=draft["id"],
                provider="experian",enquiry_reference="SYNTHETIC",status="completed",consent_confirmed=True,
                requested_at=now,completed_at=now,score=650,monthly_obligations=500))
            db.commit()
        with SessionLocal() as db:
            report=db.query(CreditBureauEnquiry).one()
            report.expires_at=now-timedelta(minutes=1)
            db.commit()
        call("score",409,**checks)
        with SessionLocal() as db:
            from database.models.origination import AffordabilityAssessment
            assert db.query(AffordabilityAssessment).count()==0
            report=db.query(CreditBureauEnquiry).one()
            report.expires_at=now+timedelta(hours=1)
            report.consent_confirmed=False
            db.commit()
        call("score",409,**checks)
        with SessionLocal() as db:
            assert db.query(AffordabilityAssessment).count()==0
            db.query(CreditBureauEnquiry).one().consent_confirmed=True
            db.commit()
        result=call("score",**checks)
        assert result["bureau_score"]==650 and 0<=Decimal(result["policy_score"])<=100
        assert Decimal(result["proposed_installment"])>0
        call("score",409,**checks)
        latest=call("underwriting",target=draft["id"])["latest"]
        assert latest["decision_reference"]==result["decision_reference"]
        print("PASS: bureau prerequisite, affordability, policy score, stale revision and retrieval")
        case=call("intake",**args)
        assert call("cases")["rows"][0]["id"]==case["id"]
        assessment=call("assessment",target=case["id"],confirm=case["case_reference"],
                        risk="medium",choice="refer",note="Test review requires independent assessment.")
        assert assessment["recommendation"]=="refer"
        with SessionLocal() as db:
            row=db.query(DirectLoanApplication).one()
            assert row.branch_id==branch and row.loan_id is None and row.credit_committee_required
            assert not db.query(ClientCompanyLoan).count()
            # This separate existing facility does not approve or disburse the draft.
            loan = ClientCompanyLoan(company_id=company,borrower_id=borrower,branch_id=branch,
                loan_reference="TEST-LEDGER",folio_number="TEST-001",folio_company_code="TEST",
                folio_group_code="PILOT",folio_sequence=1,principal_amount=100,total_repayable=100,
                repayment_period=1,installment_amount=100,amount_paid=25,balance=75,status=LoanStatus.ACTIVE)
            loan.installments.append(RepaymentInstallment(installment_number=1,due_date=date.today(),
                principal_due=100,total_due=100,paid_amount=25,status=InstallmentStatus.PARTIALLY_PAID))
            db.add(loan)
            db.commit()
        history=call("client-loans",target=person["id"])["rows"]
        assert len(history)==1 and Decimal(history[0]["schedule"][0]["paid_amount"])==25
        entry=call("reference",search="TEST-LEDGER")
        assert entry["id"]==history[0]["id"] and Decimal(entry["balance"])==75
        preview=call("preview",target=entry["id"],amount="25.50")
        assert Decimal(preview["loan_balance_after"])==Decimal("49.50")
        call("repay",403,target=entry["id"],amount="25.50")
        print("PASS: assessment, existing loan, instalments, repayment preview and cash gate")
        with SessionLocal() as db:
            assert db.query(ClientCompanyLoan).one().balance==75
            approved=ClientCompanyLoan(company_id=company,borrower_id=borrower,branch_id=branch,
                loan_reference="TEST-APPROVED",folio_number="TEST-002",folio_company_code="TEST",
                folio_group_code="PILOT",folio_sequence=2,principal_amount=150,total_repayable=150,
                repayment_period=1,installment_amount=150,amount_paid=0,balance=150,status=LoanStatus.APPROVED)
            approved.installments.append(RepaymentInstallment(installment_number=1,
                due_date=date.today()+timedelta(days=30),principal_due=150,total_due=150,paid_amount=0))
            db.add(approved)
            db.commit()
            ref=dict(target=str(approved.id),confirm=approved.loan_reference,acknowledged=True)
        call("disburse",403,**ref)
        agreement=call("contract",**ref)
        assert agreement["status"]=="awaiting_signatures"
        assert call("contract",**ref)["id"]==agreement["id"]
        pdf=client.post("/api/v1/staff/lending/contract-pdf",json={"target":agreement["id"]})
        assert pdf.content.startswith(b"%PDF-")
        with SessionLocal() as db:
            assert db.query(ClientCompanyLoan).filter_by(loan_reference="TEST-APPROVED").one().disbursed_at is None
            print("PASS: approved fixture, repeat-safe agreement, private PDF and disabled disbursement")
            db.query(CompanyStaff).update({"is_active":False})
            db.commit()
        call("applications",401)
        print("PASS: submission, staff review, committee intake and revoked membership")


if __name__=="__main__":
    run()
