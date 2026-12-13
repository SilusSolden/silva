"""Video editor: media bin, preview, filmstrip timeline, and GPU render."""

from __future__ import annotations

import copy
import json
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import colorchooser, filedialog, simpledialog, ttk

from silva.config import CONFIG_DIR
from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error
from silva.media.video_editor_model import (
    VIDEO_AUDIO_TRACK,
    VIDEO_TRACK,
    Clip,
    Project,
    add_audio,
    add_audio_track,
    add_video,
    cut_action,
    delete_between,
    duplicate_clips,
    find_clip,
    format_timecode,
    kind_for_path,
    normalize_media_path,
    marked_span,
    mix_signature,
    move_clip,
    new_project,
    place_words,
    project_from_dict,
    project_to_dict,
    remove_clip,
    set_marks,
    set_track_color,
    set_track_muted,
    split_at,
    timeline_duration,
    track_by_index,
    trim_edge,
    video_track_end,
)

BG = "#161616"
PANEL = "#1E1E1E"
RAISED = "#2A2A2A"
TEXT = "#F5F5F5"
MUTED = "#B0BEC5"
RED = "#FF1744"
LINE = "#111111"

def playhead_view_origin(playhead_x: float, view_width: float, content_width: float) -> float:
    """Keep the red line moving until halfway, then slide the clip the other way."""
    width = max(1.0, float(view_width))
    total = max(width, float(content_width))
    halfway = width * 0.5
    if playhead_x <= halfway:
        return 0.0
    return min(total - width, max(0.0, playhead_x - halfway))


def frame_index_for_time(seconds: float, fps: float) -> int:
    """Frame under the red line. The preview seeks to this and not the frame beside it."""
    rate = float(fps) if fps and fps > 1 else 30.0
    return max(0, int(round(max(0.0, float(seconds)) * rate)))


def filmstrip_index(source_in: float, timeline_start: float, playhead: float, timeline_end: float) -> int:
    """The filmstrip cell the red line is standing on."""
    column = int(max(timeline_start, min(playhead, max(timeline_start, timeline_end - 0.001))))
    return max(0, int(source_in + (column - timeline_start)))


def preview_matches_playhead(playhead: float, shown: float, fps: float) -> bool:
    rate = float(fps) if fps and fps > 1 else 30.0
    return abs(float(playhead) - float(shown)) <= (1.0 / rate) + 0.001


RULER_H = 28
VIDEO_H = 72
AUDIO_H = 48
HEADER_W = 132

_popup: "VideoEditor | None" = None
_lock = threading.Lock()


def _overlay_parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


class _FileDropTarget:
    """Explorer drop target. This does not replace Tk's window procedure."""

    _public_methods_ = ["DragEnter", "DragOver", "DragLeave", "Drop"]
    _com_interfaces_: list = []

    def __init__(self, callback) -> None:
        self._callback = callback

    def DragEnter(self, data_object, key_state, point, effect):
        del data_object, key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragOver(self, key_state, point, effect):
        del key_state, point, effect
        from win32com.shell import shellcon

        return shellcon.DROPEFFECT_COPY

    def DragLeave(self):
        return None

    def Drop(self, data_object, key_state, point, effect):
        from win32com.shell import shellcon

        del key_state
        try:
            paths = _paths_from_drop(data_object)
            if paths:
                self._callback(paths, _drop_point(point))
        except Exception as exc:
            log_error("Video editor drop failed", exc=exc)
            return shellcon.DROPEFFECT_NONE
        return effect


class _DropRegistration:
    def __init__(self) -> None:
        self.hwnds: set[int] = set()
        self.target: _FileDropTarget | None = None
        self.wrapped = None
        self.ready = False
        self.failed = False


def _drop_point(point) -> tuple[int, int] | None:
    if isinstance(point, (tuple, list)) and len(point) >= 2:
        return int(point[0]), int(point[1])
    x = getattr(point, "x", None)
    y = getattr(point, "y", None)
    if x is None or y is None:
        return None
    return int(x), int(y)


def _paths_from_drop(data_object) -> list[str]:
    import pythoncom
    import win32con
    from win32com.shell import shell

    medium = data_object.GetData((win32con.CF_HDROP, None, pythoncom.DVASPECT_CONTENT, -1, pythoncom.TYMED_HGLOBAL))
    handle = getattr(medium, "data_handle", None)
    count = int(shell.DragQueryFile(handle, -1))
    paths = []
    for index in range(count):
        found = shell.DragQueryFile(handle, index)
        if found:
            paths.append(str(found))
    return paths


def _prepare_drop_target(registration: _DropRegistration, callback) -> bool:
    if registration.ready or registration.failed or sys.platform != "win32":
        return registration.ready
    try:
        import pythoncom
        from win32com.server.util import wrap

        pythoncom.OleInitialize()
        _FileDropTarget._com_interfaces_ = [pythoncom.IID_IDropTarget]
        registration.target = _FileDropTarget(callback)
        registration.wrapped = wrap(registration.target)
        registration.ready = True
        return True
    except Exception as exc:
        registration.failed = True
        log_error("Video editor file drop could not attach", exc=exc)
        return False


def _register_widget_drop(registration: _DropRegistration, widget: tk.Misc) -> None:
    if not registration.ready:
        return
    try:
        hwnd = int(widget.winfo_id())
    except (tk.TclError, TypeError, ValueError):
        return
    if not hwnd or hwnd in registration.hwnds:
        return
    try:
        import pythoncom

        pythoncom.RegisterDragDrop(hwnd, registration.wrapped)
    except Exception as exc:
        log_error("Video editor file drop could not attach", exc=exc)
        return
    registration.hwnds.add(hwnd)

    def revoke(_event=None, handle: int = hwnd) -> None:
        if handle not in registration.hwnds:
            return
        registration.hwnds.discard(handle)
        try:
            import pythoncom

            pythoncom.RevokeDragDrop(handle)
        except Exception:
            pass

    try:
        widget.bind("<Destroy>", revoke, add="+")
    except tk.TclError:
        pass


def _revoke_drop_registration(registration: _DropRegistration) -> None:
    hwnds = list(registration.hwnds)
    registration.hwnds.clear()
    registration.ready = False
    try:
        import pythoncom
    except Exception:
        return
    for hwnd in hwnds:
        try:
            pythoncom.RevokeDragDrop(hwnd)
        except Exception:
            pass


