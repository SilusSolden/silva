"""Silva's vision windows: the visual (her camera view with tracking boxes, hand points and labels) and the
glass window (a clear, see-through pane that mirrors what she sees, with small read-outs on its edges).
Both read what Silva's eyes write to ~/.silva/vision/state.json.

  - smooth: boxes glide to where things are, drawn at up to 60 frames a second
  - light: it drops to 10 frames a second when nothing is moving, 2 when the eyes are off,
    and 5 when a fullscreen game is in front or the PC is very busy. No graphics card.
  - mirrored like a real mirror (your right hand shows on the right). Right-click to change.

Mouse and keys: drag to move it, F11 or double-click for fullscreen, T see-through,
M mirror, P keep on top, C camera picture on/off, Esc closes. It remembers where you put it.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import tkinter as tk
from pathlib import Path

try:
    from silva.vision.winload import Load
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from silva.vision.winload import Load

HOME = Path(os.environ.get("SILVA_HOME") or (Path.home() / ".silva"))
VDIR = HOME / "vision"
STATE = VDIR / "state.json"
PLACE = VDIR / "hud.json"
PID_FILE = VDIR / "hud.pid"
STOP = VDIR / "hud_stop.flag"
PREVIEW = VDIR / "preview.jpg"
ZOOMED = VDIR / "preview_zoom.jpg"   # the zoomed picture (only for the window you zoomed)
HOLO = VDIR / "holo.json"              # a 3D model to show as a hologram (silva/vision/holo.py)
PANELS = VDIR / "panels.json"           # the periodic table panel, and the face overlay on/off for each window
OVERLAY = VDIR / "overlay.json"         # what a program you asked her to make wants drawn (text, boxes, lines, dots)
OUTLINE = VDIR / "outline.json"         # the outline her eyes drew around what you pointed at
OUTLINE_REQUEST = VDIR / "outline_request.json"  # you dragged the outline somewhere: her eyes outline what's there
MODE = "visual"                         # "visual" = camera view with tracking; "glass" = the see-through glass window


def use_mode(mode: str) -> None:
    """The visual and the glass window are two separate windows, each with its own place and settings."""
    global MODE, PLACE, PID_FILE, STOP
    MODE = "glass" if mode == "glass" else "visual"
    if MODE == "glass":
        PLACE, PID_FILE, STOP = VDIR / "glass.json", VDIR / "glass.pid", VDIR / "glass_stop.flag"


HAND_LINKS = ((0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
              (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (0, 17), (17, 18), (18, 19), (19, 20))
BODY_LINKS = ((5, 6), (5, 7), (7, 9), (6, 8), (8, 10), (5, 11), (6, 12), (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
              (0, 1), (0, 2), (1, 3), (2, 4))

BG = "#000000"
GLASS_BG = "#061820"                    # the glass window: a clear pane, see-through as a whole
GLASS_TINT = "#0b6f8a"                  # the cool glass tint over the picture
GLASS_GLOW = "#0f5a6e"                  # the soft glow just outside the pane's bright edge
CYAN = "#3fe0ff"
CYAN_DIM = "#1b6c80"
ORANGE = "#ffb02e"
RED = "#ff4d4d"
GREEN = "#5dffa0"
WHITE = "#d8f6ff"
FONT = ("Consolas", 10) if sys.platform == "win32" else ("DejaVu Sans Mono", 9)
FONT_SMALL = ("Consolas", 8) if sys.platform == "win32" else ("DejaVu Sans Mono", 7)
FONT_BIG = ("Consolas", 12, "bold") if sys.platform == "win32" else ("DejaVu Sans Mono", 11, "bold")
LOCK_SECONDS = 0.35


def _cover(a, b) -> float:
    """How much of the smaller of two boxes (x0, y0, x1, y1) lies inside the other: 0 to 1."""
    try:
        ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
        return ix * iy / small if small > 0 else 0.0
    except (TypeError, IndexError):
        return 0.0


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


class Target:
    """One thing being tracked: its box glides toward where the eyes last saw it."""

    def __init__(self, key: str, kind: str, box, now: float) -> None:
        self.key, self.kind = key, kind
        self.box = list(box)
        self.goal = list(box)
        self.born = now
        self.seen = now
        self.label = ""
        self.sub = ""
        self.color = CYAN
        self.tips: list = []

    def step(self, dt: float) -> bool:
        k = min(1.0, dt * 14.0)
        moved = False
        for i in range(4):
            delta = self.goal[i] - self.box[i]
            if abs(delta) > 0.0008:
                self.box[i] += delta * k
                moved = True
            else:
                self.box[i] = self.goal[i]
        return moved


class Hud:
    def __init__(self, *, test_state: str = "", fps: int = 60) -> None:
        self.state_path = Path(test_state) if test_state else STATE
        self.place = _read_json(PLACE) or {}
        self.root = tk.Tk()
        self.root.title("Silva HUD")
        self.root.configure(bg=GLASS_BG if MODE == "glass" else BG)
        self.root.overrideredirect(True)
        w, h = int(self.place.get("w", 960)), int(self.place.get("h", 540))
        x = int(self.place.get("x", (self.root.winfo_screenwidth() - w) // 2))
        y = int(self.place.get("y", (self.root.winfo_screenheight() - h) // 2))
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.mirror = bool(self.place.get("mirror", True))
        self.mirror_pref = self.mirror  # what you chose; the picture is flipped only if the camera doesn't already
        glass = MODE == "glass"
        # the glass window: a clear pane that mirrors what she sees; your room shows through it
        self.see_through = bool(self.place.get("see_through", False))
        self.on_top = bool(self.place.get("on_top", True))
        self.camera = bool(self.place.get("camera", True))
        self.alpha = float(self.place.get("alpha", 0.78 if glass else 1.0))
        self.panels: dict = {}
        self.panels_mtime = 0.0
        self.panels_checked = 0.0
        self.table_key = None
        self.table_photo = None
        self.thumbs: dict = {}
        self.started = time.time()
        self.root.title("Silva Glass Window" if glass else "Silva Visual")
        self.body_s: list = []       # body points, smoothed between the eyes' updates (no jumping)
        from silva.vision import hand_play

        self.hp = hand_play
        self.sketch = hand_play.Sketch()      # hand modes: draw in the air, play strings, outline what you point at
        self.strings = hand_play.Strings()
        self.hand_seq = None
        self.hand_at = time.perf_counter()
        self.hand_flags = {"clear": 0, "undo": 0}
        self.outline = None
        self.outline_box = None
        self.outline_drag = None
        self.outline_shift = (0.0, 0.0)
        self.outline_mtime = 0.0
        self.outline_checked = 0.0
        self.outline_seen = 0.0
        self.overlay: dict = {}
        self.overlay_mtime = 0.0
        self.cam_photo = None
        self.cam_mtime = 0.0
        self.cam_checked = 0.0
        self.cam_fps = 20.0
        self.extra_seq = None
        self.full = False
        self.canvas = tk.Canvas(self.root, bg=GLASS_BG if MODE == "glass" else BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.max_fps = max(10, min(60, int(fps)))
        self.targets: dict[str, Target] = {}
        self.state: dict = {}
        self.state_seq = -1
        self.state_mtime = 0.0
        self.last_read = 0.0
        self.last_frame = time.perf_counter()
        self.load = Load()
        self.drag = None
        self.dirty = True
        self.spin = 0.0
        self.items: dict = {}
        self.used: set = set()
        self.holo = None            # the hologram on show: {"model", "view", "hands", "key", ...}
        self.holo_req: dict = {}
        self.holo_mtime = 0.0
        self.holo_checked = 0.0
        self.holo_photo = None
        self.sch_photo = None
        self.holo_bg = None
        self.holo_bg_mtime = 0.0
        self.holo_hand_seq = None
        self._apply_window_flags()
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", lambda _e: self._drag_end())
        self.canvas.bind("<Double-Button-1>", lambda _e: self.toggle_full())
        self.canvas.bind("<Motion>", self._corner_cursor)
        self.canvas.bind("<Button-3>", self._menu)
        self.root.bind("<Escape>", lambda _e: self.close())
        self.root.bind("<F11>", lambda _e: self.toggle_full())
        self.root.bind("<Key-t>", lambda _e: self.toggle("see_through"))
        self.root.bind("<Key-m>", lambda _e: self.toggle("mirror"))
        self.root.bind("<Key-p>", lambda _e: self.toggle("on_top"))
        self.root.bind("<Key-c>", lambda _e: self.toggle("camera"))
        self.root.bind("<Configure>", lambda _e: self._mark())
        try:
            VDIR.mkdir(parents=True, exist_ok=True)
            PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
            STOP.unlink()
        except OSError:
            pass

    # -------------------------------------------------------------- window
    def _apply_window_flags(self) -> None:
        self.root.attributes("-topmost", self.on_top)
        try:  # the glass window is glass: your desktop shows faintly through all of it
            self.root.attributes("-alpha", max(0.3, min(1.0, getattr(self, "alpha", 1.0))))
        except tk.TclError:
            pass
        if sys.platform == "win32":
            try:  # black becomes see-through: only the brackets float over your desktop
                self.root.attributes("-transparentcolor", BG if self.see_through else "")
            except tk.TclError:
                pass
        self._mark()

    def _mark(self) -> None:
        self.dirty = True

    def toggle(self, name: str) -> None:
        setattr(self, name, not getattr(self, name))
        if name == "mirror":
            self.mirror_pref = not self.mirror_pref
        self._apply_window_flags()
        self._save()

    def toggle_full(self) -> None:
        self.full = not self.full
        if self.full:
            self.saved_geom = self.root.geometry()
            self.root.geometry(f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0")
        else:
            self.root.geometry(getattr(self, "saved_geom", "960x540+100+100"))
        self._mark()

    def _corner_cursor(self, event) -> None:
        """The mouse shows a resize arrow over a corner (drag it to resize the mirror)."""
        cw, ch = self.root.winfo_width(), self.root.winfo_height()
        near = 34
        cursor = ""
        if not self.full:
            if (event.x <= near and event.y <= near) or (event.x >= cw - near and event.y >= ch - near):
                cursor = "size_nw_se"
            elif (event.x >= cw - near and event.y <= near) or (event.x <= near and event.y >= ch - near):
                cursor = "size_ne_sw"
        if cursor != getattr(self, "cursor_now", ""):
            self.cursor_now = cursor
            try:
                self.canvas.config(cursor=cursor)
            except tk.TclError:
                pass

    def _drag_start(self, event) -> None:
        box = getattr(self, "outline_box", None)  # grab the outline (not the window) if you clicked on it
        if self.outline is not None and box and box[0] - 12 <= event.x <= box[2] + 12 and box[1] - 12 <= event.y <= box[3] + 12:
            self.outline_drag = [event.x, event.y, 0.0, 0.0]
            self.drag = None
            return
        self.outline_drag = None
        self.resize = None
        cw, ch = self.root.winfo_width(), self.root.winfo_height()
        near = 34
        if not self.full:  # a corner: drag it to make the window bigger or smaller
            for cx, cy, name in ((0, 0, "nw"), (cw, 0, "ne"), (0, ch, "sw"), (cw, ch, "se")):
                if abs(event.x - cx) <= near and abs(event.y - cy) <= near:
                    self.resize = (name, event.x_root, event.y_root, self.root.winfo_x(), self.root.winfo_y(), cw, ch)
                    self.drag = None
                    return
        self.drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _drag_move(self, event) -> None:
        od = getattr(self, "outline_drag", None)
        if od is not None:
            od[2], od[3] = event.x - od[0], event.y - od[1]
            self.dirty = True
            return
        rs = getattr(self, "resize", None)
        if rs and not self.full:
            name, sx, sy, x0, y0, w0, h0 = rs
            dx, dy = event.x_root - sx, event.y_root - sy
            w = w0 + (dx if "e" in name else -dx)
            h = h0 + (dy if "s" in name else -dy)
            w, h = max(320, w), max(200, h)
            x = x0 if "w" not in name else x0 + (w0 - w)
            y = y0 if "n" not in name else y0 + (h0 - h)
            self.root.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
            return
        if self.drag and not self.full:
            self.root.geometry(f"+{event.x_root - self.drag[0]}+{event.y_root - self.drag[1]}")

    def _drag_end(self) -> None:
        if getattr(self, "resize", None):
            self.resize = None
            self._save()
            return
        od = getattr(self, "outline_drag", None)
        self.outline_drag = None
        if od is None:
            self._save()
            return
        box = getattr(self, "outline_box", None)
        if not box or abs(od[2]) + abs(od[3]) < 6:
            return
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2  # (the box is drawn where you dragged it already)
        x, y = self._from_px(cx, cy)
        ox, oy, w, h = self._area()
        r = max(0.06, min(0.3, max(box[2] - box[0], box[3] - box[1]) / max(1.0, w)))
        try:  # her eyes outline what's there now, and she asks you what it is
            tmp = OUTLINE_REQUEST.with_suffix(".tmp")
            tmp.write_text(json.dumps({"x": round(x, 4), "y": round(y, 4), "r": round(r, 4), "time": time.time()}), encoding="utf-8")
            tmp.replace(OUTLINE_REQUEST)
        except OSError:
            pass
        if self.outline is not None:
            self.outline_shift = (od[2], od[3])  # keep it where you dropped it until the new outline arrives

    def _from_px(self, cx: float, cy: float) -> tuple[float, float]:
        """A point on the window back to the camera picture (0-1), the opposite of _view_px."""
        ox, oy, w, h = self._area()
        vx0, vy0, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))
        u, v = (cx - ox) / max(1.0, w), (cy - oy) / max(1.0, h)
        if self.mirror:
            u = 1 - u
        return vx0 + u * vw, vy0 + v * vh

    def _menu(self, event) -> None:
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_checkbutton(label="See-through (T)", command=lambda: self.toggle("see_through"),
                             variable=tk.BooleanVar(value=self.see_through))
        menu.add_checkbutton(label="Mirror (M)", command=lambda: self.toggle("mirror"), variable=tk.BooleanVar(value=self.mirror))
        menu.add_checkbutton(label="Camera picture (C)", command=lambda: self.toggle("camera"), variable=tk.BooleanVar(value=self.camera))
        menu.add_checkbutton(label="Keep on top (P)", command=lambda: self.toggle("on_top"), variable=tk.BooleanVar(value=self.on_top))
        menu.add_command(label="Fullscreen (F11)", command=self.toggle_full)
        menu.add_separator()
        menu.add_command(label="Close (Esc)", command=self.close)
        menu.tk_popup(event.x_root, event.y_root)

    def _save(self) -> None:
        if self.full:
            return
        try:
            data = {"x": self.root.winfo_x(), "y": self.root.winfo_y(), "w": self.root.winfo_width(),
                    "h": self.root.winfo_height(), "mirror": self.mirror_pref, "see_through": self.see_through,
                    "on_top": self.on_top, "camera": self.camera, "alpha": self.alpha}
            PLACE.write_text(json.dumps(data), encoding="utf-8")
        except Exception:
            pass

    def close(self) -> None:
        self._save()
        try:
            if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass
        self.root.destroy()

    # -------------------------------------------------------------- data
    def read_state(self, now: float) -> None:
        try:
            mtime = self.state_path.stat().st_mtime
        except OSError:
            self.state = {}
            return
        if mtime == self.state_mtime:
            return
        data = _read_json(self.state_path)
        if not isinstance(data, dict):
            return
        self.state_mtime = mtime
        self.state = data
        # a camera that already sends a mirror picture mustn't be flipped again (that made it look backwards)
        want = self.mirror_pref != bool(data.get("camera_mirrored"))
        if want != self.mirror:
            self.mirror = want
            self.dirty = True
        if data.get("seq") == self.state_seq:
            return
        self.state_seq = data.get("seq")
        live: set[str] = set()

        vx0, vy0, vx1, vy1 = data.get("view") or [0.0, 0.0, 1.0, 1.0]  # digital zoom: what part of the picture is shown
        if data.get("view_for", "glass") not in (MODE, "both"):  # you zoomed the other window: this one shows everything
            vx0, vy0, vx1, vy1 = 0.0, 0.0, 1.0, 1.0
        self.zoomed = (vx0, vy0, vx1, vy1) != (0.0, 0.0, 1.0, 1.0) and ZOOMED.exists()
        vw, vh = max(1e-3, vx1 - vx0), max(1e-3, vy1 - vy0)
        self.view = (vx0, vy0, vw, vh)

        def put(key: str, kind: str, box, label: str = "", sub: str = "", color: str = CYAN, tips=None) -> None:
            box = [(box[0] - vx0) / vw, (box[1] - vy0) / vh, (box[2] - vx0) / vw, (box[3] - vy0) / vh]
            tips = [[(x - vx0) / vw, (y - vy0) / vh] for x, y in (tips or [])]
            if box[2] < 0 or box[0] > 1 or box[3] < 0 or box[1] > 1:
                return  # zoomed in somewhere else
            if self.mirror:
                box = [1 - box[2], box[1], 1 - box[0], box[3]]
                tips = [[1 - x, y] for x, y in (tips or [])]
            target = self.targets.get(key)
            if target is None:
                target = Target(key, kind, box, now)
                self.targets[key] = target
            target.goal = list(box)
            target.seen = now
            bw, bh = max(1e-4, box[2] - box[0]), max(1e-4, box[3] - box[1])
            # fingertips are kept relative to their bracket, so they glide with it
            target.label, target.sub, target.color = label, sub, color
            target.tips = [((x - box[0]) / bw, (y - box[1]) / bh) for x, y in (tips or [])]
            live.add(key)

        if data.get("ok") and not data.get("paused"):
            for person in data.get("people") or []:
                name = (person.get("name") or "UNKNOWN").upper()
                if person.get("known"):
                    sub = f"MATCH {int(round(100 * float(person.get('match', 0))))}%" + (" · OWNER" if person.get("owner") else "")
                    color = GREEN if person.get("owner") else CYAN
                else:
                    sub, color = "NOT RECOGNISED", RED
                if person.get("moving"):
                    sub += " · MOVING"
                put(f"face{person.get('id')}", "face", person["face"], name, sub, color)
            for i, hand in enumerate(data.get("hands") or []):
                side = (hand.get("side") or "").upper()
                points = hand.get("points") or hand.get("tips")
                label = f"{len(points)} POINTS" if len(points or []) == 21 else f"{side} HAND"
                sub = " · ".join(x for x in (f"{side} HAND" if len(points or []) == 21 else "", (hand.get("gesture") or "").upper()) if x)
                put(f"hand{side or i}", "hand", hand["box"], label, sub, CYAN, points)
            held_boxes = []
            for i, held in enumerate(data.get("held") or []):
                size = held.get("size_cm")
                sub = f"{size[0]:g} × {size[1]:g} CM · " if size else ""
                put(f"held{held.get('hand', i)}", "held", held["box"],
                    f"HOLDING: {(held.get('item') or held['label']).upper()}",
                    sub + f"{int(round(100 * float(held.get('score', 0))))}% · {str(held.get('hand', '')).upper()} HAND", ORANGE)
                held_boxes.append(held["box"])
            # one name per spot: a guess that sits on your hands, on what you're holding or on what she outlined is
            # left out unless she's quite sure (that's where "remote" for your microphone came from)
            busy = held_boxes + [g.get("box") for g in data.get("hand_guess") or [] if g.get("box")] + \
                [hd.get("box") for hd in data.get("hands") or [] if hd.get("box")]
            o_poly = (getattr(self, "outline", None) or {}).get("poly") or []
            if o_poly:
                busy.append([min(p[0] for p in o_poly), min(p[1] for p in o_poly), max(p[0] for p in o_poly), max(p[1] for p in o_poly)])
            for i, obj in enumerate(data.get("objects") or []):
                if obj["box"] in held_boxes or float(obj.get("score", 0)) < 0.45:
                    continue
                if not obj.get("item") and float(obj.get("score", 0)) < 0.7 and any(_cover(obj["box"], b) > 0.4 for b in busy):
                    continue
                size = obj.get("size_cm")
                put(f"obj{obj['label']}{i}", "object", obj["box"], (obj.get("item") or obj["label"]).upper(),
                    (f"~{size[0]:g} × {size[1]:g} CM" if size else ""), CYAN_DIM)
        for key, target in list(self.targets.items()):
            if key not in live and now - target.seen > 0.5:
                del self.targets[key]
        self.dirty = True

    # -------------------------------------------------------------- drawing
    def _area(self):
        cw, ch = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        if MODE == "glass":  # the picture fills the pane, edge to edge, with a thin margin for the glowing edge
            frame = self.state.get("frame") or {"w": 16, "h": 9}
            _vx, _vy, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))
            aspect = float(frame.get("w", 16)) * vw / max(1.0, float(frame.get("h", 9)) * vh)
            aw, ah = cw - 16, ch - 16
            w, h = (ah * aspect, ah) if aw / ah > aspect else (aw, aw / aspect)
            return (cw - w) / 2, (ch - h) / 2, w, h
        frame = self.state.get("frame") or {"w": 16, "h": 9}
        _vx, _vy, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))
        aspect = float(frame.get("w", 16)) * vw / max(1.0, float(frame.get("h", 9)) * vh)
        if cw / ch > aspect:
            h = ch - 60
            w = h * aspect
        else:
            w = cw - 40
            h = w / aspect
        return (cw - w) / 2, (ch - h) / 2 + 10, w, h

    # Items are made once and then only moved (coords), which is several times cheaper for Tk
    # than deleting and redrawing everything 60 times a second.
    def _item(self, key, kind: str, coords, **opts) -> int:
        entry = self.items.get(key)
        if entry is None or entry[1] != kind:
            if entry is not None:
                self.canvas.delete(entry[0])
            make = getattr(self.canvas, "create_" + kind)
            item = make(*coords, **opts)
            self.items[key] = [item, kind, dict(opts)]
        else:
            item, _kind, old = entry
            self.canvas.coords(item, *coords)
            changed = {k: v for k, v in opts.items() if old.get(k) != v}
            if changed:
                self.canvas.itemconfigure(item, **changed)
                old.update(changed)
        self.used.add(key)
        return self.items[key][0]

    def _brackets(self, key, x0, y0, x1, y1, color, *, width=2, frac=0.22) -> None:
        lx, ly = (x1 - x0) * frac, (y1 - y0) * frac
        for i, (ax, ay, sx, sy) in enumerate(((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1))):
            self._item((key, "corner", i), "line", (ax, ay + sy * ly, ax, ay, ax + sx * lx, ay), fill=color, width=width)

    def _tag(self, key, x, y, label, sub, color, *, left_x=None) -> None:
        """A label with a little leader line. It flips to the other side near the right edge."""
        width = 30 + 9 * max(len(label), int(len(sub or "") * 0.8))
        edge = self.canvas.winfo_width() - 12 - (150 if MODE == "glass" else 0)
        if x + width > edge and left_x is not None:  # flip left before the edge (or the glass window's read-out)
            x = left_x
            self._item((key, "tagline"), "line", (x, y - 4, x - 14, y - 18, x - 26, y - 18), fill=color)
            self._item((key, "label"), "text", (x - 30, y - 18), text=label, fill=color, font=FONT_BIG, anchor="e")
            if sub:
                self._item((key, "sub"), "text", (x - 30, y - 4), text=sub, fill=WHITE, font=FONT, anchor="e")
            return
        self._item((key, "tagline"), "line", (x, y - 4, x + 14, y - 18, x + 26, y - 18), fill=color)
        self._item((key, "label"), "text", (x + 30, y - 18), text=label, fill=color, font=FONT_BIG, anchor="w")
        if sub:
            self._item((key, "sub"), "text", (x + 30, y - 4), text=sub, fill=WHITE, font=FONT, anchor="w")

    def _camera_layer(self, ox, oy, w, h, on: bool) -> None:
        """The camera picture behind everything (only while the eyes are on and it's switched on)."""
        if self.holo is not None or not (self.camera and on and self._preview().exists()):
            if self.cam_photo is not None:
                self.canvas.delete("cam")
                self.cam_photo = None
            return
        now = time.perf_counter()
        fps = self.cam_fps if self.load.factor() < 1.5 else min(self.cam_fps, 10.0)  # your game or a busy PC comes first
        if now - self.cam_checked >= 1.0 / fps:
            self.cam_checked = now
            try:
                mtime = self._preview().stat().st_mtime
                if mtime != self.cam_mtime:
                    self.cam_mtime = mtime
                    img = self._camera_picture(int(w), int(h))
                    if img is None:
                        return  # a half-written picture: skip this one, the next is a moment away
                    if self.cam_photo is not None and getattr(self, "cam_size", None) == img.size:
                        self.cam_photo.paste(img)  # reuse the same picture slot: no new memory every frame
                    else:
                        from PIL import ImageTk

                        self.cam_photo = ImageTk.PhotoImage(img)
                        self.cam_size = img.size
                    if self.canvas.find_withtag("cam"):
                        self.canvas.itemconfigure("cam", image=self.cam_photo)
                        self.canvas.coords("cam", ox, oy)
                    else:
                        self.canvas.create_image(ox, oy, image=self.cam_photo, anchor="nw", tags="cam")
                    self.canvas.tag_lower("cam")
            except Exception:
                pass  # carry on: the next picture will do

    def _preview(self):
        return ZOOMED if getattr(self, "zoomed", False) else PREVIEW

    def _camera_picture(self, w: int, h: int):
        """The camera picture, sized, mirrored and tinted (glass) or dimmed (visual). With OpenCV this is about 6 ms a
        picture instead of about 15 (one pass for the tint, no extra copies), so the mirror can run at 20 a second."""
        from PIL import Image

        w, h = max(1, w), max(1, h)
        try:
            import cv2
            import numpy as np

            f = cv2.imdecode(np.fromfile(str(self._preview()), np.uint8), cv2.IMREAD_COLOR)
            if f is None:
                return None
            f = cv2.resize(f, (w, h), interpolation=cv2.INTER_LINEAR)
            if self.mirror:
                f = cv2.flip(f, 1)
            if MODE == "glass":
                key = (w, h)
                if getattr(self, "tint_key", None) != key:
                    self.tint_key = key
                    self.tint = np.full((h, w, 3), (138, 111, 11), np.uint8)  # GLASS_TINT in blue-green-red
                f = cv2.addWeighted(f, 0.84, self.tint, 0.16, 0)
            else:
                f = cv2.convertScaleAbs(f, alpha=0.8)  # a little dimmer so the lines stand out
            img = Image.frombuffer("RGB", (w, h), cv2.cvtColor(f, cv2.COLOR_BGR2RGB).tobytes(), "raw", "RGB", 0, 1)
        except ImportError:
            from PIL import ImageEnhance

            img = Image.open(self._preview()).convert("RGB")
            if self.mirror:
                img = img.transpose(Image.FLIP_LEFT_RIGHT)
            img = img.resize((w, h), Image.BILINEAR)
            img = Image.blend(img, Image.new("RGB", img.size, GLASS_TINT), 0.16) if MODE == "glass" else ImageEnhance.Brightness(img).enhance(0.8)
        except Exception:
            return None
        if MODE == "glass" and time.perf_counter() - getattr(self, "thumbs_at", 0.0) > 0.3:
            self.thumbs_at = time.perf_counter()
            self._make_thumbs(img)  # the left column's close-ups: 3 times a second is plenty
        return img

    def _mesh_and_body(self, ox, oy, w, h, on: bool) -> None:
        """Face mesh dots and body points: redrawn only when the eyes send new ones (about 3-5 times a second)."""
        seq = self.state.get("seq") if on else None
        if seq == self.extra_seq:
            return
        self.extra_seq = seq
        c = self.canvas
        c.delete("mesh")
        if not on:
            return

        vx0, vy0, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))

        def px(x, y):
            x, y = (x - vx0) / vw, (y - vy0) / vh
            return ox + ((1 - x) if self.mirror else x) * w, oy + y * h

        for x, y in ((self.state.get("face_mesh") or []) if self._face_on() else [])[::2]:
            a, b = px(x, y)
            c.create_rectangle(a, b, a + 1.5, b + 1.5, fill=CYAN, outline="", tags="mesh")
        c.tag_raise("mesh")

    def _body(self, ox, oy, w, h, on: bool, dt: float) -> bool:
        """Body points glide to where the eyes last saw them (every frame, not only when new points arrive), and
        only points the eyes are sure of are drawn. Returns True while they're still moving."""
        target = (self.state.get("body_points") or []) if on else []
        if len(self.body_s) != len(target):
            self.body_s = [[list(pt) for pt in body] for body in target]
        k = 1.0 - pow(0.001, max(0.0, min(0.2, dt)))  # about 90% of the way in a tenth of a second
        moving = False
        for sb, tb in zip(self.body_s, target):
            for sp, tp in zip(sb, tb):
                if sp[2] < 0.45 <= tp[2]:  # a point that just appeared: put it there, don't slide in from the corner
                    sp[0], sp[1] = tp[0], tp[1]
                dx, dy = tp[0] - sp[0], tp[1] - sp[1]
                if abs(dx) + abs(dy) > 0.0015:
                    moving = True
                sp[0] += dx * k
                sp[1] += dy * k
                sp[2] = tp[2]
        vx0, vy0, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))

        def px(x, y):
            x, y = (x - vx0) / vw, (y - vy0) / vh
            return ox + ((1 - x) if self.mirror else x) * w, oy + y * h

        for bi, body in enumerate(self.body_s):
            for li, (a_i, b_i) in enumerate(BODY_LINKS):
                a, b = body[a_i], body[b_i]
                if a[2] > 0.45 and b[2] > 0.45:
                    self._item(("body", bi, "l", li), "line", (*px(a[0], a[1]), *px(b[0], b[1])), fill=GREEN, width=2)
            for pi, (x, y, conf) in enumerate(body):
                if conf > 0.45:
                    a, b = px(x, y)
                    r = 3.5 if pi in (9, 10, 15, 16) else 2.5  # wrists and ankles a bit bigger
                    self._item(("body", bi, "p", pi), "oval", (a - r, b - r, a + r, b + r), outline=GREEN, fill="" if pi else GREEN)
        return moving

    # -------------------------------------------------------------- panels (periodic table, face on/off)
    def _panels_check(self) -> None:
        now = time.perf_counter()
        if now - self.panels_checked < 0.4:
            return
        self.panels_checked = now
        try:
            mtime = PANELS.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime != self.panels_mtime:
            self.panels_mtime = mtime
            self.panels = (_read_json(PANELS) or {}) if mtime else {}
            self.dirty = True
            self._size_request()

    def _size_request(self) -> None:
        """"make the mirror bigger / smaller / full screen / normal size" (said to Silva)."""
        req = (self.panels.get("size") or {}).get(MODE) or {}
        stamp = req.get("t")
        if not stamp or stamp == getattr(self, "size_stamp", None):
            return
        first = getattr(self, "size_stamp", None) is None
        self.size_stamp = stamp
        if first and time.time() - float(stamp) > 15:
            return  # an old request from before this window opened
        how = req.get("how")
        if how == "full":
            if not self.full:
                self.toggle_full()
            return
        if self.full:
            self.toggle_full()
        if how == "normal":
            return
        w, h = self.root.winfo_width(), self.root.winfo_height()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        k = 1.3 if how == "bigger" else 0.75
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        nw, nh = int(max(320, min(sw, w * k))), int(max(200, min(sh, h * k)))
        nx, ny = int(max(0, min(sw - nw, x + (w - nw) / 2))), int(max(0, min(sh - nh, y + (h - nh) / 2)))
        self.root.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self._save()

    def _face_on(self) -> bool:
        return bool((self.panels.get("face") or {}).get(MODE, True))

    def _ptable(self, cw, ch) -> None:
        """The periodic table, over the picture, with cards for the elements you asked about."""
        pt = self.panels.get("periodic") or {}
        if not pt.get("on") or pt.get("window", "visual") not in ("both", MODE):
            if self.table_photo is not None:
                self.canvas.delete("ptable")
                self.table_photo, self.table_key = None, None
            return
        width = int(min(cw - 40, 1100))
        key = (width, tuple(pt.get("highlight") or []))
        if key != self.table_key:
            try:
                import cv2
                from PIL import Image, ImageTk

                from silva.knowledge import elements

                img = elements.render(width, list(pt.get("highlight") or []))
                if img.shape[0] > ch - 40:
                    k = (ch - 40) / img.shape[0]
                    img = cv2.resize(img, (int(img.shape[1] * k), int(img.shape[0] * k)), interpolation=cv2.INTER_AREA)
                self.table_photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
                self.table_key = key
                self.canvas.delete("ptable")
                self.canvas.create_image(cw / 2, ch / 2 + 6, image=self.table_photo, anchor="center", tags="ptable")
            except Exception:
                return
        else:
            self.canvas.coords("ptable", cw / 2, ch / 2 + 6)
        self.canvas.tag_raise("ptable")

    # -------------------------------------------------------------- the glass window
    # A clear pane of glass: what she sees fills it, in its real colours with a cool glassy tint, and
    # the whole window is see-through so your room/desktop shows behind it. Only small, thin
    # read-outs sit on the edges: the picture is the point, not panels.
    def _make_thumbs(self, img) -> None:
        """Tiny close-ups for the thin column on the left edge: your face, your hand, what you're holding."""
        from PIL import ImageTk

        st = self.state
        vx0, vy0, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))
        W, H = img.size
        boxes = {}
        people = st.get("people") or []
        if people and self._face_on():
            boxes["FACE"] = people[0].get("face")
        if st.get("hands"):
            boxes["HAND"] = st["hands"][0].get("box")
        held = (st.get("held") or [{}])[0].get("box") or next((g["box"] for g in st.get("hand_guess") or [] if g.get("taught")), None)
        if held:
            boxes["HOLDING"] = held
        pointing = next((hd for hd in st.get("hands") or [] if hd.get("gesture") == "pointing" and len(hd.get("points") or []) == 21), None)
        if pointing:  # where your finger points, a little past the fingertip
            p = pointing["points"]
            fx, fy = p[8][0] - p[5][0], p[8][1] - p[5][1]
            cx, cy, r = p[8][0] + fx * 2.2, p[8][1] + fy * 2.2, max(0.03, math.hypot(fx, fy) * 2.0)
            boxes["POINTING"] = [cx - r * 0.6, cy - r, cx + r * 0.6, cy + r]
        thumbs = {}
        for label, b in boxes.items():
            if not b:
                continue
            x0, y0, x1, y1 = ((b[0] - vx0) / vw * W, (b[1] - vy0) / vh * H, (b[2] - vx0) / vw * W, (b[3] - vy0) / vh * H)
            if self.mirror:
                x0, x1 = W - x1, W - x0
            pad = 0.25 * max(x1 - x0, y1 - y0)
            box = (int(max(0, x0 - pad)), int(max(0, y0 - pad)), int(min(W, x1 + pad)), int(min(H, y1 + pad)))
            if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                continue
            crop = img.crop(box)
            crop.thumbnail((84, 50))
            thumbs[label] = ImageTk.PhotoImage(crop)
        learned = self._learned_thumb()
        if learned is not None:
            thumbs["LEARNED"] = learned
        self.thumbs = thumbs

    def _learned_thumb(self):
        """The newest thing you taught her, as a tiny picture (looked up every few seconds, not every frame)."""
        now = time.perf_counter()
        if now - getattr(self, "learned_checked", 0.0) < 5.0:
            return getattr(self, "learned_photo", None)
        self.learned_checked = now
        try:
            from PIL import Image, ImageTk

            pics = list((VDIR / "training" / "things").glob("*/*.jpg"))
            newest = max(pics, key=lambda p: p.stat().st_mtime) if pics else None
            if newest is None:
                self.learned_photo, self.learned_name = None, ""
                return None
            if str(newest) != getattr(self, "learned_path", ""):
                img = Image.open(newest).convert("RGB")
                img.thumbnail((84, 50))
                meta = _read_json(newest.with_suffix(".json")) or {}
                self.learned_photo, self.learned_path = ImageTk.PhotoImage(img), str(newest)
                self.learned_name = str(meta.get("name") or newest.parent.name.replace("_", " "))
        except Exception:
            return None
        return getattr(self, "learned_photo", None)

    def _tiles(self, st: dict, on: bool) -> list[tuple[str, str]]:
        """(label, one line under it) for each tile in the glass window's left column."""
        if not on:
            return [(t, "") for t in ("FACE", "HAND", "HOLDING", "POINTING", "BODY", "IN VIEW", "LEARNED")]
        people = st.get("people") or []
        p = people[0] if people and self._face_on() else {}
        mood = ""
        if p.get("expression"):
            pairs = [(k, v) for k, v in p["expression"].items() if isinstance(v, (int, float))]
            mood = max(pairs, key=lambda kv: kv[1])[0] if pairs else ""
        face = (f"{(p.get('name') or 'someone')} {int(round(100 * float(p.get('match', 0))))}%" + (f" {mood}" if mood else "")) if p else ""
        hands = st.get("hands") or []
        hand = f"{hands[0].get('side', '')[:1]} {hands[0].get('gesture', '')}".strip() if hands else ""
        held = (st.get("held") or [None])[0]
        taught = next((g for g in st.get("hand_guess") or [] if g.get("taught")), None)
        holding = (f"{held.get('item') or held['label']} {held.get('pct', '')}%" if held else
                   f"{taught['taught']} {taught['pct']}%" if taught else "")
        o = self.outline or {}
        pointing = (f"{o.get('name')} {o.get('pct', 0)}%" if o.get("name") else "pointing" if any(
            hd.get("gesture") == "pointing" for hd in hands) else "")
        bodies = st.get("body_points") or []
        body = f"{sum(1 for pt in bodies[0] if pt[2] > 0.45)} points" if bodies else ""
        objs = st.get("objects") or []
        view = f"{len(objs)} thing{'s' if len(objs) != 1 else ''}" if objs else ""
        learned = getattr(self, "learned_name", "")
        return [("FACE", face), ("HAND", hand), ("HOLDING", holding), ("POINTING", pointing), ("BODY", body), ("IN VIEW", view),
                ("LEARNED", learned)]

    def _mini_body(self, key, x, y, st: dict) -> None:
        """A tiny stick figure of your body points inside a tile."""
        bodies = st.get("body_points") or []
        if not bodies:
            return
        pts = bodies[0]
        good = [(px_, py_) for px_, py_, c in pts if c > 0.45]
        if len(good) < 4:
            return
        x0, x1 = min(p[0] for p in good), max(p[0] for p in good)
        y0, y1 = min(p[1] for p in good), max(p[1] for p in good)
        s_ = min(80 / max(1e-3, x1 - x0), 46 / max(1e-3, y1 - y0))

        def at(px_, py_):
            u = (px_ - x0) * s_
            return (x + 44 + ((x1 - x0) * s_ / 2 - u if self.mirror else u - (x1 - x0) * s_ / 2), y + 3 + (py_ - y0) * s_)

        for k, (a, b) in enumerate(BODY_LINKS):
            if a < len(pts) and b < len(pts) and pts[a][2] > 0.45 and pts[b][2] > 0.45:
                self._item(key + ("bl", k), "line", (*at(pts[a][0], pts[a][1]), *at(pts[b][0], pts[b][1])), fill=GREEN, width=1)

    def _glass_edge(self, ox, oy, w, h) -> None:
        """The pane's thin glowing edge: a bright line with a softer one just outside it, and cut corners."""
        c = 16
        for key, pad, color, width in (("g_glow", 3, GLASS_GLOW, 3), ("g_edge", 0, CYAN, 1)):
            x0, y0, x1, y1 = ox - pad, oy - pad, ox + w + pad, oy + h + pad
            self._item(key, "line", (x0 + c, y0, x1 - c, y0, x1, y0 + c, x1, y1 - c, x1 - c, y1, x0 + c, y1, x0, y1 - c,
                                     x0, y0 + c, x0 + c, y0), fill=color, width=width)

    def _glass_frame(self, ox, oy, w, h, on: bool, now: float) -> None:
        """Small read-outs on the pane's edges, drawn over the picture."""
        st = self.state if on else {}
        self._glass_edge(ox, oy, w, h)
        if w < 300:
            return
        # left edge: a column of close-ups and read-outs (as many as fit): face, hand, holding, pointing, body, in view, learned
        tiles = self._tiles(st, on)
        step = 86
        fit = max(1, int((h - 70) // step))
        for i, (label, sub) in enumerate(tiles[:fit]):
            x, y = ox + 10, oy + 22 + i * step
            photo = self.thumbs.get(label) if on else None
            self._item(("g_th", i, "box"), "rectangle", (x, y, x + 88, y + 52), outline=CYAN if (photo or sub) else CYAN_DIM)
            self._item(("g_th", i, "t"), "text", (x, y + 61), text=label, fill=CYAN, font=FONT_SMALL, anchor="w")
            self._item(("g_th", i, "s"), "text", (x, y + 73), text=sub[:22], fill=WHITE, font=FONT_SMALL, anchor="w")
            if photo is not None:
                self._item(("g_th", i, "img"), "image", (x + 44, y + 26), image=photo, anchor="center")
            elif label == "BODY" and on:
                self._mini_body(("g_th", i), x, y, st)
            elif label == "IN VIEW" and on:
                things = [str(o.get("item") or o.get("label")) for o in st.get("objects") or []][:3] or ["(nothing)"]
                for k, thing in enumerate(things):
                    self._item(("g_th", i, "obj", k), "text", (x + 6, y + 10 + k * 14), text=thing[:13], fill=CYAN, font=FONT_SMALL, anchor="w")
        # top right: what she recognises, small
        held = (st.get("held") or [None])[0]
        taught = next((g for g in st.get("hand_guess") or [] if g.get("taught")), None)
        people = st.get("people") or []
        if held:
            name, pct = held.get("item") or held["label"], int(held.get("pct") or round(float(held.get("score", 0)) * 100))
        elif taught:
            name, pct = taught["taught"], taught["pct"]
        elif people and self._face_on():
            name, pct = (people[0].get("name") or "someone"), int(round(float(people[0].get("match", 0)) * 100))
        else:
            name, pct = ("scanning" if on else ""), 0
        rx, ry = ox + w - 12, oy + 16
        self._item("g_rec_name", "text", (rx, ry), text=str(name).upper()[:22], fill=CYAN, font=FONT_BIG, anchor="ne")
        self._item("g_rec_pct", "text", (rx, ry + 20), text=f"{pct}% MATCH" if pct else "", fill=WHITE, font=FONT, anchor="ne")
        bar_w = 120
        self._item("g_rec_track", "line", (rx - bar_w, ry + 40, rx, ry + 40), fill=CYAN_DIM, width=2)
        self._item("g_rec_fill", "line", (rx - bar_w, ry + 40, rx - bar_w + bar_w * pct / 100.0, ry + 40), fill=CYAN, width=2)
        # bottom left: a small turning ring (shows she's live)
        cx, cy, r = ox + 26, oy + h - 26, 11
        self._item("g_ring", "oval", (cx - r, cy - r, cx + r, cy + r), outline=CYAN if on else CYAN_DIM, width=2)
        self._item("g_ring_arc", "arc", (cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5), start=round(self.spin * 60 % 360, 1),
                   extent=70, style="arc", outline=CYAN if on else CYAN_DIM, width=1)
        self._item("g_ring_dot", "oval", (cx - 3, cy - 3, cx + 3, cy + 3), fill=CYAN if on else CYAN_DIM, outline="")
        # bottom: a thin scale of ticks along the pane, with a marker that follows your motion
        sx0, sx1, sy = ox + 50, ox + w - 14, oy + h - 14
        self._item("g_scale", "line", (sx0, sy, sx1, sy), fill=CYAN_DIM)
        n = 40
        for i in range(n + 1):
            x = sx0 + (sx1 - sx0) * i / n
            self._item(("g_tick", i), "line", (x, sy, x, sy - (7 if i % 5 == 0 else 3)), fill=CYAN_DIM)
        motion = min(1.0, float((st.get("motion") or {}).get("level", 0)) * 25)
        mx = sx0 + (sx1 - sx0) * motion
        self._item("g_mark", "polygon", (mx - 4, sy + 6, mx + 4, sy + 6, mx, sy), fill=CYAN, outline="")
        bodies = sum(1 for b in st.get("body_points") or [] for pt in b if pt[2] > 0.45)
        line = f"HANDS {len(st.get('hands') or [])}  ·  BODY {bodies}  ·  FACES {len(people)}" if on else ""
        self._item("g_count", "text", (sx1, sy - 12), text=line, fill=CYAN, font=FONT_SMALL, anchor="se")

    # -------------------------------------------------------------- hand modes (silva/vision/hand_play.py)
    def _hand_mode(self) -> str:
        return str((self.panels.get("hands") or {}).get(MODE) or "")

    def _instrument_flags(self, flags: dict, mode: str) -> None:
        """"make my own guitar" (start empty), "this is a harp" (name and save it), "bring up my harp" (load it),
        "the normal guitar" (six strings back). Instruments are kept in ~/.silva/vision/instruments/."""
        seen = self.hand_flags.setdefault("instrument", {})
        for key in ("custom", "named", "loaded", "reset"):
            stamp = flags.get(key)
            if not stamp or stamp == seen.get(key):
                continue
            first = key not in seen
            seen[key] = stamp
            if first and time.time() - float(stamp) > 20:
                continue  # an old request from before this window opened
            folder = VDIR / "instruments"
            if key == "custom":
                self.strings.custom(self.hp.kind_of(flags.get("kind", "")))
            elif key == "reset":
                self.strings.set_strings(self.hp.default_strings())
                self.strings.kind, self.strings.name = "guitar", ""
            elif key == "named":
                name = str(flags.get("name") or "guitar")
                self.strings.name, self.strings.kind = name, self.hp.kind_of(name)
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                    slug = "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")[:40] or "instrument"
                    (folder / f"{slug}.json").write_text(json.dumps(self.strings.saved()), encoding="utf-8")
                except OSError:
                    pass
            elif key == "loaded":
                slug = "".join(c if c.isalnum() else "_" for c in str(flags.get("load", "")).lower()).strip("_")[:40]
                data = _read_json(folder / f"{slug}.json") or {}
                if data.get("strings"):
                    self.strings.set_strings(data["strings"])
                    self.strings.name, self.strings.kind = str(data.get("name") or ""), str(data.get("kind") or "guitar")
            self.dirty = True

    def _hand_modes(self, ox, oy, w, h, on: bool, now: float) -> None:
        """Draw-in-the-air lines, the guitar strings, and the outline rings."""
        mode = self._hand_mode()
        px = self._view_px(ox, oy, w, h)
        flags = self.panels.get("hand_flags") or {}
        try:  # the guitar's volume (0-100%), set by voice
            self.hp.VOLUME[0] = max(0.0, min(1.0, float(flags.get("volume", 40)) / 100.0))
        except (TypeError, ValueError):
            pass
        if int(flags.get("clear_all", 0)) != self.hand_flags.setdefault("clear_all", int(flags.get("clear_all", 0))):
            self.hand_flags["clear_all"] = int(flags.get("clear_all", 0))
            self.sketch.clear()  # "get rid of what I drew", whatever mode is on
        if int(flags.get("clear", 0)) != self.hand_flags["clear"]:
            self.hand_flags["clear"] = int(flags.get("clear", 0))
            if mode == "strings":
                self.strings.custom(self.strings.kind)  # no strings: draw new ones
            else:
                self.sketch.clear()
        if int(flags.get("undo", 0)) != self.hand_flags["undo"]:
            self.hand_flags["undo"] = int(flags.get("undo", 0))
            if mode == "strings":
                self.strings.undo()  # the last string you drew
            else:
                self.sketch.undo()
        self._instrument_flags(flags, mode)
        dt, self.hand_at = now - self.hand_at, now
        hands = (self.state.get("hands") or []) if on else []
        fresh = self.state.get("seq") != self.hand_seq
        self.hand_seq = self.state.get("seq")
        if mode == "draw" and fresh:
            self.sketch.update(hands)
        if mode == "strings":
            self.strings.update(hands if fresh else [], dt)
        else:
            self.hp.MIXER.idle()  # no strings up: the sound stream closes after a few quiet seconds
        # drawn lines stay up (even after you switch to another mode) until you clear them
        for i, stroke in enumerate(self.sketch.strokes):
            flat = [c for x, y in stroke["pts"] for c in px(x, y)]
            if len(flat) >= 4:
                self._item(("hp_line", i), "line", flat, fill=stroke["color"], width=5, smooth=True, capstyle="round")
        if mode == "draw":
            for j, (x, y) in enumerate(getattr(self.sketch, "eraser", [])):  # the fist eraser, so you see where it rubs out
                cx, cy = px(x, y)
                self._item(("hp_eraser", j), "oval", (cx - 26, cy - 26, cx + 26, cy + 26), outline=ORANGE, width=2, dash=(4, 3))
            for j, (x, y) in enumerate(self.sketch.pen()):
                cx, cy = px(x, y)
                self._item(("hp_pen", j), "oval", (cx - 7, cy - 7, cx + 7, cy + 7), outline=WHITE, width=2)
            self._item("hp_help", "text", (ox + w / 2, oy + 18),
                       text="DRAW · pinch to draw · fist rubs lines out · wave an open hand to wipe it all",
                       fill=CYAN, font=FONT_BIG)
        if mode == "strings":
            for s_i, pts in enumerate(self.strings.lines(now)):
                flat = [c for x, y in pts for c in px(x, y)]
                ring = self.strings.ring[s_i]
                color = ORANGE if ring > 0.2 or self.strings.bend[s_i] else "#c9d7e0"
                hz = self.strings.strings[s_i]["hz"]
                self._item(("hp_str", s_i), "line", flat, fill=color, width=2 + (2 if hz < 120 else 1 if hz < 200 else 0))
                ex, ey = px(*self.strings.strings[s_i]["a"])
                self._item(("hp_note", s_i), "text", (ex, ey - 10), text=self.hp._name(hz), fill=CYAN_DIM, font=FONT)
            for k, new in enumerate(self.strings.drawing.values()):  # a string you're pulling out right now
                (ax, ay), (bx, by) = px(*new["a"]), px(*new["b"])
                self._item(("hp_new", k), "line", (ax, ay, bx, by), fill=GREEN, width=2, dash=(6, 4))
            title = (self.strings.name or self.strings.kind).upper()
            building = not self.strings.name and len(self.strings.strings) != 6
            help_text = (f"{title} · pinch and pull to add a string · swipe to play · say \"this is a ...\" to name it" if building
                         else f"{title} · swipe to pluck · pinch, pull and let go to stretch a note · pinch in empty space to add a string")
            self._item("hp_help", "text", (ox + w / 2, oy + 18), text=help_text, fill=CYAN, font=FONT_BIG)
            if self.strings.last_note:
                self._item("hp_last", "text", (ox + w / 2, oy + h - 40), text=self.strings.last_note, fill=ORANGE,
                           font=("Consolas", 26, "bold"))
        if mode == "outline":
            self._item("hp_help", "text", (ox + w / 2, oy + 18), text="OUTLINE · point at something and hold still",
                       fill=CYAN, font=FONT_BIG)
        self._outline_layer(px, now)

    def _outline_layer(self, px, now: float) -> None:
        if now - self.outline_checked > 0.08:  # (her eyes move it about 10 times a second while they follow the thing)
            self.outline_checked = now
            try:
                mtime = OUTLINE.stat().st_mtime
            except OSError:
                mtime = 0.0
            if mtime and mtime != self.outline_mtime:
                self.outline_mtime = mtime
                data = _read_json(OUTLINE) or {}
                if data.get("poly") and float(data.get("until", 0)) > time.time():
                    same = self.outline is not None and data.get("t") == self.outline.get("t")
                    if not same:
                        self.outline_seen = now
                        self.outline_shift = (0.0, 0.0)
                        self.outline_poly = [tuple(p) for p in data["poly"]]
                    self.outline = data
        o = self.outline
        if o is None:
            self.outline_box = None
            return
        if time.time() > float(o.get("until", 0)):  # done: the line closes
            self.outline, self.outline_box = None, None
            return
        target = [tuple(p) for p in o["poly"]]
        cur = getattr(self, "outline_poly", target)
        if len(cur) != len(target):
            cur = target
        cur = [(a[0] + (b[0] - a[0]) * 0.35, a[1] + (b[1] - a[1]) * 0.35) for a, b in zip(cur, target)]  # glide after it
        self.outline_poly = cur
        cxn, cyn = sum(p[0] for p in cur) / len(cur), sum(p[1] for p in cur) / len(cur)
        od = getattr(self, "outline_drag", None)
        sx, sy = (od[2], od[3]) if od else getattr(self, "outline_shift", (0.0, 0.0))

        def at(x, y):
            a, b = px(x, y)
            return a + sx, b + sy

        age = now - self.outline_seen
        for k, (ring, strength) in enumerate(self.hp.rings(cur, (cxn, cyn), age)):
            flat = [c for x, y in ring + ring[:1] for c in at(x, y)]
            final = strength >= 1.0
            color = (GREEN if o.get("name") else ORANGE) if final else (CYAN if strength > 0.6 else CYAN_DIM)
            self._item(("hp_ring", k), "line", flat, fill=color, width=3 if final else 1, dash="" if final else (4, 3))
        pts = [at(x, y) for x, y in cur]
        self.outline_box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        if age > 1.1 or od:
            cx = (self.outline_box[0] + self.outline_box[2]) / 2
            top = self.outline_box[3] + 44  # under the outline: your pointing hand is usually above it
            if top > self.canvas.winfo_height() - 70:  # no room under it: put the label above it
                top = self.outline_box[1] - 6
            climb = min(1.0, (age - 1.1) / 0.8) if age > 1.1 else 1.0
            name = str(o.get("name") or "").upper()
            if od:
                label, sub = "DROP IT ON THE THING", "I'LL OUTLINE WHAT'S THERE AND ASK YOU"
            elif o.get("kind") == "memory":
                label, sub = f"MEMORY: {name}", f"{o.get('samples', 1)} LOOK(S) · THE SHAPE I KNOW IT BY"
            elif name:
                label = f"{name} · {int(o.get('pct', 0) * climb)}%"
                sub = f"SHAPE {int(o.get('shape', 0) * climb)}%  ·  LOOKS {int(o.get('look', 0) * climb)}%"
            else:
                label = "WHAT IS IT?" if o.get("ask") else ("NOT SURE · " + (f"MAYBE {o['guess'].upper()} · " if o.get("guess") else "")
                                                             + "TELL ME WHAT IT IS")
                sub = "DRAG ME ONTO THE RIGHT THING IF I'M WRONG"
            self._item("hp_olabel", "text", (cx, top - 30), text=label, fill=GREEN if name and not od else ORANGE, font=FONT_BIG)
            self._item("hp_osub", "text", (cx, top - 12), text=sub, fill=WHITE, font=FONT)

    def _view_px(self, ox, oy, w, h):
        vx0, vy0, vw, vh = getattr(self, "view", (0.0, 0.0, 1.0, 1.0))

        def px(x, y):
            x, y = (x - vx0) / vw, (y - vy0) / vh
            return ox + ((1 - x) if self.mirror else x) * w, oy + y * h
        return px

    def _hand_guesses(self, ox, oy, w, h, on: bool) -> None:
        """What she thinks is in your hand when it isn't one of the 80 kinds she knows: "multimeter 86%",
        or "maybe a cup 42%: say what it is"."""
        if not on or self.state.get("held"):
            return
        px = self._view_px(ox, oy, w, h)
        for i, g in enumerate(self.state.get("hand_guess") or []):
            b = g.get("box") or [0, 0, 0, 0]
            (x0, y0), (x1, y1) = px(b[0], b[1]), px(b[2], b[3])
            x0, x1 = min(x0, x1), max(x0, x1)
            if g.get("taught"):
                label, sub, color = f"{g['taught']}", f"{g['pct']}% sure · {g.get('samples', 1)} picture(s) taught", GREEN
            elif g.get("guess") and g.get("guess_pct", 0) >= 15:
                label, sub, color = f"maybe {g['guess']}", f"{g['guess_pct']}% · say what it is and I'll learn it", ORANGE
            else:
                continue
            poly = g.get("poly") or []
            if len(poly) >= 3:  # the thing itself, traced (not a box around your whole hand)
                flat = [v for x, y in poly for v in px(float(x), float(y))]
                self._item(("guess", i, "poly"), "polygon", flat, outline=color, fill="", width=2)
            else:
                self._brackets(("guess", i), x0, y0, x1, y1, color, width=1, frac=0.2)
            self._tag(("guess", i), x1 + 6, y0 + 4, label, sub, color, left_x=x0 - 6)

    def _overlay(self, ox, oy, w, h) -> None:
        """Things a program you asked her to make draws here (see silva_view in its folder)."""
        try:
            mtime = OVERLAY.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime != self.overlay_mtime:
            self.overlay_mtime = mtime
            self.overlay = (_read_json(OVERLAY) or {}) if mtime else {}
        data = self.overlay
        if not data or time.time() - float(data.get("time", 0)) > 5 or (data.get("window") not in (None, "both", MODE)):
            return
        px = self._view_px(ox, oy, w, h)
        for i, it in enumerate((data.get("items") or [])[:60]):
            kind, color = it.get("kind"), str(it.get("color") or CYAN)
            try:
                if kind == "text":
                    x, y = px(float(it["x"]), float(it["y"]))
                    self._item(("ov", i), "text", (x, y), text=str(it.get("text", ""))[:80], fill=color, font=FONT_BIG, anchor="w")
                elif kind == "box":
                    (x0, y0), (x1, y1) = px(float(it["x0"]), float(it["y0"])), px(float(it["x1"]), float(it["y1"]))
                    self._item(("ov", i), "rectangle", (x0, y0, x1, y1), outline=color, width=2)
                elif kind == "line":
                    self._item(("ov", i), "line", (*px(float(it["x0"]), float(it["y0"])), *px(float(it["x1"]), float(it["y1"]))),
                               fill=color, width=2)
                elif kind == "dot":
                    x, y = px(float(it["x"]), float(it["y"]))
                    r = float(it.get("r", 5))
                    self._item(("ov", i), "oval", (x - r, y - r, x + r, y + r), fill=color, outline="")
            except (KeyError, TypeError, ValueError):
                continue

    # -------------------------------------------------------------- hologram
    def _holo_check(self, now: float) -> None:
        """Read holo.json (a few times a second): load a new model, run a spoken action once."""
        if now - self.holo_checked < 0.25:
            return
        self.holo_checked = now
        try:
            mtime = HOLO.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self.holo_mtime:
            return
        self.holo_mtime = mtime
        req = _read_json(HOLO) if mtime else {}
        if not isinstance(req, dict):
            return
        old, self.holo_req = self.holo_req, req
        if not req.get("active"):
            self._holo_off()
            return
        try:
            from silva.vision import holo
        except Exception:
            return
        key = json.dumps(req.get("source") or {}, sort_keys=True)
        if self.holo is None or self.holo.get("key") != key:
            model = holo.load(req.get("source") or {})
            if model is None or not model.parts:
                self._holo_off()
                return
            self.holo = {"model": model, "view": holo.View(), "hands": holo.Gestures(), "key": key, "sch_key": None,
                         "spin_on": True}
        self.dirty = True
        if req.get("do") and req.get("do_seq") != old.get("do_seq"):
            self._holo_do(str(req["do"]))

    def _holo_do(self, action: str) -> None:
        v = self.holo["view"] if self.holo else None
        if v is None:
            return
        if action == "explode":
            v.explode_goal = 1.0
        elif action == "assemble":
            v.explode_goal = 0.0
        elif action == "open":
            v.open_goal = 1.0
        elif action == "close":
            v.open_goal = 0.0
        elif action == "bigger":
            v.zoom_goal = min(6.0, v.zoom_goal * 1.5)
        elif action == "smaller":
            v.zoom_goal = max(0.3, v.zoom_goal / 1.5)
        elif action == "spin":
            v.spin = 0.0 if v.spin else 0.25
        elif action == "reset":
            v.explode_goal = v.open_goal = 0.0
            v.zoom_goal = 1.0
            v.build = None
        elif action == "build_off":
            v.build = None
        elif action == "still":  # "keep it still"
            v.spin = 0.0
        elif action.startswith("build_"):  # step-by-step building: the next piece drops into place
            try:
                k = int(action.split("_", 1)[1])
            except ValueError:
                return
            v.explode_goal = v.open_goal = 0.0
            v.spin = 0.12
            v.build, v.build_anim = k, 0.0 if k != v.build else v.build_anim

    def _holo_off(self) -> None:
        if self.holo is not None:
            self.canvas.delete("holo")
            self.canvas.delete("schematic")
            self.holo = None
            self.holo_photo = self.sch_photo = None
            self.dirty = True

    def _holo_hands(self, now: float) -> None:
        """Your hands (from the eyes) move the hologram. Only reads them when the eyes sent new ones."""
        if self.holo is None or self.state.get("seq") == self.holo_hand_seq:
            return
        self.holo_hand_seq = self.state.get("seq")
        hands = []
        for hd in self.state.get("hands") or []:
            pts = hd.get("points") or []
            if len(pts) != 21:
                continue
            if self.mirror:  # match what you see: moving your hand right moves it right on screen
                pts = [[1.0 - x, y] for x, y in pts]
            hands.append({"side": hd.get("side", ""), "points": pts, "gesture": hd.get("gesture", "")})
        event = self.holo["hands"].update(hands, self.holo["view"], time.monotonic())
        if event == "dismiss":
            try:
                data = dict(self.holo_req, active=False, time=time.time())
                HOLO.write_text(json.dumps(data), encoding="utf-8")
            except OSError:
                pass
            self._holo_off()

    def _holo_layer(self, ox, oy, w, h, on: bool) -> None:
        if self.holo is None:
            return
        try:
            import cv2
            import numpy as np
            from PIL import Image, ImageTk

            from silva.vision import holo
        except Exception:
            self._holo_off()
            return
        cw, ch = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        show_sheet = bool(self.holo_req.get("schematic", True)) and cw > 700
        sheet_w = int(min(cw * 0.36, 560)) if show_sheet else 0
        ox, oy = 14, 40  # the hologram gets the whole window left of the sheet
        w, h = max(200, cw - 28 - (sheet_w + 14 if show_sheet else 0)), max(150, ch - 80)
        # the camera picture behind it (mirrored like the HUD)
        bg = None
        if on and self.camera:
            try:
                mtime = PREVIEW.stat().st_mtime
                if mtime != self.holo_bg_mtime:
                    self.holo_bg_mtime = mtime
                    img = cv2.imread(str(PREVIEW))
                    self.holo_bg = cv2.flip(img, 1) if (img is not None and self.mirror) else img
                bg = self.holo_bg
            except OSError:
                bg = None
        scale = min(1.0, 1100.0 / max(1.0, w))  # big windows: draw smaller and stretch (keeps it light)
        rw, rh = max(64, int(w * scale)), max(64, int(h * scale))
        if bg is not None:  # fill the space without stretching: cut the camera picture to the same shape
            bh, bw = bg.shape[:2]
            want = rw / rh
            if bw / bh > want:
                cut = int(bh * want)
                bg = bg[:, (bw - cut) // 2:(bw - cut) // 2 + cut]
            else:
                cut = int(bw / want)
                bg = bg[(bh - cut) // 2:(bh - cut) // 2 + cut]
            bg = cv2.resize(bg, (rw, rh), interpolation=cv2.INTER_AREA)
        frame = holo.render(self.holo["model"], self.holo["view"], (rw, rh), bg)
        if (rw, rh) != (int(w), int(h)):
            frame = cv2.resize(frame, (max(1, int(w)), max(1, int(h))), interpolation=cv2.INTER_LINEAR)
        self.holo_photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        if self.canvas.find_withtag("holo"):
            self.canvas.itemconfigure("holo", image=self.holo_photo)
            self.canvas.coords("holo", ox, oy)
        else:
            self.canvas.create_image(ox, oy, image=self.holo_photo, anchor="nw", tags="holo")
        self.canvas.tag_lower("holo")
        # the schematic sheet (drawn once per model / size)
        v = self.holo["view"]
        shown = "opened" if v.open_goal > 0.5 else ("exploded" if v.explode_goal > 0.5 else "assembled")
        sheet_h = int(sheet_w * 680 / 720)
        if sheet_h > ch - 70:
            sheet_h = max(100, ch - 70)
            sheet_w = int(sheet_h * 720 / 680)
        sch_key = (self.holo["key"], sheet_w, sheet_h, shown) if show_sheet else None
        if sch_key != self.holo.get("sch_key"):
            self.holo["sch_key"] = sch_key
            self.canvas.delete("schematic")
            self.sch_photo = None
            if sch_key:
                sheet = holo.schematic(self.holo["model"], (720, 680), shown=shown)  # full size, then shrunk: always readable
                sheet = cv2.resize(sheet, (sheet_w, sheet_h), interpolation=cv2.INTER_AREA)
                self.sch_photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB)))
                self.canvas.create_image(cw - sheet_w - 14, 44, image=self.sch_photo, anchor="nw", tags="schematic")
        elif sch_key and self.canvas.find_withtag("schematic"):
            self.canvas.coords("schematic", cw - sheet_w - 14, 44)
        del np
        self._item("holo_tip", "text", (ox + 8, oy + h - 12),
                   text="PINCH+DRAG turn · 2 PINCHES zoom · 2 FISTS pull apart · FIST→OPEN open · SWIPE away",
                   fill=CYAN_DIM, font=FONT, anchor="w")

    def draw(self, now: float) -> None:
        c = self.canvas
        self.used = set()
        ox, oy, w, h = self._area()
        cw, ch = c.winfo_width(), c.winfo_height()
        st = self.state
        on = bool(st.get("ok")) and not st.get("paused") and time.time() - float(st.get("time", 0)) < 4
        self._panels_check()
        if (self.panels.get("plain") or {}).get(MODE):  # "make the mirror basic": just you, nothing drawn on top
            self._camera_layer(ox, oy, w, h, on)
            if MODE == "glass":
                self._glass_edge(ox, oy, w, h)
            if self.table_photo is not None:
                self.canvas.delete("ptable")
                self.table_photo, self.table_key = None, None
            self.canvas.delete("outline")
            for key in [key for key in self.items if key not in self.used]:
                c.delete(self.items.pop(key)[0])
            return
        if MODE == "glass":
            self._glass_frame(ox, oy, w, h, on, now)
        self._camera_layer(ox, oy, w, h, on)
        self._holo_layer(ox, oy, w, h, on)
        self._mesh_and_body(ox, oy, w, h, on)
        self.body_moving = self._body(ox, oy, w, h, on, now - getattr(self, "body_at", now))
        self.body_at = now
        self._hand_guesses(ox, oy, w, h, on)
        self._hand_modes(ox, oy, w, h, on, now)
        self._overlay(ox, oy, w, h)
        if MODE != "glass":
            self._brackets("frame", 8, 8, cw - 8, ch - 8, CYAN_DIM, width=1, frac=0.05)
        if MODE != "glass" or self.holo is not None:
            self._item("header", "text", (20, 22), text="SILVA // HOLOGRAM · " + str(self.holo_req.get("name", "")).upper()
                       if self.holo is not None else "SILVA // VISION", fill=CYAN, font=FONT_BIG, anchor="w")
        if self.holo is not None and not on:
            self._item("big", "text", (cw / 2, ch - 44), text="EYES OFF · say \"turn on your eyes\" to use your hands",
                       fill=CYAN_DIM, font=FONT)
        elif not st or (not on and not st.get("paused")):
            status = st.get("error") if st and not st.get("ok") else "OFFLINE"
            self._item("big", "text", (cw / 2, ch / 2), text="VISION OFFLINE", fill=CYAN_DIM, font=("Consolas", 22, "bold"))
            self._item("small", "text", (cw / 2, ch / 2 + 30), text=f"{status}  ·  say \"turn on your eyes\"", fill=CYAN_DIM, font=FONT)
        elif st.get("paused"):
            mine = st.get("paused_by") == "you"
            self._item("big", "text", (cw / 2, ch / 2), text="PAUSED" if mine else "CAMERA IN USE", fill=ORANGE, font=("Consolas", 22, "bold"))
            self._item("small", "text", (cw / 2, ch / 2 + 30), text='say "resume the vision"' if mine else
                       "another Silva feature is using the camera", fill=CYAN_DIM, font=FONT)
        if on:
            people = st.get("people") or []
            motion = float((st.get("motion") or {}).get("level", 0))
            bars = min(10, int(motion * 250))
            meter = "█" * bars + "░" * (10 - bars)
            info = f"FACES {len(people)}   HANDS {len(st.get('hands') or [])}   MOTION {meter}"
            if MODE != "glass":
                self._item("info", "text", (cw - 20, 22), text=info, fill=CYAN, font=FONT, anchor="e")
            bg = st.get("background") or {}
            things = ", ".join(bg.get("things") or []) or "nothing"
            held = ", ".join((x.get("item") or x["label"]) + (f" {x['pct']}%" if x.get("pct") else "") for x in st.get("held") or []) \
                or ", ".join(f"{g['taught']} {g['pct']}%" for g in st.get("hand_guess") or [] if g.get("taught")) or "nothing"
            if MODE != "glass":
                self._item("bg", "text", (20, ch - 20), text=f"LIGHT {str(bg.get('light', '')).upper()}   ·   IN VIEW: {things}",
                           fill=CYAN_DIM, font=FONT, anchor="w")
            if MODE != "glass":
                self._item("held", "text", (cw - 20, ch - 20), text=f"HOLDING: {held}",
                           fill=ORANGE if st.get("held") else CYAN_DIM, font=FONT, anchor="e")
            mc = st.get("motion_capture") or {}
            doing = (mc.get("taught") or mc.get("label") or "").upper()
            if mc.get("recording") or doing:
                self._item("rec", "text", (cw / 2, ch - 20), text=("● REC   " if mc.get("recording") else "") + doing,
                           fill=RED if mc.get("recording") else GREEN, font=FONT_BIG)
            if st.get("learning"):
                self._item("learning", "text", (cw / 2, 44), text="LEARNING A FACE · LOOK AT THE CAMERA", fill=GREEN, font=FONT_BIG)
        hands = {t.key: t for t in self.targets.values() if t.kind == "hand"}
        face_on = self._face_on()
        for t in self.targets.values():
            k = t.key
            if t.kind == "face" and not face_on:
                continue  # you turned the face overlay off for this window
            bx0, by0 = ox + t.box[0] * w, oy + t.box[1] * h
            bx1, by1 = ox + t.box[2] * w, oy + t.box[3] * h
            x0, y0, x1, y1 = bx0, by0, bx1, by1
            age = now - t.born
            if age < LOCK_SECONDS:  # lock-on: the brackets close in from bigger
                grow = 1.0 + 0.6 * (1.0 - age / LOCK_SECONDS) ** 2
                cx, cy, hw, hh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2 * grow, (y1 - y0) / 2 * grow
                x0, y0, x1, y1 = cx - hw, cy - hh, cx + hw, cy + hh
            if t.kind == "face":
                self._brackets(k, x0, y0, x1, y1, t.color, width=2)
                cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, max(x1 - x0, y1 - y0) * 0.62
                for i in range(3):  # slow turning tick ring
                    start = (self.spin * 40 + i * 120) % 360
                    self._item((k, "arc", i), "arc", (cx - r, cy - r, cx + r, cy + r), start=round(start, 1), extent=40,
                               style="arc", outline=t.color)
                self._tag(k, x1 + 6, y0 + 4, t.label, t.sub, t.color, left_x=x0 - 6)
            elif t.kind == "hand":
                self._brackets(k, x0, y0, x1, y1, t.color, width=1, frac=0.3)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                self._item((k, "dot"), "oval", (cx - 4, cy - 4, cx + 4, cy + 4), outline=t.color)
                self._item((k, "tl"), "line", (cx - 10, cy, cx - 5, cy), fill=t.color)
                self._item((k, "tr"), "line", (cx + 5, cy, cx + 10, cy), fill=t.color)
                pts = [(bx0 + tx * (bx1 - bx0), by0 + ty * (by1 - by0)) for tx, ty in t.tips]
                if len(pts) == 21:  # the whole hand: joints joined up like a skeleton
                    for i, (a, b) in enumerate(HAND_LINKS):
                        self._item((k, "bone", i), "line", (*pts[a], *pts[b]), fill=WHITE, width=1)
                for i, (px, py) in enumerate(pts):
                    r = 3 if i in (4, 8, 12, 16, 20) else 2
                    self._item((k, "tip", i), "oval", (px - r, py - r, px + r, py + r), fill=WHITE if len(pts) == 21 else t.color,
                               outline="")
                if len(pts) == 21:  # "21 points" tag with a line to the palm, like in your picture
                    px, py = pts[9]
                    left = px < (ox + w / 2)
                    tx = (x0 - 50) if left else (x1 + 50)
                    room = 150  # keep the tag on the screen
                    if left and tx - room < 12:
                        left, tx = False, x1 + 50
                    if not left and tx + room > self.canvas.winfo_width() - 12:
                        left, tx = True, x0 - 50
                    self._item((k, "lead"), "line", (px, py, tx, y0 + 30), fill=WHITE)
                    self._item((k, "pill"), "text", (tx + (-6 if left else 6), y0 + 30), text=t.label.lower(), fill=WHITE,
                               font=FONT_BIG, anchor="e" if left else "w")
                    self._item((k, "pillsub"), "text", (tx + (-6 if left else 6), y0 + 48), text=t.sub, fill=CYAN,
                               font=FONT, anchor="e" if left else "w")
                else:
                    self._tag(k, x0, y1 + 30, t.label, t.sub, t.color)
            elif t.kind == "object":
                self._brackets(k, x0, y0, x1, y1, t.color, width=1, frac=0.15)
                self._item((k, "label"), "text", (x0 + 4, y0 - 8), text=t.label + (f"  {t.sub}" if t.sub else ""),
                           fill=WHITE, font=FONT, anchor="w")
            else:  # held
                self._brackets(k, x0, y0, x1, y1, t.color, width=3, frac=0.25)
                hand = hands.get("hand" + k[4:].upper())
                if hand is not None:
                    hx, hy = ox + (hand.box[0] + hand.box[2]) / 2 * w, oy + (hand.box[1] + hand.box[3]) / 2 * h
                    self._item((k, "link"), "line", (hx, hy, (x0 + x1) / 2, (y0 + y1) / 2), fill=t.color, dash=(3, 3))
                self._tag(k, x1 + 6, y0 + 4, t.label, t.sub, t.color, left_x=x0 - 6)
        self._ptable(cw, ch)
        for key in [key for key in self.items if key not in self.used]:
            c.delete(self.items.pop(key)[0])

    # -------------------------------------------------------------- loop
    def tick(self) -> None:
        if STOP.exists():
            self.close()
            return
        now = time.perf_counter()
        dt = now - self.last_frame
        self.last_frame = now
        if now - self.last_read >= (1 / 30 if self.holo is not None else 1 / 15):
            self.last_read = now
            self.read_state(now)
        self._holo_check(now)
        holo_busy = False
        if self.holo is not None:
            self._holo_hands(now)
            holo_busy = self.holo["view"].step(dt) or time.monotonic() < self.holo["view"].held_until
            self.dirty = True
        moving = any(t.step(dt) for t in self.targets.values())
        locking = any(now - t.born < LOCK_SECONDS for t in self.targets.values())
        has_faces = any(t.kind == "face" for t in self.targets.values())
        if has_faces:
            self.spin += dt
        live_cam = self.camera and bool(self.state.get("ok")) and not self.state.get("paused")
        gliding = bool(getattr(self, "body_moving", False)) or bool(self.overlay) or bool(self._hand_mode()) or self.outline is not None
        if moving or locking or has_faces or self.dirty or live_cam or gliding:
            self.draw(now)
            self.dirty = False
        if self.holo is not None:  # hologram: smooth while you handle it, gentle while it just turns
            fps = 5 if self.load.factor() >= 4.0 else (int(self.load_cap(24)) if holo_busy else 12)
        elif self.load.factor() >= 4.0:
            fps = 5
        elif not self.state or not self.state.get("ok"):
            fps = 2
        elif moving or locking or gliding:
            fps = self.max_fps if not self.load.factor() > 1.5 else 30
        elif has_faces:
            fps = 20
        elif live_cam:
            fps = max(10, int(self.cam_fps))
        else:
            fps = 10
        spent = time.perf_counter() - now
        self.root.after(max(1, int(1000 / fps - spent * 1000)), self.tick)

    def load_cap(self, fps: float) -> float:
        return max(8.0, fps / max(1.0, self.load.factor()))

    def run(self) -> None:
        self.root.after(10, self.tick)
        self.root.mainloop()


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Silva's mirror HUD")
    parser.add_argument("--state", default="", help="read this state file instead (testing)")
    parser.add_argument("--fps", type=int, default=0)
    parser.add_argument("--mode", default="visual", choices=("visual", "glass"))
    args = parser.parse_args(argv)
    use_mode(args.mode)
    fps = args.fps
    if not fps:
        try:
            fps = int((_read_json(HOME / "config.json") or {}).get("hud_fps", 60))
        except (TypeError, ValueError):
            fps = 60
    hud = Hud(test_state=args.state, fps=fps)
    try:
        hud.cam_fps = float((_read_json(HOME / "config.json") or {}).get("hud_camera_fps", 20))
    except (TypeError, ValueError):
        pass
    hud.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
