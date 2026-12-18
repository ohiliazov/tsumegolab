from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from tsumegolab import auth
from tsumegolab.app import app


class FakeGitHub:
    def __init__(self, login="ohiliazov"):
        self.login = login
        self.token_requests = []

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        if request.url.path == "/login/oauth/access_token":
            self.token_requests.append(parse_qs(request.content.decode()))
            return httpx.Response(200, json={"access_token": "gho_1", "token_type": "bearer"})
        if request.url.path == "/user":
            assert request.headers["authorization"] == "Bearer gho_1"
            return httpx.Response(200, json={"login": self.login, "id": 1})
        return httpx.Response(404)


@pytest.fixture
def github(tmp_path, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_DATA", str(tmp_path))
    monkeypatch.setenv("TSUMEGOLAB_PUBLIC_URL", "https://tsumegolab.example.com")
    monkeypatch.setenv("TSUMEGOLAB_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("TSUMEGOLAB_GITHUB_CLIENT_ID", "gh-id")
    monkeypatch.setenv("TSUMEGOLAB_GITHUB_CLIENT_SECRET", "gh-secret")
    monkeypatch.setenv("TSUMEGOLAB_ALLOWED_GITHUB_USERS", "OHiliazov, friend")
    monkeypatch.delenv("TSUMEGOLAB_PASSWORD", raising=False)
    fake = FakeGitHub()
    monkeypatch.setattr(auth, "http_client", fake.client)
    return fake


@pytest.fixture
def client(github):
    # the cookies are Secure (public URL is https), so talk to the app over https
    return TestClient(app, base_url="https://testserver")


def sign_in(client, next_url="/"):
    res = client.get(f"/auth/github?next={next_url}", follow_redirects=False)
    assert res.status_code == 303
    query = parse_qs(urlparse(res.headers["location"]).query)
    assert query["client_id"] == ["gh-id"]
    assert query["redirect_uri"] == ["https://tsumegolab.example.com/auth/github/callback"]
    return client.get(
        f"/auth/github/callback?code=abc&state={query['state'][0]}", follow_redirects=False
    )


def test_open_without_any_auth_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_DATA", str(tmp_path))
    for var in ("TSUMEGOLAB_PASSWORD", "TSUMEGOLAB_GITHUB_CLIENT_ID"):
        monkeypatch.delenv(var, raising=False)
    client = TestClient(app)
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/me").json() == {"user": None, "auth": False}


def test_guard_sends_browsers_to_login_and_refuses_api(client):
    res = client.get("/p/abc?x=1", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/login?next=%2Fp%2Fabc%3Fx%3D1"
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/projects", data={"sgf": "(;SZ[9])"}).status_code == 401
    # public: media for Instagram, health check, and the sign-in pages themselves
    assert client.get("/healthz").status_code == 200
    assert client.get("/files/0123456789/thumbnail.png").status_code == 404  # not 401
    assert "Sign in with GitHub" in client.get("/login").text


def test_github_sign_in(client, github):
    res = sign_in(client, "/p/abc")
    assert res.status_code == 303 and res.headers["location"] == "/p/abc"
    cookie = res.headers["set-cookie"]
    assert "tsumegolab_session=" in cookie and "HttpOnly" in cookie and "Secure" in cookie
    assert "samesite=lax" in cookie.lower()
    assert github.token_requests[0]["code"] == ["abc"]
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/me").json() == {"user": "github:ohiliazov", "auth": True}

    client.get("/logout")
    assert client.get("/api/projects").status_code == 401


def test_github_user_not_on_the_list(client, github):
    github.login = "stranger"
    res = sign_in(client)
    assert res.headers["location"].startswith("/login?error=")
    assert "stranger" in client.get(res.headers["location"]).text
    assert client.get("/api/projects").status_code == 401


def test_github_callback_needs_matching_state(client):
    client.get("/auth/github", follow_redirects=False)
    res = client.get("/auth/github/callback?code=abc&state=forged", follow_redirects=False)
    assert "expired" in res.headers["location"] or "tampered" in res.headers["location"]
    assert client.get("/api/projects").status_code == 401


def test_tampered_or_foreign_session_cookie(client, monkeypatch):
    sign_in(client)
    value = client.cookies.get("tsumegolab_session")
    data, _, mac = value.rpartition(".")
    client.cookies.clear()
    client.cookies.set("tsumegolab_session", f"{data}x.{mac}")
    assert client.get("/api/projects").status_code == 401
    client.cookies.clear()
    client.cookies.set("tsumegolab_session", value)
    assert client.get("/api/projects").status_code == 200
    monkeypatch.setenv("TSUMEGOLAB_SESSION_SECRET", "rotated")
    assert client.get("/api/projects").status_code == 401


def test_password_fallback_next_to_github(client, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_PASSWORD", "s3cret")
    assert "Use the password" in client.get("/login").text
    # scripts can still send the password on every request
    assert client.get("/api/projects", auth=("me", "s3cret")).status_code == 200
    # browsers get a challenge on /login/password and then a session
    res = client.get("/login/password?next=/p/abc", follow_redirects=False)
    assert res.status_code == 401 and res.headers["www-authenticate"].startswith("Basic")
    res = client.get("/login/password?next=/p/abc", auth=("me", "s3cret"), follow_redirects=False)
    assert res.headers["location"] == "/p/abc"
    assert client.get("/api/me").json()["user"] == "password"


@pytest.mark.parametrize(
    ("given", "safe"),
    [
        ("/p/abc", "/p/abc"),
        ("https://evil.example", "/"),
        ("//evil.example", "/"),
        ("/\\evil.example", "/"),
        (None, "/"),
    ],
)
def test_safe_next(given, safe):
    assert auth.safe_next(given) == safe


def test_signed_values_expire(monkeypatch):
    value = auth.sign({"user": "x"}, max_age=60)
    assert auth.unsign(value)["user"] == "x"
    monkeypatch.setattr(auth.time, "time", lambda: 10**12)
    assert auth.unsign(value) is None
