"""Holograms: a 3D model floating over the camera picture in the HUD, that you move with your hands.

What it shows
  - any Silva project's design (the parts she made in the design studio), or
  - a 3D file you made in Blender (or anywhere): export it as .obj (keeps every object as its own piece)
    or .stl, and put it in  ~/.silva/models3d/  (or in the project's Files folder).
  - a schematic sheet next to it: top view and side view with sizes, a data table (size, parts, volume,
    weight, material), notes, and the part name, like an engineering drawing.

Hands (the eyes follow them faster while a hologram is up)
  - pinch (thumb + finger) and drag with one hand ........ turn it around
  - pinch with both hands, pull apart / push together .... make it bigger / smaller
  - make fists with both hands, pull apart ............... take it apart, piece by piece (push back together to rebuild)
  - make a fist over it, then open your hand ............. open it up to see inside (do it again to close)
  - swipe your open hand left or right ................... put it away
Voice works too: "explode it", "put it back together", "open it up", "make it bigger", "show the schematic",
"next model", "close the hologram".

It's drawn with plain image maths on the processor (OpenCV), no graphics card. Only while it's on screen.
"""

from __future__ import annotations

import math
import re
import struct
import time
from pathlib import Path

import numpy as np

# ------------------------------------------------------------------ models
class Model:
    def __init__(self, name: str) -> None:
        self.name = name
        self.parts: list[dict] = []   # {"name", "verts" (N,3), "edges" (M,2), "center" (3,), "material", "mm" (3,)}
        self.material = ""
        self.notes: list[str] = []
        self.steps: list[dict] = []   # how to build it, piece by piece: {"name", "text"} in building order
        self.source = ""
        self.scale_mm = 1.0           # model units -> millimetres
        self.size_mm = np.zeros(3)

    def finish(self) -> "Model":
        """Centre the model and scale it to about one unit across (the renderer's size)."""
        if not self.parts:
            return self
        allv = np.concatenate([p["verts"] for p in self.parts])
        lo, hi = allv.min(axis=0), allv.max(axis=0)
        mid, span = (lo + hi) / 2, float((hi - lo).max()) or 1.0
        self.size_mm = (hi - lo) * self.scale_mm
        for p in self.parts:
            raw = p["verts"]
            p["mm"] = (raw.max(axis=0) - raw.min(axis=0)) * self.scale_mm
            p["verts"] = ((raw - mid) / span).astype(np.float32)
            p["center"] = p["verts"].mean(axis=0)
        # the case: a piece that wraps most of the model. "Open it" splits the case and leaves what's inside
        for p in self.parts:
            ext = p["verts"].max(axis=0) - p["verts"].min(axis=0)
            p["shell"] = bool(len(self.parts) > 1 and (ext > 0.75).sum() >= 2)
        # pieces come out one by one: outside pieces first
        order = sorted(range(len(self.parts)), key=lambda i: -float(np.linalg.norm(self.parts[i]["center"])))
        for rank, i in enumerate(order):
            self.parts[i]["order"] = rank
        return self


def _edges_from_faces(faces: list[list[tuple]], grid: float) -> tuple[np.ndarray, np.ndarray]:
    index: dict[tuple, int] = {}
    verts: list[tuple] = []
    edges: set[tuple[int, int]] = set()

    def vid(v) -> int:
        key = (round(v[0] / grid), round(v[1] / grid), round(v[2] / grid))
        if key not in index:
            index[key] = len(verts)
            verts.append(tuple(float(x) for x in v))
        return index[key]

    for face in faces:
        ids = [vid(v) for v in face]
        for a, b in zip(ids, ids[1:] + ids[:1]):
            if a != b:
                edges.add((min(a, b), max(a, b)))
    return np.asarray(verts, dtype=np.float32), np.asarray(sorted(edges), dtype=np.int32).reshape(-1, 2)


def from_project(project: dict) -> Model:
    """A Silva project's design (millimetres)."""
    from silva.projects import cad

    model = Model(str(project.get("name") or "Design"))
    model.source = f"project: {project.get('slug', '')}"
    for part in project.get("parts") or []:
        faces = []
        for shape in part.get("shapes") or []:
            try:
                if shape.get("type") == "plate":  # a sketched plate: its drawing lines, not the triangles inside it
                    faces += [[a, b] for a, b in cad.plate_edges(cad.clean_shape(shape))]
                else:
                    faces += cad.shape_faces(shape)
            except Exception:
                continue
        if not faces:
            continue
        verts, edges = _edges_from_faces(faces, 0.01)
        try:
            volume = float(cad.volume_cm3(part))
        except Exception:
            volume = 0.0
        model.parts.append({"name": part.get("name", "part"), "verts": verts, "edges": edges,
                            "material": part.get("material", ""), "desc": part.get("desc", ""), "volume": volume})
    try:
        model.steps = assembly_steps(project)
    except Exception:
        model.steps = []
    mats = sorted({p["material"] for p in model.parts if p["material"]})
    model.material = ", ".join(mats[:2]) + ("…" if len(mats) > 2 else "")
    model.notes = [p["desc"] for p in model.parts if p.get("desc")][:3] or [str(project.get("brief") or "")][:1]
    return model.finish()


