"""Renders board frames for Instagram: full-bleed wood board, shaded stones, frosted text panel."""

from __future__ import annotations

import math
import os
import random
import textwrap
from dataclasses import dataclass, field
from functools import cache
from typing import Literal

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import moves, scene
from .analysis import Region
from .position import Snapshot
from .stones import SHADOW_DIR, stone_sprite, variant_for
from .tree import Point

Badge = Literal["correct", "wrong"] | None
RGB = tuple[int, int, int]


@dataclass(frozen=True)
class Format:
    width: int
    height: int
    safe_top: int = 0  # areas Instagram covers with its own UI (reels)
    safe_bottom: int = 0


FORMATS: dict[str, Format] = {
    "square": Format(1080, 1080),
    "portrait": Format(1080, 1350),
    "reel": Format(1080, 1920, safe_top=220, safe_bottom=380),
}


@dataclass(frozen=True)
class Theme:
    wood_light: RGB = (240, 210, 152)  # kaya
    wood_dark: RGB = (214, 172, 108)
    line: RGB = (40, 29, 18)
    panel: tuple[int, int, int, int] = (20, 16, 12, 178)
    text: RGB = (255, 255, 255)
    muted: RGB = (226, 214, 196)
    neutral: RGB = (246, 186, 72)
    correct: RGB = (52, 199, 89)
    wrong: RGB = (255, 69, 58)
    handle: str = "@tsumegolab"


@dataclass
class Frame:
    snapshot: Snapshot
    title: str = ""
    subtitle: str = ""
    caption: str = ""
    badge: Badge = None
    duration: float = 1.0
    animate: bool = True  # animate stones appearing/disappearing vs. the previous frame


# --------------------------------------------------------------------------- fonts

_FONT_CANDIDATES = {
    "heavy": [
        ("/System/Library/Fonts/Avenir Next.ttc", 8),
        ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ],
    "bold": [
        ("/System/Library/Fonts/Avenir Next.ttc", 0),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ],
    "regular": [
        ("/System/Library/Fonts/Avenir Next.ttc", 5),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ],
}


@cache
def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    override = os.environ.get(f"TSUMEGOLAB_FONT_{weight.upper()}")
    candidates = [(override, 0)] if override else []
    for path, index in candidates + _FONT_CANDIDATES[weight]:
        try:
            return ImageFont.truetype(path, size, index=index)
        except OSError:
            continue
    return ImageFont.load_default(size)


def wrap(text: str, fnt: ImageFont.FreeTypeFont, max_width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            if fnt.getlength(f"{current} {word}") <= max_width:
                current = f"{current} {word}"
            else:
                lines.append(current)
                current = word
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = textwrap.shorten(
            lines[-1] + " …", width=max(8, len(lines[-1])), placeholder=" …"
        )
    return lines


# --------------------------------------------------------------------------- sprites

SS = 4  # supersampling factor for sprites


def _disc_mask(size: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    return mask


@cache
def shadow_sprite(d: int) -> Image.Image:
    pad = d // 3
    size = d + 2 * pad
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((pad, pad, pad + d, pad + d), fill=(30, 18, 6, 120))
    return shadow.filter(ImageFilter.GaussianBlur(d * 0.06))


@cache
def mark_sprite(kind: str, d: int, color: RGB) -> Image.Image:
    big = d * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    w = max(SS, int(big * 0.075))
    c = big / 2
    r = big * 0.27
    rgba = (*color, 255)
    if kind == "circle":
        draw.ellipse((c - r, c - r, c + r, c + r), outline=rgba, width=w)
    elif kind == "square":
        r *= 0.85
        draw.rectangle((c - r, c - r, c + r, c + r), outline=rgba, width=w)
    elif kind == "triangle":
        r *= 1.15
        pts = [(c, c - r), (c + r * 0.87, c + r * 0.5), (c - r * 0.87, c + r * 0.5)]
        draw.polygon(pts, outline=rgba, width=w)
    elif kind == "cross":
        r *= 0.8
        draw.line((c - r, c - r, c + r, c + r), fill=rgba, width=w)
        draw.line((c - r, c + r, c + r, c - r), fill=rgba, width=w)
    elif kind == "dot":
        r *= 0.55
        draw.ellipse((c - r, c - r, c + r, c + r), fill=rgba)
    return img.resize((d, d), Image.LANCZOS)


@cache
def badge_sprite(kind: str, d: int, color: RGB) -> Image.Image:
    big = d * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, big - 1, big - 1), fill=(*color, 255))
    w = int(big * 0.12)
    if kind == "correct":
        pts = [(big * 0.27, big * 0.52), (big * 0.44, big * 0.68), (big * 0.74, big * 0.36)]
        draw.line(pts, fill=(255, 255, 255, 255), width=w, joint="curve")
    else:
        a, b = big * 0.32, big * 0.68
        draw.line((a, a, b, b), fill=(255, 255, 255, 255), width=w)
        draw.line((a, b, b, a), fill=(255, 255, 255, 255), width=w)
    return img.resize((d, d), Image.LANCZOS)


