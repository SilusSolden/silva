"""Furniture shapes and a sized room layout for the planner."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from silva.planner.geometry import room_points
from silva.planner.store import add_object

SQFT_TO_M2 = 0.09290304
_SQFT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:sq\.?\s*ft|sqft|square\s+feet|square\s+foot)")

SIT_IDS = {
    "bed",
    "king_bed",
    "chair",
    "armchair",
    "sofa",
    "sectional",
    "office_chair",
    "bench",
    "ottoman",
    "toilet",
}
OPEN_IDS = {
    "door",
    "glass_door",
    "sliding_door",
    "barn_door",
    "front_door",
    "dresser",
    "nightstand",
    "cabinet",
    "upper_cabinet",
    "kitchen_cabinet",
    "wardrobe",
    "window",
    "vanity",
    "drawers",
    "shower",
}
LIGHT_IDS = {"lamp", "light", "ceiling_fan", "floor_lamp", "table_lamp", "pendant_light"}
CABLE_IDS = {"cable_extension", "cable_splitter", "copper_wire"}
PORT_IDS = CABLE_IDS | {
    "pecron_f3000",
    "pecron_f5000",
    "outlet",
    "panel",
    "solar_panel",
    "solar_array",
    "switch",
}
POWER_IDS = {"pecron_f3000", "pecron_f5000"}


def use_object(obj: dict[str, Any], item: dict[str, Any]) -> str:
    """Toggle sit, open, or light on the object you are looking at."""
    kind = _kind(str(item.get("id") or ""))
    state = obj.setdefault("state", {})
    if kind == "sit":
        state["occupied"] = not bool(state.get("occupied"))
        return "sat" if state["occupied"] else "stood"
    if kind == "open":
        state["open"] = 0.0 if float(state.get("open") or 0) > 0.2 else 1.0
        return "opened" if state["open"] else "closed"
    if kind == "light":
        state["on"] = not bool(state.get("on", True))
        return "on" if state["on"] else "off"
    if kind == "power":
        state["on"] = not bool(state.get("on", True))
        return "on" if state["on"] else "off"
    return "looked"


def plug_into(cable: dict[str, Any], target: dict[str, Any]) -> str:
    """Remember that this cable is plugged into that object."""
    target_id = str(target.get("id") or "")
    source_id = str(cable.get("id") or "")
    state = cable.setdefault("state", {})
    plugs = [str(item) for item in (state.get("plugs") or [])]
    if target_id and target_id not in plugs:
        plugs.append(target_id)
    state["plugs"] = plugs
    other = target.setdefault("state", {})
    fed = [str(item) for item in (other.get("fed_by") or [])]
    if source_id and source_id not in fed:
        fed.append(source_id)
    other["fed_by"] = fed
    return "plugged"


def object_bounds(obj: dict[str, Any], item: dict[str, Any]) -> tuple[float, float, float, float, float, float]:
    """Axis-aligned box around one placed object, including anything held up in the hands."""
    x = float(obj.get("x") or 0.0)
    z = float(obj.get("z") or 0.0)
    lift = float(obj.get("lift") or 0.0)
    half = max(float(item.get("w") or 0.4), float(item.get("d") or 0.4)) * 0.5
    height = max(float(item.get("h") or 0.4), 0.2)
    return (x - half, lift, z - half, x + half, lift + height, z + half)


def click_action(
    catalog_id: str,
    *,
    shift: bool = False,
    carrying: bool = False,
    held_id: str = "",
) -> str:
    """What a walk-mode click should do. Furniture you can use is not picked up."""
    if carrying and held_id in CABLE_IDS and str(catalog_id or "") in PORT_IDS:
        return "plug"
    if carrying:
        return "place"
    if shift:
        return "carry"
    if str(catalog_id or "") in SIT_IDS | OPEN_IDS | LIGHT_IDS | POWER_IDS:
        return "use"
    return "carry"


def _hex_color(red: int, green: int, blue: int) -> str:
    return "#{:02X}{:02X}{:02X}".format(max(0, min(255, red)), max(0, min(255, green)), max(0, min(255, blue)))


def _darken(color: tuple[int, int, int], factor: float) -> str:
    return _hex_color(int(color[0] * factor), int(color[1] * factor), int(color[2] * factor))


_palette_cache: dict[tuple[str, int], dict[str, str]] = {}


def reference_palette(item: dict[str, Any]) -> dict[str, str]:
    """Read a saved picture for seat, back, and leg colors. The shape stays the real object."""
    fallback = str(item.get("color") or "#8D6E63")
    blank = {"body": fallback, "seat": fallback, "back": fallback, "leg": "#3E2723"}
    path = Path(str(item.get("image") or ""))
    if not path.is_file():
        return blank
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return blank
    cached = _palette_cache.get((str(path), stamp))
    if cached is not None:
        return cached
    try:
        from PIL import Image

        image = Image.open(path).convert("RGB")
    except OSError:
        return blank
    image.thumbnail((32, 24), Image.Resampling.BOX)
    width, height = image.size
    pixels = image.load()
    opaque: list[tuple[int, int, tuple[int, int, int]]] = []
    for y in range(height):
        for x in range(width):
            color = pixels[x, y]
            if min(color) > 228 and max(color) - min(color) < 26:
                continue
            opaque.append((x, y, color))
    if len(opaque) < 8:
        return blank

    def average(rows: list[tuple[int, int, tuple[int, int, int]]]) -> tuple[int, int, int]:
        chosen = rows or opaque
        count = len(chosen)
        return (
            sum(color[0] for _, _, color in chosen) // count,
            sum(color[1] for _, _, color in chosen) // count,
            sum(color[2] for _, _, color in chosen) // count,
        )

    body = average(opaque)
    seat = average([row for row in opaque if height * 0.42 <= row[1] <= height * 0.82])
    back = average([row for row in opaque if row[1] < height * 0.42])
    darkest = min(opaque, key=lambda row: row[2][0] + row[2][1] + row[2][2])[2]
    palette = {
        "body": _hex_color(*body),
        "seat": _hex_color(*seat),
        "back": _hex_color(*back),
        "leg": _darken(darkest, 0.72),
    }
    if len(_palette_cache) > 80:
        _palette_cache.clear()
    _palette_cache[(str(path), stamp)] = palette
    return palette


def _sofa_mesh(w: float, d: float, h: float, palette: dict[str, str], *, sectional: bool = False) -> list[dict[str, float | str]]:
    """Seat, back cushions, arms, and legs. Not a stack of picture slices."""
    seat = palette["seat"]
    back = palette["back"]
    arm = palette["body"]
    leg = palette["leg"]
    parts = [
        _part(-w * 0.38, 0, d * 0.28, 0.08, 0.08, 0.1, leg),
        _part(w * 0.38, 0, d * 0.28, 0.08, 0.08, 0.1, leg),
        _part(-w * 0.38, 0, -d * 0.28, 0.08, 0.08, 0.1, leg),
        _part(w * 0.38, 0, -d * 0.28, 0.08, 0.08, 0.1, leg),
        _part(0, 0.1, 0.04, w * 0.84, d * 0.7, 0.1, arm),
        _part(0, 0.22, 0.08, w * 0.7, d * 0.52, 0.14, seat),
        _part(-w * 0.18, 0.36, 0.1, w * 0.3, d * 0.46, 0.1, seat),
        _part(w * 0.18, 0.36, 0.1, w * 0.3, d * 0.46, 0.1, seat),
        _part(0, 0.22, -d * 0.38, w * 0.92, 0.12, h * 0.7, back),
        _part(-w * 0.24, 0.4, -d * 0.28, w * 0.26, 0.1, h * 0.42, back),
        _part(0, 0.4, -d * 0.28, w * 0.26, 0.1, h * 0.42, back),
        _part(w * 0.24, 0.4, -d * 0.28, w * 0.26, 0.1, h * 0.42, back),
        _part(-w * 0.46, 0.1, 0.02, 0.14, d * 0.82, h * 0.62, arm),
        _part(w * 0.46, 0.1, 0.02, 0.14, d * 0.82, h * 0.62, arm),
    ]
    if sectional:
        parts.extend(
            [
                _part(w * 0.55, 0.1, d * 0.62, w * 0.48, d * 0.55, 0.1, arm),
                _part(w * 0.55, 0.22, d * 0.66, w * 0.4, d * 0.46, 0.14, seat),
                _part(w * 0.78, 0.1, d * 0.4, 0.12, d * 0.9, h * 0.55, arm),
            ]
        )
    return parts


def _bed_mesh(w: float, d: float, h: float, palette: dict[str, str], *, king: bool = False) -> list[dict[str, float | str]]:
    frame = palette["leg"]
    mattress = palette["seat"]
    pillow = palette["back"]
    head = palette["body"]
    parts = [
        _part(-w * 0.42, 0, d * 0.4, 0.08, 0.08, 0.12, frame),
        _part(w * 0.42, 0, d * 0.4, 0.08, 0.08, 0.12, frame),
        _part(-w * 0.42, 0, -d * 0.4, 0.08, 0.08, 0.12, frame),
        _part(w * 0.42, 0, -d * 0.4, 0.08, 0.08, 0.12, frame),
        _part(0, 0.12, 0.02, w, d * 0.96, 0.1, frame),
        _part(0, 0.24, 0.06, w * 0.92, d * 0.72, 0.2, mattress),
        _part(0, 0.16, -d * 0.46, w * 1.02, 0.08, max(0.7, h), head),
        _part(-w * 0.22, 0.44, -d * 0.28, w * 0.34, 0.22, 0.1, pillow),
        _part(w * 0.22, 0.44, -d * 0.28, w * 0.34, 0.22, 0.1, pillow),
    ]
    if king:
        parts.append(_part(0, 0.44, -d * 0.28, w * 0.22, 0.2, 0.1, pillow))
    return parts


def _seat_mesh(w: float, d: float, h: float, palette: dict[str, str], catalog_id: str) -> list[dict[str, float | str]]:
    seat = palette["seat"]
    back = palette["back"]
    leg = palette["leg"]
    arm = palette["body"]
    if catalog_id == "office_chair":
        return [
            _part(0, 0.02, 0.05, w * 0.7, d * 0.7, 0.06, leg),
            _part(0, 0.08, 0, 0.08, 0.08, 0.28, leg),
            _part(0, 0.36, 0.02, w * 0.84, d * 0.8, 0.08, seat),
            _part(0, 0.44, -d * 0.32, w * 0.8, 0.08, h * 0.48, back),
        ]
    parts = [
        _part(-w * 0.32, 0, d * 0.28, 0.06, 0.06, 0.28, leg),
        _part(w * 0.32, 0, d * 0.28, 0.06, 0.06, 0.28, leg),
        _part(-w * 0.32, 0, -d * 0.28, 0.06, 0.06, 0.28, leg),
        _part(w * 0.32, 0, -d * 0.28, 0.06, 0.06, 0.28, leg),
        _part(0, 0.28, 0.04, w * 0.86, d * 0.78, 0.08, seat),
        _part(0, 0.36, -d * 0.36, w * 0.82, 0.08, h * 0.55, back),
    ]
    if catalog_id == "armchair":
        parts.extend(
            [
                _part(-w * 0.42, 0.28, 0.02, 0.1, d * 0.8, 0.22, arm),
                _part(w * 0.42, 0.28, 0.02, 0.1, d * 0.8, 0.22, arm),
            ]
        )
    return parts


def _sees_through(catalog_id: str, name: str) -> bool:
    key = str(catalog_id or "").lower()
    label = str(name or "").lower()
    return key in {"window", "door", "shower", "car", "truck", "van", "vehicle"} or label in {
        "car",
        "truck",
        "van",
        "vehicle",
    }


def clear_walk_spot(
    x: float,
    z: float,
    objects: list[dict[str, Any]],
    lookup,
) -> tuple[float, float]:
    """Move a walker off the footprint of an object that was just put down."""
    px, pz = float(x), float(z)
    for _ in range(8):
        blocker = None
        for obj in objects:
            item = lookup(str(obj.get("catalog_id") or ""))
            if not item:
                continue
            yaw = float(obj.get("yaw") or 0.0)
            cosine, sine = math.cos(-yaw), math.sin(-yaw)
            dx = px - float(obj.get("x") or 0.0)
            dz = pz - float(obj.get("z") or 0.0)
            local_x = dx * cosine - dz * sine
            local_z = dx * sine + dz * cosine
            half_w = float(item.get("w") or 1) / 2.0 + 0.15
            half_d = float(item.get("d") or 1) / 2.0 + 0.15
            if abs(local_x) <= half_w and abs(local_z) <= half_d:
                blocker = (float(obj.get("x") or 0.0), float(obj.get("z") or 0.0), half_w, half_d, local_x, local_z)
                break
        if blocker is None:
            return px, pz
        ox, oz, half_w, half_d, local_x, local_z = blocker
        if abs(local_x) / max(half_w, 0.1) >= abs(local_z) / max(half_d, 0.1):
            px = ox + math.copysign(half_w + 0.35, local_x or 1.0)
        else:
            pz = oz + math.copysign(half_d + 0.35, local_z or -1.0)
    return px, pz


_grid_cache: dict[tuple[str, int, int, int], list[list[str]]] = {}


def _color_grid(path: str, cols: int = 6, rows: int = 4) -> list[list[str]]:
    """Sample a saved picture so sheets, pillows, and other details can sit on the object."""
    if not path or not Path(path).is_file():
        return []
    try:
        stamp = Path(path).stat().st_mtime_ns
    except OSError:
        return []
    key = (str(path), stamp, cols, rows)
    cached = _grid_cache.get(key)
    if cached is not None:
        return cached
    try:
        from PIL import Image

        image = Image.open(path).convert("RGB")
    except OSError:
        return []
    image = image.resize((cols, rows), Image.Resampling.BOX)
    pixels = image.load()
    grid = [
        [_hex_color(*pixels[x, y]) for x in range(cols)]
        for y in range(rows)
    ]
    if len(_grid_cache) > 100:
        _grid_cache.clear()
    _grid_cache[key] = grid
    return grid


def _grid_panels(
    grid: list[list[str]],
    *,
    axis: str,
    sign: float,
    w: float,
    d: float,
    h: float,
) -> list[dict[str, float | str]]:
    if not grid:
        return []
    rows = len(grid)
    cols = len(grid[0]) if rows else 0
    if cols < 1 or rows < 1:
        return []
    thick = 0.03
    panels: list[dict[str, float | str]] = []
    for y, row in enumerate(grid):
        for x, color in enumerate(row):
            if axis == "top":
                panels.append(
                    _part(
                        ((x + 0.5) / cols - 0.5) * w,
                        h - thick,
                        ((rows - y - 0.5) / rows - 0.5) * d,
                        w / cols,
                        d / rows,
                        thick,
                        color,
                    )
                )
            elif axis == "front":
                panels.append(
                    _part(
                        ((x + 0.5) / cols - 0.5) * w,
                        ((rows - y - 1) / rows) * h,
                        sign * (d / 2.0),
                        w / cols,
                        thick,
                        max(h / rows, 0.03),
                        color,
                    )
                )
            else:
                panels.append(
                    _part(
                        sign * (w / 2.0),
                        ((rows - y - 1) / rows) * h,
                        ((x + 0.5) / cols - 0.5) * d,
                        thick,
                        d / cols,
                        max(h / rows, 0.03),
                        color,
                    )
                )
    return panels


def _is_door(catalog_id: str) -> bool:
    return catalog_id == "door" or catalog_id.endswith("_door")


def _view_skins(item: dict[str, Any], w: float, d: float, h: float, catalog_id: str) -> list[dict[str, float | str]]:
    """Lay the saved pictures on the top, front, sides, and back without slicing the object apart."""
    if catalog_id in {"window", "shower"}:
        return []
    skin_h = h
    if _is_door(catalog_id):
        skin_h = h * 0.58
    elif catalog_id in {"car", "truck", "van", "vehicle"}:
        skin_h = h * 0.42
    front = _color_grid(str(item.get("image") or ""))
    if not front:
        return []
    side = _color_grid(str(item.get("image_side") or item.get("image") or ""))
    back = _color_grid(str(item.get("image_back") or item.get("image_side") or item.get("image") or ""))
    panels: list[dict[str, float | str]] = []
    panels.extend(_grid_panels(front, axis="top", sign=1, w=w, d=d, h=h))
    panels.extend(_grid_panels(front, axis="front", sign=1, w=w, d=d, h=skin_h))
    panels.extend(_grid_panels(back, axis="front", sign=-1, w=w, d=d, h=skin_h))
    panels.extend(_grid_panels(side, axis="side", sign=1, w=w, d=d, h=skin_h))
    panels.extend(_grid_panels(side, axis="side", sign=-1, w=w, d=d, h=skin_h))
    return panels


def wall_skin_parts(length: float, height: float, thickness: float, finish_id: str = "painted_wall") -> list[dict[str, float | str]]:
    """Picture panels for a drawn wall. Local X is the wall thickness and local Z runs along the wall."""
    from silva.planner.catalog import get_item

    item = get_item(finish_id) or get_item("painted_wall")
    grid = _color_grid(str((item or {}).get("image") or ""))
    if not grid:
        return []
    return _grid_panels(grid, axis="side", sign=1, w=max(thickness, 0.08), d=length, h=height) + _grid_panels(
        grid, axis="side", sign=-1, w=max(thickness, 0.08), d=length, h=height
    )


def facing_picture(item: dict[str, Any], obj_x: float, obj_z: float, obj_yaw: float, cam_x: float, cam_z: float) -> str:
    """The one saved picture that faces the camera. One picture, not a box for every pixel."""
    dx = cam_x - obj_x
    dz = cam_z - obj_z
    front = str(item.get("image") or "")
    if dx * dx + dz * dz < 1e-6:
        return front
    relative = math.atan2(dx, dz) - obj_yaw
    relative = (relative + math.pi) % (2 * math.pi) - math.pi
    if abs(relative) < math.pi / 3:
        return front
    if abs(relative) > 2 * math.pi / 3:
        return str(item.get("image_back") or front)
    return str(item.get("image_side") or front)


def mesh_boxes(item: dict[str, Any], obj: dict[str, Any] | None = None) -> list[dict[str, float | str]]:
    """The solid object. Pictures are drawn separately so walking stays smooth."""
    return _object_parts(item, obj)


def _object_parts(item: dict[str, Any], obj: dict[str, Any] | None = None) -> list[dict[str, float | str]]:
    """Local boxes that read as the real object, including an open door or drawer."""
    catalog_id = str(item.get("id") or "")
    state = (obj or {}).get("state") or {}
    opened = float(state.get("open") or 0)
    lit = bool(state.get("on", True))
    palette = reference_palette(item)
    color = palette["body"]
    w = float(item.get("w") or 1)
    d = float(item.get("d") or 1)
    h = float(item.get("h") or 1)
    if catalog_id in {"sofa", "sectional"}:
        return _sofa_mesh(w, d, h, palette, sectional=catalog_id == "sectional")
    if catalog_id in {"bed", "king_bed"}:
        return _bed_mesh(w, d, h, palette, king=catalog_id == "king_bed")
    if catalog_id in {"chair", "armchair", "office_chair"}:
        return _seat_mesh(w, d, h, palette, catalog_id)
    if _is_door(catalog_id):
        glass_h = h * (0.62 if catalog_id == "glass_door" else 0.32)
        return [
            _part(0, 0, 0, min(d, 0.1), w, h, color),
            _part(w * 0.28 * opened, 0, 0.04, 0.04, w * 0.86, h * 0.92, palette["seat"], yaw=opened * 1.2),
            _part(w * 0.28 * opened, h * 0.45, 0.06, 0.02, w * 0.46, glass_h, "#D6EAF8", yaw=opened * 1.2, glass=True),
        ]
    if catalog_id in {"dresser", "drawers", "nightstand", "cabinet", "vanity", "upper_cabinet", "kitchen_cabinet"}:
        parts = [_part(0, 0, 0, w, d * 0.82, h, color)]
        rows = 3 if catalog_id in {"dresser", "drawers"} else 2
        for row in range(rows):
            parts.append(
                _part(0, 0.12 + row * (h * 0.7 / rows), d * 0.28 * opened, w * 0.9, 0.04, h * 0.55 / rows, "#D7CCC8")
            )
        return parts
    if catalog_id == "window":
        return [
            _part(0, 0.9, 0, w, 0.08, 1.15, "#5D4037"),
            _part(0, 0.95, 0.02, w * 0.86, 0.02, 0.95, "#D6EAF8", glass=True),
        ]
    if catalog_id in {"pecron_f3000", "pecron_f5000"}:
        return [
            _part(0, 0, 0, w, d, h * 0.78, color),
            _part(0, h * 0.5, d * 0.42, w * 0.42, 0.02, h * 0.22, "#4FC3F7"),
            _part(0, h * 0.22, d * 0.48, 0.08, 0.05, 0.08, "#F1C40F"),
            _part(-w * 0.28, h * 0.22, d * 0.46, 0.05, 0.04, 0.05, "#B87333"),
            _part(w * 0.28, h * 0.22, d * 0.46, 0.05, 0.04, 0.05, "#B87333"),
        ]
    if catalog_id == "cable_splitter":
        return [
            _part(0, 0.04, 0, w, d, 0.08, color),
            _part(-0.06, 0.06, d * 0.55, 0.04, 0.04, 0.04, "#F1C40F"),
            _part(0.06, 0.06, d * 0.55, 0.04, 0.04, 0.04, "#F1C40F"),
            _part(0, 0.06, -d * 0.55, 0.04, 0.04, 0.04, "#B87333"),
        ]
    if catalog_id == "cable_extension":
        return [
            _part(0, 0.04, 0, 0.22, 0.18, 0.08, "#E65100"),
            _part(0.16, 0.05, 0, 0.1, 0.04, 0.04, "#F1C40F"),
            _part(-0.16, 0.05, 0, 0.08, 0.04, 0.04, "#263238"),
        ]
    if catalog_id in {"solar_panel", "solar_array"}:
        return [
            _part(-0.6, 0, 0, 0.08, 0.08, 0.7, "#455A64"),
            _part(0.6, 0, 0, 0.08, 0.08, 0.7, "#455A64"),
            _part(0, 0.85, 0, 1.65, 0.9, 0.06, "#1565C0"),
        ]
    if catalog_id == "entertainment_center":
        return [
            _part(0, 0, 0, w, d, 0.5, "#37474F"),
            _part(0, 0.85, -0.05, w * 0.72, 0.08, 0.7, "#102027"),
            _part(0, 0.85, 0.0, w * 0.64, 0.02, 0.55, "#4FC3F7"),
        ]
    if catalog_id == "computer":
        return [
            _part(0, 0, 0.1, 0.5, 0.28, 0.04, "#455A64"),
            _part(0, 0.28, -0.05, 0.46, 0.04, 0.32, "#263238"),
            _part(0.28, 0, 0.12, 0.16, 0.32, 0.32, "#37474F"),
        ]
    if catalog_id == "desk":
        return [
            _part(0, 0.7, 0, w, d, 0.06, color),
            _part(-w * 0.4, 0, 0, 0.06, d * 0.8, 0.7, color),
            _part(w * 0.4, 0, 0, 0.06, d * 0.8, 0.7, color),
        ]
    if catalog_id == "shower":
        return [
            _part(0, 0, 0, w, d, 0.08, "#B0BEC5"),
            _part(0, 0.1, -d * 0.45, w, 0.04, 1.9, "#D6EAF8", glass=True),
            _part(-w * 0.45, 0.1, 0, 0.04, d, 1.9, "#D6EAF8", glass=True),
            _part(w * 0.2 * opened, 0.1, d * 0.42, 0.04, d * 0.72, 1.85, "#D6EAF8", yaw=opened * 1.15, glass=True),
        ]
    if _sees_through(catalog_id, str(item.get("name") or "")) and catalog_id not in {"door", "window", "shower"}:
        return [
            _part(0, 0.2, 0, w, d, h * 0.38, color),
            _part(0, h * 0.5, -d * 0.02, w * 0.62, d * 0.72, h * 0.34, "#D6EAF8", glass=True),
            _part(-w * 0.32, 0.05, d * 0.28, 0.28, 0.18, 0.28, "#212121"),
            _part(w * 0.32, 0.05, d * 0.28, 0.28, 0.18, 0.28, "#212121"),
            _part(-w * 0.32, 0.05, -d * 0.28, 0.28, 0.18, 0.28, "#212121"),
            _part(w * 0.32, 0.05, -d * 0.28, 0.28, 0.18, 0.28, "#212121"),
        ]
    if catalog_id == "mirror":
        return [
            _part(0, 0, 0, w, max(d, 0.05), h, "#6D4C41"),
            _part(0, h * 0.06, 0.03, w * 0.84, 0.02, h * 0.86, "#E3F2FD"),
        ]
    if catalog_id in LIGHT_IDS:
        shade = "#FFF59D" if lit else "#9E9E9E"
        return [
            _part(0, 0, 0, 0.08, 0.08, h * 0.75, "#8D6E63"),
            _part(0, h * 0.8, 0, 0.28, 0.28, 0.16, shade),
        ]
    return [_part(0, 0, 0, w, d, h, color)]


def outside_stand(rooms: list[dict[str, Any]]) -> tuple[float, float, float]:
    """Stand south of the building, facing it, so a walk does not start inside a room."""
    boxes = [_bounds(room) for room in rooms if room]
    if not boxes:
        return 0.0, -2.2, 0.0
    min_x = min(box[0] for box in boxes)
    min_z = min(box[1] for box in boxes)
    max_x = max(box[2] for box in boxes)
    return (min_x + max_x) / 2.0, min_z - 2.2, 0.0


def floor_height_at(x: float, z: float, rooms: list[dict[str, Any]]) -> float:
    """Inside a room the floor is a low step above the ground outside."""
    from silva.planner.geometry import point_in_room

    for room in rooms:
        if point_in_room(x, z, room):
            return 0.18
    return 0.0


def apply_floor_step(cam: Any, rooms: list[dict[str, Any]], *, seated: bool = False) -> None:
    """Step up or down when the floor change is small enough to walk."""
    target = floor_height_at(cam.tx, cam.tz, rooms)
    if abs(target - float(getattr(cam, "floor_y", 0.0))) > 0.45:
        return
    cam.floor_y = target
    if not seated:
        cam.eye_y = cam.floor_y + 1.65


def grip_point(tx: float, tz: float, yaw: float, floor_y: float = 0.0) -> tuple[float, float, float]:
    """The hand in front of the eyes, where a grabbed cable is held."""
    return (
        tx + math.sin(yaw) * 0.46 + math.cos(yaw) * 0.14,
        floor_y + 1.38,
        tz + math.cos(yaw) * 0.46 - math.sin(yaw) * 0.14,
    )


def carry_spot(tx: float, tz: float, yaw: float, distance: float = 0.42) -> tuple[float, float]:
    """Point in the walker's hands, just in front of the body."""
    side = 0.16
    return (
        tx + math.sin(yaw) * distance + math.cos(yaw) * side,
        tz + math.cos(yaw) * distance - math.sin(yaw) * side,
    )