def assembly_steps(project: dict) -> list[dict]:
    """The order to build it in (from the bottom up), and for each piece what it sits on and how it's fixed."""
    from silva.projects import cad

    rows = []
    for part in project.get("parts") or []:
        try:
            clean = cad.clean_part(part)
            low, high = cad.part_bounds(clean)
        except Exception:
            continue
        if low[1] < -300:  # bench items (charger, spare screws): not part of the build
            continue
        rows.append((clean, low, high))
    # the base first (the biggest part you make), wires last, everything else from the bottom up
    base = max(rows, key=lambda r: (r[0]["kind"] != "buy", (r[2][0] - r[1][0]) * (r[2][2] - r[1][2])), default=None)
    rows.sort(key=lambda r: (r is not base, r[0]["name"].startswith("Wires"), round(r[1][1] / 5),
                             -((r[2][0] - r[1][0]) * (r[2][2] - r[1][2]))))
    steps = []
    for i, (part, low, high) in enumerate(rows):
        on = None
        for prev, plow, phigh in rows[:i]:
            overlap = min(high[0], phigh[0]) > max(low[0], plow[0]) and min(high[2], phigh[2]) > max(low[2], plow[2])
            if overlap and abs(low[1] - phigh[1]) < 4:
                on = prev["name"]
        if on is None and i:
            cx, cy, cz = [(low[k] + high[k]) / 2 for k in range(3)]
            near = min(rows[:i], key=lambda r: sum(((r[1][k] + r[2][k]) / 2 - c) ** 2 for k, c in enumerate((cx, cy, cz))))
            on = near[0]["name"]
        plate = next((s for s in part["shapes"] if s["type"] == "plate"), None)
        how = []
        if i == 0:
            how.append("Start with this: everything else is built on it.")
        elif on:
            how.append(f"It goes {'on top of' if any(abs(low[1] - r[2][1]) < 4 for r in rows[:i]) else 'next to'} the {on}.")
        if plate is not None and plate["holes"]:
            small = [h for h in plate["holes"] if h[2] <= 2.2]
            if small:
                how.append(f"Fix it with {len(small)} M3 screws through its small holes.")
            big = [h for h in plate["holes"] if h[2] > 2.2]
            if big:
                how.append(f"The {len(big)} big hole{'s' if len(big) > 1 else ''} take{'' if len(big) > 1 else 's'} a shaft or pivot bolt.")
        if part["kind"] == "buy":
            how.append(f"A part you buy{(' (' + part['search'] + ')') if part.get('search') else ''}"
                       + (f", {part['qty']} of them." if part["qty"] > 1 else "."))
        else:
            how.append(f"A part you make ({part['material'] or 'printed'}, {cad.size_text(part)}).")
        if part.get("desc"):
            how.append(part["desc"])
        steps.append({"name": part["name"], "text": " ".join(how)})
    return steps


def _feature_edges(verts: np.ndarray, tris: np.ndarray, limit: int = 60000, crease_deg: float = 25.0) -> np.ndarray:
    """From triangles: the outline and the creases (not every triangle edge on a flat face), so it
    reads like a drawing instead of a mesh."""
    if not len(tris):
        return np.zeros((0, 2), dtype=np.int32)
    v = verts.astype(np.float64)
    n = np.cross(v[tris[:, 1]] - v[tris[:, 0]], v[tris[:, 2]] - v[tris[:, 0]])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    e.sort(axis=1)
    face = np.tile(np.arange(len(tris)), 3)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, face = e[order], face[order]
    same = np.all(e[1:] == e[:-1], axis=1)
    keep = np.ones(len(e), dtype=bool)
    # pairs of triangles sharing an edge: keep it only if they bend more than crease_deg
    idx = np.nonzero(same)[0]
    flat = np.einsum("ij,ij->i", n[face[idx]], n[face[idx + 1]]) > np.cos(np.radians(crease_deg))
    keep[idx] = False                 # the duplicate copy always goes
    keep[idx + 1] = ~flat             # the edge stays only at a crease
    out = e[keep]
    if len(out) > limit:
        out = out[:: max(1, len(out) // limit)][:limit]
    return out


def _volume_cm3(verts: np.ndarray, tris: np.ndarray, scale_mm: float = 1.0) -> float:
    """Volume of a closed mesh (signed tetrahedra), in cm3."""
    if not len(tris):
        return 0.0
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0) * scale_mm ** 3 / 1000.0


def from_obj(path: Path, scale_mm: float = 1.0) -> Model:
    """A Wavefront .obj (Blender: File > Export > Wavefront). Each object/group becomes one piece.
    Blender works in metres: files under ~5 units across are read as metres."""
    model = Model(path.stem.replace("_", " "))
    model.source = str(path)
    verts: list[list[float]] = []
    groups: dict[str, list[list[int]]] = {}
    current = "part"
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("v "):
            verts.append([float(x) for x in line.split()[1:4]])
        elif line.startswith(("o ", "g ")):
            current = line[2:].strip() or current
        elif line.startswith("f "):
            idx = []
            for tok in line.split()[1:]:
                n = int(tok.split("/")[0])
                idx.append(n - 1 if n > 0 else len(verts) + n)
            groups.setdefault(current, []).append(idx)
    allv = np.asarray(verts, dtype=np.float32)
    if len(allv) and float(np.ptp(allv, axis=0).max()) < 5.0:
        scale_mm = 1000.0  # metres
    model.scale_mm = scale_mm
    for name, polys in groups.items():
        used = np.unique(np.concatenate([np.asarray(f) for f in polys]))
        remap = np.full(len(allv), -1, dtype=np.int64)
        remap[used] = np.arange(len(used))
        edges = set()
        tris = []
        for f in polys:
            f = [int(remap[i]) for i in f]
            for a, b in zip(f, f[1:] + f[:1]):
                edges.add((min(a, b), max(a, b)))
            tris += [[f[0], f[k], f[k + 1]] for k in range(1, len(f) - 1)]
        tris = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        edge_arr = np.asarray(sorted(edges), dtype=np.int32).reshape(-1, 2)
        if len(edge_arr) > 60000:  # a very fine scan: outline and creases only
            edge_arr = _feature_edges(allv[used], tris).astype(np.int32)
        model.parts.append({"name": name, "verts": allv[used], "edges": edge_arr, "material": "", "desc": "",
                            "volume": _volume_cm3(allv[used], tris, scale_mm)})
    return model.finish()


def from_stl(path: Path) -> Model:
    """An .stl (one piece). Binary or text."""
    data = path.read_bytes()
    if data[:5] == b"solid" and b"facet" in data[:400]:
        pts = [float(x) for x in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data) for x in x]
        arr = np.asarray(pts, dtype=np.float32).reshape(-1, 3, 3)
    else:
        count = struct.unpack("<I", data[80:84])[0]
        raw = np.frombuffer(data, dtype=np.uint8, count=count * 50, offset=84).reshape(count, 50)
        arr = raw[:, 12:48].copy().view("<f4").reshape(count, 3, 3)
    flat = arr.reshape(-1, 3)
    grid = float(np.ptp(flat, axis=0).max() or 1.0) * 1e-5
    keys = np.round(flat / grid).astype(np.int64)
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    verts = np.zeros((len(uniq), 3), dtype=np.float32)
    verts[inverse.reshape(-1)] = flat
    model = Model(path.stem.replace("_", " "))
    model.source = str(path)
    tris = inverse.reshape(-1, 3)
    if float(np.ptp(verts, axis=0).max()) < 5.0:
        model.scale_mm = 1000.0
    model.parts.append({"name": model.name, "verts": verts, "edges": _feature_edges(verts, tris).astype(np.int32),
                        "material": "", "desc": "", "volume": _volume_cm3(verts, tris, model.scale_mm)})
    return model.finish()


