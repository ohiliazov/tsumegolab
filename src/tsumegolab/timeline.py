"""Turns a game record into a sequence of frames: thumbnail, solution, wrong answers, replay."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .analysis import (
    Line,
    Region,
    Verdict,
    auto_region,
    full_region,
    path_to,
    problem_lines,
    start_node,
    to_play,
)
from .moves import MIN_HOLD
from .position import Position, Snapshot
from .render import Frame
from .tree import GameRecord

COLOR_NAME = {"B": "Black", "W": "White"}
VERDICT_ONLY_RE = re.compile(
    r"^\s*(right|correct|wrong|incorrect|ok|fail(ure)?)[\s.!]*$", re.IGNORECASE
)


def reading_time(text: str) -> float:
    return min(9.0, max(2.0, 1.2 + len(text) / 16))


def clean_comment(text: str) -> str:
    return "" if VERDICT_ONLY_RE.match(text) else text.strip()


def problem_name(record: GameRecord) -> str:
    for key in ("GN",):
        if value := record.info(key):
            return value
    start = start_node(record)
    for text in (start.name, start.comment):
        if text and len(text) <= 40 and "\n" not in text and "to play" not in text.lower():
            return text
    return ""


def start_position(record: GameRecord) -> Position:
    pos = Position(record.size)
    start = start_node(record)
    for node in path_to(start, start):
        pos.apply(node)
    pos.marks, pos.labels, pos.last_move = {}, {}, None
    return pos


@dataclass
class TsumegoOptions:
    fmt: str = "portrait"
    show_comments: bool = True
    number_moves: bool = True
    move_seconds: float = 1.1
    region: Region | None = None
    verdicts: dict[int, Verdict] = field(default_factory=dict)  # per-line overrides
    solution_lines: list[int] | None = None  # None: the first correct line
    wrong_lines: list[int] | None = None  # None: every wrong line (up to max_wrong)
    max_wrong: int = 6
    title: str | None = None  # subtitle shown under "Black to play"


@dataclass
class ReplayOptions:
    fmt: str = "portrait"
    moves_per_second: float = 6.0
    show_comments: bool = False
    number_moves: bool = False
    region: Region | None = None
    end_hold: float = 3.0


def resolve_lines(record: GameRecord, opts: TsumegoOptions) -> tuple[list[Line], list[Line]]:
    lines = problem_lines(record)
    for line in lines:
        if line.index in opts.verdicts:
            line.verdict = opts.verdicts[line.index]
    correct = [line for line in lines if line.verdict == "correct"]
    wrong = [line for line in lines if line.verdict == "wrong"]
    by_index = {line.index: line for line in lines}
    if opts.solution_lines is not None:
        correct = [by_index[i] for i in opts.solution_lines if i in by_index]
    else:
        correct = correct[:1]
    if opts.wrong_lines is not None:
        wrong = [by_index[i] for i in opts.wrong_lines if i in by_index]
    else:
        wrong = wrong[: opts.max_wrong]
    return correct, wrong


def tsumego_region(record: GameRecord, opts: TsumegoOptions) -> Region:
    return opts.region or auto_region(record)


def thumbnail_frame(record: GameRecord, opts: TsumegoOptions) -> Frame:
    snap = start_position(record).snapshot()
    subtitle = opts.title if opts.title is not None else problem_name(record)
    return Frame(snap, title=f"{COLOR_NAME[to_play(record)]} to play", subtitle=subtitle)


def _line_frames(
    record: GameRecord,
    line: Line,
    opts: TsumegoOptions,
    title: str,
    subtitle: str,
    verdict: Verdict,
    end_title: str,
) -> list[Frame]:
    pos = start_position(record)
    frames = [Frame(pos.snapshot(), title=title, subtitle=subtitle, duration=1.2)]
    number = 0
    last_comment = ""
    for node in line.nodes:
        if node.move:
            number += 1
        pos.apply(node, number if (opts.number_moves and node.move) else None)
        comment = clean_comment(node.comment) if opts.show_comments else ""
        last_comment = comment or ""
        is_last = node is line.nodes[-1]
        duration = opts.move_seconds
        if comment and not is_last:
            duration = max(duration, reading_time(comment))
        if node.move:
            duration = max(duration, MIN_HOLD[pos.move_kind])
        frames.append(
            Frame(
                pos.snapshot(),
                title=title,
                subtitle=subtitle,
                caption=comment if not is_last else "",
                duration=duration,
            )
        )
    end = frames[-1]
    frames.append(
        Frame(
            end.snapshot,
            title=end_title,
            subtitle=subtitle,
            caption=last_comment,
            badge=verdict,
            duration=max(2.5, reading_time(last_comment) if last_comment else 0),
            animate=False,
        )
    )
    return frames


def solution_frames(record: GameRecord, opts: TsumegoOptions) -> list[Frame]:
    correct, _ = resolve_lines(record, opts)
    name = opts.title if opts.title is not None else problem_name(record)
    frames: list[Frame] = []
    for i, line in enumerate(correct, 1):
        subtitle = name if len(correct) == 1 else f"Solution {i} of {len(correct)}"
        frames += _line_frames(record, line, opts, "Solution", subtitle, "correct", "Correct!")
    return frames


def wrong_frames(record: GameRecord, opts: TsumegoOptions) -> list[Frame]:
    _, wrong = resolve_lines(record, opts)
    frames: list[Frame] = []
    for i, line in enumerate(wrong, 1):
        subtitle = f"Wrong answer {i} of {len(wrong)}" if len(wrong) > 1 else "Wrong answer"
        frames += _line_frames(record, line, opts, "Common mistake", subtitle, "wrong", "Wrong")
    return frames


def replay_title(record: GameRecord) -> str:
    pb, pw = record.info("PB"), record.info("PW")
    if pb or pw:
        return f"{pb or 'Black'} vs {pw or 'White'}"
    return record.info("GN") or "Game replay"


def replay_frames(record: GameRecord, opts: ReplayOptions) -> list[Frame]:
    title = replay_title(record)
    meta = " · ".join(v for v in (record.info("EV"), record.info("DT")) if v)
    pos = Position(record.size)
    pos.apply(record.root)
    pos.marks, pos.labels = {}, {}
    frames = [Frame(pos.snapshot(), title=title, subtitle=meta, duration=1.5, animate=False)]
    step = 1 / opts.moves_per_second
    number = 0
    for node in record.root.main_line():
        if node.move:
            number += 1
        pos.apply(node, number if (opts.number_moves and node.move) else None)
        comment = clean_comment(node.comment) if opts.show_comments else ""
        hold = MIN_HOLD[pos.move_kind] if node.move else 0.0
        frames.append(
            Frame(
                pos.snapshot(),
                title=title,
                subtitle=f"Move {pos.move_number}",
                caption=comment,
                duration=max(step, hold, reading_time(comment) if comment else 0.0),
            )
        )
    result = record.info("RE")
    frames.append(
        Frame(
            frames[-1].snapshot,
            title=title,
            subtitle=f"Result: {result}" if result else f"{pos.move_number} moves",
            duration=opts.end_hold,
            animate=False,
        )
    )
    return frames


def replay_region(record: GameRecord, opts: ReplayOptions) -> Region:
    return opts.region or full_region(record.size)


def snapshots(frames: list[Frame]) -> list[Snapshot]:
    return [f.snapshot for f in frames]