def _hang(origin: tuple[float, float, float], length: float, pitch: float) -> tuple[float, float, float]:
    """End of a limb. Pitch 0 hangs down. Positive pitch swings it forward."""
    return (
        origin[0],
        origin[1] - length * math.cos(pitch),
        origin[2] + length * math.sin(pitch),
    )


def walker_figure(
    phase: float,
    *,
    running: bool = False,
    gender: str = "guy",
    seated: bool = False,
    carrying: bool = False,
) -> dict[str, Any]:
    """A jointed person. Guy and girl differ in shoulders, hips, chest, and hair."""
    girl = str(gender).lower() in {"girl", "female", "woman"}
    skin = "#E0B090" if girl else "#C48B6A"
    shirt = "#E25B1A" if girl else "#1565C0"
    pants = "#5C6BC0" if girl else "#263238"
    hair = "#4E342E" if girl else "#3E2723"
    shoe = "#3E2723"
    swing = 0.0 if seated or carrying else math.sin(phase)
    # A full cycle is about one second walking and a little quicker running.
    stride = 0.72 if running else 0.42
    knee_lift = 0.85 if running else 0.45
    arm_swing = 0.62 if running else 0.42
    drop = 0.34 if seated else 0.0
    shoulder_x = 0.15 if girl else 0.21
    hip_x = 0.115 if girl else 0.088
    chest_r = 0.13 if girl else 0.155
    waist_r = 0.088 if girl else 0.12
    hip_r = 0.145 if girl else 0.112
    segments: list[tuple[Any, ...]] = []

    def add(a: tuple[float, float, float], b: tuple[float, float, float], r0: float, r1: float, color: str) -> None:
        segments.append((a[0], a[1] - drop, a[2], b[0], b[1] - drop, b[2], r0, r1, color))

    def _add_fingers(
        wrist: tuple[float, float, float],
        hand: tuple[float, float, float],
        side: float,
        curl: float,
    ) -> None:
        bend = max(0.0, min(1.0, curl))
        dx = hand[0] - wrist[0]
        dy = hand[1] - wrist[1]
        dz = hand[2] - wrist[2]
        length = math.hypot(dx, dy, dz) or 1.0
        fx, fy, fz = dx / length, dy / length, dz / length
        for spread in (-0.028, -0.01, 0.008, 0.024):
            root = (hand[0] + spread, hand[1] - 0.004, hand[2] + 0.008)
            mid = (
                root[0] + fx * 0.026,
                root[1] + fy * 0.026 - 0.045 * bend,
                root[2] + fz * 0.026 * (1.0 - 0.7 * bend),
            )
            tip = (
                mid[0] + fx * 0.02,
                mid[1] + fy * 0.02 - 0.05 * bend,
                mid[2] + fz * 0.016 * (1.0 - bend),
            )
            add(root, mid, 0.007, 0.005, skin)
            add(mid, tip, 0.005, 0.0035, skin)
        thumb_root = (hand[0] + side * 0.02, hand[1] - 0.006, hand[2])
        thumb_tip = (
            thumb_root[0] + side * 0.02,
            thumb_root[1] - 0.012 * bend,
            thumb_root[2] + 0.02 * (1.0 - 0.6 * bend),
        )
        add(thumb_root, thumb_tip, 0.008, 0.005, skin)

    def _add_toes(ankle: tuple[float, float, float], lift: float) -> None:
        rise = max(-0.35, min(0.7, lift))
        for spread in (-0.024, -0.008, 0.008, 0.024):
            root = (ankle[0] + spread, ankle[1] + 0.012, ankle[2] + 0.045)
            tip = (root[0], root[1] + 0.01 + 0.028 * rise, root[2] + 0.038)
            add(root, tip, 0.008, 0.005, skin)

    pelvis = (0.0, 0.92, 0.0)
    waist = (0.0, 1.08, 0.0)
    chest = (0.0, 1.32, 0.03 if girl else 0.0)
    neck = (0.0, 1.48, 0.0)
    head = (0.0, 1.60, 0.01)
    crown = (0.0, 1.76, -0.01)
    add(pelvis, waist, min(hip_r, 0.074), min(waist_r, 0.06), skin)
    add(waist, chest, 0.06, 0.072, shirt)
    add((-shoulder_x, 1.40, 0.0), (shoulder_x, 1.40, 0.0), 0.055, 0.055, shirt)
    add(chest, neck, chest_r * 0.55, 0.045, skin)
    add(neck, head, 0.045, 0.09, skin)
    add(head, crown, 0.095, 0.062, skin)
    add((-0.038, 1.64, 0.07), (-0.038, 1.64, 0.105), 0.016, 0.012, "#263238")
    add((0.038, 1.64, 0.07), (0.038, 1.64, 0.105), 0.016, 0.012, "#263238")
    add((0.0, 1.59, 0.08), (0.0, 1.55, 0.115), 0.012, 0.018, "#C48A6A")
    add((-0.028, 1.52, 0.085), (0.028, 1.52, 0.095), 0.012, 0.01, "#A16858")
    add((-0.095, 1.60, 0.0), (-0.118, 1.59, 0.0), 0.022, 0.012, skin)
    add((0.095, 1.60, 0.0), (0.118, 1.59, 0.0), 0.022, 0.012, skin)
    if girl:
        add((0.0, 1.74, -0.02), (0.0, 1.28, -0.09), 0.11, 0.045, hair)
        add((0.0, 1.24, 0.04), (0.0, 1.16, 0.1), 0.075, 0.05, shirt)
        add((-0.05, 1.22, 0.06), (-0.05, 1.18, 0.13), 0.05, 0.038, shirt)
        add((0.05, 1.22, 0.06), (0.05, 1.18, 0.13), 0.05, 0.038, shirt)
    else:
        add((0.0, 1.75, -0.015), (0.0, 1.64, -0.02), 0.1, 0.085, hair)
        add((-0.07, 1.3, 0.03), (0.07, 1.3, 0.06), 0.08, 0.05, shirt)

    joints: dict[str, tuple[float, float, float]] = {
        "right_shoulder": (shoulder_x, 1.38 - drop, 0.0),
        "right_hip": (hip_x, 0.9 - drop, 0.0),
    }
    for side, name in ((-1.0, "left"), (1.0, "right")):
        if seated:
            leg_pitch, knee_bend = 1.2, 1.2
            arm_pitch, elbow_bend = 0.45, 1.15
        elif carrying:
            leg_pitch, knee_bend = 0.0, 0.15
            arm_pitch, elbow_bend = 1.25, 0.95
        else:
            leg_pitch = swing * stride * side
            knee_bend = knee_lift * max(0.0, swing * side)
            arm_pitch = -swing * arm_swing * side
            elbow_bend = (0.7 if running else 0.28) + (0.45 if running else 0.12) * abs(swing)
        hip = (side * hip_x, 0.9, 0.0)
        knee = _hang(hip, 0.42, leg_pitch)
        ankle = _hang(knee, 0.4, leg_pitch - knee_bend)
        sole = (ankle[0], max(0.02, ankle[1] - 0.025), ankle[2] + 0.1)
        add(hip, knee, 0.07, 0.05, skin)
        add(knee, ankle, 0.048, 0.034, pants)
        add(ankle, sole, 0.032, 0.02, shoe)
        _add_toes(ankle, math.sin(leg_pitch))
        shoulder = (side * shoulder_x, 1.38, 0.0)
        elbow = _hang(shoulder, 0.28, arm_pitch)
        wrist = _hang(elbow, 0.25, arm_pitch - elbow_bend)
        hand = (wrist[0] + side * 0.01, wrist[1] - 0.015, wrist[2] + 0.045)
        add(shoulder, elbow, 0.045, 0.038, shirt)
        add(elbow, wrist, 0.036, 0.028, skin)
        add(wrist, hand, 0.02, 0.014, skin)
        curl = 1.0 if carrying else (0.15 + 0.35 * abs(swing))
        _add_fingers(wrist, hand, side, curl)
        if name == "right":
            joints["right_knee"] = (knee[0], knee[1] - drop, knee[2])
            joints["right_hand"] = (hand[0], hand[1] - drop, hand[2])
    return {"segments": segments, "joints": joints}


