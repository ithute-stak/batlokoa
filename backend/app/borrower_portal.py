"""Batlokoa web loans. The session store and borrower grant broker own identity."""
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from starlette.concurrency import run_in_threadpool

from .auth_routes import SESSION_COOKIE, AuthRouteConfig
from .borrower_credential_gate import GuardedBorrowerTokenSource

router = APIRouter(prefix="/api/v1/me/portal", include_in_schema=False)
Money = Annotated[StrictInt, Field(ge=0, le=999999999999999)]


@dataclass(frozen=True)
class Portal:
    company: UUID
    origin: str
    tokens: GuardedBorrowerTokenSource
    applications: bool = False
    transport: httpx.AsyncBaseTransport | None = None

    def __post_init__(self):
        parts = urlsplit(self.origin)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.query or parts.fragment or parts.path):
            raise ValueError("LoanHub requires a trusted HTTPS origin")


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID
    product_id: UUID
    amount_minor: StrictInt = Field(gt=0, le=999999999999)
    months: StrictInt = Field(ge=1, le=120)
    first_due: date
    purpose: str = Field(min_length=3, max_length=500)


class Instalment(BaseModel):
    number: StrictInt
    due: date
    due_minor: Money
    paid_minor: Money
    status: Literal["pending", "paid", "partially_paid", "overdue", "waived"]


class Loan(BaseModel):
    reference: str
    status: str
    balance_minor: Money
    schedule: list[Instalment]


class Application(BaseModel):
    reference: str
    status: str
    amount_minor: Money
    months: StrictInt


class Product(BaseModel):
    id: UUID
    name: str
    minimum: Money
    maximum: Money
    min_months: StrictInt
    max_months: StrictInt


class Scope(BaseModel):
    company_id: UUID
    borrower_id: UUID


class Portfolio(Scope):
    product: Product | None
    loans: list[Loan]
    applications: list[Application]


class Receipt(Scope):
    application: Application


def reply(status, body):
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


@router.get("")
@router.post("/applications")
async def portal(request: Request):
    config = getattr(request.app.state, "borrower_portal", None)
    auth = getattr(request.app.state, "auth_route_config", None)
    write = request.method == "POST"
    if (not isinstance(config, Portal) or not isinstance(auth, AuthRouteConfig)
            or (write and config.applications is not True)):
        return reply(503, {"code": "DISABLED"})
    origin = auth.public_origin.rstrip("/")
    csrf = request.cookies.get("__Host-batlokoa_csrf", "")
    if (request.query_params or request.headers.get("sec-fetch-site") != "same-origin"
            or request.headers.get("origin", "" if write else origin) != origin
            or any(k in request.headers for k in ("authorization", "x-company-id", "x-borrower-id"))
            or (write and (not csrf or request.headers.get("x-csrf-token") != csrf
                           or request.headers.get("content-type", "").split(";")[0] != "application/json"))):
        return reply(403, {"code": "FORBIDDEN"})
    try:
        session = await auth.sessions.resolve(request.cookies.get(SESSION_COOKIE, ""),
                                              csrf_token=csrf, require_csrf=write)
        if session is None:
            return reply(401, {"code": "SIGN_IN"})
        context = session.context
        if not context.auth_subject or UUID(context.tenant_id) != config.company:
            return reply(403, {"code": "FORBIDDEN"})
        borrower = UUID(context.customer_id)
        body = None
        if write:
            try:
                proposal = Proposal.model_validate_json(await request.body())
            except ValidationError:
                return reply(422, {"code": "INVALID_APPLICATION"})
            body = proposal.model_dump(mode="json")
            body.update(company_id=str(config.company), borrower_id=str(borrower))
        token = await run_in_threadpool(config.tokens, str(config.company), str(borrower))
        if not token:
            return reply(403, {"code": "FORBIDDEN"})
        url = config.origin + "/api/v1/borrower-portal" + ("/applications" if write else "")
        async with httpx.AsyncClient(transport=config.transport, trust_env=False, timeout=10,
                                     follow_redirects=False) as client:
            result = await client.request(request.method, url, json=body,
                                          headers={"Authorization": f"Bearer {token}"})
        if result.status_code in (401, 403, 409, 422):
            return reply(result.status_code, {"code": "REQUEST_DENIED"})
        if result.status_code != 200 or len(result.content) > 2_000_000:
            raise ValueError
        data = (Receipt if write else Portfolio).model_validate_json(result.content)
        if data.company_id != config.company or data.borrower_id != borrower:
            raise ValueError
        public = data.model_dump(mode="json", exclude={"company_id", "borrower_id"})
        if not write:
            if config.applications is not True:
                public["product"] = None
            public["csrf"] = csrf
        return reply(200, public)
    except Exception:
        return reply(503, {"code": "UNAVAILABLE"})


def configure_portal(app, *, auth: AuthRouteConfig, origin: str, company: UUID,
                     public_key, token_for, applications: bool = False):
    """Install at startup with an existing OIDC session store and borrower token vault."""
    from .loanhub_grant_broker import LoanHubBorrowerGrantBroker
    from .loanhub_identity_verifier import LoanHubIdentityVerifier

    def account_context(token, user_id, tenant):
        if tenant != str(company):
            return None
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
            response = client.get(origin + "/api/v1/borrower-portal/context",
                                  headers={"Authorization": f"Bearer {token}"})
        if response.status_code != 200 or len(response.content) > 4096:
            return None
        proof = response.json()
        if proof["user_id"] != user_id or proof["company_id"] != tenant:
            return None
        return tenant, str(UUID(proof["borrower_id"]))

    verifier = LoanHubIdentityVerifier(base_url=origin, public_key=public_key,
                                      resolve_remote_borrower_context=account_context)
    broker = LoanHubBorrowerGrantBroker(token_for=token_for, verify_token_for=verifier)
    app.state.borrower_portal = Portal(company, origin, GuardedBorrowerTokenSource(broker), applications)
    app.state.auth_route_config = auth
