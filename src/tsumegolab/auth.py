"""Who may use the app: GitHub sign-in (allowlist) with a session cookie, or the basic-auth password.

Configured by environment:

- ``TSUMEGOLAB_GITHUB_CLIENT_ID``, ``TSUMEGOLAB_GITHUB_CLIENT_SECRET`` and
  ``TSUMEGOLAB_ALLOWED_GITHUB_USERS`` (comma-separated logins) turn on "Sign in with GitHub".
- ``TSUMEGOLAB_PASSWORD`` keeps HTTP basic auth (any username) working, as a fallback.
- ``TSUMEGOLAB_SESSION_SECRET`` signs the session cookie. Without it a random one is made at
  start-up, so sessions end on every restart.
- ``TSUMEGOLAB_PUBLIC_URL`` (e.g. https://tsumegolab.ohiliazov.com) builds OAuth redirect URIs
  and marks cookies Secure.

With none of the above set (local development) everything is open. ``PUBLIC_PATHS`` are always
open: Instagram downloads the media by URL.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import html
import json
import os
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

PUBLIC_PATHS = ("/files/", "/healthz")
OPEN_PATHS = {"/login", "/login/password", "/logout", "/auth/github", "/auth/github/callback"}

SESSION_COOKIE = "tsumegolab_session"
SESSION_DAYS = 30
STATE_MAX_AGE = 600

GITHUB_AUTHORIZE = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN = "https://github.com/login/oauth/access_token"
GITHUB_USER = "https://api.github.com/user"

_fallback_secret = secrets.token_hex(32)

router = APIRouter()


def http_client() -> httpx.Client:
    """The one place outgoing HTTP clients come from, so tests can swap in a mock transport."""
    return httpx.Client(timeout=30)


# --------------------------------------------------------------------------- settings


def password() -> str | None:
    return os.environ.get("TSUMEGOLAB_PASSWORD") or None


def github_client() -> tuple[str, str] | None:
    cid = os.environ.get("TSUMEGOLAB_GITHUB_CLIENT_ID")
    secret = os.environ.get("TSUMEGOLAB_GITHUB_CLIENT_SECRET")
    return (cid, secret) if cid and secret and allowed_github_users() else None


def allowed_github_users() -> set[str]:
    raw = os.environ.get("TSUMEGOLAB_ALLOWED_GITHUB_USERS", "")
    return {u.strip().lower() for u in raw.split(",") if u.strip()}


def public_base(request: Request) -> str:
    """The site's public origin, for redirect URIs and the media URLs Instagram downloads."""
    if url := os.environ.get("TSUMEGOLAB_PUBLIC_URL"):
        return url.rstrip("/")
    return str(request.base_url).rstrip("/")


def _secure(request: Request) -> bool:
    return public_base(request).startswith("https://")


def _secret() -> bytes:
    return (os.environ.get("TSUMEGOLAB_SESSION_SECRET") or _fallback_secret).encode()


# --------------------------------------------------------------------------- signed values


def sign(payload: dict, max_age: int) -> str:
    body = json.dumps({**payload, "exp": int(time.time()) + max_age}, separators=(",", ":"))
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    mac = hmac.new(_secret(), data.encode(), hashlib.sha256).hexdigest()
    return f"{data}.{mac}"


