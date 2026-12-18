"""Builds Instagram post assets (thumbnail, videos, caption) from a game record."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .analysis import to_play
from .render import FORMATS, Renderer, caption_lines_needed
from .timeline import (
    COLOR_NAME,
    ReplayOptions,
    TsumegoOptions,
    problem_name,
    replay_frames,
    replay_region,
    replay_title,
    solution_frames,
    thumbnail_frame,
    tsumego_region,
    wrong_frames,
)
from .tree import GameRecord
from .video import encode

TSUMEGO_TAGS = "#tsumego #go #baduk #weiqi #igo #goproblem #lifeanddeath #tsumegolab"
REPLAY_TAGS = "#go #baduk #weiqi #igo #gogame #goreplay #tsumegolab"


@dataclass
class PostAssets:
    files: dict[str, str] = field(default_factory=dict)  # role -> filename in out_dir
    durations: dict[str, float] = field(default_factory=dict)
    caption: str = ""


def tsumego_caption(record: GameRecord, opts: TsumegoOptions) -> str:
    name = opts.title if opts.title is not None else problem_name(record)
    head = f"{COLOR_NAME[to_play(record)]} to play." + (f" {name}" if name else "")
    return f"{head}\nCan you find the solution? Swipe for the answer 👉\n\n{TSUMEGO_TAGS}"


def replay_caption(record: GameRecord) -> str:
    lines = [replay_title(record)]
    if meta := " · ".join(v for v in (record.info("EV"), record.info("DT")) if v):
        lines.append(meta)
    if result := record.info("RE"):
        lines.append(f"Result: {result}")
    tags = REPLAY_TAGS
    players = f"{record.info('PB')} {record.info('PW')}".lower()
    if "shusaku" in players or "shūsaku" in players:
        tags = "#shusaku " + tags
    return "\n".join(lines) + f"\n\n{tags}"


def make_tsumego_post(
    record: GameRecord, opts: TsumegoOptions, out_dir: Path, wrong: bool = True
) -> PostAssets:
    fmt = FORMATS[opts.fmt]
    thumb = thumbnail_frame(record, opts)
    solution = solution_frames(record, opts)
    mistakes = wrong_frames(record, opts) if wrong else []
    renderer = Renderer(
        record.size,
        tsumego_region(record, opts),
        fmt,
        caption_lines=caption_lines_needed(solution + mistakes, fmt) if opts.show_comments else 0,
    )
    assets = PostAssets(caption=tsumego_caption(record, opts))
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer.render(thumb).save(out_dir / "thumbnail.png")
    assets.files["thumbnail"] = "thumbnail.png"
    if solution:
        assets.durations["solution"] = encode(solution, renderer, out_dir / "solution.mp4")
        assets.files["solution"] = "solution.mp4"
    if mistakes:
        assets.durations["wrong"] = encode(mistakes, renderer, out_dir / "wrong.mp4")
        assets.files["wrong"] = "wrong.mp4"
    (out_dir / "caption.txt").write_text(assets.caption)
    assets.files["caption"] = "caption.txt"
    return assets


def make_replay_post(record: GameRecord, opts: ReplayOptions, out_dir: Path) -> PostAssets:
    fmt = FORMATS[opts.fmt]
    frames = replay_frames(record, opts)
    renderer = Renderer(
        record.size,
        replay_region(record, opts),
        fmt,
        caption_lines=caption_lines_needed(frames, fmt) if opts.show_comments else 0,
    )
    assets = PostAssets(caption=replay_caption(record))
    out_dir.mkdir(parents=True, exist_ok=True)
    # cover: the final position reads better than an empty board
    renderer.render(frames[-1]).save(out_dir / "thumbnail.png")
    assets.files["thumbnail"] = "thumbnail.png"
    assets.durations["replay"] = encode(frames, renderer, out_dir / "replay.mp4")
    assets.files["replay"] = "replay.mp4"
    (out_dir / "caption.txt").write_text(assets.caption)
    assets.files["caption"] = "caption.txt"
    return assets