def mirror_pose(mx: float, mz: float, myaw: float, px: float, pz: float, pyaw: float) -> tuple[float, float, float] | None:
    """Where the walker appears in a mirror, if they are standing in front of it."""
    normal_x = math.sin(myaw)
    normal_z = math.cos(myaw)
    dx = px - mx
    dz = pz - mz
    facing = dx * normal_x + dz * normal_z
    sideways = abs(dx * normal_z - dz * normal_x)
    if facing < 0.35 or facing > 3.5 or sideways > 0.8:
        return None
    return (px - 2 * facing * normal_x, pz - 2 * facing * normal_z, myaw + math.pi - (pyaw - myaw))


CORE_MESH_IDS = (
    "door",
    "window",
    "wall",
    "bed",
    "sofa",
    "desk",
    "chair",
    "dresser",
    "drawers",
    "cabinet",
    "nightstand",
    "office_chair",
    "entertainment_center",
    "computer",
    "lamp",
    "light",
    "shower",
    "toilet",
    "vanity",
    "solar_panel",
)

PHOTO_STYLE = "product-object-v2"
_SKIP_PHOTO_IDS = {
    "mark",
    "electrical",
    "plumbing",
    "note_pin",
    "copper_wire",
    "water_line",
    "drain_line",
    "gas_line",
    "cable_extension",
    "cable_splitter",
    "pecron_f3000",
    "pecron_f5000",
}


