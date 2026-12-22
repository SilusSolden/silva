"""Light 3D parts for the design view: simple shapes, fit checks, STL files for printing.

Sizes are millimetres. Axes: x = width (left/right), y = height (up), z = depth (front/back).
Shapes:
  {"type": "box", "size": [w, h, d], "pos": [x, y, z]}          pos = centre of the bottom face
  {"type": "sphere", "r": r, "pos": [x, y, z]}                  a ball; pos = bottom point
  {"type": "cone", "r": r, "r2": top r, "h": h, "pos": ...}     r2 = 0 for a point (axis up)
  {"type": "wedge", "size": [w, h, d], "pos": ...}              a ramp rising towards +x
  {"type": "tube", "r": r, "wall": t, "h": h, "axis": ..., "pos": ...}   hollow pipe, open ends
  {"type": "line", "from": [x, y, z], "to": [x, y, z], "r": r}  a straight round strut between two points
  {"type": "cylinder", "r": r, "h": h, "axis": "y"|"x"|"z", "pos": [x, y, z]}   pos = centre of one end
  {"type": "cup", "r": r, "h": h, "wall": t, "pos": [x, y, z]}  open-top cylinder (axis y)
No graphics card is used; the window draws these with plain flat polygons.
"""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import Any

Vec = tuple[float, float, float]
SEGMENTS = 18
PLA_DENSITY = 1.24  # g per cm3
DEFAULT_BED = (220.0, 250.0, 220.0)  # w, h, d in mm (a common printer size)
MIN_WALL = 1.2


def _num(value: Any, default: float, low: float = 0.1, high: float = 2000.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(number):
        return default
    return max(low, min(high, number))


def clean_shape(shape: dict[str, Any]) -> dict[str, Any] | None:
    kind = str(shape.get("type") or "box").lower()
    pos = shape.get("pos") or [0, 0, 0]
    try:
        pos = [_num(v, 0.0, -2000, 2000) for v in list(pos)[:3]]
    except TypeError:
        pos = [0.0, 0.0, 0.0]
    while len(pos) < 3:
        pos.append(0.0)
    if kind in ("sphere", "ball"):
        return {"type": "sphere", "r": _num(shape.get("r"), 10.0, 0.5, 500), "pos": pos}
    if kind in ("cone", "point", "spike", "funnel"):
        return {"type": "cone", "r": _num(shape.get("r"), 10.0, 0.5, 500), "r2": _num(shape.get("r2"), 0.0, 0.0, 500),
                "h": _num(shape.get("h"), 20.0, 0.5, 2000), "pos": pos}
    if kind in ("wedge", "ramp", "slope"):
        size = shape.get("size") or [40, 20, 30]
        try:
            size = [_num(v, 20.0, 0.5, 2000) for v in list(size)[:3]]
        except TypeError:
            size = [40.0, 20.0, 30.0]
        while len(size) < 3:
            size.append(20.0)
        return {"type": "wedge", "size": size, "pos": pos}
    if kind in ("tube", "pipe", "ring", "sleeve"):
        r = _num(shape.get("r"), 8.0, 1.0, 500)
        axis = str(shape.get("axis") or "y").lower()
        return {"type": "tube", "r": r, "wall": _num(shape.get("wall"), 2.0, 0.6, r - 0.4), "h": _num(shape.get("h"), 20.0, 0.5, 2000),
                "axis": axis if axis in ("x", "y", "z") else "y", "pos": pos}
    if kind in ("line", "strut", "beam_line", "link", "wire"):
        a = shape.get("from") or pos
        b = shape.get("to") or [pos[0] + 50, pos[1], pos[2]]
        try:
            a = [_num(v, 0.0, -2000, 2000) for v in list(a)[:3]]
            b = [_num(v, 0.0, -2000, 2000) for v in list(b)[:3]]
        except TypeError:
            a, b = list(pos), [pos[0] + 50, pos[1], pos[2]]
        if math.dist(a, b) < 1:
            b = [a[0] + 20, a[1], a[2]]
        return {"type": "line", "from": a, "to": b, "r": _num(shape.get("r"), 2.0, 0.4, 100), "pos": list(a)}
    if kind in ("cylinder", "rod", "axle", "pin"):
        axis = str(shape.get("axis") or "y").lower()
        return {"type": "cylinder", "r": _num(shape.get("r"), 5.0, 0.5, 500), "h": _num(shape.get("h"), 20.0, 0.5, 2000),
                "axis": axis if axis in ("x", "y", "z") else "y", "pos": pos}
    if kind in ("plate", "profile", "sheet", "extrude", "extrusion"):
        return clean_plate(shape, pos)
    if kind in ("cup", "bowl"):
        r = _num(shape.get("r"), 15.0, 2, 500)
        return {"type": "cup", "r": r, "h": _num(shape.get("h"), 12.0, 1, 500),
                "wall": _num(shape.get("wall"), 2.0, 0.8, r - 0.5), "pos": pos}
    size = shape.get("size") or [20, 10, 20]
    try:
        size = [_num(v, 10.0, 0.5, 2000) for v in list(size)[:3]]
    except TypeError:
        size = [20.0, 10.0, 20.0]
    while len(size) < 3:
        size.append(10.0)
    return {"type": "box", "size": size, "pos": pos}


def clean_part(part: dict[str, Any], index: int = 0) -> dict[str, Any]:
    shapes = [s for s in (clean_shape(x) for x in (part.get("shapes") or []) if isinstance(x, dict)) if s]
    if not shapes:
        shapes = [clean_shape({"type": "box"})]
    kind = str(part.get("kind") or "print").lower()
    return {
        "id": str(part.get("id") or f"p{index + 1}"),
        "name": str(part.get("name") or f"Part {index + 1}")[:60],
        "kind": "buy" if kind.startswith(("buy", "purchase", "store", "off")) else "print",
        "qty": int(_num(part.get("qty"), 1, 1, 99)),
        "material": str(part.get("material") or ("PLA" if not kind.startswith("buy") else ""))[:30],
        "desc": str(part.get("desc") or "")[:400],
        "shapes": shapes,
        "color": _colour(part.get("color")),
        **({"design": part["design"]} if isinstance(part.get("design"), dict) else {}),   # how to redraw it (designer.py)
        **({"price": float(part["price"])} if isinstance(part.get("price"), (int, float)) else {}),
        **({"search": str(part["search"])[:120]} if part.get("search") else {}),
    }


COLOURS = {"red": "#e0533d", "orange": "#ef7d32", "yellow": "#f2c94c", "gold": "#d4a72c", "green": "#4caf6a", "lime": "#9ccc3b",
           "teal": "#2a9d8f", "cyan": "#38c6e0", "blue": "#3d6fe0", "navy": "#23356e", "purple": "#7d4fd1", "violet": "#9b6be6",
           "pink": "#e86aa6", "magenta": "#d13fb5", "white": "#f2f0ea", "cream": "#efe8d2", "grey": "#9aa0a8", "gray": "#9aa0a8",
           "silver": "#c4c8cf", "black": "#2b2d31", "brown": "#8a5a3b", "wood": "#b98b5c", "copper": "#c27a4a", "steel": "#8f9aa5"}


def _colour(value) -> str:
    text = str(value or "").strip().lower()
    if re.fullmatch(r"#?[0-9a-f]{6}", text):
        return "#" + text.lstrip("#")
    return COLOURS.get(text, "")


# ---------------------------------------------------------------- meshes

def _box_faces(size, pos) -> list[list[Vec]]:
    w, h, d = size
    x0, y0, z0 = pos[0] - w / 2, pos[1], pos[2] - d / 2
    x1, y1, z1 = x0 + w, y0 + h, z0 + d
    p = [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)]
    # counter-clockwise seen from outside
    return [[p[0], p[1], p[2], p[3]], [p[4], p[7], p[6], p[5]], [p[0], p[4], p[5], p[1]],
            [p[3], p[2], p[6], p[7]], [p[0], p[3], p[7], p[4]], [p[1], p[5], p[6], p[2]]]


