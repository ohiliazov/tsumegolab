import json
import stat
import time

import pytest
from fake_instagram import USER_ID, FakeInstagram
from fastapi.testclient import TestClient
from PIL import Image

from tsumegolab import auth, instagram
from tsumegolab.app import app
from tsumegolab.instagram import Graph, InstagramError, Plan, Token

BASE = "https://tsumegolab.example.com"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_DATA", str(tmp_path))
    monkeypatch.setenv("TSUMEGOLAB_PUBLIC_URL", BASE)
    monkeypatch.setenv("TSUMEGOLAB_INSTAGRAM_APP_ID", "app-1")
    monkeypatch.setenv("TSUMEGOLAB_INSTAGRAM_APP_SECRET", "app-secret")
    for var in (
        "TSUMEGOLAB_PASSWORD",
        "TSUMEGOLAB_GITHUB_CLIENT_ID",
        "TSUMEGOLAB_INSTAGRAM_USERNAME",
    ):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


@pytest.fixture
def fake(monkeypatch):
    fake = FakeInstagram()
    monkeypatch.setattr(auth, "http_client", fake.client)
    return fake


def connected(now: float | None = None, **kw) -> Token:
    now = time.time() if now is None else now
    token = Token(
        access_token="long-1",
        user_id=USER_ID,
        username="tsumegolab",
        expires_at=now + 60 * 86400,
        refreshed_at=now,
    )
    for k, v in kw.items():
        setattr(token, k, v)
    instagram.save_token(token)
    return token


def rendered(out, size=(1080, 1350), videos=("solution.mp4", "wrong.mp4")):
    out.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, "white").save(out / "thumbnail.png")
    for name in videos:
        (out / name).write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (out / "caption.txt").write_text("Black to play.\n\n#tsumego")
    return out


def url_for(name):
    return f"{BASE}/files/p/{name}"


# --------------------------------------------------------------------------- what gets posted


def test_plan_carousel_reel_and_image(tmp_path):
    out = rendered(tmp_path / "a")
    plan = instagram.plan_post(out)
    assert plan == Plan("carousel", ["thumbnail.jpg", "solution.mp4", "wrong.mp4"])
    assert plan.describe() == "Carousel: thumbnail, solution video, wrong answers video"

    out = rendered(tmp_path / "b", size=(1080, 1920), videos=("replay.mp4",))
    assert instagram.plan_post(out) == Plan("reel", ["replay.mp4"], cover="thumbnail.jpg")

    out = rendered(tmp_path / "c", size=(1080, 1080), videos=())
    assert instagram.plan_post(out).type == "image"


def test_plan_refuses_tall_feed_posts_and_missing_renders(tmp_path):
    with pytest.raises(InstagramError, match="4:5"):
        instagram.plan_post(rendered(tmp_path / "a", size=(1080, 1920)))
    with pytest.raises(InstagramError, match="Generate"):
        instagram.plan_post(tmp_path / "nothing")


def test_caption_limits():
    assert instagram.check_caption("  hi #go  ") == "hi #go"
    with pytest.raises(InstagramError, match="2200"):
        instagram.check_caption("x" * 2201)
    five = "#tsumego #baduk #weiqi #igo #lifeanddeath"
    assert instagram.check_caption(f"Black to play.\n\n{five}").endswith(five)
    with pytest.raises(InstagramError, match="6 hashtags; Instagram allows 5"):
        instagram.check_caption(f"{five} #go")


def test_jpeg_thumbnail(tmp_path):
    out = rendered(tmp_path)
    jpg = instagram.jpeg_thumbnail(out)
    assert jpg.read_bytes()[:3] == b"\xff\xd8\xff"
    with Image.open(jpg) as img:
        assert img.size == (1080, 1350)


# --------------------------------------------------------------------------- publishing flow


def test_publish_carousel(env, fake):
    fake.polls_until_ready = 2  # videos are IN_PROGRESS on the first poll
    sleeps, stages = [], []
    with fake.client() as http:
        graph = Graph(http, connected())
        plan = Plan("carousel", ["thumbnail.jpg", "solution.mp4", "wrong.mp4"])
        result = instagram.publish(
            graph, plan, "Black to play.", url_for, stages.append, sleeps.append
        )

    created = fake.calls_to(f"{USER_ID}/media", "POST")
    image, solution, wrong, carousel = created
    assert image == {"image_url": f"{BASE}/files/p/thumbnail.jpg", "is_carousel_item": "true"}
    assert solution == {
        "media_type": "VIDEO",
        "video_url": f"{BASE}/files/p/solution.mp4",
        "is_carousel_item": "true",
    }
    assert wrong["video_url"].endswith("wrong.mp4")
    assert carousel == {
        "media_type": "CAROUSEL",
        "children": "1000,1001,1002",
        "caption": "Black to play.",
    }
    assert fake.published == ["1003"]
    assert result == {"id": "media-1003", "permalink": "https://www.instagram.com/p/media-1003/"}
    assert sleeps == [3, 3]  # one wait for the items, one for the carousel
    assert stages == ["checking quota", "uploading", "processing videos", "publishing"]
    # the token travels in a header, never in the URL
    assert all("access_token" not in p for _, path, p in fake.calls if "/v27.0/" in path)