def photo_catalog_ids() -> list[str]:
    """Objects on the side list that should show a real product picture."""
    from silva.planner.catalog import all_items

    ids: list[str] = []
    for item in all_items():
        catalog_id = str(item.get("id") or "")
        if not catalog_id or catalog_id in _SKIP_PHOTO_IDS or item.get("tool"):
            continue
        if str(item.get("category") or "") == "marks":
            continue
        ids.append(catalog_id)
    return ids


def prepare_mesh_images(extra_ids: list[str] | None = None, *, force: bool = False) -> list[str]:
    """Save object pictures. A forced lookup replaces pictures that are already on file."""
    ids: list[str] = []
    for catalog_id in photo_catalog_ids() + list(extra_ids or []):
        if catalog_id and catalog_id not in ids:
            ids.append(catalog_id)
    return ensure_mesh_images(ids, force=force)


def _usable_product_photo(path: Path) -> bool:
    try:
        from PIL import Image

        with Image.open(path) as image:
            width, height = image.size
    except OSError:
        return False
    return width >= 64 and height >= 64


def _skip_picture_hit(url: str, label: str) -> bool:
    text = f"{url} {label}".lower()
    blocked = (
        "floor plan",
        "floorplan",
        "blueprint",
        "diagram",
        "icon",
        ".svg",
        "person",
        "people",
        "portrait",
        "selfie",
        "human",
        "firefighter",
        "worker",
        "crowd",
    )
    return any(word in text for word in blocked)