def load(source: dict) -> Model | None:
    try:
        if source.get("file"):
            path = Path(source["file"])
            return from_obj(path) if path.suffix.lower() == ".obj" else from_stl(path)
        if source.get("project"):
            from silva.projects import store

            project = store.load(source["project"])
            return from_project(project) if project else None
    except Exception:
        return None
    return None


# ------------------------------------------------------------------ drawing
class View:
    def __init__(self) -> None:
        self.yaw, self.pitch, self.zoom = 0.6, -0.35, 1.0
        self.explode = self.explode_goal = 0.0
        self.open = self.open_goal = 0.0
        self.zoom_goal = 1.0
        self.spin = 0.25        # turns slowly by itself when you aren't holding it
        self.held_until = 0.0
        self.build: int | None = None   # step-by-step building: which step you're on (None = the whole model)
        self.build_anim = 1.0

    def step(self, dt: float) -> bool:
        moved = False
        for name in ("explode", "open", "zoom"):
            cur, goal = getattr(self, name), getattr(self, name + "_goal")
            if abs(goal - cur) > 1e-3:
                setattr(self, name, cur + (goal - cur) * min(1.0, dt * 4.0))
                moved = True
        if self.build is not None and self.build_anim < 1.0:
            self.build_anim = min(1.0, self.build_anim + dt * 1.6)
            moved = True
        if time.monotonic() > self.held_until:
            self.yaw += self.spin * dt  # the slow turn doesn't count as "busy"
        return moved


def _rot(yaw: float, pitch: float) -> np.ndarray:
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], dtype=np.float32)
    return rx @ ry


