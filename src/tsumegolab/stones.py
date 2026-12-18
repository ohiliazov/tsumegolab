"""Stone textures: clamshell whites and matte slate blacks, rendered from a small 3D model.

A go stone is a lens: seen from above, its top is a shallow spherical cap. A clamshell
white is cut out of a thick shell whose growth layers are (nearly) flat sheets, tilted
relative to the stone's face. The stripes you see are where those sheets cross the domed
surface, so they bow over the high centre, crowd together where the rim falls away on one
side and stretch or even hook back on the other side. We model exactly that instead of
painting 2D stripes, which is why the centre and the sides look different.

Each texture is rendered once at high resolution with numpy and downsampled per size.
"""

from __future__ import annotations

import math
import random
from functools import cache

import numpy as np
from PIL import Image, ImageFilter

MASTER = 512  # texture resolution before downsampling
WHITE_VARIANTS = 6
CAP_HEIGHT = 0.42  # dome height relative to stone radius (~4.6 mm on an 11 mm radius)
# One light for everything: stone shading, highlights, slate sheen and the cast shadow
# (render.py reads SHADOW_DIR). It sits up-left of the board, about 45° above it.
LIGHT = np.array([-0.45, -0.55, 0.70])
LIGHT = LIGHT / np.linalg.norm(LIGHT)
_SHADOW = -LIGHT[:2] / np.linalg.norm(LIGHT[:2])
SHADOW_DIR = (float(_SHADOW[0]), float(_SHADOW[1]))  # unit vector on the board, down-right


def _lens(size: int) -> dict[str, np.ndarray]:
    """Surface position and normal of the stone's top cap for every pixel."""
    c = (np.arange(size) + 0.5) / size * 2 - 1
    x, y = np.meshgrid(c, c)
    r2 = x**2 + y**2
    rc = (1 + CAP_HEIGHT**2) / (2 * CAP_HEIGHT)  # radius of the sphere the cap is cut from
    zc = np.sqrt(np.clip(rc**2 - r2, 0, None))
    z = zc - (rc - CAP_HEIGHT)  # 0 at the rim, CAP_HEIGHT in the middle
    nx, ny, nz = x / rc, y / rc, zc / rc
    return {"x": x, "y": y, "z": np.clip(z, 0, None), "nx": nx, "ny": ny, "nz": nz, "r2": r2}


def _alpha(r2: np.ndarray, size: int) -> np.ndarray:
    edge = 2.5 / size  # ~1px antialiased rim at master resolution
    return np.clip((1 - np.sqrt(r2)) / edge, 0, 1)


def _lambert(g: dict[str, np.ndarray]) -> np.ndarray:
    return np.clip(g["nx"] * LIGHT[0] + g["ny"] * LIGHT[1] + g["nz"] * LIGHT[2], 0, 1)


