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
        c.seen.append((request.method,path,(request.content if "multipart/form-data" in request.headers.get("content-type","")
                       else json.loads(request.content)) if request.content else None))
        assert request.headers["x-company-id"] == str(c.company)
        assert request.headers["x-active-role"] == c.role.lower()
        assert "cookie" not in request.headers
        obj = c.handlers.get((request.method,path))
        if callable(obj):
            obj = obj(request.url.params)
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


def prepare_journey(c):
    person_path="company-clients/"+c.person["id"]
    c.handlers["GET","branches/"]=[dict(id=str(c.branch),company_id=str(c.company),is_active=True,name="Main")]
    c.handlers["POST","company-clients/assisted-onboarding"]=c.person
    c.handlers["GET",person_path+"/profile"]=dict(client=c.person,documents=[])
    c.handlers["POST",person_path+"/documents"]=dict(reference="FILE-1",id=str(uuid4()),document_type="payslip",
        is_confidential=True,mime_type="application/pdf",size_bytes=100)
    c.draft["application_type"]="new_loan"
    path="origination/applications/"+c.draft["id"]+"/underwriting"
    entry=dict(**c.scope,id=c.draft["id"],revision="first",policies=[dict(id=str(uuid4()),name="Example",version=1)])
    c.handlers["GET",path]=dict(entry,latest=None)
    c.handlers["POST",path]=dict(entry,latest=dict(policy_score="70",affordability="eligible",
        recommendation="refer",decision_reference="DEC-TEST",internal="sensitive"))
    contract_id=str(uuid4())
    c.handlers["POST","origination/loans/"+c.loan["id"]+"/contract"]=dict(id=contract_id,
        company_id=str(c.company),loan_id=c.loan["id"],contract_number="DOC-1",status="awaiting_signatures")
    c.handlers["GET","origination/contracts/"+contract_id+"/pdf"]=b"%PDF-1.4"
    c.app.state.lending_mode="origination"


def test_onboarding_consent_scope_and_redaction(desk):
    prepare_journey(desk)
    reg=dict(branch_id=str(desk.branch),national_id="000000000019",first_name="Demo",last_name="Applicant",
        gender="female",phone="50000018",date_of_birth="1991-01-01",district="Maseru",
        physical_address="Sample road",employment_status="employed",monthly_income="7500",
        existing_loan_total="0",consent_to_share_profile=True,consent_to_credit_checks=True)
    def register(**changes):
        return desk.client.post(BASE+"register",json=dict(registration=dict(reg,**changes),acknowledged=True))
    assert register(branch_id=str(uuid4())).status_code==403
    assert register(consent_to_credit_checks=False).status_code==422
    assert register(temporary_password="spoof").status_code==422
    result=register()
    assert result.status_code==200 and "temporary_password" not in result.text and "national_id" not in result.text
    assert "temporary_password" not in desk.seen[-1][2]
    desk.app.state.lending_mode="read"
    assert register().status_code==403


def test_upload_scope_size_signature_and_type(desk):
    prepare_journey(desk)
    path=BASE+"upload/"+desk.person["id"]+"/payslip"
    def post(data=b"%PDF-1.4",mime="application/pdf",ref="ACC-1"):
        return desk.client.post(path,content=data,headers={"content-type":mime,"x-account-reference":ref})
    assert post(mime="text/html").status_code==415
    assert post(data=b"executable").status_code==422
    assert post(data=b"x"*5242881).status_code==413
    assert post(ref="OTHER").status_code==422
    assert post().json()["reference"]=="FILE-1"
    assert b"is_confidential" in desk.seen[-1][2] and b"payslip.pdf" in desk.seen[-1][2]
    desk.app.state.lending_mode="read"
    assert post().status_code==403


def test_score_and_agreement_gates(desk):
    prepare_journey(desk)
    body=dict(target=desk.draft["id"],confirm="ORG-1",verified_income="7500",household_expenses="0",
              existing_debt_installments="0",policy_id=str(uuid4()),evidence="CASE-1",acknowledged=True,revision="first")
    assert desk.client.post(BASE+"score",json=dict(body,credit_score=999)).status_code==422
    desk.role="LOAN_OFFICER"
    assert desk.client.post(BASE+"score",json=body).status_code==403
    desk.role="COMPANY_OWNER"
    result=desk.client.post(BASE+"score",json=body)
    assert result.json()["policy_score"]=="70" and "sensitive" not in result.text
    loan=dict(target=desk.loan["id"],confirm="TEST-0001",acknowledged=True)
    assert desk.client.post(BASE+"contract",json=loan).status_code==409
    desk.loan["status"]="approved"
    assert desk.client.post(BASE+"contract",json=loan).json()["status"]=="awaiting_signatures"
    assert desk.seen[-1][2]["include_mandate"] is False
    for op in ("repay","disburse","settle","quote"):
        assert desk.client.post(BASE+op,json=loan).status_code==403


