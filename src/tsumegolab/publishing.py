"""Routes for connecting the Instagram account and publishing a project to it.

A publish runs in a background thread (videos take a while to process on Instagram's side);
its state is kept in ``<project>/publish.json`` and polled by the project page.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from . import auth, instagram
from .instagram import InstagramError
from .storage import Projects

log = logging.getLogger("tsumegolab.instagram")
router = APIRouter()
STATE_COOKIE = "tsumegolab_instagram"
REFRESH_CHECK_SECONDS = 12 * 3600

_running: set[str] = set()
_running_lock = threading.Lock()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _redirect_uri(request: Request) -> str:
    return f"{auth.public_base(request)}/auth/instagram/callback"


# --------------------------------------------------------------------------- account


@router.get("/auth/instagram")
def instagram_connect(request: Request, next: str | None = None) -> Response:
    state, cookie = auth.begin_oauth(next)
    try:
        url = instagram.authorize_url(_redirect_uri(request), state)
    except InstagramError as err:
        raise HTTPException(409, str(err)) from err
    return auth.redirect_with_state(request, url, STATE_COOKIE, cookie)


@router.get("/auth/instagram/callback")
def instagram_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> Response:
    next_url = auth.finish_oauth(request, STATE_COOKIE, state)
    if next_url is None:
        raise HTTPException(400, "Instagram sign-in expired or was tampered with; try again")
    sep = "&" if "?" in next_url else "?"
    if error or not code:
        message = error_description or error or "no code"
        return RedirectResponse(f"{next_url}{sep}{urlencode({'instagram_error': message})}", 303)
    try:
        with auth.http_client() as http:
            instagram.connect(http, code, _redirect_uri(request))
    except (InstagramError, httpx.HTTPError, KeyError) as err:
        log.warning("Instagram connect failed: %s", err)
        message = str(err) if isinstance(err, InstagramError) else "Could not reach Instagram"
        return RedirectResponse(f"{next_url}{sep}{urlencode({'instagram_error': message})}", 303)
    res = RedirectResponse(next_url, status_code=303)
    res.delete_cookie(STATE_COOKIE)
    return res


@router.get("/api/instagram")
def instagram_status() -> dict:
    status = {
        "configured": instagram.app_credentials() is not None,
        "connected": False,
        "account": None,
        "quota": None,
    }
    try:
        with auth.http_client() as http:
            token = instagram.current_token(http)
            if token is None:
                return status
            status |= {"connected": True, "account": token.public()}
            status["quota"] = instagram.Graph(http, token).quota()
    except (InstagramError, httpx.HTTPError) as err:
        status["error"] = str(err)
    return status


@router.post("/api/instagram/disconnect")
def instagram_disconnect() -> dict:
    instagram.delete_token()
    return {"ok": True}


# --------------------------------------------------------------------------- publishing


def _state_path(store: Projects, project_id: str):
    try:
        return store.path(project_id) / "publish.json"
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err


def _read_state(store: Projects, project_id: str) -> dict:
    path = _state_path(store, project_id)
    # Look before reading: the worker writes its final state before it leaves _running.
    alive = project_id in _running
    if not path.is_file():
        return {"status": "idle"}
    state = json.loads(path.read_text())
    if state.get("status") == "running" and not alive:
        state |= {"status": "error", "error": "Interrupted (the server restarted); try again"}
    return state


def _write_state(store: Projects, project_id: str, state: dict) -> None:
    path = _state_path(store, project_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(path)


@router.get("/api/projects/{project_id}/publish")
def publish_status(project_id: str) -> dict:
    store = Projects()
    state = _read_state(store, project_id)
    try:
        state["plan"] = instagram.plan_post(store.out_dir(project_id)).describe()
    except InstagramError as err:
        state["plan_error"] = str(err)
    return state


class PublishBody(BaseModel):
    caption: str | None = None


def _run(
    store: Projects, project_id: str, plan: instagram.Plan, caption: str, base: str, state: dict
) -> None:
    out = store.out_dir(project_id)

    def url_for(name: str) -> str:
        version = int((out / name).stat().st_mtime)
        return f"{base}/files/{project_id}/{name}?v={version}"

    def progress(stage: str) -> None:
        state["stage"] = stage
        _write_state(store, project_id, state)

    try:
        with auth.http_client() as http:
            token = instagram.current_token(http)
            if token is None:
                raise InstagramError("Instagram is not connected")
            result = instagram.publish(
                instagram.Graph(http, token), plan, caption, url_for, progress
            )
        state |= {"status": "published", "finished": _now(), **result}
        state.pop("stage", None)
    except (InstagramError, httpx.HTTPError, KeyError) as err:
        log.warning("Publishing %s failed: %s", project_id, err)
        message = str(err) if isinstance(err, InstagramError) else f"Instagram call failed: {err}"
        state |= {"status": "error", "error": message, "finished": _now()}
    except Exception as err:  # keep the state file honest whatever happens
        log.exception("Publishing %s crashed", project_id)
        state |= {"status": "error", "error": f"Unexpected error: {err}", "finished": _now()}
    finally:
        _write_state(store, project_id, state)
        with _running_lock:
            _running.discard(project_id)


@router.post("/api/projects/{project_id}/publish")
def publish(project_id: str, body: PublishBody, request: Request) -> dict:
    store = Projects()
    previous = _read_state(store, project_id)
    out = store.out_dir(project_id)
    if instagram.load_token() is None:
        raise HTTPException(409, "Connect the Instagram account first")
    try:
        plan = instagram.plan_post(out)
        caption = body.caption if body.caption is not None else (out / "caption.txt").read_text()
        caption = instagram.check_caption(caption)
    except InstagramError as err:
        raise HTTPException(422, str(err)) from err
    except FileNotFoundError as err:
        raise HTTPException(422, "Generate the post first") from err
    if "thumbnail.jpg" in plan.items or plan.cover:
        instagram.jpeg_thumbnail(out)
    with _running_lock:
        if project_id in _running:
            raise HTTPException(409, "Already publishing this project")
        _running.add(project_id)
    state = {
        "status": "running",
        "stage": "starting",
        "type": plan.type,
        "started": _now(),
        "previous": {k: previous[k] for k in ("permalink", "finished") if k in previous}
        if previous.get("status") == "published"
        else previous.get("previous"),
    }
    _write_state(store, project_id, state)
    base = auth.public_base(request)
    threading.Thread(
        target=_run, args=(store, project_id, plan, caption, base, state), daemon=True
    ).start()
    return {**state, "plan": plan.describe()}


# --------------------------------------------------------------------------- keep the token alive


async def _refresh_forever() -> None:
    while True:
        try:
            with auth.http_client() as http:
                await asyncio.to_thread(instagram.current_token, http)
        except Exception as err:  # noqa: BLE001 - try again next time
            log.warning("Instagram token refresh failed: %s", err)
        await asyncio.sleep(REFRESH_CHECK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Refreshes the Instagram token in the background, so it survives quiet months."""
    task = asyncio.create_task(_refresh_forever())
    try:
        yield
    finally:
        task.cancel()
