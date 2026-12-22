"""The glowing sphere in the middle of Silva's screen, drawn once as pictures.

Nothing is drawn while the screen runs: Silva only switches between ready-made pictures.
  - background: soft glow and a faint hex field (1 picture)
  - rings: 12 pictures, each turned a little (inner rings one way, outer rings the other)
  - core: 4 pictures, from calm to bright (follows your voice and hers)
The pictures are saved in ~/.silva/cache/screen_sphere so later starts skip the drawing too.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

STYLE = "5"
RING_FRAMES = 40  # small steps (0.75 degrees) so the turning looks smooth
CORE_LEVELS = 4
SYMMETRY = 30.0  # the ring pattern repeats every 30 degrees, so 12 small turns loop smoothly
CYAN = (56, 232, 255)
TEAL = (40, 170, 210)


def _cache_dir(radius: int) -> Path:
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "cache" / "screen_sphere" / f"v{STYLE}_{radius}"


def _canvas(size: int) -> Image.Image:
    return Image.new("RGBA", (size, size), (0, 0, 0, 0))


def _glow(img: Image.Image, blur: float, boost: float = 1.0) -> Image.Image:
    soft = img.filter(ImageFilter.GaussianBlur(blur))
    if boost != 1.0:
        r, g, b, a = soft.split()
        a = a.point(lambda v: min(255, int(v * boost)))
        soft = Image.merge("RGBA", (r, g, b, a))
    return Image.alpha_composite(soft, img)


def background(radius: int) -> Image.Image:
    size = int(radius * 3.4)
    c = size / 2
    img = _canvas(size)
    draw = ImageDraw.Draw(img)
    # faint hex field around the sphere
    step = radius * 0.16
    hex_r = step * 0.55
    rows = int(size / (step * 0.87)) + 2
    for row in range(rows):
        y = row * step * 0.87
        offset = (step / 2) if row % 2 else 0
        x = offset
        while x < size:
            d = math.hypot(x - c, y - c) / (size / 2)
            if 0.62 < d < 1.0:
                alpha = int(70 * (1 - abs(d - 0.8) / 0.2))
                if alpha > 4:
                    pts = [(x + hex_r * math.cos(math.radians(60 * k + 30)), y + hex_r * math.sin(math.radians(60 * k + 30))) for k in range(6)]
                    draw.polygon(pts, outline=(*TEAL, alpha))
            x += step
    # big soft halo
    halo = _canvas(size)
    hd = ImageDraw.Draw(halo)
    for i in range(14, 0, -1):
        rr = radius * (0.55 + i * 0.075)
        hd.ellipse([c - rr, c - rr, c + rr, c + rr], fill=(*TEAL, int(9 + (14 - i) * 1.2)))
    halo = halo.filter(ImageFilter.GaussianBlur(radius * 0.18))
    return Image.alpha_composite(halo, img)


def rings(radius: int, frame: int) -> Image.Image:
    size = int(radius * 2.5)
    c = size / 2
    img = _canvas(size)
    draw = ImageDraw.Draw(img)
    turn = (SYMMETRY / RING_FRAMES) * frame

    def arc(rr, start, extent, width, alpha, color=CYAN):
        draw.arc([c - rr, c - rr, c + rr, c + rr], start, start + extent, fill=(*color, alpha), width=max(1, int(width)))

    w = max(1.0, radius / 110)
    # outer dashed ring (turns backwards)
    for k in range(12):
        arc(radius * 1.12, -turn + k * 30 + 4, 18, w * 2.2, 210)
    # tick ring
    for k in range(120):
        a = math.radians(-turn + k * 3)
        r0, r1 = radius * 1.02, radius * (1.06 if k % 5 == 0 else 1.04)
        draw.line([(c + r0 * math.cos(a), c + r0 * math.sin(a)), (c + r1 * math.cos(a), c + r1 * math.sin(a))],
                  fill=(*CYAN, 150 if k % 5 == 0 else 80), width=max(1, int(w)))
    # thin full rings
    for rr, alpha in ((0.96, 120), (0.84, 90), (0.70, 70)):
        arc(radius * rr, 0, 360, w, alpha)
    # inner arcs: every moving piece repeats exactly at the end of the loop, so there's no jump
    for k in range(6):
        arc(radius * 0.9, -turn * 2 + k * 60 + 10, 34, w * 3, 230)
        arc(radius * 0.77, turn * 2 + k * 60 + 40, 18, w * 2, 170)
    # sparks along the rings
    for k in range(24):
        a = math.radians(turn * 1.5 + k * 15)
        rr = radius * (0.9 if k % 2 else 0.77)
        x, y = c + rr * math.cos(a), c + rr * math.sin(a)
        s = w * (2.4 if k % 3 == 0 else 1.4)
        draw.ellipse([x - s, y - s, x + s, y + s], fill=(200, 250, 255, 230))
    # sweeping spokes
    for k in range(4):
        a = math.radians(turn * 3 + k * 90 + 20)
        draw.line([(c + radius * 0.45 * math.cos(a), c + radius * 0.45 * math.sin(a)),
                   (c + radius * 0.66 * math.cos(a), c + radius * 0.66 * math.sin(a))], fill=(*CYAN, 120), width=max(1, int(w)))
    return _glow(img, radius * 0.025, 1.6)


def core(radius: int, level: int) -> Image.Image:
    size = int(radius * 1.6)
    c = size / 2
    img = _canvas(size)
    draw = ImageDraw.Draw(img)
    power = 0.8 + 0.12 * level
    for i in range(40, 0, -1):
        t = i / 40
        rr = radius * 0.62 * t * (0.92 + 0.04 * level)
        mix = 1 - t
        col = (int(56 + (255 - 56) * mix ** 1.5), int(200 + 55 * mix), 255, int(min(255, (24 + 260 * mix ** 1.3) * power)))
        draw.ellipse([c - rr, c - rr, c + rr, c + rr], fill=col)
    # fine dot texture on the core, like a lens
    step = max(3, int(radius / 26))
    for y in range(int(c - radius * 0.3), int(c + radius * 0.3), step):
        for x in range(int(c - radius * 0.3), int(c + radius * 0.3), step):
            if math.hypot(x - c, y - c) < radius * 0.27:
                draw.point((x, y), fill=(255, 255, 255, int(60 + 20 * level)))
    return _glow(img, radius * (0.06 + 0.02 * level), 1.3)


def build(radius: int, backdrop: str = "#050b14") -> dict:
    """Make (or reuse) every picture for this size. Returns their file paths and where they sit.

    The turning pictures are solid (background, rings and a calm core already put together), so
    showing the next one is a plain copy: no see-through blending, almost no work per step.
    """
    radius = max(60, int(round(radius / 10.0) * 10))
    folder = _cache_dir(radius)
    folder.mkdir(parents=True, exist_ok=True)
    out: dict = {"background": folder / "background.png",
                 "frames": [folder / f"frame_{i:02d}.png" for i in range(RING_FRAMES)],
                 "core": [folder / f"core_{i}.png" for i in range(CORE_LEVELS)], "radius": radius}
    back = None
    if not out["background"].is_file():
        back = background(radius)
        back.save(out["background"])
    for i, path in enumerate(out["core"]):
        if not path.is_file():
            core(radius, i).save(path)
    big = int(radius * 3.4)
    size = int(radius * 2.5)
    off = (big - size) // 2
    out["frame_offset"], out["core_offset"] = off, (big - int(radius * 1.6)) // 2
    if not all(p.is_file() for p in out["frames"]):
        back = back or Image.open(out["background"]).convert("RGBA")
        rgb = tuple(int(backdrop.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        base = Image.new("RGBA", (size, size), (*rgb, 255))
        base.alpha_composite(back.crop((off, off, off + size, off + size)))
        calm = Image.open(out["core"][0]).convert("RGBA")
        coff = (size - calm.size[0]) // 2
        for i, path in enumerate(out["frames"]):
            if path.is_file():
                continue
            frame = base.copy()
            frame.alpha_composite(rings(radius, i))
            frame.alpha_composite(calm, (coff, coff))
            frame.convert("RGB").save(path)
    return out
