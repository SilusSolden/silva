"""Silva's part designer: sketch a part, cut it out, make it thick, and put it in a project's 3D model.

Like a small SolidWorks, for flat parts you can laser cut, CNC or 3D print:
  1. a sketch: the outline, holes and pockets, with rounded corners and sizes written on it (sketches/*.png)
  2. the part: the sketch made thick (a "plate" shape in cad.py), shown in the 3D design view and the hologram
  3. files: STL (3D printing) and DXF (laser cutting / CNC) in the project's "exports" folder

A STYLE keeps every part matching: plate thickness, corner rounding, how much material is left between pockets,
the pocket pattern (triangles like a truss, slots, or none) and whether parts come as twin plates with spacers.
The built-in "truss" style follows the reference bracket you showed: twin rounded plates, triangle pockets, spacers.

Templates (say "design a ..."):
  truss bracket / arm     the reference's angled arm: hook at one end, a lug with a pivot hole at the other
  plate / base plate      a rounded rectangle, pockets inside, a hole in each corner
  l bracket               two plates at a right angle
  servo mount             a plate with a window for a standard servo and its four screw holes
  motor mount             a plate with a centre hole for a motor's shaft boss and two screw holes
  chassis                 a big base plate for a robot, pockets, mounting holes along the sides

Every part keeps its recipe (part["design"]), so "make it 6 mm thick", "make it 40 mm longer", "more pockets",
"no pockets", "rounder corners" redraw it the same way.
"""

from __future__ import annotations

import copy
import math
import re
import time
from pathlib import Path
from typing import Any

from silva.projects import cad

STYLES: dict[str, dict[str, Any]] = {
    "truss": {"name": "truss", "thickness": 4.0, "fillet": 5.0, "web": 6.0, "pockets": "triangles", "twin": True, "gap": 18.0,
              "material": "aluminium 6061 (or PETG if printed)", "pocket_round": 3.0},
    "solid": {"name": "solid", "thickness": 5.0, "fillet": 3.0, "web": 6.0, "pockets": "none", "twin": False, "gap": 0.0,
              "material": "PETG", "pocket_round": 2.0},
    "slots": {"name": "slots", "thickness": 4.0, "fillet": 4.0, "web": 6.0, "pockets": "slots", "twin": False, "gap": 0.0,
              "material": "aluminium 6061", "pocket_round": 3.0},
}
DEFAULT_STYLE = "truss"
REFERENCE = Path(__file__).with_name("styles") / "truss_bracket.png"   # the picture the truss style follows


# ------------------------------------------------------------------ 2D helpers
def _inside(p, poly) -> bool:
    x, y = p
    hit = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def _edge_dist(p, poly) -> float:
    best = 1e18
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = dx * dx + dy * dy or 1e-9
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ln))
        best = min(best, math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy))
    return best


def _clear(points, outline, holes, keep, web, others=()) -> bool:
    """Every point well inside the outline, away from holes, other pockets and areas that must stay solid."""
    for p in points:
        for o in others:
            if _inside(p, o) or _edge_dist(p, o) < web:
                return False
        if not _inside(p, outline) or _edge_dist(p, outline) < web:
            return False
        for hx, hy, hr in holes:
            if math.hypot(p[0] - hx, p[1] - hy) < hr + web * 1.6:
                return False
        for kx, ky, kr in keep:
            if math.hypot(p[0] - kx, p[1] - ky) < kr:
                return False
    return True


def _densify(poly, step: float = 4.0) -> list:
    out = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out


