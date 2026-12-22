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