def test_portfolio_projection_and_dates(desk):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Africa/Maseru")).date()
    def due(days, **changes):
        return dict(desk.loan["installments"][0], due_date=(today+timedelta(days=days)).isoformat(), **changes)
    desk.loan["installments"] = [
        due(-120, status="waived"), due(-100, is_superseded=True),
        due(-90, superseded_by_cycle_id=str(uuid4())), due(-50, paid_amount="150"),
        due(6), due(-34), due(2), due(-7),
    ]
    desk.app.state.lending_mode = "origination"
    response = desk.client.post(BASE+"portfolio",json={})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    row = response.json()["rows"][0]
    assert row["days_late"] == 34 and row["next_due"] == due(2)["due_date"]
    assert row["balance"] == "125.56" and row["principal_amount"] == "150.00"
    assert not {"installments", "schedule", "internal", "borrower_id"} & row.keys()
    desk.loan["status"] = "completed"
    closed = desk.client.post(BASE+"portfolio",json={}).json()["rows"][0]
    assert not closed["is_overdue"] and closed["days_late"] is None and closed["next_due"] is None
    for action in ("disburse","repay","settle","quote"):
        assert desk.client.post(BASE+action,json={"target":row["id"]}).status_code == 403
    assert all(method == "GET" for method,_,_ in desk.seen)


def test_portfolio_scope_and_integrity(desk):
    desk.role = "LOAN_OFFICER"
    desk.loan["branch_id"] = str(uuid4())
    for action in ("portfolio","portfolio-detail"):
        assert desk.client.post(BASE+action,json={"target":desk.loan["id"]}).status_code == 403
    desk.role = "COMPANY_OWNER"
    assert desk.client.post(BASE+"portfolio-detail",json={"target":desk.loan["id"]}).json()["schedule"]
    desk.handlers["GET","loans/"] = [desk.loan,desk.loan]
    assert desk.client.post(BASE+"portfolio",json={}).status_code == 502
    desk.handlers["GET","loans/"] = [dict(desk.loan,company_id=str(uuid4()))]
    assert desk.client.post(BASE+"portfolio",json={}).status_code == 403
    desk.handlers["GET","loans/"] = [dict(desk.loan,balance="invalid")]
    assert desk.client.post(BASE+"portfolio",json={}).status_code == 502


def test_dashboard_directory_and_workload(desk):
    prepare_journey(desk)
    staff = dict(**desk.scope,id=str(uuid4()),role="company_owner",is_active=True,
                 user=dict(is_active=True,phone="private"))
    desk.handlers["GET","company-staff/"] = [staff]
    response = desk.client.post(BASE+"staff-coverage",json={})
    assert response.json()["rows"][0]["active"] and "private" not in response.text
    staff["company_id"] = str(uuid4())
    assert desk.client.post(BASE+"staff-coverage",json={}).status_code == 403
    desk.role = "BRANCH_MANAGER"
    assert desk.client.post(BASE+"staff-coverage",json={}).status_code == 403
    directory = desk.handlers["GET","branches/"]
    directory.append(dict(directory[0],id=str(uuid4()),name="Elsewhere"))
    assert len(desk.client.post(BASE+"branch-directory",json={}).json()["rows"]) == 1
    summary = desk.client.post(BASE+"application-summary",json={}).json()
    assert summary == {"counts":{"draft":1},"at_limit":False}
    desk.draft["branch_id"] = str(uuid4())
    assert desk.client.post(BASE+"application-summary",json={}).status_code == 403


def test_portfolio_empty_and_branch_boundaries(desk):
    desk.app.state.lending_mode = "read"
    desk.role = "COLLECTIONS_OFFICER"
    desk.handlers["GET","loans/"] = []
    assert desk.client.post(BASE+"portfolio",json={}).json()["rows"] == []
    assert desk.client.post(BASE+"staff-coverage",json={}).status_code == 403
    assert desk.client.post(BASE+"application-summary",json={}).status_code == 403
    assert desk.client.post(BASE+"portfolio",json={"branch_id":str(uuid4())}).status_code == 422
    assert desk.client.post(BASE+"portfolio",json={},headers={"x-company-id":str(uuid4())}).status_code == 403
    assert desk.client.post(BASE+"portfolio",json={},headers={"x-csrf-token":"bad"}).status_code == 403
    assert len(desk.seen) == 1


