"""Understands what an SGF is: a problem with correct/wrong lines, or a game record."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .moves import GLYPH, move_kind
from .tree import GameNode, GameRecord, Point, human_point, parse_point, parse_points

Verdict = Literal["correct", "wrong"]
Kind = Literal["tsumego", "replay"]

# Wrong is checked before correct, so "incorrect" never counts as "correct".
WRONG_RE = re.compile(r"\b(wrong|incorrect|fail(?:ure|ed|s)?|mistake)\b", re.IGNORECASE)
CORRECT_RE = re.compile(r"\b(correct|success|solved|ok)\b", re.IGNORECASE)
RIGHT_RE = re.compile(r"\bRIGHT\b|^\s*Right\b")  # "RIGHT" (goproblems), not "on the right"


@dataclass
class Line:
    index: int
    nodes: list[GameNode]  # moves after the start position, leaf last
    verdict: Verdict
    explicit: bool  # verdict came from the SGF itself, not from a fallback guess
    label: str

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "verdict": self.verdict,
            "explicit": self.explicit,
            "label": self.label,
            "moves": len(self.nodes),
            "comment": self.nodes[-1].comment if self.nodes else "",
        }


@dataclass
class Region:
    """Inclusive rectangle of intersections to show."""

    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def cols(self) -> int:
        return self.x1 - self.x0 + 1

    @property
    def rows(self) -> int:
        return self.y1 - self.y0 + 1

    def to_dict(self) -> dict:
        return {"x0": self.x0, "y0": self.y0, "x1": self.x1, "y1": self.y1}


def full_region(size: tuple[int, int]) -> Region:
    return Region(0, 0, size[0] - 1, size[1] - 1)


def start_node(record: GameRecord) -> GameNode:
    """The problem position: root plus any leading setup-only nodes."""
    node = record.root
    while len(node.children) == 1 and node.children[0].move is None:
        node = node.children[0]
    return node


def path_to(node: GameNode, start: GameNode) -> list[GameNode]:
    """Nodes from the root down to ``node`` (inclusive)."""
    path = []
    current: GameNode | None = node
    while current is not None:
        path.append(current)
        current = current.parent
    path.reverse()
    return path


def to_play(record: GameRecord) -> str:
    start = start_node(record)
    for node in path_to(start, start):
        if pl := node.get("PL"):
            return pl.upper()[:1]
    for node in start.iter_subtree():
        if node is not start and (move := node.move):
            return move[0]
    return "B"


def _signal(node: GameNode, player: str) -> Verdict | None:
    text = f"{node.name}\n{node.comment}"
    own_move = node.move is not None and node.move[0] == player
    if (own_move and "BM" in node.props) or WRONG_RE.search(text):
        return "wrong"
    if (own_move and "TE" in node.props) or CORRECT_RE.search(text) or RIGHT_RE.search(text):
        return "correct"
    if f"G{player}" in node.props:
        return "correct"
    if f"G{'W' if player == 'B' else 'B'}" in node.props:
        return "wrong"
    return None


def _label(nodes: list[GameNode], size: tuple[int, int]) -> str:
    parts = []
    for node in nodes:
        if move := node.move:
            color, raw = move
            try:
                point = parse_point(raw, size)
            except ValueError:
                point = None
            parts.append(f"{color} {human_point(point, size)}{GLYPH.get(move_kind(node), '')}")
    return ", ".join(parts) if parts else "(no moves)"


def problem_lines(record: GameRecord) -> list[Line]:
    """Every root-to-leaf line from the problem position, with a correct/wrong verdict."""
    start = start_node(record)
    player = to_play(record)
    leaves = [n for n in start.iter_subtree() if not n.children and n is not start]

    raw: list[tuple[list[GameNode], Verdict | None]] = []
    for leaf in leaves:
        path = path_to(leaf, start)
        nodes = path[path.index(start) + 1 :]
        verdict = None
        for node in reversed(nodes):
            if verdict := _signal(node, player):
                break
        raw.append((nodes, verdict))

    has_correct = any(v == "correct" for _, v in raw)
    has_wrong = any(v == "wrong" for _, v in raw)
    lines = []
    for i, (nodes, verdict) in enumerate(raw):
        explicit = verdict is not None
        if verdict is None:
            if has_correct:
                verdict = "wrong"
            elif has_wrong:
                verdict = "correct"
            else:  # no hints at all: the main line is the solution
                verdict = "correct" if all(n.parent.children[0] is n for n in nodes) else "wrong"
        lines.append(Line(i, nodes, verdict, explicit, _label(nodes, record.size)))
    return lines


def main_line_moves(record: GameRecord) -> int:
    return sum(1 for n in record.root.main_line() if n.move)


def setup_stones(record: GameRecord) -> int:
    start = start_node(record)
    return sum(
        len(parse_points(n.get_all(p), record.size))
        for n in path_to(start, start)
        for p in ("AB", "AW")
    )


def guess_kind(record: GameRecord) -> Kind:
    if setup_stones(record) >= 3 and main_line_moves(record) < 60:
        return "tsumego"
    if main_line_moves(record) == 0:
        return "tsumego"
    return "replay"


def view_region(record: GameRecord) -> Region | None:
    """The VW crop stored in the SGF (maxigos writes this when you crop)."""
    for node in path_to(start_node(record), record.root):
        if "VW" in node.props:
            points = parse_points([v for v in node.get_all("VW") if v], record.size)
            if not points:
                return None
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            return Region(min(xs), min(ys), max(xs), max(ys))
    return None


def auto_region(record: GameRecord, margin: int = 1, snap: int = 3) -> Region:
    """Smallest rectangle around everything that happens in the problem, plus a margin.

    Sides closer than ``snap`` lines to the board edge are extended to the edge, so
    the viewer can see the corner/side the problem lives on.
    """
    if (vw := view_region(record)) is not None:
        return vw
    w, h = record.size
    points: set[Point] = set()
    for node in record.root.iter_subtree():
        for prop in ("AB", "AW", "TR", "SQ", "CR", "MA"):
            points.update(parse_points(node.get_all(prop), record.size))
        for raw in node.get_all("LB"):
            points.update(parse_points([raw.split(":", 1)[0]], record.size))
        if (move := node.move) and (p := parse_point(move[1], record.size)) is not None:
            points.add(p)
    if not points:
        return full_region(record.size)
    x0 = max(0, min(p[0] for p in points) - margin)
    y0 = max(0, min(p[1] for p in points) - margin)
    x1 = min(w - 1, max(p[0] for p in points) + margin)
    y1 = min(h - 1, max(p[1] for p in points) + margin)
    x0 = 0 if x0 < snap else x0
    y0 = 0 if y0 < snap else y0
    x1 = w - 1 if x1 > w - 1 - snap else x1
    y1 = h - 1 if y1 > h - 1 - snap else y1
    region = Region(x0, y0, x1, y1)
    if region.cols >= w * 0.8 and region.rows >= h * 0.8:
        return full_region(record.size)
    return region


def _kind_counts(record: GameRecord) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node in record.root.iter_subtree():
        kind = move_kind(node)
        if kind != "regular":
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def summary(record: GameRecord) -> dict:
    kind = guess_kind(record)
    region = auto_region(record)
    info = {
        key: record.info(key)
        for key in ("GN", "PB", "PW", "BR", "WR", "DT", "EV", "RE", "KM", "PC")
        if record.info(key)
    }
    return {
        "size": list(record.size),
        "kind": kind,
        "to_play": to_play(record),
        "moves": main_line_moves(record),
        "setup_stones": setup_stones(record),
        "region": region.to_dict(),
        "info": info,
        "comment": start_node(record).comment,
        "move_kinds": _kind_counts(record),
        "lines": [line.to_dict() for line in problem_lines(record)] if kind == "tsumego" else [],
    }
