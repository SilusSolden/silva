"""Living sky for the system-panel turn.

The cleaned nebula picture is the sky. Turning slides a full screen into the
next stretch of that same dust, recolored so another solar system can appear.
The sun stays in the upper sky and its glare turns with the view. Stars and
planet lights keep moving.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

TURN = 0.85
_SOURCE = Path(__file__).resolve().parent / "assets" / "system_hex_space.jpg"

# Soft grades so each new screen is still the same nebula, in another color.
_GRADES = (
    (1.00, 1.05, 1.05),
    (0.72, 0.92, 1.22),
    (0.95, 0.78, 1.25),
    (0.68, 1.12, 0.95),
    (1.18, 0.96, 0.78),
    (0.78, 1.05, 1.18),
)

_PLANET_COLORS = (
    (0.78, 0.96, 1.0),
    (1.0, 0.95, 0.86),
    (0.72, 0.80, 1.0),
    (0.90, 0.74, 1.0),
    (0.64, 0.94, 0.86),
)

_base: np.ndarray | None = None
_covers: dict[tuple[int, int], np.ndarray] = {}
_sectors: dict[tuple[int, int, int], np.ndarray] = {}


def render_frame(width: int, height: int, angle: float, clock: float, turn: float = TURN) -> Image.Image:
    """One movie frame. One turn slides exactly one screen to the next system."""
    width = max(64, int(width))
    height = max(64, int(height))
    turn = turn if turn else TURN
    scroll = (angle / turn) * width + clock * 18.0
    frame = _window(width, height, scroll)
    _drifting_dust(frame, scroll, clock, width, height)
    _paint_systems(frame, scroll, clock, angle, width, height)
    _paint_near_stars(frame, scroll, clock, width, height)
    return Image.fromarray(frame, "RGB")


def _nebula() -> np.ndarray:
    global _base
    if _base is None:
        if _SOURCE.exists():
            _base = np.asarray(Image.open(_SOURCE).convert("RGB"))
        else:
            _base = np.zeros((360, 640, 3), dtype=np.uint8)
            _base[:, :] = (8, 28, 42)
    return _base


def _cover(width: int, height: int) -> np.ndarray:
    source = _nebula()
    scale = max(width / source.shape[1], height / source.shape[0])
    resized = Image.fromarray(source).resize(
        (max(width, int(source.shape[1] * scale)), max(height, int(source.shape[0] * scale))),
        Image.Resampling.BILINEAR,
    )
    picture = np.asarray(resized)
    y0 = max(0, (picture.shape[0] - height) // 2)
    x0 = max(0, (picture.shape[1] - width) // 2)
    return picture[y0 : y0 + height, x0 : x0 + width]


def _sector(index: int, width: int, height: int) -> np.ndarray:
    key = (index, width, height)
    cached = _sectors.get(key)
    if cached is not None:
        return cached
    cover_key = (width, height)
    base = _covers.get(cover_key)
    if base is None:
        base = _cover(width, height)
        _covers[cover_key] = base
    picture = base
    if index != 0:
        picture = _reshape(base, index)
    mixed = picture.astype(np.float32)
    mixed *= np.array(_GRADES[index % len(_GRADES)], dtype=np.float32)
    depth = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    column = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :, None]
    wash = np.array(_GRADES[(index + 2) % len(_GRADES)], dtype=np.float32) * 36.0
    center = 0.2 + (abs(index) % 4) * 0.18
    fall = np.exp(-((column - np.float32(center)) ** 2) / 0.06 - ((depth - 0.32) ** 2) / 0.045)
    mixed += fall * wash
    made = np.clip(mixed, 0, 255).astype(np.uint8)
    if len(_sectors) > 18:
        _sectors.clear()
    _sectors[key] = made
    return made


def _reshape(image: np.ndarray, index: int) -> np.ndarray:
    """Bend the dust into a new view without wrapping a hard edge."""
    height, width, _ = image.shape
    yy, xx = np.mgrid[0:height, 0:width]
    phase = index * 1.9
    dx = np.sin(yy / 46.0 + phase) * 22.0 + np.sin(xx / 120.0 + phase * 0.5) * 10.0
    dy = np.cos(xx / 58.0 + phase) * 14.0
    sx = np.clip(xx + dx.astype(np.int32), 0, width - 1)
    sy = np.clip(yy + dy.astype(np.int32), 0, height - 1)
    return image[sy, sx]


def _window(width: int, height: int, scroll: float) -> np.ndarray:
    """Fade into the next screen so the join never shows a hard edge."""
    index = math.floor(scroll / width)
    local = scroll - index * width
    current = _sector(index, width, height).astype(np.float32)
    amount = local / width
    if amount < 0.004:
        return current.astype(np.uint8)
    nxt = _sector(index + 1, width, height).astype(np.float32)
    return np.clip(current * (1.0 - amount) + nxt * amount, 0, 255).astype(np.uint8)


def _drifting_dust(image: np.ndarray, scroll: float, clock: float, width: int, height: int) -> None:
    """Colored dust that keeps moving over the nebula."""
    clouds = (
        (0.15, 0.72, 0.78),
        (0.45, 0.35, 0.85),
        (0.25, 0.78, 0.55),
        (0.85, 0.62, 0.35),
        (0.35, 0.55, 0.95),
    )
    span = width + 240
    for index, color in enumerate(clouds):
        travel = (index * span * 0.37 + clock * (28 + index * 9) - scroll * 0.55) % span
        x = travel - 120
        y = height * (0.18 + (index % 3) * 0.14) + math.sin(clock * 0.4 + index) * 16
        _add_glow(image, x, y, height * 0.30, color, 0.20)


def _paint_systems(image: np.ndarray, scroll: float, clock: float, angle: float, width: int, height: int) -> None:
    first = math.floor(scroll / width) - 1
    for index in range(first, first + 4):
        rng = np.random.default_rng(9_000 + index * 29)
        sun_x = (index + 0.50) * width - scroll
        sun_y = height * (0.16 + (index % 3) * 0.012)
        if sun_x < -width * 0.6 or sun_x > width * 1.6:
            continue
        _add_glow(image, sun_x, sun_y, height * 0.34, (0.45, 0.82, 0.90), 0.42)
        _add_glow(image, sun_x, sun_y, height * 0.12, (0.92, 0.98, 1.0), 0.75)
        _add_streak(image, sun_x, sun_y, angle, height * 0.46, max(7.0, height * 0.016))
        _add_glow(image, sun_x, sun_y, max(8.0, height * 0.022), (1.0, 1.0, 1.0), 1.0)
        for body in range(5):
            orbit = height * (0.09 + body * 0.04)
            speed = 0.16 + float(rng.random()) * 0.3
            spin = float(rng.random()) * math.tau + clock * speed + angle * 0.4
            body_x = (index + 0.50) * width + math.cos(spin) * orbit * 2.0 - scroll
            body_y = sun_y + height * 0.20 + math.sin(spin) * orbit * 0.5
            _add_glow(image, body_x, body_y, 9.0 + body * 1.4, _PLANET_COLORS[body], 1.0)


def _paint_near_stars(image: np.ndarray, scroll: float, clock: float, width: int, height: int) -> None:
    first = math.floor(scroll / width) - 1
    for index in range(first, first + 3):
        rng = np.random.default_rng(15_000 + index * 11)
        count = 80
        world_x = (index + rng.random(count)) * width
        world_y = rng.random(count) * height
        screen_x = world_x - scroll * 1.4 - clock * 42.0
        screen_y = np.mod(world_y + clock * 10.0, height)
        bright = 0.45 + 0.55 * (0.5 + 0.5 * np.sin(clock * 2.2 + world_x * 0.02))
        xi = np.rint(screen_x).astype(np.int32)
        yi = np.rint(screen_y).astype(np.int32)
        keep = (xi >= 1) & (xi < width - 1) & (yi >= 1) & (yi < height - 1)
        xi = xi[keep]
        yi = yi[keep]
        value = np.clip(bright[keep] * 230, 0, 230).astype(np.uint8)
        image[yi, xi, 0] = np.maximum(image[yi, xi, 0], value)
        image[yi, xi, 1] = np.maximum(image[yi, xi, 1], value)
        image[yi, xi, 2] = np.maximum(image[yi, xi, 2], np.minimum(255, value + 15))


def _add_glow(
    image: np.ndarray,
    cx: float,
    cy: float,
    radius: float,
    color: tuple[float, float, float],
    strength: float,
) -> None:
    if radius <= 1:
        return
    height, width, _ = image.shape
    reach = int(radius)
    x0 = max(0, int(cx) - reach)
    x1 = min(width, int(cx) + reach + 1)
    y0 = max(0, int(cy) - reach)
    y1 = min(height, int(cy) + reach + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    fall = np.clip(1.0 - dist / radius, 0.0, 1.0) ** 2
    gain = (fall * strength).astype(np.float32)[..., None]
    patch = image[y0:y1, x0:x1].astype(np.float32)
    ink = np.array(color, dtype=np.float32) * 255.0
    image[y0:y1, x0:x1] = np.clip(patch + (ink - patch) * gain, 0, 255).astype(np.uint8)


def _add_streak(image: np.ndarray, cx: float, cy: float, angle: float, length: float, thick: float) -> None:
    height, width, _ = image.shape
    dx, dy = math.cos(angle), math.sin(angle)
    reach = int(length + thick * 4)
    x0 = max(0, int(cx) - reach)
    x1 = min(width, int(cx) + reach + 1)
    y0 = max(0, int(cy) - reach)
    y1 = min(height, int(cy) + reach + 1)
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    along = (xx - cx) * dx + (yy - cy) * dy
    side = (xx - cx) * -dy + (yy - cy) * dx
    body = np.exp(-(side.astype(np.float32) ** 2) / (2 * thick * thick))
    body *= np.exp(-np.clip(np.abs(along), 0, None) / length)
    body *= np.clip(1.0 - np.clip(-along, 0, None) / (length * 0.35), 0.0, 1.0)
    gain = (body * 0.48).astype(np.float32)[..., None]
    patch = image[y0:y1, x0:x1].astype(np.float32)
    ink = np.array([214, 246, 255], dtype=np.float32)
    image[y0:y1, x0:x1] = np.clip(patch + (ink - patch) * gain, 0, 255).astype(np.uint8)