def _reflected(g: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Direction the camera (looking straight down) sees reflected at each pixel."""
    return 2 * g["nz"] * g["nx"], 2 * g["nz"] * g["ny"]


def _window(
    rx: np.ndarray, ry: np.ndarray, box: tuple[float, float, float, float], soft: float
) -> np.ndarray:
    """A rectangular window light, seen in the stone's mirror reflection."""
    x0, y0, x1, y1 = box
    fx = np.clip(np.minimum(rx - x0, x1 - rx) / soft, 0, 1)
    fy = np.clip(np.minimum(ry - y0, y1 - ry) / soft, 0, 1)
    return fx * fy


def _smooth_noise(rng: np.random.Generator, n: int, sigma: float) -> np.ndarray:
    """1D random noise blurred with a gaussian of ``sigma`` samples, scaled to 0..1."""
    noise = rng.standard_normal(n + int(8 * sigma))
    k = np.arange(-int(4 * sigma), int(4 * sigma) + 1)
    kernel = np.exp(-0.5 * (k / max(sigma, 1e-3)) ** 2)
    smooth = np.convolve(noise, kernel / kernel.sum(), mode="valid")[:n]
    return (smooth - smooth.min()) / (np.ptp(smooth) + 1e-9)


def _layer_profile(rng: np.random.Generator, samples: int = 8192) -> np.ndarray:
    """Density of the shell across its layers: broad soft bands plus fine growth lines."""
    broad = _smooth_noise(rng, samples, sigma=samples * 0.012)
    medium = _smooth_noise(rng, samples, sigma=samples * 0.003)
    # growth lines: many thin lines, denser inside the broad bands, like the real shell
    fine = np.zeros(samples)
    density = 0.35 + broad
    positions = rng.choice(samples, size=420, p=density / density.sum())
    fine[positions] += rng.uniform(0.35, 1.0, size=positions.size)
    k = np.arange(-30, 31)
    fine = np.convolve(fine, np.exp(-0.5 * (k / 7.0) ** 2), mode="same")
    fine /= np.percentile(fine, 99.5) + 1e-9
    bands = np.clip((broad - 0.4) / 0.6, 0, 1) ** 1.2
    return np.clip(0.55 * bands + 0.15 * medium * bands + 0.45 * np.clip(fine, 0, 1), 0, 1)


@cache
def _white_master(variant: int) -> Image.Image:
    seed = random.Random(1000 + variant)
    rng = np.random.default_rng(1000 + variant)
    g = _lens(MASTER)

    # orientation of the shell's growth layers relative to the stone face:
    # tilt from the face normal (90° = layers standing upright) and azimuth
    tilt = math.radians(seed.uniform(42, 72))
    azimuth = seed.uniform(0, 2 * math.pi)
    normal = np.array(
        [math.sin(tilt) * math.cos(azimuth), math.sin(tilt) * math.sin(azimuth), math.cos(tilt)]
    )
    # layers are gently curved (the shell is big but not flat): measure distance
    # to a far-away centre instead of a plane
    distance = seed.uniform(5, 14)
    centre = -normal * distance
    s = np.sqrt((g["x"] - centre[0]) ** 2 + (g["y"] - centre[1]) ** 2 + (g["z"] - centre[2]) ** 2)
    s -= distance
    # growth lines are not straight: the shell is ribbed, so each layer ripples along
    # its length. Displace the layer coordinate by a slow wave running along the layers.
    along = -g["x"] * math.sin(azimuth) + g["y"] * math.cos(azimuth)
    wave_k = seed.uniform(0.55, 1.0)  # ~1-2 gentle waves across the stone
    s += seed.uniform(0.012, 0.022) * np.sin(2 * math.pi * wave_k * along + seed.uniform(0, 6.3))
    span = seed.uniform(1.6, 2.4)  # how many stone radii the whole profile covers
    profile = _layer_profile(rng)
    grid = np.linspace(-span, span, profile.size)
    density = np.interp(s, grid, profile)

    base = np.array([249, 249, 246], dtype=float)
    stripe = np.array([206, 207, 205], dtype=float)  # cool grey lines, as in the photos
    col = base + (stripe - base) * (0.8 * density)[..., None]

    lambert = _lambert(g)
    col *= (0.82 + 0.18 * lambert)[..., None]
    col *= (0.90 + 0.10 * g["nz"] ** 4)[..., None]  # the steep rim catches less light
    # satin glow: shell is slightly translucent, light scatters and lifts the stripes
    glow = np.clip(g["nz"], 0, 1) ** 2
    col = col + (252 - col) * (0.18 * glow)[..., None]

    # glossy polish: the mirror image of the one window light, placed in reflection
    # space around LIGHT so it stretches and bends with the dome
    rx, ry = _reflected(g)
    lx, ly = LIGHT[0], LIGHT[1]
    spec = 0.72 * _window(rx, ry, (lx - 0.16, ly - 0.19, lx + 0.16, ly + 0.19), 0.07)
    spec += 0.05 * (1 - g["nz"]) ** 2  # faint fresnel sheen at the rim
    col = col * (1 - spec[..., None]) + 255 * spec[..., None]

    alpha = _alpha(g["r2"], MASTER)
    rgba = np.dstack([np.clip(col, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA").filter(ImageFilter.GaussianBlur(0.5))


def _grain(shape: tuple[int, int], cells: int, seed: int) -> np.ndarray:
    """Zero-mean noise whose features are ~1/``cells`` of the stone, so it survives
    downsampling to board size."""
    rng = np.random.default_rng(seed)
    small = Image.fromarray((rng.random((cells, cells)) * 255).astype(np.uint8), "L")
    big = np.asarray(small.resize(shape[::-1], Image.BICUBIC), dtype=float) / 255
    return big - big.mean()


@cache
def _black_master() -> Image.Image:
    """Matte, velvety slate: charcoal rather than black, soft light falloff, fine grain,
    no specular highlight at all."""
    g = _lens(MASTER)
    lambert = _lambert(g)
    rx, ry = _reflected(g)
    d2 = (rx - LIGHT[0]) ** 2 + (ry - LIGHT[1]) ** 2
    sheen = np.exp(-d2 / 0.6)  # very broad diffuse lift, not a highlight
    base = np.array([40, 41, 44], dtype=float)
    col = base * (0.55 + 0.55 * lambert)[..., None]
    col += (9 * sheen)[..., None]
    col *= (0.78 + 0.22 * g["nz"] ** 3)[..., None]
    grain = 7 * _grain(g["x"].shape, 140, 7) + 3 * _grain(g["x"].shape, 320, 8)
    col += grain[..., None]
    alpha = _alpha(g["r2"], MASTER)
    rgba = np.dstack([np.clip(col, 0, 255), alpha * 255]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


@cache
def stone_sprite(color: str, d: int, variant: int = 0) -> Image.Image:
    master = _black_master() if color == "B" else _white_master(variant % WHITE_VARIANTS)
    return master.resize((d, d), Image.LANCZOS)


def variant_for(point: tuple[int, int]) -> int:
    x, y = point
    return (x * 7 + y * 13 + x * y * 3) % WHITE_VARIANTS
