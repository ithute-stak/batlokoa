import json
from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.company_lending import router
from backend.app.loanhub_staff_verifier import LoanHubStaffVerifier
from backend.app.staff_authorization import VerifiedStaffIdentity
from backend.app.staff_login_routes import StaffLoginConfig, StagingStaffSessionStore, COOKIE, CSRF_COOKIE

WEB = "https://batlokoa.example.test"
HUB = "https://hub.example.test"
BASE = "/api/v1/staff/lending/"


def setup_desk():
    c = SimpleNamespace(app=FastAPI(), company=uuid4(), branch=uuid4(), user=uuid4(),
                        role="COMPANY_OWNER", seen=[], handlers={})
    c.app.include_router(router)
    c.app.state.lending_mode = "full"
    c.store = StagingStaffSessionStore()
    c.cookie, c.csrf = c.store.issue("test-only",600)

    def fixture(request):
        path = request.url.path.removeprefix("/api/v1/")
        c.seen.append((request.method,path,json.loads(request.content) if request.content else None))
        assert request.headers["x-company-id"] == str(c.company)
        assert request.headers["x-active-role"] == c.role.lower()
        assert "cookie" not in request.headers
        obj = c.handlers.get((request.method,path))
        if obj is None:
            return httpx.Response(409,json={"detail":"internal error"})
        if isinstance(obj, bytes):
            return httpx.Response(200,content=obj,headers={"content-type":"application/pdf"})
        return httpx.Response(200,json=obj)

    verifier = LoanHubStaffVerifier(origin=HUB, public_key=object(), batlokoa_company_id=c.company)
    verifier.verify = lambda token: VerifiedStaffIdentity(c.user,c.company,c.role,True,
        frozenset([c.branch]),c.role in {"COMPANY_OWNER","COMPANY_ADMIN","COMPANY_OWNER_COPY"})
    c.app.state.staff_login_config = StaffLoginConfig(WEB,HUB,verifier,c.store,
                                                      httpx.Client(transport=httpx.MockTransport(fixture)))
    c.headers = {"origin":WEB,"sec-fetch-site":"same-origin","x-csrf-token":c.csrf}
    c.client = TestClient(c.app,base_url=WEB,headers=c.headers,cookies={COOKIE:c.cookie,CSRF_COOKIE:c.csrf})
    c.scope = dict(company_id=str(c.company),branch_id=str(c.branch))
    c.loan = dict(**c.scope,id=str(uuid4()),loan_reference="TEST-0001", balance="125.56",
                  amount_paid="24.44",principal_amount="150",status="active",is_overdue=True,
                  installments=[dict(id=str(uuid4()),installment_number=1,due_date="2026-01-01",
                    total_due="150",paid_amount="24.44",status="partially_paid"),
                    dict(is_superseded=True,installment_number=2)],internal="private")
    c.person = dict(**c.scope,id=str(uuid4()),borrower_id=str(uuid4()),account_reference="ACC-1",
                    full_name="Synthetic Client",status="active")
    c.product = dict(company_id=str(c.company),id=str(uuid4()),name="School fees",min_amount="100",
                     max_amount="500",min_term_months=1,max_term_months=6,is_active=True)
    c.draft = dict(**c.scope,id=str(uuid4()),application_reference="ORG-1",status="draft",
                   requested_amount="150",channel="credit_origination",borrower_name="Synthetic Client")
    c.handlers.update({
        ("GET","loans/"):[c.loan], ("GET","loans/"+c.loan["id"]):c.loan,
        ("GET","company-clients"):[c.person],("GET","company-clients/"+c.person["id"]):c.person,
        ("GET","loan-products/"):[c.product],("GET","loan-products/"+c.product["id"]):c.product,
        ("POST","origination/applications"):c.draft,
        ("GET","professional/direct-applications"):[c.draft],
        ("GET","professional/direct-applications/"+c.draft["id"]):c.draft,
        ("POST","origination/applications/"+c.draft["id"]+"/submit"):dict(c.draft,status="submitted"),
    })
    return c


@pytest.fixture
def desk():
    c = setup_desk()
    yield c
    c.client.close()
    c.app.state.staff_login_config.client.close()


