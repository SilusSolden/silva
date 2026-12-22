"""Silva planner: 2D floor-plan sketch and a 3D view of the same project."""

from __future__ import annotations

import math
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog
from typing import Any

from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info
from silva.planner.camera import Camera, clamp_camera, project, snap, unproject_floor
from silva.planner.catalog import CATEGORIES, RUN_KINDS, add_custom_item, get_item, items_in, next_upgrade
from silva.planner.icons import icon_path
from silva.planner.import_media import MediaRenderJob
from silva.planner.paint_tools import tool_icon_path
from silva.planner.store import (
    active_floor,
    add_floor,
    add_object,
    add_room,
    add_run,
    add_wall,
    clear_floor,
    current_project,
    delete_item,
    ensure_project,
    find_item,
    move_item,
    rotate_item,
    save_project,
    upgrade_item,
)
from silva.planner.geometry import (
    PlanView,
    distance,
    endpoint_hit,
    format_length,
    format_sq_ft,
    hit_segment,
    parse_length,
    point_in_room,
    room_area_sq_ft,
    room_center,
    room_points,
    screen_to_world,
    snap_to_points,
    total_sq_ft,
    world_to_screen,
    zoom_at,
)
from silva.planner.layout import (
    DEFAULT_SITE,
    GROUND_OPTIONS,
    TERRAIN_OPTIONS,
    apply_instruction,
    rebuild_rooms_from_lines,
    update_wall_geometry,
)

PAPER_2D = "#F4F6F8"
GRID_2D = "#E2E6EA"
GRID_2D_MAJOR = "#CBD2D9"
PAPER_3D = "#EEF2F5"
GRID_3D = "#C5D3DE"
INK = "#243140"
MUTED = "#5B7085"
SIDEBAR = "#FFFFFF"
BAR = "#FAFBFC"
ACCENT = "#1A237E"
SELECT = "#E67E22"
WALL_2D = "#5D6D7E"
WALL_3D = "#5D4037"
WALL_INNER = "#F4F4F4"
WOOD = "#C8A36A"
WOOD_LINE = "#B08D55"
TOOL_ON = "#C5CAE9"
PILL_ON = "#1A237E"
PILL_OFF = "#ECEFF1"

_lock = threading.Lock()
_panel: "PlannerWindow | None" = None


def _parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