def admin_records(c):
    branch = dict(company_id=str(c.company), id=str(c.branch), name="North office",
                  district="Leribe", is_active=True, is_headquarters=False)
    user = dict(id=str(uuid4()), role="loan_officer", is_active=True, is_verified=True,
                person=dict(first_name="Sample", last_name="Officer", national_id="private"))
    member = dict(**c.scope, id=str(uuid4()), user_id=user["id"], role=user["role"],
                  is_primary=True, is_active=True, updated_at="v1", user=user)
    for path, row in [("branches/", branch), ("company-staff/", member)]:
        c.handlers["GET",path] = [row]
        c.handlers["GET",path+row["id"]] = row
    return branch, member


def test_admin_staff(desk):
    c = desk
    c.app.state.lending_mode = "origination"
    branch, m = admin_records(c)
    def post(op, **data):
        return c.client.post(BASE+op,json=data)
    assert not post("access").json()["cash"]
    assert not post("access").json()["create_staff"]
    row = post("admin-staff").json()["rows"][0]
    assert row["editable"] and "private" not in str(row) and "user_id" not in row
    path = "company-staff/"+m["id"]
    payload = dict(target=m["id"],revision=row["revision"],acknowledged=True)
    assign = dict(role="CREDIT_ANALYST",branch_id=branch["id"])
    assert post("staff-assign",**payload,assignment=dict(assign,role="COMPANY_OWNER")).status_code==403
    assert post("staff-assign",**payload,assignment=dict(assign,branch_id=None)).status_code==422
    branch["is_active"]=False
    assert post("staff-assign",**payload,assignment=assign).status_code==409
    branch["is_active"]=True
    m["updated_at"]="v2"
    assert post("staff-suspend",**payload).status_code==409
    m["updated_at"]="v1"
    assert all(x[0]=="GET" for x in c.seen)
    c.handlers["PUT",path]=dict(m,role="credit_analyst")
    assert post("staff-assign",**payload,assignment=assign).status_code==200
    assert c.seen[-1]==("PUT",path,dict(assign,role="credit_analyst"))
    c.handlers["PUT",path]=dict(m,role="company_owner_copy",branch_id=None)
    assert post("staff-assign",**payload,assignment=dict(role="COMPANY_OWNER_COPY",branch_id=None)).status_code==200
    assert c.seen[-1][2]==dict(role="company_owner_copy",branch_id=None)
    for active,op in [(False,"staff-suspend"),(True,"staff-restore")]:
        payload["revision"]=post("admin-staff").json()["rows"][0]["revision"]
        c.handlers["PUT",path]=dict(m,is_active=active)
        assert post(op,**payload).status_code==200
        assert c.seen[-1]==("PUT",path,{"is_active":active})
        m["is_active"]=active


def test_admin_boundaries(desk):
    c = desk
    b,m = admin_records(c)
    def post(op, **data):
        return c.client.post(BASE+op,json=data)
    def blocked():
        row=post("admin-staff").json()["rows"][0]
        assert not row["editable"]
        assert post("staff-suspend",target=m["id"],revision=row["revision"],acknowledged=True).status_code==403
    c.app.state.lending_mode="read"
    blocked()
    c.app.state.lending_mode="origination"
    for c.role in ("COMPANY_OWNER_COPY","BRANCH_MANAGER"):
        blocked()
        assert not any(p["assignable"] for p in post("admin-roles").json()["roles"])
    m["branch_id"]=str(uuid4())
    assert post("admin-staff").status_code==403
    c.role="LOAN_OFFICER"
    assert post("admin-staff").status_code==post("admin-branches").status_code==403
    assert post("admin-roles").status_code==200
    c.role="COMPANY_ADMIN"
    m["branch_id"]=b["id"]
    row=post("admin-staff").json()["rows"][0]
    assert post("staff-assign",target=m["id"],revision=row["revision"],acknowledged=True,
                assignment=dict(role="COMPANY_ADMIN",branch_id=None)).status_code==403
    for m["role"] in ("company_admin","company_owner_copy","company_owner"):
        blocked()
    c.role="COMPANY_OWNER"
    blocked()
    m["role"]="loan_officer"
    m["user_id"]=m["user"]["id"]=str(c.user)
    blocked()
    m["company_id"]=str(uuid4())
    assert post("admin-staff").status_code==403
    assert all(x[0]=="GET" for x in c.seen)


def test_admin_branch(desk):
    c=desk
    b,_=admin_records(c)
    def post(op, **data):
        return c.client.post(BASE+op,json=data)
    draft=dict(name=b["name"],district=b["district"])
    assert post("branch-create",branch=draft).status_code==403
    assert post("branch-create",branch=dict(draft,is_headquarters=True),acknowledged=True).status_code==422
    c.handlers["POST","branches/"]=b
    assert post("branch-create",branch=draft,acknowledged=True).status_code==200
    assert c.seen[-1][2]["company_id"]==str(c.company)
    path="branches/"+b["id"]
    def change(op,**kwargs):
        rev=post("admin-branches").json()["rows"][0]["revision"]
        return post(op,target=b["id"],revision=rev,acknowledged=True,**kwargs)
    c.handlers["PUT",path]=dict(b,town="Hlotse")
    assert change("branch-edit",branch=dict(draft,town="Hlotse")).status_code==200
    assert "company_id" not in c.seen[-1][2]
    b["is_headquarters"]=True
    assert change("branch-deactivate").status_code==403
    b["is_headquarters"]=False
    for active,verb in [(False,"deactivate"),(True,"activate")]:
        c.handlers["PATCH",path+"/"+verb]=dict(b,is_active=active)
        assert change("branch-"+verb).status_code==200
        b["is_active"]=active
    b["company_id"]=str(uuid4())
    assert post("admin-branches").status_code==403



