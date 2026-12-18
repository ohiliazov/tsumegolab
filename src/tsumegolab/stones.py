"""Stone textures: clamshell whites with striations and glossy reflections, matte slate blacks.

Each texture is rendered once at high resolution with numpy and downsampled per size.
"""

from __future__ import annotations

import random
from functools import cache

import numpy as np
from PIL import Image, ImageFilter

MASTER = 512  # texture resolution before downsampling
WHITE_VARIANTS = 4
LIGHT = np.array([-0.45, -0.55, 0.70])
LIGHT = LIGHT / np.linalg.norm(LIGHT)


def _sphere(size: int) -> tuple[np.ndarray, ...]:
    c = (np.arange(size) + 0.5) / size * 2 - 1
    xx, yy = np.meshgrid(c, c)
    r2 = xx**2 + yy**2
    inside = r2 <= 1.0
    zz = np.sqrt(np.clip(1 - r2, 0, 1))
    return xx, yy, zz, r2, inside


def _alpha(r2: np.ndarray, size: int) -> np.ndarray:
    edge = 2.5 / size  # ~1px antialiased rim at master resolution
    return np.clip((1 - np.sqrt(r2)) / edge, 0, 1)


def _window(
    xx: np.ndarray,
    yy: np.ndarray,
    theta: tuple[float, float],
    radius: tuple[float, float],
    soft: float,
) -> np.ndarray:
    """A window reflection on a glossy sphere: a soft patch bounded by angle and radius,
    so its edges curve with the stone like in a photo."""
    t = np.arctan2(yy, xx)
    r = np.sqrt(xx**2 + yy**2)
    t0, t1 = theta
    ft = np.clip(np.minimum(t - t0, t1 - t) / soft, 0, 1)
    fr = np.clip(np.minimum(r - radius[0], radius[1] - r) / soft, 0, 1)
    return ft * fr


@cache
def _white_master(variant: int) -> Image.Image:
    rng = random.Random(1000 + variant)
    xx, yy, zz, r2, inside = _sphere(MASTER)
    lambert = np.clip(xx * LIGHT[0] + yy * LIGHT[1] + zz * LIGHT[2], 0, 1)

    # striations: gently curved parallel bands at a random angle
    angle = rng.uniform(-0.5, 0.5) + (np.pi / 2 if variant % 2 else 0)
    u = xx * np.cos(angle) + yy * np.sin(angle)
    v = -xx * np.sin(angle) + yy * np.cos(angle)
    w = u + rng.uniform(0.15, 0.45) * v**2
    bands = np.zeros_like(w)
    for _ in range(3):  # broad soft bands
        freq = rng.uniform(3, 8)
        bands += rng.uniform(0.6, 1.0) * np.sin(freq * np.pi * w + rng.uniform(0, 2 * np.pi))
    for _ in range(3):  # fine growth lines riding on them
        freq = rng.uniform(25, 45)
        bands += rng.uniform(0.15, 0.3) * np.sin(freq * np.pi * w + rng.uniform(0, 2 * np.pi))
    bands = (bands - bands.min()) / (np.ptp(bands) + 1e-9)
    bands = np.clip((bands - 0.35) / 0.65, 0, 1)

    base = np.array([248, 247, 243], dtype=float)
    stripe = np.array([222, 222, 218], dtype=float)
    col = base * (1 - 0.6 * bands[..., None]) + stripe * (0.6 * bands[..., None])
    shade = 0.78 + 0.22 * lambert
    col *= shade[..., None]
    col *= (1 - 0.10 * r2**3)[..., None]  # darker towards the rim

    # glossy reflections: a big window up-left and a small one on the right
    spec = 0.8 * _window(xx, yy, (-2.75, -2.05), (0.48, 0.86), 0.05)
    spec += 0.6 * _window(xx, yy, (-0.15, 0.42), (0.74, 0.92), 0.04)
    spec *= inside
    col = col * (1 - spec[..., None]) + 255 * spec[..., None]

    alpha = _alpha(r2, MASTER)
    rgba = np.dstack([np.clip(col, 0, 255), alpha * 255]).astype(np.uint8)
    img = Image.fromarray(rgba, "RGBA")
    return img.filter(ImageFilter.GaussianBlur(0.6))


@cache
def _black_master() -> Image.Image:
    xx, yy, zz, r2, _ = _sphere(MASTER)
    nx, ny, nz = xx, yy, zz
    lambert = np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
    # reflection vector for a viewer looking straight down
    rz = 2 * lambert * nz - LIGHT[2]
    sheen = np.clip(rz, 0, 1) ** 3  # broad, soft: slate is matte
    glint = np.clip(rz, 0, 1) ** 40
    base = np.array([26, 26, 29], dtype=float)
    col = base * (0.75 + 0.35 * lambert)[..., None]
    col += (42 * sheen + 14 * glint)[..., None]
    col *= (1 - 0.25 * r2**4)[..., None]
    alpha = _alpha(r2, MASTER)
    rgba = np.dstack([np.clip(col, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


@cache
def stone_sprite(color: str, d: int, variant: int = 0) -> Image.Image:
    master = _black_master() if color == "B" else _white_master(variant % WHITE_VARIANTS)
    return master.resize((d, d), Image.LANCZOS)


def variant_for(point: tuple[int, int]) -> int:
    x, y = point
    return (x * 7 + y * 13 + x * y) % WHITE_VARIANTS
