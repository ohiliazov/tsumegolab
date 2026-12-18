import pytest
from fastapi.testclient import TestClient

from tsumegolab.app import app, decode_sgf


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_DATA", str(tmp_path))
    return TestClient(app)


def create(client, sgf: str) -> str:
    res = client.post("/api/projects", data={"sgf": sgf})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def test_project_flow(client, sabaki_sgf):
    pid = create(client, sabaki_sgf)
    project = client.get(f"/api/projects/{pid}").json()
    assert project["summary"]["kind"] == "tsumego"
    assert len(project["summary"]["lines"]) == 2

    preview = client.post(f"/api/projects/{pid}/preview", json={"fmt": "square"})
    assert preview.headers["content-type"] == "image/png"

    res = client.post(
        f"/api/projects/{pid}/render",
        json={"fmt": "square", "solution_lines": [0], "wrong_lines": [1], "move_seconds": 0.4},
    )
    assert res.status_code == 200, res.text
    files = res.json()["files"]
    assert {"thumbnail", "solution", "wrong", "caption"} <= set(files)
    assert client.get(files["solution"]).status_code == 200

    listing = client.get("/api/projects").json()
    assert listing[0]["thumbnail"].startswith(f"/files/{pid}/thumbnail.png")


def test_upload_file(client, sabaki_sgf):
    res = client.post(
        "/api/projects", files={"file": ("my problem.sgf", sabaki_sgf.encode(), "text/plain")}
    )
    pid = res.json()["id"]
    assert client.get(f"/api/projects/{pid}").json()["name"] == "my problem"


def test_blank_project_and_editor(client):
    res = client.post("/api/projects", data={"size": "13"})
    pid = res.json()["id"]
    page = client.get(f"/p/{pid}/editor").text
    assert 'data-maxigos-sgf="(;FF[4]GM[1]CA[UTF-8]SZ[13])"' in page


def test_save_sgf(client, sabaki_sgf):
    pid = create(client, sabaki_sgf)
    res = client.put(f"/api/projects/{pid}/sgf", json={"sgf": "(;SZ[9]AB[cc];B[dd])"})
    assert res.json()["summary"]["size"] == [9, 9]
    assert client.put(f"/api/projects/{pid}/sgf", json={"sgf": "nope"}).status_code == 422


def test_bad_input(client):
    assert client.post("/api/projects", data={"sgf": "not sgf"}).status_code == 422
    assert client.get("/api/projects/0123456789").status_code == 404
    assert client.get("/api/projects/../etc").status_code == 404
    assert client.get("/files/0123456789/source.sgf").status_code == 404


def test_decode_sgf_charset():
    raw = "(;CA[Shift_JIS]GN[本因坊秀策])".encode("shift_jis")
    assert "本因坊秀策" in decode_sgf(raw)


def test_password_guards_everything_but_files(client, sabaki_sgf, monkeypatch):
    pid = create(client, sabaki_sgf)
    client.post(f"/api/projects/{pid}/render", json={"fmt": "square", "move_seconds": 0.4})
    monkeypatch.setenv("TSUMEGOLAB_PASSWORD", "s3cret")

    for path in ("/", f"/p/{pid}", "/api/projects", "/static/style.css"):
        res = client.get(path)
        assert res.status_code == 401, path
        assert res.headers["www-authenticate"].startswith("Basic")
    assert client.get("/api/projects", auth=("me", "wrong")).status_code == 401
    assert client.get("/api/projects", auth=("anyone", "s3cret")).status_code == 200
    assert client.delete(f"/api/projects/{pid}").status_code == 401

    # Instagram fetches media by URL, so outputs stay public
    assert client.get(f"/files/{pid}/thumbnail.png").status_code == 200
    assert client.get("/healthz").json() == {"ok": True}