def test_no_access_without_verified_session(desk):
    for headers in [{"origin":"https://wrong.test"},{"x-company-id":"spoof"},{"sec-fetch-site":"cross-site"},
                    {"x-csrf-token":"wrong"},{"authorization":"spoof"}]:
        assert desk.client.post(BASE+"loans",json={},headers=headers).status_code == 403
    desk.app.state.lending_mode = ""
    assert desk.client.post(BASE+"loans",json={}).status_code == 503
    desk.app.state.lending_mode = "full"
    desk.store.revoke(desk.cookie)
    assert desk.client.post(BASE+"loans",json={}).status_code == 401
    assert not desk.seen


def test_scope_and_redaction(desk):
    desk.role = "LOAN_OFFICER"
    result = desk.client.post(BASE+"loans",json={})
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    assert "private" not in result.text and len(result.json()["rows"][0]["schedule"]) == 1
    desk.loan["branch_id"] = str(uuid4())
    assert desk.client.post(BASE+"loans",json={}).status_code == 403
    desk.role = "COMPANY_OWNER"
    desk.loan["company_id"] = str(uuid4())
    assert desk.client.post(BASE+"loans",json={}).status_code == 403


def test_application(desk):
    body = dict(target=desk.person["id"],product=desk.product["id"],confirm="ACC-1",amount="150.00",
                note="School fees",dates=[str(date.today()+timedelta(days=30))])
    desk.app.state.lending_mode="read"
    assert desk.client.post(BASE+"create",json=body).status_code == 403
    assert not desk.seen
    desk.app.state.lending_mode="origination"
    assert desk.client.post(BASE+"create",json=body|{"borrower_id":"spoof"}).status_code == 422
    assert desk.client.post(BASE+"create",json=body).json()["status"] == "draft"
    assert desk.seen[-1][2]["borrower_id"] == desk.person["borrower_id"]
    assert desk.seen[-1][2]["branch_id"] == str(desk.branch)
    result = desk.client.post(BASE+"submit",json={"target":desk.draft["id"],"confirm":"ORG-1"})
    assert result.json()["status"] == "submitted"


def test_payout_blocked_even_for_owner(desk):
    uid=desk.loan["id"]
    desk.loan["status"]="approved"
    desk.handlers["GET",f"loans/{uid}/disbursement-integrity"]=dict(loan_id=uid,passed=False,owner_override_available=True)
    body=dict(target=uid,key=str(uuid4()),evidence="cash123",amount="150",acknowledged=True,confirm="TEST-0001")
    assert desk.client.post(BASE+"disburse",json=body).status_code == 409
    assert all(method=="GET" for method,_,_ in desk.seen)


def test_repayment_and_stale_preview(desk):
    uid=desk.loan["id"]
    desk.handlers["POST","loans/repayments/preview"]=dict(loan_id=uid,loan_reference="TEST-0001",
        loan_balance_after="25.56",early_settlement_required=False,change_amount="0")
    desk.handlers["POST","loans/repayments"]=dict(status="succeeded",payment_id=str(uuid4()),receipt_number="TEST-42")
    body=dict(target=uid,key=str(uuid4()),evidence="cash123",amount="100",acknowledged=True,confirm="TEST-0001")
    assert desk.client.post(BASE+"repay",json=body|{"expected_balance":"0"}).status_code == 409
    result=desk.client.post(BASE+"repay",json=body|{"expected_balance":"25.56"})
    assert result.json()["receipt_number"] == "TEST-42"
    assert desk.seen[-1][2]["idempotency_key"] == "bfs-"+body["key"]
    assert sum(path=="loans/repayments" for _,path,_ in desk.seen)==1


def test_documents_and_permissions(desk):
    desk.handlers["GET","loans/reports/monthly-payments.pdf"]=b"%PDF-1.4"
    assert desk.client.post(BASE+"payments",json={"period":"2026-11-01"}).content.startswith(b"%PDF")
    desk.role="COMPANY_OWNER_COPY"
    assert desk.client.post(BASE+"activate",json={"target":desk.product["id"]}).status_code == 403
    desk.role="CREDIT_ANALYST"
    assert desk.client.post(BASE+"contracts",json={}).status_code==403
    assert desk.client.post(BASE+"loans",json={"tenant_id":str(uuid4())}).status_code==422


