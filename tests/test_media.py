import subprocess

import pytest

from tsumegolab.analysis import auto_region
from tsumegolab.posts import make_replay_post, make_tsumego_post
from tsumegolab.render import FORMATS, Renderer
from tsumegolab.timeline import ReplayOptions, TsumegoOptions, solution_frames, thumbnail_frame
from tsumegolab.tree import load_sgf
from tsumegolab.video import encode, ffmpeg_exe


def duration(path) -> float:
    cmd = [ffmpeg_exe(), "-i", str(path)]
    out = subprocess.run(cmd, check=False, capture_output=True, text=True).stderr
    hms = out.split("Duration: ")[1].split(",")[0]
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


@pytest.mark.parametrize("fmt", ["square", "portrait", "reel"])
def test_thumbnail_sizes(sabaki_sgf, fmt):
    record = load_sgf(sabaki_sgf)
    renderer = Renderer(record.size, auto_region(record), FORMATS[fmt])
    img = renderer.render(thumbnail_frame(record, TsumegoOptions()))
    assert img.size == (FORMATS[fmt].width, FORMATS[fmt].height)


def test_transition_frame_renders(sabaki_sgf):
    record = load_sgf(sabaki_sgf)
    frames = solution_frames(record, TsumegoOptions())
    renderer = Renderer(record.size, auto_region(record))
    a = renderer.render(frames[2], frames[1].snapshot, 0.1)  # seconds into the drop
    b = renderer.render(frames[2])
    assert a.tobytes() != b.tobytes()


def test_encode_duration(sabaki_sgf, tmp_path):
    record = load_sgf(sabaki_sgf)
    frames = solution_frames(record, TsumegoOptions(move_seconds=0.5))
    renderer = Renderer(record.size, auto_region(record), FORMATS["square"])
    total = sum(f.duration for f in frames)
    seconds = encode(frames, renderer, tmp_path / "s.mp4")
    assert seconds == pytest.approx(total, abs=0.1)
    assert duration(tmp_path / "s.mp4") == pytest.approx(total, abs=0.15)


def test_tsumego_post(sabaki_sgf, tmp_path):
    assets = make_tsumego_post(load_sgf(sabaki_sgf), TsumegoOptions(fmt="square"), tmp_path)
    assert set(assets.files) == {"thumbnail", "solution", "wrong", "caption"}
    assert "White to play" in assets.caption
    for name in assets.files.values():
        assert (tmp_path / name).stat().st_size > 0


def test_replay_post(game_sgf, tmp_path):
    opts = ReplayOptions(fmt="square", moves_per_second=20)
    assets = make_replay_post(load_sgf(game_sgf), opts, tmp_path)
    assert set(assets.files) == {"thumbnail", "replay", "caption"}
    assert "#shusaku" in assets.caption


def test_bowls_change_only_now_and_then(sabaki_sgf):
    from tsumegolab.analysis import full_region
    from tsumegolab.scene import TAKE_EVERY

    record = load_sgf(sabaki_sgf)
    renderer = Renderer(record.size, full_region(record.size), FORMATS["square"])
    full = renderer.base_for((0, 0)).tobytes()
    assert renderer.base_for((TAKE_EVERY - 1, 0)).tobytes() == full
    assert renderer.base_for((TAKE_EVERY, 0)).tobytes() != full
