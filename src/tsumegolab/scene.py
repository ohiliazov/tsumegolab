"""The room around the board, after the Yugen no Ma (幽玄の間) title-match room in Tokyo.

Seen from straight above: a sea-green carpet, tatami beyond it, a thick kaya board block
that casts a shadow, and the two players' bowls (go-ke) with their lids turned over on the
floor. Black sits at the bottom, so Black's bowl is at the bottom-right of the board and
White's at the top-left. Everything is lit by the same light as the stones (stones.LIGHT).
"""

from __future__ import annotations

import math
import random
from functools import cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .stones import LIGHT, SHADOW_DIR, stone_sprite

RGB = tuple[int, int, int]

CARPET_DARK: RGB = (84, 113, 108)
CARPET_LIGHT: RGB = (148, 174, 166)
TATAMI_DARK: RGB = (176, 150, 96)
TATAMI_LIGHT: RGB = (214, 190, 132)
TATAMI_EDGE: RGB = (58, 50, 38)  # the cloth border (heri) along the long sides
BOWL_WOOD: RGB = (146, 80, 44)  # mulberry (kuwa)

BOARD_BORDER = 0.62  # kaya beyond the outer lines, in cells
BOWL_CELLS = 6.0  # a bowl is about 13 cm across, a cell about 2.2 cm
CARPET_CELLS = 11.0  # carpet beyond each side of the board
FLOOR_MARGIN = 1.6  # floor shown beyond a real board edge, in cells


def _noise(w: int, h: int, cells_x: int, cells_y: int, seed: int, blur: float = 0) -> np.ndarray:
    rng = random.Random(seed)
    small = Image.frombytes(
        "L", (cells_x, cells_y), bytes(rng.randrange(256) for _ in range(cells_x * cells_y))
    )
    big = small.resize((w, h), Image.BICUBIC)
    if blur:
        big = big.filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(big, dtype=np.float32) / 255
    return (a - a.min()) / max(1e-6, a.max() - a.min())


def _mix(dark: RGB, light: RGB, v: np.ndarray) -> np.ndarray:
    d, li = np.array(dark, np.float32), np.array(light, np.float32)
    return d + (li - d) * v[..., None]