@cache
def _vignette_mask(size: tuple[int, int]) -> Image.Image:
    w, h = size
    g = Image.radial_gradient("L").resize((round(w * 1.15), round(h * 1.15)), Image.BICUBIC)
    g = g.crop(
        ((g.width - w) // 2, (g.height - h) // 2, (g.width - w) // 2 + w, (g.height - h) // 2 + h)
    )
    return g.point(lambda v: round(255 * max(0.0, (v / 255 - 0.45) / 0.55) ** 1.6))


def vignette(size: tuple[int, int], color: RGB, strength: float) -> Image.Image:
    layer = Image.new("RGBA", size, (*color, 0))
    layer.putalpha(_vignette_mask(size).point(lambda v: round(v * strength)))
    return layer


@cache
def glyph_badge(glyph: str, d: int, color: RGB, ink: RGB = (255, 255, 255)) -> Image.Image:
    big = d * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    border = max(SS, round(big * 0.08))
    draw.ellipse((0, 0, big - 1, big - 1), fill=(255, 255, 255, 255))
    draw.ellipse((border, border, big - 1 - border, big - 1 - border), fill=(*color, 255))
    size = round(big * (0.62 if len(glyph) == 1 else 0.5))
    draw.text(
        (big / 2, big / 2 + big * 0.02),
        glyph,
        font=font("heavy", size),
        fill=(*ink, 255),
        anchor="mm",
    )
    return img.resize((d, d), Image.LANCZOS)


def wood_texture(width: int, height: int, theme: Theme, seed: int = 7) -> Image.Image:
    """Procedural kaya-like grain: vertical streaks plus slow tone variation."""
    rng = random.Random(seed)

    def noise(w: int, h: int) -> Image.Image:
        return Image.frombytes("L", (w, h), bytes(rng.randrange(256) for _ in range(w * h)))

    streaks = noise(width // 3, 24).resize((width, height), Image.BICUBIC)
    fine = noise(width // 2, 90).resize((width, height), Image.BICUBIC)
    tone = noise(6, 8).resize((width, height), Image.BICUBIC).filter(ImageFilter.GaussianBlur(40))
    grain = Image.blend(Image.blend(streaks, fine, 0.35), tone, 0.35)
    grain = ImageOps.autocontrast(grain, cutoff=1).filter(ImageFilter.GaussianBlur(0.8))
    grain = grain.point(lambda v: int(70 + v * 0.55))  # keep it subtle
    return ImageOps.colorize(grain, black=theme.wood_dark, white=theme.wood_light).convert("RGB")


# --------------------------------------------------------------------------- renderer


def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


def _hoshi(size: int) -> list[int]:
    if size >= 11:
        return [3, size // 2, size - 4]
    if size >= 9:
        return [2, size // 2, size - 3]
    return []


@dataclass
class Renderer:
    board_size: tuple[int, int]
    region: Region
    fmt: Format = field(default_factory=lambda: FORMATS["portrait"])
    theme: Theme = field(default_factory=Theme)
    caption_lines: int = 0  # caption space to reserve below the board (max over the video)

    def __post_init__(self) -> None:
        W, H = self.fmt.width, self.fmt.height
        self.pad = round(W * 0.044)
        self.title_font = font("heavy", round(W * 0.066))
        self.subtitle_font = font("bold", round(W * 0.033))
        self.caption_font = font("regular", round(W * 0.037))
        self.panel_reserved = self._panel_height(self.caption_lines, True) + self.pad
        self._layout_board()
        self.wood = wood_texture(W, H, self.theme)
        self.base = self._draw_base()
        self.number_font = font("bold", max(10, round(self.cell * 0.46)))
        self.number_font_small = font("bold", max(10, round(self.cell * 0.36)))
        self.label_font = font("bold", max(10, round(self.cell * 0.5)))

    # ---- layout

    def _panel_height(self, caption_lines: int, has_subtitle: bool) -> int:
        h = self.pad * 0.75 * 2 + self.title_font.size * 1.15
        if has_subtitle:
            h += self.subtitle_font.size * 1.45
        if caption_lines:
            h += self.pad * 0.5 + caption_lines * self.caption_font.size * 1.3
        return round(h)

    def _layout_board(self) -> None:
        W, H = self.fmt.width, self.fmt.height
        w, h = self.board_size
        r = self.region
        ax0, ax1 = 0, W
        ay0 = self.fmt.safe_top + self.pad * 0.5
        ay1 = H - self.fmt.safe_bottom - self.panel_reserved
        edge, cut = scene.BOARD_BORDER + scene.FLOOR_MARGIN, 0.62
        mL = edge if r.x0 == 0 else cut
        mR = edge if r.x1 == w - 1 else cut
        mT = edge if r.y0 == 0 else cut
        mB = edge if r.y1 == h - 1 else cut
        cell = min((ax1 - ax0) / (r.cols - 1 + mL + mR), (ay1 - ay0) / (r.rows - 1 + mT + mB))
        cell = min(cell, W / 8.0)  # tiny regions: show more board instead of giant stones
        self.cell = cell

        def place(a0: float, a1: float, lo: int, hi: int, n: int, m0: float, m1: float) -> float:
            # hug the real board edge and let the cut side continue into the free space
            at_lo, at_hi = lo == 0, hi == n - 1
            span = cell * (hi - lo + m0 + m1)
            if at_lo and not at_hi:
                start = a0
            elif at_hi and not at_lo:
                start = a1 - span
            else:
                start = a0 + (a1 - a0 - span) / 2
            return start + m0 * cell - lo * cell

        self.ox = place(ax0, ax1, r.x0, r.x1, w, mL, mR)
        self.oy = place(ay0, ay1, r.y0, r.y1, h, mT, mB)
        self.stone_d = max(4, round(cell * 0.96))

    def px(self, point: Point) -> tuple[float, float]:
        return self.ox + point[0] * self.cell, self.oy + point[1] * self.cell

    # ---- static board

    def board_box(self) -> tuple[float, float, float, float]:
        """The kaya block in pixels: the outer lines plus the board's border."""
        w, h = self.board_size
        m = scene.BOARD_BORDER * self.cell
        (x0, y0), (x1, y1) = self.px((0, 0)), self.px((w - 1, h - 1))
        return x0 - m, y0 - m, x1 + m, y1 + m

    def _draw_base(self) -> Image.Image:
        """Builds the room in layers (floor, bowls, board) and returns the opening base."""
        W, H = self.fmt.width, self.fmt.height
        c = self.cell
        bx0, by0, bx1, by1 = box = self.board_box()
        reach = scene.CARPET_CELLS * c
        carpet = (round(bx0 - reach), round(by0 - reach), round(bx1 + reach), round(by1 + reach))
        floor = scene.floor(W, H, carpet, round(c, 2)).convert("RGBA")

        # bowls and lids stand on the floor; the bowls' stones change, so they are a layer
        self._bowls: list[tuple[str, float, float, int, int]] = []
        for kind, color, cx, cy, d in scene.furniture(box, c):
            r = d / 2
            obj = (cx - r, cy - r, cx + r, cy + r)
            if obj[2] < 0 or obj[3] < 0 or obj[0] > W or obj[1] > H:
                continue
            seed = 7 if color == "B" else 11
            if kind == "bowl":
                scene.cast_shadow(floor, obj, "ellipse", d * 0.16, d * 0.07, 0.6)
                self._bowls.append((color, cx, cy, round(d), seed))
            else:
                scene.cast_shadow(floor, obj, "ellipse", d * 0.035, d * 0.03, 0.55)
                self._paste_center(floor, scene.lid_sprite(round(d), seed), cx, cy)
        self._floor = floor

        # the kaya block: about 8 cells thick, so a long soft shadow, plus a contact shadow
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        for lift, blur, strength in ((c * 1.1, c * 0.9, 0.55), (c * 0.2, c * 0.18, 0.45)):
            mask = scene.shadow_mask((W, H), box, "rect", lift, blur, strength)
            shadow = Image.new("RGBA", (W, H), (*scene.SHADOW_INK, 0))
            shadow.putalpha(mask)
            img.alpha_composite(shadow)
        ix0, iy0, ix1, iy1 = (round(v) for v in box)
        top = self.wood.crop((ix0, iy0, ix1, iy1)).convert("RGBA")
        img.paste(top, (ix0, iy0))
        bevel = ImageDraw.Draw(img)
        bw = max(1, round(c * 0.05))
        bevel.line((ix0, iy1, ix0, iy0, ix1, iy0), fill=(255, 238, 200, 255), width=bw)
        bevel.line((ix1, iy0, ix1, iy1, ix0, iy1), fill=(150, 108, 58, 255), width=bw)

        k = 2
        grid = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
        draw = ImageDraw.Draw(grid)
        w, h = self.board_size
        lw = max(2, round(c * 0.035 * k))
        ew = round(lw * 1.7)
        x_first, x_last = self.px((0, 0))[0] * k, self.px((w - 1, 0))[0] * k
        y_first, y_last = self.px((0, 0))[1] * k, self.px((0, h - 1))[1] * k
        for x in range(w):
            X = self.px((x, 0))[0] * k
            width = ew if x in (0, w - 1) else lw
            draw.line((X, y_first, X, y_last), fill=self.theme.line, width=width)
        for y in range(h):
            Y = self.px((0, y))[1] * k
            width = ew if y in (0, h - 1) else lw
            draw.line((x_first - ew / 2, Y, x_last + ew / 2, Y), fill=self.theme.line, width=width)
        r = c * 0.105 * k
        for x in _hoshi(w):
            for y in _hoshi(h):
                X, Y = self.px((x, y))
                draw.ellipse((X * k - r, Y * k - r, X * k + r, Y * k + r), fill=self.theme.line)
        img.alpha_composite(grid.resize((W, H), Image.LANCZOS))
        self._board_layer = img
        self._bases: dict[tuple[int, int], Image.Image] = {}
        return self.base_for((0, 0))

    def base_for(self, played: tuple[int, int]) -> Image.Image:
        """The room with the bowls as they are after Black and White played ``played``
        stones: every few moves a stone visibly leaves the top of that player's heap."""
        key = (played[0] // scene.TAKE_EVERY, played[1] // scene.TAKE_EVERY)
        if key not in self._bases:
            if len(self._bases) > 64:
                self._bases.clear()
            img = self._floor.copy()
            for color, cx, cy, d, seed in self._bowls:
                taken = key[0] if color == "B" else key[1]
                sprite = scene.bowl_sprite(d, color, self.stone_d, seed, taken)
                self._paste_center(img, sprite, cx, cy)
            img.alpha_composite(self._board_layer)
            self._bases[key] = img.convert("RGB")
        return self._bases[key]

    # ---- per-frame drawing

    def _paste_center(self, img: Image.Image, sprite: Image.Image, cx: float, cy: float) -> None:
        img.alpha_composite(sprite, (round(cx - sprite.width / 2), round(cy - sprite.height / 2)))

    def _stone(
        self,
        img: Image.Image,
        point: Point,
        color: str,
        scale: float = 1.0,
        alpha: float = 1.0,
        lift: float = 0.0,
        dx: float = 0.0,
    ) -> None:
        d = max(4, round(self.stone_d * scale))
        cx, cy = self.px(point)
        cx += dx
        shadow = shadow_sprite(d)
        sprite = stone_sprite(color, d, variant_for(point))
        if alpha < 1:
            shadow = _fade(shadow, alpha)
            sprite = _fade(sprite, alpha)
        off = d * (0.07 + 0.3 * lift)  # a lifted stone casts its shadow further away
        self._paste_center(img, shadow, cx + off * SHADOW_DIR[0], cy + off * SHADOW_DIR[1])
        self._paste_center(img, sprite, cx, cy)

    def _clear_point(self, img: Image.Image, point: Point) -> None:
        """Hides the grid under a label on an empty intersection."""
        d = round(self.cell * 0.8)
        cx, cy = self.px(point)
        box = (round(cx - d / 2), round(cy - d / 2))
        patch = self.wood.crop((box[0], box[1], box[0] + d, box[1] + d))
        img.paste(patch, box, _disc_mask(d))

    def _text(
        self, img: Image.Image, point: Point, text: str, color: RGB, alpha: float = 1.0
    ) -> None:
        fnt = self.number_font if len(text) <= 2 else self.number_font_small
        cx, cy = self.px(point)
        layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(layer).text(
            (cx, cy + self.cell * 0.02),
            text,
            font=fnt,
            fill=(*color, round(255 * alpha)),
            anchor="mm",
        )
        img.alpha_composite(layer)

    def _draw_board(
        self, img: Image.Image, snap: Snapshot, prev: Snapshot | None, elapsed: float | None
    ) -> None:
        """Draws stones and markup. With ``prev`` and ``elapsed`` (seconds into this frame)
        it animates the change from ``prev``: the played stone moves according to its kind,
        other new stones drop in, captured stones fade out."""
        animating = prev is not None and elapsed is not None
        appearing: set[Point] = set()
        vanishing: dict[Point, str] = {}
        if animating:
            appearing = {p for p, c in snap.stones.items() if prev.stones.get(p) != c}
            vanishing = {p: c for p, c in prev.stones.items() if snap.stones.get(p) != c}
        tau = elapsed or 0.0
        played = snap.last_move if snap.last_move in appearing else None
        kind = snap.move_kind if played is not None else "regular"
        landed = not animating or tau >= moves.IMPACT

        fade = moves.clamp((tau - moves.IMPACT) / moves.CAPTURE_FADE) if animating else 1.0
        for point, color in vanishing.items():
            self._stone(img, point, color, scale=1 - 0.12 * fade, alpha=1 - ease_out_cubic(fade))
        for point, color in snap.stones.items():
            if point in appearing:
                scale, alpha, lift, dx = moves.stone_motion(
                    kind if point == played else "regular", tau, self.cell
                )
                self._stone(img, point, color, scale=scale, alpha=alpha, lift=lift, dx=dx)
            else:
                self._stone(img, point, color)

        # numbers, marks, labels
        for point, number in snap.numbers.items():
            if (point in appearing and not landed) or point in snap.marks or point in snap.labels:
                continue
            color = snap.stones.get(point)
            ink = (255, 255, 255) if color == "B" else (20, 20, 20)
            if color is None:
                self._clear_point(img, point)
                ink = self.theme.line
            self._text(img, point, str(number), ink)
        for point, mark in snap.marks.items():
            color = snap.stones.get(point)
            ink = (255, 255, 255) if color == "B" else self.theme.line
            self._paste_center(img, mark_sprite(mark, self.stone_d, ink), *self.px(point))
        for point, label in snap.labels.items():
            color = snap.stones.get(point)
            if color is None:
                self._clear_point(img, point)
            ink = (
                (255, 255, 255)
                if color == "B"
                else self.theme.line
                if color is None
                else (20, 20, 20)
            )
            self._text(img, point, label, ink)
        last = snap.last_move
        if (
            last is not None
            and last not in snap.numbers
            and last in snap.stones
            and snap.move_kind == "regular"
            and not (last in appearing and not landed)
        ):
            ink = (255, 255, 255) if snap.stones[last] == "B" else (20, 20, 20)
            self._paste_center(img, mark_sprite("circle", self.stone_d, ink), *self.px(last))

        if animating and played is not None:
            self._effect_over(img, played, kind, tau)
        if last is not None and last in snap.stones and snap.move_kind != "regular":
            pop = (
                1.0
                if not animating or last not in appearing
                else moves.clamp((tau - moves.IMPACT) / 0.28)
            )
            if pop > 0:
                self._badge(img, last, snap.move_kind, pop)

    # ---- move-kind effects

    def _effect_over(self, img: Image.Image, point: Point, kind: str, tau: float) -> None:
        if kind == "regular" or tau < moves.IMPACT:
            return
        after = tau - moves.IMPACT
        color = moves.COLOR[kind]
        cx, cy = self.px(point)
        c = self.cell
        k = 2  # supersample the effect layer for smooth rings
        reach = {"good": 1.7, "best": 2.6, "bad": 1.5, "very_bad": 2.6}[kind]
        half = round(c * (reach + 0.3))
        layer = Image.new("RGBA", (half * 2 * k, half * 2 * k), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        o = half * k

        def ring(delay: float, length: float, width: float) -> None:
            u = (after - delay) / length
            if not 0 <= u <= 1:
                return
            r = (0.5 + (reach - 0.5) * ease_out_cubic(u)) * c * k
            alpha = round(255 * (1 - u) ** 1.5)
            w = max(2, round(width * c * k * (1 - 0.5 * u)))
            draw.ellipse((o - r, o - r, o + r, o + r), outline=(*color, alpha), width=w)

        if kind == "good":
            ring(0.0, 0.6, 0.09)
        elif kind == "bad":
            ring(0.0, 0.65, 0.08)
        else:
            ring(0.0, 0.75, 0.11)
            ring(0.14, 0.8, 0.07)
        if kind == "best":  # rays bursting out
            u = after / 0.65
            if 0 <= u <= 1:
                e = ease_out_cubic(u)
                alpha = round(255 * (1 - u))
                for i in range(12):
                    a = i * math.pi / 6 + math.pi / 12
                    r0 = (0.65 + 1.4 * e) * c * k
                    r1 = r0 + (0.45 * (1 - u) + 0.08) * c * k
                    draw.line(
                        (
                            o + r0 * math.cos(a),
                            o + r0 * math.sin(a),
                            o + r1 * math.cos(a),
                            o + r1 * math.sin(a),
                        ),
                        fill=(*color, alpha),
                        width=max(2, round(0.07 * c * k)),
                    )
        layer = layer.resize((half * 2, half * 2), Image.LANCZOS)
        img.alpha_composite(layer, (round(cx - half), round(cy - half)))
        if kind == "very_bad":  # a red flash closing in from the edges
            strength = math.exp(-4.5 * after) * 0.55
            if strength > 0.02:
                img.alpha_composite(vignette(img.size, moves.COLOR[kind], strength))

    def _badge(self, img: Image.Image, point: Point, kind: str, pop: float) -> None:
        # overshoot pop: 0 -> 1.18 -> 1
        scale = 1.18 * ease_out_cubic(min(1, pop / 0.7)) - 0.18 * moves.clamp((pop - 0.7) / 0.3)
        d = max(6, round(self.cell * 0.56 * scale))
        cx, cy = self.px(point)
        sprite = glyph_badge(
            moves.GLYPH[kind], max(6, round(self.cell * 0.56)), moves.COLOR[kind], moves.INK[kind]
        )
        if d != sprite.width:
            sprite = sprite.resize((d, d), Image.LANCZOS)
        self._paste_center(img, sprite, cx + self.cell * 0.36, cy - self.cell * 0.36)

    def _draw_panel(self, img: Image.Image, frame: Frame) -> None:
        W, H = self.fmt.width, self.fmt.height
        theme = self.theme
        cap_w = W - 2 * self.pad - round(self.pad * 1.5)
        caption = (
            wrap(frame.caption, self.caption_font, cap_w, max(self.caption_lines, 0))
            if frame.caption and self.caption_lines
            else []
        )
        ph = self._panel_height(len(caption), True)
        x0, x1 = self.pad, W - self.pad
        y1 = H - self.fmt.safe_bottom - self.pad
        y0 = y1 - ph
        box = (x0, y0, x1, y1)
        radius = round(self.pad * 0.7)

        # frosted glass: blur what is under the panel, then tint it
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
        blurred = img.crop(box).filter(ImageFilter.GaussianBlur(14))
        frosted = img.copy()
        frosted.paste(blurred, box[:2])
        tint = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(tint).rounded_rectangle(box, radius=radius, fill=theme.panel)
        frosted.alpha_composite(tint)
        img.paste(frosted, (0, 0), mask)

        accent = {"correct": theme.correct, "wrong": theme.wrong}.get(
            frame.badge or "", theme.neutral
        )
        draw = ImageDraw.Draw(img)
        stripe = round(self.pad * 0.16)
        draw.rounded_rectangle(
            (
                x0 + radius * 0.55,
                y0 + radius * 0.8,
                x0 + radius * 0.55 + stripe,
                y1 - radius * 0.8,
            ),
            radius=stripe,
            fill=accent,
        )

        tx = x0 + round(self.pad * 1.05)
        ty = y0 + round(self.pad * 0.75)
        if frame.badge:
            bd = round(self.title_font.size * 0.92)
            img.alpha_composite(
                badge_sprite(frame.badge, bd, accent),
                (tx, round(ty + self.title_font.size * 0.6 - bd / 2)),
            )
            tx += bd + round(self.pad * 0.35)
        title_font = self.title_font
        max_w = x1 - tx - self.pad * 0.75
        while title_font.getlength(frame.title) > max_w and title_font.size > 24:
            title_font = font("heavy", title_font.size - 4)
        draw.text(
            (tx, ty + (self.title_font.size - title_font.size) * 0.8),
            frame.title,
            font=title_font,
            fill=theme.text,
        )

        sy = ty + round(self.title_font.size * 1.2)
        sx = x0 + round(self.pad * 1.05)
        if frame.subtitle:
            draw.text((sx, sy), frame.subtitle, font=self.subtitle_font, fill=theme.muted)
        draw.text(
            (x1 - round(self.pad * 0.75), sy),
            theme.handle,
            font=self.subtitle_font,
            fill=(*accent,),
            anchor="ra",
        )

        cy = sy + round(self.subtitle_font.size * 1.45 + self.pad * 0.5)
        for line in caption:
            draw.text((sx, cy), line, font=self.caption_font, fill=theme.text)
            cy += round(self.caption_font.size * 1.3)

    def render(
        self, frame: Frame, prev: Snapshot | None = None, elapsed: float | None = None
    ) -> Image.Image:
        """Renders ``frame`` settled, or ``elapsed`` seconds into its change from ``prev``."""
        img = self.base_for(frame.snapshot.played).convert("RGBA")
        animating = prev is not None and elapsed is not None
        self._draw_board(img, frame.snapshot, prev if animating else None, elapsed)
        if animating and frame.snapshot.last_move is not None:
            dx, dy = moves.board_shake(frame.snapshot.move_kind, elapsed, self.cell)
            if dx or dy:
                shaken = img.copy()
                shaken.paste(img, (dx, dy))
                img = shaken
        if frame.title or frame.caption:
            self._draw_panel(img, frame)
        return img.convert("RGB")


def _fade(sprite: Image.Image, alpha: float) -> Image.Image:
    faded = sprite.copy()
    faded.putalpha(sprite.getchannel("A").point(lambda v: round(v * alpha)))
    return faded


def caption_lines_needed(frames: list[Frame], fmt: Format, max_lines: int = 5) -> int:
    W = fmt.width
    pad = round(W * 0.044)
    fnt = font("regular", round(W * 0.037))
    cap_w = W - 2 * pad - round(pad * 1.5)
    return max(
        (len(wrap(f.caption, fnt, cap_w, max_lines)) for f in frames if f.caption), default=0
    )