def test_reference_and_account_history_match_borrower(desk):
    desk.loan["borrower_id"]=desk.person["borrower_id"]
    desk.handlers["GET","loans/by-reference/TEST-0001"]=desk.loan
    assert desk.client.post(BASE+"reference",json={"search":"TEST-0001"}).json()["balance"]=="125.56"
    assert desk.client.post(BASE+"reference",json={"search":"../auth/me"}).status_code==422
    command={"target":desk.person["id"]}
    assert desk.client.post(BASE+"client-loans",json=command).json()["rows"][0]["id"]==desk.loan["id"]
    desk.loan["borrower_id"]=str(uuid4())
    assert desk.client.post(BASE+"client-loans",json=command).status_code==502


def test_committee_records_vote_without_override(desk):
    uid=str(uuid4())
    case=dict(**desk.scope,id=uid,case_reference="C-12",status="voting")
    desk.handlers["GET","credit-committee/cases/"+uid]=case
    desk.handlers["PUT","credit-committee/cases/"+uid+"/vote"]={"case":case}
    body=dict(target=uid,choice="abstain",note="No involvement in review",confirm="C-12")
    desk.role="LOAN_OFFICER"
    assert desk.client.post(BASE+"vote",json=body).status_code==403
    desk.role="COMPANY_OWNER"
    assert desk.client.post(BASE+"vote",json=body|{"override_reason":"x"}).status_code==422
    assert desk.client.post(BASE+"vote",json=body).status_code==200
    assert desk.seen[-1][2]==dict(decision="abstain",rationale=body["note"])


def test_pending_settlement_requires_returned_rights(desk):
    uid=desk.loan["id"]
    approval=str(uuid4())
    path="loans/"+uid+"/early-settlements/review"
    desk.handlers["GET",path]=dict(approval_id=approval,can_confirm=False,can_reject=True)
    command=dict(target=uid,quote=approval,confirm="TEST-0001",choice="confirm",
                 evidence="receipt-123",note="Reviewed evidence")
    assert desk.client.post(BASE+"decide",json=command).status_code==409
    assert all(method=="GET" for method,_,_ in desk.seen)
    desk.handlers["POST",path+"/"+approval]={"status":"rejected"}
    assert desk.client.post(BASE+"decide",json=command|{"choice":"reject"}).json()["status"]=="rejected"


def test_finance_branch_limits(desk):
    desk.role="FINANCE_OFFICER"
    assert desk.client.post(BASE+"loans",json={}).status_code==200
    for op in ("clients","approve","cases","new-product"):
        assert desk.client.post(BASE+op,json={}).status_code==403
    desk.loan["branch_id"]=str(uuid4())
    assert desk.client.post(BASE+"integrity",json={"target":desk.loan["id"]}).status_code==403


def test_kyc_scope_attestation_and_access(desk):
    target = desk.person["id"]
    path = f"company-clients/{target}/kyc-review"
    review = dict(**desk.scope, id=target, status="not_started", eligible=True,
                  revision="first", verification_notes="private")
    desk.handlers["GET",path] = review
    desk.handlers["PATCH",path] = dict(review,status="verified",eligible=False)
    read = desk.client.post(BASE+"kyc",json={"target":target})
    assert read.json()["eligible"] and "private" not in read.text
    data = dict(target=target,confirm="ACC-1",revision="first",evidence="CASE-1",
                identity_verified=True,address_verified=True,phone_verified=True,screening_clear=True)
    for override, code in [({"confirm":"other"},409),({"screening_clear":False},422),
                           ({"evidence":" "},422),({"phone_verified":"yes"},422)]:
        assert desk.client.post(BASE+"verify-kyc",json=dict(data,**override)).status_code == code
    desk.app.state.lending_mode = "read"
    assert desk.client.post(BASE+"verify-kyc",json=data).status_code == 403
    desk.app.state.lending_mode = "origination"
    desk.role = "LOAN_OFFICER"
    assert desk.client.post(BASE+"verify-kyc",json=data).status_code == 403
    review["branch_id"] = str(uuid4())
    assert desk.client.post(BASE+"kyc",json={"target":target}).status_code == 403
    assert not any(method=="PATCH" for method,_,_ in desk.seen)
    desk.role = "COMPANY_OWNER"
    assert desk.client.post(BASE+"verify-kyc",json=data).json()["status"] == "verified"
    assert desk.seen[-1][2]["account_reference"] == "ACC-1"