def unsign(value: str | None) -> dict | None:
    if not value or "." not in value:
        return None
    data, _, mac = value.rpartition(".")
    expected = hmac.new(_secret(), data.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)))
    except (binascii.Error, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("exp", 0) < time.time():
        return None
    return payload


def begin_oauth(next_url: str | None) -> tuple[str, str]:
    """A fresh OAuth ``state`` and the signed cookie value that remembers it and ``next``."""
    state = secrets.token_urlsafe(24)
    return state, sign({"state": state, "next": safe_next(next_url)}, STATE_MAX_AGE)


def finish_oauth(request: Request, cookie: str, state: str | None) -> str | None:
    """Checks ``state`` against the cookie; returns the ``next`` URL, or None on a mismatch."""
    saved = unsign(request.cookies.get(cookie))
    if not saved or not state or not hmac.compare_digest(saved["state"], state):
        return None
    return saved["next"]


def redirect_with_state(request: Request, url: str, cookie: str, value: str) -> RedirectResponse:
    res = RedirectResponse(url, status_code=303)
    res.set_cookie(
        cookie,
        value,
        max_age=STATE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
    )
    return res


def safe_next(url: str | None) -> str:
    """Only same-site paths, so ?next= cannot send people elsewhere."""
    if not url or not url.startswith("/") or url.startswith("//") or "\\" in url:
        return "/"
    return url


# --------------------------------------------------------------------------- the guard


def basic_ok(header: str, expected: str) -> bool:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        _, _, given = base64.b64decode(encoded).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return secrets.compare_digest(given.encode(), expected.encode())


def session_user(request: Request) -> str | None:
    payload = unsign(request.cookies.get(SESSION_COOKIE))
    return payload.get("user") if payload else None


def current_user(request: Request) -> str | None:
    """Who is signed in, or None (also None when the app is open to everyone)."""
    if user := session_user(request):
        return user
    pw = password()
    if pw and basic_ok(request.headers.get("authorization", ""), pw):
        return "password"
    return None


def auth_required() -> bool:
    return bool(password() or github_client())


async def guard(request: Request, call_next):
    path = request.url.path
    if path.startswith(PUBLIC_PATHS) or path in OPEN_PATHS or not auth_required():
        return await call_next(request)
    if current_user(request):
        return await call_next(request)
    if github_client():
        if request.method == "GET" and not path.startswith("/api/"):
            query = urlencode({"next": safe_next(f"{path}?{request.url.query}".rstrip("?"))})
            return RedirectResponse(f"/login?{query}", status_code=303)
        return JSONResponse({"detail": "Sign in required"}, status_code=401)
    return Response(
        "Password required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="tsumegolab"'},
    )


def _start_session(request: Request, user: str, next_url: str) -> RedirectResponse:
    res = RedirectResponse(safe_next(next_url), status_code=303)
    res.set_cookie(
        SESSION_COOKIE,
        sign({"user": user}, SESSION_DAYS * 86400),
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
    )
    res.delete_cookie("tsumegolab_github")
    return res


# --------------------------------------------------------------------------- routes

LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in · tsumegolab</title>
<style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f5efe6;color:#2a2119;
font-family:"Avenir Next","Segoe UI",system-ui,sans-serif}}
.card{{background:#fffaf3;border:1px solid #e6dccd;border-radius:14px;padding:32px 36px;
min-width:300px;text-align:center}}
h1{{font-size:24px;margin:0 0 20px}} h1 span{{color:#f0a83a}}
a.btn{{display:block;padding:12px 18px;border-radius:10px;background:#2b2118;color:#fff;
font-weight:600;text-decoration:none;margin-top:10px}}
a.alt{{background:#efe5d6;color:#2a2119}} .error{{color:#e5483e;margin:0 0 12px}}
</style></head><body><div class="card"><h1>tsumego<span>lab</span></h1>{body}</div></body></html>
"""


@router.get("/login", response_class=HTMLResponse)
def login_page(next: str | None = None, error: str | None = None) -> str:
    nxt = urlencode({"next": safe_next(next)})
    body = f'<p class="error">{html.escape(error)}</p>' if error else ""
    if github_client():
        body += f'<a class="btn" href="/auth/github?{nxt}">Sign in with GitHub</a>'
    if password():
        cls = "btn alt" if github_client() else "btn"
        body += f'<a class="{cls}" href="/login/password?{nxt}">Use the password</a>'
    if not auth_required():
        body += '<p>No sign-in is configured.</p><a class="btn" href="/">Open</a>'
    return LOGIN_PAGE.format(body=body)


@router.get("/login/password")
def login_password(request: Request, next: str | None = None) -> Response:
    """Basic-auth fallback: the browser asks for the password, then we hand out a session."""
    pw = password()
    if not pw:
        return RedirectResponse("/login", status_code=303)
    if basic_ok(request.headers.get("authorization", ""), pw):
        return _start_session(request, "password", next or "/")
    return Response(
        "Password required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="tsumegolab"'},
    )


@router.get("/logout")
def logout() -> Response:
    res = RedirectResponse("/login", status_code=303)
    res.delete_cookie(SESSION_COOKIE)
    return res


@router.get("/auth/github")
def github_login(request: Request, next: str | None = None) -> Response:
    client = github_client()
    if not client:
        return RedirectResponse("/login", status_code=303)
    state, cookie = begin_oauth(next)
    query = urlencode(
        {
            "client_id": client[0],
            "redirect_uri": f"{public_base(request)}/auth/github/callback",
            "state": state,
            "allow_signup": "false",
        }
    )
    return redirect_with_state(request, f"{GITHUB_AUTHORIZE}?{query}", "tsumegolab_github", cookie)


def _login_error(message: str) -> RedirectResponse:
    return RedirectResponse(f"/login?{urlencode({'error': message})}", status_code=303)


@router.get("/auth/github/callback")
def github_callback(
    request: Request, code: str | None = None, state: str | None = None, error: str | None = None
) -> Response:
    client = github_client()
    next_url = finish_oauth(request, "tsumegolab_github", state)
    if not client or next_url is None:
        return _login_error("Sign-in expired or was tampered with. Try again.")
    if error or not code:
        return _login_error(f"GitHub said: {error or 'no code'}")
    try:
        with http_client() as http:
            res = http.post(
                GITHUB_TOKEN,
                data={
                    "client_id": client[0],
                    "client_secret": client[1],
                    "code": code,
                    "redirect_uri": f"{public_base(request)}/auth/github/callback",
                },
                headers={"Accept": "application/json"},
            )
            token = res.json().get("access_token")
            if not token:
                return _login_error("GitHub did not hand out a token. Try again.")
            user = http.get(
                GITHUB_USER,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
            ).json()
    except (httpx.HTTPError, ValueError):
        return _login_error("Could not reach GitHub. Try again.")
    login = str(user.get("login", "")).lower()
    if login not in allowed_github_users():
        return _login_error(f"@{login or '?'} is not on the list of allowed GitHub users.")
    return _start_session(request, f"github:{login}", next_url)


@router.get("/api/me")
def me(request: Request) -> dict:
    return {"user": current_user(request), "auth": auth_required()}
