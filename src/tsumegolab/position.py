"""Board state while walking a game tree, built on sgflib's SGFBoard rules engine."""

from __future__ import annotations

from dataclasses import dataclass, field

from .moves import MoveKind, move_kind
from .sgf import SGFBoard, SGFBoardError
from .sgf.enums import Location, Player
from .tree import GameNode, Point, parse_point, parse_points

MARK_PROPS = {"TR": "triangle", "SQ": "square", "CR": "circle", "MA": "cross"}


@dataclass(frozen=True)
class Snapshot:
    """An immutable picture of the board, ready to be rendered."""

    size: tuple[int, int]
    stones: dict[Point, str]  # point -> "B" | "W"
    numbers: dict[Point, int] = field(default_factory=dict)
    last_move: Point | None = None
    marks: dict[Point, str] = field(default_factory=dict)
    labels: dict[Point, str] = field(default_factory=dict)
    move_number: int = 0
    move_kind: MoveKind = "regular"  # of last_move
    played: tuple[int, int] = (0, 0)  # stones Black and White have put on the board


class Position:
    def __init__(self, size: tuple[int, int]):
        self.size = size
        self.board = SGFBoard(size, Player.BLACK)
        self.numbers: dict[Point, int] = {}
        self.last_move: Point | None = None
        self.move_number = 0
        self.marks: dict[Point, str] = {}
        self.labels: dict[Point, str] = {}
        self.move_kind: MoveKind = "regular"
        self.played = {"B": 0, "W": 0}

    def _set(self, point: Point, loc: Location) -> None:
        self.board._set_coord(point, loc)

    def _force_move(self, point: Point, player: Player) -> None:
        """Places a stone even if sgflib calls it illegal (SGF files are not always legal)."""
        self._set(point, player.loc())
        self.board.player = player
        self.board._capture_stones(point)
        self.board.player = -player

    def play(self, color: str, point: Point | None, number: int | None = None) -> None:
        self.move_number += 1
        player = Player(color)
        if point is None:  # pass
            self.board.player = -player
            self.last_move = None
            return
        self.board.player = player
        self.played[color] += 1
        try:
            self.board.move(point)
        except SGFBoardError:
            self._force_move(point, player)
        self.last_move = point
        self.numbers = {p: n for p, n in self.numbers.items() if self.board._get_loc(p)}
        if number is not None:
            self.numbers[point] = number

    def apply(self, node: GameNode, number: int | None = None) -> None:
        """Applies setup properties, the move and the node's markup."""
        for prop, loc in (("AE", Location.EMPTY), ("AB", Location.BLACK), ("AW", Location.WHITE)):
            for point in parse_points(node.get_all(prop), self.size):
                self._set(point, loc)
                self.numbers.pop(point, None)
        if (move := node.move) is not None:
            color, raw = move
            self.play(color, parse_point(raw, self.size), number)
            self.move_kind = move_kind(node)
        self.marks = {}
        for prop, kind in MARK_PROPS.items():
            for point in parse_points(node.get_all(prop), self.size):
                self.marks[point] = kind
        self.labels = {}
        for raw in node.get_all("LB"):
            if ":" in raw:
                pt, text = raw.split(":", 1)
                point = parse_point(pt, self.size)
                if point is not None:
                    self.labels[point] = text

    def clear_numbers(self) -> None:
        self.numbers = {}

    def snapshot(self) -> Snapshot:
        w, h = self.size
        stones = {
            (x, y): "B" if self.board.data[x][y] is Location.BLACK else "W"
            for x in range(w)
            for y in range(h)
            if self.board.data[x][y] is not Location.EMPTY
        }
        return Snapshot(
            size=self.size,
            stones=stones,
            numbers=dict(self.numbers),
            last_move=self.last_move,
            marks=dict(self.marks),
            labels=dict(self.labels),
            move_number=self.move_number,
            move_kind=self.move_kind,
            played=(self.played["B"], self.played["W"]),
        )
