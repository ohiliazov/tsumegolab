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
TAKE_EVERY = 3  # a stone visibly leaves the bowl every few moves of its colour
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
def tilted_stone(color: str, d: int, variant: int, axis: int, squash: float) -> Image.Image:
    """A stone lying at a slant, seen from above: foreshortened to an oval across ``axis``
    (degrees). The highlight keeps facing the light; stones tipped towards the light come
    out a little brighter than those tipped away from it."""
    sprite = stone_sprite(color, d, variant)
    if squash >= 0.99:
        return sprite
    turned = sprite.rotate(-axis, Image.BICUBIC)
    flat = turned.resize((d, max(2, round(d * squash))), Image.LANCZOS)
    canvas = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    canvas.alpha_composite(flat, (0, (d - flat.height) // 2))
    out = canvas.rotate(axis, Image.BICUBIC)
    # the face tips by acos(squash) across the axis; compare its normal with the light
    tip = math.acos(squash)
    a = math.radians(axis + 90)
    n = (math.sin(tip) * math.cos(a), -math.sin(tip) * math.sin(a), math.cos(tip))
    lam = (n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]) / LIGHT[2]
    tone = 1 + 0.25 * (min(1.2, max(0.6, lam)) - 1)  # glazed stones stay evenly lit
    rgb = out.convert("RGB").point(lambda v: min(255, round(v * tone)))
    rgb.putalpha(out.getchannel("A"))
    return rgb


MOUTH = 0.77  # the bowl's opening, as a fraction of its radius


@cache
def _heap(d: int, color: str, stone_d: int, seed: int) -> tuple[tuple, ...]:
    """Stones in a bowl, bottom to top: (variant, size, axis, squash, tone, x, y).

    The lower layers are laid on jittered hexagonal grids that reach under the lip, so the
    heap covers the bowl edge to edge; the top layer is scattered loosely over them."""
    rng = random.Random(seed)
    inner = MOUTH * d / 2
    c = d / 2
    out = []

    def stone(x: float, y: float, scale: float, tone: float) -> None:
        size = round(stone_d * scale * rng.uniform(0.94, 1.0))
        # stones in a bowl lie every which way: few are flat, some stand on edge
        squash = round(max(0.4, math.cos(rng.uniform(0.15, 1.25))), 1)
        axis = rng.randrange(0, 180, 15)
        out.append((rng.randrange(6), size, axis, squash, tone, x, y))

    for scale, tone, step in ((0.9, 0.9, 0.55), (0.95, 0.95, 0.62)):
        pitch = stone_d * step
        cells = []
        rows = int(inner / (pitch * 0.866)) + 2
        for j in range(-rows, rows + 1):
            for i in range(-rows - 1, rows + 2):
                x = (i + 0.5 * (j % 2)) * pitch + rng.uniform(-0.3, 0.3) * pitch
                y = j * pitch * 0.866 + rng.uniform(-0.3, 0.3) * pitch
                if math.hypot(x, y) < inner + stone_d * 0.3:
                    cells.append((c + x, c + y))
        rng.shuffle(cells)
        for x, y in cells:
            stone(x, y, scale, tone)
    count = int((inner / (stone_d / 2)) ** 2 * 0.9) + 4
    for _ in range(count):
        a = rng.random() * 2 * math.pi
        rad = math.sqrt(rng.random()) * (inner - stone_d * 0.1)
        stone(c + rad * math.cos(a), c + rad * math.sin(a), 1.0, 1.0)
    return tuple(out)


@cache
def _bowl_masks(d: int) -> tuple[np.ndarray, Image.Image]:
    s = np.linspace(-1, 1, d, dtype=np.float32)
    ny, nx = np.meshgrid(s, s, indexing="ij")
    r = np.hypot(nx, ny) + 1e-6
    ux, uy = nx / r, ny / r
    clip = np.asarray(_soft_disc(d, MOUTH * d / 2, 1))
    # the lip shades the stones on the side the light comes from
    l2 = -np.array(SHADOW_DIR)
    toward = np.clip(ux * l2[0] + uy * l2[1], 0, 1)
    # only a thin shadow under the lip on the side the light comes from
    dark = np.clip((r - 0.62) / 0.15, 0, 1) * toward * 0.35
    dark = np.where(r < MOUTH, dark, 0)
    shade = Image.fromarray((dark.clip(0, 1) * 255).astype(np.uint8), "L").filter(
        ImageFilter.GaussianBlur(d * 0.02)
    )
    return clip, shade


def heap_size(d: int, color: str, stone_d: int, seed: int) -> int:
    return len(_heap(d, color, stone_d, seed))


@cache
def bowl_sprite(d: int, color: str, stone_d: int, seed: int, taken: int = 0) -> Image.Image:
    """An open bowl seen from above, full of ``color`` stones, after ``taken`` stones have
    been lifted off the top of the heap."""
    img = _bowl_body(d, seed).copy()
    heap = _heap(d, color, stone_d, seed)
    top = sum(1 for stone in heap if stone[4] == 1.0)
    keep = len(heap) - min(taken, top - 4)
    pile = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    # the heap goes deeper than we can see: any chink between stones is a dark gap
    deep = (120, 120, 116, 255) if color == "W" else (18, 18, 20, 255)
    pile.paste(deep, (0, 0), _soft_disc(d, MOUTH * d / 2 - 2, 3))
    for variant, size, axis, squash, tone, px, py in heap[:keep]:
        sprite = tilted_stone(color, size, variant, axis, squash)
        if tone < 1:
            dim = sprite.convert("RGB").point(lambda v, t=tone: round(v * t))
            dim.putalpha(sprite.getchannel("A"))
            sprite = dim
        pile.alpha_composite(sprite, (round(px - size / 2), round(py - size / 2)))
    clip, shade = _bowl_masks(d)
    pile.putalpha(Image.fromarray(np.minimum(np.asarray(pile.getchannel("A")), clip)))
    shaded = Image.composite(Image.new("RGBA", (d, d), (12, 8, 6, 255)), pile, shade)
    shaded.putalpha(pile.getchannel("A"))
    img.alpha_composite(shaded)
    return img


@cache
def _bowl_body(d: int, seed: int) -> Image.Image:
    """The wooden bowl itself, empty."""
    s = np.linspace(-1, 1, d, dtype=np.float32)
    ny, nx = np.meshgrid(s, s, indexing="ij")
    r = np.hypot(nx, ny) + 1e-6
    ux, uy = nx / r, ny / r
    ang = np.arctan2(ny, nx)
    LIP = 0.84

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
    return Image.fromarray(np.dstack([rgb.clip(0, 255), alpha * 255]).astype(np.uint8), "RGBA")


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


SHADOW_INK: RGB = (14, 18, 16)


def cast_shadow(
    img: Image.Image,
    box: tuple[float, float, float, float],
    shape: str,
    lift: float,
    blur: float,
    strength: float,
) -> None:
    """Darkens the floor under an object in ``box``, offset away from the light by ``lift``."""
    img.paste(SHADOW_INK, (0, 0), shadow_mask(img.size, box, shape, lift, blur, strength))


def shadow_mask(
    size: tuple[int, int],
    box: tuple[float, float, float, float],
    shape: str,
    lift: float,
    blur: float,
    strength: float,
) -> Image.Image:
    W, H = size
    mask = Image.new("L", (W, H), 0)
    dx, dy = SHADOW_DIR[0] * lift, SHADOW_DIR[1] * lift
    x0, y0, x1, y1 = box
    shifted = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
    draw = ImageDraw.Draw(mask)
    if shape == "ellipse":
        draw.ellipse(shifted, fill=round(255 * strength))
    else:
        draw.rectangle(shifted, fill=round(255 * strength))
    return mask.filter(ImageFilter.GaussianBlur(blur))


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