class VideoEditor:
    def __init__(self, parent: tk.Misc) -> None:
        self.project: Project = new_project()
        self._closed = False
        self._playing = False
        self._direction = 1.0
        self._loop = False
        self._clock = 0.0
        self._pps = 64
        self._selected: str | None = None
        self._selected_track = VIDEO_AUDIO_TRACK
        self._copied: list[Clip] = []
        self._undo: list[Project] = []
        self._redo: list[Project] = []
        self._drag: dict | None = None
        self._bin_paths: list[str] = []
        self._thumbs: dict[str, list[str]] = {}
        self._photos: dict[tuple, object] = {}
        self._caps: dict = {}
        self._cap_pos: dict[str, float] = {}
        self._last_pil = None
        self._preview_photo = None
        self._rendering = False
        self._compiling = False
        self._compile_token = 0
        self._rate = 1.0
        self._cut_highlight = False
        self._preview_token = 0
        self._preview_after = None
        self._gpu_grab_running = False
        self._live_seek = False
        self._in_tick = False
        self._film_window: int | None = None
        self._last_output = ""
        self._status_text = ""
        self._audio_token = 0
        self._audio_lock = threading.Lock()
        self._mix_sig = ""
        self._mix_path = ""
        self._rows: list[tuple] = []
        self._drops = _DropRegistration()
        self._drop_queue: queue.Queue = queue.Queue()
        self._drop_warned = False

        self.dialog = tk.Toplevel(parent)
        register(self.dialog, persistent=True)
        watch_shutdown(self.dialog)
        self.dialog.title("Silva Video Editor")
        self.dialog.configure(bg=BG)
        self.dialog.geometry(geometry_on_monitor(1280, 820, anchor="center"))
        self.dialog.minsize(980, 640)
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)

        self._gpu_var = tk.StringVar(value="Checking the render device...")
        self._folder_var = tk.StringVar(value="Save folder not chosen")
        self._status_var = tk.StringVar(value="")
        self._tcg_var = tk.StringVar(value=format_timecode(0))
        self._word_var = tk.StringVar()
        self._bleep_var = tk.IntVar(value=1)
        self._build()
        self._bind_keys()
        self._set_status("Drag a video onto the window. It compiles first, then you can scrub, play, and cut.")
        self.dialog.after(200, self._arm_drops)
        self.dialog.bind("<Map>", lambda _event: self.dialog.after(50, self._arm_drops))
        self.dialog.after(80, self._poll_drops)
        threading.Thread(target=self._load_gpu, name="silva-video-gpu", daemon=True).start()

    def _build(self) -> None:
        top = tk.Frame(self.dialog, bg=BG)
        top.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(top, text="Video Editor", bg=BG, fg=TEXT, font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Label(top, textvariable=self._gpu_var, bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=12)
        self._bar_button(top, "YouTube", self._export_youtube).pack(side="right", padx=2)
        self._bar_button(top, "Render", self._render).pack(side="right", padx=2)
        self._bar_button(top, "Open project", self._open_project).pack(side="right", padx=2)
        self._bar_button(top, "Save project", self._save_project).pack(side="right", padx=2)
        self._bar_button(top, "Save folder", self._choose_folder).pack(side="right", padx=2)
        tk.Label(top, textvariable=self._folder_var, bg=BG, fg=MUTED, font=("Segoe UI", 8)).pack(side="right", padx=8)

        body = tk.Frame(self.dialog, bg=BG)
        body.pack(fill="both", expand=True, padx=8)

        left = tk.Frame(body, bg=PANEL, width=230)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="Project media", bg=PANEL, fg=TEXT, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8, pady=(8, 2))
        tk.Label(
            left,
            text="Drag a video here. It compiles, then you can play and cut it. Double-click a card to place it again.",
            bg=PANEL,
            fg=MUTED,
            wraplength=210,
            justify="left",
            font=("Segoe UI", 8),
        ).pack(anchor="w", padx=8)
        actions = tk.Frame(left, bg=PANEL)
        actions.pack(fill="x", padx=8, pady=6)
        self._bar_button(actions, "Import", self._import_dialog).pack(side="left")
        self._bar_button(actions, "Paste", self._paste).pack(side="left", padx=4)
        self.bin_canvas = tk.Canvas(left, bg=PANEL, highlightthickness=0, bd=0)
        self.bin_scroll = ttk.Scrollbar(left, command=self.bin_canvas.yview)
        self.bin_inner = tk.Frame(self.bin_canvas, bg=PANEL)
        self.bin_canvas.create_window((0, 0), window=self.bin_inner, anchor="nw")
        self.bin_inner.bind("<Configure>", lambda _e: self.bin_canvas.configure(scrollregion=self.bin_canvas.bbox("all")))
        self.bin_canvas.configure(yscrollcommand=self.bin_scroll.set)
        self.bin_scroll.pack(side="right", fill="y")
        self.bin_canvas.pack(side="left", fill="both", expand=True)
        self._empty_bin = tk.Label(
            self.bin_inner,
            text="Drop a video here",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 9),
        )
        self._empty_bin.pack(anchor="w", padx=8, pady=12)

        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        preview_wrap = tk.Frame(right, bg="#0E0E0E")
        preview_wrap.pack(fill="both", expand=True)
        self.preview = tk.Canvas(preview_wrap, bg="#0E0E0E", highlightthickness=0, height=360)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Button-1>", lambda _e: self._toggle_play())
        self._compile_overlay = tk.Frame(preview_wrap, bg="#101010")
        tk.Label(
            self._compile_overlay,
            text="Compiling",
            bg="#101010",
            fg=TEXT,
            font=("Segoe UI", 18, "bold"),
        ).pack(pady=(90, 6))
        self._compile_detail = tk.Label(
            self._compile_overlay,
            text="",
            bg="#101010",
            fg=MUTED,
            font=("Segoe UI", 10),
        )
        self._compile_detail.pack()
        self._compile_bar = ttk.Progressbar(self._compile_overlay, mode="determinate", maximum=100, length=340)
        self._compile_bar.pack(pady=14)
        self.progress = tk.Canvas(right, bg="#333333", height=8, highlightthickness=0)
        self.progress.pack(fill="x", pady=(4, 0))
        self.progress.bind("<Button-1>", self._seek_progress)
        self.progress.bind("<B1-Motion>", self._seek_progress)

        transport = tk.Frame(right, bg=BG)
        transport.pack(fill="x", pady=(6, 0))
        buttons = (
            ("Undo", self._undo_edit, "Undo the last edit"),
            ("Redo", self._redo_edit, "Redo the edit you just undid"),
            ("Cut", self._cut, "Put a red line at the start. The main line stays. Click the section between them, then click Cut"),
            ("Copy", self._copy, "Copy the selected clip"),
            ("Paste", self._paste, "Paste a copied clip, a file path, or a sound link at the red line"),
            ("Shot", self._snapshot, "Save the current preview frame as a picture"),
            ("Loop", self._toggle_loop, "Repeat playback from the start when the red line reaches the end"),
            ("Start", lambda: self._jump(0), "Move the red line to the start"),
            ("Back", lambda: self._step(-1), "Step back one frame"),
            ("Reverse", lambda: self._start_playback(-1), "Play the picture backward. Sound stays off in reverse"),
            ("Stop", self._stop, "Stop playback and leave the red line where it is"),
            ("Play", self._toggle_play, "Play from the red line with sound. Press again to pause"),
            ("Slow", self._play_slow, "Play from the red line in slow motion"),
            ("Forward", lambda: self._step(1), "Step forward one frame"),
            ("End", self._jump_end, "Move the red line to the end"),
        )
        for text, command, tip in buttons:
            self._transport_button(transport, text, command, tip)
        tk.Label(transport, textvariable=self._tcg_var, bg=BG, fg=TEXT, font=("Consolas", 12)).pack(side="right", padx=4)

        tools = tk.Frame(self.dialog, bg=BG)
        tools.pack(fill="x", padx=8, pady=(8, 2))
        self._bar_button(tools, "Cut", self._cut).pack(side="left")
        self._bar_button(tools, "Split", self._split).pack(side="left", padx=4)
        self._bar_button(tools, "+ Audio track", self._add_track).pack(side="left", padx=4)
        tk.Label(tools, text="Words to cover", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(12, 4))
        tk.Entry(tools, textvariable=self._word_var, width=28, bg=RAISED, fg=TEXT, insertbackground=TEXT, relief="flat").pack(side="left")
        tk.Checkbutton(
            tools,
            text="Bleep",
            variable=self._bleep_var,
            bg=BG,
            fg=TEXT,
            selectcolor=RAISED,
            activebackground=BG,
            activeforeground=TEXT,
        ).pack(side="left", padx=4)
        self._bar_button(tools, "Place words", self._place_words).pack(side="left", padx=4)
        self._bar_button(tools, "Sounds", self._open_sounds).pack(side="left", padx=4)
        tk.Label(
            tools,
            text="Drag a clip edge to shorten it. Right-click a track to change its color.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=8)

        stage = tk.Frame(self.dialog, bg=BG, height=280)
        stage.pack(fill="x", padx=8, pady=(0, 4))
        stage.pack_propagate(False)
        self.headers = tk.Canvas(stage, bg=PANEL, width=HEADER_W, highlightthickness=0)
        self.timeline = tk.Canvas(stage, bg="#121212", highlightthickness=0)
        self._y_scroll = ttk.Scrollbar(stage, orient="vertical", command=self._yview)
        x_scroll = ttk.Scrollbar(self.dialog, orient="horizontal", command=self.timeline.xview)
        self.timeline.configure(xscrollcommand=x_scroll.set, yscrollcommand=self._on_timeline_y)
        self.headers.pack(side="left", fill="y")
        self._y_scroll.pack(side="right", fill="y")
        self.timeline.pack(side="left", fill="both", expand=True)
        x_scroll.pack(fill="x", padx=(8 + HEADER_W, 8))

        self.timeline.bind("<Button-1>", self._press)
        self.timeline.bind("<B1-Motion>", self._drag_move)
        self.timeline.bind("<ButtonRelease-1>", self._release)
        self.timeline.bind("<Button-3>", self._right_click)
        self.timeline.bind("<MouseWheel>", self._wheel)
        self.headers.bind("<Button-1>", lambda e: self._header_click(e, False))
        self.headers.bind("<Button-3>", lambda e: self._header_click(e, True))
        self.dialog.bind("<Configure>", lambda _e: self._draw_progress())

        tk.Label(self.dialog, textvariable=self._status_var, bg="#101010", fg=MUTED, anchor="w", font=("Segoe UI", 9)).pack(fill="x", padx=8, pady=(0, 6))
        self._redraw_timeline()

    def _bar_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=RAISED,
            fg=TEXT,
            activebackground="#3949AB",
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=4,
            font=("Segoe UI", 9),
        )

    def _transport_button(self, parent: tk.Misc, text: str, command, tip: str) -> None:
        button = self._bar_button(parent, text, command)
        button.pack(side="left", padx=1)
        button.bind("<Enter>", lambda _e, message=tip: self._hint(message))
        button.bind("<Leave>", lambda _e: self._hint_clear())

    def _typing(self, event) -> bool:
        return isinstance(event.widget, (tk.Entry, tk.Text, ttk.Entry))

    def _bind_keys(self) -> None:
        self.dialog.bind("<space>", self._space_key)
        self.dialog.bind("<Control-z>", lambda e: None if self._typing(e) else self._undo_edit())
        self.dialog.bind("<Control-y>", lambda e: None if self._typing(e) else self._redo_edit())
        self.dialog.bind("<Control-c>", lambda e: None if self._typing(e) else self._copy())
        self.dialog.bind("<Control-v>", lambda e: None if self._typing(e) else self._paste())
        self.dialog.bind("<Delete>", lambda e: None if self._typing(e) else self._delete_key())
        self.dialog.bind("<Left>", lambda e: None if self._typing(e) else self._step(-1))
        self.dialog.bind("<Right>", lambda e: None if self._typing(e) else self._step(1))
        self.dialog.bind("<Home>", lambda e: None if self._typing(e) else self._jump(0))
        self.dialog.bind("<End>", lambda e: None if self._typing(e) else self._jump_end())
        self.dialog.bind("c", lambda e: None if self._typing(e) else self._cut())
        self.dialog.bind("C", lambda e: None if self._typing(e) else self._cut())

    def _space_key(self, event) -> str | None:
        if self._typing(event):
            return None
        self._toggle_play()
        return "break"

    def _ui(self, fn) -> None:
        if self._closed:
            return
        try:
            self.dialog.after(0, fn)
        except tk.TclError:
            pass

    def _set_status(self, text: str) -> None:
        self._status_text = text
        self._status_var.set(text)

    def _busy(self) -> bool:
        if not self._compiling:
            return False
        self._set_status("Compiling the video. Scrub, play, and cut open up when it finishes.")
        return True

    def _arm_drops(self) -> None:
        if self._closed:
            return
        if not _prepare_drop_target(self._drops, self._queue_drop):
            if not self._drop_warned:
                self._drop_warned = True
                self._set_status("Drag and drop did not start. Use Import to add the video.")
            return

        def walk(widget: tk.Misc) -> None:
            _register_widget_drop(self._drops, widget)
            try:
                children = widget.winfo_children()
            except tk.TclError:
                return
            for child in children:
                walk(child)

        try:
            self.dialog.update_idletasks()
        except tk.TclError:
            return
        walk(self.dialog)

    def _queue_drop(self, paths: list[str], point: tuple[int, int] | None) -> None:
        self._drop_queue.put((list(paths), point))

    def _poll_drops(self) -> None:
        if self._closed:
            return
        try:
            while True:
                paths, point = self._drop_queue.get_nowait()
                self._drop_at_pointer(paths, point)
        except queue.Empty:
            pass
        try:
            self.dialog.after(80, self._poll_drops)
        except tk.TclError:
            pass

    def _show_compile(self, name: str, fraction: float) -> None:
        percent = int(max(0.0, min(1.0, fraction)) * 100)
        self._compile_detail.configure(text=f"{name}  {percent}%")
        self._compile_bar["value"] = percent
        if not self._compile_overlay.winfo_ismapped():
            self._compile_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._set_status(f"Compiling {name}. {percent}%")

    def _hide_compile(self) -> None:
        try:
            self._compile_overlay.place_forget()
        except tk.TclError:
            pass

    def _hint(self, text: str) -> None:
        self._status_var.set(text)

    def _hint_clear(self) -> None:
        self._status_var.set(self._status_text)

    def _load_gpu(self) -> None:
        from silva.media.video_editor_gpu import gpu_summary

        text = gpu_summary()
        self._ui(lambda: self._gpu_var.set(text))

    def _push(self) -> None:
        self._undo.append(copy.deepcopy(self.project))
        if len(self._undo) > 40:
            self._undo.pop(0)
        self._redo.clear()
        self._mix_sig = ""

    def _restore(self, project: Project) -> None:
        self.project = project
        if self._selected and find_clip(self.project, self._selected) is None:
            self._selected = None
        self._redraw_timeline()
        self._show_frame()
        self._refresh_clock()

    def _undo_edit(self) -> None:
        if self._busy():
            return
        if not self._undo:
            self._set_status("Nothing to undo.")
            return
        self._pause()
        self._redo.append(copy.deepcopy(self.project))
        self._restore(self._undo.pop())
        self._mix_sig = ""

    def _redo_edit(self) -> None:
        if self._busy():
            return
        if not self._redo:
            self._set_status("Nothing to redo.")
            return
        self._pause()
        self._undo.append(copy.deepcopy(self.project))
        self._restore(self._redo.pop())
        self._mix_sig = ""

    def _choose_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.dialog, title="Choose where videos are saved")
        if not path:
            return
        self.project.output_dir = path
        shown = path if len(path) < 48 else "..." + path[-45:]
        self._folder_var.set(shown)
        self._set_status(f"Renders will start in {path}.")

    def _import_dialog(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self.dialog,
            title="Add video or audio",
            filetypes=[
                ("Video", "*.mp4;*.m4v;*.mov;*.mkv;*.avi;*.webm;*.wmv;*.mpeg;*.mpg;*.3gp;*.3g2;*.ts;*.mts;*.m2ts;*.flv;*.f4v;*.qt"),
                ("Audio", "*.mp3;*.wav;*.aac;*.m4a;*.flac;*.ogg;*.wma"),
                ("All files", "*.*"),
            ],
        )
        if paths:
            self._import_paths(list(paths), at_playhead=True)

    def _on_drop(self, paths: list[str], point: tuple[int, int] | None = None) -> None:
        self._queue_drop(paths, point)

    def _drop_at_pointer(self, paths: list[str], point: tuple[int, int] | None = None) -> None:
        if point is None:
            px, py = self.dialog.winfo_pointerx(), self.dialog.winfo_pointery()
        else:
            px, py = point
        if self._pointer_inside(self.timeline, px, py):
            x = self.timeline.canvasx(px - self.timeline.winfo_rootx())
            y = self.timeline.canvasy(py - self.timeline.winfo_rooty())
            track = self._track_at_y(y)
            self._import_paths(paths, at_time=max(0.0, self._x_to_time(x)), track=track)
            return
        self._import_paths(paths, at_playhead=True)

    def _pointer_inside(self, widget: tk.Misc, x: int, y: int) -> bool:
        try:
            left, top = widget.winfo_rootx(), widget.winfo_rooty()
        except tk.TclError:
            return False
        return left <= x <= left + widget.winfo_width() and top <= y <= top + widget.winfo_height()

    def _import_paths(self, paths: list[str], *, at_playhead: bool = False, at_time: float | None = None, track: int | None = None) -> None:
        if self._compiling:
            self._set_status("Still compiling. Drop the next video when this one is ready.")
            return
        clean = []
        missing = []
        for raw in paths:
            path = normalize_media_path(raw)
            if not path:
                continue
            if not Path(path).exists():
                missing.append(path)
                continue
            if kind_for_path(path):
                clean.append(path)
        if not clean:
            log_error(
                "Video editor ignored a drop: "
                + ", ".join(repr(item) for item in list(paths)[:4])
            )
            if missing:
                self._set_status("I can't find that file. If it is online-only, open it once so it downloads, then drop it again.")
            else:
                self._set_status("That file is not a video or sound I can open. MP4, MOV, MKV, and the other movie types work.")
            return
        videos = [path for path in clean if kind_for_path(path) == "video"]
        audios = [path for path in clean if kind_for_path(path) == "audio"]
        if not videos:
            self._add_audio_now(audios, at_playhead, at_time, track)
            return
        self._compiling = True
        self._compile_token += 1
        token = self._compile_token
        self._pause()
        self._show_compile(Path(videos[0]).name, 0)
        stamp = {"at": 0.0}

        def work() -> None:
            from silva.media.video_editor_gpu import compile_video, probe_media

            compiled = []
            total = max(1, len(videos))
            for index, path in enumerate(videos):
                name = Path(path).name

                def report(frac: float, item_name: str = name, item_index: int = index) -> None:
                    overall = (item_index + max(0.0, min(1.0, frac))) / total
                    now = time.monotonic()
                    if overall < 0.999 and now - stamp["at"] < 0.35:
                        return
                    stamp["at"] = now
                    self._ui(lambda value=overall, label=item_name: self._show_compile(label, value))

                try:
                    result = compile_video(path, on_progress=report)
                except Exception as exc:
                    log_error("Video editor compile failed", exc=exc)
                    result = {"info": {"duration": 0}, "frames": []}
                compiled.append((path, result.get("info") or {}, result.get("frames") or []))
            audio_info = []
            for path in audios:
                try:
                    audio_info.append((path, probe_media(path)))
                except Exception as exc:
                    log_error("Video editor audio read failed", exc=exc)
            self._ui(lambda: self._finish_compile(token, compiled, audio_info, at_playhead, at_time, track))

        threading.Thread(target=work, name="silva-video-compile", daemon=True).start()

    def _finish_compile(self, token: int, compiled, audio_info, at_playhead: bool, at_time: float | None, track: int | None) -> None:
        if self._closed or token != self._compile_token:
            return
        self._compiling = False
        self._hide_compile()
        self._pause()
        self._push()
        cursor = self.project.playhead if at_playhead else at_time
        if cursor is None:
            cursor = video_track_end(self.project)
        origin = cursor
        added = 0
        failed: list[str] = []
        for path, info, frames in compiled:
            length = float(info.get("duration") or 0)
            if length < 0.05:
                failed.append(Path(path).name)
                log_error(
                    "Video editor could not read "
                    f"{Path(path).name}: duration={length} video={bool(info.get('has_video'))} audio={bool(info.get('has_audio'))}"
                )
                continue
            self._remember_media(path)
            if not info.get("has_video") and info.get("has_audio"):
                dest = track if track not in (None, VIDEO_TRACK) else self._sound_track()
                add_audio(self.project, path, length, dest, cursor)
                cursor += length
                added += 1
                continue
            self._thumbs[path] = list(frames)
            self._apply_bin_thumb(path)
            add_video(
                self.project,
                path,
                length,
                timeline_start=cursor,
                has_audio=bool(info.get("has_audio", True)),
                fps=float(info.get("fps") or 30),
            )
            cursor += length
            added += 1
        for path, info in audio_info:
            length = float(info.get("duration") or 0)
            if length < 0.05:
                failed.append(Path(path).name)
                continue
            self._remember_media(path)
            dest = track if track not in (None, VIDEO_TRACK) else self._sound_track()
            add_audio(self.project, path, length, dest, cursor)
            cursor += length
            added += 1
        self._arm_drops()
        self._redraw_timeline()
        if added:
            self.project.playhead = max(0.0, origin)
        self._show_frame()
        self._refresh_clock()
        self._draw_playhead()
        if not added:
            if self._undo:
                self._undo.pop()
            name = failed[0] if failed else "that video"
            self._set_status(f"Could not read {name}. If it is an online-only file, open it once so it downloads, then drop it again.")
            return
        if failed:
            self._set_status(f"Compiled {added}. Could not read {', '.join(failed)}. Drag the red line or press Play.")
            return
        self._set_status("Compiled. Drag the red line, press Play, or hit Cut.")

    def _add_audio_now(self, paths: list[str], at_playhead: bool, at_time: float | None, track: int | None) -> None:
        self._set_status("Reading the sound...")

        def work() -> None:
            from silva.media.video_editor_gpu import probe_media

            probed = [(path, probe_media(path)) for path in paths]
            self._ui(lambda: self._commit_audio(probed, at_playhead, at_time, track))

        threading.Thread(target=work, name="silva-video-audio", daemon=True).start()

    def _commit_audio(self, probed, at_playhead: bool, at_time: float | None, track: int | None) -> None:
        if self._closed:
            return
        self._pause()
        self._push()
        cursor = self.project.playhead if at_playhead else at_time
        if cursor is None:
            cursor = self.project.playhead
        added = 0
        for path, info in probed:
            length = float(info.get("duration") or 0)
            if length < 0.05:
                self._set_status(f"Could not read {Path(path).name}.")
                continue
            self._remember_media(path)
            dest = track if track not in (None, VIDEO_TRACK) else self._sound_track()
            add_audio(self.project, path, length, dest, cursor)
            cursor += length
            added += 1
        self._arm_drops()
        self._redraw_timeline()
        if added:
            self._set_status("Sound is on the timeline. Drag its edge to shorten it.")

    def _remember_media(self, path: str) -> None:
        if path in self._bin_paths:
            return
        self._bin_paths.append(path)
        if self._empty_bin.winfo_exists():
            self._empty_bin.destroy()
        card = tk.Frame(self.bin_inner, bg=RAISED, cursor="hand2")
        card.pack(fill="x", padx=8, pady=4)
        thumb = tk.Label(card, bg="#0E0E0E", width=26, height=4)
        thumb.pack(fill="x")
        tk.Label(card, text=Path(path).name, bg=RAISED, fg=TEXT, anchor="w", font=("Segoe UI", 8)).pack(fill="x", padx=4, pady=2)
        for widget in (card, thumb):
            widget.bind("<Double-Button-1>", lambda _e, item=path: self._place_from_bin(item))
        card._thumb = thumb  # type: ignore[attr-defined]
        card._path = path  # type: ignore[attr-defined]

    def _place_from_bin(self, path: str) -> None:
        self._import_paths([path], at_playhead=True)

    def _start_filmstrip(self, path: str) -> None:
        if path in self._thumbs:
            return

        def work() -> None:
            from silva.media.video_editor_gpu import extract_thumbnails

            try:
                frames = extract_thumbnails(path)
            except Exception as exc:
                log_error("Video editor filmstrip failed", exc=exc)
                frames = []
            self._ui(lambda: self._store_thumbs(path, frames))

        threading.Thread(target=work, name="silva-video-thumbs", daemon=True).start()

    def _store_thumbs(self, path: str, frames: list[str]) -> None:
        if self._closed:
            return
        self._thumbs[path] = frames
        self._apply_bin_thumb(path)
        self._redraw_timeline()
        if not self._last_pil:
            self._show_frame()

    def _apply_bin_thumb(self, path: str) -> None:
        frames = self._thumbs.get(path) or []
        if not frames:
            return
        try:
            from PIL import Image, ImageTk
        except Exception:
            return
        try:
            image = Image.open(frames[0]).convert("RGB")
            image.thumbnail((200, 90))
            photo = ImageTk.PhotoImage(image, master=self.dialog)
        except Exception:
            return
        for child in self.bin_inner.winfo_children():
            if getattr(child, "_path", "") != path:
                continue
            label = getattr(child, "_thumb", None)
            if label is not None:
                label.configure(image=photo, width=200, height=90)
                label._photo = photo  # type: ignore[attr-defined]

    def _sound_track(self) -> int:
        if self._selected_track > VIDEO_AUDIO_TRACK:
            return self._selected_track
        for track in self.project.tracks:
            if track.index > VIDEO_AUDIO_TRACK:
                self._selected_track = track.index
                return track.index
        created = add_audio_track(self.project)
        self._selected_track = created.index
        return created.index

    def _add_track(self) -> None:
        self._push()
        track = add_audio_track(self.project)
        self._selected_track = track.index
        self._redraw_timeline()
        self._set_status(f"Added {track.name}. Right-click it to change the color. Drop a sound onto it.")

    def _row_layout(self) -> list[tuple]:
        rows = []
        top = RULER_H
        for track in self.project.tracks:
            height = VIDEO_H if track.kind == "video" else AUDIO_H
            rows.append((track, top, height))
            top += height
        self._rows = rows
        return rows

    def _content_height(self) -> int:
        rows = self._rows or self._row_layout()
        if not rows:
            return RULER_H + 8
        _track, top, height = rows[-1]
        return top + height + 12

    def _span(self) -> float:
        marks = max(self.project.cut_marks, default=0)
        return max(timeline_duration(self.project), self.project.playhead, marks) + 4

    def _time_to_x(self, seconds: float) -> float:
        return 12 + max(0.0, float(seconds)) * self._pps

    def _x_to_time(self, x: float) -> float:
        return max(0.0, (float(x) - 12) / self._pps)

    def _track_at_y(self, y: float) -> int | None:
        for track, top, height in self._row_layout():
            if top <= y <= top + height:
                return track.index
        return None

    def _redraw_timeline(self) -> None:
        if self._closed:
            return
        rows = self._row_layout()
        height = self._content_height()
        width = max(self.timeline.winfo_width(), int(self._time_to_x(self._span())))
        self.timeline.delete("all")
        self.headers.delete("all")
        self.headers.configure(scrollregion=(0, 0, HEADER_W, height))
        self.timeline.configure(scrollregion=(0, 0, width, height))
        self.headers.create_rectangle(0, 0, HEADER_W, RULER_H, fill=PANEL, outline="")
        self.timeline.create_rectangle(0, 0, width, RULER_H, fill="#1A1A1A", outline="")
        last = int(self._span()) + 1
        tick = 1 if last <= 1800 else 5 if last <= 10800 else 30
        label_step = tick if tick > 1 else (1 if self._pps >= 48 else 5)
        for second in range(0, last, tick):
            x = self._time_to_x(second)
            self.timeline.create_line(x, RULER_H - 8, x, RULER_H, fill="#555555")
            if second % label_step == 0:
                minutes, secs = divmod(second, 60)
                hours, minutes = divmod(minutes, 60)
                label = f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
                self.timeline.create_text(x + 3, 2, anchor="nw", text=label, fill="#90A4AE", font=("Segoe UI", 8))
        for track, top, row_h in rows:
            selected = track.index == self._selected_track
            swatch = track.color if track.kind == "audio" else "#263238"
            self.headers.create_rectangle(6, top + 6, HEADER_W - 8, top + row_h - 6, fill=swatch, outline="#FFFFFF" if selected else LINE, width=2 if selected else 1)
            name = track.name + ("  muted" if track.muted else "")
            self.headers.create_text(12, top + row_h / 2, text=name, anchor="w", fill="white", font=("Segoe UI", 9))
            self.timeline.create_rectangle(0, top, width, top + row_h, fill="#181818", outline="")
        span = marked_span(self.project)
        if span:
            self.timeline.create_rectangle(
                self._time_to_x(span[0]),
                0,
                self._time_to_x(span[1]),
                height,
                fill="#FF8A80" if self._cut_highlight else RED,
                stipple="" if self._cut_highlight else "gray25",
                outline="#FF8A80" if self._cut_highlight else "",
                width=2 if self._cut_highlight else 0,
                tags="band",
            )
        for clip in self.project.clips:
            self._draw_clip(clip, rows)
        self._draw_visible_film()
        for mark in self.project.cut_marks:
            x = self._time_to_x(mark)
            self.timeline.create_line(x, 0, x, height, fill=RED, width=2, tags="mark")
        self._draw_playhead()
        self._draw_progress()
        self._refresh_clock()

    def _draw_clip(self, clip: Clip, rows: list[tuple]) -> None:
        row = next((item for item in rows if item[0].index == clip.track), None)
        if row is None:
            return
        _track, top, row_h = row
        x0 = self._time_to_x(clip.timeline_start)
        x1 = max(x0 + 4, self._time_to_x(clip.timeline_end))
        if clip.kind == "video":
            self.timeline.create_rectangle(x0, top + 4, x1, top + row_h - 4, outline="#0A0A0A", fill="#101010")
            if clip.id == self._selected:
                self.timeline.create_rectangle(x0, top + 3, x1, top + row_h - 3, outline="white", width=2)
            self.timeline.create_text(x0 + 4, top + 8, anchor="nw", text=clip.label, fill="white", font=("Segoe UI", 8))
            return
        outline = "white" if clip.id == self._selected else "#0A0A0A"
        self.timeline.create_rectangle(x0, top + 8, x1, top + row_h - 8, fill=clip.color, outline=outline, width=2 if clip.id == self._selected else 1)
        label = f"Cover: {clip.label}" if clip.censor else clip.label
        self.timeline.create_text(x0 + 6, top + row_h / 2, anchor="w", text=label, fill="white", font=("Segoe UI", 8))

    def _view_bounds(self) -> tuple[float, float, float]:
        widget = max(1, self.timeline.winfo_width())
        try:
            box = tuple(float(part) for part in self.timeline.cget("scrollregion").split())
            content = box[2] - box[0] if len(box) == 4 else 0.0
        except (tk.TclError, ValueError):
            content = 0.0
        total = max(float(widget), content, self._time_to_x(self._span()))
        try:
            first = float(self.timeline.xview()[0])
        except tk.TclError:
            first = 0.0
        origin = 0.0 if total <= widget else first * total
        start = max(0.0, self._x_to_time(origin) - 1.0)
        end = self._x_to_time(origin + widget) + 1.0
        return total, start, end

    def _draw_visible_film(self) -> None:
        """Draw only the filmstrip cells on screen. The rest of a long clip stays off the canvas."""
        if self._closed:
            return
        try:
            self.timeline.delete("film")
        except tk.TclError:
            return
        _total, start, end = self._view_bounds()
        self._film_window = int(start)
        rows = self._rows or self._row_layout()
        for clip in self.project.clips:
            if clip.kind != "video":
                continue
            row = next((item for item in rows if item[0].index == clip.track), None)
            if row is None:
                continue
            _track, top, row_h = row
            x1 = self._time_to_x(clip.timeline_end)
            second = max(int(clip.timeline_start), int(start))
            limit = min(float(clip.timeline_end), end)
            drawn = 0
            while second < limit and drawn < 80:
                photo = self._thumb(clip.path, filmstrip_index(clip.source_in, clip.timeline_start, second, clip.timeline_end))
                left = self._time_to_x(second)
                right = min(self._time_to_x(second + 1), x1)
                if photo is not None and right - left > 4:
                    self.timeline.create_image(left, top + 6, image=photo, anchor="nw", tags="film")
                self.timeline.create_rectangle(left, top + 4, right, top + row_h - 4, outline="#0A0A0A", tags="film")
                second += 1
                drawn += 1
        try:
            self.timeline.tag_raise("playhead")
        except tk.TclError:
            pass

    def _thumb(self, path: str, second: int):
        frames = self._thumbs.get(path) or []
        if not frames:
            return None
        index = min(len(frames) - 1, max(0, int(second)))
        key = (path, index, self._pps)
        cached = self._photos.get(key)
        if cached is not None:
            return cached
        try:
            from PIL import Image, ImageTk
        except Exception:
            return None
        try:
            image = Image.open(frames[index]).convert("RGB")
            image = image.resize((max(8, self._pps - 1), VIDEO_H - 12))
            photo = ImageTk.PhotoImage(image, master=self.dialog)
        except Exception:
            return None
        if len(self._photos) > 180:
            for old in list(self._photos)[:40]:
                self._photos.pop(old, None)
        self._photos[key] = photo
        return photo

    def _draw_playhead(self) -> None:
        self.timeline.delete("playhead")
        height = self._content_height()
        x = self._time_to_x(self.project.playhead)
        self.timeline.create_line(x, 0, x, height, fill=RED, width=2, tags="playhead")
        self.timeline.create_polygon(x - 7, 0, x + 7, 0, x, 12, fill=RED, outline=RED, tags="playhead")
        self.timeline.tag_raise("playhead")

    def _draw_progress(self) -> None:
        if self._closed:
            return
        self.progress.delete("all")
        width = max(1, self.progress.winfo_width())
        duration = timeline_duration(self.project)
        frac = 0 if duration <= 0 else min(1.0, self.project.playhead / duration)
        self.progress.create_rectangle(0, 0, width * frac, 8, fill="white", outline="")

    def _refresh_clock(self) -> None:
        self._tcg_var.set(format_timecode(self.project.playhead, self.project.fps))

    def _yview(self, *args) -> None:
        self.timeline.yview(*args)
        self.headers.yview(*args)

    def _on_timeline_y(self, first, last) -> None:
        self._y_scroll.set(first, last)
        self.headers.yview_moveto(first)

    def _wheel(self, event) -> None:
        if event.state & 0x4:
            self._pps = min(160, max(32, self._pps + (8 if event.delta > 0 else -8)))
            self._redraw_timeline()
            return
        self.timeline.xview_scroll(-1 if event.delta > 0 else 1, "units")

    def _event_point(self, event) -> tuple[float, float]:
        return self.timeline.canvasx(event.x), self.timeline.canvasy(event.y)

    def _near(self, x: float, seconds: float) -> bool:
        return abs(x - self._time_to_x(seconds)) <= 7

    def _hit_clip(self, x: float, y: float) -> tuple[Clip | None, str | None]:
        rows = self._rows or self._row_layout()
        for clip in reversed(self.project.clips):
            row = next((item for item in rows if item[0].index == clip.track), None)
            if row is None:
                continue
            _track, top, row_h = row
            x0 = self._time_to_x(clip.timeline_start)
            x1 = self._time_to_x(clip.timeline_end)
            if not (top <= y <= top + row_h and x0 <= x <= x1):
                continue
            if x - x0 <= 8:
                return clip, "start"
            if x1 - x <= 8:
                return clip, "end"
            return clip, None
        return None, None

    def _press(self, event) -> None:
        if self._busy():
            return
        self._pause()
        x, y = self._event_point(event)
        when = self._x_to_time(x)
        if y <= RULER_H or self._near(x, self.project.playhead):
            self._cut_highlight = False
            self.project.playhead = when
            self._drag = {"kind": "playhead", "x": event.x, "time": when}
            self._follow_playhead()
            self._paint_live(force_seek=True)
            self._draw_playhead()
            self._refresh_clock()
            return
        for index, mark in enumerate(self.project.cut_marks):
            if self._near(x, mark):
                self._drag = {"kind": "mark", "index": index, "undo": False}
                return
        span = marked_span(self.project)
        if span and span[0] < when < span[1]:
            self._cut_highlight = True
            self._redraw_timeline()
            self._set_status("That section is highlighted. Click Cut to remove it.")
            return
        clip, edge = self._hit_clip(x, y)
        if clip is not None and edge:
            self._selected = clip.id
            self._selected_track = clip.track
            self._drag = {"kind": "trim", "id": clip.id, "edge": edge, "undo": False}
            self._redraw_timeline()
            return
        if clip is not None:
            self._selected = clip.id
            self._selected_track = clip.track
            self._drag = {"kind": "move", "id": clip.id, "grab": when - clip.timeline_start, "undo": False}
            self._redraw_timeline()
            return
        if event.state & 0x1:
            self._drag = {"kind": "range", "anchor": when, "undo": False}
            set_marks(self.project, when, when)
            self._redraw_timeline()
            return
        track = self._track_at_y(y)
        if track is not None:
            self._selected_track = track
        self.project.playhead = when
        self._drag = {"kind": "range", "anchor": when}
        self._show_frame()
        self._redraw_timeline()

    def _ensure_drag_undo(self) -> None:
        if self._drag is not None and not self._drag.get("undo"):
            self._push()
            self._drag["undo"] = True

    def _drag_move(self, event) -> None:
        if not self._drag:
            return
        x, _y = self._event_point(event)
        when = self._x_to_time(x)
        kind = self._drag["kind"]
        if kind == "playhead":
            self._cut_highlight = False
            dx = event.x - float(self._drag.get("x", event.x))
            when = max(0.0, float(self._drag.get("time", 0.0)) + dx / self._pps)
            self.project.playhead = when
            self._sync_cut_to_playhead()
            self._follow_playhead()
            self._paint_live(force_seek=True)
            self._draw_playhead()
            self._refresh_clock()
            self._draw_progress()
            return
        if kind == "mark":
            self._ensure_drag_undo()
            marks = list(self.project.cut_marks)
            marks[self._drag["index"]] = round(when, 3)
            self.project.cut_marks = marks
            self._redraw_timeline()
            return
        if kind == "range":
            self.project.playhead = when
            if abs(when - self._drag["anchor"]) >= 0.08:
                set_marks(self.project, self._drag["anchor"], when)
            self._redraw_timeline()
            self._show_frame()
            return
        if kind == "move":
            self._ensure_drag_undo()
            move_clip(self.project, self._drag["id"], when - self._drag["grab"])
            self._redraw_timeline()
            return
        if kind == "trim":
            self._ensure_drag_undo()
            trim_edge(self.project, self._drag["id"], self._drag["edge"], when)
            self._redraw_timeline()

    def _release(self, _event) -> None:
        was_playhead = bool(self._drag and self._drag.get("kind") == "playhead")
        self._drag = None
        if was_playhead:
            self._follow_playhead()
            self._show_frame()

    def _right_click(self, event) -> None:
        if self._busy():
            return
        x, y = self._event_point(event)
        when = self._x_to_time(x)
        span = marked_span(self.project)
        if span and span[0] < when < span[1]:
            self._ask_yes("Delete this section?", self._delete_section)
            return
        clip, _edge = self._hit_clip(x, y)
        if clip is not None:
            self._selected = clip.id
            self._redraw_timeline()
            self._ask_yes("Delete this clip?", lambda: self._delete_selected(clip.id))

    def _ask_yes(self, message: str, on_yes) -> None:
        top = tk.Toplevel(self.dialog)
        top.title("Delete")
        top.configure(bg=PANEL)
        top.resizable(False, False)
        top.transient(self.dialog)
        tk.Label(top, text=message, bg=PANEL, fg=TEXT, font=("Segoe UI", 12)).pack(padx=18, pady=(16, 8))
        tk.Label(top, text="Yes will delete it.", bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(padx=18)
        row = tk.Frame(top, bg=PANEL)
        row.pack(pady=14)

        def yes() -> None:
            top.destroy()
            on_yes()

        tk.Button(row, text="Yes", command=yes, width=8, bg=RED, fg="white", relief="flat").pack(side="left", padx=6)
        tk.Button(row, text="No", command=top.destroy, width=8, bg=RAISED, fg=TEXT, relief="flat").pack(side="left", padx=6)
        top.grab_set()
        top.bind("<Return>", lambda _e: yes())
        top.bind("<Escape>", lambda _e: top.destroy())

    def _delete_section(self) -> None:
        self._pause()
        self._push()
        if delete_between(self.project):
            self._set_status("Removed the section between the red lines.")
        else:
            self._undo.pop()
            self._set_status("Move the two red lines apart first.")
        self._redraw_timeline()
        self._show_frame()

    def _delete_selected(self, clip_id: str) -> None:
        self._pause()
        self._push()
        remove_clip(self.project, clip_id)
        if self._selected == clip_id:
            self._selected = None
        self._redraw_timeline()
        self._show_frame()
        self._set_status("Deleted that clip.")

    def _delete_key(self) -> None:
        if self._busy():
            return
        if marked_span(self.project):
            self._ask_yes("Delete this section?", self._delete_section)
            return
        if self._selected:
            self._ask_yes("Delete this clip?", lambda: self._delete_selected(self._selected or ""))

    def _header_click(self, event, right: bool) -> None:
        y = self.headers.canvasy(event.y)
        for track, top, height in self._row_layout():
            if not (top <= y <= top + height):
                continue
            self._selected_track = track.index
            self._redraw_timeline()
            if right and track.kind == "audio":
                self._track_menu(track.index, event)
            return

    def _track_menu(self, index: int, event) -> None:
        track = track_by_index(self.project, index)
        if track is None:
            return
        menu = tk.Menu(self.dialog, tearoff=0, bg=RAISED, fg=TEXT)
        menu.add_command(label="Change color", command=lambda: self._change_color(index))
        menu.add_command(label="Unmute" if track.muted else "Mute", command=lambda: self._mute_track(index))
        menu.tk_popup(event.x_root, event.y_root)

    def _change_color(self, index: int) -> None:
        track = track_by_index(self.project, index)
        if track is None:
            return
        _rgb, color = colorchooser.askcolor(color=track.color, parent=self.dialog, title=f"Color for {track.name}")
        if not color:
            return
        self._push()
        set_track_color(self.project, index, color)
        self._redraw_timeline()
        self._set_status(f"{track.name} is now {color}.")

    def _mute_track(self, index: int) -> None:
        track = track_by_index(self.project, index)
        if track is None:
            return
        self._push()
        set_track_muted(self.project, index, not track.muted)
        self._redraw_timeline()

    def _sync_cut_to_playhead(self) -> None:
        if len(self.project.cut_marks) != 1:
            return
        span = marked_span(self.project)
        self.timeline.delete("band")
        if not span:
            return
        height = self._content_height()
        self.timeline.create_rectangle(
            self._time_to_x(span[0]),
            0,
            self._time_to_x(span[1]),
            height,
            fill="#FF8A80" if self._cut_highlight else RED,
            stipple="" if self._cut_highlight else "gray25",
            outline="",
            tags="band",
        )
        self.timeline.tag_raise("playhead")

    def _cut(self) -> None:
        if self._busy():
            return
        self._pause()
        span = marked_span(self.project)
        self._push()
        result = cut_action(self.project, highlighted=self._cut_highlight)
        if result in {"same", "narrow", "highlight"}:
            self._undo.pop()
        if result == "deleted" and span:
            self.project.playhead = span[0]
            self._cut_highlight = False
        messages = {
            "armed": "A red line is at the start of the video. The main line stays here. Click the section between them, then click Cut.",
            "highlight": "Click the section between the two red lines to highlight it, then click Cut.",
            "same": "Move the main red line away from the start, then click Cut.",
            "deleted": "Removed the highlighted section.",
            "narrow": "Those two lines are too close to cut.",
        }
        self._set_status(messages.get(result, "Cut updated."))
        self._redraw_timeline()
        self._show_frame()

    def _split(self) -> None:
        if self._busy():
            return
        self._pause()
        self._push()
        count = split_at(self.project, self.project.playhead)
        if count <= 0:
            self._undo.pop()
            self._set_status("Move the red line over a clip to split it.")
        else:
            self._set_status("Split at the red line. Both sides are still in the timeline.")
        self._redraw_timeline()

    def _place_words(self) -> None:
        if self._busy():
            return
        raw = self._word_var.get().replace(";", ",")
        words = [part.strip() for part in raw.split(",") if part.strip()]
        if not words:
            self._set_status("Type the words you do not want heard, then place them at the red line.")
            return
        self._pause()
        self._push()
        place_words(self.project, words, self.project.playhead, bleep=bool(self._bleep_var.get()))
        self._word_var.set("")
        self._redraw_timeline()
        note = "A bleep covers them." if self._bleep_var.get() else "The video sound is muted there. Add your own sound on another track."
        self._set_status(f"Cover placed at the red line. Drag its edge to change how long it lasts. {note}")

    def _open_sounds(self) -> None:
        from silva.media.video_editor_sounds import list_deck_sounds, list_library_sounds

        top = tk.Toplevel(self.dialog)
        top.title("Sound clips")
        top.configure(bg=PANEL)
        top.geometry("420x460")
        top.transient(self.dialog)
        tk.Label(
            top,
            text="Pick a bleep, a sound saved for the editor, or a Stream Deck sound. You can shorten it on the timeline.",
            bg=PANEL,
            fg=TEXT,
            wraplength=390,
            justify="left",
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=10, pady=8)
        box = tk.Listbox(top, bg="#111111", fg=TEXT, selectbackground="#3949AB", relief="flat", font=("Segoe UI", 9))
        box.pack(fill="both", expand=True, padx=10, pady=4)
        items: list[tuple[str, str]] = [("Bleep", "")]
        for path in list_library_sounds():
            items.append((path.name, str(path)))
        for path in list_deck_sounds():
            items.append((f"Deck: {path.name}", str(path)))
        for label, _path in items:
            box.insert("end", label)
        if items:
            box.selection_set(0)

        def use() -> None:
            choice = box.curselection()
            if not choice:
                return
            label, path = items[choice[0]]
            top.destroy()
            if not path:
                self._pause()
                self._push()
                from silva.media.video_editor_model import place_bleep

                place_bleep(self.project, self.project.playhead, 1.0)
                self._redraw_timeline()
                self._set_status("Bleep placed on the video audio track. Drag its edges to shorten or stretch it.")
                return
            self._import_paths([path], at_playhead=True, track=self._sound_track())

        def browse() -> None:
            picked = filedialog.askopenfilename(
                parent=top,
                title="Add a sound",
                filetypes=[("Audio", "*.mp3 *.wav *.aac *.m4a *.flac *.ogg *.wma"), ("All files", "*.*")],
            )
            if not picked:
                return
            from silva.media.video_editor_sounds import sounds_directory
            import shutil

            dest = sounds_directory() / Path(picked).name
            if Path(picked).resolve() != dest.resolve():
                shutil.copy2(picked, dest)
            items.append((dest.name, str(dest)))
            box.insert("end", dest.name)
            box.selection_clear(0, "end")
            box.selection_set("end")

        def paste_link() -> None:
            try:
                text = self.dialog.clipboard_get().strip()
            except tk.TclError:
                text = ""
            self._take_sound_text(text, top, items, box)

        def download() -> None:
            url = simpledialog.askstring("Download sound", "Paste the sound link:", parent=top)
            if url:
                self._take_sound_text(url, top, items, box)

        buttons = tk.Frame(top, bg=PANEL)
        buttons.pack(fill="x", padx=10, pady=8)
        self._bar_button(buttons, "Use", use).pack(side="left")
        self._bar_button(buttons, "Import file", browse).pack(side="left", padx=4)
        self._bar_button(buttons, "Paste", paste_link).pack(side="left", padx=4)
        self._bar_button(buttons, "Download", download).pack(side="left", padx=4)
        box.bind("<Double-Button-1>", lambda _e: use())

    def _take_sound_text(self, text: str, top: tk.Toplevel, items: list, box: tk.Listbox) -> None:
        value = str(text or "").strip().strip('"')
        if not value:
            self._set_status("Copy a file path or a sound link first.")
            return
        if value.lower().startswith(("http://", "https://")):
            self._set_status("Downloading that sound...")

            def work() -> None:
                from silva.media.video_editor_sounds import download_sound

                try:
                    path = download_sound(value)
                except Exception as exc:
                    message = str(exc)
                    self._ui(lambda text=message: self._set_status(f"Could not download that sound. {text}"))
                    return
                saved = path
                self._ui(lambda item=saved: self._add_sound_row(item, items, box))

            threading.Thread(target=work, daemon=True).start()
            return
        path = Path(value)
        if path.exists() and kind_for_path(str(path)) == "audio":
            self._add_sound_row(path, items, box)
            return
        self._set_status("That paste is not a sound file or a link.")

    def _add_sound_row(self, path: Path, items: list, box: tk.Listbox) -> None:
        items.append((path.name, str(path)))
        box.insert("end", path.name)
        box.selection_clear(0, "end")
        box.selection_set("end")
        self._set_status(f"Added {path.name} to the sound list. Double-click it to place it.")

    def _copy(self) -> None:
        clip = find_clip(self.project, self._selected or "")
        if clip is None:
            self._set_status("Select a clip, then copy it.")
            return
        if clip.group and clip.sync:
            members = [item for item in self.project.clips if item.group == clip.group and item.sync]
        else:
            members = [clip]
        self._copied = copy.deepcopy(members)
        self._set_status("Copied. Paste puts it at the red line.")

    def _paste(self) -> None:
        if self._busy():
            return
        try:
            text = self.dialog.clipboard_get().strip()
        except tk.TclError:
            text = ""
        paths = self._paths_in_text(text)
        if paths:
            self._import_paths(paths, at_playhead=True)
            return
        if text.lower().startswith(("http://", "https://")):
            self._set_status("Downloading that sound...")

            def work() -> None:
                from silva.media.video_editor_sounds import download_sound

                try:
                    path = str(download_sound(text))
                except Exception as exc:
                    message = str(exc)
                    self._ui(lambda text=message: self._set_status(f"Could not download that sound. {text}"))
                    return
                saved = path
                self._ui(lambda item=saved: self._import_paths([item], at_playhead=True, track=self._sound_track()))

            threading.Thread(target=work, daemon=True).start()
            return
        if not self._copied:
            self._set_status("Copy a clip first, or paste a file path.")
            return
        self._pause()
        self._push()
        copies = duplicate_clips(self._copied, self.project.playhead)
        self.project.clips.extend(copies)
        self._selected = copies[0].id if copies else None
        self._redraw_timeline()
        self._set_status("Pasted at the red line.")

    def _paths_in_text(self, text: str) -> list[str]:
        found = []
        for line in str(text or "").splitlines():
            candidate = line.strip().strip('"')
            if candidate and Path(candidate).exists() and kind_for_path(candidate):
                found.append(str(Path(candidate)))
        return found

    def _snapshot(self) -> None:
        if self._last_pil is None:
            self._show_frame()
        if self._last_pil is None:
            self._set_status("Scrub to a frame before saving a snapshot.")
            return
        initial = self.project.output_dir or str(Path.home() / "Videos")
        path = filedialog.asksaveasfilename(
            parent=self.dialog,
            title="Save snapshot",
            initialdir=initial,
            defaultextension=".png",
            filetypes=[("PNG", "*.png")],
        )
        if not path:
            return
        self._last_pil.save(path)
        self._set_status(f"Saved the frame to {path}.")

    def _toggle_loop(self) -> None:
        self._loop = not self._loop
        self._set_status("Loop is on." if self._loop else "Loop is off.")

    def _clip_at_playhead(self) -> Clip | None:
        moment = self.project.playhead
        matches = [
            clip
            for clip in self.project.clips
            if clip.kind == "video" and clip.timeline_start <= moment < clip.timeline_end - 1e-4
        ]
        if matches:
            return matches[-1]
        matches = [
            clip
            for clip in self.project.clips
            if clip.kind == "video" and abs(clip.timeline_end - moment) < 0.05
        ]
        return matches[-1] if matches else None

    def _capture(self, path: str):
        current = self._caps.get(path)
        if current is not None and current.isOpened():
            return current
        try:
            from silva.media.video_editor_gpu import open_video_capture

            capture = open_video_capture(path)
        except Exception:
            return None
        if capture is None:
            return None
        self._caps[path] = capture
        return capture

    def _show_frame(self) -> None:
        if self._closed:
            return
        clip = self._clip_at_playhead()
        if clip is None or not clip.path:
            self.preview.delete("frame")
            self.preview.create_text(
                max(20, self.preview.winfo_width() // 2),
                max(20, self.preview.winfo_height() // 2),
                text="Preview",
                fill="#546E7A",
                font=("Segoe UI", 16),
                tags="frame",
            )
            return
        self._preview_token += 1
        self._paint_matched(clip)
        return

    def _paint_image(self, image) -> None:
        from PIL import ImageTk

        self._last_pil = image.copy()
        width = max(2, self.preview.winfo_width())
        height = max(2, self.preview.winfo_height())
        fitted = image.copy()
        fitted.thumbnail((width, height))
        self._preview_photo = ImageTk.PhotoImage(fitted, master=self.dialog)
        self.preview.delete("frame")
        self.preview.create_image(width // 2, height // 2, image=self._preview_photo, tags="frame")

    def _paint_matched(self, clip: Clip) -> None:
        """Top preview uses the same filmstrip cell the red line is on."""
        frames = self._thumbs.get(clip.path) or []
        if not frames:
            return
        index = min(len(frames) - 1, filmstrip_index(clip.source_in, clip.timeline_start, self.project.playhead, clip.timeline_end))
        if getattr(self, "_matched_key", None) == (clip.path, index) and self._preview_photo is not None:
            self._shown_playhead = self.project.playhead
            return
        try:
            from PIL import Image

            image = Image.open(frames[index]).convert("RGB")
        except Exception:
            return
        self._matched_key = (clip.path, index)
        self._shown_playhead = self.project.playhead
        self._paint_image(image)

    def _paint_opencv(self, clip: Clip, *, force_seek: bool) -> bool:
        try:
            import cv2
            from PIL import Image
        except Exception:
            return False
        capture = self._capture(clip.path)
        if capture is None:
            return False
        target = clip.source_in + (self.project.playhead - clip.timeline_start)
        fps = float(clip.fps or self.project.fps or 30) or 30
        del force_seek
        capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index_for_time(target, fps))
        ok, frame = capture.read()
        if not ok or frame is None:
            capture.set(cv2.CAP_PROP_POS_MSEC, max(0.0, target * 1000))
            ok, frame = capture.read()
        if not ok or frame is None:
            return False
        shown = float(capture.get(cv2.CAP_PROP_POS_MSEC) or 0) / 1000.0
        landed = shown - (1.0 / fps)
        if abs(landed - target) > (1.5 / fps):
            capture.set(cv2.CAP_PROP_POS_MSEC, max(0.0, target * 1000))
            ok, frame = capture.read()
            if not ok or frame is None:
                return False
        self._cap_pos[clip.path] = target
        self._shown_playhead = self.project.playhead
        self._paint_image(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        return True

    def _kick_gpu_frame(self) -> None:
        self._preview_after = None
        if self._closed or self._playing or self._gpu_grab_running:
            return
        clip = self._clip_at_playhead()
        if clip is None or not clip.path:
            return
        self._gpu_grab_running = True
        token = self._preview_token
        moment = self.project.playhead
        source = clip.source_in + (moment - clip.timeline_start)
        path = clip.path
        dest = CONFIG_DIR / "video_editor" / "live_frame.jpg"

        def work() -> None:
            ok = False
            try:
                from silva.media.video_editor_gpu import grab_gpu_frame

                ok = grab_gpu_frame(path, source, dest)
            except Exception as exc:
                log_error("Video editor preview frame failed", exc=exc)
            finally:
                self._gpu_grab_running = False
            if ok:
                self._ui(lambda: self._apply_live_frame(token, moment, dest))

        threading.Thread(target=work, name="silva-video-frame", daemon=True).start()

    def _apply_live_frame(self, token: int, moment: float, dest: Path) -> None:
        if self._closed or self._playing or token != self._preview_token:
            return
        if not preview_matches_playhead(self.project.playhead, moment, self.project.fps):
            return
        try:
            from PIL import Image

            image = Image.open(dest).convert("RGB")
            image.load()
        except Exception:
            return
        self._paint_image(image)

    def _seek_progress(self, event) -> None:
        if self._busy():
            return
        self._pause()
        width = max(1, self.progress.winfo_width())
        duration = timeline_duration(self.project)
        self.project.playhead = max(0.0, min(duration, (event.x / width) * duration))
        self._draw_playhead()
        self._draw_progress()
        self._show_frame()
        self._refresh_clock()

    def _pause(self) -> None:
        self._playing = False
        self._audio_token += 1

    def _stop(self) -> None:
        self._pause()
        self._set_status("Stopped.")

    def _toggle_play(self) -> None:
        if self._busy():
            return
        if self._playing:
            self._pause()
            self._set_status("Paused.")
            return
        self._rate = 1.0
        self._start_playback(1)

    def _play_slow(self) -> None:
        if self._busy():
            return
        if self._playing and self._rate < 0.9:
            self._pause()
            self._set_status("Paused.")
            return
        self._pause()
        self._rate = 0.25
        self._start_playback(1)

    def _start_playback(self, direction: float) -> None:
        if self._busy():
            return
        if timeline_duration(self.project) <= 0:
            self._set_status("Add a video first.")
            return
        already = self._playing
        self._playing = True
        self._direction = direction
        self._live_seek = True
        self._clock = time.monotonic()
        self._audio_token += 1
        token = self._audio_token
        if direction > 0:
            self._set_status("Slow motion." if self._rate < 0.9 else "Playing.")
            project = copy.deepcopy(self.project)
            threading.Thread(
                target=self._mix_and_play,
                args=(token, self.project.playhead, project, self._rate),
                daemon=True,
            ).start()
        else:
            self._set_status("Playing backward. Sound stays off while the picture runs in reverse.")
        if not already:
            self._on_play_tick()

    def _on_play_tick(self) -> None:
        if self._closed or not self._playing or self._in_tick:
            return
        self._in_tick = True
        schedule = True
        try:
            now = time.monotonic()
            elapsed = now - self._clock
            step = min(0.05, max(0.0, elapsed))
            self._clock = self._clock + step
            self.project.playhead += step * self._direction * (self._rate if self._direction > 0 else 1.0)
            end = timeline_duration(self.project)
            if self._direction > 0 and self.project.playhead >= end:
                if self._loop and end > 0:
                    self.project.playhead = 0.0
                    self._audio_token += 1
                    token = self._audio_token
                    project = copy.deepcopy(self.project)
                    threading.Thread(target=self._mix_and_play, args=(token, 0.0, project, self._rate), daemon=True).start()
                else:
                    self.project.playhead = end
                    self._pause()
                    self._show_frame()
                    self._draw_playhead()
                    self._draw_progress()
                    self._refresh_clock()
                    self._set_status("Reached the end.")
                    schedule = False
                    return
            if self._direction < 0 and self.project.playhead <= 0:
                self.project.playhead = 0.0
                self._pause()
                self._show_frame()
                self._draw_playhead()
                self._set_status("Reached the start.")
                schedule = False
                return
            self._follow_playhead()
            self._paint_live(force_seek=True)
            self._draw_playhead()
            self._draw_progress()
            self._refresh_clock()
        except Exception as exc:
            log_error("Video editor playback tick failed", exc=exc)
            self._playing = False
            schedule = False
        finally:
            self._in_tick = False
            if schedule and self._playing and not self._closed:
                try:
                    self.dialog.after(33, self._on_play_tick)
                except tk.TclError:
                    self._playing = False

    def _paint_live(self, *, force_seek: bool) -> None:
        clip = self._clip_at_playhead()
        if clip is None or not clip.path:
            return
        seek = force_seek or self._live_seek or self._direction < 0
        self._live_seek = False
        del seek
        self._paint_matched(clip)

    def _follow_playhead(self) -> None:
        if self._closed:
            return
        try:
            box = tuple(float(part) for part in self.timeline.cget("scrollregion").split())
            content = box[2] - box[0] if len(box) == 4 else 0.0
        except (tk.TclError, ValueError):
            content = 0.0
        width = max(1, self.timeline.winfo_width())
        total = max(float(width), content, self._time_to_x(self._span()))
        origin = playhead_view_origin(self._time_to_x(self.project.playhead), width, total)
        self.timeline.xview_moveto(0.0 if total <= width else origin / total)
        window = int(self._view_bounds()[1])
        if window != self._film_window:
            self._draw_visible_film()

    def _mix_and_play(self, token: int, start: float, project: Project, rate: float = 1.0) -> None:
        from silva.media.video_editor_gpu import preview_audio_command, write_preview_wav

        with self._audio_lock:
            if token != self._audio_token or not self._playing:
                return
            span = self._audio_span(project, start)
            extra = [
                clip
                for clip in project.clips
                if clip.kind == "audio" and not any(other.group and other.group == clip.group and other.kind == "video" for other in project.clips)
            ]
            if span and not extra:
                self._play_source_audio(token, span[0], span[1], span[2], rate)
                return
            signature = mix_signature(project)
            dest = Path(self._mix_path) if self._mix_path else CONFIG_DIR / "video_editor" / "preview.wav"
            if signature != self._mix_sig or not dest.exists():
                self._ui(lambda: self._playing and self._set_status("Mixing the audio tracks..."))
                dest = CONFIG_DIR / "video_editor" / "preview.wav"
                try:
                    ready = write_preview_wav(project, dest)
                except Exception as exc:
                    log_error("Video editor preview mix failed", exc=exc)
                    if span:
                        self._play_source_audio(token, span[0], span[1], span[2], rate)
                    else:
                        self._ui(lambda: self._set_status("The picture is playing. The sound mix failed, so this pass is silent."))
                    return
                if not ready:
                    if span:
                        self._play_source_audio(token, span[0], span[1], span[2], rate)
                    return
                self._mix_sig = signature
                self._mix_path = str(dest)
                self._ui(lambda: self._playing and self._set_status("Slow motion." if rate < 0.9 else "Playing."))
            if token != self._audio_token or not self._playing:
                return
            self._play_wav(dest, start, token)

    def _audio_span(self, project: Project, moment: float) -> tuple[str, float, float] | None:
        video = next(
            (
                clip
                for clip in project.clips
                if clip.kind == "video" and clip.timeline_start <= moment < clip.timeline_end - 1e-3
            ),
            None,
        )
        if video is None or not video.path:
            return None
        linked = next((clip for clip in project.clips if clip.kind == "audio" and clip.group and clip.group == video.group), None)
        chosen = linked or video
        offset = max(0.0, moment - chosen.timeline_start)
        source = chosen.source_in + offset
        remaining = max(0.05, chosen.duration - offset)
        return chosen.path, source, remaining

    def _play_source_audio(self, token: int, path: str, start: float, duration: float, rate: float) -> None:
        from silva.media.video_editor_gpu import find_ffplay, find_ffmpeg, preview_audio_command, preview_ffplay_command

        player = find_ffplay()
        if player:
            self._play_ffplay(preview_ffplay_command(player, path, start, duration, rate), token)
            return
        program = find_ffmpeg()
        if not program:
            self._ui(lambda: self._set_status("The picture is moving. FFmpeg is missing, so this pass is silent."))
            return
        try:
            import pyaudio
        except Exception:
            self._ui(lambda: self._set_status("The picture is moving. PyAudio is not available for the sound."))
            return
        command = preview_audio_command(program, path, start, duration, rate)
        flags = 0x08000000 if sys.platform == "win32" else 0
        try:
            proc = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        except OSError as exc:
            log_error("Video editor playback failed", exc=exc)
            return
        audio = None
        stream = None
        try:
            audio = pyaudio.PyAudio()
            stream = audio.open(format=pyaudio.paInt16, channels=2, rate=48000, output=True)
            assert proc.stdout is not None
            while token == self._audio_token and self._playing:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                stream.write(chunk)
        except Exception as exc:
            log_error("Video editor playback failed", exc=exc)
        finally:
            try:
                proc.kill()
            except OSError:
                pass
            if proc.stdout is not None:
                proc.stdout.close()
            proc.wait()
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            if audio is not None:
                audio.terminate()

    def _play_ffplay(self, command: list[str], token: int) -> None:
        flags = 0x08000000 if sys.platform == "win32" else 0
        try:
            proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        except OSError as exc:
            log_error("Video editor playback failed", exc=exc)
            self._ui(lambda: self._set_status("The picture is moving. The sound player did not start."))
            return
        try:
            while token == self._audio_token and self._playing:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass

    def _play_wav(self, path: Path, start: float, token: int) -> None:
        try:
            import wave

            import pyaudio
        except Exception:
            self._ui(lambda: self._set_status("The picture is playing. PyAudio is not available for the sound tracks."))
            return
        handle = wave.open(str(path), "rb")
        audio = None
        stream = None
        try:
            rate = handle.getframerate() or 48000
            position = min(max(0, int(start * rate)), max(0, handle.getnframes() - 1))
            handle.setpos(position)
            audio = pyaudio.PyAudio()
            stream = audio.open(
                format=audio.get_format_from_width(handle.getsampwidth()),
                channels=handle.getnchannels(),
                rate=rate,
                output=True,
            )
            while token == self._audio_token and self._playing:
                chunk = handle.readframes(1024)
                if not chunk:
                    break
                stream.write(chunk)
        except Exception as exc:
            log_error("Video editor playback failed", exc=exc)
        finally:
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            if audio is not None:
                audio.terminate()
            handle.close()

    def _jump(self, seconds: float) -> None:
        if self._busy():
            return
        self._pause()
        self.project.playhead = max(0.0, seconds)
        self._show_frame()
        self._draw_playhead()
        self._draw_progress()
        self._refresh_clock()

    def _jump_end(self) -> None:
        self._jump(timeline_duration(self.project))

    def _step(self, frames: int) -> None:
        if self._busy():
            return
        self._pause()
        rate = max(1.0, self.project.fps or 30)
        self.project.playhead = max(0.0, self.project.playhead + frames / rate)
        self._show_frame()
        self._draw_playhead()
        self._draw_progress()
        self._refresh_clock()

    def _render(self) -> None:
        if self._busy():
            return
        if self._rendering:
            self._set_status("A render is already running.")
            return
        if timeline_duration(self.project) <= 0:
            self._set_status("Add a video before rendering.")
            return
        initial = self.project.output_dir or str(Path.home() / "Videos")
        Path(initial).mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self.dialog,
            title="Save the rendered video",
            initialdir=initial,
            initialfile="silva-edit.mp4",
            defaultextension=".mp4",
            filetypes=[("MP4 video", "*.mp4")],
        )
        if not path:
            return
        self._pause()
        self._rendering = True
        project = copy.deepcopy(self.project)
        self._set_status("Rendering from start to finish...")

        def work() -> None:
            from silva.media.video_editor_gpu import render_project

            try:
                result = render_project(project, path, lambda message: self._ui(lambda text=message: self._set_status(text)))
            except Exception as exc:
                log_error("Video editor render failed", exc=exc)
                message = str(exc)
                self._ui(lambda text=message: self._finish_render("", text))
                return
            self._ui(lambda: self._finish_render(str(result.get("output") or path), ""))

        threading.Thread(target=work, name="silva-video-render", daemon=True).start()

    def _finish_render(self, path: str, error: str) -> None:
        self._rendering = False
        if error:
            self._set_status(error.splitlines()[-1][:240])
            return
        self._last_output = path
        self._set_status(f"Finished. Saved to {path}. YouTube can upload this file next.")

    def _export_youtube(self) -> None:
        path = self._last_output
        if not path or not Path(path).exists():
            self._set_status("Render the video first. YouTube upload will open after the file exists.")
            return
        try:
            self.dialog.clipboard_clear()
            self.dialog.clipboard_append(path)
        except tk.TclError:
            pass
        webbrowser.open("https://www.youtube.com/upload")
        self._set_status("YouTube upload is open. The video path is copied. Drop that file onto the page.")

    def _save_project(self) -> None:
        initial = self.project.output_dir or str(CONFIG_DIR / "video_editor")
        Path(initial).mkdir(parents=True, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self.dialog,
            title="Save the project",
            initialdir=initial,
            initialfile="project.json",
            defaultextension=".json",
            filetypes=[("Video editor project", "*.json")],
        )
        if not path:
            return
        Path(path).write_text(json.dumps(project_to_dict(self.project), indent=2), encoding="utf-8")
        self._set_status(f"Saved the project to {path}.")

    def _open_project(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.dialog,
            title="Open a project",
            filetypes=[("Video editor project", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            project = project_from_dict(data)
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            self._set_status(f"Could not open that project. {exc}")
            return
        self._pause()
        self._push()
        self.project = project
        self._bin_paths.clear()
        for child in list(self.bin_inner.winfo_children()):
            child.destroy()
        self._empty_bin = tk.Label(self.bin_inner, text="No videos yet", bg=PANEL, fg=MUTED)
        seen: set[str] = set()
        for clip in project.clips:
            if clip.path and clip.path not in seen and Path(clip.path).exists():
                seen.add(clip.path)
                self._remember_media(clip.path)
                if clip.kind == "video":
                    self._start_filmstrip(clip.path)
        if seen and self._empty_bin.winfo_exists():
            self._empty_bin.destroy()
        if project.output_dir:
            self._folder_var.set(project.output_dir)
        self._redraw_timeline()
        self._show_frame()
        self._arm_drops()
        self._set_status(f"Opened {Path(path).name}.")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._playing = False
        self._audio_token += 1
        _revoke_drop_registration(self._drops)
        for capture in self._caps.values():
            try:
                capture.release()
            except Exception:
                pass
        self._caps.clear()
        try:
            unregister(self.dialog)
            self.dialog.destroy()
        except tk.TclError:
            pass
        global _popup
        with _lock:
            if _popup is self:
                _popup = None


def show_video_editor_popup() -> bool:
    def _build(parent: tk.Misc) -> None:
        global _popup
        with _lock:
            current = _popup
        if current is not None:
            try:
                current.dialog.lift()
                current.dialog.focus_force()
                return
            except tk.TclError:
                pass
        try:
            editor = VideoEditor(parent)
        except Exception as exc:
            log_error("Video editor failed to open", exc=exc)
            return
        with _lock:
            _popup = editor

    parent = _overlay_parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return True
        except Exception as exc:
            log_error("Video editor could not be scheduled", exc=exc)

    def _run() -> None:
        root = tk.Tk()
        root.withdraw()
        register(root, persistent=True)
        _build(root)
        root.mainloop()

    threading.Thread(target=_run, name="silva-video-editor", daemon=True).start()
    return True


def build_video_editor_tab(app, frame) -> None:
    tk.Label(
        frame,
        text=(
            "Video Editor puts your clips on the left and the preview on the right. "
            "Drag the red line and the preview follows it. Play, pause, or use Slow. "
            "Cut puts another red line at the start and leaves the main line where it is. "
            "Click the section between the two red lines, then click Cut to remove it. "
            "The video keeps its own audio track. Add more tracks, color them, cover words, "
            "and drop in sounds. Render uses the GPU encoder when this PC has one. "
            "Save the file where you want, or send it to the YouTube upload page."
        ),
        font=getattr(app, "_body_font", ("Segoe UI", 10)),
        fg="#37474F",
        wraplength=720,
        justify="left",
    ).pack(fill="x", padx=10, pady=(8, 6))
    ttk.Button(frame, text="Open Video Editor", command=show_video_editor_popup).pack(anchor="w", padx=10, pady=(0, 10))
