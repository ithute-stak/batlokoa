from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.auth_routes import AuthRouteConfig, SESSION_COOKIE
from backend.app.borrower_credential_gate import GuardedBorrowerTokenSource, VerifiedBorrowerGrant
from backend.app.borrower_portal import Portal, router
from backend.app.identity import CustomerContext
from backend.app.sessions import ActiveSession

BASE = "/api/v1/me/portal"
POST = BASE + "/applications"
ORIGIN = "https://client.example"


@pytest.fixture
def case():
    app = FastAPI()
    app.include_router(router)
    company, borrower = uuid4(), uuid4()
    session = ActiveSession(CustomerContext(str(company), str(borrower), "sub"), uuid4())
    sessions = SimpleNamespace(resolve=AsyncMock(return_value=session))
    app.state.auth_route_config = AuthRouteConfig(
        SimpleNamespace(redirect_uri=ORIGIN + "/callback"), sessions, ORIGIN)
    c = SimpleNamespace(app=app, sessions=sessions, seen=[], borrower=borrower, company=company,
                        active=True, status=200, payload=dict(
                            request_id=str(uuid4()), product_id=str(uuid4()), amount_minor=120050,
                            months=3, first_due="2027-01-31", purpose="School fees"))

    def grant(tenant, customer):
        now = datetime.now(timezone.utc)
        return VerifiedBorrowerGrant("secret", tenant, customer, "borrower",
                                     now + timedelta(minutes=1), now, True, c.active)

    def upstream(request):
        c.seen.append(request)
        body = dict(company_id=str(c.company), borrower_id=str(c.borrower), private="hidden")
        if request.method == "POST":
            body.update(application=dict(reference="WEB-1", status="draft", amount_minor=120050, months=3))
        else:
            body.update(product=None, applications=[], loans=[dict(
                reference="L", status="active", balance_minor=90001, schedule=[dict(
                    number=1, due="2027-01-31", due_minor=40000, paid_minor=51, status="partially_paid")])])
        return httpx.Response(c.status, json=body)

    app.state.borrower_portal = Portal(company, "https://hub.example", GuardedBorrowerTokenSource(grant),
                                      True, httpx.MockTransport(upstream))
    with TestClient(app, base_url=ORIGIN, headers={"sec-fetch-site": "same-origin", "origin": ORIGIN,
                    "x-csrf-token": "proof"}, cookies={SESSION_COOKIE: "opaque",
                    "__Host-batlokoa_csrf": "proof"}) as client:
        c.client = client
        yield c


def test_portfolio(case):
    response = case.client.get(BASE)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    loan = response.json()["loans"][0]
    assert loan["balance_minor"] == 90001 and loan["schedule"][0]["paid_minor"] == 51
    assert "private" not in response.text and "borrower_id" not in response.text
    assert case.seen[0].headers["authorization"] == "Bearer secret"
    assert "cookie" not in case.seen[0].headers


def test_submit_and_retry(case):
    for _ in range(2):
        result = case.client.post(POST, json=case.payload)
        assert result.json()["application"]["status"] == "draft"
    assert case.seen[0].content == case.seen[1].content
    assert str(case.borrower).encode() in case.seen[0].content
    case.sessions.resolve.assert_called_with("opaque", csrf_token="proof", require_csrf=True)


def test_denied_before_upstream(case):
    for headers in [{"origin": "https://other.example"}, {"x-csrf-token": "bad"},
                    {"sec-fetch-site": "cross-site"}, {"authorization": "spoof"}]:
        assert case.client.post(POST, headers=headers, json=case.payload).status_code == 403
    for bad in [dict(company_id="spoof"), dict(amount_minor=0), dict(months=True)]:
        assert case.client.post(POST, json=case.payload | bad).status_code == 422
    case.active = False
    assert case.client.get(BASE).status_code == 403
    case.sessions.resolve.return_value = None
    assert case.client.get(BASE).status_code == 401
    del case.app.state.borrower_portal
    assert case.client.get(BASE).status_code == 503
    assert not case.seen


def test_wrong_scope_or_failure(case):
    case.borrower = uuid4()
    assert case.client.get(BASE).status_code == 503
    case.status = 409
    assert case.client.post(POST, json=case.payload).status_code == 409
    case.status = 302
    assert case.client.get(BASE).status_code == 503
    assert len(case.seen) == 3


def test_agreement_gate_and_revocation(case):
    from dataclasses import replace

    item = {"id":str(uuid4()),"reference":"L1","number":"DEMO-1","status":"awaiting_signatures",
            "version":1,"can_sign":True,"company_signed_at":None,"borrower_signed_at":None}
    proof = str(uuid4())
    def hub(request):
        case.seen.append(request)
        return httpx.Response(200,json=dict(company_id=str(case.company),borrower_id=str(case.borrower),
            review_id=proof,agreement=item,pdf="JVBERi0xLjQ=",internal="private"))
    state=case.app.state
    state.borrower_portal=replace(state.borrower_portal,applications=False,transport=httpx.MockTransport(hub))
    view=BASE+"/agreements/review"
    sign=BASE+"/agreements/sign"
    fields=dict(id=item["id"],version=1,review_id=proof,signature_name="Demo Customer",consent=True)
    data=case.client.post(view,json={"id":item["id"]}).json()
    assert data["agreement"]["can_sign"] is False and "internal" not in data and "borrower_id" not in data
    assert case.client.post(sign,json=fields).status_code==503
    state.borrower_portal=replace(state.borrower_portal,signing=True)
    assert case.client.post(POST,json=case.payload).status_code==503
    assert case.client.post(sign,json=dict(fields,consent=False)).status_code==422
    assert case.client.post(sign,json=dict(fields,company_id=str(uuid4()))).status_code==422
    assert case.client.post(sign,json=fields,headers={"x-csrf-token":"bad"}).status_code==403
    assert case.client.post(sign,json=fields).status_code==200
    assert case.seen[-1].url.path.endswith("/agreements/"+item["id"]+"/sign")
    case.active=False
    assert case.client.post(view,json={"id":item["id"]}).status_code==403
    assert case.client.post(sign,json=fields).status_code==403
    assert len(case.seen)==2


def test_isolated_customer_app_has_no_staff_or_cash_routes(case):
    from backend.app.borrower_auth import customer_app

    app=customer_app(auth=case.app.state.auth_route_config,company=case.company,
                     hub_origin="https://hub.example",hub_public_key=object(),token_for=lambda *_: None)
    with TestClient(app,base_url=ORIGIN) as browser:
        for endpoint in ("/api/v1/staff/lending/repay","/api/v1/staff/lending/disburse",
                         BASE+"/repay",BASE+"/disburse",BASE+"/approve"):
            assert browser.post(endpoint,json={}).status_code==404
