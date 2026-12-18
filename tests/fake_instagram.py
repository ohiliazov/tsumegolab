"""A fake Instagram API (OAuth + Graph) served through httpx.MockTransport."""

from __future__ import annotations

import itertools
from urllib.parse import parse_qs

import httpx

USER_ID = "17841400000000001"


class FakeInstagram:
    def __init__(self, username: str = "tsumegolab", polls_until_ready: int = 1):
        self.username = username
        self.polls_until_ready = polls_until_ready
        self.calls: list[tuple[str, str, dict]] = []  # (method, path, params)
        self.containers: dict[str, dict] = {}
        self.polls: dict[str, int] = {}
        self.fail_status: str | None = None  # e.g. "ERROR" for every container
        self.quota_usage = 3
        self.published: list[str] = []
        self.ids = itertools.count(1000)
        self.tokens = {"long-1"}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport())

    def calls_to(self, suffix: str, method: str | None = None) -> list[dict]:
        return [p for m, path, p in self.calls if path.endswith(suffix) and method in (None, m)]

    def handle(self, request: httpx.Request) -> httpx.Response:
        params = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        if request.method == "POST":
            params |= {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        path = request.url.path
        self.calls.append((request.method, f"{request.url.host}{path}", params))
        host = request.url.host

        if host == "api.instagram.com" and path == "/oauth/access_token":
            if params.get("code") != "good-code":
                return self.error(400, "Invalid code")
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "access_token": "short-1",
                            "user_id": USER_ID,
                            "permissions": "instagram_business_basic,"
                            "instagram_business_content_publish",
                        }
                    ]
                },
            )
        if path == "/access_token":
            assert params["grant_type"] == "ig_exchange_token"
            assert params["access_token"] == "short-1"
            return httpx.Response(
                200, json={"access_token": "long-1", "token_type": "bearer", "expires_in": 5184000}
            )
        if path == "/refresh_access_token":
            assert params["grant_type"] == "ig_refresh_token"
            new = f"long-{len(self.tokens) + 1}"
            self.tokens.add(new)
            return httpx.Response(
                200, json={"access_token": new, "token_type": "bearer", "expires_in": 5184000}
            )

        auth = request.headers.get("authorization", "")
        if auth.removeprefix("Bearer ") not in self.tokens:
            return self.error(401, "Invalid OAuth access token")
        parts = path.strip("/").split("/")[1:]  # drop the version
        if parts == ["me"]:
            return httpx.Response(200, json={"user_id": USER_ID, "username": self.username})
        if parts == [USER_ID, "content_publishing_limit"]:
            return httpx.Response(
                200,
                json={"data": [{"quota_usage": self.quota_usage, "config": {"quota_total": 50}}]},
            )
        if parts == [USER_ID, "media"] and request.method == "POST":
            cid = str(next(self.ids))
            self.containers[cid] = params
            self.polls[cid] = 0
            return httpx.Response(200, json={"id": cid})
        if parts == [USER_ID, "media_publish"]:
            creation = params["creation_id"]
            if self.polls.get(creation, 0) < self.polls_until_ready:
                return self.error(400, "Media is not ready to be published")
            self.published.append(creation)
            return httpx.Response(200, json={"id": f"media-{creation}"})
        if len(parts) == 1 and parts[0] in self.containers:
            cid = parts[0]
            self.polls[cid] += 1
            if self.fail_status:
                return httpx.Response(
                    200, json={"status_code": self.fail_status, "status": "Error: bad video"}
                )
            ready = self.polls[cid] >= self.polls_until_ready
            return httpx.Response(
                200, json={"status_code": "FINISHED" if ready else "IN_PROGRESS", "id": cid}
            )
        if len(parts) == 1 and parts[0].startswith("media-"):
            return httpx.Response(
                200, json={"permalink": f"https://www.instagram.com/p/{parts[0]}/"}
            )
        return self.error(404, f"Unknown path {path}")

    @staticmethod
    def error(status: int, message: str) -> httpx.Response:
        return httpx.Response(
            status, json={"error": {"message": message, "type": "OAuthException"}}
        )
