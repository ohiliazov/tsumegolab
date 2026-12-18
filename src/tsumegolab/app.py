"""Web UI + JSON API."""

from __future__ import annotations

import base64
import binascii
import html
import io
import os
import re
import secrets
import time
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis
from .analysis import Region
from .posts import make_replay_post, make_tsumego_post
from .render import FORMATS, Renderer
from .storage import Projects
from .timeline import (
    ReplayOptions,
    TsumegoOptions,
    replay_frames,
    replay_region,
    thumbnail_frame,
    tsumego_region,
)
from .tree import GameRecord, SGFError, load_sgf

STATIC = Path(__file__).parent / "web" / "static"
OUTPUT_FILES = {"thumbnail.png", "solution.mp4", "wrong.mp4", "replay.mp4", "caption.txt"}
CHARSET_RE = re.compile(rb"CA\[([^\]]+)\]")

# Paths anyone may fetch: generated media (Instagram downloads it by URL) and the health check.
PUBLIC_PATHS = ("/files/", "/healthz")

app = FastAPI(title="tsumegolab")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _authorized(header: str, password: str) -> bool:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        _, _, given = base64.b64decode(encoded).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    return secrets.compare_digest(given.encode(), password.encode())


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """With TSUMEGOLAB_PASSWORD set, everything except PUBLIC_PATHS needs it (any username)."""
    password = os.environ.get("TSUMEGOLAB_PASSWORD")
    if not password or request.url.path.startswith(PUBLIC_PATHS):
        return await call_next(request)
    if _authorized(request.headers.get("authorization", ""), password):
        return await call_next(request)
    return Response(
        "Password required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="tsumegolab"'},
    )


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


def projects() -> Projects:
    return Projects()


def decode_sgf(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if match := CHARSET_RE.search(raw):
        try:
            return raw.decode(match.group(1).decode("ascii", "ignore").strip())
        except (LookupError, UnicodeDecodeError):
            pass
    return raw.decode("latin-1")


def _load(project_id: str) -> tuple[Projects, GameRecord]:
    store = projects()
    try:
        sgf = store.sgf(project_id)
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err
    try:
        return store, load_sgf(sgf)
    except SGFError as err:
        raise HTTPException(422, str(err)) from err


# --------------------------------------------------------------------------- pages


@app.get("/", response_class=HTMLResponse)
def index_page() -> str:
    return (STATIC / "index.html").read_text()


@app.get("/p/{project_id}", response_class=HTMLResponse)
def project_page(project_id: str) -> str:
    return (STATIC / "project.html").read_text()


@app.get("/p/{project_id}/editor", response_class=HTMLResponse)
def editor_page(project_id: str) -> str:
    try:
        sgf = projects().sgf(project_id)
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err
    template = (STATIC / "editor.html").read_text()
    return template.replace("{{SGF}}", html.escape(sgf, quote=True))


# --------------------------------------------------------------------------- api


@app.get("/api/projects")
def list_projects() -> list[dict]:
    store = projects()
    items = []
    for meta in store.list():
        thumb = store.out_dir(meta["id"]) / "thumbnail.png"
        if thumb.is_file():
            meta["thumbnail"] = f"/files/{meta['id']}/thumbnail.png?v={int(thumb.stat().st_mtime)}"
        items.append(meta)
    return items


@app.post("/api/projects")
async def create_project(
    file: Annotated[UploadFile | None, File()] = None,
    sgf: Annotated[str | None, Form()] = None,
    name: Annotated[str | None, Form()] = None,
    size: Annotated[int, Form()] = 19,
) -> dict:
    if file is not None and file.filename:
        text = decode_sgf(await file.read())
        name = name or Path(file.filename).stem
    elif sgf and sgf.strip():
        text = sgf
    else:  # blank board, to be set up in the editor
        if not 2 <= size <= 25:
            raise HTTPException(422, "Board size must be between 2 and 25")
        text = f"(;FF[4]GM[1]CA[UTF-8]SZ[{size}])"
        name = name or "New problem"
    try:
        record = load_sgf(text)
    except SGFError as err:
        raise HTTPException(422, str(err)) from err
    name = name or record.info("GN") or analysis.summary(record)["kind"].title()
    return {"id": projects().create(text, name)}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict:
    store, record = _load(project_id)
    out = store.out_dir(project_id)
    outputs = (
        {
            f.name: f"/files/{project_id}/{f.name}?v={int(f.stat().st_mtime)}"
            for f in sorted(out.glob("*"))
            if f.name in OUTPUT_FILES
        }
        if out.is_dir()
        else {}
    )
    return {
        **store.meta(project_id),
        "sgf": store.sgf(project_id),
        "summary": analysis.summary(record),
        "outputs": outputs,
        "caption": (out / "caption.txt").read_text() if (out / "caption.txt").is_file() else "",
    }


class SgfBody(BaseModel):
    sgf: str


@app.put("/api/projects/{project_id}/sgf")
def save_sgf(project_id: str, body: SgfBody) -> dict:
    try:
        record = load_sgf(body.sgf)
    except SGFError as err:
        raise HTTPException(422, str(err)) from err
    store = projects()
    try:
        store.save_sgf(project_id, body.sgf)
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err
    return {"summary": analysis.summary(record)}


class RenameBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@app.patch("/api/projects/{project_id}")
def rename_project(project_id: str, body: RenameBody) -> dict:
    try:
        projects().rename(project_id, body.name)
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err
    return {"ok": True}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str) -> dict:
    try:
        projects().delete(project_id)
    except KeyError as err:
        raise HTTPException(404, "Project not found") from err
    return {"ok": True}


