"""Production registration transport; activation requires independent release."""
from fastapi import APIRouter, Request
from .staff_login_routes import _config
from .offline_registration_certification_routes import _deny, forward_registration_request

router = APIRouter()


def production_registration_approved() -> bool:
    """No browser field, upstream readiness or environment flag grants approval."""
    return False


@router.post("/api/v1/staff/clients/register", include_in_schema=False)
async def register_client(request: Request):
    if production_registration_approved() is not True:
        return _deny("REGISTRATION_UNAVAILABLE", 503)
    cfg = _config(request)
    if cfg is None:
        return _deny("REGISTRATION_UNAVAILABLE", 503)
    return await forward_registration_request(
        request, cfg, independently_approved_release=True,
    )