def _view_query(catalog_id: str, name: str, suffix: str) -> str:
    if suffix == "__side":
        query = f"{name} side view product photo white background"
    elif suffix == "__back":
        query = f"{name} back view product photo white background"
    else:
        query = _photo_query(catalog_id, name)
    if "no people" not in query:
        query += " no people"
    return query


def _store_object_view(
    catalog_id: str,
    name: str,
    suffix: str,
    have: dict[str, str],
    folder: Path,
    *,
    force: bool = False,
) -> bool:
    from silva.commands.scene_look import _download_image, search_saveable_images
    from silva.logger import log_info
    from silva.planner.catalog import remember_mesh_photo

    key = f"{catalog_id}{suffix}"
    existing = have.get(key) or ""
    if not force and existing and Path(existing).is_file() and have.get(f"_style:{key}") == PHOTO_STYLE:
        return True
    hits = search_saveable_images(_view_query(catalog_id, name, suffix), limit=6)
    if len(hits) < 2:
        hits.extend(search_saveable_images(f"{name} product photo", limit=4))
    dest = folder / f"{key}.png"
    for hit in hits:
        url = str(hit.get("full") or hit.get("url") or "")
        if not url or _skip_picture_hit(url, str(hit.get("label") or "")):
            continue
        downloaded = _download_image(url, timeout=8, quiet=True)
        if downloaded is None or not _usable_product_photo(downloaded):
            if downloaded is not None:
                try:
                    downloaded.unlink(missing_ok=True)
                except OSError:
                    pass
            continue
        try:
            from PIL import Image

            Image.open(downloaded).convert("RGBA").save(dest)
        except OSError:
            try:
                downloaded.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        try:
            downloaded.unlink(missing_ok=True)
        except OSError:
            pass
        remember_mesh_photo(key, str(dest), style=PHOTO_STYLE)
        have[key] = str(dest)
        have[f"_style:{key}"] = PHOTO_STYLE
        log_info(f"Planner saved a {suffix.strip('_') or 'front'} picture for {name}.")
        return True
    return bool(existing and Path(existing).is_file())


