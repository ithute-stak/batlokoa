"""Fail-closed Batlokoa integration gateway.

Public operational probes intentionally reveal no tenant/customer data. All
financial and customer routes remain unavailable until authenticated adapters,
tenant authorization, regulatory and reconciliation controls are implemented.
"""
from __future__ import annotations

from fastapi import FastAPI, Request

from .company_lending import router as lending_router
from .borrower_portal import router as borrower_portal_router
from .customer_loans_api import router as customer_loans_router
from .session_loan_reads import router as session_loan_reads_router
from .auth_routes import router as auth_router
from .staff_login_routes import router as staff_login_router
from .employee_pilot_bootstrap import configure_employee_pilot
from .staff_clients_routes import router as staff_clients_router
from .owner_staff_management_routes import router as owner_staff_management_router
from .staff_registration_preflight_routes import router as staff_registration_preflight_router
from .staff_registration_readiness_routes import router as staff_registration_readiness_router
from .staff_national_id_check_routes import router as staff_national_id_check_router
from .staff_registration_employer_routes import router as staff_registration_employer_router
from .staff_registration_branches_routes import router as staff_registration_branches_router
from .staff_registration_release_routes import router as staff_registration_release_router
from .staff_registration_command_routes import router as staff_registration_command_router
from .staff_branch_location_routes import router as staff_branch_location_router
from .staff_attendance_routes import router as staff_attendance_router
from fastapi.responses import JSONResponse
from .loanhub_staff_verifier import StaffVerificationTemporary

app = FastAPI(
    title="Batlokoa Integration Gateway",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

@app.exception_handler(StaffVerificationTemporary)
async def temporary_staff_verification(request: Request, exc: StaffVerificationTemporary):
    """Fail closed without clearing cookies or disclosing storage errors."""
    return JSONResponse(
        status_code=503,
        content={"code": "STAFF_VERIFICATION_TEMPORARY"},
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


_UNAVAILABLE = {
    "loan_read",
    "loan_application",
    "loan_repayment",
    "payment_intent",
    "wallet_read",
}


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Process liveness, not financial system readiness."""
    return {"status": "ok"}


@app.get("/api/v1/capabilities")
async def capabilities() -> dict[str, object]:
    """Public non-sensitive feature capability response."""
    return {
        "mode": "integration_disabled",
        "capabilities": {name: False for name in sorted(_UNAVAILABLE)},
    }


@app.post("/api/v1/loans/applications", include_in_schema=False)
@app.post("/api/v1/payments/intents", include_in_schema=False)
@app.get("/api/v1/me/wallet", include_in_schema=False)
async def financial_routes_disabled() -> JSONResponse:
    # 503 rather than fake approval, data or balance; no upstream call happens.
    return JSONResponse(
        status_code=503,
        content={
            "code": "INTEGRATION_DISABLED",
            "message": "Financial services are not available in this environment.",
        },
        headers={"Cache-Control": "no-store"},
    )

# Customer loan reads are opt-in, authenticated and default to HTTP 503.
app.include_router(customer_loans_router)
app.include_router(borrower_portal_router)
app.include_router(lending_router)

# Session-based loan access is separately opt-in; default remains HTTP 503.
app.include_router(session_loan_reads_router)

# Auth routes require trusted bootstrap config; default to 503, not demo login.
app.include_router(auth_router)

# Staging staff login is opt-in. Unconfigured routes return 503.
app.include_router(staff_login_router)

# Opt-in client directory requires explicit trusted server configuration.
# The application defaults to HTTP 503, with no borrower data exposure.
app.include_router(staff_clients_router)

# Owner staff management is read-only by default; writes require separate opt-in.
app.include_router(owner_staff_management_router)

# Local validation only; no borrower or loan write route is activated.
app.include_router(staff_registration_preflight_router)
app.include_router(staff_registration_readiness_router)

# Independent read-only national-ID registration check; never creates clients.
app.include_router(staff_national_id_check_router)

# Authenticated read-only LoanHub employer groups for registration options.
app.include_router(staff_registration_employer_router)
app.include_router(staff_registration_branches_router)

# Informational release status is opt-in and never authorizes client creation.
app.include_router(staff_registration_release_router)
app.include_router(staff_registration_command_router)

# Branch location registration has its own independent release gate.
app.include_router(staff_branch_location_router)

# Attendance writes require independent explicit configuration.
app.include_router(staff_attendance_router)

# Default deployment remains disabled. Explicit pilot configuration is required.
configure_employee_pilot(app)