class PlannerWindow:
    def __init__(self, parent: tk.Misc, *, user_id: str, view_mode: str | None = None, walk: bool = False) -> None:
        self.user_id = user_id
        self._closed = False
        self.project = ensure_project(current_project())
        cam = self.project.get("camera") or {}
        self.camera = Camera(
            yaw=float(cam.get("yaw", 0.7)),
            pitch=float(cam.get("pitch", 0.58)),
            distance=float(cam.get("distance", 16.0)),
            tx=float(cam.get("tx", 0.0)),
            tz=float(cam.get("tz", 0.0)),
            eye_y=float(cam.get("eye_y", 1.65)),
            look_pitch=float(cam.get("look_pitch", 0.0)),
        )
        plan = self.project.get("plan") or {}
        self.plan = PlanView(
            pan_x=float(plan.get("pan_x", 0.0)),
            pan_z=float(plan.get("pan_z", 0.0)),
            ppm=float(plan.get("ppm", 48.0)),
        )
        self.view_mode = "3d" if (view_mode or self.project.get("view_mode") or "2d") == "3d" else "2d"
        self._start_walk = bool(walk)
        self._look_grab = False
        self._suppress_look = False
        self._seated_on = ""
        self._carrying_id = ""
        self._walk_keys: set[str] = set()
        self._walk_after: str | None = None
        self._walk_clock = 0.0
        self._stride = 0.0
        self._pace = 0.0
        self.tool = "line"
        self.catalog_id = "sofa"
        self.selected_id = ""
        self._drag = ""
        self._last = (0, 0)
        self._press = (0, 0)
        self._wall_start: tuple[float, float] | None = None
        self._line_preview: tuple[float, float, float, float] | None = None
        self._endpoint = ""
        self._room_start: tuple[float, float] | None = None
        self._room_preview: tuple[float, float, float, float] | None = None
        self._save_job: str | None = None
        self._photos: list[tk.PhotoImage] = []
        self._icon_cache: dict[str, tk.PhotoImage] = {}
        self._placed_cache: dict[str, tk.PhotoImage] = {}
        self._decal_cache: dict[tuple[str, int], tk.PhotoImage] = {}
        self._redraw_job: str | None = None
        self._render_job = MediaRenderJob()
        self._tool_photos: dict[str, tk.PhotoImage] = {}

        self.dialog = tk.Toplevel(parent)
        register(self.dialog, persistent=True)
        watch_shutdown(self.dialog)
        self.dialog.title("Silva - Planner")
        self.dialog.configure(bg=BAR)
        self.dialog.resizable(True, True)
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)
        self.dialog.geometry(geometry_on_monitor(1240, 780, anchor="center"))

        self._title_font = tkfont.Font(family="Segoe UI", size=12, weight="bold")
        self._body = tkfont.Font(family="Segoe UI", size=9)
        self._small = tkfont.Font(family="Segoe UI", size=8)

        self._build()
        self._redraw()
        try:
            self.dialog.deiconify()
            self.dialog.lift()
            self.dialog.focus_force()
        except tk.TclError:
            pass
        log_info(f"Planner window shown ({self.view_mode}).")

    def _build(self) -> None:
        header = tk.Frame(self.dialog, bg=BAR)
        header.pack(fill="x", padx=10, pady=(8, 6))
        tk.Label(header, text=str(self.project.get("name") or "New project"), font=self._title_font, fg=ACCENT, bg=BAR).pack(
            side="left"
        )
        self._floor_label = tk.Label(header, text="", font=self._body, fg=MUTED, bg=BAR)
        self._floor_label.pack(side="left", padx=(10, 0))

        toggle = tk.Frame(header, bg=BAR)
        toggle.pack(side="left", expand=True)
        self._mode_btns: dict[str, tk.Button] = {}
        for key, label in (("2d", "2D"), ("3d", "3D")):
            btn = tk.Button(
                toggle,
                text=label,
                font=self._title_font,
                width=4,
                command=lambda k=key: self.set_view_mode(k),
            )
            btn.pack(side="left", padx=2)
            self._mode_btns[key] = btn
        self._walk_btn = tk.Button(
            toggle,
            text="Walk",
            font=self._title_font,
            width=6,
            command=self._toggle_walk,
        )
        self._walk_btn.pack(side="left", padx=(8, 2))
        self._day_btn = tk.Button(toggle, text="Day", font=self._body, command=lambda: self._set_daylight("day"))
        self._night_btn = tk.Button(toggle, text="Night", font=self._body, command=lambda: self._set_daylight("night"))
        self._day_btn.pack(side="left", padx=(8, 2))
        self._night_btn.pack(side="left", padx=2)
        self._gender_btns: dict[str, tk.Button] = {}
        for key, label in (("guy", "Guy"), ("girl", "Girl")):
            btn = tk.Button(toggle, text=label, font=self._body, command=lambda k=key: self._set_gender(k))
            btn.pack(side="left", padx=2)
            self._gender_btns[key] = btn

        tk.Button(header, text="Ask Silva to map", font=self._body, command=self._open_map).pack(side="right", padx=4)
        tk.Button(header, text="New floor", font=self._body, command=self._new_floor).pack(side="right", padx=4)
        tk.Button(header, text="Save", font=self._body, command=self._save_now).pack(side="right", padx=4)
        tk.Button(header, text="Close", font=self._body, command=self.close).pack(side="right")

        body = tk.Frame(self.dialog, bg=BAR)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        side = tk.Frame(body, bg=SIDEBAR, width=248)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)

        tk.Label(side, text="Objects", font=self._body, fg=INK, bg=SIDEBAR).pack(anchor="w", padx=8, pady=(8, 4))
        self._tool_btns: dict[str, tk.Button] = {}
        palette_wrap = tk.Frame(side, bg=SIDEBAR)
        palette_wrap.pack(fill="both", expand=True, padx=6)
        self._palette = tk.Canvas(palette_wrap, bg=SIDEBAR, highlightthickness=0, width=220)
        scroll = tk.Scrollbar(palette_wrap, orient="vertical", command=self._palette.yview)
        self._palette.configure(yscrollcommand=scroll.set)
        self._palette.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self._palette_inner = tk.Frame(self._palette, bg=SIDEBAR)
        self._palette.create_window((0, 0), window=self._palette_inner, anchor="nw")
        self._palette_inner.bind(
            "<Configure>",
            lambda _e: self._palette.configure(scrollregion=self._palette.bbox("all")),
        )
        self._build_object_palette()
        tk.Button(side, text="Add custom object", font=self._small, command=self._add_custom_object).pack(
            fill="x", padx=8, pady=(4, 2)
        )

        action = tk.Frame(side, bg=SIDEBAR)
        action.pack(fill="x", padx=8, pady=6)
        tk.Button(action, text="Upgrade", font=self._small, command=self._upgrade).pack(side="left", padx=2)
        tk.Button(action, text="Rotate", font=self._small, command=self._rotate).pack(side="left", padx=2)
        tk.Button(action, text="Delete", font=self._small, command=self._delete).pack(side="left", padx=2)
        tk.Button(action, text="Delete all", font=self._small, command=self._delete_all).pack(side="left", padx=2)
        render_row = tk.Frame(side, bg=SIDEBAR)
        render_row.pack(fill="x", padx=8, pady=(0, 6))
        tk.Button(render_row, text="Pause", font=self._small, command=self._pause_render).pack(side="left", padx=2)
        tk.Button(render_row, text="Play", font=self._small, command=self._play_render).pack(side="left", padx=2)

        tk.Label(side, text="Selected line", font=self._body, fg=INK, bg=SIDEBAR).pack(anchor="w", padx=8)
        edit = tk.Frame(side, bg=SIDEBAR)
        edit.pack(fill="x", padx=8, pady=(2, 6))
        tk.Label(edit, text="Length", font=self._small, bg=SIDEBAR).grid(row=0, column=0, sticky="w")
        self._length_var = tk.StringVar()
        tk.Entry(edit, textvariable=self._length_var, width=12, font=self._small).grid(row=0, column=1, padx=4)
        tk.Label(edit, text="Angle", font=self._small, bg=SIDEBAR).grid(row=1, column=0, sticky="w")
        self._angle_var = tk.StringVar()
        tk.Entry(edit, textvariable=self._angle_var, width=12, font=self._small).grid(row=1, column=1, padx=4)
        tk.Button(edit, text="Apply", font=self._small, command=self._apply_line_edit).grid(row=0, column=2, rowspan=2, padx=4)

        tk.Label(side, text="Site / land", font=self._body, fg=INK, bg=SIDEBAR).pack(anchor="w", padx=8, pady=(4, 2))
        site_row = tk.Frame(side, bg=SIDEBAR)
        site_row.pack(fill="x", padx=8)
        self._site_on = tk.BooleanVar(value=bool((self.project.get("site") or {}).get("enabled")))
        tk.Checkbutton(
            site_row,
            text="Show lot",
            variable=self._site_on,
            bg=SIDEBAR,
            font=self._small,
            command=self._toggle_site,
        ).pack(side="left")
        self._ground_var = tk.StringVar(value=str((self.project.get("site") or {}).get("ground") or "grass"))
        tk.OptionMenu(site_row, self._ground_var, *GROUND_OPTIONS, command=lambda _v: self._toggle_site()).pack(side="left", padx=4)
        self._terrain_var = tk.StringVar(value=str((self.project.get("site") or {}).get("terrain") or "flat"))
        tk.OptionMenu(side, self._terrain_var, *TERRAIN_OPTIONS, command=lambda _v: self._toggle_site()).pack(anchor="w", padx=8)

        self._hint = tk.Label(side, text="", font=self._small, fg=MUTED, bg=SIDEBAR, wraplength=228, justify="left")
        self._hint.pack(fill="x", padx=8, pady=(4, 8))

        view = tk.Frame(body, bg=PAPER_2D, highlightbackground="#D0D5DA", highlightthickness=1)
        view.pack(side="left", fill="both", expand=True, padx=(8, 0))
        ribbon = tk.Frame(view, bg="#2B2B2B", highlightbackground="#1F1F1F", highlightthickness=1)
        ribbon.pack(fill="x")
        self._draw_strip_btns: dict[str, tk.Button] = {}
        groups = (
            ("Selection", (("select", "Select"),)),
            ("Image", (("import", "Import"),)),
            ("Tools", (("eraser", "Eraser"), ("orbit", "Look"))),
            ("Shapes", (("line", "Line"), ("room", "Rectangle"))),
            ("Lines", (("electrical", "Wire"), ("water", "Water"), ("gas", "Gas"), ("drain", "Drain"))),
            ("Edit", (("delete", "Delete"), ("delete_all", "Delete all"))),
        )
        for title, tools in groups:
            group = tk.Frame(ribbon, bg="#2B2B2B")
            group.pack(side="left", padx=8, pady=4)
            tk.Label(group, text=title, font=self._small, fg="#A6A6A6", bg="#2B2B2B").pack(anchor="w")
            row = tk.Frame(group, bg="#2B2B2B")
            row.pack()
            for key, label in tools:
                photo = self._tool_photo(key)
                if key == "delete":
                    command = self._delete
                elif key == "delete_all":
                    command = self._delete_all
                elif key == "import":
                    command = self._import_media
                else:
                    command = lambda k=key: self._set_tool(k)
                opts = {
                    "text": label,
                    "font": self._small,
                    "compound": "top",
                    "padx": 4,
                    "pady": 2,
                    "bg": "#2B2B2B",
                    "fg": "#F3F3F3",
                    "activebackground": "#3D3D3D",
                    "activeforeground": "#FFFFFF",
                    "relief": "flat",
                    "bd": 0,
                    "highlightthickness": 0,
                    "command": command,
                }
                if photo is not None:
                    opts["image"] = photo
                btn = tk.Button(row, **opts)
                btn.pack(side="left", padx=2)
                self._draw_strip_btns[key] = btn
                if key not in {"delete", "delete_all", "import"}:
                    self._tool_btns[key] = btn
            tk.Frame(ribbon, bg="#3D3D3D", width=1).pack(side="left", fill="y", pady=6)
        self._draw_strip_hint = tk.Label(
            ribbon,
            text="Select a tool, then draw on the plan.",
            font=self._small,
            fg="#A6A6A6",
            bg="#2B2B2B",
        )
        self._draw_strip_hint.pack(side="left", padx=8)
        self.canvas = tk.Canvas(view, bg=PAPER_2D, highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", self._on_right_press)
        self.canvas.bind("<B3-Motion>", self._on_right_drag)
        self.canvas.bind("<ButtonRelease-3>", self._on_right_release)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Motion>", self._on_mouse_look)
        self.dialog.bind("<Delete>", lambda _e: self._delete())
        self.dialog.bind("<r>", lambda _e: self._rotate())
        self.dialog.bind("<R>", lambda _e: self._rotate())
        self.dialog.bind("<Escape>", lambda _e: self._on_escape())
        self.dialog.bind("2", lambda _e: self.set_view_mode("2d"))
        self.dialog.bind("3", lambda _e: self.set_view_mode("3d"))
        self.canvas.configure(takefocus=True)
        self.dialog.bind("<KeyPress>", self._on_walk_key)
        self.canvas.bind("<KeyPress>", self._on_walk_key)
        self.dialog.bind("<KeyRelease>", self._on_walk_key_release)
        self.canvas.bind("<KeyRelease>", self._on_walk_key_release)

        self._status = tk.Label(self.dialog, text="", font=self._small, fg=MUTED, bg=BAR, anchor="w")
        self._status.pack(fill="x", padx=12, pady=(0, 8))
        self._refresh_mode_chrome()
        self._set_tool(self.tool)
        if self._start_walk:
            self.set_walking(True)
        else:
            self._status.config(text="Line is on.")

    def set_view_mode(self, mode: str) -> None:
        mode = "3d" if str(mode).lower() == "3d" else "2d"
        if mode == self.view_mode:
            self._refresh_mode_chrome()
            return
        self.view_mode = mode
        self.project["view_mode"] = mode
        if mode == "2d" and self.tool == "orbit":
            self._set_tool("line")
        else:
            self._set_tool(self.tool)
        self._refresh_mode_chrome()
        self._redraw()
        self._schedule_save()
        if self.camera.walking and mode == "3d":
            self._grab_look()
        else:
            self._release_look()
        if self.camera.walking:
            self._status.config(text="Walk is still on. Move the mouse to look. W A S D walks.")
            return
        self._status.config(
            text="3D — Draw line still works. Drag on the floor to sketch walls, or pick Look around."
            if mode == "3d"
            else "2D — Draw line is on. Drag on the plan to sketch walls. Close a shape for square footage."
        )

    def _toggle_walk(self) -> None:
        self.set_walking(not self.camera.walking)

    def set_walking(self, on: bool) -> None:
        self.camera.walking = bool(on)
        if on:
            self.camera.look_pitch = 0.0
            self.camera.eye_y = 1.65
            self._seated_on = ""
            self._stand_in_plan()
            self._step_off_objects()
            if self.view_mode != "3d":
                self.view_mode = "3d"
                self.project["view_mode"] = "3d"
            clamp_camera(self.camera)
            self._grab_look()
            self._walk_clock = time.perf_counter()
            self._schedule_walk()
        else:
            self._release_look()
            self._seated_on = ""
            self._walk_keys.clear()
            self._cancel_walk()
        self._refresh_mode_chrome()
        self._redraw()
        self._status.config(
            text=(
                "Walk — move the mouse to look. W A S D walks, Shift runs. Click a chair, bed, door, or drawer to use it. Hold Shift and click to pick something up. Esc leaves walk."
                if on
                else "Walk is off."
            )
        )

    def _stand_in_plan(self) -> None:
        from silva.planner.meshes import outside_stand

        rooms = self._floor().get("rooms") or []
        if not rooms:
            return
        boxes = []
        for room in rooms:
            pts = room_points(room)
            if pts:
                boxes.append((min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)))
        if not boxes:
            return
        min_x = min(box[0] for box in boxes)
        min_z = min(box[1] for box in boxes)
        max_x = max(box[2] for box in boxes)
        max_z = max(box[3] for box in boxes)
        inside = min_x - 0.5 <= self.camera.tx <= max_x + 0.5 and min_z - 0.5 <= self.camera.tz <= max_z + 0.5
        if not inside:
            return
        self.camera.tx, self.camera.tz, self.camera.yaw = outside_stand(rooms)
        self.camera.floor_y = 0.0
        self.camera.eye_y = 1.65

    def _step_off_objects(self) -> None:
        from silva.planner.meshes import clear_walk_spot

        self.camera.tx, self.camera.tz = clear_walk_spot(
            self.camera.tx,
            self.camera.tz,
            self._floor().get("objects") or [],
            get_item,
        )

    def _mark_build_spot(self) -> None:
        self.project["build_spot"] = {"x": round(self.camera.tx, 2), "z": round(self.camera.tz, 2)}
        self._status.config(text="Marked this spot. Leave walk, switch to 2D, and the marker stays. The next build goes here.")
        self._redraw()
        self._schedule_save()

    def _walker_gender(self) -> str:
        return "girl" if str(self.project.get("walker_gender") or "guy") == "girl" else "guy"

    def _set_gender(self, gender: str) -> None:
        self.project["walker_gender"] = "girl" if gender == "girl" else "guy"
        self._refresh_mode_chrome()
        self._redraw()
        self._schedule_save()

    def _stand_up(self) -> None:
        found = find_item(self.project, self._seated_on) if self._seated_on else None
        if found and found[0] == "objects":
            state = found[1].setdefault("state", {})
            state["occupied"] = False
        self._seated_on = ""
        self.camera.eye_y = self.camera.floor_y + 1.65
        self.camera.look_pitch = 0.0
        self._status.config(text="You stood up.")

    def _set_daylight(self, mode: str) -> None:
        self.project["daylight"] = "night" if mode == "night" else "day"
        self._refresh_mode_chrome()
        self._redraw()
        self._schedule_save()

    def _grab_look(self) -> None:
        self._look_grab = True
        try:
            self.canvas.configure(cursor="none")
            self.canvas.focus_set()
            self.dialog.after(80, self._center_pointer)
        except tk.TclError:
            pass

    def _release_look(self) -> None:
        self._look_grab = False
        self._suppress_look = False
        try:
            self.canvas.configure(cursor="crosshair")
        except tk.TclError:
            pass

    def _center_pointer(self) -> None:
        if not self._look_grab or self._closed:
            return
        try:
            cx = int(self.canvas.winfo_rootx() + self.canvas.winfo_width() / 2)
            cy = int(self.canvas.winfo_rooty() + self.canvas.winfo_height() / 2)
            import ctypes

            ctypes.windll.user32.SetCursorPos(cx, cy)
            self._suppress_look = True
        except (tk.TclError, OSError, AttributeError):
            pass

    def _on_mouse_look(self, event) -> None:
        if not self._look_grab or not self.camera.walking or self.view_mode != "3d":
            return
        if self._suppress_look:
            self._suppress_look = False
            return
        width, height = self._canvas_size()
        dx = event.x - width / 2.0
        dy = event.y - height / 2.0
        if abs(dx) < 1 and abs(dy) < 1:
            return
        self.camera.yaw -= dx * 0.0032
        self.camera.look_pitch -= dy * 0.0026
        clamp_camera(self.camera)
        self._request_redraw()
        self._center_pointer()

    def _on_escape(self) -> None:
        if self.camera.walking:
            self.set_walking(False)
            return
        self._clear_select()

    def _typing_focus(self, widget: tk.Misc | None) -> bool:
        return isinstance(widget, (tk.Entry, tk.Text))

    def _schedule_walk(self) -> None:
        if self._walk_after or self._closed or not self.camera.walking:
            return
        self._walk_after = self.dialog.after(16, self._walk_tick)

    def _cancel_walk(self) -> None:
        token = self._walk_after
        self._walk_after = None
        if not token:
            return
        try:
            self.dialog.after_cancel(token)
        except tk.TclError:
            pass

    def _walk_tick(self) -> None:
        self._walk_after = None
        if self._closed or not self.camera.walking:
            return
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self._walk_clock))
        self._walk_clock = now
        keys = self._walk_keys
        forward = float(("w" in keys or "up" in keys) - ("s" in keys or "down" in keys))
        strafe = float(("d" in keys or "right" in keys) - ("a" in keys or "left" in keys))
        turn = float(("q" in keys) - ("e" in keys))
        eye = float(("prior" in keys) - ("next" in keys))
        changed = False
        if turn:
            self.camera.yaw += turn * 1.6 * dt
            changed = True
        if eye:
            self.camera.eye_y += eye * 0.7 * dt
            clamp_camera(self.camera)
            changed = True
        running = "shift_l" in keys or "shift_r" in keys
        moving = bool(forward or strafe)
        if self._seated_on:
            self._pace = 0.0
            if moving:
                self._stand_up()
            moving = False
            forward = strafe = 0.0
        from silva.planner.camera import WALK_FAST, WALK_SPEED, walk_step
        from silva.planner.meshes import apply_floor_step

        target = (WALK_FAST if running else WALK_SPEED) if moving else 0.0
        self._pace += (target - self._pace) * min(1.0, dt * 2.2)
        if moving or self._pace > 0.05:
            length = math.hypot(forward, strafe) or 1.0
            before = (self.camera.tx, self.camera.tz)
            walk_step(
                self.camera,
                forward / length * self._pace * dt,
                strafe / length * self._pace * dt,
                self._floor().get("walls") or [],
                openings=self._door_openings(),
            )
            changed = (self.camera.tx, self.camera.tz) != before or changed
            # One walk cycle is about a second. Running is quicker, still a person's pace.
            cadence = 8.4 if running else 5.4
            self._stride += cadence * dt * min(1.0, self._pace / max(target, 0.4))
        apply_floor_step(self.camera, self._floor().get("rooms") or [], seated=bool(self._seated_on))
        if not self._seated_on and self._pace > 0.2:
            bob = math.sin(self._stride * 2.0) * (0.026 if running else 0.014)
            self.camera.eye_y = self.camera.floor_y + 1.65 + bob
        if changed:
            self._request_redraw()
        self._schedule_walk()

    def _on_walk_key(self, event) -> str | None:
        if not self.camera.walking or self._typing_focus(event.widget):
            return None
        key = str(event.keysym).lower()
        if key == "m":
            self._mark_build_spot()
            return "break"
        if key not in {"w", "a", "s", "d", "up", "down", "left", "right", "q", "e", "prior", "next", "shift_l", "shift_r"}:
            return None
        self._walk_keys.add(key)
        return "break"

    def _on_walk_key_release(self, event) -> str | None:
        key = str(event.keysym).lower()
        if key not in self._walk_keys:
            return None
        code = int(getattr(event, "keycode", 0) or 0)
        if code:
            try:
                import ctypes

                if ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000:
                    return "break"
            except Exception:
                pass
        self._walk_keys.discard(key)
        return "break"

    def _door_openings(self) -> list[dict]:
        openings = []
        for obj in self._floor().get("objects") or []:
            if str(obj.get("catalog_id") or "") != "door":
                continue
            state = obj.get("state") or {}
            openings.append(
                {
                    "x": float(obj.get("x") or 0),
                    "z": float(obj.get("z") or 0),
                    "open": float(state.get("open") or 0),
                    "gap": 0.8,
                }
            )
        return openings

    def _aim_point(self, event) -> tuple[float, float]:
        width, height = self._canvas_size()
        if self._look_grab:
            return width / 2.0, height / 2.0
        return float(event.x), float(event.y)

    def _floor_look_point(self, event) -> tuple[float, float] | None:
        width, height = self._canvas_size()
        px, py = self._aim_point(event)
        if self.view_mode == "2d":
            return screen_to_world(px, py, self.plan, width, height)
        return unproject_floor(px, py, self.camera, width, height)

    def _look_object(self, event) -> tuple[dict[str, Any], dict[str, Any]] | None:
        width, height = self._canvas_size()
        px, py = self._aim_point(event)
        if self.view_mode == "3d" and self.camera.walking:
            from silva.planner.camera import aim_ray, ray_box_distance
            from silva.planner.meshes import object_bounds

            origin, direction = aim_ray(px, py, self.camera, width, height)
            best = None
            best_distance = 8.0
            for obj in self._floor().get("objects") or []:
                if str(obj.get("id") or "") == self._carrying_id:
                    continue
                item = get_item(str(obj.get("catalog_id") or ""))
                if item is None:
                    continue
                distance = ray_box_distance(origin, direction, object_bounds(obj, item))
                if distance is not None and distance < best_distance:
                    best_distance = distance
                    best = (obj, item)
            return best
        best = None
        best_score = 160.0
        for obj in self._floor().get("objects") or []:
            item = get_item(str(obj.get("catalog_id") or ""))
            if item is None:
                continue
            point = project(
                (float(obj["x"]), float(item["h"]) * 0.5 + float(obj.get("lift") or 0), float(obj["z"])),
                self.camera,
                width,
                height,
            )
            if point is None:
                continue
            score = math.hypot(point[0] - px, point[1] - py)
            if score < best_score:
                best_score = score
                best = (obj, item)
        return best

    def _sync_carried(self) -> None:
        if not self._carrying_id:
            return
        from silva.planner.meshes import carry_spot

        found = find_item(self.project, self._carrying_id)
        if found is None or found[0] != "objects":
            self._carrying_id = ""
            return
        found[1]["x"], found[1]["z"] = carry_spot(self.camera.tx, self.camera.tz, self.camera.yaw)
        found[1]["lift"] = 1.05

    def _carry_or_place(self, event) -> None:
        if self._carrying_id:
            found = find_item(self.project, self._carrying_id)
            looked = self._look_object(event)
            if found is not None and looked is not None:
                from silva.planner.meshes import click_action, plug_into

                held = found[1]
                target, target_item = looked
                action = click_action(
                    str(target_item.get("id") or ""),
                    carrying=True,
                    held_id=str(held.get("catalog_id") or ""),
                )
                if action == "plug":
                    plug_into(held, target)
                    self._status.config(
                        text=f"Plugged the {str((get_item(str(held.get('catalog_id') or '')) or {}).get('name') or 'cable').lower()} into the {target_item['name'].lower()}."
                    )
                    self._redraw()
                    self._schedule_save()
                    return
            world = self._floor_look_point(event)
            if world is None or found is None:
                self._status.config(text="Look at the floor, then click to put it down.")
                return
            found[1]["x"], found[1]["z"] = world
            found[1]["lift"] = 0.0
            name = str((get_item(str(found[1].get("catalog_id") or "")) or {}).get("name") or "object")
            self._carrying_id = ""
            self._status.config(text=f"Put the {name.lower()} down.")
            self._redraw()
            self._schedule_save()
            return
        found = self._look_object(event)
        if found is None:
            self._status.config(text="Look at a chair, bed, door, or drawer and click it. Hold Shift and click to pick something up.")
            return
        obj, item = found
        from silva.planner.meshes import click_action

        shift = bool(getattr(event, "state", 0) & 0x0001) or "shift_l" in self._walk_keys or "shift_r" in self._walk_keys
        if click_action(str(item.get("id") or ""), shift=shift, carrying=False) == "use":
            self._use_look_target(event)
            return
        self._carrying_id = str(obj.get("id") or "")
        self.selected_id = self._carrying_id
        self._sync_carried()
        self._status.config(text=f"Carrying the {item['name'].lower()}. Click the floor where you want it.")
        self._redraw()

    def _show_saved_pictures(self) -> None:
        self._placed_cache.clear()
        self._icon_cache.clear()
        self._build_object_palette()
        self._redraw()
        self._status.config(text="Saved pictures are on the object list.")

    def _refresh_object_pictures(self) -> None:
        ids: list[str] = []
        for obj in self._floor().get("objects") or []:
            catalog_id = str(obj.get("catalog_id") or "")
            if catalog_id and catalog_id not in ids:
                ids.append(catalog_id)
        if not ids:
            return
        self._status.config(text="Looking up pictures of the doors, windows, and furniture.")

        def work() -> None:
            try:
                from silva.planner.meshes import ensure_mesh_images

                found = ensure_mesh_images(ids)
            except Exception as exc:
                log_error("Planner picture search failed", exc=exc)
                found = []

            def done() -> None:
                if self._closed:
                    return
                self._placed_cache.clear()
                self._icon_cache.clear()
                self._build_object_palette()
                self._redraw()
                if found:
                    self._status.config(text=f"Updated pictures for {len(found)} objects.")
                else:
                    self._status.config(text="The rooms are mapped. I could not download new pictures this time.")

            try:
                self.dialog.after(0, done)
            except tk.TclError:
                pass

        threading.Thread(target=work, name="silva-planner-photos", daemon=True).start()

    def _use_look_target(self, event) -> None:
        from silva.planner.meshes import use_object

        found = self._look_object(event)
        if found is None:
            self._status.config(text="Look at a door, bed, chair, or drawer, then right-click.")
            return
        obj, item = found
        action = use_object(obj, item)
        self.selected_id = str(obj.get("id") or "")
        if action == "sat":
            self._seated_on = self.selected_id
            yaw = float(obj.get("yaw") or 0.0)
            self.camera.yaw = yaw
            self.camera.tx = float(obj["x"]) - math.sin(yaw) * 0.12
            self.camera.tz = float(obj["z"]) - math.cos(yaw) * 0.12
            seat = 0.9 if str(item["id"]) in {"bed", "king_bed"} else 1.25
            self.camera.eye_y = float(self.camera.floor_y) + seat
            self.camera.look_pitch = -0.08
            clamp_camera(self.camera)
            self._status.config(text=f"You sat on the {item['name'].lower()}. Walk to stand, or right-click it again.")
        elif action == "stood":
            self._seated_on = ""
            self.camera.eye_y = float(self.camera.floor_y) + 1.65
            self.camera.look_pitch = 0.0
            self._status.config(text=f"You stood up from the {item['name'].lower()}.")
        elif action == "opened":
            self._status.config(text=f"The {item['name'].lower()} is open.")
        elif action == "closed":
            self._status.config(text=f"The {item['name'].lower()} is closed.")
        elif action == "on":
            self._status.config(text=f"The {item['name'].lower()} is on.")
        elif action == "off":
            self._status.config(text=f"The {item['name'].lower()} is off.")
        else:
            self._status.config(text=item["name"])
        self._redraw()
        self._schedule_save()

    def _refresh_mode_chrome(self) -> None:
        for key, btn in self._mode_btns.items():
            on = key == self.view_mode
            btn.configure(bg=PILL_ON if on else PILL_OFF, fg="#FFFFFF" if on else INK)
        self.canvas.configure(bg=PAPER_3D if self.view_mode == "3d" else PAPER_2D)
        walking = bool(self.camera.walking)
        self._walk_btn.configure(bg=PILL_ON if walking else PILL_OFF, fg="#FFFFFF" if walking else INK)
        night = str(self.project.get("daylight") or "day") == "night"
        self._day_btn.configure(bg=PILL_ON if not night else PILL_OFF, fg="#FFFFFF" if not night else INK)
        self._night_btn.configure(bg=PILL_ON if night else PILL_OFF, fg="#FFFFFF" if night else INK)
        gender = self._walker_gender()
        for key, btn in self._gender_btns.items():
            on = key == gender
            btn.configure(bg=PILL_ON if on else PILL_OFF, fg="#FFFFFF" if on else INK)
        self._floor_label.config(text=self._floor().get("name") or "First floor")

    def _photo(self, name: str, image_file: str = "") -> tk.PhotoImage | None:
        key = image_file or f"icon:{name}"
        cached = self._icon_cache.get(key)
        if cached is not None:
            return cached
        path = Path(image_file) if image_file else icon_path(name)
        if not path.is_file():
            return None
        try:
            from PIL import Image, ImageTk

            image = Image.open(path).convert("RGBA")
            side = min(image.size)
            left = (image.width - side) // 2
            top = (image.height - side) // 2
            image = image.crop((left, top, left + side, top + side))
            image = image.resize((64, 64), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image, master=self.dialog)
        except (OSError, tk.TclError):
            return None
        self._icon_cache[key] = photo
        self._photos.append(photo)
        return photo

    def _tool_photo(self, name: str) -> tk.PhotoImage | None:
        cached = self._tool_photos.get(name)
        if cached is not None:
            return cached
        path = tool_icon_path(name)
        if not path.exists():
            return None
        try:
            photo = tk.PhotoImage(file=str(path))
        except tk.TclError:
            return None
        self._tool_photos[name] = photo
        self._photos.append(photo)
        return photo

    def _placed_photo(self, item: dict[str, Any], yaw: float, pixel_w: int, pixel_h: int) -> tk.PhotoImage | None:
        from io import BytesIO

        from PIL import Image

        key = f"{item.get('id')}:{item.get('image')}:{round(yaw, 2)}:{pixel_w}x{pixel_h}"
        cached = self._placed_cache.get(key)
        if cached is not None:
            return cached
        path = Path(str(item.get("image") or "")) if item.get("image") else icon_path(str(item["id"]))
        if not path.exists():
            return None
        try:
            image = Image.open(path).convert("RGBA")
        except OSError:
            return None
        size = max(16, int(pixel_w), int(pixel_h))
        image = image.resize((max(16, int(pixel_w)), max(16, int(pixel_h))), Image.Resampling.LANCZOS)
        degrees = -math.degrees(yaw)
        if abs(degrees) > 0.5:
            image = image.rotate(degrees, expand=True, resample=Image.Resampling.BICUBIC)
        buf = BytesIO()
        image.save(buf, format="PNG")
        try:
            photo = tk.PhotoImage(data=buf.getvalue())
        except tk.TclError:
            return None
        self._placed_cache[key] = photo
        self._photos.append(photo)
        return photo

    def _build_object_palette(self) -> None:
        for child in self._palette_inner.winfo_children():
            child.destroy()
        for category, label in CATEGORIES:
            items = items_in(category)
            if not items:
                continue
            tk.Label(self._palette_inner, text=label, font=self._body, fg=ACCENT, bg=SIDEBAR).pack(anchor="w", pady=(6, 2))
            for item in items:
                row = tk.Frame(self._palette_inner, bg=SIDEBAR)
                row.pack(fill="x", pady=1)
                photo = self._photo(str(item["id"]), str(item.get("image") or ""))
                if photo is not None:
                    tk.Button(
                        row,
                        image=photo,
                        command=lambda i=item["id"]: self._choose_object(i),
                        bd=0,
                        relief="flat",
                        bg="#F4F6F8",
                        activebackground="#E7EDF2",
                    ).pack(side="left", padx=(0, 6))
                else:
                    swatch = tk.Frame(row, width=32, height=32, bg=str(item.get("color") or "#90A4AE"))
                    swatch.pack(side="left", padx=2)
                    swatch.pack_propagate(False)
                tk.Button(
                    row,
                    text=str(item["name"]),
                    font=self._small,
                    anchor="w",
                    bg=SIDEBAR,
                    relief="flat",
                    command=lambda i=item["id"]: self._choose_object(i),
                ).pack(side="left", fill="x", expand=True)

    def _choose_object(self, catalog_id: str) -> None:
        item = get_item(catalog_id)
        if item is None:
            return
        self.catalog_id = catalog_id
        tool = str(item.get("tool") or "")
        if tool in RUN_KINDS:
            self._set_tool(tool)
            self._status.config(text=f"{item['name']} — drag to route it.")
            return
        placed = add_object(self.project, catalog_id, *self._drop_point())
        if placed:
            self.selected_id = str(placed.get("id") or "")
            self._set_tool("select")
            self._redraw()
            self._schedule_save()
            self._status.config(text=f"Placed {item['name']}. Drag to move it.")
            return
        self._set_tool("place")
        self._status.config(text=f"Selected {item['name']}. Click the plan to place it.")

    def _drop_point(self) -> tuple[float, float]:
        if self.view_mode == "2d":
            x, z = self.plan.pan_x, self.plan.pan_z
        else:
            x, z = self.camera.tx, self.camera.tz
        count = len(self._floor().get("objects") or []) + len(self._floor().get("marks") or [])
        return x + (count % 5) * 0.6, z + (count // 5) * 0.6

    def _add_custom_object(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.dialog,
            title="Add a custom object image",
            filetypes=[("Images", "*.png *.gif *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if not path:
            return
        name = Path(path).stem.replace("_", " ").title()
        item = add_custom_item(name=name, image_path=path, width=1.0, depth=1.0, height=1.0)
        self._build_object_palette()
        self._choose_object(str(item["id"]))

    def _set_tool(self, tool: str) -> None:
        if self.view_mode == "2d" and tool == "orbit":
            tool = "select"
        if tool == "wall":
            tool = "line"
        self.tool = tool
        self._room_start = None
        self._room_preview = None
        self._wall_start = None
        self._line_preview = None
        self._endpoint = ""
        strip = getattr(self, "_draw_strip_btns", {})
        for key, btn in self._tool_btns.items():
            if key in strip:
                continue
            btn.configure(bg=TOOL_ON if key == tool else "#F5F5F5")
        for key, btn in strip.items():
            on = key == tool
            btn.configure(
                bg="#505050" if on else "#2B2B2B",
                fg="#FFFFFF",
                activebackground="#3D3D3D",
            )
        hints = {
            "select": "Click an object or line, then drag it.",
            "line": "Drag to draw a wall.",
            "room": "Drag a rectangle to draw a room.",
            "place": "Click the plan to place the selected object.",
            "mark": "Click to drop a mark.",
            "orbit": "Drag to look around in 3D.",
            "eraser": "Click a wall, object, or line to delete it.",
            "electrical": "Drag copper wire where it needs to run.",
            "water": "Drag a water line.",
            "gas": "Drag a gas line.",
            "drain": "Drag a drain line.",
        }
        if hasattr(self, "_hint"):
            self._hint.config(text=hints.get(tool, ""))
        if hasattr(self, "_draw_strip_hint"):
            self._draw_strip_hint.config(text=hints.get(tool, ""))
        if hasattr(self, "canvas"):
            draw_tools = {"line", "room", "wall", "electrical", "water", "gas", "drain"}
            self.canvas.configure(cursor="crosshair" if tool in draw_tools else "arrow")

    def _toggle_site(self) -> None:
        site = self.project.setdefault("site", dict(DEFAULT_SITE))
        site["enabled"] = bool(self._site_on.get())
        site["ground"] = self._ground_var.get()
        site["terrain"] = self._terrain_var.get()
        site["contours"] = True
        self._redraw()
        self._schedule_save()

    def _open_map(self, initial: str = "") -> None:
        from silva.gui.planner_map_dialog import show_planner_map_dialog

        show_planner_map_dialog(initial=initial, on_map=self.apply_speech)

    def apply_speech(self, text: str) -> str:
        try:
            from silva.commands.planner_phrases import (
                is_planner_close_ask,
                is_planner_sit_ask,
                is_planner_walk_ask,
                match_planner_draw_tool,
                match_planner_view,
            )

            if is_planner_close_ask(text):
                self.close()
                return "I closed the planner."
            if is_planner_sit_ask(text):
                self.set_view_mode("3d")
                self.set_walking(True)
                return "Click the chair, sofa, bed, or bench to sit. Hold Shift and click when you want to pick it up."
            if is_planner_walk_ask(text):
                view = match_planner_view(text)
                if view:
                    self.set_view_mode(view)
                self.set_walking(True)
                return "Walk is on. Click a chair, bed, door, or drawer to use it. W A S D moves, and Shift runs."
            tool = match_planner_draw_tool(text)
        except Exception:
            tool = None
        if tool:
            self._set_tool(tool)
            spoken = (
                "Draw line is on. Drag on the plan to sketch walls."
                if tool == "line"
                else "Draw room is on. Drag a rectangle on the plan."
            )
            self._status.config(text=spoken)
            return spoken
        result = apply_instruction(self.project, text, selected_id=self.selected_id)
        if not result:
            return ""
        site = self.project.get("site") or {}
        self._site_on.set(bool(site.get("enabled")))
        if site.get("ground"):
            self._ground_var.set(str(site["ground"]))
        if site.get("terrain"):
            self._terrain_var.set(str(site["terrain"]))
        self._refresh_mode_chrome()
        self._redraw()
        self._schedule_save()
        self._status.config(text=result)
        if "furniture" in result.lower() or result.lower().startswith("i mapped"):
            self._refresh_object_pictures()
        return result

    def _apply_line_edit(self) -> None:
        found = find_item(self.project, self.selected_id) if self.selected_id else None
        if not found or found[0] != "walls":
            self._status.config(text="Click a line first.")
            return
        length = parse_length(self._length_var.get())
        angle_raw = self._angle_var.get().strip()
        angle = None
        if angle_raw:
            try:
                angle = float(angle_raw.replace("°", "").replace("deg", "").strip())
            except ValueError:
                angle = None
        update_wall_geometry(found[1], length_m=length, angle_deg=angle)
        rebuild_rooms_from_lines(self._floor())
        self._redraw()
        self._schedule_save()
        self._status.config(text="Updated that line.")

    def _fill_line_editor(self) -> None:
        found = find_item(self.project, self.selected_id) if self.selected_id else None
        if not found or found[0] != "walls":
            self._length_var.set("")
            self._angle_var.set("")
            return
        wall = found[1]
        self._length_var.set(format_length(distance(wall["x1"], wall["z1"], wall["x2"], wall["z2"])))
        ang = math.degrees(math.atan2(float(wall["x2"]) - float(wall["x1"]), float(wall["z2"]) - float(wall["z1"])))
        self._angle_var.set(f"{ang:.0f}")

    def _line_points(self) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for wall in list(self._floor().get("walls") or []) + list(self._floor().get("runs") or []):
            pts.append((float(wall["x1"]), float(wall["z1"])))
            pts.append((float(wall["x2"]), float(wall["z2"])))
        return pts

    def _floor(self) -> dict[str, Any]:
        return active_floor(self.project)

    def _sync_views(self) -> None:
        self.project["view_mode"] = self.view_mode
        self.project["camera"] = {
            "yaw": self.camera.yaw,
            "pitch": self.camera.pitch,
            "distance": self.camera.distance,
            "tx": self.camera.tx,
            "tz": self.camera.tz,
            "eye_y": self.camera.eye_y,
            "look_pitch": self.camera.look_pitch,
        }
        self.project["plan"] = {"pan_x": self.plan.pan_x, "pan_z": self.plan.pan_z, "ppm": self.plan.ppm}

    def _schedule_save(self) -> None:
        if self._save_job is not None:
            try:
                self.dialog.after_cancel(self._save_job)
            except tk.TclError:
                pass
        self._save_job = self.dialog.after(700, self._save_now)

    def _save_now(self) -> None:
        self._save_job = None
        self._sync_views()
        save_project(self.project)
        area = total_sq_ft(self._floor().get("rooms") or [])
        self._status.config(text=f"Saved · {format_sq_ft(area)}")

    def _new_floor(self) -> None:
        floor = add_floor(self.project, f"Floor {len(self.project.get('floors') or []) + 1}")
        self.selected_id = ""
        self._refresh_mode_chrome()
        self._redraw()
        self._schedule_save()
        self._status.config(text=f"Added {floor['name']}.")

    def _upgrade(self) -> None:
        if not self.selected_id:
            self._status.config(text="Select a line or object first, then Upgrade.")
            return
        found = find_item(self.project, self.selected_id)
        if found is None:
            return
        kind, item = found
        if kind == "walls":
            item["thickness"] = min(0.4, float(item.get("thickness") or 0.15) + 0.05)
            item["finish"] = "brick"
            self._redraw()
            self._schedule_save()
            self._status.config(text="Upgraded that wall.")
            return
        nxt = next_upgrade(str(item.get("catalog_id") or ""))
        if nxt is None:
            self._status.config(text="That item has no upgrade yet.")
            return
        upgrade_item(self.project, self.selected_id)
        self._redraw()
        self._schedule_save()
        self._status.config(text=f"Upgraded to {nxt['name']}.")

    def _rotate(self, degrees: float = 90.0) -> None:
        if not self.selected_id:
            self._status.config(text="Click an object first, then rotate.")
            return
        if not rotate_item(self.project, self.selected_id, degrees):
            self._status.config(text="That item does not rotate.")
            return
        self._redraw()
        self._schedule_save()
        self._status.config(text=f"Rotated {int(degrees)}°.")

    def _delete(self) -> None:
        if not self.selected_id:
            self._status.config(text="Click a wall, object, or line first, then Delete.")
            return
        delete_item(self.project, self.selected_id)
        self.selected_id = ""
        self._redraw()
        self._schedule_save()
        self._status.config(text="Deleted.")

    def _delete_all(self) -> None:
        clear_floor(self.project)
        self.selected_id = ""
        self._redraw()
        self._schedule_save()
        self._status.config(text="Cleared this floor.")

    def _import_media(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.dialog,
            title="Import a photo or video",
            filetypes=[
                ("Photos and video", "*.png *.jpg *.jpeg *.webp *.gif *.mp4 *.mov *.avi *.mkv"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self._save_now()
        self._status.config(text="Rendering… Pause if the PC is busy.")
        self._render_job.start(
            path,
            on_status=lambda text: self.dialog.after(0, lambda t=text: self._status.config(text=t)),
            on_done=lambda text: self.dialog.after(0, lambda t=text: self._finish_render(t)),
        )

    def _finish_render(self, message: str) -> None:
        self.project = ensure_project(current_project())
        self._build_object_palette()
        self._redraw()
        self._status.config(text=message)

    def _pause_render(self) -> None:
        self._render_job.pause()
        self._status.config(text="Render paused.")

    def _play_render(self) -> None:
        self._render_job.play()
        self._status.config(text="Rendering…")

    def _clear_select(self) -> None:
        self.selected_id = ""
        self._wall_start = None
        self._room_start = None
        self._room_preview = None
        self._redraw()

    def _canvas_size(self) -> tuple[int, int]:
        return max(self.canvas.winfo_width(), 40), max(self.canvas.winfo_height(), 40)

    def _world_at(self, event) -> tuple[float, float] | None:
        width, height = self._canvas_size()
        if self.view_mode == "2d":
            x, z = screen_to_world(event.x, event.y, self.plan, width, height)
        else:
            hit = unproject_floor(event.x, event.y, self.camera, width, height)
            if hit is None:
                return None
            x, z = hit
        x, z = snap(x), snap(z)
        return snap_to_points(x, z, self._line_points())

    def _hit_object(self, event) -> str:
        world = self._world_at(event)
        floor = self._floor()
        if self.view_mode == "2d" and world is not None:
            wx, wz = world
            for wall in reversed(list(floor.get("walls") or []) + list(floor.get("runs") or [])):
                if hit_segment(wx, wz, float(wall["x1"]), float(wall["z1"]), float(wall["x2"]), float(wall["z2"])):
                    return str(wall.get("id") or "")
            for obj in reversed(list(floor.get("objects") or []) + list(floor.get("marks") or [])):
                item = get_item(str(obj.get("catalog_id") or ""))
                if item is None:
                    continue
                hw, hd = float(item["w"]) / 2.0, float(item["d"]) / 2.0
                if abs(float(obj["x"]) - wx) <= hw and abs(float(obj["z"]) - wz) <= hd:
                    return str(obj.get("id") or "")
            for room in reversed(list(floor.get("rooms") or [])):
                if point_in_room(wx, wz, room):
                    return str(room.get("id") or "")
            return ""
        width, height = self._canvas_size()
        best_id = ""
        best_z = 1e9
        for obj in list(floor.get("objects") or []) + list(floor.get("marks") or []):
            item = get_item(str(obj.get("catalog_id") or ""))
            if item is None:
                continue
            point = project((float(obj["x"]), item["h"] * 0.5, float(obj["z"])), self.camera, width, height)
            if point is None:
                continue
            px, py, depth = point
            radius = 22 if item["category"] == "marks" else 28
            if (px - event.x) ** 2 + (py - event.y) ** 2 <= radius * radius and depth < best_z:
                best_z = depth
                best_id = str(obj.get("id") or "")
        for wall in list(floor.get("walls") or []) + list(floor.get("runs") or []):
            mid = project(
                ((float(wall["x1"]) + float(wall["x2"])) / 2.0, 1.2, (float(wall["z1"]) + float(wall["z2"])) / 2.0),
                self.camera,
                width,
                height,
            )
            if mid is None:
                continue
            if (mid[0] - event.x) ** 2 + (mid[1] - event.y) ** 2 <= 26 * 26 and mid[2] < best_z:
                best_z = mid[2]
                best_id = str(wall.get("id") or "")
        return best_id

    def _on_press(self, event) -> None:
        self._press = (event.x, event.y)
        self._last = (event.x, event.y)
        self._endpoint = ""
        if self.camera.walking:
            self._drag = "carry"
            try:
                self.canvas.focus_set()
            except tk.TclError:
                pass
            return
        if self.tool == "eraser":
            hit = self._hit_object(event)
            if hit:
                delete_item(self.project, hit)
                self.selected_id = ""
                self._redraw()
                self._schedule_save()
                self._status.config(text="Deleted.")
            return
        if self.tool in {"line", "wall"} or self.tool in RUN_KINDS:
            start = self._world_at(event)
            if start is None:
                self._status.config(text="Click the floor to start a line.")
                return
            self._wall_start = start
            self._line_preview = None
            self._drag = "line"
            return
        if self.tool == "room":
            start = self._world_at(event)
            if start is None:
                self._status.config(text="Click the floor to start a room.")
                return
            self._room_start = start
            self._drag = "room"
            return
        hit = self._hit_object(event)
        world = self._world_at(event)
        if hit and world:
            found = find_item(self.project, hit)
            if found and found[0] == "walls" and self.tool == "select":
                wall = found[1]
                self._endpoint = endpoint_hit(world[0], world[1], wall["x1"], wall["z1"], wall["x2"], wall["z2"])
                self.selected_id = hit
                self._fill_line_editor()
                self._drag = "endpoint" if self._endpoint else "move"
                self._redraw()
                return
        if hit and self.tool in {"select", "orbit", "place", "mark"}:
            self.selected_id = hit
            self._fill_line_editor()
            self._drag = "move"
            self._redraw()
            return
        if self.tool == "orbit" and self.view_mode == "3d":
            self.selected_id = ""
            self._drag = "orbit"
            self._redraw()
            return
        if self.tool == "select" and self.view_mode == "2d":
            self.selected_id = ""
            self._drag = "pan"
            self._redraw()
            return
        self._drag = "click"

    def _on_drag(self, event) -> None:
        dx = event.x - self._last[0]
        dy = event.y - self._last[1]
        self._last = (event.x, event.y)
        if self._drag == "orbit":
            self.camera.yaw -= dx * 0.008
            self.camera.pitch += dy * 0.008
            clamp_camera(self.camera)
            self._redraw()
            return
        if self._drag == "pan":
            self._pan(dx, dy)
            return
        if self._drag == "line" and self._wall_start is not None:
            now = self._world_at(event)
            if now is None:
                return
            self._line_preview = (self._wall_start[0], self._wall_start[1], now[0], now[1])
            self._redraw()
            return
        if self._drag == "room" and self._room_start is not None:
            now = self._world_at(event)
            if now is None:
                return
            self._room_preview = (self._room_start[0], self._room_start[1], now[0], now[1])
            self._redraw()
            return
        if self._drag == "endpoint" and self.selected_id:
            now = self._world_at(event)
            if now is None:
                return
            found = find_item(self.project, self.selected_id)
            if found and found[0] == "walls":
                if self._endpoint == "a":
                    found[1]["x1"], found[1]["z1"] = now
                else:
                    found[1]["x2"], found[1]["z2"] = now
                self._fill_line_editor()
                self._redraw()
            return
        if self._drag == "move" and self.selected_id:
            hit = self._world_at(event)
            if hit is None:
                return
            move_item(self.project, self.selected_id, hit[0], hit[1])
            self._redraw()

    def _on_release(self, event) -> None:
        moved = abs(event.x - self._press[0]) + abs(event.y - self._press[1])
        drag = self._drag
        self._drag = ""
        if drag == "carry":
            self._carry_or_place(event)
            return
        if drag == "use":
            self._use_look_target(event)
            return
        if drag == "line":
            preview = self._line_preview
            self._wall_start = None
            self._line_preview = None
            if preview:
                if self.tool in RUN_KINDS:
                    run = add_run(self.project, self.tool, preview[0], preview[1], preview[2], preview[3])
                    if run:
                        self.selected_id = str(run["id"])
                        length = format_length(distance(preview[0], preview[1], preview[2], preview[3]))
                        self._status.config(text=f"{run['label']} {length}")
                        self._schedule_save()
                else:
                    wall = add_wall(self.project, preview[0], preview[1], preview[2], preview[3])
                    if wall:
                        self.selected_id = str(wall["id"])
                        self._fill_line_editor()
                        length = format_length(distance(preview[0], preview[1], preview[2], preview[3]))
                        rooms = self._floor().get("rooms") or []
                        extra = f" · {len(rooms)} room(s), {format_sq_ft(total_sq_ft(rooms))}" if rooms else ""
                        self._status.config(text=f"Line {length}{extra}")
                        self._schedule_save()
            elif moved <= 6:
                hit = self._hit_object(event)
                found = find_item(self.project, hit) if hit else None
                if found and found[0] == "walls":
                    self.selected_id = hit
                    self._fill_line_editor()
            self._redraw()
            return
        if drag == "endpoint":
            rebuild_rooms_from_lines(self._floor())
            self._fill_line_editor()
            self._schedule_save()
            self._redraw()
            return
        if drag == "room":
            preview = self._room_preview
            self._room_start = None
            self._room_preview = None
            if preview:
                room = add_room(self.project, preview[0], preview[1], preview[2], preview[3])
                if room:
                    self.selected_id = str(room["id"])
                    self._status.config(text=f"Drew {room['name']} · {format_sq_ft(room_area_sq_ft(room))}")
                    self._schedule_save()
            self._redraw()
            return
        if drag == "move":
            self._schedule_save()
            return
        if drag in {"orbit", "pan"} and moved > 6:
            self._schedule_save()
            return
        if self.tool in {"place", "mark"}:
            hit = self._world_at(event)
            if hit is None:
                return
            catalog_id = self.catalog_id
            item = get_item(catalog_id)
            if self.tool == "mark" and item and item["category"] != "marks":
                catalog_id = "mark"
            placed = add_object(self.project, catalog_id, hit[0], hit[1])
            if placed:
                self.selected_id = str(placed.get("id") or "")
                self._redraw()
                self._schedule_save()
            return
        if self.tool in {"wall", "line"} and moved <= 6:
            return

    def _pan(self, dx: float, dy: float) -> None:
        if self.view_mode == "2d":
            self.plan.pan_x -= dx / max(self.plan.ppm, 1.0)
            self.plan.pan_z -= dy / max(self.plan.ppm, 1.0)
        else:
            step = self.camera.distance * 0.004
            self.camera.tx -= (dx * math.cos(self.camera.yaw) + dy * math.sin(self.camera.yaw)) * step
            self.camera.tz -= (dy * math.cos(self.camera.yaw) - dx * math.sin(self.camera.yaw)) * step
        self._redraw()

    def _on_right_press(self, event) -> None:
        self._press = (event.x, event.y)
        self._last = (event.x, event.y)
        if self.camera.walking:
            self._drag = "use"
            return
        hit = self._hit_object(event)
        if hit:
            self.selected_id = hit
            self._fill_line_editor()
            self._drag = "menu"
            self._redraw()
            return
        self._drag = "pan"

    def _on_right_drag(self, event) -> None:
        if self._drag != "pan":
            return
        dx = event.x - self._last[0]
        dy = event.y - self._last[1]
        self._last = (event.x, event.y)
        self._pan(dx, dy)

    def _on_right_release(self, event) -> None:
        moved = abs(event.x - self._press[0]) + abs(event.y - self._press[1])
        drag = self._drag
        self._drag = ""
        if drag == "use":
            self._use_look_target(event)
            return
        if drag == "menu" or (moved <= 6 and self._hit_object(event)):
            if not self.selected_id:
                self.selected_id = self._hit_object(event)
            self._show_item_menu(event)
            return
        if drag == "pan" and moved > 6:
            self._schedule_save()

    def _show_item_menu(self, event) -> None:
        if not self.selected_id:
            return
        menu = tk.Menu(self.dialog, tearoff=0, font=self._small)
        menu.add_command(label="Delete", command=self._delete)
        menu.add_command(label="Rotate", command=lambda: self._rotate(15))
        # Extra rows can be added under these later.
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    def _on_wheel(self, event) -> None:
        width, height = self._canvas_size()
        if self.view_mode == "2d":
            factor = 1.12 if event.delta > 0 else 1 / 1.12
            zoom_at(self.plan, event.x, event.y, width, height, factor)
        else:
            delta = -1 if event.delta > 0 else 1
            self.camera.distance *= 1.0 + (0.08 * delta)
            clamp_camera(self.camera)
        self._redraw()

    def _box_corners(self, x: float, z: float, w: float, d: float, h: float, yaw: float, y0: float = 0.0) -> list[tuple[float, float, float]]:
        hw, hd = w / 2.0, d / 2.0
        c, s = math.cos(yaw), math.sin(yaw)
        pts: list[tuple[float, float, float]] = []
        for dx, dz in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)):
            rx = dx * c - dz * s
            rz = dx * s + dz * c
            pts.append((x + rx, y0, z + rz))
        for dx, dz in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)):
            rx = dx * c - dz * s
            rz = dx * s + dz * c
            pts.append((x + rx, y0 + h, z + rz))
        return pts

    def _draw_box(
        self,
        corners: list[tuple[float, float, float]],
        fill: str,
        outline: str,
        width: int,
        height: int,
        *,
        glass: bool = False,
    ) -> None:
        faces = (
            (0, 1, 2, 3),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        )
        drawn: list[tuple[float, tuple[float, ...], str]] = []
        for face in faces:
            pts3 = [corners[i] for i in face]
            pts2 = [project(p, self.camera, width, height) for p in pts3]
            if any(p is None for p in pts2):
                continue
            depth = sum(p[2] for p in pts2 if p is not None) / 4.0
            flat = tuple(coord for p in pts2 if p is not None for coord in (p[0], p[1]))
            drawn.append((depth, flat, fill))
        drawn.sort(key=lambda item: item[0], reverse=True)
        for _depth, flat, color in drawn:
            if len(flat) < 8:
                continue
            options: dict[str, Any] = {
                "fill": color,
                "outline": outline if outline else "",
                "width": 2 if outline else 0,
            }
            if glass:
                options["stipple"] = "gray50"
            self.canvas.create_polygon(*flat, **options)

    def _draw_mesh(self, obj: dict[str, Any], item: dict[str, Any], yaw: float, outline: str, width: int, height: int) -> None:
        from silva.planner.meshes import mesh_boxes

        spin = math.cos(yaw), math.sin(yaw)
        parts = sorted(mesh_boxes(item, obj), key=lambda part: 1 if part.get("glass") else 0)
        for part in parts:
            dx = float(part["dx"])
            dz = float(part["dz"])
            x = float(obj["x"]) + dx * spin[0] - dz * spin[1]
            z = float(obj["z"]) + dx * spin[1] + dz * spin[0]
            corners = self._box_corners(
                x,
                z,
                float(part["w"]),
                float(part["d"]),
                float(part["h"]),
                yaw + float(part.get("yaw") or 0),
                y0=float(part["dy"]) + float(obj.get("lift") or 0.0),
            )
            edge = "" if part.get("glass") else outline
            self._draw_box(corners, str(part["color"]), edge, width, height, glass=bool(part.get("glass")))

    def _draw_photo_billboard(self, obj: dict[str, Any], item: dict[str, Any], width: int, height: int) -> None:
        lift = float(obj.get("lift") or 0.0)
        x = float(obj["x"])
        z = float(obj["z"])
        tall = max(0.4, float(item.get("h") or 1.0))
        foot = project((x, lift, z), self.camera, width, height)
        head = project((x, lift + tall, z), self.camera, width, height)
        if foot is None or head is None:
            self._draw_mesh(obj, item, float(obj.get("yaw") or 0.0), "#1B2838", width, height)
            return
        pixel_h = max(48, int(abs(foot[1] - head[1])))
        pixel_w = max(36, int(pixel_h * float(item.get("w") or 1.0) / tall))
        photo = self._placed_photo(item, float(obj.get("yaw") or 0.0), pixel_w, pixel_h)
        if photo is None:
            self._draw_mesh(obj, item, float(obj.get("yaw") or 0.0), "#1B2838", width, height)
            return
        self.canvas.create_image((foot[0] + head[0]) / 2.0, (foot[1] + head[1]) / 2.0, image=photo)

    def _request_redraw(self) -> None:
        if self._closed or self._redraw_job:
            return
        try:
            self._redraw_job = self.dialog.after_idle(self._flush_redraw)
        except tk.TclError:
            self._redraw()

    def _flush_redraw(self) -> None:
        self._redraw_job = None
        self._redraw()

    def _decal(self, path: str, pixel_h: int) -> tk.PhotoImage | None:
        bucket = max(48, min(160, int(pixel_h / 32) * 32 or 48))
        key = (path, bucket)
        cached = self._decal_cache.get(key)
        if cached is not None:
            return cached
        if not Path(path).is_file():
            return None
        try:
            from PIL import Image, ImageTk

            image = Image.open(path).convert("RGBA")
            image.thumbnail((bucket, bucket), Image.Resampling.BILINEAR)
            photo = ImageTk.PhotoImage(image, master=self.dialog)
        except (OSError, tk.TclError):
            return None
        if len(self._decal_cache) > 64:
            self._decal_cache.clear()
        self._decal_cache[key] = photo
        self._photos.append(photo)
        return photo

    def _stamp_facing_photo(self, obj: dict[str, Any], item: dict[str, Any], yaw: float, width: int, height: int) -> None:
        from silva.planner.meshes import facing_picture

        path = facing_picture(
            item,
            float(obj.get("x") or 0),
            float(obj.get("z") or 0),
            yaw,
            self.camera.tx,
            self.camera.tz,
        )
        if not path:
            return
        lift = float(obj.get("lift") or 0.0)
        x = float(obj["x"])
        z = float(obj["z"])
        tall = max(0.3, float(item.get("h") or 1.0))
        foot = project((x, lift, z), self.camera, width, height)
        head = project((x, lift + tall, z), self.camera, width, height)
        if foot is None or head is None:
            return
        pixel_h = max(32, min(160, int(abs(foot[1] - head[1]))))
        photo = self._decal(path, pixel_h)
        if photo is None:
            return
        self.canvas.create_image((foot[0] + head[0]) / 2.0, (foot[1] + head[1]) / 2.0, image=photo)

    def _stamp_wall_photo(self, x: float, z: float, tall: float, finish_id: str, width: int, height: int) -> None:
        item = get_item(finish_id) or get_item("painted_wall")
        path = str((item or {}).get("image") or "")
        if not path:
            return
        foot = project((x, 0.0, z), self.camera, width, height)
        head = project((x, tall, z), self.camera, width, height)
        if foot is None or head is None:
            return
        photo = self._decal(path, max(32, min(120, int(abs(foot[1] - head[1])))))
        if photo is None:
            return
        self.canvas.create_image((foot[0] + head[0]) / 2.0, (foot[1] + head[1]) / 2.0, image=photo)

    def _redraw(self) -> None:
        if self._closed:
            return
        self._sync_carried()
        if self.view_mode == "2d":
            self._redraw_2d()
        else:
            self._redraw_3d()

    def _redraw_2d(self) -> None:
        self.canvas.delete("all")
        width, height = self._canvas_size()
        self.canvas.create_rectangle(0, 0, width, height, fill=PAPER_2D, outline="")
        step = 0.5
        span = max(width, height) / max(self.plan.ppm, 1.0) + 4
        x0 = math.floor((self.plan.pan_x - span) / step) * step
        z0 = math.floor((self.plan.pan_z - span) / step) * step
        x = x0
        while x <= self.plan.pan_x + span:
            a = world_to_screen(x, self.plan.pan_z - span, self.plan, width, height)
            b = world_to_screen(x, self.plan.pan_z + span, self.plan, width, height)
            major = abs(x) < 1e-6 or abs(x / 2.0 - round(x / 2.0)) < 1e-6
            self.canvas.create_line(a[0], a[1], b[0], b[1], fill=GRID_2D_MAJOR if major else GRID_2D)
            x += step
        z = z0
        while z <= self.plan.pan_z + span:
            a = world_to_screen(self.plan.pan_x - span, z, self.plan, width, height)
            b = world_to_screen(self.plan.pan_x + span, z, self.plan, width, height)
            major = abs(z) < 1e-6 or abs(z / 2.0 - round(z / 2.0)) < 1e-6
            self.canvas.create_line(a[0], a[1], b[0], b[1], fill=GRID_2D_MAJOR if major else GRID_2D)
            z += step

        self._draw_site_2d(width, height)
        floor = self._floor()
        for room in floor.get("rooms") or []:
            self._draw_room_2d(room, width, height)
        if self._room_preview:
            x1, z1, x2, z2 = self._room_preview
            a = world_to_screen(x1, z1, self.plan, width, height)
            b = world_to_screen(x2, z2, self.plan, width, height)
            self.canvas.create_rectangle(a[0], a[1], b[0], b[1], outline=SELECT, dash=(4, 3), width=2)

        for wall in floor.get("walls") or []:
            self._draw_line_2d(wall, width, height)
        for run in floor.get("runs") or []:
            self._draw_run_2d(run, width, height)
        if self._line_preview:
            payload = {
                "x1": self._line_preview[0],
                "z1": self._line_preview[1],
                "x2": self._line_preview[2],
                "z2": self._line_preview[3],
                "id": "",
                "kind": self.tool if self.tool in RUN_KINDS else "electrical",
            }
            if self.tool in RUN_KINDS:
                self._draw_run_2d(payload, width, height, preview=True)
            else:
                self._draw_line_2d(payload, width, height, preview=True)

        for obj in floor.get("objects") or []:
            self._draw_item_2d(obj, width, height)
        for mark in floor.get("marks") or []:
            self._draw_item_2d(mark, width, height, mark=True)
        self._draw_walker_2d(width, height)
        self._draw_build_marker_2d(width, height)

        area = total_sq_ft(floor.get("rooms") or [])
        self.canvas.create_text(14, height - 16, text=format_sq_ft(area), fill=MUTED, font=self._small, anchor="w")
        self._draw_empty_prompt(width, height)

    def _draw_site_2d(self, width: int, height: int) -> None:
        site = self.project.get("site") or {}
        if not site.get("enabled"):
            return
        fills = {"grass": "#8FBC8F", "dirt": "#C4A574", "gravel": "#B0B0A8", "rock": "#8A8A86"}
        ox = float(site.get("ox") or -6)
        oz = float(site.get("oz") or -6)
        w = float(site.get("width") or 24)
        d = float(site.get("depth") or 30)
        a = world_to_screen(ox, oz, self.plan, width, height)
        b = world_to_screen(ox + w, oz + d, self.plan, width, height)
        self.canvas.create_rectangle(a[0], a[1], b[0], b[1], fill=fills.get(str(site.get("ground") or "grass"), "#8FBC8F"), outline="#5D6D40", width=2)
        land = Path(str(site.get("image") or ""))
        if land.is_file():
            try:
                from PIL import Image, ImageTk

                image = Image.open(land).convert("RGBA")
                image = image.resize((max(8, int(abs(b[0] - a[0]))), max(8, int(abs(b[1] - a[1])))), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(image, master=self.canvas)
                self._photos.append(photo)
                self.canvas.create_image((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0, image=photo)
            except (OSError, tk.TclError):
                pass
        if site.get("contours"):
            spacing = 2.0 if site.get("terrain") == "flat" else 1.2
            x = ox + spacing
            while x < ox + w:
                p1 = world_to_screen(x, oz, self.plan, width, height)
                p2 = world_to_screen(x, oz + d, self.plan, width, height)
                self.canvas.create_line(p1[0], p1[1], p2[0], p2[1], fill="#6B8F6B", dash=(6, 4))
                x += spacing
        label = world_to_screen(ox + 0.4, oz + 0.4, self.plan, width, height)
        self.canvas.create_text(
            label[0],
            label[1],
            text=f"Site · {site.get('ground')} · {site.get('terrain')}",
            fill="#2E4A2E",
            font=self._small,
            anchor="nw",
        )

    def _draw_line_2d(self, wall: dict[str, Any], width: int, height: int, *, preview: bool = False) -> None:
        a = world_to_screen(float(wall["x1"]), float(wall["z1"]), self.plan, width, height)
        b = world_to_screen(float(wall["x2"]), float(wall["z2"]), self.plan, width, height)
        selected = wall.get("id") == self.selected_id
        color = SELECT if selected or preview else WALL_2D
        self.canvas.create_line(a[0], a[1], b[0], b[1], fill=color, width=7 if selected else 5, capstyle="round")
        self.canvas.create_oval(a[0] - 4, a[1] - 4, a[0] + 4, a[1] + 4, fill="#FFFFFF", outline=color)
        self.canvas.create_oval(b[0] - 4, b[1] - 4, b[0] + 4, b[1] + 4, fill="#FFFFFF", outline=color)
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        label = format_length(distance(float(wall["x1"]), float(wall["z1"]), float(wall["x2"]), float(wall["z2"])))
        self.canvas.create_rectangle(mid[0] - 28, mid[1] - 18, mid[0] + 28, mid[1] - 4, fill="#FFFFFF", outline="#D0D5DA")
        self.canvas.create_text(mid[0], mid[1] - 11, text=label, fill=INK, font=self._small)

    def _draw_run_2d(self, run: dict[str, Any], width: int, height: int, *, preview: bool = False) -> None:
        style = RUN_KINDS.get(str(run.get("kind") or ""), {"color": "#B87333", "width": 4, "dash": ()})
        a = world_to_screen(float(run["x1"]), float(run["z1"]), self.plan, width, height)
        b = world_to_screen(float(run["x2"]), float(run["z2"]), self.plan, width, height)
        color = SELECT if run.get("id") == self.selected_id or preview else str(style.get("color") or "#B87333")
        dash = style.get("dash") or ()
        self.canvas.create_line(
            a[0],
            a[1],
            b[0],
            b[1],
            fill=color,
            width=int(style.get("width") or 4),
            dash=dash or None,
            capstyle="round",
        )
        label = str(run.get("label") or style.get("name") or "")
        if label:
            self.canvas.create_text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 10, text=label, fill=INK, font=self._small)

    def _draw_room_2d(self, room: dict[str, Any], width: int, height: int) -> None:
        pts = room_points(room)
        selected = room.get("id") == self.selected_id
        if len(pts) >= 3:
            flat = []
            for px, pz in pts:
                flat.extend(world_to_screen(px, pz, self.plan, width, height))
            self.canvas.create_polygon(*flat, fill=str(room.get("floor_color") or WOOD), outline=SELECT if selected else WALL_2D, width=2)
            cx, cz = room_center(room)
            label_at = world_to_screen(cx, cz, self.plan, width, height)
        else:
            x, z, w, d = float(room.get("x") or 0), float(room.get("z") or 0), float(room.get("w") or 0), float(room.get("d") or 0)
            a = world_to_screen(x, z, self.plan, width, height)
            b = world_to_screen(x + w, z + d, self.plan, width, height)
            self.canvas.create_rectangle(a[0], a[1], b[0], b[1], fill=WOOD, outline=SELECT if selected else WALL_2D, width=2)
            label_at = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        label = f"{room.get('name') or 'Room'} ({format_sq_ft(room_area_sq_ft(room))})"
        self.canvas.create_rectangle(label_at[0] - 78, label_at[1] - 10, label_at[0] + 78, label_at[1] + 10, fill="#3A3A3A", outline="")
        self.canvas.create_text(label_at[0], label_at[1], text=label, fill="#FFFFFF", font=self._small)

    def _dimension(self, x1: float, y1: float, x2: float, y2: float, text: str) -> None:
        self.canvas.create_line(x1, y1, x2, y2, fill="#7A8A99")
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        self.canvas.create_text(mx, my - 8 if abs(y2 - y1) < 2 else my, text=text, fill="#5D6D7E", font=self._small)

    def _draw_item_2d(self, obj: dict[str, Any], width: int, height: int, *, mark: bool = False) -> None:
        item = get_item(str(obj.get("catalog_id") or ("mark" if mark else "")))
        if item is None:
            return
        yaw = float(obj.get("yaw") or 0.0)
        hw, hd = float(item["w"]) / 2.0, float(item["d"]) / 2.0
        cx, cz = float(obj["x"]), float(obj["z"])
        c, s = math.cos(yaw), math.sin(yaw)
        pts = []
        for dx, dz in ((-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)):
            rx = dx * c - dz * s
            rz = dx * s + dz * c
            pts.extend(world_to_screen(cx + rx, cz + rz, self.plan, width, height))
        selected = obj.get("id") == self.selected_id
        self.canvas.create_polygon(
            *pts,
            fill=str(item["color"]),
            outline=SELECT if selected else "",
            width=2 if selected else 0,
        )
        label_at = world_to_screen(cx, cz, self.plan, width, height)
        pixel_w = max(24, int(abs(item["w"]) * self.plan.ppm))
        pixel_h = max(24, int(abs(item["d"]) * self.plan.ppm))
        photo = self._placed_photo(item, yaw, pixel_w, pixel_h)
        if photo is None:
            photo = self._photo(str(item["id"]), str(item.get("image") or ""))
        if photo is not None:
            self.canvas.create_image(label_at[0], label_at[1], image=photo)
        if selected:
            pad = max(pixel_w, pixel_h) // 2 + 8
            self.canvas.create_rectangle(
                label_at[0] - pad,
                label_at[1] - pad,
                label_at[0] + pad,
                label_at[1] + pad,
                outline=SELECT,
                width=2,
                dash=(4, 2),
            )
        self.canvas.create_text(
            label_at[0],
            label_at[1] + max(18, pixel_h // 2 + 10),
            text=str(obj.get("label") or item["name"]),
            fill=INK,
            font=self._small,
        )

    def _redraw_3d(self) -> None:
        self.canvas.delete("all")
        width, height = self._canvas_size()
        night = str(self.project.get("daylight") or "day") == "night"
        sky = "#1B2430" if night else PAPER_3D
        self.canvas.create_rectangle(0, 0, width, height, fill=sky, outline="")
        orb = "#F5F3CE" if night else "#F6C445"
        self.canvas.create_oval(width - 78, 18, width - 42, 54, fill=orb, outline="")
        self.canvas.create_text(width - 60, 66, text="Moon" if night else "Sun", fill="#FFFFFF" if night else MUTED, font=self._small)
        extent = 14
        for i in range(-extent, extent + 1):
            color = "#9BB4C6" if i % 4 == 0 else GRID_3D
            a = project((i, 0, -extent), self.camera, width, height)
            b = project((i, 0, extent), self.camera, width, height)
            if a and b:
                self.canvas.create_line(a[0], a[1], b[0], b[1], fill=color)
            a = project((-extent, 0, i), self.camera, width, height)
            b = project((extent, 0, i), self.camera, width, height)
            if a and b:
                self.canvas.create_line(a[0], a[1], b[0], b[1], fill=color)

        self._draw_site_3d(width, height)
        floor = self._floor()
        for room in floor.get("rooms") or []:
            self._draw_room_3d(room, width, height)
        for wall in floor.get("walls") or []:
            x1, z1, x2, z2 = float(wall["x1"]), float(wall["z1"]), float(wall["x2"]), float(wall["z2"])
            mx, mz = (x1 + x2) / 2.0, (z1 + z2) / 2.0
            length = math.hypot(x2 - x1, z2 - z1) or 0.2
            yaw = math.atan2(x2 - x1, z2 - z1)
            thickness = float(wall.get("thickness") or 0.15)
            tall = float(wall.get("h") or 2.5)
            corners = self._box_corners(mx, mz, thickness, length, tall, yaw)
            outline = SELECT if wall.get("id") == self.selected_id else ""
            self._draw_box(corners, WALL_3D, outline, width, height)
        self._draw_preview_3d(width, height)
        for run in floor.get("runs") or []:
            style = RUN_KINDS.get(str(run.get("kind") or ""), {"color": "#B87333"})
            a = project((float(run["x1"]), 0.05, float(run["z1"])), self.camera, width, height)
            b = project((float(run["x2"]), 0.05, float(run["z2"])), self.camera, width, height)
            if a and b:
                color = SELECT if run.get("id") == self.selected_id else str(style.get("color") or "#B87333")
                self.canvas.create_line(a[0], a[1], b[0], b[1], fill=color, width=4)
        for obj in floor.get("objects") or []:
            item = get_item(str(obj.get("catalog_id") or ""))
            if item is None:
                continue
            yaw = float(obj.get("yaw") or 0.0)
            selected = obj.get("id") == self.selected_id
            self._draw_mesh(obj, item, yaw, SELECT if selected else "", width, height)
            top = project((float(obj["x"]), float(item["h"]), float(obj["z"])), self.camera, width, height)
            if top and selected:
                self.canvas.create_oval(top[0] - 22, top[1] - 22, top[0] + 22, top[1] + 22, outline=SELECT, width=2, dash=(3, 2))
            label_pt = project((float(obj["x"]), float(item["h"]) + 0.15, float(obj["z"])), self.camera, width, height)
            if label_pt:
                self.canvas.create_text(label_pt[0], label_pt[1] - 8, text=item["name"], fill=INK, font=self._small)
        for mark in floor.get("marks") or []:
            item = get_item(str(mark.get("catalog_id") or "mark")) or get_item("mark")
            if item is None:
                continue
            corners = self._box_corners(float(mark["x"]), float(mark["z"]), 0.18, 0.18, float(item["h"]), 0.0)
            outline = SELECT if mark.get("id") == self.selected_id else "#7B241C"
            self._draw_box(corners, str(item["color"]), outline, width, height)

        area = total_sq_ft(floor.get("rooms") or [])
        self.canvas.create_text(14, 16, text=floor.get("name") or "First floor", fill=ACCENT, font=self._body, anchor="w")
        self.canvas.create_text(14, height - 16, text=format_sq_ft(area), fill=MUTED, font=self._small, anchor="w")
        self._draw_walker_3d(width, height)
        self._draw_light_shadows(width, height)
        self._draw_empty_prompt(width, height)

    def _draw_build_marker_2d(self, width: int, height: int) -> None:
        spot = self.project.get("build_spot") or {}
        if "x" not in spot or "z" not in spot:
            return
        sx, sy = world_to_screen(float(spot["x"]), float(spot["z"]), self.plan, width, height)
        self.canvas.create_oval(sx - 8, sy - 8, sx + 8, sy + 8, outline=SELECT, width=3)
        self.canvas.create_line(sx - 12, sy, sx + 12, sy, fill=SELECT, width=2)
        self.canvas.create_line(sx, sy - 12, sx, sy + 12, fill=SELECT, width=2)
        self.canvas.create_text(sx + 14, sy - 12, text="Build here", fill=SELECT, font=self._small, anchor="w")

    def _draw_light_shadows(self, width: int, height: int) -> None:
        night = str(self.project.get("daylight") or "day") == "night"
        shift = -18 if night else 14
        for obj in self._floor().get("objects") or []:
            item = get_item(str(obj.get("catalog_id") or ""))
            if item is None or str(item.get("id") or "") not in {"lamp", "light", "ceiling_fan"}:
                continue
            if not bool((obj.get("state") or {}).get("on", True)):
                continue
            point = project((float(obj["x"]), 0.02, float(obj["z"])), self.camera, width, height)
            if point is None:
                continue
            color = "#FFF4C2" if night else "#000000"
            stipple = "" if night else "gray50"
            self.canvas.create_oval(point[0] - 22 + shift, point[1] - 8, point[0] + 22 + shift, point[1] + 8, fill=color, outline="", stipple=stipple)

    def _draw_walker_2d(self, width: int, height: int) -> None:
        if not self.camera.walking:
            return
        sx, sy = world_to_screen(self.camera.tx, self.camera.tz, self.plan, width, height)
        self.canvas.create_oval(sx - 8, sy - 8, sx + 8, sy + 8, fill=ACCENT, outline="#FFFFFF", width=2)
        facing = world_to_screen(
            self.camera.tx + math.sin(self.camera.yaw) * 0.55,
            self.camera.tz + math.cos(self.camera.yaw) * 0.55,
            self.plan,
            width,
            height,
        )
        self.canvas.create_line(sx, sy, facing[0], facing[1], fill=SELECT, width=3, arrow=tk.LAST)

    def _draw_person(self, x: float, z: float, yaw: float, width: int, height: int, *, through_eyes: bool = False) -> None:
        from silva.planner.meshes import walker_figure

        figure = walker_figure(
            self._stride,
            running=self._pace > 2.4,
            gender=self._walker_gender(),
            seated=bool(self._seated_on),
            carrying=bool(self._carrying_id),
        )
        cosine, sine = math.cos(yaw), math.sin(yaw)
        floor_y = float(self.camera.floor_y)
        quads: list[tuple[float, str, list[tuple[float, float, float]]]] = []
        for segment in figure["segments"]:
            ax, ay, az, bx, by, bz, r0, r1, color = segment
            if through_eyes and min(float(ay), float(by)) > 1.52:
                # The camera is the eyes, so the head stays out of view. The body below is still there.
                continue
            start = (
                x + ax * cosine - az * sine,
                floor_y + ay,
                z + ax * sine + az * cosine,
            )
            end = (
                x + bx * cosine - bz * sine,
                floor_y + by,
                z + bx * sine + bz * cosine,
            )
            quads.extend(self._limb_quads(start, end, float(r0), float(r1), str(color), width, height))
        quads.sort(key=lambda item: item[0], reverse=True)
        for _depth, color, corners in quads:
            flat = tuple(coord for corner in corners for coord in (corner[0], corner[1]))
            if len(flat) < 6:
                continue
            self.canvas.create_polygon(*flat, fill=color, outline="")

    def _draw_cables(self, width: int, height: int) -> None:
        """Show the cable in the hand and the line into whatever it is plugged into."""
        from silva.planner.meshes import CABLE_IDS, grip_point

        objects = list(self._floor().get("objects") or [])
        by_id = {str(obj.get("id") or ""): obj for obj in objects}
        floor_y = float(self.camera.floor_y)

        def line(a: tuple[float, float, float], b: tuple[float, float, float], color: str) -> None:
            start = project(a, self.camera, width, height)
            end = project(b, self.camera, width, height)
            if start is None or end is None:
                return
            self.canvas.create_line(start[0], start[1], end[0], end[1], fill=color, width=4, capstyle=tk.ROUND)

        if self._carrying_id:
            held = by_id.get(self._carrying_id)
            item = get_item(str((held or {}).get("catalog_id") or ""))
            if held is not None and item is not None and str(item.get("id") or "") in CABLE_IDS:
                hand = grip_point(self.camera.tx, self.camera.tz, self.camera.yaw, floor_y)
                cable = (
                    float(held.get("x") or hand[0]),
                    floor_y + float(held.get("lift") or 1.05),
                    float(held.get("z") or hand[2]),
                )
                line(hand, cable, "#E65100")
                for plug_id in (held.get("state") or {}).get("plugs") or []:
                    other = by_id.get(str(plug_id))
                    if other is None:
                        continue
                    other_item = get_item(str(other.get("catalog_id") or "")) or {}
                    port = (
                        float(other.get("x") or 0),
                        float(other.get("lift") or 0) + float(other_item.get("h") or 0.3) * 0.4,
                        float(other.get("z") or 0),
                    )
                    line(cable, port, "#F1C40F")

        for obj in objects:
            if str(obj.get("catalog_id") or "") not in CABLE_IDS or str(obj.get("id") or "") == self._carrying_id:
                continue
            item = get_item(str(obj.get("catalog_id") or "")) or {}
            start = (
                float(obj.get("x") or 0),
                float(obj.get("lift") or 0) + float(item.get("h") or 0.1) * 0.5,
                float(obj.get("z") or 0),
            )
            for plug_id in (obj.get("state") or {}).get("plugs") or []:
                other = by_id.get(str(plug_id))
                if other is None:
                    continue
                other_item = get_item(str(other.get("catalog_id") or "")) or {}
                port = (
                    float(other.get("x") or 0),
                    float(other.get("lift") or 0) + float(other_item.get("h") or 0.3) * 0.45,
                    float(other.get("z") or 0),
                )
                line(start, port, "#E65100")

    def _limb_quads(
        self,
        start: tuple[float, float, float],
        end: tuple[float, float, float],
        r0: float,
        r1: float,
        color: str,
        width: int,
        height: int,
    ) -> list[tuple[float, str, list[tuple[float, float, float]]]]:
        dx, dy, dz = end[0] - start[0], end[1] - start[1], end[2] - start[2]
        length = math.hypot(dx, dy, dz) or 0.001
        ux, uy, uz = dx / length, dy / length, dz / length
        px, py, pz = (1.0, 0.0, 0.0) if abs(uy) > 0.85 else (0.0, 1.0, 0.0)
        sx = uy * pz - uz * py
        sy = uz * px - ux * pz
        sz = ux * py - uy * px
        scale = math.hypot(sx, sy, sz) or 1.0
        sx, sy, sz = sx / scale, sy / scale, sz / scale
        tx, ty, tz = uy * sz - uz * sy, uz * sx - ux * sz, ux * sy - uy * sx
        rings: list[list[tuple[float, float, float]]] = []
        for origin, radius in ((start, r0), (end, r1)):
            ring: list[tuple[float, float, float]] = []
            for step in range(6):
                angle = step / 6.0 * math.tau
                side, rise = math.cos(angle), math.sin(angle)
                ring.append(
                    (
                        origin[0] + (sx * side + tx * rise) * radius,
                        origin[1] + (sy * side + ty * rise) * radius,
                        origin[2] + (sz * side + tz * rise) * radius,
                    )
                )
            rings.append(ring)
        drawn: list[tuple[float, str, list[tuple[float, float, float]]]] = []
        for step in range(6):
            nxt = (step + 1) % 6
            corners = [rings[0][step], rings[0][nxt], rings[1][nxt], rings[1][step]]
            projected = [project(corner, self.camera, width, height) for corner in corners]
            if any(point is None for point in projected):
                continue
            ready = [point for point in projected if point is not None]
            depth = sum(point[2] for point in ready) / len(ready)
            shade = 0.72 + 0.28 * ((step % 3) / 2.0)
            drawn.append((depth, self._tint(color, shade), ready))
        return drawn

    def _tint(self, color: str, factor: float) -> str:
        text = str(color or "#888888").lstrip("#")
        if len(text) != 6:
            return "#888888"
        try:
            red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
        except ValueError:
            return "#888888"
        return "#{:02X}{:02X}{:02X}".format(
            max(0, min(255, int(red * factor))),
            max(0, min(255, int(green * factor))),
            max(0, min(255, int(blue * factor))),
        )

    def _draw_walker_3d(self, width: int, height: int) -> None:
        if not self.camera.walking:
            return
        from silva.planner.meshes import mirror_pose

        cx = width / 2.0
        cy = height / 2.0
        self.canvas.create_line(cx - 8, cy, cx + 8, cy, fill="#FFFFFF", width=2)
        self.canvas.create_line(cx, cy - 8, cx, cy + 8, fill="#FFFFFF", width=2)
        ahead = 0.25
        foot = project(
            (
                self.camera.tx + math.sin(self.camera.yaw) * ahead,
                self.camera.floor_y + 0.02,
                self.camera.tz + math.cos(self.camera.yaw) * ahead,
            ),
            self.camera,
            width,
            height,
        )
        if foot is not None:
            night = str(self.project.get("daylight") or "day") == "night"
            shift = -16 if night else 12
            self.canvas.create_oval(
                foot[0] - 18 + shift,
                foot[1] - 7,
                foot[0] + 18 + shift,
                foot[1] + 7,
                fill="#000000",
                outline="",
                stipple="gray50",
            )
        self._draw_person(self.camera.tx, self.camera.tz, self.camera.yaw, width, height, through_eyes=True)
        self._draw_cables(width, height)
        for obj in self._floor().get("objects") or []:
            if str(obj.get("catalog_id") or "") != "mirror":
                continue
            reflected = mirror_pose(
                float(obj.get("x") or 0),
                float(obj.get("z") or 0),
                float(obj.get("yaw") or 0),
                self.camera.tx,
                self.camera.tz,
                self.camera.yaw,
            )
            if reflected is None:
                continue
            self._draw_person(reflected[0], reflected[1], reflected[2], width, height)

    def _draw_empty_prompt(self, width: int, height: int) -> None:
        floor = self._floor()
        if floor.get("walls") or floor.get("rooms") or self._line_preview or self._room_preview:
            return
        if self.tool not in {"line", "room", "wall"}:
            return
        message = (
            "Drag on the plan to draw a wall. Length shows in feet and inches."
            if self.tool != "room"
            else "Drag a rectangle to drop a whole room."
        )
        self.canvas.create_text(
            width / 2,
            height / 2,
            text=message,
            fill=MUTED,
            font=self._body,
            justify="center",
            width=max(240, width - 80),
        )

    def _draw_preview_3d(self, width: int, height: int) -> None:
        if self._line_preview:
            x1, z1, x2, z2 = self._line_preview
            a = project((x1, 0.04, z1), self.camera, width, height)
            b = project((x2, 0.04, z2), self.camera, width, height)
            if a and b:
                self.canvas.create_line(a[0], a[1], b[0], b[1], fill=SELECT, width=4)
                label = format_length(distance(x1, z1, x2, z2))
                self.canvas.create_text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 12, text=label, fill=INK, font=self._small)
        if self._room_preview:
            x1, z1, x2, z2 = self._room_preview
            corners = ((x1, z1), (x2, z1), (x2, z2), (x1, z2), (x1, z1))
            pts = [project((x, 0.04, z), self.camera, width, height) for x, z in corners]
            if all(pts):
                flat = []
                for point in pts:
                    flat.extend((point[0], point[1]))
                self.canvas.create_line(*flat, fill=SELECT, dash=(4, 3), width=2)

    def _draw_site_3d(self, width: int, height: int) -> None:
        site = self.project.get("site") or {}
        if not site.get("enabled"):
            return
        fills = {"grass": "#8FBC8F", "dirt": "#C4A574", "gravel": "#B0B0A8", "rock": "#8A8A86"}
        ox = float(site.get("ox") or -6)
        oz = float(site.get("oz") or -6)
        w = float(site.get("width") or 24)
        d = float(site.get("depth") or 30)
        slope = {"flat": 0.0, "gentle": 0.6, "steep": 1.4}.get(str(site.get("terrain") or "flat"), 0.0)
        cx, cz = ox + w / 2.0, oz + d / 2.0
        corners = self._box_corners(cx, cz, w, d, max(0.08, slope * 0.2), 0.0, y0=-0.04)
        self._draw_box(corners, fills.get(str(site.get("ground") or "grass"), "#8FBC8F"), "#5D6D40", width, height)

    def _draw_room_3d(self, room: dict[str, Any], width: int, height: int) -> None:
        pts = room_points(room)
        if len(pts) >= 3:
            xs = [p[0] for p in pts]
            zs = [p[1] for p in pts]
            x, z = min(xs), min(zs)
            w, d = max(xs) - x, max(zs) - z
        else:
            x, z = float(room.get("x") or 0.0), float(room.get("z") or 0.0)
            w, d = float(room.get("w") or 1.0), float(room.get("d") or 1.0)
        cx, cz = x + w / 2.0, z + d / 2.0
        floor = self._box_corners(cx, cz, w, d, 0.04, 0.0)
        self._draw_box(floor, str(room.get("floor_color") or WOOD), WOOD_LINE, width, height)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel_walk()
        job = self._redraw_job
        self._redraw_job = None
        if job:
            try:
                self.dialog.after_cancel(job)
            except tk.TclError:
                pass
        self._sync_views()
        try:
            save_project(self.project)
        except Exception:
            pass
        global _panel
        try:
            if self.dialog.winfo_exists():
                unregister(self.dialog)
                self.dialog.destroy()
        except tk.TclError:
            pass
        with _lock:
            if _panel is self:
                _panel = None


def close_planner_window() -> None:
    with _lock:
        panel = _panel
    if panel is None:
        return
    try:
        panel.close()
    except Exception:
        pass


def planner_is_open() -> bool:
    with _lock:
        panel = _panel
    if panel is None:
        return False
    try:
        return bool(panel.dialog.winfo_exists())
    except tk.TclError:
        return False


def apply_planner_speech(text: str) -> str:
    with _lock:
        panel = _panel
    if panel is None:
        return ""
    try:
        if not panel.dialog.winfo_exists():
            return ""
        return panel.apply_speech(text)
    except tk.TclError:
        return ""


def show_planner_window(
    user_id: str = "guest",
    view_mode: str | None = None,
    *,
    map_text: str | None = None,
    apply_text: str | None = None,
    open_map: bool = False,
    walk: bool = False,
) -> None:
    def _build(parent: tk.Misc) -> None:
        global _panel
        with _lock:
            if _panel is not None:
                try:
                    if _panel.dialog.winfo_exists():
                        _panel.user_id = user_id
                        _panel.dialog.deiconify()
                        _panel.dialog.lift()
                        _panel.dialog.focus_force()
                        if view_mode:
                            _panel.set_view_mode(view_mode)
                        if walk:
                            _panel.set_walking(True)
                        if apply_text:
                            _panel.apply_speech(apply_text)
                        if open_map:
                            _panel._open_map(map_text or "")
                        return
                except tk.TclError:
                    pass
        try:
            panel = PlannerWindow(parent, user_id=user_id, view_mode=view_mode, walk=walk)
        except Exception as exc:
            log_error("Planner window failed", exc=exc)
            return
        with _lock:
            _panel = panel
        if apply_text:
            panel.apply_speech(apply_text)
        if open_map:
            panel._open_map(map_text or "")

    parent = _parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return
        except Exception as exc:
            log_error("Planner schedule failed", exc=exc)

    def _run() -> None:
        root = tk.Tk()
        root.withdraw()
        register(root, persistent=True)
        _build(root)
        root.mainloop()

    threading.Thread(target=_run, name="silva-planner", daemon=True).start()
