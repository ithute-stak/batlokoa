"""Compose verified OIDC sessions with a separate, lender-scoped LoanHub grant."""
from uuid import UUID

from .auth_routes import AuthRouteConfig
from .auth_verification import CentralAuthVerifier
from .borrower_portal import configure_portal
from .oidc_id_token import OidcIdTokenVerifier
from .oidc_login import OidcLoginService
from .oidc_transaction_store import PostgresOidcTransactionStore
from .sessions import PostgresSessionStore


def install_borrower_auth(app, *, pool, issuer: str, client_id: str, public_origin: str,
                          authorization_endpoint: str, token_endpoint: str, signing_keys,
                          exchanger, transaction_key: bytes, company: UUID, hub_origin: str,
                          hub_public_key, token_for, applications=False, schema="public"):
    """Explicit server bootstrap. Browser input must never populate this configuration."""
    if not callable(token_for) or not isinstance(company, UUID) or not client_id.strip():
        raise ValueError("Invalid borrower identity configuration")
    sessions = PostgresSessionStore(pool, schema=schema)
    login = OidcLoginService(
        issuer=issuer, authorization_endpoint=authorization_endpoint,
        token_endpoint=token_endpoint, client_id=client_id,
        redirect_uri=public_origin.rstrip("/") + "/api/v1/auth/callback",
        tenant_id=company, verifier=CentralAuthVerifier(issuer, client_id, signing_keys),
        transactions=PostgresOidcTransactionStore(pool, encryption_key=transaction_key, schema=schema),
        exchanger=exchanger, id_token_verifier=OidcIdTokenVerifier(issuer, client_id, signing_keys),
        sessions=sessions,
    )
    configure_portal(app, auth=AuthRouteConfig(login, sessions, public_origin.rstrip("/")),
                     origin=hub_origin, company=company, public_key=hub_public_key,
                     token_for=token_for, applications=applications)
