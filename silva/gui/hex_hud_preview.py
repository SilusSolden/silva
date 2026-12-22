"""Preview the System Panel on the hex field.

The classic notebook stays in place until this preview is opened. Each panel
section is a hex node. Choosing one moves the field, lays the section out as a
floating readout, and a second press opens the real controls.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

FIELD_IMAGE = Path(__file__).resolve().parent / "assets" / "system_hex_space.jpg"

SKY = "#071018"
INK = "#E7F7FF"
CYAN = "#9AE7FF"
MUTED = "#A9C6D2"
LINE = "#8FD4EA"
DIM = "#6FA8BE"

READOUTS: dict[str, tuple[str, ...]] = {
    "1. Test": (
        "Run the full Silva test suite",
        "Check the build before and after an update",
        "The test log opens with the live controls",
    ),
    "2. Train": (
        "Phrases Silva should recognize",
        "Phrases Silva should ignore",
        "Save training from the live controls",
    ),
    "3. Live Update": (
        "Review the features ready to publish",
        "Scan manual changes before an update",
        "Publish to the running assistant from here",
    ),
    "4. Requests": (
        "Pending feature requests",
        "The owner can approve or block one",
        "The request list opens with the live controls",
    ),
    "5. Update Queue": (
        "Stage features and a changelog",
        "Snippets are checked and never run",
        "The queue opens with the live controls",
    ),
    "6. Code Lab": (
        "Static checks only",
        "Nothing here runs or edits Silva",
        "Paste a snippet in the live controls",
    ),
    "7. Voice Access": (
        "Everyday voice works after enrollment",
        "System controls still need approval",
        "Review requests in the live controls",
    ),
    "8. Admin Access": (
        "Allow or block each admin action",
        "Switches stay under owner control",
        "The access board opens on the right",
    ),
    "9. Future Tasks": (
        "Work saved for a later update",
        "Assign, complete, or delete a task",
        "The task list opens with the live controls",
    ),
    "10. Team Updates": (
        "Updates submitted by the team",
        "Approve or reject each one",
        "The review list opens on the right",
    ),
    "11. CrossChat & Deck": (
        "CrossChat tone and custom instructions",
        "Stream Deck pages and slots",
        "Those controls open on the right",
    ),
    "13. Dev Branch & Votes": (
        "Feature votes and the dev branch",
        "Circle yes or no, and the owner decides",
        "The vote board opens on the right",
    ),
}


@dataclass
class FieldView:
    zoom: float
    focus_x: float
    focus_y: float
    anchor_x: float
    anchor_y: float

    def lerp(self, other: FieldView, amount: float) -> FieldView:
        def mix(start: float, end: float) -> float:
            return start + (end - start) * amount

        return FieldView(
            mix(self.zoom, other.zoom),
            mix(self.focus_x, other.focus_x),
            mix(self.focus_y, other.focus_y),
            mix(self.anchor_x, other.anchor_x),
            mix(self.anchor_y, other.anchor_y),
        )


OVERVIEW = FieldView(1.0, 0.50, 0.50, 0.50, 0.50)
TURN = 0.85


def _mix(start: float, end: float, amount: float) -> float:
    return start + (end - start) * amount


def glare_direction(angle: float) -> tuple[float, float]:
    """Unit vector for the sun glare. It turns with the system angle."""
    return math.cos(angle), math.sin(angle)


def system_point(
    index: int,
    count: int,
    angle: float,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
) -> tuple[float, float]:
    """Where one panel sits on the system ellipse for this viewing angle."""
    if count <= 0:
        return cx, cy
    slot = angle + (index / count) * math.tau
    return cx + math.cos(slot) * rx, cy + math.sin(slot) * ry


def _star_field() -> tuple[tuple[float, float, int], ...]:
    stars: list[tuple[float, float, int]] = []
    seed = 7919
    for _ in range(96):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        x = (seed % 10000) / 10000
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        y = (seed % 10000) / 10000
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        stars.append((x, y, 2 if seed % 6 == 0 else 1))
    return tuple(stars)


STARS = _star_field()
# Empty bodies on the system. Spots to fill in later. No labels.
PLACES = (
    (0.55, 0.58, 6),
    (1.7, 1.16, 8),
    (2.6, 0.58, 5),
    (3.8, 1.16, 7),
    (5.0, 1.16, 5),
)


def display_name(title: str) -> str:
    name = str(title or "").strip()
    if ". " in name[:5]:
        name = name.split(". ", 1)[1]
    return name


def section_short_name(title: str) -> str:
    name = str(title or "").strip()
    if ". " in name[:5]:
        name = name.split(". ", 1)[1]
    return name.upper() or "SECTION"


def section_badge(title: str, index: int) -> str:
    head = str(title or "").split(".", 1)[0].strip()
    if head.isdigit():
        return f"{int(head):02d}"
    return f"{index + 1:02d}"


_RAIL_NAMES = {
    "LIVE UPDATE": "UPDATE",
    "UPDATE QUEUE": "QUEUE",
    "CODE LAB": "CODE",
    "VOICE ACCESS": "VOICE",
    "ADMIN ACCESS": "ADMIN",
    "FUTURE TASKS": "FUTURE",
    "TEAM UPDATES": "TEAM",
    "CROSSCHAT & DECK": "CROSSCHAT",
    "DEV BRANCH & VOTES": "BRANCH",
    "MORE FEATURES": "MORE",
}


def section_rail_name(title: str) -> str:
    name = section_short_name(title)
    return _RAIL_NAMES.get(name, name)


def node_labels(titles: list[str]) -> list[str]:
    """Short hex labels. Repeated tab numbers get a name instead."""
    raw = [section_badge(title, index) for index, title in enumerate(titles)]
    counts: dict[str, int] = {}
    for badge in raw:
        counts[badge] = counts.get(badge, 0) + 1
    labels: list[str] = []
    for index, title in enumerate(titles):
        badge = raw[index]
        if counts[badge] > 1:
            short = section_rail_name(title)
            labels.append(short if len(short) <= 4 else short[:3])
        else:
            labels.append(badge)
    return labels


def readout_lines(title: str) -> tuple[str, ...]:
    found = READOUTS.get(str(title or "").strip())
    if found:
        return found
    label = section_short_name(title).lower()
    return (
        f"Open {label} from the system panel",
        "Press the screen for the live controls",
    )


def layout_nodes(count: int) -> list[tuple[float, float, float, float]]:
    """Hex centers on the painted grid, as fractions of the field image.

    Each item is (x, y, radius_x, radius_y).
    """
    if count <= 0:
        return []
    columns = 4 if count > 6 else min(3, count)
    rows = math.ceil(count / columns)
    nodes: list[tuple[float, float, float, float]] = []
    index = 0
    for row in range(rows):
        row_count = min(columns, count - index)
        depth = 0.22 + 0.78 * ((row + 1) / rows)
        center_y = min(0.86, 0.54 + depth * 0.32)
        radius_y = 0.020 + depth * 0.024
        radius_x = radius_y * 1.2
        span = 0.34 + depth * 0.48
        shift = 0.025 if row % 2 else 0.0
        left = 0.5 - span / 2 + shift
        if row_count == 1:
            xs = [0.5 + shift]
        else:
            xs = [left + span * col / (row_count - 1) for col in range(row_count)]
        for center_x in xs:
            nodes.append((min(0.90, max(0.10, center_x)), center_y, radius_x, radius_y))
            index += 1
    return nodes


def point_hits_node(
    px: float,
    py: float,
    node: tuple[float, float, float, float],
    *,
    pad: float = 1.28,
) -> bool:
    center_x, center_y, radius_x, radius_y = node
    if radius_x <= 0 or radius_y <= 0:
        return False
    dx = (px - center_x) / radius_x
    dy = (py - center_y) / radius_y
    return dx * dx + dy * dy <= pad * pad


def _hex_points(cx: float, cy: float, rx: float, ry: float) -> list[float]:
    points: list[float] = []
    for step in range(6):
        angle = math.radians(-90 + 60 * step)
        points.append(cx + rx * math.cos(angle))
        points.append(cy + ry * math.sin(angle))
    return points


class HexHudPreview:
    """Interactive hex-field preview layered on an existing system-panel window."""

    def __init__(
        self,
        root: tk.Misc,
        notebook: ttk.Notebook,
        classic_widgets: tuple[tk.Widget, ...],
        app=None,
    ) -> None:
        self.root = root
        self.notebook = notebook
        self.app = app
        self._classic_widgets = classic_widgets
        self.active = False
        self.opened = False
        self.index: int | None = None
        self._sections: list[tuple[str, str]] = []
        self._stack: list[list] = []
        self._path: list[str] = []
        self._feature = None
        self._slots: list[tuple[float, float, float]] = []
        self._saved_packs: list[tuple[tk.Widget, dict]] = []
        self._saved_geometry = ""
        self._saved_minsize = (0, 0)
        self._saved_style = ""
        self._view = OVERVIEW
        self._view_from = OVERVIEW
        self._view_target = OVERVIEW
        self._panel_width = 0.0
        self._panel_from = 0.0
        self._panel_target = 0.0
        self._system_pull = 0.0
        self._system_angle = 0.0
        self._pull_from = 0.0
        self._pull_target = 0.0
        self._angle_from = 0.0
        self._angle_target = 0.0
        self._system_latched = False
        self._anim_duration = 0.34
        self._anim_started = 0.0
        self._anim_job: str | None = None
        self._space_job: str | None = None
        self._space_origin = time.perf_counter()
        self._motion_frozen_frame = None
        self._cover = None
        self._cover_key: tuple[int, int] | None = None
        self._resize_job: str | None = None
        self._source = None
        self._photo = None
        self._photo_key: tuple | None = None
        self._photo_size = (1, 1)
        self._image_rect = (0.0, 0.0, 1.0, 1.0)
        self._hover: int | None = None
        self._bind_ids: list[tuple[str, str]] = []
        self.canvas: tk.Canvas | None = None
        self.hud: tk.Frame | None = None
        self.hud_title: tk.Label | None = None
        self.hud_hint: tk.Label | None = None
        self.hud_body: tk.Frame | None = None
        self.footer: tk.Label | None = None
        self._rail_buttons: list[tk.Button] = []
        self._rail_height = 96
        self._badges: list[str] = []
        self._saved_tab_layout = None

    def enter(self) -> None:
        if self.active:
            return
        self._sections = self._collect_sections()
        from silva.gui.hex_features import root_features

        self._stack = [list(root_features(self._sections))]
        self._path = []
        self._feature = None
        self._slots = []
        self._saved_geometry = self.root.geometry()
        self._saved_minsize = self.root.minsize()
        self.root.minsize(980, 640)
        width = max(self.root.winfo_width(), 1180)
        height = max(self.root.winfo_height(), 720)
        self.root.geometry(f"{width}x{height}")

        self._saved_packs = []
        for widget in self._classic_widgets:
            info = dict(widget.pack_info())
            widget.pack_forget()
            self._saved_packs.append((widget, info))

        self.canvas = tk.Canvas(self.root, bg="#031018", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._build_chrome()
        self._load_source()
        self._bind_input()
        self.active = True
        self.index = None
        self.opened = False
        self._view = OVERVIEW
        self._panel_width = 0.0
        self._system_pull = 0.0
        self._system_angle = 0.0
        self._pull_from = 0.0
        self._pull_target = 0.0
        self._angle_from = 0.0
        self._angle_target = 0.0
        self._system_latched = False
        self._space_origin = time.perf_counter()
        self._cover = None
        self._cover_key = None
        self._refresh_rail()
        self._refresh_status()
        self.canvas.bind("<Configure>", self._on_configure)
        self.root.after_idle(self._redraw)
        self._present()

    def exit(self) -> None:
        if not self.active:
            return
        self._cancel_jobs()
        self._unbind_input()
        self.active = False
        self._restore_notebook_style()
        self._photo = None
        self._photo_key = None
        try:
            self.notebook.pack_forget()
        except tk.TclError:
            pass
        if self.canvas is not None:
            self.canvas.destroy()
            self.canvas = None
        self.hud = None
        self.hud_body = None
        self._rail_buttons = []
        for widget, info in self._saved_packs:
            _restore_pack(widget, info)
        self._saved_packs = []
        try:
            self.root.minsize(*self._saved_minsize)
            if self._saved_geometry:
                self.root.geometry(self._saved_geometry)
        except tk.TclError:
            pass
        self._present_release()

    def shutdown(self) -> None:
        self._cancel_jobs()
        self._unbind_input()
        if self.active:
            self._restore_notebook_style()
        self.active = False

    def activate(self, index: int, *, pressed: bool | None = None, animate: bool = True) -> None:
        del pressed
        items = self._current_items()
        if not self.active or not items:
            return
        index = max(0, min(index, len(items) - 1))
        item = items[index]
        self.index = index
        self._pull_target = 0.0
        if item.children:
            self._stack.append(list(item.children))
            self._path.append(item.title)
            self.index = None
            self.opened = False
            self._feature = None
            self._clear_feature_body()
            self._refresh_rail()
            self._refresh_status()
            self._animate_to_target(animate)
            return
        self._feature = item
        self.opened = True
        self._show_feature(item)
        self._refresh_rail()
        self._refresh_status()
        self._animate_to_target(animate)

    def back(self) -> None:
        if not self.active:
            return
        if self.opened:
            self.opened = False
            self._feature = None
            self._clear_feature_body()
            self._refresh_rail()
            self._refresh_status()
            self._animate_to_target(True)
            return
        if len(self._stack) > 1:
            self._stack.pop()
            if self._path:
                self._path.pop()
            self.index = None
            if not self._path and self._system_latched:
                self._pull_target = 1.0
                self._refresh_rail()
                self._refresh_status()
                self._ensure_space_motion()
                self._animate_to_target(True)
            else:
                self._refresh_rail()
                self._refresh_status()
                self._redraw(final=True)
            return
        if self._system_latched:
            self._system_latched = False
            self._pull_target = 0.0
            self._refresh_rail()
            self._refresh_status()
            self._animate_to_target(True)

    def show_title(self, title: str, *, pressed: bool = True, animate: bool = True) -> bool:
        del pressed
        if not self.active or not self._stack:
            return False
        target = str(title or "").strip()
        self._system_latched = False
        self._pull_target = 0.0
        self._stack = self._stack[:1]
        self._path = []
        self.opened = False
        self._feature = None
        self._clear_feature_body()
        for index, item in enumerate(self._stack[0]):
            if item.tab_title == target or item.title == target:
                self.activate(index, animate=animate)
                return True
        self._refresh_rail()
        self._redraw(final=True)
        return False

    def _current_items(self) -> list:
        if not self._stack:
            return []
        return self._stack[-1]

    def _collect_sections(self) -> list[tuple[str, str]]:
        sections = []
        for tab in self.notebook.tabs():
            title = str(self.notebook.tab(tab, "text") or "Section")
            sections.append((str(tab), title))
        return sections

    def _build_chrome(self) -> None:
        assert self.canvas is not None
        self._rail_height = 52
        rail = tk.Frame(self.canvas, bg=SKY, highlightbackground="#1B4E63", highlightthickness=1)
        rail.place(relx=0.016, rely=0.016, relwidth=0.968, height=self._rail_height)

        title_row = tk.Frame(rail, bg=SKY)
        title_row.pack(fill="both", expand=True)
        tk.Label(title_row, text="SILVA", fg=CYAN, bg=SKY, font=("Segoe UI", 11, "bold")).pack(
            side="left", padx=(12, 8)
        )
        tk.Button(
            title_row,
            text="Classic Panel",
            command=self.exit,
            bg="#0C3140",
            fg=INK,
            activebackground="#14506A",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=12,
            pady=2,
            font=("Segoe UI", 9),
        ).pack(side="right", padx=8)
        self._back_button = tk.Button(
            title_row,
            text="Back",
            command=self.back,
            bg=SKY,
            fg=CYAN,
            activebackground="#123848",
            activeforeground=INK,
            relief="flat",
            bd=0,
            padx=10,
            font=("Segoe UI", 9),
        )
        self._back_button.pack(side="right", padx=(0, 4))
        self._crumb = tk.Label(title_row, text="Field", fg=MUTED, bg=SKY, font=("Segoe UI", 9), anchor="w")
        self._crumb.pack(side="left", fill="x", expand=True)

        self.hud = tk.Frame(self.canvas, bg=SKY, highlightbackground=LINE, highlightthickness=1)
        header = tk.Frame(self.hud, bg=SKY)
        header.pack(fill="x", padx=10, pady=(8, 0))
        self.hud_title = tk.Label(header, text="", fg=INK, bg=SKY, font=("Segoe UI", 12, "bold"), anchor="w")
        self.hud_title.pack(side="left", fill="x", expand=True)
        tk.Button(
            header,
            text="Back",
            command=self.back,
            bg=SKY,
            fg=CYAN,
            activebackground="#123848",
            activeforeground=INK,
            relief="flat",
            bd=0,
            padx=8,
            font=("Segoe UI", 8),
        ).pack(side="right")
        self.hud_hint = tk.Label(self.hud, text="", fg=MUTED, bg=SKY, font=("Segoe UI", 8), anchor="w", justify="left")
        self.hud_hint.pack(fill="x", padx=12, pady=(2, 6))
        self.hud_body = tk.Frame(self.hud, bg="#102028")
        self.hud_body.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        tk.Label(
            self.hud,
            text="Live system panel",
            fg=DIM,
            bg=SKY,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(0, 8))

        self.footer = tk.Label(
            self.canvas,
            text="",
            fg=INK,
            bg=SKY,
            font=("Segoe UI", 9),
            anchor="w",
            padx=12,
        )
        self.footer.place(relx=0.016, rely=1.0, y=-12, relwidth=0.968, height=32, anchor="sw")

    def _hide_tools(self) -> None:
        self.back()

    def _show_feature(self, feature) -> None:
        self._clear_feature_body()
        if self.hud_title is not None:
            self.hud_title.configure(text=feature.title.upper())
        if self.hud_hint is not None:
            self.hud_hint.configure(text=feature.lines[0] if feature.lines else "")
        from silva.gui.hex_feature_panel import build_feature_body

        if self.hud_body is not None:
            build_feature_body(self.hud_body, self.app, feature)

    def _clear_feature_body(self) -> None:
        if self.hud_body is None:
            return
        for child in list(self.hud_body.winfo_children()):
            child.destroy()

    def _refresh_rail(self) -> None:
        if getattr(self, "_crumb", None) is None:
            return
        parts = ["Field", *self._path]
        if self._system_latched and not self._path and self._feature is None:
            parts.append("System")
        if self._feature is not None:
            parts.append(self._feature.title)
        self._crumb.configure(text="   /   ".join(parts))
        can_go_back = self.opened or len(self._stack) > 1 or self._system_latched
        self._back_button.configure(state="normal" if can_go_back else "disabled")

    def _refresh_status(self) -> None:
        if self.footer is None:
            return
        if self._feature is not None and self.opened:
            text = f"{self._feature.title}  ·  this feature only. Back returns to its hexes."
        elif self._system_latched and len(self._path) == 0:
            text = "Click the sky to turn into the next system. The sun, planets, stars, and dust move with it."
        elif len(self._path) == 0:
            text = "Press one hex. It opens that panel's own features, not the others. Click the sky to pull back into the system."
        else:
            text = f"{self._path[-1]}  ·  press a hex to open that feature, or Back to step out."
        self.footer.configure(text=text)

    def _desired_view(self) -> FieldView:
        return OVERVIEW

    def _desired_panel_width(self) -> float:
        if not self.opened or self.canvas is None:
            return 0.0
        width = self.canvas.winfo_width()
        if width < 80:
            return 520.0
        return max(520.0, width * 0.46)

    def look_around(self) -> None:
        """Pull the sky back, then turn it, so the panels show on the system."""
        if not self.active or self._path or self.opened:
            return
        spinning = self._system_latched or self._system_pull > 0.45
        self._system_latched = True
        base = self._angle_target if spinning else self._system_angle
        self._angle_target = base + TURN
        self._pull_target = 1.0
        self._refresh_rail()
        self._refresh_status()
        self._ensure_space_motion()
        self._animate_to_target(True)

    def _at_field(self) -> bool:
        return not self._path and not self.opened

    def _animate_to_target(self, animate: bool) -> None:
        self._view_target = self._desired_view()
        self._panel_target = self._desired_panel_width() if self.opened else 0.0
        moving = abs(self._pull_target - self._system_pull) > 0.04 or abs(self._angle_target - self._system_angle) > 0.04
        self._anim_duration = 0.72 if moving else 0.34
        if not animate:
            self._cancel_anim()
            self._view = self._view_target
            self._panel_width = self._panel_target
            self._system_pull = self._pull_target
            self._system_angle = self._angle_target
            self._apply_panel()
            self._redraw()
            return
        self._cancel_anim()
        self._view_from = self._view
        self._panel_from = self._panel_width
        self._pull_from = self._system_pull
        self._angle_from = self._system_angle
        self._anim_started = time.perf_counter()
        self._tick_anim()

    def _tick_anim(self) -> None:
        if not self.active:
            return
        amount = (time.perf_counter() - self._anim_started) / self._anim_duration
        if amount >= 1:
            self._view = self._view_target
            self._panel_width = self._panel_target
            self._system_pull = self._pull_target
            self._system_angle = self._angle_target
            self._anim_job = None
            self._apply_panel()
            self._redraw(final=True)
            return
        eased = 1 - (1 - amount) ** 3
        self._view = self._view_from.lerp(self._view_target, eased)
        self._panel_width = self._panel_from + (self._panel_target - self._panel_from) * eased
        self._system_pull = _mix(self._pull_from, self._pull_target, eased)
        self._system_angle = _mix(self._angle_from, self._angle_target, eased)
        self._apply_panel()
        self._redraw(final=False)
        if self.root.winfo_exists():
            self._anim_job = self.root.after(40, self._tick_anim)  # 25 frames a second, only while sliding

    def _apply_panel(self) -> None:
        if self.hud is None or self.canvas is None:
            return
        width = int(self._panel_width)
        if width < 24:
            if self.hud.winfo_manager() == "place":
                self.hud.place_forget()
            return
        top = self._rail_height + 14
        self.hud.place(
            in_=self.canvas,
            relx=1.0,
            x=-18,
            y=top,
            relheight=1.0,
            height=-(top + 46),
            anchor="ne",
            width=width,
        )

    def _load_source(self) -> None:
        if self._source is not None or not FIELD_IMAGE.exists():
            return
        try:
            from PIL import Image
        except ImportError:
            return
        opened = Image.open(FIELD_IMAGE)
        try:
            self._source = opened.convert("RGB")
        finally:
            opened.close()

    def _image_box(self, width: int, height: int) -> tuple[float, float, float, float]:
        if self._source is None:
            return 0.0, 0.0, float(width), float(height)
        image_w, image_h = self._source.size
        scale = max(width / image_w, height / image_h) * self._view.zoom
        draw_w = image_w * scale
        draw_h = image_h * scale
        origin_x = self._view.anchor_x * width - self._view.focus_x * draw_w
        origin_y = self._view.anchor_y * height - self._view.focus_y * draw_h
        if draw_w >= width:
            origin_x = min(0.0, max(width - draw_w, origin_x))
        if draw_h >= height:
            origin_y = min(0.0, max(height - draw_h, origin_y))
        return origin_x, origin_y, draw_w, draw_h

    def _redraw(self, *, final: bool = True) -> None:
        if not self.active or self.canvas is None:
            return
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width < 20 or height < 20:
            return
        self._image_rect = self._image_box(width, height)
        self.canvas.delete("sky")
        self.canvas.delete("system")
        self._draw_stars(width, height)
        self._draw_field(final=final)
        self._draw_system(width, height)
        self.canvas.delete("overlay")
        self._draw_overlay(width, height)

    def _draw_field(self, *, final: bool) -> None:
        assert self.canvas is not None
        self.canvas.delete("field")
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if self._living_sky():
            self._paint_living_sky(width, height)
            return
        if self._source is None:
            self.canvas.create_rectangle(0, 0, width, height, fill="#031820", outline="", tags="field")
            return
        origin_x, origin_y, draw_w, draw_h = self._image_rect
        from PIL import Image, ImageTk

        resample = Image.Resampling.LANCZOS if final else Image.Resampling.BILINEAR
        key = (max(1, int(draw_w)), max(1, int(draw_h)))
        if key != self._photo_key or self._photo is None:
            resized = self._source.resize(key, resample)
            self._photo = ImageTk.PhotoImage(resized, master=self.canvas)
            self._photo_key = key
            self._photo_size = resized.size
        self.canvas.create_image(origin_x, origin_y, image=self._photo, anchor="nw", tags="field")

    def _living_sky(self) -> bool:
        return self._system_pull >= 0.02 and self._at_field()

    def _draw_stars(self, width: int, height: int) -> None:
        if self.canvas is None or self._system_pull < 0.02 or self._living_sky():
            return
        for x, y, size in STARS:
            px = x * width
            py = y * height
            self.canvas.create_oval(px, py, px + size, py + size, outline="", fill="#C5D7E0", tags="sky")

    def _system_ellipse(self, width: int, height: int) -> tuple[float, float, float, float]:
        panel = int(self._panel_width) if self.opened else 0
        usable_w = max(240.0, width - panel)
        top = self._rail_height + 8
        usable_h = max(220.0, height - top - 54)
        grow = 0.42 + 0.58 * self._system_pull
        cx = usable_w * 0.50
        cy = top + usable_h * 0.48
        rx = usable_w * 0.38 * grow
        ry = min(220.0, usable_h * 0.36) * grow * (0.9 + 0.1 * math.cos(self._system_angle))
        return cx, cy, rx, ry

    def _draw_system(self, width: int, height: int) -> None:
        if self.canvas is None or self._system_pull < 0.04 or not self._at_field() or self._living_sky():
            return
        cx, cy, rx, ry = self._system_ellipse(width, height)
        angle = self._system_angle
        for scale, color in ((0.58, "#163C4C"), (1.0, "#1B4E63"), (1.16, "#14506A")):
            self.canvas.create_oval(
                cx - rx * scale,
                cy - ry * scale,
                cx + rx * scale,
                cy + ry * scale,
                outline=color,
                width=1,
                tags="system",
            )
        for offset, scale, radius in PLACES:
            spot = angle + offset
            bx = cx + math.cos(spot) * rx * scale
            by = cy + math.sin(spot) * ry * scale
            self.canvas.create_oval(
                bx - radius,
                by - radius,
                bx + radius,
                by + radius,
                outline=DIM,
                fill="#0C3140",
                tags="system",
            )
        dx, dy = glare_direction(angle)
        sun_x = cx + dx * 28 * self._system_pull
        sun_y = cy + dy * 16 * self._system_pull
        length = 250 * max(0.4, self._system_pull)
        self.canvas.create_line(
            sun_x - dx * length * 0.22,
            sun_y - dy * length * 0.22,
            sun_x + dx * length,
            sun_y + dy * length,
            fill="#E7F7FF",
            width=2,
            tags="system",
        )
        for scale, radius, stipple in ((0.3, 13, "gray50"), (0.58, 20, "gray25"), (0.86, 10, "gray12")):
            gx = sun_x + dx * length * scale
            gy = sun_y + dy * length * scale
            self.canvas.create_oval(
                gx - radius,
                gy - radius,
                gx + radius,
                gy + radius,
                outline="",
                fill="#D7F6FF",
                stipple=stipple,
                tags="system",
            )
        self.canvas.create_oval(sun_x - 34, sun_y - 34, sun_x + 34, sun_y + 34, outline="", fill="#9AE7FF", stipple="gray12", tags="system")
        self.canvas.create_oval(sun_x - 15, sun_y - 15, sun_x + 15, sun_y + 15, outline="", fill="#F7FBFF", tags="system")

    def _draw_overlay(self, width: int, height: int) -> None:
        assert self.canvas is not None
        from silva.gui.hex_features import layout_hex_rows

        items = self._current_items()
        panel = int(self._panel_width) if self.opened else 0
        area_w = max(120, width - panel - 28)
        rows = layout_hex_rows(
            len(items),
            area_w,
            height,
            top=self._rail_height + 28,
            bottom=58,
        )
        self._slots = []
        pull = self._system_pull if self._at_field() else 0.0
        cx, cy, rx, ry = self._system_ellipse(width, height)
        body = 30.0 if len(items) <= 8 else 24.0
        for index, item in enumerate(items):
            if index >= len(rows):
                break
            row_x, row_y, row_r = rows[index]
            sys_x, sys_y = system_point(index, len(items), self._system_angle, cx, cy, rx, ry)
            slot = (
                _mix(row_x, sys_x, pull),
                _mix(row_y, sys_y, pull),
                _mix(row_r, body, pull),
            )
            self._slots.append(slot)
            self._draw_hex(index, item.title, slot)

    def _draw_hex(self, index: int, title: str, slot: tuple[float, float, float]) -> None:
        assert self.canvas is not None
        cx, cy, radius = slot
        selected = index == self.index
        hover = index == self._hover
        color = "#F4FCFF" if selected else ("#D7F6FF" if hover else "#9AE7FF")
        glow = _hex_points(cx, cy, radius * 1.08, radius)
        self.canvas.create_polygon(glow, outline=DIM, fill="", width=1, tags="overlay")
        shape = _hex_points(cx, cy, radius, radius * 0.92)
        paint = {"outline": color, "width": 3 if selected else 2, "tags": "overlay"}
        if selected or hover:
            paint["fill"] = "#9AE7FF"
            paint["stipple"] = "gray25" if selected else "gray12"
        else:
            paint["fill"] = ""
        self.canvas.create_polygon(shape, **paint)
        self.canvas.create_text(
            cx,
            cy + radius + 16,
            text=title,
            fill=INK,
            font=("Segoe UI", 8),
            tags="overlay",
        )

    def _node_at(self, x: int, y: int) -> int | None:
        for index, (center_x, center_y, radius) in enumerate(self._slots):
            dx = x - center_x
            dy = y - center_y
            if dx * dx + dy * dy <= (radius * 1.2) * (radius * 1.2):
                return index
        return None

    def _on_click(self, event: tk.Event) -> None:
        if not self.active:
            return
        hit = self._node_at(event.x, event.y)
        if hit is None:
            self.look_around()
            return
        self.activate(hit, animate=True)

    def _on_motion(self, event: tk.Event) -> None:
        if not self.active or self.canvas is None:
            return
        hit = self._node_at(event.x, event.y)
        if hit == self._hover:
            return
        self._hover = hit
        self.canvas.configure(cursor="hand2" if hit is not None else "")
        self._redraw(final=True)

    def _on_configure(self, event: tk.Event) -> None:
        if not self.active or event.widget is not self.canvas:
            return
        if self._resize_job is not None:
            try:
                self.root.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        self._resize_job = self.root.after(40, self._redraw_after_resize)

    def _redraw_after_resize(self) -> None:
        self._resize_job = None
        if not self.active:
            return
        if self.opened:
            self._panel_width = self._desired_panel_width()
            self._panel_target = self._panel_width
            self._apply_panel()
        self._redraw(final=True)

    def _on_escape(self, _event: tk.Event):
        if self.active:
            self.exit()
            return "break"
        return None

    def _on_return(self, event: tk.Event):
        if not self.active or self.index is None:
            return None
        if isinstance(event.widget, (tk.Text, tk.Entry, ttk.Entry, tk.Button)):
            return None
        self.activate(self.index, animate=False)
        return "break"

    def _on_arrow(self, event: tk.Event):
        items = self._current_items()
        if not self.active or not items:
            return None
        if isinstance(event.widget, (tk.Text, tk.Entry, ttk.Entry, tk.Listbox)):
            return None
        step = -1 if event.keysym == "Left" else 1
        if self.index is None:
            self.index = 0 if step > 0 else len(items) - 1
        else:
            self.index = max(0, min(len(items) - 1, self.index + step))
        self._redraw(final=True)
        return "break"

    def _bind_input(self) -> None:
        assert self.canvas is not None
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Motion>", self._on_motion)
        sequences = (
            ("<Escape>", self._on_escape),
            ("<Return>", self._on_return),
            ("<Left>", self._on_arrow),
            ("<Right>", self._on_arrow),
        )
        for sequence, handler in sequences:
            funcid = self.root.bind(sequence, handler, add="+")
            self._bind_ids.append((sequence, funcid))

    def _unbind_input(self) -> None:
        for sequence, funcid in self._bind_ids:
            try:
                self.root.unbind(sequence, funcid)
            except tk.TclError:
                pass
        self._bind_ids = []

    def _use_tabless_notebook(self) -> None:
        style = ttk.Style(self.root)
        self._saved_style = str(self.notebook.cget("style") or "")
        try:
            self._saved_tab_layout = style.layout("TNotebook.Tab")
            style.layout("TNotebook.Tab", [])
        except tk.TclError:
            self._saved_tab_layout = None

    def _restore_notebook_style(self) -> None:
        style = ttk.Style(self.root)
        if self._saved_tab_layout:
            try:
                style.layout("TNotebook.Tab", self._saved_tab_layout)
            except tk.TclError:
                pass
            self._saved_tab_layout = None
        try:
            self.notebook.configure(style=self._saved_style or "TNotebook")
        except tk.TclError:
            pass

    def _present(self) -> None:
        try:
            if str(self.root.state()) == "withdrawn":
                return
        except tk.TclError:
            return
        self.root.lift()
        try:
            self.root.attributes("-topmost", True)
            self.root.after(500, self._present_release)
        except tk.TclError:
            pass

    def _present_release(self) -> None:
        try:
            self.root.attributes("-topmost", False)
        except tk.TclError:
            pass

    def _cancel_anim(self) -> None:
        if self._anim_job is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except tk.TclError:
                pass
            self._anim_job = None

    def _paint_living_sky(self, width: int, height: int) -> None:
        assert self.canvas is not None
        from PIL import Image, ImageTk

        from silva.gui.space_scene import TURN as SPACE_TURN
        from silva.gui.space_scene import render_frame

        clock = time.perf_counter() - self._space_origin
        if self._motion_frozen_frame is not None and self._motion_fps() <= 0 and self._photo_key and self._photo_key[1:3] == (width, height):
            # Motion is off: keep showing the one frame already drawn (no work at all).
            self.canvas.create_image(0, 0, image=self._photo, anchor="nw", tags="field")
            return
        scale = self._motion_scale()
        if scale < 1.0:
            # Draw the moving space picture small, then stretch it: about 6 times less work.
            small = render_frame(max(64, int(width * scale)), max(64, int(height * scale)), self._system_angle, clock, turn=SPACE_TURN)
            frame = small.resize((width, height), Image.Resampling.BILINEAR)
        else:
            frame = render_frame(width, height, self._system_angle, clock, turn=SPACE_TURN)
        self._motion_frozen_frame = True
        amount = min(1.0, max(0.0, self._system_pull))
        if amount < 0.98 and self._source is not None:
            key = (width, height)
            if self._cover_key != key or self._cover is None:
                self._cover = self._source.resize(key, Image.Resampling.BILINEAR)
                self._cover_key = key
            frame = Image.blend(self._cover, frame.convert("RGB"), amount)
        self._photo = ImageTk.PhotoImage(frame, master=self.canvas)
        self._photo_key = ("living", width, height, round(self._system_angle, 3), round(clock, 2))
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw", tags="field")

    # How smooth the moving space background is. Light by default so the panel never lags the PC.
    # config.json: "system_panel_motion": "low" (default, 5 frames a second, drawn small),
    #              "off" (still picture, almost no work), or "full" (the old smooth 14 fps).
    def _motion_mode(self) -> str:
        mode = getattr(self, "_motion_mode_cache", None)
        if mode is None:
            try:
                from silva.config import load_config

                mode = str(load_config().get("system_panel_motion", "low") or "low").lower()
            except Exception:
                mode = "low"
            self._motion_mode_cache = mode if mode in {"low", "off", "full"} else "low"
        return self._motion_mode_cache

    def _motion_fps(self) -> float:
        return {"off": 0.0, "low": 5.0, "full": 14.0}[self._motion_mode()]

    def _motion_scale(self) -> float:
        return 1.0 if self._motion_mode() == "full" else 0.4

    def _ensure_space_motion(self) -> None:
        if self._space_job is not None or not self.active or self._motion_fps() <= 0:
            return
        self._space_job = self.root.after(int(1000 / self._motion_fps()), self._tick_space)

    def _tick_space(self) -> None:
        self._space_job = None
        if not self.active or self.canvas is None or not self.root.winfo_exists():
            return
        moving = self._system_pull >= 0.02 or self._pull_target >= 0.02 or self._anim_job is not None
        if not moving:
            return
        if self._anim_job is None:
            self._redraw(final=False)
        if self._motion_fps() > 0:
            self._space_job = self.root.after(int(1000 / self._motion_fps()), self._tick_space)

    def _cancel_jobs(self) -> None:
        self._cancel_anim()
        if self._space_job is not None:
            try:
                self.root.after_cancel(self._space_job)
            except tk.TclError:
                pass
            self._space_job = None
        if self._resize_job is not None:
            try:
                self.root.after_cancel(self._resize_job)
            except tk.TclError:
                pass
            self._resize_job = None


def _restore_pack(widget: tk.Widget, info: dict) -> None:
    options = {}
    for key in ("side", "fill", "expand", "padx", "pady", "ipadx", "ipady", "anchor"):
        value = info.get(key)
        if value not in (None, ""):
            options[key] = value
    widget.pack(**options)