def ensure_mesh_images(catalog_ids: list[str], *, force: bool = False) -> list[str]:
    """Look up a front, side, and back picture for each object."""
    from silva.planner.catalog import get_item, mesh_photo_file, mesh_photo_map

    saved: list[str] = []
    have = mesh_photo_map()
    folder = mesh_photo_file().parent / "mesh_photos"
    folder.mkdir(parents=True, exist_ok=True)
    for catalog_id in catalog_ids:
        item = get_item(catalog_id)
        name = str(item.get("name") or catalog_id) if item else catalog_id.replace("_", " ")
        front = _store_object_view(catalog_id, name, "", have, folder, force=force)
        _store_object_view(catalog_id, name, "__side", have, folder, force=force)
        _store_object_view(catalog_id, name, "__back", have, folder, force=force)
        if front:
            saved.append(catalog_id)
            refresh_open_planner()
    return saved


def refresh_open_planner() -> None:
    """Redraw an open planner so newly saved pictures show up."""
    try:
        from silva.gui import planner_window as window
    except Exception:
        return
    panel = getattr(window, "_panel", None)
    if panel is None or getattr(panel, "_closed", True):
        return
    try:
        panel.dialog.after(0, panel._show_saved_pictures)
    except Exception:
        try:
            panel.dialog.after(0, panel._redraw)
        except Exception:
            return


