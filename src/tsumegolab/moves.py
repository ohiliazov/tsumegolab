"""Move kinds (regular / good / best / bad / mistake) and how each one is animated.

Kinds come from the SGF itself, so they can be set in the maxiGos editor:

==========  =========================================  ==========================
kind        SGF                                        glyph in N[] or C[]
==========  =========================================  ==========================
good        TE[1] (maxiGos "Good move" once), IT[]     ``!``, ``!?``
best        TE[2] (maxiGos "Good move" twice)          ``!!``
bad         BM[1] (maxiGos "Bad move" once), DO[]      ``?``, ``?!``
very_bad    BM[2] (maxiGos "Bad move" twice)           ``??``
==========  =========================================  ==========================

A move named ``N[Tesuji]`` counts as best and ``N[Suji]`` as good. In comments only a
standalone glyph at the start or end counts, so "Can Black live?" stays regular.
"""

from __future__ import annotations

import math
import re
from typing import Literal

from .tree import GameNode

MoveKind = Literal["regular", "good", "best", "bad", "very_bad"]
KINDS: tuple[MoveKind, ...] = ("regular", "good", "best", "bad", "very_bad")

GLYPH: dict[MoveKind, str] = {"good": "!", "best": "!!", "bad": "?", "very_bad": "??"}
LABEL: dict[MoveKind, str] = {
    "regular": "Regular move",
    "good": "Good move",
    "best": "Best move",
    "bad": "Bad move",
    "very_bad": "Mistake",
}
# the usual review colours: best blue, good green, bad amber, mistake red
COLOR: dict[MoveKind, tuple[int, int, int]] = {
    "best": (24, 128, 255),
    "good": (40, 190, 80),
    "bad": (255, 168, 0),
    "very_bad": (240, 40, 40),
}
# glyph ink on the badge: dark on amber, where white would not read
INK: dict[MoveKind, tuple[int, int, int]] = {
    "best": (255, 255, 255),
    "good": (255, 255, 255),
    "bad": (60, 36, 0),
    "very_bad": (255, 255, 255),
}

_GLYPH_KIND: dict[str, MoveKind] = {
    "!!": "best",
    "!": "good",
    "!?": "good",
    "?!": "bad",
    "?": "bad",
    "??": "very_bad",
}
_GLYPH = r"(!!|\?\?|!\?|\?!|!|\?)"
_LEADING = re.compile(rf"^\s*{_GLYPH}(?=\s|$)")
_TRAILING = re.compile(rf"(?:^|\s){_GLYPH}\s*$")
_NAME_WORDS: dict[str, MoveKind] = {"tesuji": "best", "suji": "good"}


def move_kind(node: GameNode) -> MoveKind:
    if node.move is None:
        return "regular"
    if "TE" in node.props:
        return "best" if node.get("TE") == "2" else "good"
    if "BM" in node.props:
        return "very_bad" if node.get("BM") == "2" else "bad"
    if "IT" in node.props:
        return "good"
    if "DO" in node.props:
        return "bad"
    for text in (node.name, node.comment):
        match = _LEADING.match(text) or _TRAILING.search(text)
        if match:
            return _GLYPH_KIND[match.group(1)]
    name = node.name.lower()
    for word, kind in _NAME_WORDS.items():
        if re.search(rf"\b{word}\b", name):
            return kind
    return "regular"


# ---------------------------------------------------------------------------- timing

IMPACT = 0.2  # seconds from the start of a move until the stone touches the board
CAPTURE_FADE = 0.25
EFFECT_SECONDS: dict[MoveKind, float] = {
    "regular": IMPACT + CAPTURE_FADE,
    "good": 0.85,
    "best": 1.25,
    "bad": 0.95,
    "very_bad": 1.25,
}
# a marked move stays on screen at least this long, so the effect can be seen
MIN_HOLD: dict[MoveKind, float] = {
    "regular": 0.0,
    "good": 1.4,
    "best": 2.0,
    "bad": 1.5,
    "very_bad": 2.0,
}


def ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in(t: float) -> float:
    return t * t


def clamp(t: float) -> float:
    return min(1.0, max(0.0, t))


def stone_motion(kind: MoveKind, tau: float, cell: float) -> tuple[float, float, float, float]:
    """How the newly played stone looks ``tau`` seconds into its move.

    Returns (scale, alpha, lift, dx) where lift moves its shadow away and dx wobbles it.
    """
    if kind in ("best", "very_bad"):  # slam: accelerate down, squash, settle
        if tau < IMPACT:
            d = ease_in(tau / IMPACT)
            return 1.5 - 0.56 * d, clamp(tau / 0.06), 1 - d, 0.0
        settle = clamp((tau - IMPACT) / 0.16)
        scale = 0.94 + 0.06 * ease_out(settle)
    else:  # drop
        d = ease_out(clamp(tau / IMPACT))
        scale, lift = 1 + 0.3 * (1 - d), 1 - d
        if tau < IMPACT:
            return scale, clamp(tau / IMPACT * 2.2), lift, 0.0
    dx = 0.0
    if kind in ("bad", "very_bad"):  # it does not sit right: a decaying wobble
        after = tau - IMPACT
        amp = (0.07 if kind == "bad" else 0.1) * cell
        dx = amp * math.sin(2 * math.pi * 7 * after) * math.exp(-5 * after)
    return (scale if kind in ("best", "very_bad") else 1.0), 1.0, 0.0, dx


def board_shake(kind: MoveKind, tau: float, cell: float) -> tuple[int, int]:
    """Whole-board shake for mistakes."""
    if kind != "very_bad" or tau < IMPACT:
        return 0, 0
    after = tau - IMPACT
    amp = 0.07 * cell * math.exp(-6 * after)
    return round(amp * math.sin(2 * math.pi * 17 * after)), round(
        amp * 0.6 * math.cos(2 * math.pi * 13 * after)
    )
