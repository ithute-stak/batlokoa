"""Opt-in borrower staging bootstrap, isolated from public and staff deployments."""
from .borrower_portal import configure_portal
from .staging_auth_assembly import build_staging_auth_assembly
from .staging_oidc import StagingNotReady


def install_borrower_auth(app, *, registration, discovered, signing_keys, pool,
                          transaction_key: bytes, hub_origin: str, hub_public_key,
                          token_for, applications=False, signing=False, schema="public", exchange_transport=None):
    """Use the registered tenant for both session linkage and borrower proof."""
    if registration.proof_of_borrower_link_reviewed is not True or not callable(token_for):
        raise StagingNotReady("Verified borrower link and credential source required")
    assembly = build_staging_auth_assembly(
        registration=registration, discovered=discovered, signing_keys=signing_keys,
        pool=pool, encryption_key=transaction_key, schema=schema,
        exchange_transport=exchange_transport,
    )
    configure_portal(app, auth=assembly.auth, origin=hub_origin, company=assembly.plan.tenant_id,
                     public_key=hub_public_key, token_for=token_for, applications=applications, signing=signing)


def customer_app(*, auth, company, hub_origin, hub_public_key, token_for,
                 applications=False, signing=False):
    """Standalone gateway. Inject a verified OIDC configuration and a revocable borrower vault."""
    from fastapi import FastAPI
    from . import auth_routes, borrower_portal

    if not isinstance(auth, auth_routes.AuthRouteConfig) or not callable(token_for):
        raise ValueError("Verified session configuration and borrower vault required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(auth_routes.router)
    app.include_router(borrower_portal.router)
    configure_portal(app, auth=auth, company=company, origin=hub_origin,
                     public_key=hub_public_key, token_for=token_for,
                     applications=applications, signing=signing)
    return app
