"""Batlokoa web loans. The session store and borrower grant broker own identity."""
from dataclasses import dataclass
import base64
from datetime import date, datetime, timezone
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
    signing: bool = False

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


class Agreement(BaseModel):
    id: UUID
    reference: str
    number: str
    status: Literal["awaiting_signatures", "borrower_signed", "company_signed", "signed"]
    version: StrictInt
    borrower_signed_at: datetime | None
    company_signed_at: datetime | None
    can_sign: bool = Field(strict=True)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID


class Signature(Review):
    review_id: UUID
    version: StrictInt = Field(gt=0)
    signature_name: str = Field(min_length=2, max_length=200)
    consent: bool = Field(strict=True)


class Application(BaseModel):
    created_at: datetime | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    approved_at: datetime | None = None
    rejected_at: datetime | None = None
    approved_minor: Money | None = None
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


class Signed(Scope):
    agreement: Agreement


class Delivered(Signed):
    review_id: UUID
    pdf: str = Field(max_length=14000000)


class Portfolio(Scope):
    agreements: list[Agreement] = Field(default_factory=list)
    product: Product | None
    loans: list[Loan]
    applications: list[Application]


class Receipt(Scope):
    application: Application


def reply(status, body):
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


@router.post("/agreements/review")
@router.post("/agreements/sign")
@router.get("")
@router.post("/applications")
async def portal(request: Request):
    config = getattr(request.app.state, "borrower_portal", None)
    auth = getattr(request.app.state, "auth_route_config", None)
    write = request.method == "POST"
    action = request.url.path.rsplit("/", 1)[-1]
    agreement = action in ("review", "sign")
    if (not isinstance(config, Portal) or not isinstance(auth, AuthRouteConfig)
            or (action == "applications" and config.applications is not True)
            or (action == "sign" and config.signing is not True)):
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
        suffix = ""
        model = Portfolio
        if agreement:
            try:
                item = (Signature if action=="sign" else Review).model_validate_json(await request.body())
            except ValidationError:
                return reply(422, {"code":"INVALID_AGREEMENT"})
            suffix = f"/agreements/{item.id}/{action}"
            model = Delivered if action=="review" else Signed
            if action=="sign":
                if not item.consent:
                    return reply(422, {"code":"CONSENT_REQUIRED"})
                body = item.model_dump(mode="json",exclude={"id"})
        elif write:
            suffix = "/applications"
            model = Receipt
            try:
                proposal = Proposal.model_validate_json(await request.body())
            except ValidationError:
                return reply(422, {"code": "INVALID_APPLICATION"})
            body = proposal.model_dump(mode="json")
            body.update(company_id=str(config.company), borrower_id=str(borrower))
        source = getattr(auth.login, "provisioner", None)
        token = (await source.resolve(session) if source else
                 await run_in_threadpool(config.tokens, str(config.company), str(borrower)))
        if not token:
            return reply(403, {"code": "FORBIDDEN"})
        url = config.origin + "/api/v1/borrower-portal" + suffix
        async with httpx.AsyncClient(transport=config.transport, trust_env=False, timeout=10,
                                     follow_redirects=False) as client:
            result = await client.request(request.method, url, json=body,
                                          headers={"Authorization": f"Bearer {token}"})
        if result.status_code in (401, 403, 404, 409, 422, 429):
            return reply(result.status_code, {"code": "REQUEST_DENIED"})
        if result.status_code != 200 or len(result.content) > (14_100_000 if agreement else 2_000_000):
            raise ValueError
        data = model.model_validate_json(result.content)
        if data.company_id != config.company or data.borrower_id != borrower:
            raise ValueError
        public = data.model_dump(mode="json", exclude={"company_id", "borrower_id"})
        if agreement:
            if data.agreement.id != item.id:
                raise ValueError
            if action=="review" and not base64.b64decode(data.pdf,validate=True).startswith(b"%PDF-"):
                raise ValueError
            if config.signing is not True:
                public["agreement"]["can_sign"] = False
        if not write:
            if config.signing is not True:
                for row in public["agreements"]:
                    row["can_sign"] = False
            if config.applications is not True:
                public["product"] = None
            expiry = getattr(session, "expires_at", None)
            public["expires_in"] = (max(0, int((expiry - datetime.now(timezone.utc)).total_seconds()))
                                    if expiry is not None else 60)
            public["csrf"] = csrf
        return reply(200, public)
    except Exception:
        return reply(503, {"code": "UNAVAILABLE"})


def configure_portal(app, *, auth: AuthRouteConfig, origin: str, company: UUID,
                     public_key, token_for, applications: bool = False, signing: bool = False):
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
    app.state.borrower_portal = Portal(company, origin, GuardedBorrowerTokenSource(broker), applications, signing=signing)
    app.state.auth_route_config = auth