def render(model: Model, view: View, size: tuple[int, int], background=None, *, labels: bool = True) -> np.ndarray:
    """The hologram (white, glowing, speckled like light) over the background picture (or black)."""
    import cv2

    w, h = size
    holo = np.zeros((h, w, 3), dtype=np.uint8)
    rot = _rot(view.yaw, view.pitch)
    scale = 0.62 * min(w, h) * view.zoom / (1.0 + 0.45 * view.explode + 0.6 * view.open)  # step back as it comes apart
    n = max(1, len(model.parts))
    cx, cy = w / 2, h / 2
    label_spots = []
    # 1) where every piece is right now (taken apart / opened)
    placed = []
    has_case = any(q.get("shell") for q in model.parts)
    for p in model.parts:
        v = p["verts"]
        edges = p["edges"]
        if view.explode > 0.01:  # each piece flies out along its own direction, outside pieces first
            t = min(1.0, max(0.0, view.explode * (n + 1) - p["order"] * 0.6)) if n > 1 else view.explode
            t = t * t * (3 - 2 * t)
            direction = p["center"] if np.linalg.norm(p["center"]) > 1e-3 else np.array([0, 1, 0], dtype=np.float32)
            v = v + direction / (np.linalg.norm(direction) + 1e-6) * (0.38 * t)
        if view.open > 0.01:  # open up: the case splits into two halves, what's inside stays
            if p.get("shell") or n == 1:
                side = np.where(p["verts"][:, 0] >= 0, 1.0, -1.0).astype(np.float32)
                shift = np.array([0.5 * view.open, 0, 0], dtype=np.float32)
                if len(edges):  # a rod across the seam is cut there: each half keeps its piece of it
                    cross = side[edges[:, 0]] != side[edges[:, 1]]
                    if cross.any():
                        a, b = edges[cross, 0], edges[cross, 1]
                        pa, pb = v[a], v[b]
                        t = (pa[:, 0] / (pa[:, 0] - pb[:, 0] + 1e-9))[:, None]
                        cut = pa + (pb - pa) * t
                        base = len(v)
                        k = len(a)
                        v = np.concatenate([v, cut, cut])
                        side = np.concatenate([side, side[a], side[b]])
                        edges = np.concatenate([edges[~cross],
                                                np.stack([a, base + np.arange(k)], axis=1),
                                                np.stack([b, base + k + np.arange(k)], axis=1)]).astype(np.int32)
                v = v + np.outer(side, shift)
            elif not has_case:
                v = v + np.array([np.sign(p["center"][0] + 1e-6) * 0.4 * view.open, 0, 0], dtype=np.float32)
        placed.append((p, v, edges))
    if view.explode > 0.01 and placed:  # keep the whole thing centred as it spreads out
        allv = np.concatenate([v for _, v, _ in placed])
        mid = (allv.max(axis=0) + allv.min(axis=0)) / 2
        placed = [(p, v - mid, e) for p, v, e in placed]
    labelled = {id(p) for p in sorted(model.parts, key=lambda q: -len(q["verts"]))[:12]}
    # step-by-step building: only the pieces built so far; the new one glows orange and drops into place
    step_name, step_text, current = "", "", None
    if view.build is not None and getattr(model, "steps", None):
        order = [s_["name"] for s_ in model.steps]
        k = max(0, min(view.build, len(order) - 1))
        done = set(order[:k + 1])
        current = order[k]
        step_name, step_text = current, model.steps[k]["text"]
        drop = (1.0 - view.build_anim) ** 2 * 0.35
        kept = []
        for p, v, e in placed:
            if p["name"] not in done:
                continue
            if p["name"] == current:
                v = v + np.array([0, drop, 0], dtype=np.float32)
            kept.append((p, v, e))
        placed = kept
    # 2) draw
    for p, v, edges in placed:
        r = v @ rot.T
        depth = r[:, 2] + 3.0
        px = np.stack([cx + r[:, 0] / depth * 3.0 * scale, cy - r[:, 1] / depth * 3.0 * scale], axis=1)
        if len(edges):
            seg = px[edges]  # (M, 2, 2)
            near = depth[edges].mean(axis=1)
            cut = np.quantile(near, [0.33, 0.66]) if len(near) > 3 else [near.min(), near.max()]
            hot = current is not None and p["name"] == current
            dim = current is not None and not hot
            for lo, hi, shade in ((-1e9, cut[0], 255), (cut[0], cut[1], 190), (cut[1], 1e9, 130)):  # far edges dimmer
                pick = seg[(near > lo) & (near <= hi)]
                if len(pick):
                    colour = (int(shade * 0.3), int(shade * 0.65), shade) if hot else \
                        (int(shade * 0.55),) * 3 if dim else (shade, shade, int(shade * 0.92))
                    cv2.polylines(holo, np.round(pick).astype(np.int32), False, colour, 2 if hot else 1, cv2.LINE_AA)
            if hot:
                c = px.mean(axis=0)
                label_spots.append((p["name"], int(c[0]), int(c[1])))
        dots = np.round(px).astype(np.int32)
        ok = (dots[:, 0] >= 0) & (dots[:, 0] < w) & (dots[:, 1] >= 0) & (dots[:, 1] < h)
        holo[dots[ok, 1], dots[ok, 0]] = 255  # bright points at every corner
        if labels and view.explode > 0.4 and id(p) in labelled:
            c = px.mean(axis=0)
            label_spots.append((p["name"], int(c[0]), int(c[1])))
    # sparkle: break the lines into light specks, then a soft glow around everything
    noise = _NOISE.get((w, h))
    if noise is None:
        rng = np.random.default_rng(7)
        noise = (rng.random((h, w, 1)) * 0.6 + 0.55).astype(np.float32)
        _NOISE[(w, h)] = noise
    holo = np.clip(holo.astype(np.float32) * noise, 0, 255).astype(np.uint8)
    small = cv2.resize(holo, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    glow = cv2.resize(cv2.GaussianBlur(small, (0, 0), 3), (w, h), interpolation=cv2.INTER_LINEAR)
    holo = cv2.addWeighted(holo, 1.0, glow, 1.1, 0)
    if background is None:
        out = holo
    else:
        bg = cv2.resize(background, (w, h), interpolation=cv2.INTER_AREA) if background.shape[:2] != (h, w) else background
        out = cv2.add((bg * 0.55).astype(np.uint8), holo)
    for name, x, y in label_spots:
        cv2.putText(out, name[:28], (x + 6, y), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 240, 200), 1, cv2.LINE_AA)
    if step_name:  # the instructions for this step, along the bottom
        k = max(0, min(view.build, len(model.steps) - 1))
        lines = [f"STEP {k + 1} OF {len(model.steps)}: {step_name.upper()}"]
        words, line = step_text.split(), ""
        for word in words:
            if len(line) + len(word) > max(30, w // 9):
                lines.append(line)
                line = ""
            line += word + " "
        lines.append(line)
        y0 = h - 16 - 18 * (len(lines) - 1)
        cv2.rectangle(out, (8, y0 - 22), (w - 8, h - 6), (30, 20, 10), -1)
        for i, text in enumerate(lines[:6]):
            cv2.putText(out, text.strip(), (16, y0 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5 if i == 0 else 0.45,
                        (80, 200, 255) if i == 0 else (235, 235, 235), 1, cv2.LINE_AA)
    return out


_NOISE: dict = {}


def _ortho(model: Model, axes: tuple[int, int], box: tuple[int, int, int, int], img, color) -> tuple[float, float, float, float]:
    import cv2

    x0, y0, x1, y1 = box
    allv = np.concatenate([p["verts"] for p in model.parts])
    lo, hi = allv[:, axes].min(axis=0), allv[:, axes].max(axis=0)
    span = float((hi - lo).max()) or 1.0
    s = 0.86 * min(x1 - x0, y1 - y0) / span
    ox = (x0 + x1) / 2 - (lo[0] + hi[0]) / 2 * s
    oy = (y0 + y1) / 2 + (lo[1] + hi[1]) / 2 * s
    for p in model.parts:
        pts = p["verts"][:, axes]
        px = np.stack([ox + pts[:, 0] * s, oy - pts[:, 1] * s], axis=1)
        if len(p["edges"]):
            cv2.polylines(img, np.round(px[p["edges"]]).astype(np.int32), False, color, 1, cv2.LINE_AA)
    return ox + lo[0] * s, oy - hi[1] * s, ox + hi[0] * s, oy - lo[1] * s


def _dim(img, a, b, text, vertical: bool, color) -> None:
    import cv2

    cv2.arrowedLine(img, a, b, color, 1, cv2.LINE_AA, tipLength=0.03)
    cv2.arrowedLine(img, b, a, color, 1, cv2.LINE_AA, tipLength=0.03)
    mid = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
    if vertical:
        cv2.rectangle(img, (mid[0] - th, mid[1] - tw // 2 - 4), (mid[0] + th, mid[1] + tw // 2 + 4), (40, 22, 18), -1)
        txt = np.zeros((th + 8, tw + 8, 3), dtype=np.uint8)
        cv2.putText(txt, text, (4, th + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)
        txt = cv2.rotate(txt, cv2.ROTATE_90_COUNTERCLOCKWISE)
        y, x = mid[1] - txt.shape[0] // 2, mid[0] - txt.shape[1] // 2
        if y >= 0 and x >= 0 and y + txt.shape[0] <= img.shape[0] and x + txt.shape[1] <= img.shape[1]:
            img[y:y + txt.shape[0], x:x + txt.shape[1]] = np.maximum(img[y:y + txt.shape[0], x:x + txt.shape[1]], txt)
    else:
        cv2.rectangle(img, (mid[0] - tw // 2 - 4, mid[1] - th - 3), (mid[0] + tw // 2 + 4, mid[1] + 4), (40, 22, 18), -1)
        cv2.putText(img, text, (mid[0] - tw // 2, mid[1] + 1), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)


def schematic(model: Model, size: tuple[int, int] = (720, 680), *, shown: str = "whole part") -> np.ndarray:
    """An engineering sheet: top and side views with sizes, data, notes, part name, material."""
    import cv2

    w, h = size
    img = np.full((h, w, 3), (40, 22, 18), dtype=np.uint8)  # deep blue (BGR)
    for x in range(0, w, 24):
        cv2.line(img, (x, 0), (x, h), (58, 34, 28), 1)
    for y in range(0, h, 24):
        cv2.line(img, (0, y), (w, y), (58, 34, 28), 1)
    line, text, dim, muted = (235, 225, 215), (245, 240, 235), (220, 200, 185), (175, 150, 135)
    split, foot = int(w * 0.6), h - 92
    cv2.line(img, (split, 0), (split, foot), (90, 62, 52), 1)
    cv2.line(img, (0, foot), (w, foot), (90, 62, 52), 1)
    font = cv2.FONT_HERSHEY_SIMPLEX
    mm = model.size_mm
    # views
    top_box = (30, 40, split - 60, int(foot * 0.55) - 10)
    side_box = (30, int(foot * 0.55) + 30, split - 60, foot - 50)
    cv2.putText(img, "TOP VIEW", (16, 22), font, 0.42, muted, 1, cv2.LINE_AA)
    cv2.putText(img, "SIDE VIEW", (16, int(foot * 0.55) + 16), font, 0.42, muted, 1, cv2.LINE_AA)
    tx0, ty0, tx1, ty1 = _ortho(model, (0, 2), top_box, img, line)
    sx0, sy0, sx1, sy1 = _ortho(model, (0, 1), side_box, img, line)
    _dim(img, (int(tx1) + 22, int(ty0)), (int(tx1) + 22, int(ty1)), f"{mm[2]:.0f}", True, dim)
    _dim(img, (int(sx1) + 22, int(sy0)), (int(sx1) + 22, int(sy1)), f"{mm[1]:.0f}", True, dim)
    _dim(img, (int(sx0), int(sy1) + 24), (int(sx1), int(sy1) + 24), f"{mm[0]:.0f}", False, dim)
    # data
    x = split + 18
    cv2.putText(img, "DATA", (x, 28), font, 0.45, muted, 1, cv2.LINE_AA)
    volume = sum(float(p.get("volume") or 0.0) for p in model.parts)
    rows = [("Width", f"{mm[0]:.1f} mm"), ("Height", f"{mm[1]:.1f} mm"), ("Depth", f"{mm[2]:.1f} mm"),
            ("Parts", str(len(model.parts))), ("Volume (about)", f"{volume:.0f} cm3"), ("Mass in PLA (about)", f"{volume * 1.24:.0f} g")]
    y = 56
    for label, value in rows:
        cv2.putText(img, label, (x, y), font, 0.45, muted, 1, cv2.LINE_AA)
        (vw, _), _ = cv2.getTextSize(value, font, 0.48, 1)
        cv2.putText(img, value, (w - 18 - vw, y), font, 0.48, text, 1, cv2.LINE_AA)
        cv2.line(img, (x, y + 9), (w - 18, y + 9), (70, 48, 40), 1)
        y += 30
    y += 14
    cv2.putText(img, "NOTES", (x, y), font, 0.45, muted, 1, cv2.LINE_AA)
    y += 24
    notes = [n for n in model.notes if n] or [f"{len(model.parts)} pieces: " + ", ".join(p["name"] for p in model.parts[:4])]
    for i, note in enumerate(notes[:3], 1):
        words, row = note.split(), f"{i}. "
        for word in words:
            if cv2.getTextSize(row + word, font, 0.42, 1)[0][0] > w - x - 22:
                cv2.putText(img, row, (x, y), font, 0.42, text, 1, cv2.LINE_AA)
                y, row = y + 18, "   "
            row += word + " "
        cv2.putText(img, row, (x, y), font, 0.42, text, 1, cv2.LINE_AA)
        y += 24
        if y > foot - 20:
            break
    # footer
    cells = [(0, "PART", model.name[:26]), (int(w * 0.44), "MATERIAL", (model.material or "not set")[:22]),
             (int(w * 0.76), "SHOWN", shown)]
    for cx, label, value in cells:
        cv2.putText(img, label, (cx + 16, foot + 24), font, 0.38, muted, 1, cv2.LINE_AA)
        cv2.putText(img, value, (cx + 16, foot + 56), font, 0.62 if label == "PART" else 0.48, text, 1 if label != "PART" else 2, cv2.LINE_AA)
    cv2.putText(img, "UNITS  mm", (int(w * 0.44) + 16, h - 10), font, 0.38, muted, 1, cv2.LINE_AA)
    return img


# ------------------------------------------------------------------ hands
class Gestures:
    """Turns hand points from the eyes into hologram moves. Points are in screen terms (0..1, mirrored)."""

    def __init__(self) -> None:
        self.prev: dict = {}
        self.history: list[tuple[float, float]] = []  # open-hand x over time (for swipes)
        self.fist_at = 0.0

    @staticmethod
    def pinched(points) -> bool:
        p = np.asarray(points)
        hand = np.linalg.norm(p[0] - p[9]) or 1.0
        return float(np.linalg.norm(p[4] - p[8])) / hand < 0.35

    def update(self, hands: list[dict], view: View, now: float) -> str:
        """hands: [{"side", "points" (21x2), "gesture"}]. Returns what happened ("", "dismiss", "open")."""
        event = ""
        pinches = [h for h in hands if len(h.get("points") or []) == 21 and self.pinched(h["points"])]
        fists = [h for h in hands if h.get("gesture") == "fist" and len(h.get("points") or []) == 21]
        if len(pinches) == 2:  # both hands pinch: pull apart = bigger
            a, b = (np.asarray(h["points"])[[4, 8]].mean(axis=0) for h in pinches)
            gap = float(np.linalg.norm(a - b))
            if self.prev.get("mode") == "zoom" and self.prev.get("gap"):
                view.zoom_goal = float(np.clip(view.zoom_goal * gap / self.prev["gap"], 0.3, 6.0))
            self.prev = {"mode": "zoom", "gap": gap}
            view.held_until = now + 1.5
        elif len(fists) == 2:  # both fists: pull apart = take it to pieces
            a, b = (np.asarray(h["points"])[0] for h in fists)
            gap = float(np.linalg.norm(a - b))
            if self.prev.get("mode") == "explode" and self.prev.get("gap"):
                view.explode_goal = float(np.clip(view.explode_goal + (gap - self.prev["gap"]) * 2.5, 0.0, 1.0))
            self.prev = {"mode": "explode", "gap": gap}
            view.held_until = now + 1.5
        elif len(pinches) == 1:  # one pinch: drag to turn it
            at = np.asarray(pinches[0]["points"])[[4, 8]].mean(axis=0)
            if self.prev.get("mode") == "turn":
                d = at - self.prev["at"]
                view.yaw += float(d[0]) * 6.0
                view.pitch = float(np.clip(view.pitch + float(d[1]) * 6.0, -1.4, 1.4))
            self.prev = {"mode": "turn", "at": at}
            view.held_until = now + 1.5
        else:
            self.prev = {}
        # fist, then open hand = open it up (or close it again)
        one_fist = len(fists) == 1 and len(hands) == 1
        if one_fist:
            self.fist_at = self.fist_at or now
        elif len(hands) == 1 and hands[0].get("gesture") == "open hand" and self.fist_at and 0.3 < now - self.fist_at < 1.5:
            view.open_goal = 0.0 if view.open_goal > 0.5 else 1.0
            self.fist_at = 0.0
            event = "open"
        elif not one_fist and self.fist_at and now - self.fist_at > 1.5:
            self.fist_at = 0.0
        # swipe: an open hand moving fast sideways
        open_hands = [h for h in hands if h.get("gesture") == "open hand" and len(h.get("points") or []) == 21]
        if len(open_hands) == 1 and not pinches:
            self.history.append((now, float(np.asarray(open_hands[0]["points"])[0][0])))
            self.history = [(t, x) for t, x in self.history if now - t < 0.4]
            if len(self.history) >= 3:
                dx = self.history[-1][1] - self.history[0][1]
                dt = self.history[-1][0] - self.history[0][0]
                if abs(dx) > 0.3 and dt > 0 and abs(dx) / dt > 1.0:
                    self.history = []
                    event = "dismiss"
        else:
            self.history = []
        return event


def find_models() -> list[Path]:
    """3D files you've put in ~/.silva/models3d (and in your projects' Files folders)."""
    from silva.config import CONFIG_DIR

    found = []
    for folder in (CONFIG_DIR / "models3d", CONFIG_DIR / "projects"):
        if folder.exists():
            found += [p for p in folder.rglob("*") if p.suffix.lower() in (".obj", ".stl") and p.stat().st_size < 200_000_000]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


# ------------------------------------------------------------------ talking to the HUD (holo.json)
def _holo_file() -> Path:
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "vision" / "holo.json"


def read_request() -> dict:
    import json

    try:
        data = json.loads(_holo_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_request(**changes) -> dict:
    """Tell the HUD what to show / do. 'do' is one action (explode, assemble, open, close, bigger, smaller,
    spin, schematic_on, schematic_off, reset); each new one gets a new number so it runs once."""
    import json

    data = read_request()
    data.update(changes)
    if "do" in changes:
        data["do_seq"] = int(data.get("do_seq", 0)) + 1
    data["time"] = time.time()
    path = _holo_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)
    return data


def active() -> bool:
    return bool(read_request().get("active"))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FILLER}


_FILLER = {"the", "a", "an", "my", "your", "of", "in", "3d", "3", "d", "model", "hologram", "holo", "design", "project",
           "me", "show", "open", "it", "as", "and", "on", "screen", "this", "that", "one", "file", "obj", "stl"}


def choices() -> list[dict]:
    """Everything that can be shown: your 3D files first (newest first), then your projects."""
    out = [{"file": str(p), "name": p.stem.replace("_", " ")} for p in find_models()]
    try:
        from silva.projects import store

        for project in store.all_projects():
            if project.get("parts"):
                out.append({"project": project.get("slug"), "name": project.get("name") or project.get("slug", "")})
    except Exception:
        pass
    return out


def pick(spoken: str) -> dict | None:
    """Which model the words mean. No name: the project you're working on, else your newest 3D file."""
    want = _words(spoken)
    options = choices()
    if want:
        best, score = None, 0.0
        for c in options:
            have = _words(c["name"])
            hit = len(want & have) / max(1, len(want))
            if hit > score:
                best, score = c, hit
        if best is not None and score >= 0.5:
            return best
        try:
            from silva.projects import store

            project = store.find(" ".join(sorted(want)))
            if project:
                return {"project": project.get("slug"), "name": project.get("name", "")}
        except Exception:
            pass
        return None
    try:
        from silva.projects import store

        project = store.current()
        if project:
            return {"project": project.get("slug"), "name": project.get("name", "")}
    except Exception:
        pass
    return options[0] if options else None


_SHOW = re.compile(r"^(?:can you |please |silva )?(?:show|open|bring up|pull up|display|put up|project|give me)(?: me)?(?: up)? "
                   r"(?:(?P<a>.*?) (?:in|as an?|in an?) (?:3d|3 d|three d|hologram|holo(?:gram)? view)(?: model| view| form)?"
                   r"|(?:an? |the )?(?:3d|3 d|three d) (?:model|view|hologram)(?: of)?(?P<b>.*)"
                   r"|(?:an? |the )?hologram(?: of)?(?P<c>.*))$")
_OFF = re.compile(r"(?:close|hide|stop|turn off|get rid of|put away|dismiss|clear)(?: the| that| my)? (?:hologram|3d model|3d view|model)"
                  r"|(?:hologram|3d model) off|put it away")
_DO = [
    ("explode", re.compile(r"(?:explode|take|break|pull|split) (?:it|that|this|the model)?(?: ?apart| ?open)?$|exploded view|"
                           r"take it (?:to pieces|apart)|show (?:me )?(?:all )?the (?:pieces|parts)|(?:explode|blow) (?:it )?up")),
    ("assemble", re.compile(r"put (?:it|that|this) (?:back )?together|(?:re)?assemble(?: it)?|rebuild(?: it)?|put the pieces back")),
    ("open", re.compile(r"open (?:it|that|this|the model)(?: up)?|show me (?:what'?s )?inside|what'?s inside(?: it)?|look inside")),
    ("close", re.compile(r"close (?:it|that|this)(?: up| back up)?$|shut it")),
    ("bigger", re.compile(r"(?:make it |zoom )(?:bigger|larger|in)(?: on it)?|enlarge(?: it)?|zoom in")),
    ("smaller", re.compile(r"(?:make it |zoom )(?:smaller|out)|shrink(?: it)?|zoom out")),
    ("spin", re.compile(r"(?:spin|rotate|turn) (?:it|that|the model)(?: around)?|(?:stop|start) (?:spinning|rotating)")),
    ("schematic_on", re.compile(r"(?:show|open|bring up)(?: me)? the (?:schematic|blueprint|drawing|specs|data sheet)")),
    ("schematic_off", re.compile(r"(?:hide|close|get rid of) the (?:schematic|blueprint|drawing|specs|data sheet)")),
    ("reset", re.compile(r"reset (?:it|the view|the model)|put it back how it was")),
]
_BUILD = re.compile(r"(?:show me )?(?:how (?:it|this|they) (?:all )?(?:goes|go|fits?) together|(?:build|assemble|put) it (?:together )?"
                    r"step by step|step by step(?: assembly)?|assembly (?:mode|steps|guide)|(?:show me )?(?:the )?build steps|"
                    r"(?:walk|take) me through (?:building|the build|it)(?: piece by piece| part by part)?|piece by piece|part by part)")
_BUILD_NEXT = re.compile(r"(?:the )?next(?: step| piece| part| one)?(?: please)?|(?:go )?on|keep going|what'?s next|done(?:,? next)?")
_BUILD_BACK = re.compile(r"(?:go )?back(?: a step| one)?|(?:the )?(?:previous|last) (?:step|piece|part)|step back")
_BUILD_AGAIN = re.compile(r"(?:say|read) (?:that|it) again|repeat(?: that| the step)?|what (?:do i do|was that)")
_BUILD_OFF = re.compile(r"(?:stop|end|exit|leave|close) (?:the )?(?:steps|step by step|assembly(?: mode)?|build steps)|show (?:it )?all(?: of it)?")
_NEXT = re.compile(r"(?:show (?:me )?)?(?:the )?(?:next|another|other) (?:model|one|hologram|design)|next")
_HELP = re.compile(r"how do i (?:use|move|control) (?:the |this )?(?:hologram|3d model)|what (?:hand )?(?:gestures|moves) (?:work|can i use)"
                   r"(?: (?:on|with) the hologram)?")

HELP = ("Pinch your thumb and finger and drag to turn it. Pinch with both hands and pull apart to make it bigger. "
        "Make two fists and pull them apart to take it to pieces, push them together to rebuild it. "
        "Make a fist over it, then open your hand, to open it up. Swipe your open hand sideways to put it away.")

_SAID = {
    "explode": "Taking it apart.", "assemble": "Putting it back together.", "open": "Opening it up.", "close": "Closing it.",
    "bigger": "Bigger.", "smaller": "Smaller.", "spin": "Okay.", "schematic_on": "Here's the schematic.",
    "schematic_off": "Schematic hidden.", "reset": "Back to the start.",
}


_STEP_CACHE: dict = {}


def _steps_for(source: dict) -> list[dict]:
    key = str(source)
    if key not in _STEP_CACHE or time.time() - _STEP_CACHE[key][0] > 30:
        steps = []
        if source.get("project"):
            from silva.projects import store

            project = store.load(source["project"])
            steps = assembly_steps(project) if project else []
        else:
            model = load(source)
            steps = [{"name": p["name"], "text": "Put this piece in place."} for p in (model.parts if model else [])]
        _STEP_CACHE[key] = (time.time(), steps)
    return _STEP_CACHE[key][1]


def _build_step(assistant, t: str, say, req: dict) -> bool:
    """Step-by-step building in the hologram: each piece in order, where it goes and how it's fixed."""
    steps = _steps_for(req.get("source") or {})
    if not steps:
        say(assistant, "This model doesn't have separate pieces to build step by step.")
        return True
    k = req.get("build")
    if _BUILD.fullmatch(t):
        k = 0
    elif _BUILD_OFF.fullmatch(t):
        write_request(build=None, do="build_off")
        say(assistant, "Showing the whole thing again.")
        return True
    elif _BUILD_NEXT.fullmatch(t):
        if int(k) >= len(steps) - 1:
            say(assistant, f"That was the last piece. It's all {len(steps)} pieces together. Say show it all, or go back.")
            return True
        k = int(k) + 1
    elif _BUILD_BACK.fullmatch(t):
        k = max(0, int(k) - 1)
    write_request(build=k, do=f"build_{k}")
    step = steps[k]
    say(assistant, f"Step {k + 1} of {len(steps)}: {step['name']}. {step['text']}"
        + (" Say next when it's in place, back, or say that again." if k == 0 else ""))
    return True


def show(choice: dict, assistant=None) -> str:
    """Put a model up in the HUD and make sure the eyes are watching your hands."""
    write_request(active=True, source={k: v for k, v in choice.items() if k in ("file", "project")}, name=choice.get("name", ""),
                  schematic=True, do="reset", build=None)
    try:
        from silva.vision import eyes

        if not eyes.running():
            eyes.start()
        if not eyes.hud_running("visual"):
            eyes.show_hud("glass")  # the mirror; the visual only when you ask for it
    except Exception:
        pass
    return f"Here's {choice.get('name') or 'the model'} in 3D. Use your hands, or tell me to take it apart or open it."


def handle(assistant, t: str, say) -> bool:
    """Voice for the hologram. Returns True if the words were for it."""
    t = t.strip().lower().rstrip(".!?")
    m = _SHOW.match(t)
    if m:
        name = (m.group("a") or m.group("b") or m.group("c") or "").strip()
        choice = pick(name)
        if choice is None:
            say(assistant, (f"I couldn't find a design or 3D file called {name}. " if name else "I don't have any designs or 3D files yet. ")
                + "Make one in the design studio, or put a Blender export (.obj or .stl) in the models3d folder in my .silva folder.")
            return True
        say(assistant, show(choice, assistant))
        return True
    if _HELP.search(t):
        say(assistant, HELP)
        return True
    if not active():
        return False
    if _OFF.search(t):
        write_request(active=False)
        say(assistant, "Hologram put away.")
        return True
    req = read_request()
    if _BUILD.fullmatch(t) or (req.get("build") is not None and (_BUILD_NEXT.fullmatch(t) or _BUILD_BACK.fullmatch(t)
                                                               or _BUILD_AGAIN.fullmatch(t) or _BUILD_OFF.fullmatch(t))):
        return _build_step(assistant, t, say, req)
    if _NEXT.fullmatch(t):
        options = choices()
        cur = read_request().get("source") or {}
        names = [c.get("file") or c.get("project") for c in options]
        here = cur.get("file") or cur.get("project")
        nxt = options[(names.index(here) + 1) % len(options)] if here in names else (options[0] if options else None)
        if nxt is None:
            return False
        say(assistant, show(nxt, assistant).split(".")[0] + ".")
        return True
    for action, rx in _DO:
        if rx.fullmatch(t):
            write_request(do=action, schematic=(action != "schematic_off") if action.startswith("schematic") else read_request().get("schematic", True))
            say(assistant, _SAID[action])
            return True
    return False
