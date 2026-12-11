"""Azure AD (Microsoft Entra ID) sign-in for the hosted app.

Off by default, for local use on 127.0.0.1. Turn it on with ``PV_AUTH=azure`` and:

    AZURE_AD_TENANT_ID      the Autonomize tenant
    AZURE_AD_CLIENT_ID      the app registration's client id
    AZURE_AD_CLIENT_SECRET  its client secret
    SESSION_SECRET          a long random string that signs the session cookie
    PUBLIC_URL              optional, e.g. https://policy-trace.example.com
                            (otherwise built from the forwarded host and scheme)
    ALLOWED_EMAILS          optional comma-separated allow-list on top of the tenant

Every route needs a signed-in session except the health check, the sign-in routes and
NiceGUI's own library assets. Who may sign in at all is controlled in Entra ID: make
the app registration single-tenant and turn on "Assignment required" for its
enterprise application.
"""
from __future__ import annotations

import hashlib
import logging
import os
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

logger = logging.getLogger(__name__)

PUBLIC_PATHS = {"/health", "/auth/login", "/auth/callback", "/logout", "/signed-out"}
SCOPES = ["User.Read"]


@dataclass
class AuthConfig:
    tenant_id: str
    client_id: str
    client_secret: str
    session_secret: str
    public_url: str
    allowed_emails: set[str]

    @classmethod
    def from_env(cls) -> AuthConfig:
        need = ["AZURE_AD_TENANT_ID", "AZURE_AD_CLIENT_ID", "AZURE_AD_CLIENT_SECRET", "SESSION_SECRET"]
        missing = [k for k in need if not os.environ.get(k)]
        if missing:
            raise SystemExit(f"PV_AUTH=azure needs these environment variables: {', '.join(missing)}")
        secret = os.environ["SESSION_SECRET"]
        if len(secret) < 32:
            raise SystemExit("SESSION_SECRET must be at least 32 characters")
        return cls(
            tenant_id=os.environ["AZURE_AD_TENANT_ID"],
            client_id=os.environ["AZURE_AD_CLIENT_ID"],
            client_secret=os.environ["AZURE_AD_CLIENT_SECRET"],
            session_secret=secret,
            public_url=os.environ.get("PUBLIC_URL", "").rstrip("/"),
            allowed_emails={e.strip().lower() for e in os.environ.get("ALLOWED_EMAILS", "").split(",") if e.strip()},
        )


CONFIG: AuthConfig | None = None


def enabled() -> bool:
    return CONFIG is not None


def current_user(request: Request) -> dict | None:
    if CONFIG is None:
        return None
    return request.session.get("user")


def user_key(request: Request) -> str:
    """A stable, non-identifying key for this person's workspace (``local`` when sign-in is off)."""
    u = current_user(request)
    if not u:
        return "local"
    return hashlib.sha256(f"{u.get('tid')}:{u.get('oid')}".encode()).hexdigest()[:16]


def _msal_app():
    import msal

    return msal.ConfidentialClientApplication(
        CONFIG.client_id,
        authority=f"https://login.microsoftonline.com/{CONFIG.tenant_id}",
        client_credential=CONFIG.client_secret,
    )


def _redirect_uri(request: Request) -> str:
    if CONFIG.public_url:
        return f"{CONFIG.public_url}/auth/callback"
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", request.url.netloc)
    return f"{scheme}://{host}/auth/callback"


class RequireLogin(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        public = (path in PUBLIC_PATHS
                  or (path.startswith("/_nicegui/") and "/upload/" not in path and "/client/" not in path))
        if public or request.session.get("user"):
            return await call_next(request)
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            request.session["next"] = path if path.startswith("/") and not path.startswith("//") else "/"
            return RedirectResponse("/auth/login", status_code=302)
        return JSONResponse({"detail": "Sign in required"}, status_code=401)


SIGNED_OUT = """<!doctype html><html><head><meta charset="utf-8"><title>Signed out · Policy Trace</title>
<style>body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;background:#f3f5fa;display:grid;place-items:center;height:100vh;margin:0}
.c{background:#fff;border:1px solid #e5e9f2;border-radius:16px;padding:32px 36px;text-align:center;box-shadow:0 8px 24px -16px rgba(15,23,42,.25)}
h1{font-size:18px;margin:0 0 8px}p{color:#64748b;font-size:14px;margin:0 0 18px}
a{display:inline-block;background:#4f46e5;color:#fff;text-decoration:none;padding:9px 18px;border-radius:10px;font-weight:600;font-size:14px}</style>
</head><body><div class="c"><h1>{title}</h1><p>{msg}</p><a href="/auth/login">Sign in with Microsoft</a></div></body></html>"""


def install(app) -> None:
    """Turn on Azure AD sign-in if PV_AUTH=azure. Call before ui.run()."""
    global CONFIG
    mode = os.environ.get("PV_AUTH", "none").lower()
    if mode == "none":
        return
    if mode != "azure":
        raise SystemExit(f"PV_AUTH must be 'azure' or 'none', not {mode!r}")
    CONFIG = AuthConfig.from_env()
    secure = (CONFIG.public_url or "https").startswith("https")

    # Added last = outermost, so the session is ready before RequireLogin runs.
    app.add_middleware(RequireLogin)
    app.add_middleware(SessionMiddleware, secret_key=CONFIG.session_secret, session_cookie="pv_session",
                       max_age=8 * 3600, same_site="lax", https_only=secure)

    @app.get("/auth/login", include_in_schema=False)
    async def login(request: Request):
        flow = _msal_app().initiate_auth_code_flow(SCOPES, redirect_uri=_redirect_uri(request))
        request.session["flow"] = flow
        return RedirectResponse(flow["auth_uri"], status_code=302)

    @app.get("/auth/callback", include_in_schema=False)
    async def callback(request: Request):
        flow = request.session.pop("flow", None)
        if not flow:
            return RedirectResponse("/auth/login", status_code=302)
        result = _msal_app().acquire_token_by_auth_code_flow(flow, dict(request.query_params))
        if "error" in result:
            logger.warning("Sign-in failed: %s", result.get("error"))
            return HTMLResponse(SIGNED_OUT.replace("{title}", "Sign-in failed")
                                .replace("{msg}", "Microsoft did not complete the sign-in. Try again."), status_code=401)
        claims = result.get("id_token_claims", {})
        email = (claims.get("preferred_username") or claims.get("email") or "").lower()
        if claims.get("tid") != CONFIG.tenant_id or (CONFIG.allowed_emails and email not in CONFIG.allowed_emails):
            logger.warning("Sign-in refused for a user outside the allowed tenant or list")
            return HTMLResponse(SIGNED_OUT.replace("{title}", "No access")
                                .replace("{msg}", "Your account is not allowed to use Policy Trace."), status_code=403)
        request.session["user"] = {"oid": claims.get("oid"), "tid": claims.get("tid"),
                                   "name": claims.get("name") or email, "email": email}
        return RedirectResponse(request.session.pop("next", "/") or "/", status_code=302)

    @app.get("/logout", include_in_schema=False)
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/signed-out", status_code=302)

    @app.get("/signed-out", include_in_schema=False)
    async def signed_out():
        return HTMLResponse(SIGNED_OUT.replace("{title}", "You are signed out")
                            .replace("{msg}", "Sign in again to keep reviewing policies."))