def pockets(outline, holes, style: dict, keep=(), density: float = 1.0) -> list[list[list[float]]]:
    """Pockets in the style's pattern, leaving `web` mm of material everywhere (like a truss)."""
    kind = style.get("pockets", "triangles")
    if kind == "none":
        return []
    web = float(style.get("web", 6.0))
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    best: list = []
    if kind == "slots":
        size = max(14.0, min(w, h) / 3.0) / density
        for off in (0.0, 0.5):
            found = []
            y = min(ys) + web
            while y + size < max(ys):
                x = min(xs) + web + off * size
                while x + size * 2.2 < max(xs):
                    slot = [[x, y], [x + size * 2.2, y], [x + size * 2.2, y + size * 0.6], [x, y + size * 0.6]]
                    if _clear(_densify(slot, 3), outline, holes, keep, web):
                        found.append(slot)
                        x += size * 2.2 + web
                    else:
                        x += size * 0.5
                y += size * 0.6 + web
            if len(found) > len(best):
                best = found
    else:
        big = max(18.0, min(48.0, min(w, h) / 2.0)) / density   # triangle side
        for c in (big, big * 0.62):  # big pockets first, then smaller ones where the big ones don't fit (narrow arms)
            if c < 12:
                break
            hgt = c * math.sqrt(3) / 2
            r_in = c / (2 * math.sqrt(3))
            scale = max(0.2, (r_in - web / 2) / r_in)
            best_here: list = []
            for ox in (0.0, 0.25, 0.5, 0.75):
                for oy in (0.0, 0.5):
                    found = []
                    j = 0
                    y = min(ys) - hgt + oy * hgt
                    while y < max(ys):
                        i = 0
                        x = min(xs) - c + ox * c
                        while x < max(xs) + c:
                            up = (i + j) % 2 == 0
                            tri = ([(x - c / 2, y), (x + c / 2, y), (x, y + hgt)] if up else
                                   [(x - c / 2, y + hgt), (x, y), (x + c / 2, y + hgt)])
                            cx, cy = sum(p[0] for p in tri) / 3, sum(p[1] for p in tri) / 3
                            tri = [[cx + (p[0] - cx) * scale, cy + (p[1] - cy) * scale] for p in tri]
                            if _clear(_densify(tri, 3), outline, holes, keep, web / 2 + 0.5, best):
                                found.append(tri)
                            x += c / 2
                            i += 1
                        y += hgt
                        j += 1
                    if len(found) > len(best_here):
                        best_here = found
            best = best + best_here
    r = float(style.get("pocket_round", 3.0))
    return [cad.round_corners(p, r, 4) for p in best]


# ------------------------------------------------------------------ templates (sizes in mm)
TEMPLATES = ("truss bracket", "plate", "l bracket", "servo mount", "motor mount", "chassis")
_ALIASES = {"bracket": "truss bracket", "arm": "truss bracket", "truss": "truss bracket", "leg": "truss bracket", "link": "truss bracket",
            "base": "plate", "plate": "plate", "panel": "plate", "mount": "plate", "angle": "l bracket", "corner": "l bracket",
            "servo": "servo mount", "motor": "motor mount", "chassis": "chassis", "frame": "chassis", "deck": "chassis"}


def template_for(words: str) -> str:
    text = words.lower()
    for name in TEMPLATES:
        if name in text:
            return name
    if re.search(r"\bl[ -]?(?:shaped )?bracket|right angle", text):
        return "l bracket"
    for word, name in _ALIASES.items():
        if re.search(rf"\b{word}s?\b", text):
            return name
    return "truss bracket"


def _truss_outline(L: float, H: float) -> tuple[list, list, list]:
    """The reference bracket's shape, stretched to L x H: (outline, holes, solid areas to keep)."""
    norm = [(0.00, 0.30), (0.07, 0.30), (0.07, 0.20), (0.15, 0.20), (0.15, 0.42), (0.30, 0.42), (0.60, 0.06), (0.80, 0.06),
            (0.80, -0.06), (0.87, -0.06), (0.87, 0.06), (0.92, 0.06), (0.93, 0.28), (1.00, 0.34), (1.00, 0.50), (0.93, 0.56),
            (0.90, 0.72), (0.80, 0.98), (0.42, 0.98), (0.00, 0.64)]
    outline = [[u * L, v * H] for u, v in norm]
    r_pivot, r_small = max(3.0, H * 0.045), max(2.0, H * 0.03)
    holes = [[0.965 * L, 0.42 * H, r_pivot], [0.04 * L, 0.47 * H, r_small], [0.835 * L, 0.02 * H, r_small]]
    keep = [[h[0], h[1], h[2] * 3.2] for h in holes]
    return outline, holes, keep


