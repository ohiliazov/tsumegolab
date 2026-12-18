"""Projects on disk: data/projects/<id>/{source.sgf, meta.json, out/}."""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import UTC, datetime
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9]{10}$")


def data_dir() -> Path:
    return Path(os.environ.get("TSUMEGOLAB_DATA", "data")).resolve()


class Projects:
    def __init__(self, root: Path | None = None):
        self.root = (root or data_dir()) / "projects"
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, project_id: str) -> Path:
        if not ID_RE.match(project_id):
            raise KeyError(project_id)
        path = self.root / project_id
        if not path.is_dir():
            raise KeyError(project_id)
        return path

    def create(self, sgf: str, name: str) -> str:
        project_id = secrets.token_hex(5)
        path = self.root / project_id
        path.mkdir()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        (path / "source.sgf").write_text(sgf)
        self._write_meta(path, {"id": project_id, "name": name, "created": now, "updated": now})
        return project_id

    def _write_meta(self, path: Path, meta: dict) -> None:
        (path / "meta.json").write_text(json.dumps(meta, indent=2))

    def meta(self, project_id: str) -> dict:
        return json.loads((self.path(project_id) / "meta.json").read_text())

    def sgf(self, project_id: str) -> str:
        return (self.path(project_id) / "source.sgf").read_text()

    def save_sgf(self, project_id: str, sgf: str) -> None:
        path = self.path(project_id)
        (path / "source.sgf").write_text(sgf)
        meta = self.meta(project_id)
        meta["updated"] = datetime.now(UTC).isoformat(timespec="seconds")
        self._write_meta(path, meta)

    def rename(self, project_id: str, name: str) -> None:
        meta = self.meta(project_id)
        meta["name"] = name
        self._write_meta(self.path(project_id), meta)

    def out_dir(self, project_id: str) -> Path:
        return self.path(project_id) / "out"

    def list(self) -> list[dict]:
        metas = []
        for path in self.root.iterdir():
            if (path / "meta.json").is_file():
                metas.append(json.loads((path / "meta.json").read_text()))
        return sorted(metas, key=lambda m: m["updated"], reverse=True)

    def delete(self, project_id: str) -> None:
        import shutil

        shutil.rmtree(self.path(project_id))