def test_publish_reel_uses_thumbnail_as_cover(env, fake):
    with fake.client() as http:
        graph = Graph(http, connected())
        plan = Plan("reel", ["replay.mp4"], cover="thumbnail.jpg")
        instagram.publish(graph, plan, "Shusaku", url_for, sleep=lambda s: None)
    (reel,) = fake.calls_to(f"{USER_ID}/media", "POST")
    assert reel == {
        "media_type": "REELS",
        "video_url": f"{BASE}/files/p/replay.mp4",
        "caption": "Shusaku",
        "cover_url": f"{BASE}/files/p/thumbnail.jpg",
        "share_to_feed": "true",
    }
    assert fake.published == ["1000"]


def test_publish_stops_on_container_error(env, fake):
    fake.fail_status = "ERROR"
    with fake.client() as http, pytest.raises(InstagramError, match="bad video"):
        plan = Plan("carousel", ["thumbnail.jpg", "solution.mp4"])
        instagram.publish(Graph(http, connected()), plan, "c", url_for, sleep=lambda s: None)
    assert fake.published == []


def test_publish_gives_up_after_polling(env, fake, monkeypatch):
    monkeypatch.setattr(instagram, "POLL_DELAYS", (1, 2))
    fake.polls_until_ready = 99
    sleeps = []
    with fake.client() as http, pytest.raises(InstagramError, match="still processing"):
        plan = Plan("image", ["thumbnail.jpg"])
        instagram.publish(Graph(http, connected()), plan, "c", url_for, sleep=sleeps.append)
    assert sleeps == [1, 2]
    assert fake.published == []


def test_publish_respects_daily_limit(env, fake):
    fake.quota_usage = 50
    with fake.client() as http, pytest.raises(InstagramError, match="50 of 50"):
        instagram.publish(Graph(http, connected()), Plan("image", ["thumbnail.jpg"]), "c", url_for)
    assert fake.calls_to(f"{USER_ID}/media") == []


def test_graph_errors_are_readable(env, fake):
    with fake.client() as http, pytest.raises(InstagramError, match="Invalid OAuth access token"):
        Graph(http, connected(access_token="revoked")).quota()


# --------------------------------------------------------------------------- tokens


def test_connect_exchanges_code_for_long_lived_token(env, fake):
    with fake.client() as http:
        token = instagram.connect(http, "good-code#_", f"{BASE}/auth/instagram/callback", now=1000)
    assert token.access_token == "long-1"
    assert (token.user_id, token.username) == (USER_ID, "tsumegolab")
    assert token.expires_at == 1000 + 5184000
    (exchange,) = fake.calls_to("/oauth/access_token")
    assert exchange["code"] == "good-code"  # Meta appends "#_" to the code
    assert exchange["redirect_uri"] == f"{BASE}/auth/instagram/callback"
    path = instagram.token_path()
    assert json.loads(path.read_text())["access_token"] == "long-1"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_connect_refuses_another_account(env, fake, monkeypatch):
    monkeypatch.setenv("TSUMEGOLAB_INSTAGRAM_USERNAME", "@TsumegoLab")
    fake.username = "someone_else"
    with fake.client() as http, pytest.raises(InstagramError, match="someone_else"):
        instagram.connect(http, "good-code", "x")
    assert instagram.load_token() is None


def test_token_refresh(env, fake):
    now = 10_000_000.0
    connected(now=now)
    with fake.client() as http:
        # fresh: used as is
        assert instagram.current_token(http, now=now + 86400).access_token == "long-1"
        assert fake.calls_to("/refresh_access_token") == []
        # a week old: refreshed and saved
        later = now + instagram.REFRESH_AFTER + 1
        token = instagram.current_token(http, now=later)
    assert token.access_token == "long-2"
    assert token.expires_at == later + 5184000
    assert instagram.load_token().refreshed_at == later


def test_expired_token_is_not_used(env, fake):
    connected(expires_at=time.time() - 1)
    with fake.client() as http:
        assert instagram.current_token(http) is None