def build_part(template: str, params: dict | None = None, style: dict | None = None, name: str = "") -> list[dict[str, Any]]:
    """The project parts for one design (twin plates come as two plates plus their spacers)."""
    style = dict(STYLES[DEFAULT_STYLE], **(style or {}))
    p = dict({"truss bracket": {"length": 240.0, "height": 110.0}, "servo mount": {"length": 70.0, "height": 50.0},
              "motor mount": {"length": 50.0, "height": 45.0}, "l bracket": {"length": 60.0, "height": 40.0},
              "chassis": {"length": 200.0, "width": 140.0}, "plate": {"length": 120.0, "width": 80.0}}.get(template, {}))
    p = dict({"length": 120.0, "height": 80.0, "width": 80.0, "density": 1.0}, **p)
    p.update({k: v for k, v in (params or {}).items() if v is not None})
    t = float(p.get("thickness") or style["thickness"])
    fillet = float(p.get("fillet", style["fillet"]))
    recipe = {"template": template, "params": p, "style": style}
    title = name or template.title()
    holes: list = []
    keep: list = []
    plane = "xy"
    extra: list[dict] = []
    if template == "truss bracket":
        outline, holes, keep = _truss_outline(p["length"], p["height"])
    elif template == "servo mount":
        L, W = max(60.0, p["length"]), max(40.0, min(p["height"], 120.0))
        outline = [[0, 0], [L, 0], [L, W], [0, W]]
        cx, cy = L / 2, W / 2
        window = [[cx - 20.5, cy - 10.2], [cx + 20.5, cy - 10.2], [cx + 20.5, cy + 10.2], [cx - 20.5, cy + 10.2]][::-1]
        holes = [[cx - 24.5, cy - 5, 1.6], [cx - 24.5, cy + 5, 1.6], [cx + 24.5, cy - 5, 1.6], [cx + 24.5, cy + 5, 1.6]]
        holes += [[5, 5, 1.7], [L - 5, 5, 1.7], [5, W - 5, 1.7], [L - 5, W - 5, 1.7]]
        keep = [[cx, cy, 30.0]]
        extra = [window]
    elif template == "motor mount":
        L, W = max(40.0, p["length"]), max(40.0, min(p["height"], 120.0))
        outline = [[0, 0], [L, 0], [L, W], [0, W]]
        cx, cy = L / 2, W / 2
        holes = [[cx, cy, 11.0], [cx - 8.5, cy, 1.6], [cx + 8.5, cy, 1.6], [4.5, 4.5, 1.7], [L - 4.5, 4.5, 1.7]]
        keep = [[cx, cy, 20.0]]
    elif template == "l bracket":
        L, W = p["length"], min(p["height"], 200.0)
        outline = [[0, 0], [L, 0], [L, W], [0, W]]
        holes = [[L * 0.25, W * 0.55, 1.7], [L * 0.75, W * 0.55, 1.7]]
        keep = [[h[0], h[1], 6.0] for h in holes]
        second = {"type": "plate", "outline": cad.round_corners(outline, fillet), "holes": holes, "cuts": [], "t": t,
                  "plane": "xz", "pos": [0, 0, 0]}
        extra_shape = second
    else:  # plate / chassis
        L, W = p["length"], p["width"]
        outline = [[0, 0], [L, 0], [L, W], [0, W]]
        m = 6.0
        holes = [[m, m, 1.7], [L - m, m, 1.7], [m, W - m, 1.7], [L - m, W - m, 1.7]]
        if template == "chassis":  # mounting holes along the sides for motors, boards and the battery
            n = max(2, int(L // 40))
            holes += [[L * (k + 1) / (n + 1), m, 1.7] for k in range(n)] + [[L * (k + 1) / (n + 1), W - m, 1.7] for k in range(n)]
        keep = [[h[0], h[1], 6.0] for h in holes]
        plane = "xz"
    outline = cad.round_corners(outline, fillet)
    cuts = list(extra) + pockets(outline, holes, style, keep, float(p.get("density", 1.0)))
    plate = {"type": "plate", "outline": outline, "holes": holes, "cuts": cuts, "t": t, "plane": plane, "pos": [0, 0, 0]}
    shapes = [plate]
    if template == "l bracket":
        shapes.append(extra_shape)
    parts = [{"name": title, "kind": "print", "qty": 1, "material": style["material"], "design": recipe,
              "desc": f"{title}: {len(cuts)} pockets, {len(holes)} holes, {t:g} mm thick, {style['name']} style.",
              "shapes": [cad.clean_shape(s) for s in shapes]}]
    if style.get("twin") and template == "truss bracket":
        gap = float(style.get("gap", 18.0))
        twin = copy.deepcopy(parts[0])
        twin["name"] = f"{title} (back plate)"
        twin["design"] = dict(recipe, twin_of=title)
        for s in twin["shapes"]:
            s["pos"] = [s["pos"][0], s["pos"][1], s["pos"][2] + gap + t]
        parts[0]["name"] = f"{title} (front plate)"
        spacers = {"name": f"{title} spacers", "kind": "buy", "qty": len(holes), "material": "aluminium",
                   "desc": f"Round standoffs, {gap:g} mm long, that hold the two plates apart (M3 or M4 screws through them).",
                   "search": f"M3 aluminium standoff {gap:g}mm", "price": round(0.35 * len(holes), 2),
                   "shapes": [cad.clean_shape({"type": "cylinder", "r": max(3.5, h[2] + 2.0), "h": gap, "axis": "z",
                                               "pos": [h[0], h[1] - max(3.5, h[2] + 2.0), t]}) for h in holes]}
        parts += [twin, spacers]
    return parts


def change_recipe(recipe: dict, spoken: str) -> tuple[dict, str]:
    """"make it 6 mm thick", "40 mm longer", "more pockets", "no pockets", "rounder corners" -> (new recipe, what changed)."""
    r = copy.deepcopy(recipe)
    p, st = r["params"], r["style"]
    t = spoken.lower()
    num = re.search(r"(\d+(?:\.\d+)?)\s*(mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|in(?:ch(?:es)?)?)?", t)
    val = None
    if num:
        val = float(num.group(1)) * (10 if (num.group(2) or "").startswith("c") else 25.4 if (num.group(2) or "").startswith("in") else 1)
    said = ""
    if re.search(r"\bthick", t) and val:
        p["thickness"] = val
        said = f"{val:g} mm thick"
    elif re.search(r"\bthicker\b", t):
        p["thickness"] = float(p.get("thickness") or st["thickness"]) + 1
        said = f"{p['thickness']:g} mm thick"
    elif re.search(r"\bthinner\b", t):
        p["thickness"] = max(1.5, float(p.get("thickness") or st["thickness"]) - 1)
        said = f"{p['thickness']:g} mm thick"
    elif re.search(r"\b(?:longer|wider|bigger|taller|shorter|narrower|smaller)\b", t):
        grow = 1 if re.search(r"\b(?:longer|wider|bigger|taller)\b", t) else -1
        key = "height" if re.search(r"\b(?:taller|shorter)\b", t) else "width" if re.search(r"\b(?:wider|narrower)\b", t) and \
            r["template"] in ("plate", "chassis") else "length"
        step = val if val else p[key] * 0.15
        if re.search(r"\bbigger|smaller\b", t):
            for k in ("length", "height", "width"):
                p[k] = max(20.0, p[k] + grow * (val if val else p[k] * 0.15))
            said = "bigger" if grow > 0 else "smaller"
        else:
            p[key] = max(20.0, p[key] + grow * step)
            said = f"{p[key]:.0f} mm {'long' if key == 'length' else key}"
    elif re.search(r"\b(?:long|length)\b", t) and val:
        p["length"] = val
        said = f"{val:g} mm long"
    elif re.search(r"\b(?:tall|height|high)\b", t) and val:
        p["height"] = val
        said = f"{val:g} mm tall"
    elif re.search(r"\bno (?:pockets|cut ?outs|holes cut|windows)|solid\b", t):
        st["pockets"] = "none"
        said = "solid, no pockets"
    elif re.search(r"\bslots?\b", t):
        st["pockets"] = "slots"
        said = "slot pockets"
    elif re.search(r"\btriangle", t):
        st["pockets"] = "triangles"
        said = "triangle pockets"
    elif re.search(r"\bmore (?:pockets|cut ?outs|holes|windows)|lighter\b", t):
        st["pockets"] = st["pockets"] if st["pockets"] != "none" else "triangles"
        p["density"] = float(p.get("density", 1.0)) * 1.35
        said = "more, smaller pockets"
    elif re.search(r"\b(?:fewer|less) (?:pockets|cut ?outs|holes|windows)|stronger\b", t):
        p["density"] = max(0.5, float(p.get("density", 1.0)) / 1.35)
        st["web"] = float(st.get("web", 6)) + 1
        said = "fewer, bigger pockets with thicker webs"
    elif re.search(r"\b(?:round(?:er)?|smooth(?:er)?) corners?|more round", t):
        p["fillet"] = float(p.get("fillet", st["fillet"])) * 1.6 + 1
        said = "rounder corners"
    elif re.search(r"\b(?:sharp(?:er)?|square) corners?", t):
        p["fillet"] = 0.5
        said = "sharp corners"
    elif re.search(r"\b(?:one|single) plate|not twin|no (?:twin|second) plate", t):
        st["twin"] = False
        said = "a single plate"
    elif re.search(r"\b(?:two|twin|double) plates?\b", t):
        st["twin"] = True
        said = "twin plates with spacers"
    return r, said


# ------------------------------------------------------------------ drawings
def sketch_png(part: dict[str, Any], path: Path, size: tuple[int, int] = (1100, 700)) -> Path | None:
    """A blueprint of the sketch: outline, holes, pockets, overall sizes and hole sizes."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    plate = next((s for s in part.get("shapes") or [] if s.get("type") == "plate"), None)
    if plate is None:
        return None
    W, H = size
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (70, 40, 18)  # blueprint blue (BGR)
    for x in range(0, W, 25):
        cv2.line(img, (x, 0), (x, H), (88, 55, 30), 1)
    for y in range(0, H, 25):
        cv2.line(img, (0, y), (W, y), (88, 55, 30), 1)
    xs = [p[0] for p in plate["outline"]]
    ys = [p[1] for p in plate["outline"]]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    scale = min((W - 220) / max(1.0, x1 - x0), (H - 230) / max(1.0, y1 - y0))
    ox, oy = 110 - x0 * scale, H - 120 + y0 * scale

    def px(p):
        return int(round(ox + p[0] * scale)), int(round(oy - p[1] * scale))

    white, light, accent = (245, 240, 235), (220, 200, 170), (90, 210, 255)
    for loop, col, th in [(plate["outline"], white, 2)] + [(c, light, 1) for c in plate["cuts"]]:
        pts = np.array([px(p) for p in loop], np.int32)
        cv2.polylines(img, [pts], True, col, th, cv2.LINE_AA)
    for hx, hy, hr in plate["holes"]:
        cv2.circle(img, px((hx, hy)), max(2, int(hr * scale)), white, 1, cv2.LINE_AA)
        c = px((hx, hy))
        cv2.line(img, (c[0] - 6, c[1]), (c[0] + 6, c[1]), light, 1, cv2.LINE_AA)
        cv2.line(img, (c[0], c[1] - 6), (c[0], c[1] + 6), light, 1, cv2.LINE_AA)

    def dim(a, b, text, offset, vertical=False):
        (ax, ay), (bx, by) = px(a), px(b)
        if vertical:
            ax = bx = max(ax, bx) + offset
        else:
            ay = by = max(ay, by) + offset
        cv2.arrowedLine(img, (ax, ay), (bx, by), accent, 1, cv2.LINE_AA, tipLength=0.03)
        cv2.arrowedLine(img, (bx, by), (ax, ay), accent, 1, cv2.LINE_AA, tipLength=0.03)
        cv2.putText(img, text, ((ax + bx) // 2 + (8 if vertical else -30), (ay + by) // 2 + (4 if vertical else 18)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, accent, 1, cv2.LINE_AA)

    dim((x0, y0), (x1, y0), f"{x1 - x0:.0f} mm", 40)
    dim((x1, y0), (x1, y1), f"{y1 - y0:.0f} mm", 40, vertical=True)
    sizes = sorted({round(h[2] * 2, 1) for h in plate["holes"]})
    lines = [part.get("name", "part").upper(),
             f"THICKNESS {plate['t']:g} mm   MATERIAL {part.get('material', '')}",
             f"HOLES: {len(plate['holes'])} ({', '.join(f'{d:g}' for d in sizes)} mm across)   POCKETS: {len(plate['cuts'])}",
             f"VOLUME {cad.volume_cm3(part):.1f} cm3   SILVA PART DESIGNER  {time.strftime('%Y-%m-%d')}"]
    for i, text in enumerate(lines):
        cv2.putText(img, text, (24, 34 + i * 24), cv2.FONT_HERSHEY_SIMPLEX, 0.62 if i == 0 else 0.5, white if i == 0 else light, 1,
                    cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    return path


def render_png(parts: list[dict[str, Any]], path: Path, size: tuple[int, int] = (1100, 700), yaw: float = -35.0,
               pitch: float = 22.0) -> Path | None:
    """A 3D picture like a CAD program's: light grey faces, black edges, white background."""
    img = render_image(parts, size, yaw, pitch)
    if img is None:
        return None
    import cv2

    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    return path


def render_image(parts: list[dict[str, Any]], size: tuple[int, int] = (1100, 700), yaw: float = -35.0, pitch: float = 22.0,
                 quick: bool = False, lines_only: bool = False):
    """The 3D picture as an image (BGR). quick: no hidden-line pass (for turning it with the mouse).
    lines_only: white faces and black lines, like a drawing on paper."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    W, H = size
    img = np.full((H, W, 3), 255 if lines_only else 246, np.uint8)
    cy_, sy_ = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))

    def rot(v):
        x, y, z = v
        x, z = x * cy_ + z * sy_, -x * sy_ + z * cy_
        y, z = y * cp - z * sp, y * sp + z * cp
        return x, y, z

    faces, edges = [], []
    for part in parts:
        paint = "" if lines_only else str(part.get("color") or "")
        if re.fullmatch(r"#[0-9a-fA-F]{6}", paint):  # its colour (BGR), lightened a little like a CAD render
            grey = tuple(int(int(paint[i:i + 2], 16) * 0.8 + 236 * 0.2) for i in (5, 3, 1))
        else:
            grey = (236, 236, 236) if part.get("kind") != "buy" else (200, 200, 200)
        for shape in part.get("shapes") or []:
            for f in cad.shape_faces(shape):
                faces.append(([rot(v) for v in f], grey))
            if shape["type"] == "plate":
                edges += [(rot(a), rot(b)) for a, b in cad.plate_edges(shape)]
    if not faces:
        return None
    allp = [v for f, _g in faces for v in f]
    xs, ys = [v[0] for v in allp], [v[1] for v in allp]
    scale = min((W - 120) / max(1.0, max(xs) - min(xs)), (H - 120) / max(1.0, max(ys) - min(ys)))
    mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

    def px(v):
        return int(W / 2 + (v[0] - mx) * scale), int(H / 2 - (v[1] - my) * scale)

    light = np.array([0.4, 0.7, 0.6])
    light /= np.linalg.norm(light)
    items = []
    for f, grey in faces:
        a, b, c = (np.array(f[i]) for i in range(3))
        n = np.cross(b - a, c - a)
        ln = np.linalg.norm(n)
        if ln < 1e-9 or n[2] / ln < -1e-6:
            continue  # facing away
        shade = 1.0 if lines_only else 0.72 + 0.28 * abs(float(n @ light / ln))
        items.append((sum(v[2] for v in f) / len(f), f, n / ln, tuple(int(c * shade) for c in grey)))
    items.sort(key=lambda it: it[0])   # far first (the camera looks down -z after rotating)
    depth = np.full((H, W), -1e18, np.float32)   # how near the nearest face is at each pixel (to hide lines behind)
    for _d, f, n, g in items:
        pts = np.array([px(v) for v in f], np.int32)
        cv2.fillPoly(img, [pts], (250, 250, 250) if lines_only else g, cv2.LINE_AA)
        if quick:
            cv2.polylines(img, [pts], True, tuple(int(c * 0.8) for c in g), 1, cv2.LINE_AA)
            continue
        x0, y0 = max(0, pts[:, 0].min()), max(0, pts[:, 1].min())
        x1, y1 = min(W - 1, pts[:, 0].max()), min(H - 1, pts[:, 1].max())
        if x1 < x0 or y1 < y0 or abs(n[2]) < 1e-6:
            continue
        mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
        cv2.fillPoly(mask, [pts - [x0, y0]], 1)
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        mx_ = (gx - W / 2) / scale + mx
        my_ = -(gy - H / 2) / scale + my
        a = np.array(f[0])
        zz = a[2] - (n[0] * (mx_ - a[0]) + n[1] * (my_ - a[1])) / n[2]   # depth of this face's plane at each pixel
        sub = depth[y0:y1 + 1, x0:x1 + 1]
        np.maximum(sub, np.where(mask > 0, zz, -1e18).astype(np.float32), out=sub)
    if quick:
        return img
    if lines_only:  # boxes and round parts get their outlines too (plates already have theirs)
        for f, _g in faces:
            if len(f) == 4:
                for i in range(4):
                    a, b = f[i], f[(i + 1) % 4]
                    edges.append((a, b))
    eps = 0.6 + 1.5 / max(scale, 1e-3)
    for a, b in edges:
        pa, pb = px(a), px(b)
        steps = max(2, int(math.hypot(pb[0] - pa[0], pb[1] - pa[1]) / 3))
        prev = None
        for k in range(steps + 1):
            f_ = k / steps
            q = (int(pa[0] + (pb[0] - pa[0]) * f_), int(pa[1] + (pb[1] - pa[1]) * f_))
            z = a[2] + (b[2] - a[2]) * f_
            seen = 0 <= q[0] < W and 0 <= q[1] < H and z >= depth[q[1], q[0]] - eps
            if seen and prev is not None:
                cv2.line(img, prev, q, (30, 30, 30), 1, cv2.LINE_AA)
            prev = q if seen else None
    return img


def parts_sheet(parts: list[dict[str, Any]], path: Path, title: str = "") -> Path | None:
    """"Keep it still": every different piece on its own, drawn in lines on a white sheet, with its name, size and how many."""
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    groups: dict[str, list] = {}
    for part in parts:
        try:
            if cad.part_bounds(cad.clean_part(part))[0][1] < -300 or str(part.get("name", "")).startswith(("Cable", "Wires (")):
                continue
        except Exception:
            continue
        key = str(part.get("name", "part"))
        key = re.sub(r"^([A-Za-z]+) \d+ ", r"\1 ", key)              # "Leg 3 shin" -> "Leg shin"
        key = re.sub(r"\s\d+$|\s*\((?:front|back) plate\)", "", key).strip()  # "Tire 2" -> "Tire" (sizes like 5000 mAh stay)
        groups.setdefault(key, []).append(part)
    if not groups:
        return None
    cell_w, cell_h, cols = 300, 250, 4
    rows = (len(groups) + cols - 1) // cols
    sheet = np.full((80 + rows * cell_h, cols * cell_w, 3), 255, np.uint8)
    cv2.putText(sheet, (title or "PARTS").upper() + f"  -  {len(groups)} different pieces", (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                (30, 30, 30), 1, cv2.LINE_AA)
    for i, (name, group) in enumerate(sorted(groups.items(), key=lambda kv: (kv[1][0].get("kind") == "buy", kv[0]))):
        part = group[0]
        x, y = (i % cols) * cell_w, 80 + (i // cols) * cell_h
        img = render_image([part], (cell_w - 20, cell_h - 70), -35, 25, lines_only=True)
        if img is not None:
            sheet[y + 5:y + 5 + img.shape[0], x + 10:x + 10 + img.shape[1]] = img
        cv2.rectangle(sheet, (x + 4, y), (x + cell_w - 4, y + cell_h - 6), (210, 210, 210), 1)
        qty = sum(int(p.get("qty", 1)) for p in group)
        cv2.putText(sheet, f"{name[:30]}", (x + 12, y + cell_h - 42), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (20, 20, 20), 1, cv2.LINE_AA)
        info = f"x{qty}  {cad.size_text(cad.clean_part(part))}  {'buy' if part.get('kind') == 'buy' else 'make'}"
        cv2.putText(sheet, info, (x + 12, y + cell_h - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), sheet)
    return path


def write_dxf(part: dict[str, Any], path: Path) -> Path | None:
    """The sketch as a DXF (laser cutters and CNC software open it): outline, pockets and holes."""
    plate = next((s for s in part.get("shapes") or [] if s.get("type") == "plate"), None)
    if plate is None:
        return None
    out = ["0", "SECTION", "2", "ENTITIES"]
    for loop in [plate["outline"]] + plate["cuts"]:
        out += ["0", "LWPOLYLINE", "8", "CUT", "90", str(len(loop)), "70", "1"]
        for x, y in loop:
            out += ["10", f"{x:.3f}", "20", f"{y:.3f}"]
    for x, y, r in plate["holes"]:
        out += ["0", "CIRCLE", "8", "CUT", "10", f"{x:.3f}", "20", f"{y:.3f}", "30", "0", "40", f"{r:.3f}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def files_for(project: dict, parts: list[dict[str, Any]]) -> dict[str, list[Path]]:
    """Sketch PNGs, a 3D picture, STL and DXF files for these parts, in the project's folder."""
    from silva.projects import store

    base = store.folder(project["slug"])
    out: dict[str, list[Path]] = {"sketches": [], "render": [], "stl": [], "dxf": []}
    for part in parts:
        if not any(s.get("type") == "plate" for s in part.get("shapes") or []) or part.get("design", {}).get("twin_of"):
            continue
        name = re.sub(r"[^a-z0-9]+", "_", part["name"].lower()).strip("_")[:40]
        for key, made in (("sketches", sketch_png(part, base / "sketches" / f"{name}.png")),
                          ("stl", cad.write_stl(cad.clean_part(part), base / "exports" / f"{name}.stl")),
                          ("dxf", write_dxf(part, base / "exports" / f"{name}.dxf"))):
            if made:
                out[key].append(made)
    shot = render_png(parts, base / "sketches" / "model_3d.png")
    if shot:
        out["render"].append(shot)
    sheet = parts_sheet(parts, base / "sketches" / "parts_sheet.png", project.get("name", ""))
    if sheet:
        out["render"].append(sheet)
    return out
