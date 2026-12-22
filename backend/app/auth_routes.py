"""Opt-in BFF authentication endpoints. No provider is configured by default."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .oidc_login import LoginDenied, LoginUnavailable, OidcLoginService
from .sessions import PostgresSessionStore, SessionDenied

router = APIRouter()
STATE_COOKIE = "__Host-batlokoa_login_state"
SESSION_COOKIE = "__Host-batlokoa_session"


@dataclass(frozen=True)
class AuthRouteConfig:
    login: OidcLoginService
    sessions: PostgresSessionStore
    public_origin: str

    def __post_init__(self) -> None:
        parts = urlsplit(self.public_origin)
        if (parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/")
                or parts.query or parts.fragment or parts.username or parts.password):
            raise ValueError("BFF public origin must be a trusted HTTPS origin")
        if not self.login.redirect_uri.startswith(self.public_origin.rstrip("/") + "/"):
            raise ValueError("OIDC callback origin mismatch")


def unavailable() -> JSONResponse:
    return JSONResponse({"code": "AUTH_DISABLED"}, status_code=503,
                        headers={"Cache-Control": "no-store"})


def _config(request: Request) -> AuthRouteConfig | None:
    config = getattr(request.app.state, "auth_route_config", None)
    return config if isinstance(config, AuthRouteConfig) else None


def _same_origin(request: Request, origin: str) -> bool:
    return request.headers.get("origin") == origin.rstrip("/")


@router.post("/api/v1/auth/activate", include_in_schema=False)
async def activate(request: Request):
    config = _config(request)
    if not config or not getattr(config.login, "provisioner", None):
        return unavailable()
    if (not _same_origin(request, config.public_origin)
            or request.headers.get("sec-fetch-site") != "same-origin"
            or request.headers.get("content-type", "").split(";")[0] != "application/json"):
        return JSONResponse({"code":"FORBIDDEN"}, status_code=403)
    try:
        body = await request.json()
        if (set(body) != {"code", "consent"} or body["consent"] is not True
                or not re.fullmatch("[0-9a-f]{32}", body["code"])):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return JSONResponse({"code":"INVALID_ACTIVATION"}, status_code=422)
    try:
        url, state = await config.login.begin(activation=body["code"])
    except Exception:
        return unavailable()
    response = JSONResponse({"location":url}, headers={"Cache-Control":"no-store"})
    response.set_cookie(STATE_COOKIE, state, secure=True, httponly=True,
                        samesite="lax", max_age=300, path="/")
    return response


@router.get("/api/v1/auth/login", include_in_schema=False)
async def start_login(request: Request):
    config = _config(request)
    if config is None:
        return unavailable()
    try:
        url, state = await config.login.begin()
    except Exception:
        return JSONResponse({"code": "AUTH_UNAVAILABLE"}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    response = RedirectResponse(url, status_code=303,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    # Lax is necessary for the cross-site top-level redirect back from the IdP.
    response.set_cookie(STATE_COOKIE, state, secure=True, httponly=True,
                        samesite="lax", max_age=300, path="/")
    return response


@router.get("/api/v1/auth/callback", include_in_schema=False)
async def finish_login(request: Request, code: str = "", state: str = ""):
    config = _config(request)
    if config is None:
        return unavailable()
    cookie_state = request.cookies.get(STATE_COOKIE, "")
    try:
        grant = await config.login.finish(
            state=state, cookie_state=cookie_state, code=code)
    except (LoginDenied, LoginUnavailable, SessionDenied):
        response = JSONResponse({"code": "LOGIN_FAILED"}, status_code=401,
                                headers={"Cache-Control": "no-store"})
        if "text/html" in request.headers.get("accept", ""):
            response = HTMLResponse(
                '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width">'
                '<title>Batlokoa | Sign-in help</title><main><h1>We could not verify your account</h1>'
                '<p>Use your verified phone number. For first-time access, enter the latest code '
                'from your branch within ten minutes. If the problem continues, contact your branch.</p>'
                '<a href="/">Return to Batlokoa</a></main></html>',
                status_code=401, headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                                          "Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'"})
    else:
        response = RedirectResponse(config.public_origin.rstrip("/") + "/",
                                    status_code=303,
                                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        max_age = max(0, int((grant.expires_at - datetime.now(timezone.utc)).total_seconds()))
        response.set_cookie(SESSION_COOKIE, grant.session_token, secure=True,
                            httponly=True, samesite="strict", max_age=max_age, path="/")
        # Double-submit CSRF proof: JavaScript may read only this proof cookie,
        # never the HttpOnly session token. Strict Origin + header are required.
        response.set_cookie("__Host-batlokoa_csrf", grant.csrf_token,
                            secure=True, httponly=False, samesite="strict",
                            max_age=max_age, path="/")
    response.delete_cookie(STATE_COOKIE, secure=True, httponly=True,
                           samesite="lax", path="/")
    return response


@router.get("/api/v1/auth/session", include_in_schema=False)
async def session_status(request: Request):
    config = _config(request)
    if config is None:
        return unavailable()
    token = request.cookies.get(SESSION_COOKIE, "")
    active = await config.sessions.resolve(token)
    return JSONResponse({"authenticated": active is not None},
                        headers={"Cache-Control": "no-store"})


@router.post("/api/v1/auth/logout", include_in_schema=False)
async def logout(request: Request):
    config = _config(request)
    if config is None:
        return unavailable()
    if not _same_origin(request, config.public_origin):
        return JSONResponse({"code": "FORBIDDEN_ORIGIN"}, status_code=403,
                            headers={"Cache-Control": "no-store"})
    token = request.cookies.get(SESSION_COOKIE, "")
    csrf = request.headers.get("x-csrf-token", "")
    if not csrf or request.cookies.get('__Host-batlokoa_csrf') != csrf:
        return JSONResponse({'code': 'CSRF_REJECTED'}, status_code=403,
                            headers={'Cache-Control': 'no-store'})
    active = await config.sessions.resolve(
        token, csrf_token=csrf, require_csrf=True)
    if active is None:
        return JSONResponse({"code": "UNAUTHENTICATED"}, status_code=401,
                            headers={"Cache-Control": "no-store"})
    await config.sessions.revoke(token)
    response = JSONResponse({"logged_out": True},
                            headers={"Cache-Control": "no-store"})
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True,
                           samesite="strict", path="/")
    response.delete_cookie("__Host-batlokoa_csrf", secure=True,
                           httponly=False, samesite="strict", path="/")
    return response