def attach_land_image(project: dict[str, Any]) -> str:
    """Copy the newest land screenshot into the planner folder and use it as the site."""
    import shutil

    from silva.media.screenshot import SCREENSHOT_DIR
    from silva.planner.catalog import mesh_photo_file

    try:
        shots = [path for path in SCREENSHOT_DIR.glob("screen_*.png") if path.is_file()]
    except OSError:
        shots = []
    if not shots:
        return ""
    latest = max(shots, key=lambda path: path.stat().st_mtime)
    dest = mesh_photo_file().parent / "land.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(latest, dest)
    site = project.setdefault("site", {})
    site["enabled"] = True
    site["image"] = str(dest)
    site.setdefault("ground", "grass")
    return str(dest)


def _photo_query(catalog_id: str, name: str) -> str:
    named = {
        "door": "modern interior wooden door product photo front view white background",
        "front_door": "modern front door product photo front view white background",
        "glass_door": "modern glass patio door product photo front view",
        "sliding_door": "modern sliding glass door product photo front view",
        "barn_door": "wooden barn door product photo front view white background",
        "window": "modern house window product photo front view white background",
        "wall": "interior painted wall close photo",
        "painted_wall": "interior painted wall texture photo",
        "brick_wall": "brick wall texture photo",
        "stone_wall": "stone wall texture photo",
        "wood_wall": "wood paneled wall texture photo",
        "wallpaper": "interior wallpaper texture photo",
        "solar_panel": "solar panel product photo front view white background",
        "solar_array": "row of solar panels product photo",
        "truck": "modern pickup truck product photo white background",
        "van": "modern passenger van product photo white background",
        "floor_lamp": "modern floor lamp product photo white background",
        "table_lamp": "modern table lamp product photo white background",
        "bed": "modern bed furniture product photo front view white background",
        "king_bed": "modern king bed product photo front view white background",
        "sofa": "modern sofa product photo front view white background",
        "sectional": "modern sectional sofa product photo front view white background",
        "chair": "modern dining chair product photo front view white background",
        "armchair": "modern armchair product photo front view white background",
        "table": "modern coffee table product photo front view white background",
    }
    if catalog_id in named:
        return named[catalog_id]
    return f"modern {name} product photo front view white background no people"


def parse_sized_plan(text: str) -> dict[str, Any] | None:
    """Read a main room in square feet, plus a bedroom and bath at half that size."""
    raw = (text or "").strip().lower()
    raw = re.sub(r"\bbuilding\b", "build", raw)
    raw = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1 sqft", raw)
    if not raw:
        return None
    building = bool(
        re.search(
            r"\b(room|rooms|bedroom|bath|shower|house|home|cabin|place|planner|painter|furniture|off[\s-]?grid)\b",
            raw,
        )
    )
    if not building:
        return None
    found = _SQFT_RE.search(raw)
    explicit = found is not None or bool(
        re.search(r"furniture|painter|off[\s-]?grid|multiple room|square foot|sqft", raw)
    )
    if not explicit or not re.search(r"\b(build|map|draw|make|layout|lay out)\b", raw):
        return None
    main = float(found.group(1)) if found else 100.0
    half = main / 2.0
    wants_bed = bool(re.search(r"bedroom", raw) or re.search(r"multiple room", raw) or "furniture" in raw)
    wants_bath = bool(re.search(r"bath|shower", raw) or re.search(r"multiple room", raw) or "furniture" in raw)
    if re.search(r"\bfor the bedroom\b", raw):
        rooms = [("Bedroom", main)]
        if wants_bath:
            rooms.append(("Bathroom", half))
        if re.search(r"\b(house|home|cabin|place)\b", raw):
            rooms.insert(0, ("Main room", main))
    else:
        rooms = [("Main room", main)]
        if wants_bed:
            rooms.append(("Bedroom", half))
        if wants_bath:
            rooms.append(("Bathroom", half))
    if len(rooms) == 1:
        return None
    title = "Off-grid place"
    if re.search(r"\bmarch\b", raw):
        title = "Off-grid place for March"
    elif not re.search(r"off[\s-]?grid", raw):
        title = "Mapped rooms"
    return {"rooms": rooms, "offgrid": bool(re.search(r"off[\s-]?grid|solar", raw) or "march" in raw), "title": title}


