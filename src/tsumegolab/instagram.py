"""Instagram API with Instagram Login: OAuth, long-lived tokens and content publishing.

Publishing (https://developers.facebook.com/docs/instagram-platform/content-publishing/):
create a media container from a public URL, poll its ``status_code`` until FINISHED, then
``media_publish`` it. A carousel is one container per item (``is_carousel_item``), then a
CAROUSEL container listing them as ``children``.

The token is a long-lived (60 day) Instagram user token, kept server-side in
``<data>/instagram.json`` and refreshed once it is a week old.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlencode

import httpx
from PIL import Image

from .storage import data_dir

GRAPH_VERSION = "v27.0"
AUTHORIZE_URL = "https://www.instagram.com/oauth/authorize"
TOKEN_URL = "https://api.instagram.com/oauth/access_token"
SCOPES = "instagram_business_basic,instagram_business_content_publish"

REFRESH_AFTER = 7 * 86400  # Meta allows a refresh once the token is a day old; it lives 60 days
MAX_CAPTION = 2200
MAX_HASHTAGS = 5  # Instagram cut the limit from 30 to 5 per post
# Meta: poll "once per minute, for no more than 5 minutes". Images are ready at once, so start
# quick and back off to a minute.
POLL_DELAYS = (3, 5, 10, 15, 30, 60, 60, 60, 60, 60)
# Feed images (and so carousels) must be between 4:5 and 1.91:1 (width / height).
MIN_ASPECT, MAX_ASPECT = 4 / 5, 1.91


class InstagramError(Exception):
    """Something Instagram refused, or a post we know it would refuse; safe to show the user."""


def graph_url() -> str:
    """graph.instagram.com, or a fake one for local testing."""
    return os.environ.get("TSUMEGOLAB_INSTAGRAM_GRAPH_URL", "https://graph.instagram.com").rstrip(
        "/"
    )


def app_credentials() -> tuple[str, str] | None:
    app_id = os.environ.get("TSUMEGOLAB_INSTAGRAM_APP_ID")
    secret = os.environ.get("TSUMEGOLAB_INSTAGRAM_APP_SECRET")
    return (app_id, secret) if app_id and secret else None


def expected_username() -> str | None:
    name = os.environ.get("TSUMEGOLAB_INSTAGRAM_USERNAME", "").strip().lstrip("@").lower()
    return name or None


def _check(res: httpx.Response) -> dict:
    try:
        data = res.json()
    except ValueError:
        data = {}
    if res.is_error or "error" in data:
        err = data.get("error") or {}
        if isinstance(err, dict):
            message = err.get("error_user_msg") or err.get("message") or res.reason_phrase
        else:
            message = data.get("error_message") or str(err)
        raise InstagramError(f"Instagram: {message}")
    return data


# --------------------------------------------------------------------------- tokens


@dataclass
class Token:
    access_token: str
    user_id: str
    username: str
    expires_at: float
    refreshed_at: float

    def public(self) -> dict:
        return {"user_id": self.user_id, "username": self.username, "expires_at": self.expires_at}


_token_lock = threading.Lock()


def token_path() -> Path:
    return data_dir() / "instagram.json"


def load_token() -> Token | None:
    path = token_path()
    if not path.is_file():
        return None
    return Token(**json.loads(path.read_text()))


def save_token(token: Token) -> None:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps(asdict(token)))
    tmp.replace(path)


def delete_token() -> None:
    token_path().unlink(missing_ok=True)


def authorize_url(redirect_uri: str, state: str) -> str:
    creds = app_credentials()
    if not creds:
        raise InstagramError("Instagram is not configured (TSUMEGOLAB_INSTAGRAM_APP_ID/_SECRET)")
    query = {
        "client_id": creds[0],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPES,
        "state": state,
        "enable_fb_login": "0",
        "force_reauth": "true",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def connect(http: httpx.Client, code: str, redirect_uri: str, now: float | None = None) -> Token:
    """OAuth callback: code -> short-lived token -> long-lived token -> account; saves it."""
    creds = app_credentials()
    if not creds:
        raise InstagramError("Instagram is not configured (TSUMEGOLAB_INSTAGRAM_APP_ID/_SECRET)")
    now = time.time() if now is None else now
    short = _check(
        http.post(
            TOKEN_URL,
            data={
                "client_id": creds[0],
                "client_secret": creds[1],
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": code.removesuffix("#_"),
            },
        )
    )
    short = short["data"][0] if "data" in short else short
    if "instagram_business_content_publish" not in str(short.get("permissions", SCOPES)):
        raise InstagramError("The content publishing permission was not granted; connect again")
    long = _check(
        http.get(
            f"{graph_url()}/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": creds[1],
                "access_token": short["access_token"],
            },
        )
    )
    me = _check(
        http.get(
            f"{graph_url()}/{GRAPH_VERSION}/me",
            params={"fields": "user_id,username"},
            headers={"Authorization": f"Bearer {long['access_token']}"},
        )
    )
    username = me.get("username", "")
    if (want := expected_username()) and username.lower() != want:
        raise InstagramError(f"Signed in as @{username}, but this app posts as @{want}")
    token = Token(
        access_token=long["access_token"],
        user_id=str(me.get("user_id") or me.get("id") or short.get("user_id")),
        username=username,
        expires_at=now + float(long.get("expires_in", 60 * 86400)),
        refreshed_at=now,
    )
    with _token_lock:
        save_token(token)
    return token


def current_token(http: httpx.Client, now: float | None = None) -> Token | None:
    """The saved token, refreshed first if it is due. None if not connected or expired."""
    now = time.time() if now is None else now
    with _token_lock:
        token = load_token()
        if token is None or token.expires_at <= now:
            return None
        if now - token.refreshed_at >= REFRESH_AFTER:
            data = _check(
                http.get(
                    f"{graph_url()}/refresh_access_token",
                    params={"grant_type": "ig_refresh_token", "access_token": token.access_token},
                )
            )
            token.access_token = data["access_token"]
            token.expires_at = now + float(data.get("expires_in", 60 * 86400))
            token.refreshed_at = now
            save_token(token)
        return token


# --------------------------------------------------------------------------- graph calls


class Graph:
    def __init__(self, http: httpx.Client, token: Token):
        self.http = http
        self.token = token
        self.base = f"{graph_url()}/{GRAPH_VERSION}"
        self.headers = {"Authorization": f"Bearer {token.access_token}"}

    def get(self, path: str, **params) -> dict:
        return _check(self.http.get(f"{self.base}/{path}", params=params, headers=self.headers))

    def post(self, path: str, **data) -> dict:
        return _check(self.http.post(f"{self.base}/{path}", data=data, headers=self.headers))

    def quota(self) -> dict:
        """{"usage": n, "total": 50} posts in the last 24 hours."""
        data = self.get(
            f"{self.token.user_id}/content_publishing_limit", fields="quota_usage,config"
        )
        row = (data.get("data") or [{}])[0]
        return {
            "usage": row.get("quota_usage", 0),
            "total": row.get("config", {}).get("quota_total"),
        }

    def container(self, **params) -> str:
        return self.post(f"{self.token.user_id}/media", **params)["id"]

    def wait(self, ids: list[str], sleep: Callable[[float], None] = time.sleep) -> None:
        """Polls containers until all are FINISHED; raises on ERROR/EXPIRED or a time-out."""
        pending = list(ids)
        for delay in (0, *POLL_DELAYS):
            if delay:
                sleep(delay)
            for cid in list(pending):
                info = self.get(cid, fields="status_code,status")
                code = info.get("status_code")
                if code in ("FINISHED", "PUBLISHED"):
                    pending.remove(cid)
                elif code in ("ERROR", "EXPIRED"):
                    raise InstagramError(
                        f"Instagram could not process the media: {info.get('status') or code}"
                    )
            if not pending:
                return
        raise InstagramError("Instagram is still processing the media; try again in a while")


# --------------------------------------------------------------------------- posts


@dataclass
class Plan:
    """What gets posted: ``carousel`` (thumbnail + videos), ``reel`` or a single ``image``."""

    type: str
    items: list[str] = field(default_factory=list)  # file names, in order
    cover: str | None = None

    def describe(self) -> str:
        names = {"thumbnail.jpg": "thumbnail", "solution.mp4": "solution video"}
        names |= {"wrong.mp4": "wrong answers video", "replay.mp4": "replay video"}
        parts = [names.get(i, i) for i in self.items]
        if self.type == "reel":
            return f"Reel: {parts[0]}" + (" with the thumbnail as cover" if self.cover else "")
        if self.type == "image":
            return "Single image: thumbnail"
        return "Carousel: " + ", ".join(parts)


def plan_post(out_dir: Path) -> Plan:
    """Decides the post from the rendered files; raises if Instagram would refuse it."""
    has = {f.name for f in out_dir.iterdir()} if out_dir.is_dir() else set()
    if "thumbnail.png" not in has:
        raise InstagramError("Generate the post first")
    if "replay.mp4" in has:
        return Plan("reel", ["replay.mp4"], cover="thumbnail.jpg")
    with Image.open(out_dir / "thumbnail.png") as img:
        w, h = img.size
    if not MIN_ASPECT - 1e-3 <= w / h <= MAX_ASPECT:
        raise InstagramError(
            "Feed posts must be between 4:5 and 1.91:1. Render in Square or Portrait format."
        )
    items = ["thumbnail.jpg"] + [v for v in ("solution.mp4", "wrong.mp4") if v in has]
    return Plan("carousel" if len(items) > 1 else "image", items)


def check_caption(caption: str) -> str:
    caption = caption.strip()
    if len(caption) > MAX_CAPTION:
        raise InstagramError(f"The caption is {len(caption)} characters; Instagram allows 2200")
    if (tags := caption.count("#")) > MAX_HASHTAGS:
        raise InstagramError(f"The caption has {tags} hashtags; Instagram allows 5")
    return caption


def jpeg_thumbnail(out_dir: Path) -> Path:
    """Instagram only takes JPEG images; thumbnail.png -> thumbnail.jpg."""
    png, jpg = out_dir / "thumbnail.png", out_dir / "thumbnail.jpg"
    if not jpg.is_file() or jpg.stat().st_mtime < png.stat().st_mtime:
        with Image.open(png) as img:
            img.convert("RGB").save(jpg, "JPEG", quality=95, optimize=True)
    return jpg


def publish(
    graph: Graph,
    plan: Plan,
    caption: str,
    url_for: Callable[[str], str],
    progress: Callable[[str], None] = lambda stage: None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Runs the container -> poll -> publish flow; returns {"id", "permalink"}."""
    progress("checking quota")
    quota = graph.quota()
    if quota["total"] is not None and quota["usage"] >= quota["total"]:
        raise InstagramError(
            f"Daily limit reached: {quota['usage']} of {quota['total']} posts in the last 24 hours"
        )
    progress("uploading")
    if plan.type == "reel":
        params = {"media_type": "REELS", "video_url": url_for(plan.items[0]), "caption": caption}
        if plan.cover:
            params["cover_url"] = url_for(plan.cover)
        creation = graph.container(**params, share_to_feed="true")
        graph.wait([creation], sleep)
    elif plan.type == "image":
        creation = graph.container(image_url=url_for(plan.items[0]), caption=caption)
        graph.wait([creation], sleep)
    else:
        children = []
        for name in plan.items:
            if name.endswith(".mp4"):
                children.append(
                    graph.container(
                        media_type="VIDEO", video_url=url_for(name), is_carousel_item="true"
                    )
                )
            else:
                children.append(graph.container(image_url=url_for(name), is_carousel_item="true"))
        progress("processing videos")
        graph.wait(children, sleep)
        creation = graph.container(
            media_type="CAROUSEL", children=",".join(children), caption=caption
        )
        graph.wait([creation], sleep)
    progress("publishing")
    media_id = graph.post(f"{graph.token.user_id}/media_publish", creation_id=creation)["id"]
    try:
        permalink = graph.get(media_id, fields="permalink").get("permalink")
    except (InstagramError, httpx.HTTPError):
        permalink = None  # published anyway; the link is a nicety
    return {"id": media_id, "permalink": permalink}
