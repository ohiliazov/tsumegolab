"""A navigable game tree on top of the vendored sgflib parser.

sgflib models SGF literally (sequences + variations). For rendering we want plain
nodes with parent/children links, so this module flattens the parse result.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from string import ascii_letters

from .sgf import SGFGameTree, SGFParser

Point = tuple[int, int]  # (x, y), 0-based from the top-left corner


class SGFError(ValueError):
    pass


@dataclass(eq=False)
class GameNode:
    props: dict[str, list[str]]
    parent: GameNode | None = None
    children: list[GameNode] = field(default_factory=list)

    def get(self, key: str, default: str | None = None) -> str | None:
        values = self.props.get(key)
        return values[0] if values else default

    def get_all(self, key: str) -> list[str]:
        return self.props.get(key, [])

    @property
    def move(self) -> tuple[str, str] | None:
        """(color, raw point) for a B/W node, else None. Empty point means pass."""
        for color in ("B", "W"):
            if color in self.props:
                return color, self.get(color) or ""
        return None

    @property
    def comment(self) -> str:
        return (self.get("C") or "").strip()

    @property
    def name(self) -> str:
        return (self.get("N") or "").strip()

    def main_line(self) -> Iterator[GameNode]:
        """This node's descendants following first children."""
        node = self
        while node.children:
            node = node.children[0]
            yield node

    def iter_subtree(self) -> Iterator[GameNode]:
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))


@dataclass
class GameRecord:
    root: GameNode
    size: tuple[int, int]  # (width, height)

    @property
    def width(self) -> int:
        return self.size[0]

    @property
    def height(self) -> int:
        return self.size[1]

    def info(self, key: str) -> str:
        return (self.root.get(key) or "").strip()


def _flatten(tree: SGFGameTree, parent: GameNode | None) -> GameNode:
    first: GameNode | None = None
    node = parent
    for sgf_node in tree.sequence:
        props = {key: sorted(values) for key, values in sgf_node.items()}
        child = GameNode(props=props, parent=node)
        if node is not None:
            node.children.append(child)
        first = first or child
        node = child
    for variation in tree.variations:
        _flatten(variation, node)
    assert first is not None
    return first


def parse_size(raw: str | None) -> tuple[int, int]:
    if not raw:
        return 19, 19
    try:
        if ":" in raw:
            w, h = raw.split(":", 1)
            return int(w), int(h)
        return int(raw), int(raw)
    except ValueError as err:
        raise SGFError(f"Invalid SZ[{raw}]") from err


def load_sgf(text: str) -> GameRecord:
    text = text.strip().lstrip("\ufeff")
    start = text.find("(")
    if start < 0:
        raise SGFError("Not an SGF file: no game tree found")
    try:
        collection = SGFParser(text[start:]).parse_game_trees()
    except Exception as err:  # sgflib raises a few different errors
        raise SGFError(f"Cannot parse SGF: {err}") from err
    if not collection:
        raise SGFError("Cannot parse SGF: no game tree found")
    root = _flatten(collection[0], None)
    size = parse_size(root.get("SZ"))
    if not (1 <= size[0] <= 52 and 1 <= size[1] <= 52):
        raise SGFError(f"Unsupported board size {size}")
    return GameRecord(root=root, size=size)


def parse_point(raw: str, size: tuple[int, int]) -> Point | None:
    """SGF point -> (x, y). Returns None for a pass ("" or "tt" on boards <= 19)."""
    if not raw or (raw == "tt" and size[0] <= 19 and size[1] <= 19):
        return None
    if len(raw) != 2 or raw[0] not in ascii_letters or raw[1] not in ascii_letters:
        raise SGFError(f"Invalid point [{raw}]")
    x, y = ascii_letters.index(raw[0]), ascii_letters.index(raw[1])
    if x >= size[0] or y >= size[1]:
        raise SGFError(f"Point [{raw}] is off the board")
    return x, y


def parse_points(values: list[str], size: tuple[int, int]) -> list[Point]:
    """Expands FF[4] compressed point lists such as AB[aa:cc]."""
    points: list[Point] = []
    for raw in values:
        if ":" in raw:
            a, b = raw.split(":", 1)
            pa, pb = parse_point(a, size), parse_point(b, size)
            if pa is None or pb is None:
                continue
            for x in range(min(pa[0], pb[0]), max(pa[0], pb[0]) + 1):
                for y in range(min(pa[1], pb[1]), max(pa[1], pb[1]) + 1):
                    points.append((x, y))
        else:
            point = parse_point(raw, size)
            if point is not None:
                points.append(point)
    return points


COLUMNS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"


def human_point(point: Point | None, size: tuple[int, int]) -> str:
    if point is None:
        return "pass"
    x, y = point
    col = COLUMNS[x] if x < len(COLUMNS) else f"{x + 1}-"
    return f"{col}{size[1] - y}"