def layout_sized_rooms(project: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """Place the main room and the half-size rooms beside it, then furnish them."""
    from silva.planner.layout import _box_walls, rebuild_rooms_from_lines
    from silva.planner.store import active_floor

    rooms: list[tuple[str, float]] = list(spec.get("rooms") or [("Main room", 100.0), ("Bedroom", 50.0), ("Bathroom", 50.0)])
    project.setdefault("floors", [])
    project["active_floor"] = 0
    floor = active_floor(project)
    floor["walls"] = []
    floor["rooms"] = []
    floor["objects"] = []
    floor["marks"] = []
    spot = project.get("build_spot") or {}
    origin_x = float(spot.get("x") or 0.0)
    origin_z = float(spot.get("z") or 0.0)
    main_name, main_sq = rooms[0]
    side = math.sqrt(max(main_sq, 36.0) * SQFT_TO_M2)
    _box_walls(floor, origin_x, origin_z, side, side)
    extras = rooms[1:]
    if extras:
        slot = side / len(extras)
        for index, (_name, sqft) in enumerate(extras):
            depth = slot
            width = max(1.4, (sqft * SQFT_TO_M2) / depth)
            _box_walls(floor, origin_x + side, origin_z + index * slot, width, depth)
    rebuild_rooms_from_lines(floor)
    _name_rooms(floor, [name for name, _sq in rooms])
    _place_doors(floor)
    _furnish(floor, offgrid=bool(spec.get("offgrid")))
    project["name"] = str(spec.get("title") or "Mapped rooms")
    project["view_mode"] = "3d"
    return project


def _kind(catalog_id: str) -> str:
    if catalog_id in SIT_IDS:
        return "sit"
    if catalog_id in OPEN_IDS:
        return "open"
    if catalog_id in LIGHT_IDS:
        return "light"
    if catalog_id in POWER_IDS:
        return "power"
    return ""


def _part(
    dx: float,
    dy: float,
    dz: float,
    w: float,
    d: float,
    h: float,
    color: str,
    yaw: float = 0.0,
    glass: bool = False,
) -> dict[str, float | str]:
    part: dict[str, float | str] = {"dx": dx, "dy": dy, "dz": dz, "w": w, "d": d, "h": h, "color": color, "yaw": yaw}
    if glass:
        part["glass"] = True
    return part


def _bounds(room: dict[str, Any]) -> tuple[float, float, float, float]:
    pts = room_points(room)
    if not pts:
        return 0.0, 0.0, 1.0, 1.0
    xs = [p[0] for p in pts]
    zs = [p[1] for p in pts]
    return min(xs), min(zs), max(xs), max(zs)


def _name_rooms(floor: dict[str, Any], names: list[str]) -> None:
    leftover = list(names)
    rooms = list(floor.get("rooms") or [])
    rooms.sort(key=lambda room: (_bounds(room)[0], _bounds(room)[1]))
    for room in rooms:
        if not leftover:
            break
        room["name"] = leftover.pop(0)


def _place_doors(floor: dict[str, Any]) -> None:
    rooms = list(floor.get("rooms") or [])
    boxes = [(*_bounds(room), room) for room in rooms]
    seen: set[tuple[int, int]] = set()
    for index, (x0, z0, x1, z1, _room) in enumerate(boxes):
        south = any(abs(other[3] - z0) < 0.25 and _overlap(x0, x1, other[0], other[2]) > 0.4 for other in boxes)
        if not south:
            _add(floor, "door", (x0 + x1) / 2.0, z0, yaw=0.0)
        for other_i, other in enumerate(boxes):
            pair = tuple(sorted((index, other_i)))
            if other_i == index or pair in seen:
                continue
            if abs(other[0] - x1) < 0.25 and _overlap(z0, z1, other[1], other[3]) > 0.5:
                seen.add(pair)
                z_mid = (_overlap_mid(z0, z1, other[1], other[3]))
                _add(floor, "door", x1, z_mid, yaw=math.pi / 2.0)


def _furnish(floor: dict[str, Any], *, offgrid: bool) -> None:
    for room in floor.get("rooms") or []:
        name = str(room.get("name") or "").lower()
        x0, z0, x1, z1 = _bounds(room)
        cx, cz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
        _add(floor, "light", cx, cz, yaw=0.0)
        if "bed" in name:
            _add(floor, "bed", cx, z1 - 1.15, yaw=0.0)
            _add(floor, "dresser", x0 + 0.7, cz, yaw=math.pi / 2.0)
            _add(floor, "nightstand", cx + 0.9, z1 - 0.7, yaw=0.0)
            _add(floor, "lamp", cx - 0.9, z1 - 0.7, yaw=0.0)
        elif "bath" in name or "shower" in name:
            _add(floor, "shower", x0 + 0.7, z1 - 0.7, yaw=0.0)
            _add(floor, "toilet", x1 - 0.5, z1 - 0.6, yaw=0.0)
            _add(floor, "vanity", cx, z0 + 0.55, yaw=0.0)
            _add(floor, "cabinet", x1 - 0.5, cz, yaw=math.pi / 2.0)
        else:
            _add(floor, "entertainment_center", cx, z1 - 0.45, yaw=0.0)
            _add(floor, "sofa", cx, cz + 0.2, yaw=0.0)
            _add(floor, "desk", x0 + 0.9, z0 + 0.7, yaw=0.0)
            _add(floor, "computer", x0 + 0.9, z0 + 0.85, yaw=0.0)
            _add(floor, "office_chair", x0 + 0.9, z0 + 1.35, yaw=math.pi)
            _add(floor, "lamp", x1 - 0.6, z0 + 0.6, yaw=0.0)
            _add(floor, "drawers", x1 - 0.5, cz, yaw=math.pi / 2.0)
            if offgrid:
                _add(floor, "solar_panel", x0 - 1.4, cz, yaw=0.0)
                _add(floor, "solar_panel", x0 - 1.4, cz + 1.3, yaw=0.0)
        _add(floor, "window", cx, z1 - 0.08, yaw=0.0)


def _add(floor: dict[str, Any], catalog_id: str, x: float, z: float, *, yaw: float) -> None:
    project = {"floors": [floor], "active_floor": 0}
    obj = add_object(project, catalog_id, x, z)
    if obj is not None:
        obj["yaw"] = yaw
        obj["state"] = {"open": 1.0 if catalog_id == "door" else 0.0, "on": True, "occupied": False}


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _overlap_mid(a0: float, a1: float, b0: float, b1: float) -> float:
    left = max(a0, b0)
    right = min(a1, b1)
    return (left + right) / 2.0