class RegionBody(BaseModel):
    x0: int
    y0: int
    x1: int
    y1: int

    def to_region(self, size: tuple[int, int]) -> Region:
        x0, x1 = sorted((self.x0, self.x1))
        y0, y1 = sorted((self.y0, self.y1))
        w, h = size
        return Region(max(0, x0), max(0, y0), min(w - 1, x1), min(h - 1, y1))


class RenderOptions(BaseModel):
    kind: Literal["tsumego", "replay"] | None = None
    fmt: Literal["square", "portrait", "reel"] = "portrait"
    region: RegionBody | None = None
    title: str | None = None
    show_comments: bool = True
    number_moves: bool = True
    move_seconds: float = Field(1.1, ge=0.3, le=5)
    include_wrong: bool = True
    verdicts: dict[int, Literal["correct", "wrong"]] = {}
    solution_lines: list[int] | None = None
    wrong_lines: list[int] | None = None
    moves_per_second: float = Field(6.0, ge=0.5, le=30)

    def tsumego(self, record: GameRecord) -> TsumegoOptions:
        return TsumegoOptions(
            fmt=self.fmt,
            show_comments=self.show_comments,
            number_moves=self.number_moves,
            move_seconds=self.move_seconds,
            region=self.region.to_region(record.size) if self.region else None,
            verdicts=self.verdicts,
            solution_lines=self.solution_lines,
            wrong_lines=self.wrong_lines,
            title=self.title,
        )

    def replay(self, record: GameRecord) -> ReplayOptions:
        return ReplayOptions(
            fmt=self.fmt,
            moves_per_second=self.moves_per_second,
            show_comments=self.show_comments,
            number_moves=False,
            region=self.region.to_region(record.size) if self.region else None,
        )


@app.post("/api/projects/{project_id}/preview")
def preview(project_id: str, opts: RenderOptions) -> Response:
    _, record = _load(project_id)
    kind = opts.kind or analysis.guess_kind(record)
    if kind == "tsumego":
        t_opts = opts.tsumego(record)
        renderer = Renderer(record.size, tsumego_region(record, t_opts), FORMATS[opts.fmt])
        img = renderer.render(thumbnail_frame(record, t_opts))
    else:
        r_opts = opts.replay(record)
        renderer = Renderer(record.size, replay_region(record, r_opts), FORMATS[opts.fmt])
        img = renderer.render(replay_frames(record, r_opts)[-1])
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    return Response(buf.getvalue(), media_type="image/png")


@app.post("/api/projects/{project_id}/render")
def render(project_id: str, opts: RenderOptions) -> JSONResponse:
    store, record = _load(project_id)
    kind = opts.kind or analysis.guess_kind(record)
    out = store.out_dir(project_id)
    if out.is_dir():
        for f in out.iterdir():
            if f.name in OUTPUT_FILES:
                f.unlink()
    started = time.monotonic()
    try:
        if kind == "tsumego":
            assets = make_tsumego_post(record, opts.tsumego(record), out, wrong=opts.include_wrong)
        else:
            assets = make_replay_post(record, opts.replay(record), out)
    except RuntimeError as err:
        raise HTTPException(500, str(err)) from err
    version = int(time.time())
    return JSONResponse(
        {
            "kind": kind,
            "files": {
                role: f"/files/{project_id}/{name}?v={version}"
                for role, name in assets.files.items()
            },
            "durations": assets.durations,
            "caption": assets.caption,
            "seconds": round(time.monotonic() - started, 1),
        }
    )


@app.get("/files/{project_id}/{name}")
def output_file(project_id: str, name: str) -> FileResponse:
    if name not in OUTPUT_FILES:
        raise HTTPException(404)
    try:
        path = projects().out_dir(project_id) / name
    except KeyError as err:
        raise HTTPException(404) from err
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})