def test_admin_attendance_roles(desk):
    from backend.app.company_lending import Desk, Command, Denied
    c = desk
    b,m = admin_records(c)
    cfg = c.app.state.staff_login_config
    actor = cfg.verifier.verify("test-only")
    cfg.verifier._use_staff_context = True
    service = Desk(cfg.client,cfg,actor,SimpleNamespace(access_token="test-only"),"origination")
    matrix = service.run("admin-roles",Command())["roles"]
    assert {item["role"] for item in matrix if item["assignable"]} == {
        "COMPANY_ADMIN","COMPANY_OWNER_COPY","BRANCH_MANAGER","LOAN_OFFICER","CREDIT_ANALYST"}
    row = service.run("admin-staff",Command())["rows"][0]
    with pytest.raises(Denied):
        service.run("staff-assign",Command(target=m["id"],revision=row["revision"],acknowledged=True,
                    assignment=dict(role="FINANCE_OFFICER",branch_id=b["id"])))
    assert all(x[0]=="GET" for x in c.seen)


def test_only_workspace_permits_same_origin_framing(desk):
    for asset, policy in [("index.html", "'none'"), ("workspace.html", "'self'")]:
        response = desk.client.get(BASE+asset)
        assert response.status_code == 200
        assert "frame-ancestors "+policy+";" in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store"
    desk.app.state.lending_mode = ""
    assert desk.client.get(BASE+"workspace.html").status_code == 404


def test_overviews_budget_and_scope(desk,monkeypatch):
    c=desk
    c.app.state.lending_mode="origination"
    admin_records(c)
    c.handlers["GET","credit-committee/cases"]=[]
    book=[dict(c.loan,id=str(uuid4())) for _ in range(437)]
    def loans(params):
        start=int(params["skip"])
        return book[start:start+int(params["limit"])]
    c.handlers["GET","loans/"]=loans
    cfg=c.app.state.staff_login_config
    actor=cfg.verifier.verify("test-only")
    checks=[]
    cfg.verifier._use_staff_context=True
    cfg.verifier.verify=lambda token: checks.append("context") or actor
    monkeypatch.setattr(LoanHubStaffVerifier,"verify",lambda self,token: checks.append("identity") or actor)
    for op in ("dashboard","portfolio","branch","staff","role"):
        response=c.client.post(BASE+op+"-overview",json={})
        assert response.status_code==200
        body=response.json()
        assert not body["access"]["cash"]
        if op in ("dashboard","portfolio"):
            assert len(body["book"]["items"])==437
        if op=="dashboard":
            assert len(body["staff-coverage"])==1
            assert body["application-summary"]["counts"]=={"draft":1}
            assert "Sample Officer" not in response.text
        if op=="staff":
            assert len(body["members"]["items"])==1
            assert "private" not in response.text
    assert checks==["context","identity"]*5
    assert all(method=="GET" for method,_,_ in c.seen)
    book[-1]["company_id"]=str(uuid4())
    denied=c.client.post(BASE+"dashboard-overview",json={})
    assert denied.status_code==403 and "items" not in denied.text


def test_overviews_reject_incomplete_read_and_keep_throttled_session(desk):
    from backend.app.loanhub_staff_verifier import StaffVerificationThrottled
    c=desk
    cfg=c.app.state.staff_login_config
    original=cfg.verifier.verify
    def throttle(token):
        raise StaffVerificationThrottled("13")
    cfg.verifier.verify=throttle
    response=c.client.post(BASE+"dashboard-overview",json={})
    assert response.status_code==429 and response.headers["retry-after"]=="13"
    assert not c.seen
    cfg.verifier.verify=original
    assert c.client.post(BASE+"role-overview",json={}).status_code==200
    c.role="LOAN_OFFICER"
    assert c.client.post(BASE+"staff-overview",json={}).status_code==403
    assert c.client.post(BASE+"branch-overview",json={}).status_code==403
    c.handlers["GET","loans/"]=[dict(c.loan,id=str(uuid4())) for _ in range(100)]
    response=c.client.post(BASE+"portfolio-overview",json={})
    assert response.status_code==409 and "items" not in response.text