def _axis_point(axis: str, base, along: float, a: float, b: float) -> Vec:
    x, y, z = base
    if axis == "x":
        return (x + along, y + a, z + b)
    if axis == "z":
        return (x + a, y + b, z + along)
    return (x + a, y + along, z + b)


def _cylinder_faces(r, h, axis, pos, *, inner: float = 0.0, cap_top: bool = True) -> list[list[Vec]]:
    faces: list[list[Vec]] = []
    if axis == "y":
        base = pos
    else:  # sideways rods sit with their centre at pos height
        base = (pos[0], pos[1] + r, pos[2]) if axis in ("x", "z") else pos
    ring = [(math.cos(2 * math.pi * i / SEGMENTS), math.sin(2 * math.pi * i / SEGMENTS)) for i in range(SEGMENTS)]

    def pt(along, c, s, radius):
        if axis == "y":
            return _axis_point("y", base, along, c * radius, -s * radius)
        if axis == "x":
            return _axis_point("x", base, along, c * radius, s * radius)
        return _axis_point("z", base, along, c * radius, s * radius)

    for i in range(SEGMENTS):
        c0, s0 = ring[i]
        c1, s1 = ring[(i + 1) % SEGMENTS]
        faces.append([pt(0, c0, s0, r), pt(0, c1, s1, r), pt(h, c1, s1, r), pt(h, c0, s0, r)])
        if inner:
            faces.append([pt(h, c0, s0, inner), pt(h, c1, s1, inner), pt(2.0, c1, s1, inner), pt(2.0, c0, s0, inner)])
            faces.append([pt(h, c0, s0, r), pt(h, c1, s1, r), pt(h, c1, s1, inner), pt(h, c0, s0, inner)])
    faces.append([pt(0, c, s, r) for c, s in ring][::-1])
    if inner:
        faces.append([pt(2, c, s, inner) for c, s in ring])
    elif cap_top:
        faces.append([pt(h, c, s, r) for c, s in ring])
    return faces