# --------------------------------------------------------------------------- web routes


@pytest.fixture
def client(env, fake):
    return TestClient(app, base_url="https://testserver")  # cookies are Secure


def make_project(client, sabaki_sgf) -> tuple[str, object]:
    pid = client.post("/api/projects", data={"sgf": sabaki_sgf}).json()["id"]
    return pid, rendered(env_out(pid))


def env_out(pid):
    from tsumegolab.storage import Projects

    return Projects().path(pid) / "out"


def test_connect_flow(client, fake):
    res = client.get("/auth/instagram?next=/p/abc", follow_redirects=False)
    assert res.status_code == 303
    url = res.headers["location"]
    assert url.startswith("https://www.instagram.com/oauth/authorize?")
    assert "instagram_business_content_publish" in url
    assert "redirect_uri=https%3A%2F%2Ftsumegolab.example.com%2Fauth%2Finstagram%2Fcallback" in url
    state = url.split("state=")[1].split("&")[0]

    bad = client.get(
        "/auth/instagram/callback?code=good-code&state=forged", follow_redirects=False
    )
    assert bad.status_code == 400

    res = client.get(
        f"/auth/instagram/callback?code=good-code&state={state}", follow_redirects=False
    )
    assert res.headers["location"] == "/p/abc"
    status = client.get("/api/instagram").json()
    assert status["connected"] and status["account"]["username"] == "tsumegolab"
    assert status["quota"] == {"usage": 3, "total": 50}
    assert "access_token" not in json.dumps(status)

    assert client.post("/api/instagram/disconnect").json() == {"ok": True}
    assert client.get("/api/instagram").json()["connected"] is False


def test_connect_denied_goes_back_with_error(client):
    url = client.get("/auth/instagram?next=/p/abc", follow_redirects=False).headers["location"]
    state = url.split("state=")[1].split("&")[0]
    res = client.get(
        f"/auth/instagram/callback?error=access_denied&state={state}", follow_redirects=False
    )
    assert res.headers["location"] == "/p/abc?instagram_error=access_denied"


def test_publish_endpoint(client, fake, sabaki_sgf):
    pid, _ = make_project(client, sabaki_sgf)
    assert client.post(f"/api/projects/{pid}/publish", json={}).status_code == 409  # not connected
    connected()
    status = client.get(f"/api/projects/{pid}/publish").json()
    assert status == {
        "status": "idle",
        "plan": "Carousel: thumbnail, solution video, wrong answers video",
    }

    res = client.post(f"/api/projects/{pid}/publish", json={"caption": "Edited caption"})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "running"
    for _ in range(100):
        state = client.get(f"/api/projects/{pid}/publish").json()
        if state["status"] != "running":
            break
        time.sleep(0.05)
    assert state["status"] == "published", state.get("error")
    assert state["permalink"].startswith("https://www.instagram.com/p/")

    carousel = fake.calls_to(f"{USER_ID}/media", "POST")[-1]
    assert carousel["caption"] == "Edited caption"
    image_url = fake.calls_to(f"{USER_ID}/media", "POST")[0]["image_url"]
    assert image_url.startswith(f"{BASE}/files/{pid}/thumbnail.jpg?v=")
    # Instagram downloads the media from the public /files/ URL
    assert client.get(f"/files/{pid}/thumbnail.jpg").headers["content-type"] == "image/jpeg"


def test_publish_endpoint_reports_failures(client, fake, sabaki_sgf):
    pid, out = make_project(client, sabaki_sgf)
    connected()
    Image.new("RGB", (1080, 1920)).save(out / "thumbnail.png")
    res = client.post(f"/api/projects/{pid}/publish", json={})
    assert res.status_code == 422 and "4:5" in res.json()["detail"]

    Image.new("RGB", (1080, 1350)).save(out / "thumbnail.png")
    fake.fail_status = "EXPIRED"
    client.post(f"/api/projects/{pid}/publish", json={})
    for _ in range(100):
        state = client.get(f"/api/projects/{pid}/publish").json()
        if state["status"] != "running":
            break
        time.sleep(0.05)
    assert state["status"] == "error"
    assert "could not process" in state["error"]


def test_interrupted_publish_is_reported(client, sabaki_sgf):
    pid, out = make_project(client, sabaki_sgf)
    (out.parent / "publish.json").write_text(
        json.dumps({"status": "running", "stage": "uploading"})
    )
    state = client.get(f"/api/projects/{pid}/publish").json()
    assert state["status"] == "error" and "restarted" in state["error"]