@cache
def floor(
    width: int, height: int, carpet_box: tuple[int, int, int, int], cell: float
) -> Image.Image:
    """Carpet inside ``carpet_box`` (pixels), tatami outside it."""
    W, H = width, height
    # brushed wool: big soft clouds, a medium mottle and fibre-level noise
    clouds = _noise(W, H, 5, 6, 3, blur=W * 0.03)
    mottle = _noise(W, H, max(4, W // 40), max(4, H // 40), 4, blur=2)
    fibre = (
        np.asarray(
            Image.effect_noise((W, H), 40).filter(ImageFilter.GaussianBlur(0.7)), np.float32
        )
        / 255
    )
    v = 0.5 + (0.45 * clouds + 0.3 * mottle + 0.25 * fibre - 0.5) * 0.65
    # the light falls from the up-left: the carpet is a little brighter there
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    v += 0.12 * (1 - (xx / W * 0.5 + yy / H * 0.5)) - 0.06
    carpet = _mix(CARPET_DARK, CARPET_LIGHT, np.clip(v, 0, 1))

    # tatami: woven rush, mats a cell-row of weave wide, cloth border every ~40 cells
    weave = (np.sin(yy / max(2.0, cell * 0.11) * math.pi) * 0.5 + 0.5) ** 2
    t = 0.45 + 0.25 * weave + 0.3 * _noise(W, H, max(4, W // 6), 3, 5)
    tatami = _mix(TATAMI_DARK, TATAMI_LIGHT, np.clip(t, 0, 1))
    mat = cell * 42
    heri = np.mod(xx - carpet_box[0], mat) < cell * 0.45
    tatami[heri] = TATAMI_EDGE

    x0, y0, x1, y1 = carpet_box
    inside = (xx >= x0) & (xx < x1) & (yy >= y0) & (yy < y1)
    out = np.where(inside[..., None], carpet, tatami)
    img = Image.fromarray(out.clip(0, 255).astype(np.uint8), "RGB")
    # the carpet is thick: a soft shadow line where it meets the tatami on the lit side
    edge = Image.new("L", (W, H), 0)
    ImageDraw.Draw(edge).rectangle(carpet_box, outline=255, width=max(1, round(cell * 0.12)))
    edge = edge.filter(ImageFilter.GaussianBlur(cell * 0.08))
    img.paste((40, 46, 40), (0, 0), edge.point(lambda a: a * 0.45))
    return img


def _soft_disc(size: int, radius: float, blur: float) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    c = size / 2
    ImageDraw.Draw(m).ellipse((c - radius, c - radius, c + radius, c + radius), fill=255)
    return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m


def _shade(nx: np.ndarray, ny: np.ndarray, nz: np.ndarray) -> np.ndarray:
    return nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]


def _wood_rings(r: np.ndarray, ang: np.ndarray, seed: int, rings: float) -> np.ndarray:
    rng = np.random.default_rng(seed)
    phase = rng.random() * 6.3
    wobble = 0.015 * np.sin(ang * 3 + phase) + 0.01 * np.sin(ang * 7 - phase)
    return 0.5 + 0.5 * np.sin((r + wobble) * rings * 2 * math.pi + phase)


@cache
def bowl_sprite(d: int, color: str, stone_d: int, seed: int) -> Image.Image:
    """An open bowl seen from above, full of ``color`` stones."""
    s = np.linspace(-1, 1, d, dtype=np.float32)
    ny, nx = np.meshgrid(s, s, indexing="ij")
    r = np.hypot(nx, ny) + 1e-6
    ux, uy = nx / r, ny / r
    ang = np.arctan2(ny, nx)
    LIP, MOUTH = 0.84, 0.77

    # outer shoulder bulges and falls away; the lip is flat; the inner wall faces inwards
    tilt = np.where(r > LIP, (r - LIP) / (1 - LIP) * 1.35 + 0.15, 0.0)
    tilt = np.where(r < MOUTH, 1.0, tilt)
    sign = np.where(r < MOUTH, -1.0, 1.0)
    nxx, nyy, nzz = sign * ux * np.sin(tilt), sign * uy * np.sin(tilt), np.cos(tilt)
    lam = np.clip(_shade(nxx, nyy, nzz), 0, 1)
    grain = _wood_rings(r, ang, seed, 15)
    base = np.array(BOWL_WOOD, np.float32) * (0.86 + 0.2 * grain[..., None])
    rgb = base * (0.38 + 0.75 * lam[..., None])
    # polished lacquer: a soft window highlight on the up-left shoulder
    refl = np.clip(-(nxx * LIGHT[0] + nyy * LIGHT[1]), -1, 1)
    spec = np.exp(-((tilt - 0.75) ** 2) / 0.08) * np.clip(refl, 0, 1) ** 3 * (r > LIP)
    rgb += 90 * spec[..., None]
    lip = (r >= MOUTH) & (r <= LIP)
    rgb[lip] = rgb[lip] * 1.12 + 8
    alpha = np.clip((1 - r) * d / 2, 0, 1)
    img = Image.fromarray(np.dstack([rgb.clip(0, 255), alpha * 255]).astype(np.uint8), "RGBA")

    # stones, heaped below the lip
    rng = random.Random(seed)
    inner = MOUTH * d / 2
    pile = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    c = d / 2
    count = int((inner / (stone_d / 2)) ** 2 * 1.1) + 4
    # a deeper layer first (a touch smaller and darker), then the top of the heap
    for scale, tone in ((0.9, 0.62), (1.0, 1.0)):
        for _ in range(count):
            a = rng.random() * 2 * math.pi
            rad = math.sqrt(rng.random()) * (inner - stone_d * 0.2)
            sd = round(stone_d * scale * rng.uniform(0.93, 1.0))
            sprite = stone_sprite(color, sd, rng.randrange(6))
            if tone < 1:
                sprite = sprite.copy()
                rgb = sprite.convert("RGB").point(lambda v, t=tone: round(v * t))
                rgb.putalpha(sprite.getchannel("A"))
                sprite = rgb
            px, py = c + rad * math.cos(a), c + rad * math.sin(a)
            pile.alpha_composite(sprite, (round(px - sd / 2), round(py - sd / 2)))
    clip = _soft_disc(d, inner, 1)
    pile.putalpha(Image.fromarray(np.minimum(np.asarray(pile.getchannel("A")), np.asarray(clip))))
    # the lip shades the stones on the side the light comes from
    l2 = -np.array(SHADOW_DIR)
    toward = np.clip(ux * l2[0] + uy * l2[1], 0, 1)
    dark = np.clip((r - 0.25) / 0.5, 0, 1) * toward * 0.6 + 0.12 * (r / MOUTH) ** 4
    dark = np.where(r < MOUTH, dark, 0)
    shade = Image.fromarray((dark.clip(0, 1) * 255).astype(np.uint8), "L").filter(
        ImageFilter.GaussianBlur(d * 0.02)
    )
    pile_rgb = Image.composite(Image.new("RGBA", (d, d), (12, 8, 6, 255)), pile, shade)
    pile_rgb.putalpha(pile.getchannel("A"))
    img.alpha_composite(pile_rgb)
    return img


@cache
def lid_sprite(d: int, seed: int) -> Image.Image:
    """A lid turned upside down on the floor: a shallow wooden dish."""
    s = np.linspace(-1, 1, d, dtype=np.float32)
    ny, nx = np.meshgrid(s, s, indexing="ij")
    r = np.hypot(nx, ny) + 1e-6
    ux, uy = nx / r, ny / r
    ang = np.arctan2(ny, nx)
    RIM_IN, RIM_OUT = 0.86, 0.93
    tilt = np.where(r < RIM_IN, (r / RIM_IN) ** 2 * 0.55, 0.0)
    tilt = np.where(r > RIM_OUT, (r - RIM_OUT) / (1 - RIM_OUT) * 1.2, tilt)
    sign = np.where(r < RIM_IN, -1.0, 1.0)
    lam = np.clip(_shade(sign * ux * np.sin(tilt), sign * uy * np.sin(tilt), np.cos(tilt)), 0, 1)
    grain = _wood_rings(r, ang, seed + 1, 9)
    flat = 0.5 + 0.5 * np.sin(nx * 22 + 3 * np.sin(ny * 2.5 + seed))  # face grain of the top
    wood = np.array(BOWL_WOOD, np.float32) * (
        0.88 + 0.06 * grain[..., None] + 0.1 * flat[..., None]
    )
    rgb = wood * (0.42 + 0.72 * lam[..., None])
    rim = (r >= RIM_IN) & (r <= RIM_OUT)
    rgb[rim] = rgb[rim] * 1.12 + 8
    alpha = np.clip((1 - r) * d / 2, 0, 1)
    return Image.fromarray(np.dstack([rgb.clip(0, 255), alpha * 255]).astype(np.uint8), "RGBA")


def cast_shadow(
    img: Image.Image,
    box: tuple[float, float, float, float],
    shape: str,
    lift: float,
    blur: float,
    strength: float,
) -> None:
    """Darkens the floor under an object in ``box``, offset away from the light by ``lift``."""
    W, H = img.size
    mask = Image.new("L", (W, H), 0)
    dx, dy = SHADOW_DIR[0] * lift, SHADOW_DIR[1] * lift
    x0, y0, x1, y1 = box
    shifted = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
    draw = ImageDraw.Draw(mask)
    if shape == "ellipse":
        draw.ellipse(shifted, fill=round(255 * strength))
    else:
        draw.rectangle(shifted, fill=round(255 * strength))
    mask = mask.filter(ImageFilter.GaussianBlur(blur))
    img.paste((14, 18, 16), (0, 0), mask)


def furniture(board_box: tuple[float, float, float, float], cell: float) -> list[tuple]:
    """Bowls and lids in pixels: (kind, color, cx, cy, diameter)."""
    x0, y0, x1, y1 = board_box
    d = BOWL_CELLS * cell
    gap = cell * 0.35
    return [
        # Black: bowl beside the right edge near the bottom, its lid below that corner
        ("bowl", "B", x1 + gap + d / 2, y1 - d * 0.55, d),
        ("lid", "B", x1 - d * 0.35, y1 + gap + d * 0.48, d * 0.96),
        # White: mirrored at the top-left
        ("bowl", "W", x0 - gap - d / 2, y0 + d * 0.55, d),
        ("lid", "W", x0 + d * 0.35, y0 - gap - d * 0.48, d * 0.96),
    ]