def _orient(faces: list[list[Vec]], centre) -> list[list[Vec]]:
    """Make every face of a rounded (convex) shape face outwards, away from its centre."""
    out = []
    for face in faces:
        a, b, c = face[0], face[1], face[2]
        n = ((b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
             (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
             (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        m = [sum(p[k] for p in face) / len(face) for k in range(3)]
        out.append(face if sum(n[k] * (m[k] - centre[k]) for k in range(3)) >= 0 else face[::-1])
    return out


def _sphere_faces(r, pos) -> list[list[Vec]]:
    cx, cy, cz = pos[0], pos[1] + r, pos[2]
    rings, segs = max(8, SEGMENTS // 2), max(16, SEGMENTS)
    pts = [[(cx + r * math.sin(math.pi * i / rings) * math.cos(2 * math.pi * j / segs), cy - r * math.cos(math.pi * i / rings),
             cz + r * math.sin(math.pi * i / rings) * math.sin(2 * math.pi * j / segs)) for j in range(segs)] for i in range(rings + 1)]
    faces = []
    for i in range(rings):
        for j in range(segs):
            a, b, c, d = pts[i][j], pts[i][(j + 1) % segs], pts[i + 1][(j + 1) % segs], pts[i + 1][j]
            faces.append([a, c, d] if i == 0 else [a, b, c] if i == rings - 1 else [a, b, c, d])
    return _orient(faces, (cx, cy, cz))


def _cone_faces(r, r2, h, pos) -> list[list[Vec]]:
    x, y, z = pos
    ring = [(math.cos(2 * math.pi * i / SEGMENTS), math.sin(2 * math.pi * i / SEGMENTS)) for i in range(SEGMENTS)]
    low = [(x + c * r, y, z + s * r) for c, s in ring]
    high = [(x + c * r2, y + h, z + s * r2) for c, s in ring]
    faces = [low]
    for i in range(SEGMENTS):
        j = (i + 1) % SEGMENTS
        faces.append([low[i], low[j], high[j], high[i]] if r2 > 0.05 else [low[i], low[j], (x, y + h, z)])
    if r2 > 0.05:
        faces.append(high)
    return _orient(faces, (x, y + h / 3, z))


def _wedge_faces(size, pos) -> list[list[Vec]]:
    w, h, d = size
    x0, y0, z0 = pos[0] - w / 2, pos[1], pos[2] - d / 2
    x1, y1, z1 = x0 + w, y0 + h, z0 + d
    a, b, c, e = (x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)
    f, g = (x1, y1, z0), (x1, y1, z1)
    faces = [[a, b, c, e], [b, f, g, c], [a, e, g, f], [a, f, b], [e, c, g]]
    return _orient(faces, ((x0 + 2 * x1) / 3, y0 + h / 3, pos[2]))


def _ring(axis, base, along, c, s, radius) -> Vec:
    if axis == "x":
        return (base[0] + along, base[1] + c * radius, base[2] + s * radius)
    if axis == "z":
        return (base[0] + c * radius, base[1] + s * radius, base[2] + along)
    return (base[0] + c * radius, base[1] + along, base[2] - s * radius)


def _tube_faces(r, wall, h, axis, pos) -> list[list[Vec]]:
    base = pos if axis == "y" else (pos[0], pos[1] + r, pos[2])
    inner = max(0.2, r - wall)
    ring = [(math.cos(2 * math.pi * i / SEGMENTS), math.sin(2 * math.pi * i / SEGMENTS)) for i in range(SEGMENTS)]
    unit = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    faces = []
    for i in range(SEGMENTS):
        (c0, s0), (c1, s1) = ring[i], ring[(i + 1) % SEGMENTS]
        P = lambda along, c, s, rad: _ring(axis, base, along, c, s, rad)  # noqa: E731
        faces.append(("out", [P(0, c0, s0, r), P(0, c1, s1, r), P(h, c1, s1, r), P(h, c0, s0, r)]))
        faces.append(("in", [P(0, c0, s0, inner), P(0, c1, s1, inner), P(h, c1, s1, inner), P(h, c0, s0, inner)]))
        faces.append(("start", [P(0, c0, s0, r), P(0, c1, s1, r), P(0, c1, s1, inner), P(0, c0, s0, inner)]))
        faces.append(("end", [P(h, c0, s0, r), P(h, c1, s1, r), P(h, c1, s1, inner), P(h, c0, s0, inner)]))
    out = []
    for kind, face in faces:
        a, b, c = face[0], face[1], face[2]
        n = ((b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
             (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
             (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        m = [sum(p[k] for p in face) / 4 for k in range(3)]
        rel = [m[k] - base[k] for k in range(3)]
        along = sum(rel[k] * unit[k] for k in range(3))
        radial = [rel[k] - along * unit[k] for k in range(3)]
        want = radial if kind == "out" else [-v for v in radial] if kind == "in" else [-u for u in unit] if kind == "start" else list(unit)
        out.append(face if sum(n[k] * want[k] for k in range(3)) >= 0 else face[::-1])
    return out


def _line_faces(a, b, r) -> list[list[Vec]]:
    d = [b[k] - a[k] for k in range(3)]
    length = math.sqrt(sum(v * v for v in d)) or 1.0
    d = [v / length for v in d]
    helper = (0.0, 1.0, 0.0) if abs(d[1]) < 0.9 else (1.0, 0.0, 0.0)
    u = (d[1] * helper[2] - d[2] * helper[1], d[2] * helper[0] - d[0] * helper[2], d[0] * helper[1] - d[1] * helper[0])
    n = math.sqrt(sum(v * v for v in u)) or 1.0
    u = [v / n for v in u]
    v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0])
    segs = max(12, SEGMENTS // 2)
    ring = [(math.cos(2 * math.pi * i / segs), math.sin(2 * math.pi * i / segs)) for i in range(segs)]
    p0 = [tuple(a[k] + r * (c * u[k] + s * v[k]) for k in range(3)) for c, s in ring]
    p1 = [tuple(b[k] + r * (c * u[k] + s * v[k]) for k in range(3)) for c, s in ring]
    faces = [p0, p1] + [[p0[i], p0[(i + 1) % segs], p1[(i + 1) % segs], p1[i]] for i in range(segs)]
    return _orient(faces, [(a[k] + b[k]) / 2 for k in range(3)])


def shape_faces(shape: dict[str, Any], offset: Vec = (0.0, 0.0, 0.0)) -> list[list[Vec]]:
    pos = [shape["pos"][i] + offset[i] for i in range(3)]
    kind = shape["type"]
    if kind == "plate":
        return plate_faces(shape, pos)
    if kind == "sphere":
        return _sphere_faces(shape["r"], pos)
    if kind == "cone":
        return _cone_faces(shape["r"], shape["r2"], shape["h"], pos)
    if kind == "wedge":
        return _wedge_faces(shape["size"], pos)
    if kind == "tube":
        return _tube_faces(shape["r"], shape["wall"], shape["h"], shape["axis"], pos)
    if kind == "line":
        return _line_faces([shape["from"][k] + offset[k] for k in range(3)], [shape["to"][k] + offset[k] for k in range(3)], shape["r"])
    if shape["type"] == "cylinder":
        return _cylinder_faces(shape["r"], shape["h"], shape["axis"], pos)
    if shape["type"] == "cup":
        return _cylinder_faces(shape["r"], shape["h"], "y", pos, inner=shape["r"] - shape["wall"])
    return _box_faces(shape["size"], pos)


def shape_bounds(shape: dict[str, Any]) -> tuple[Vec, Vec]:
    x, y, z = shape["pos"]
    if shape["type"] == "plate":
        pts = [_plate_point(shape, u, v, w, shape["pos"]) for u, v in shape["outline"] for w in (0.0, shape["t"])]
        return tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3))
    if shape["type"] in ("sphere", "cone", "wedge", "line", "tube"):
        if shape["type"] == "sphere":
            r = shape["r"]
            return (x - r, y, z - r), (x + r, y + 2 * r, z + r)
        if shape["type"] == "wedge":
            w, h, d = shape["size"]
            return (x - w / 2, y, z - d / 2), (x + w / 2, y + h, z + d / 2)
        if shape["type"] == "cone":
            r = max(shape["r"], shape["r2"])
            return (x - r, y, z - r), (x + r, y + shape["h"], z + r)
        if shape["type"] == "line":
            a, b, r = shape["from"], shape["to"], shape["r"]
            return tuple(min(a[k], b[k]) - r for k in range(3)), tuple(max(a[k], b[k]) + r for k in range(3))
    if shape["type"] == "box":
        w, h, d = shape["size"]
        return (x - w / 2, y, z - d / 2), (x + w / 2, y + h, z + d / 2)
    r, h = shape["r"], shape["h"]
    axis = shape.get("axis", "y")
    if axis == "x":
        return (x, y, z - r), (x + h, y + 2 * r, z + r)
    if axis == "z":
        return (x - r, y, z), (x + r, y + 2 * r, z + h)
    return (x - r, y, z - r), (x + r, y + h, z + r)


def part_bounds(part: dict[str, Any]) -> tuple[Vec, Vec]:
    lows, highs = zip(*(shape_bounds(s) for s in part["shapes"]))
    return tuple(min(v[i] for v in lows) for i in range(3)), tuple(max(v[i] for v in highs) for i in range(3))


def design_bounds(parts: list[dict[str, Any]]) -> tuple[Vec, Vec]:
    if not parts:
        return (-50.0, 0.0, -50.0), (50.0, 50.0, 50.0)
    lows, highs = zip(*(part_bounds(p) for p in parts))
    return tuple(min(v[i] for v in lows) for i in range(3)), tuple(max(v[i] for v in highs) for i in range(3))


def explode_offsets(parts: list[dict[str, Any]], amount: float) -> dict[str, Vec]:
    """Each part pushed away from the middle (amount 0 = assembled, 1 = fully apart)."""
    if amount <= 0 or not parts:
        return {}
    low, high = design_bounds(parts)
    mid = [(low[i] + high[i]) / 2 for i in range(3)]
    span = max(high[i] - low[i] for i in range(3)) or 50.0
    offsets = {}
    for index, part in enumerate(parts):
        plow, phigh = part_bounds(part)
        centre = [(plow[i] + phigh[i]) / 2 for i in range(3)]
        dx, dy, dz = centre[0] - mid[0], centre[1] - low[1], centre[2] - mid[2]
        length = math.sqrt(dx * dx + dz * dz)
        if length < 1:
            angle = index * 2.4
            dx, dz, length = math.cos(angle), math.sin(angle), 1.0
        push = span * 0.45 * amount
        offsets[part["id"]] = (dx / length * push, dy * 0.6 * amount, dz / length * push)
    return offsets


def volume_cm3(part: dict[str, Any]) -> float:
    total = 0.0
    for s in part["shapes"]:
        if s["type"] == "plate":
            area = abs(_area(s["outline"])) - sum(math.pi * h[2] ** 2 for h in s["holes"]) - sum(abs(_area(c)) for c in s["cuts"])
            total += max(0.0, area) * s["t"]
        elif s["type"] == "box":
            total += s["size"][0] * s["size"][1] * s["size"][2]
        elif s["type"] == "cup":
            total += math.pi * (s["r"] ** 2 - (s["r"] - s["wall"]) ** 2) * s["h"] + math.pi * s["r"] ** 2 * 2
        elif s["type"] == "sphere":
            total += 4.0 / 3.0 * math.pi * s["r"] ** 3
        elif s["type"] == "cone":
            total += math.pi * s["h"] * (s["r"] ** 2 + s["r"] * s["r2"] + s["r2"] ** 2) / 3.0
        elif s["type"] == "wedge":
            total += s["size"][0] * s["size"][1] * s["size"][2] / 2.0
        elif s["type"] == "tube":
            total += math.pi * (s["r"] ** 2 - (s["r"] - s["wall"]) ** 2) * s["h"]
        elif s["type"] == "line":
            total += math.pi * s["r"] ** 2 * math.dist(s["from"], s["to"])
        else:
            total += math.pi * s["r"] ** 2 * s["h"]
    return total / 1000.0


def filament_grams(part: dict[str, Any], infill: float = 0.25) -> float:
    """Rough PLA weight: walls are solid, the inside is ~25% filled."""
    volume = volume_cm3(part)
    return volume * PLA_DENSITY * min(1.0, infill + 0.25)


def size_text(part: dict[str, Any]) -> str:
    """Width x depth x height, the way people say it."""
    low, high = part_bounds(part)
    return " x ".join(f"{high[i] - low[i]:.0f}" for i in (0, 2, 1)) + " mm"


# ---------------------------------------------------------------- checks

def fit_checks(parts: list[dict[str, Any]], bed: tuple[float, float, float] = DEFAULT_BED) -> list[tuple[bool, str]]:
    """(ok, message) rows. Parts touching is fine; parts sunk into each other are flagged."""
    rows: list[tuple[bool, str]] = []
    if not parts:
        return [(False, "No parts yet. Say \"design it\" or add a part.")]
    bounds = {p["id"]: part_bounds(p) for p in parts}
    clashes = 0
    printed = [p for p in parts if p["kind"] == "print"]  # bought parts (bands, motors) are only stand-ins
    for i, a in enumerate(printed):
        for b in printed[i + 1:]:
            if _meant_to_fit(a, b):
                continue
            worst = 0.0
            for sa in a["shapes"]:  # shape by shape, so an L-shaped part isn't treated as one big box
                al, ah = shape_bounds(sa)
                for sb in b["shapes"]:
                    bl, bh = shape_bounds(sb)
                    depth = min(min(ah[k], bh[k]) - max(al[k], bl[k]) for k in range(3))
                    worst = max(worst, depth)
            if worst > 1.0:
                clashes += 1
                rows.append((False, f"{a['name']} and {b['name']} overlap by {worst:.0f} mm"))
    if not clashes:
        rows.append((True, "No parts clash"))
    big = []
    for part in parts:
        if part["kind"] != "print":
            continue
        low, high = bounds[part["id"]]
        size = sorted(high[k] - low[k] for k in range(3))
        if size[2] > max(bed) or size[1] > sorted(bed)[1]:
            big.append(part["name"])
        thin = [s for s in part["shapes"] if s["type"] == "box" and min(s["size"]) < MIN_WALL]
        thin += [s for s in part["shapes"] if s["type"] == "cup" and s["wall"] < MIN_WALL]
        if thin:
            rows.append((False, f"{part['name']} has a wall thinner than {MIN_WALL} mm"))
    rows.append((not big, "Every printed part fits the printer bed" if not big else "Too big for the bed: " + ", ".join(big)))
    return rows


def _meant_to_fit(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """A pin or axle going through something is meant to overlap."""
    words = ("axle", "pin", "rod", "shaft", "screw", "bolt", "peg", "dowel", "motor", "bearing", "strut", "brace", "link", "line")
    if any(s["type"] == "line" for s in a["shapes"] + b["shapes"]):
        return True  # a strut is meant to join the parts it touches
    return any(w in (a["name"] + " " + b["name"]).lower() for w in words)


def checks_passed(rows: list[tuple[bool, str]]) -> bool:
    return bool(rows) and all(ok for ok, _ in rows)


# ---------------------------------------------------------------- STL

def _triangles(part: dict[str, Any]):
    for shape in part["shapes"]:
        for face in shape_faces(shape):
            for i in range(1, len(face) - 1):
                yield face[0], face[i], face[i + 1]


def write_stl(part: dict[str, Any], path: Path) -> Path:
    """Binary STL (what slicers like Cura / PrusaSlicer / Bambu Studio open). Y-up becomes Z-up."""
    tris = list(_triangles(part))
    low, _ = part_bounds(part)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"Silva STL".ljust(80, b" "))
        handle.write(struct.pack("<I", len(tris)))
        for a, b, c in tris:
            pts = [(p[0] - low[0], -(p[2]), p[1] - low[1]) for p in (a, b, c)]  # x, -z, y  (keeps winding)
            u = [pts[1][k] - pts[0][k] for k in range(3)]
            v = [pts[2][k] - pts[0][k] for k in range(3)]
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            length = math.sqrt(sum(x * x for x in n)) or 1.0
            handle.write(struct.pack("<3f", *(x / length for x in n)))
            for p in pts:
                handle.write(struct.pack("<3f", *p))
            handle.write(b"\0\0")
    return path


def export_parts(parts: list[dict[str, Any]], folder: Path) -> list[Path]:
    out = []
    for index, part in enumerate(parts, 1):
        if part["kind"] != "print":
            continue
        name = re.sub(r"[^A-Za-z0-9 _-]+", "", part["name"]).strip().replace(" ", "_") or f"part{index}"
        qty = f"_x{part['qty']}" if part["qty"] > 1 else ""
        out.append(write_stl(part, folder / f"{index:02d}_{name}{qty}.stl"))
    return out


# ---------------------------------------------------------------- spoken changes

_NUM = r"(\d+(?:\.\d+)?)"
_GROW = {"wider": (0, 1), "narrower": (0, -1), "thinner": (None, -1), "thicker": (None, 1), "taller": (1, 1),
         "higher": (1, 1), "shorter": (1, -1), "lower": (1, -1), "longer": (2, 1), "deeper": (2, 1),
         "bigger": ("all", 1), "larger": ("all", 1), "smaller": ("all", -1)}
_SET = {"wide": 0, "width": 0, "tall": 1, "high": 1, "height": 1, "thick": None, "thickness": None,
        "long": 2, "deep": 2, "length": 2, "depth": 2}


def find_part(parts: list[dict[str, Any]], spoken: str) -> dict[str, Any] | None:
    text = " " + re.sub(r"[^a-z0-9 ]", " ", spoken.lower()) + " "
    number = re.search(r"\bpart (\d+)\b", text)
    if number and 1 <= int(number.group(1)) <= len(parts):
        return parts[int(number.group(1)) - 1]
    best, score = None, 0
    for part in parts:
        words = [w for w in re.findall(r"[a-z0-9]+", part["name"].lower()) if len(w) > 2]
        hits = sum(1 for w in words if f" {w} " in text or f" {w}s " in text or (w.endswith("s") and f" {w[:-1]} " in text))
        if hits > score:
            best, score = part, hits
    return best


def _scale_part(part: dict[str, Any], axis, factor: float = 1.0, delta: float = 0.0) -> None:
    """axis: 0 width, 1 height, 2 depth, None thickness, "all" everything."""
    along = {0: "x", 1: "y", 2: "z"}

    def grow(value: float, low: float = 0.5) -> float:
        return max(low, value * factor + delta)

    for shape in part["shapes"]:
        if shape["type"] == "sphere":
            shape["r"] = max(0.5, shape["r"] * factor + delta / 2)
            continue
        if shape["type"] == "line":
            if axis is None:
                shape["r"] = max(0.4, shape["r"] * factor + delta / 2)
            else:
                a, b = shape["from"], shape["to"]
                length = math.dist(a, b) or 1.0
                new = max(2.0, length * factor + delta)
                shape["to"] = [a[k] + (b[k] - a[k]) * new / length for k in range(3)]
                if axis == "all":
                    shape["r"] = max(0.4, shape["r"] * factor)
            continue
        if shape["type"] == "cone":
            if axis in (1, "all"):
                shape["h"] = grow(shape["h"])
            if axis in (0, 2, None, "all"):
                shape["r"] = max(0.5, shape["r"] * factor + delta / 2)
                shape["r2"] = max(0.0, shape["r2"] * factor + (delta / 2 if shape["r2"] else 0))
            continue
        if shape["type"] == "tube":
            if axis is None:
                shape["wall"] = max(0.6, min(shape["r"] - 0.4, shape["wall"] * factor + delta))
            elif axis == "all" or along[axis] == shape["axis"]:
                shape["h"] = grow(shape["h"])
                if axis == "all":
                    shape["r"] = max(shape["wall"] + 0.4, shape["r"] * factor)
            else:
                shape["r"] = max(shape["wall"] + 0.4, shape["r"] * factor + delta / 2)
            continue
        if shape["type"] in ("box", "wedge"):
            if axis == "all":
                keys = [0, 1, 2]
            elif axis is None:
                keys = [min(range(3), key=lambda k: shape["size"][k])]
            else:
                keys = [axis]
            for k in keys:
                shape["size"][k] = grow(shape["size"][k], 0.8)
        elif shape["type"] == "cup":
            if axis is None:
                shape["wall"] = max(0.8, min(shape["r"] - 0.5, shape["wall"] * factor + delta))
            if axis in (1, "all"):
                shape["h"] = grow(shape["h"])
            if axis in (0, 2, "all"):
                shape["r"] = max(shape["wall"] + 0.5, shape["r"] * factor + delta / 2)
        else:
            if axis == "all":
                shape["r"], shape["h"] = max(0.5, shape["r"] * factor + delta / 2), grow(shape["h"])
            elif axis is not None and along[axis] == shape["axis"]:
                shape["h"] = grow(shape["h"])
            else:
                shape["r"] = max(0.5, shape["r"] * factor + delta / 2)


def part_place(part: dict[str, Any]) -> tuple[float, float, float]:
    """Where a part sits: middle left/right, bottom, middle front/back (mm)."""
    low, high = part_bounds(part)
    return (low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2


def part_size(part: dict[str, Any]) -> tuple[float, float, float]:
    """Width, height, depth (mm)."""
    low, high = part_bounds(part)
    return high[0] - low[0], high[1] - low[1], high[2] - low[2]


def set_part(part: dict[str, Any], *, size: tuple | None = None, place: tuple | None = None) -> list[str]:
    """Your own edit from the design page. size = (width, height, depth), place = (x, y, z); None keeps one.
    Returns what changed, in words."""
    done = []
    names = ("width", "height", "depth")
    if size:
        for axis, value in enumerate(size):
            if value is None:
                continue
            value = max(0.8, min(2000.0, float(value)))
            current = part_size(part)[axis]
            if current > 0 and abs(value - current) > 0.05:
                old_place = part_place(part)
                _scale_part(part, axis, factor=value / current)
                _move(part, [old_place[k] - part_place(part)[k] for k in range(3)])  # grow in place
                done.append(f"{names[axis]} {value:.0f} mm")
    if place:
        now = part_place(part)
        shift = [0.0 if place[k] is None else float(place[k]) - now[k] for k in range(3)]
        if any(abs(v) > 0.05 for v in shift):
            _move(part, shift)
            done.append("moved")
    return done


def _move(part: dict[str, Any], shift) -> None:
    for shape in part["shapes"]:
        shape["pos"] = [shape["pos"][k] + shift[k] for k in range(3)]
        if shape["type"] == "line":
            shape["from"] = [shape["from"][k] + shift[k] for k in range(3)]
            shape["to"] = [shape["to"][k] + shift[k] for k in range(3)]


def revise(parts: list[dict[str, Any]], spoken: str) -> tuple[bool, str]:
    """Simple design changes without any AI. Returns (changed, what happened)."""
    text = spoken.lower().strip()
    part = find_part(parts, text)
    # "remove the cup", "delete part 3"
    if re.search(r"\b(remove|delete|take out|get rid of)\b", text):
        if part is None:
            return False, "Which part should I remove?"
        parts.remove(part)
        return True, f"Removed {part['name']}"
    if re.search(r"\b(add|another|duplicate|copy)\b.*\b(one more|another|copy|duplicate)\b|\bone more\b", text) and part:
        part["qty"] = min(99, part["qty"] + 1)
        return True, f"{part['name']}: now {part['qty']}"
    # "make the base 120 mm wide" / "set the lever length to 90"
    for word, axis in _SET.items():
        found = re.search(rf"\b{word}\b\D{{0,12}}{_NUM}|{_NUM}\s*(?:mm|millimet\w*)?\s*{word}\b", text)
        if found and part is not None:
            value = float(found.group(1) or found.group(2))
            if re.search(r"\b(cm|centimet\w*)\b", text):
                value *= 10
            if re.search(r"\b(inch|inches|in)\b", text):
                value *= 25.4
            low, high = part_bounds(part)
            current = (high[axis] - low[axis]) if axis is not None else min(high[k] - low[k] for k in range(3))
            if current > 0:
                _scale_part(part, axis, factor=value / current)
            return True, f"{part['name']}: {word} set to {value:.0f} mm"
    for word, (axis, sign) in _GROW.items():
        if re.search(rf"\b{word}\b", text):
            if part is None:
                return False, "Which part should I change?"
            amount = re.search(rf"\bby {_NUM}\s*(%|percent|mm|millimet\w*|cm|centimet\w*)?", text)
            if amount and amount.group(2) and amount.group(2).startswith(("%", "percent")):
                _scale_part(part, axis, factor=1 + sign * float(amount.group(1)) / 100)
            elif amount:
                mm = float(amount.group(1)) * (10 if (amount.group(2) or "").startswith(("cm", "centi")) else 1)
                _scale_part(part, axis, delta=sign * mm)
            else:
                _scale_part(part, axis, factor=1 + sign * 0.2)
            return True, f"{part['name']} made {word}"
    if re.search(r"\b(clearance|looser|loose|tighter|tight)\b", text):
        holes = [p for p in parts if re.search(r"axle|pin|rod|shaft|peg", p["name"].lower())]
        if not holes:
            return False, "There's no pin or axle to change the clearance on."
        sign = -1 if re.search(r"\b(tighter|tight|less clearance|decrease)\b", text) else 1
        for pin in holes:
            for shape in pin["shapes"]:
                if shape["type"] != "box":
                    shape["r"] = max(0.5, shape["r"] - sign * 0.1)
        return True, f"Clearance {'increased' if sign > 0 else 'reduced'} by 0.2 mm around {', '.join(p['name'] for p in holes)}"
    return False, ""


_SHAPE_WORDS = [
    ("line", r"\b(line|strut|brace|link|connector|wire)s?\b"),
    ("sphere", r"\b(ball|sphere|orb|marble|knob)s?\b"),
    ("cone", r"\b(cone|spike|point|funnel|nose ?cone)s?\b"),
    ("wedge", r"\b(ramp|wedge|slope|incline)s?\b"),
    ("tube", r"\b(tube|pipe|ring|sleeve|bushing|spacer|hollow cylinder)s?\b"),
    ("cup", r"\b(cup|bowl|bucket|basket)s?\b"),
    ("cylinder", r"\b(rod|axle|pin|shaft|dowel|peg|cylinder|wheel|disc|disk|post|column|pillar|leg)s?\b"),
    ("box", r"\b(box|block|plate|base|board|wall|panel|platform|cube|brick|beam|bar|arm|lever|bracket|shelf|stand|frame|lid)s?\b"),
]
_UNIT = r"(mm|millimet\w*|cm|centimet\w*|inch(?:es)?|in|\")?"


def _to_mm(value: str, unit: str | None) -> float:
    unit = (unit or "mm").lower()
    return float(value) * (10 if unit.startswith(("cm", "centi")) else 25.4 if unit.startswith(("in", '"')) else 1)


def _dims(text: str) -> dict:
    """Sizes said in a sentence: "60 by 40 by 5", "50 mm wide", "20 tall", "10 mm across", "radius 8"."""
    out: dict = {}
    by = re.search(rf"(\d+(?:\.\d+)?)\s*{_UNIT}\s*(?:by|x|\*)\s*(\d+(?:\.\d+)?)\s*{_UNIT}(?:\s*(?:by|x|\*)\s*(\d+(?:\.\d+)?)\s*{_UNIT})?", text)
    if by:
        nums = [_to_mm(by.group(1), by.group(2) or by.group(4) or by.group(6)), _to_mm(by.group(3), by.group(4) or by.group(6))]
        if by.group(5):
            nums.append(_to_mm(by.group(5), by.group(6)))
        out["by"] = nums
    words = {"wide": "w", "width": "w", "long": "l", "length": "l", "tall": "h", "high": "h", "height": "h", "thick": "t",
             "thickness": "t", "deep": "d", "depth": "d", "across": "dia", "diameter": "dia", "round": "dia", "big": "dia"}
    for word, key in words.items():
        m = re.search(rf"(\d+(?:\.\d+)?)\s*{_UNIT}\s*{word}\b", text) or re.search(rf"\b{word}\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*{_UNIT}", text)
        if m and key not in out:
            out[key] = _to_mm(m.group(1), m.group(2))
    m = re.search(rf"\bradius\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*{_UNIT}|(\d+(?:\.\d+)?)\s*{_UNIT}\s*radius", text)
    if m:
        out["dia"] = 2 * _to_mm(m.group(1) or m.group(3), m.group(2) or m.group(4))
    lone = re.search(rf"\b(?:a|an)\s+(\d+(?:\.\d+)?)\s*{_UNIT}\s+(?:ball|sphere|marble|cone|tube|pipe|rod|wheel|disc|cup)", text)
    if lone and "dia" not in out:
        out["dia"] = _to_mm(lone.group(1), lone.group(2))
    return out


_RELATIONS = [  # most specific first ("on the left of" is "left", not "on top")
    ("end", r"\b(?:at|on) the (?:end|tip) of\s+(?:the\s+)?"),
    ("front", r"\b(?:in front of|ahead of)\s+(?:the\s+)?"),
    ("behind", r"\b(?:behind|at the back of|in back of)\s+(?:the\s+)?"),
    ("left", r"\b(?:to the left of|left of|on the left of|on the left side of)\s+(?:the\s+)?"),
    ("right", r"\b(?:next to|beside|to the right of|right of|on the right of|on the right side of)\s+(?:the\s+)?"),
    ("under", r"\b(?:under|underneath|below|beneath)\s+(?:the\s+)?"),
    ("top", r"\b(?:on top of|on|onto|above|over|sitting on)\s+(?:the\s+)?"),
    ("inside", r"\b(?:inside|within|in)\s+(?:the\s+)?"),
]


_REL_WORDS = {"top": "on top of", "under": "under", "right": "next to", "left": "to the left of", "front": "in front of",
              "behind": "behind", "end": "at the end of", "inside": "inside"}


def _relation(parts: list[dict[str, Any]], text: str):
    for kind, pattern in _RELATIONS:
        for m in re.finditer(pattern, text):
            target = find_part(parts, text[m.end():m.end() + 40])
            if target is not None:
                return kind, target
    return None, None


def _place(shape: dict, kind: str | None, target: dict | None, parts: list[dict[str, Any]]) -> None:
    """Move a new shape so it sits where it was asked (touching, not inside)."""
    part = {"shapes": [shape]}
    lo, hi = part_bounds(part)
    size = [hi[k] - lo[k] for k in range(3)]

    def put(x, y, z):  # x/z centre, y bottom
        cx, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
        _move(part, (x - cx, y - lo[1], z - cz))

    if target is not None and kind:
        tlo, thi = part_bounds(target)
        tx, tz = (tlo[0] + thi[0]) / 2, (tlo[2] + thi[2]) / 2
        if kind == "top":
            put(tx, thi[1], tz)
        elif kind == "under":
            put(tx, tlo[1] - size[1], tz)
        elif kind == "right":
            put(thi[0] + 5 + size[0] / 2, tlo[1], tz)
        elif kind == "left":
            put(tlo[0] - 5 - size[0] / 2, tlo[1], tz)
        elif kind == "front":
            put(tx, tlo[1], thi[2] + 5 + size[2] / 2)
        elif kind == "behind":
            put(tx, tlo[1], tlo[2] - 5 - size[2] / 2)
        elif kind == "end":
            put(thi[0] - size[0] / 2, thi[1], tz)
        elif kind == "inside":
            put(tx, tlo[1] + 1, tz)
        return
    if parts:
        low, high = design_bounds(parts)
        put(high[0] + 15 + size[0] / 2, low[1], (low[2] + high[2]) / 2)  # next to the others, on the floor
    else:
        put(0.0, 0.0, 0.0)


def add_part_from_words(parts: list[dict[str, Any]], spoken: str) -> dict[str, Any] | None:
    """Make a part from a sentence, in any of the shapes, placed where it was asked. Examples:
      "add a base 120 by 80 by 6"            "put a 40 mm ball on top of the base"
      "add a cone 30 wide 50 tall next to the ball"   "add a ramp 100 long 40 wide 30 tall"
      "add a tube 20 across 60 long"           "draw a line from the base to the cup 4 mm thick"
      "add a rod called axle 8 across 90 long behind the base"   "add a wheel 60 across 10 thick"
    """
    text = " " + spoken.lower().replace(",", " ") + " "
    name_m = re.search(r"\b(?:called|named)\s+(?:a |an |the )?([a-z][a-z0-9 -]{0,40}?)(?=\s+(?:\d|on|under|next|beside|in|at|behind|left|right|to|from|that|with|which)\b|\s*$)", text)
    # the shape comes from the words before "called"/where it goes ("...on top of the post" isn't a post)
    cut = len(text)
    for _kind, pattern in _RELATIONS + [("", r"\b(?:called|named|from|connect)\b")]:
        m = re.search(pattern, text)
        if m and m.start() > 4:
            cut = min(cut, m.start())
    head = text[:cut]
    kind = next((k for k, pattern in _SHAPE_WORDS if re.search(pattern, head)), None) or \
        next((k for k, pattern in _SHAPE_WORDS if re.search(pattern, text)), "box")
    source = head if re.search(dict(_SHAPE_WORDS)[kind], head) else text
    word = re.search(dict(_SHAPE_WORDS)[kind], source).group(1) if re.search(dict(_SHAPE_WORDS)[kind], source) else "block"
    d = _dims(text)
    # a line/strut between two parts: "from the base to the cup", "connect the base and the cup"
    if kind == "line" or re.search(r"\bconnect\b|\bfrom the .+ to the\b", text):
        ends = re.search(r"\bfrom\s+(?:the\s+)?(.+?)\s+to\s+(?:the\s+)?(.+?)(?:\s+\d|\s+with|\s+that|\s*$)", text) or \
            re.search(r"\bconnect\s+(?:the\s+)?(.+?)\s+(?:to|and|with)\s+(?:the\s+)?(.+?)(?:\s+\d|\s+with|\s*$)", text)
        a = find_part(parts, ends.group(1)) if ends else None
        b = find_part(parts, ends.group(2)) if ends else None
        thick = d.get("t") or d.get("dia") or 4.0
        if a is not None and b is not None and a is not b:
            (alo, ahi), (blo, bhi) = part_bounds(a), part_bounds(b)
            start = [(alo[0] + ahi[0]) / 2, ahi[1] - thick / 2, (alo[2] + ahi[2]) / 2]
            end = [(blo[0] + bhi[0]) / 2, (blo[1] + bhi[1]) / 2, (blo[2] + bhi[2]) / 2]
            shape = {"type": "line", "from": start, "to": end, "r": thick / 2}
            part = clean_part({"name": (name_m.group(1).strip().title() if name_m else f"{a['name']} to {b['name']} strut"),
                               "shapes": [shape], "id": f"p{len(parts) + 1}-{int(abs(hash(text)) % 9999)}",
                               "desc": f"A {thick:g} mm strut from {a['name']} to {b['name']}."}, len(parts))
            parts.append(part)
            return part
        kind = "line"
        length = d.get("l") or (d["by"][0] if "by" in d else 60.0)
        shape = {"type": "line", "from": [0, thick / 2, 0], "to": [length, thick / 2, 0], "r": thick / 2}
    elif kind == "sphere":
        dia = d.get("dia") or d.get("w") or (d["by"][0] if "by" in d else 30.0)
        shape = {"type": "sphere", "r": dia / 2, "pos": [0, 0, 0]}
    elif kind == "cone":
        dia = d.get("dia") or d.get("w") or 30.0
        top = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm\s*)?(?:at the top|top)\b", text)
        shape = {"type": "cone", "r": dia / 2, "r2": float(top.group(1)) / 2 if top else 0.0, "h": d.get("h") or d.get("l") or dia * 1.2, "pos": [0, 0, 0]}
    elif kind == "wedge":
        w, h, dd = (d["by"] + [20.0, 20.0])[:3] if "by" in d else (d.get("l") or 80.0, d.get("h") or 25.0, d.get("w") or 40.0)
        if "by" in d and len(d["by"]) == 3:
            w, dd, h = d["by"]
        shape = {"type": "wedge", "size": [w, h, dd], "pos": [0, 0, 0]}
    elif kind in ("tube", "cylinder", "cup"):
        dia = d.get("dia") or d.get("w") or (d["by"][0] if "by" in d else (60.0 if word in ("wheel", "disc", "disk") else 10.0))
        length = d.get("l") or d.get("h") or d.get("t") or (d["by"][1] if "by" in d and len(d["by"]) > 1 else
                                                           (8.0 if word in ("wheel", "disc", "disk") else 60.0))
        if kind == "cup":
            shape = {"type": "cup", "r": dia / 2, "h": d.get("h") or dia * 0.6, "wall": d.get("t") or 2.0, "pos": [0, 0, 0]}
        else:
            upright = word in ("post", "column", "pillar", "leg") or bool(re.search(r"\b(standing|upright|vertical)\b", text))
            axis = "y" if upright else ("z" if word in ("wheel", "disc", "disk") else "x")
            shape = {"type": kind, "r": dia / 2, "h": length, "axis": axis, "pos": [0, 0, 0]}
            if kind == "tube":
                shape["wall"] = min(dia / 2 - 0.4, 2.0 if not d.get("t") else d["t"])
    else:
        if "by" in d:
            nums = (d["by"] + [10.0, 10.0])[:3]
            w, dd, h = nums if len(d["by"]) == 3 else (nums[0], nums[1], d.get("h") or d.get("t") or 10.0)
        else:
            w = d.get("w") or d.get("l") or (120.0 if word in ("base", "platform", "plate", "board") else 40.0)
            dd = d.get("d") or (80.0 if word in ("base", "platform", "plate", "board") else (d.get("w") and d.get("l") and d["w"]) or 20.0)
            h = d.get("h") or d.get("t") or (6.0 if word in ("base", "platform", "plate", "board", "lid", "panel", "shelf") else 20.0)
        if word in ("wall", "panel") and "by" not in d:
            w, dd, h = d.get("l") or d.get("w") or 80.0, d.get("t") or 4.0, d.get("h") or 60.0
        shape = {"type": "box", "size": [w, h, dd], "pos": [0, 0, 0]}
    shape = clean_shape(shape)
    rel, target = _relation(parts, text)
    _place(shape, rel, target, parts)
    name = name_m.group(1).strip().title() if name_m else word.title()
    if any(p["name"].lower() == name.lower() for p in parts):
        name = f"{name} {sum(1 for p in parts if p['name'].lower().startswith(name.lower())) + 1}"
    part = clean_part({"name": name, "kind": "buy" if re.search(r"\b(buy|bought|purchase|metal|steel|nail|bolt|screw)\b", text) else "print",
                       "shapes": [shape], "id": f"p{len(parts) + 1}-{int(abs(hash(text)) % 9999)}",
                       "desc": f"{word.title()} {size_text({'shapes': [shape]})}" + (f", {_REL_WORDS.get(rel, rel)} the {target['name']}" if target else "") + "."},
                      len(parts))
    parts.append(part)
    return part


def mount_wheels(parts: list[dict[str, Any]], wheels: list[dict[str, Any]]) -> str:
    """Put 2 or 4 new wheels on the sides of the base/chassis (front and back corners), lifting the body so
    the wheels touch the ground and the axles line up with the middle of the base. Returns where they went."""
    body = [p for p in parts if p not in wheels]
    if not body or len(wheels) not in (2, 4):
        return ""
    floor = min(part_bounds(p)[0][1] for p in body)
    base = max((p for p in body if part_bounds(p)[0][1] <= floor + 1.0),
               key=lambda p: part_size(p)[0] * part_size(p)[2], default=None)
    if base is None:
        return ""
    radius = max(s.get("r", 0) for s in wheels[0]["shapes"])
    blo, bhi = part_bounds(base)
    lift = radius - ((blo[1] + bhi[1]) / 2 - floor)
    if lift > 0:
        for p in body:
            _move(p, (0.0, lift, 0.0))
        blo, bhi = part_bounds(base)
    axle_y = (blo[1] + bhi[1]) / 2
    length = bhi[0] - blo[0]
    xs = [blo[0] + length * 0.18, bhi[0] - length * 0.18] if len(wheels) == 4 else [(blo[0] + bhi[0]) / 2]
    spots = [(x, side) for x in xs for side in (-1, 1)]
    for wheel, (x, side) in zip(wheels, spots):
        for shape in wheel["shapes"]:
            shape["axis"] = "z"
        lo, hi = part_bounds(wheel)
        thick = hi[2] - lo[2]
        z = (bhi[2] + 2 if side > 0 else blo[2] - 2 - thick)
        _move(wheel, (x - (lo[0] + hi[0]) / 2, axle_y - (lo[1] + hi[1]) / 2, z - lo[2]))
    return f"on the sides of the {base['name']}"



# ---------------------------------------------------------------- plates: a 2D sketch, cut out and made thick
# {"type": "plate", "outline": [[u, v], ...] (mm, the sketch), "holes": [[u, v, r], ...], "cuts": [[[u, v], ...], ...]
#  (pockets: windows cut right through), "t": thickness, "plane": "xy" (standing up, thickness to the front)
#  | "xz" (lying flat) | "yz" (standing sideways), "pos": [x, y, z] (where the sketch's 0,0 goes)}
# Like a sketch + extrude in a CAD program. Laser cut, CNC or 3D print it.

def clean_plate(shape: dict[str, Any], pos: list[float]) -> dict[str, Any] | None:
    try:
        outline = [[_num(p[0], 0.0, -3000, 3000), _num(p[1], 0.0, -3000, 3000)] for p in shape.get("outline") or []]
    except (TypeError, IndexError):
        return None
    if len(outline) < 3:
        return None
    if _area(outline) < 0:
        outline.reverse()  # always counter-clockwise
    holes = []
    for h in shape.get("holes") or []:
        try:
            holes.append([float(h[0]), float(h[1]), _num(h[2], 2.0, 0.3, 500)])
        except (TypeError, IndexError, ValueError):
            continue
    cuts = []
    for c in shape.get("cuts") or []:
        try:
            cut = [[float(p[0]), float(p[1])] for p in c]
        except (TypeError, IndexError, ValueError):
            continue
        if len(cut) >= 3:
            if _area(cut) > 0:
                cut.reverse()  # holes go clockwise
            cuts.append(cut)
    plane = str(shape.get("plane") or "xy").lower()
    return {"type": "plate", "outline": outline, "holes": holes, "cuts": cuts, "t": _num(shape.get("t"), 4.0, 0.3, 300),
            "plane": plane if plane in ("xy", "xz", "yz") else "xy", "pos": pos}


def _area(poly) -> float:
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))


def _plate_point(shape, u: float, v: float, w: float, pos) -> Vec:
    plane = shape.get("plane", "xy")
    if plane == "xz":
        return (pos[0] + u, pos[1] + w, pos[2] + v)
    if plane == "yz":
        return (pos[0] + w, pos[1] + v, pos[2] + u)
    return (pos[0] + u, pos[1] + v, pos[2] + w)


def circle_points(x: float, y: float, r: float, n: int = 0) -> list[list[float]]:
    """A hole as a clockwise polygon."""
    n = n or max(10, min(40, int(r * 2.2)))
    return [[x + r * math.cos(-2 * math.pi * k / n), y + r * math.sin(-2 * math.pi * k / n)] for k in range(n)]


def plate_loops(shape: dict[str, Any]) -> list[list[list[float]]]:
    """The outline (counter-clockwise) and every hole and pocket (clockwise)."""
    return [shape["outline"]] + [circle_points(*h) for h in shape["holes"]] + list(shape["cuts"])


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _seg_hit(p1, p2, q1, q2) -> bool:
    d1, d2, d3, d4 = _cross(q1, q2, p1), _cross(q1, q2, p2), _cross(p1, p2, q1), _cross(p1, p2, q2)
    return (d1 > 1e-9) != (d2 > 1e-9) and (d3 > 1e-9) != (d4 > 1e-9) and abs(d1) > 1e-9 and abs(d2) > 1e-9


def _merge_holes(outer: list, holes: list[list]) -> list:
    """One polygon with a thin cut to each hole (so it can be split into triangles)."""
    poly = [tuple(p) for p in outer]
    rest = [[tuple(p) for p in h] for h in holes]
    for hole in sorted(rest, key=lambda h: -max(p[0] for p in h)):
        hi = max(range(len(hole)), key=lambda i: hole[i][0])
        hp = hole[hi]
        others = [h for h in rest if h is not hole]
        best, best_d = None, 1e18
        for k, v in enumerate(poly):
            d = (v[0] - hp[0]) ** 2 + (v[1] - hp[1]) ** 2
            if d >= best_d:
                continue
            blocked = False
            for loop in [poly, hole] + others:
                for i in range(len(loop)):
                    a, b = loop[i], loop[(i + 1) % len(loop)]
                    if v in (a, b) or hp in (a, b):
                        continue
                    if _seg_hit(hp, v, a, b):
                        blocked = True
                        break
                if blocked:
                    break
            if not blocked:
                best, best_d = k, d
        if best is None:
            best = min(range(len(poly)), key=lambda k: (poly[k][0] - hp[0]) ** 2 + (poly[k][1] - hp[1]) ** 2)
        ring = hole[hi:] + hole[:hi + 1]
        poly = poly[:best + 1] + ring + [poly[best]] + poly[best + 1:]
    return poly


def triangulate(outer: list, holes: list[list] | None = None) -> list[tuple]:
    """Split a sketch (outline + holes) into triangles (ear clipping). Returns [(a, b, c)] of (u, v) points."""
    poly = _merge_holes(outer, holes or [])
    idx = list(range(len(poly)))
    tris = []
    guard = 0
    while len(idx) > 3 and guard < 20000:
        guard += 1
        found = False
        n = len(idx)
        for k in range(n):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % n]
            a, b, c = poly[i0], poly[i1], poly[i2]
            if _cross(a, b, c) <= 1e-9:
                continue  # not a convex corner
            inside = False
            for j in idx:
                p = poly[j]
                if p in (a, b, c):
                    continue
                if _cross(a, b, p) >= -1e-9 and _cross(b, c, p) >= -1e-9 and _cross(c, a, p) >= -1e-9:
                    inside = True
                    break
            if inside:
                continue
            tris.append((a, b, c))
            idx.pop(k)
            found = True
            break
        if not found:  # a leftover sliver: fan it so nothing is missing
            for k in range(1, len(idx) - 1):
                tris.append((poly[idx[0]], poly[idx[k]], poly[idx[k + 1]]))
            idx = []
            break
    if len(idx) == 3:
        tris.append(tuple(poly[i] for i in idx))
    return [t for t in tris if abs(_cross(*t)) > 1e-9]


def plate_faces(shape: dict[str, Any], pos) -> list[list[Vec]]:
    t = shape["t"]
    loops = plate_loops(shape)
    key = (id(shape), tuple(map(tuple, shape["outline"]))[:4], len(loops))
    tris = _TRI_CACHE.get(key)
    if tris is None:
        tris = triangulate(loops[0], loops[1:])
        _TRI_CACHE.clear() if len(_TRI_CACHE) > 200 else None
        _TRI_CACHE[key] = tris
    flip = shape.get("plane") in ("xz", "yz")  # those planes mirror the sketch, so faces turn the other way
    faces: list[list[Vec]] = []
    for a, b, c in tris:
        front = [_plate_point(shape, p[0], p[1], t, pos) for p in (a, b, c)]
        back = [_plate_point(shape, p[0], p[1], 0.0, pos) for p in (c, b, a)]
        faces += [front[::-1], back[::-1]] if flip else [front, back]
    for loop in loops:
        for i in range(len(loop)):
            p, q = loop[i], loop[(i + 1) % len(loop)]
            quad = [_plate_point(shape, p[0], p[1], 0.0, pos), _plate_point(shape, q[0], q[1], 0.0, pos),
                    _plate_point(shape, q[0], q[1], t, pos), _plate_point(shape, p[0], p[1], t, pos)]
            faces.append(quad[::-1] if flip else quad)
    return faces


_TRI_CACHE: dict = {}


def plate_edges(shape: dict[str, Any], pos=None) -> list[tuple[Vec, Vec]]:
    """The lines a drawing shows: every loop on both faces, and the corners between them."""
    pos = pos or shape["pos"]
    t = shape["t"]
    out = []
    for loop in plate_loops(shape):
        n = len(loop)
        for i in range(n):
            p, q = loop[i], loop[(i + 1) % n]
            for w in (0.0, t):
                out.append((_plate_point(shape, p[0], p[1], w, pos), _plate_point(shape, q[0], q[1], w, pos)))
            r = loop[i - 1]
            a1 = math.atan2(p[1] - r[1], p[0] - r[0])
            a2 = math.atan2(q[1] - p[1], q[0] - p[0])
            turn = abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
            if turn > math.radians(35):  # a real corner (not a point on a curve)
                out.append((_plate_point(shape, p[0], p[1], 0.0, pos), _plate_point(shape, p[0], p[1], t, pos)))
    return out


def round_corners(poly: list, radius: float, steps: int = 5) -> list[list[float]]:
    """Rounded (filleted) corners, like the sketch fillet tool. The radius shrinks where edges are short."""
    n = len(poly)
    if radius <= 0 or n < 3:
        return [list(p) for p in poly]
    out = []
    for i in range(n):
        a, b, c = poly[i - 1], poly[i], poly[(i + 1) % n]
        v1 = (a[0] - b[0], a[1] - b[1])
        v2 = (c[0] - b[0], c[1] - b[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        u1, u2 = (v1[0] / l1, v1[1] / l1), (v2[0] / l2, v2[1] / l2)
        cosang = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
        ang = math.acos(cosang)
        if ang > math.radians(175) or ang < math.radians(3):
            out.append([b[0], b[1]])
            continue
        tan_len = min(radius / math.tan(ang / 2), 0.45 * l1, 0.45 * l2)
        r = tan_len * math.tan(ang / 2)
        p1 = (b[0] + u1[0] * tan_len, b[1] + u1[1] * tan_len)
        p2 = (b[0] + u2[0] * tan_len, b[1] + u2[1] * tan_len)
        bis = (u1[0] + u2[0], u1[1] + u2[1])
        bl = math.hypot(*bis) or 1.0
        dist = r / math.sin(ang / 2)
        centre = (b[0] + bis[0] / bl * dist, b[1] + bis[1] / bl * dist)
        s1 = math.atan2(p1[1] - centre[1], p1[0] - centre[0])
        s2 = math.atan2(p2[1] - centre[1], p2[0] - centre[0])
        d = (s2 - s1 + math.pi) % (2 * math.pi) - math.pi
        for k in range(steps + 1):
            s_ = s1 + d * k / steps
            out.append([centre[0] + r * math.cos(s_), centre[1] + r * math.sin(s_)])
    return out
