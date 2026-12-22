"""Drop a picture or video, place a blur, then render it."""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info
from silva.media.blur_phrases import blur_requests, match_blur_speech
from silva.media.blur_redact import (
    BlurBox,
    adjust_sensitivity,
    apply_blur,
    blur_strength,
    detect_faces,
    detect_people,
    media_kind,
    merge_blur_spots,
    move_box,
    read_preview,
    region_for_request,
    render_image,
    render_video,
    scale_box,
    scans_for,
)

_popup: "BlurTool | None" = None
_lock = threading.Lock()
_pending: list[str] = []
_DROP_QUEUE: queue.Queue[list[str]] = queue.Queue()


def _overlay_parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


class _FileDropTarget:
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

        del key_state, point
        try:
            paths = _paths_from_drop(data_object)
            if paths:
                _DROP_QUEUE.put(paths)
        except Exception as exc:
            log_error("Blur tool drop failed", exc=exc)
            return shellcon.DROPEFFECT_NONE
        return effect


class _DropRegistration:
    def __init__(self) -> None:
        self.hwnds: set[int] = set()
        self.target: _FileDropTarget | None = None
        self.wrapped = None
        self.ready = False
        self.failed = False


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
        log_error("Blur tool file drop could not attach", exc=exc)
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
        log_error("Blur tool file drop could not attach", exc=exc)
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


class BlurTool:
    def __init__(self, parent: tk.Misc) -> None:
        self.source = ""
        self.kind = ""
        self.width = 1
        self.height = 1
        self.frame = None
        self.boxes: list[BlurBox] = []
        self.selected = 0
        self.sensitivity = 5
        self._preview_job = 0
        self.rendered = ""
        self._photo = None
        self._scale = 1.0
        self._offset = (0, 0)
        self._drag = ""
        self._drag_start = (0, 0)
        self._box_start: BlurBox | None = None
        self.drop = _DropRegistration()

        self.dialog = tk.Toplevel(parent)
        self.dialog.title("Silva blur")
        self.dialog.geometry(geometry_on_monitor(980, 700, anchor="center", margin=24))
        self.dialog.minsize(760, 560)
        self.dialog.configure(bg="#12141a")
        register(self.dialog)
        watch_shutdown(self.dialog)
        self.dialog.bind("<Destroy>", self._on_destroy, add="+")

        bar = tk.Frame(self.dialog, bg="#12141a")
        bar.pack(side=tk.TOP, fill=tk.X, padx=12, pady=8)
        ttk.Button(bar, text="Open file", command=self._browse).pack(side=tk.LEFT)
        self.entry = ttk.Entry(bar, width=42)
        self.entry.pack(side=tk.LEFT, padx=8)
        ttk.Button(bar, text="Find", command=self._find_typed).pack(side=tk.LEFT)
        ttk.Button(bar, text="Sensitivity down", command=lambda: self._change_sensitivity("down")).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(bar, text="Sensitivity up", command=lambda: self._change_sensitivity("up")).pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(bar, text="Download", command=self._download).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(bar, text="Save", command=self._save_as).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(bar, text="Render", command=self._render).pack(side=tk.RIGHT)

        self.status = tk.Label(
            self.dialog,
            text="Drop a picture or video. Say who and the part. Say add another blur for more spots.",
            bg="#12141a",
            fg="#d7dbe7",
            anchor="w",
        )
        self.status.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=8)

        self.canvas = tk.Canvas(self.dialog, bg="#0c0e13", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 4))
        self.canvas.bind("<Configure>", lambda _event: self._draw())
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Button-3>", self._delete_selected)
        self.entry.bind("<Return>", lambda _event: self._find_typed())

        if _prepare_drop_target(self.drop, None):
            self.dialog.after(200, lambda: _register_widget_drop(self.drop, self.canvas))
        self.dialog.after(200, self._poll_drops)

    def _on_destroy(self, _event=None) -> None:
        global _popup
        if getattr(_event, "widget", None) is not self.dialog:
            return
        unregister(self.dialog)
        with _lock:
            if _popup is self:
                _popup = None

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _browse(self) -> None:
        path = filedialog.askopenfilename(
            title="Picture or video to blur",
            filetypes=[
                ("Pictures and video", "*.png *.jpg *.jpeg *.webp *.bmp *.mp4 *.mov *.avi *.mkv *.webm"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.load_path(path)

    def _poll_drops(self) -> None:
        try:
            paths = _DROP_QUEUE.get_nowait()
        except queue.Empty:
            paths = None
        if paths:
            chosen = next((path for path in paths if media_kind(path)), "")
            if chosen:
                self.load_path(chosen)
            else:
                self._set_status("Drop a picture or a video.")
        try:
            self.dialog.after(200, self._poll_drops)
        except tk.TclError:
            return

    def load_path(self, path: str) -> None:
        kind = media_kind(path)
        if not kind:
            self._set_status("That file is not a picture or a video.")
            return
        try:
            frame = read_preview(path)
        except Exception as exc:
            log_error("Blur preview failed", exc=exc)
            self._set_status("I could not open that file.")
            return
        if frame is None:
            self._set_status("I could not read that file.")
            return
        self.source = str(path)
        self.kind = kind
        self.frame = frame
        self.height, self.width = frame.shape[:2]
        self.boxes = []
        self.selected = 0
        self._set_status(
            f"{Path(path).name} is open. Say who to blur, and which body part or private part."
        )
        self._show_array(self.frame)
        log_info(f"Blur tool opened {path}")

    def apply_command(self, text: str) -> None:
        speech = match_blur_speech(text)
        if speech is None or speech.action == "open":
            return
        if speech.action == "render":
            self._render()
            return
        if speech.action == "save":
            self._save_as()
            return
        if speech.action == "download":
            self._download()
            return
        if speech.action == "sensitivity_up":
            self._change_sensitivity("up")
            return
        if speech.action == "sensitivity_down":
            self._change_sensitivity("down")
            return
        if speech.action == "clear":
            self.boxes = []
            self.selected = 0
            self._preview_job += 1
            self._set_status("Cleared the blur spots.")
            if self.frame is not None:
                self._show_array(self.frame)
            else:
                self._draw()
            return
        if not self.source:
            self._set_status("Drop a picture or video first.")
            return
        if speech.action in {"move", "shrink", "grow"} and not self.boxes:
            self._set_status("Say who to blur, and which body part or private part.")
            return
        index = min(self.selected, max(0, len(self.boxes) - 1))
        if speech.action == "move":
            self.boxes[index] = move_box(self.boxes[index], self.width, self.height, speech.text)
            self._set_status(f"Moved the blur {speech.text}.")
        elif speech.action == "shrink":
            self.boxes[index] = scale_box(self.boxes[index], self.width, self.height, 0.8)
            self._set_status("Shrunk the blur.")
        elif speech.action == "grow":
            self.boxes[index] = scale_box(self.boxes[index], self.width, self.height, 1.25)
            self._set_status("Made the blur bigger.")
        elif speech.action in {"target", "add"}:
            requests = blur_requests(text if speech.action == "target" else f"blur {speech.text}")
            if speech.action == "add" and not speech.text:
                self._set_status("Say who to blur, and which body part or private part.")
                return
            self._place_many(requests)
            return
        self._draw()
        self._schedule_gpu_preview()

    def _change_sensitivity(self, direction: str) -> None:
        self.sensitivity = adjust_sensitivity(self.sensitivity, direction)
        self._set_status(f"Sensitivity is {self.sensitivity} of 20. The blur stays on the GPU.")
        self._draw()
        self._schedule_gpu_preview()

    def _find_typed(self) -> None:
        self._place_many(blur_requests(self.entry.get()))

    def _place_many(self, requests: list[str]) -> None:
        if not self.source or self.frame is None:
            self._set_status("Drop a picture or video first.")
            return
        frame = self.frame
        width, height = self.width, self.height
        sensitivity = self.sensitivity
        existing = list(self.boxes)
        self._set_status("Looking for that spot. The blur runs on the GPU.")

        def work() -> None:
            faces: list[tuple[int, int, int, int]] = []
            people: list[tuple[int, int, int, int]] = []
            need_faces = False
            need_people = False
            for request in requests:
                faces_wanted, people_wanted = scans_for(request)
                need_faces = need_faces or faces_wanted
                need_people = need_people or people_wanted
            if need_faces or need_people:
                try:
                    faces = detect_faces(frame, sensitivity)
                except Exception as exc:
                    log_error("Blur face scan failed", exc=exc)
            if need_people:
                try:
                    people = detect_people(frame, sensitivity)
                except Exception as exc:
                    log_error("Blur person scan failed", exc=exc)
            found: list[BlurBox] = []
            notes: list[str] = []
            for request in requests:
                boxes, note = region_for_request(width, height, request, people=people, faces=faces)
                found.extend(boxes)
                notes.append(note)
            self.dialog.after(0, lambda: self._finish_places(existing, found, notes))

        threading.Thread(target=work, name="silva-blur-scan", daemon=True).start()

    def _finish_places(self, existing: list[BlurBox], found: list[BlurBox], notes: list[str]) -> None:
        if not found:
            self._set_status(notes[-1] if notes else "Say who to blur, and which body part or private part.")
            self._draw()
            return
        self.boxes = merge_blur_spots(existing, found)
        self.selected = max(0, len(self.boxes) - 1)
        count = len(self.boxes)
        self._set_status(f"{notes[-1]} {count} blur spot{'s' if count != 1 else ''}. Drag one, or say another.")
        self._draw()
        self._schedule_gpu_preview()

    def _canvas_box(self, box: BlurBox) -> tuple[int, int, int, int]:
        ox, oy = self._offset
        scale = self._scale
        return (
            int(ox + box.x * scale),
            int(oy + box.y * scale),
            int(ox + (box.x + box.w) * scale),
            int(oy + (box.y + box.h) * scale),
        )

    def _image_point(self, x: int, y: int) -> tuple[int, int]:
        ox, oy = self._offset
        scale = self._scale or 1
        return int((x - ox) / scale), int((y - oy) / scale)

    def _fit(self) -> tuple[int, int]:
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        self._scale = min(width / self.width, height / self.height)
        shown_w = max(1, int(self.width * self._scale))
        shown_h = max(1, int(self.height * self._scale))
        self._offset = ((width - shown_w) // 2, (height - shown_h) // 2)
        return shown_w, shown_h

    def _show_array(self, frame) -> None:
        try:
            import cv2
            from PIL import Image, ImageTk

            shown_w, shown_h = self._fit()
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb).resize((shown_w, shown_h), Image.Resampling.BILINEAR)
            self._photo = ImageTk.PhotoImage(image)
        except Exception as exc:
            log_error("Blur preview draw failed", exc=exc)
        self._draw()

    def _schedule_gpu_preview(self) -> None:
        if self.frame is None or not self.boxes:
            return
        self._preview_job += 1
        job = self._preview_job
        frame = self.frame
        boxes = list(self.boxes)
        strength = blur_strength(self.sensitivity)

        def work() -> None:
            try:
                preview = apply_blur(frame, boxes, strength)
            except Exception as exc:
                log_error("GPU blur preview failed", exc=exc)
                return
            try:
                self.dialog.after(0, lambda: self._finish_preview(job, preview))
            except tk.TclError:
                return

        threading.Thread(target=work, name="silva-blur-gpu", daemon=True).start()

    def _finish_preview(self, job: int, preview) -> None:
        if job != self._preview_job:
            return
        self._show_array(preview)

    def _draw(self) -> None:
        self.canvas.delete("all")
        if self.frame is None:
            self.canvas.create_text(
                20,
                20,
                anchor="nw",
                fill="#9aa3b5",
                text="Drop a picture or video here.",
                font=("Segoe UI", 14),
            )
            return
        self._fit()
        if self._photo is not None:
            self.canvas.create_image(self._offset[0], self._offset[1], anchor="nw", image=self._photo)
        for index, box in enumerate(self.boxes):
            x1, y1, x2, y2 = self._canvas_box(box)
            color = "#7CFFB2" if index == self.selected else "#f0d36a"
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=2)
            self.canvas.create_text(x1 + 6, y1 + 4, anchor="nw", fill=color, text=box.label or "blur")
            if index == self.selected:
                self.canvas.create_rectangle(x2 - 12, y2 - 12, x2, y2, fill=color, outline=color)

    def _hit(self, x: int, y: int) -> tuple[int, str]:
        for index in range(len(self.boxes) - 1, -1, -1):
            x1, y1, x2, y2 = self._canvas_box(self.boxes[index])
            if index == self.selected and x2 - 14 <= x <= x2 + 2 and y2 - 14 <= y <= y2 + 2:
                return index, "resize"
            if x1 <= x <= x2 and y1 <= y <= y2:
                return index, "move"
        return -1, ""

    def _press(self, event) -> None:
        index, mode = self._hit(event.x, event.y)
        if index < 0:
            return
        self.selected = index
        self._drag = mode
        self._drag_start = self._image_point(event.x, event.y)
        self._box_start = self.boxes[index]
        self._draw()

    def _drag_move(self, event) -> None:
        if not self._drag or self._box_start is None:
            return
        ix, iy = self._image_point(event.x, event.y)
        sx, sy = self._drag_start
        box = self._box_start
        if self._drag == "move":
            moved = BlurBox(box.x + ix - sx, box.y + iy - sy, box.w, box.h, box.label, "")
            self.boxes[self.selected] = moved
        else:
            w = max(8, box.w + ix - sx)
            h = max(8, box.h + iy - sy)
            self.boxes[self.selected] = BlurBox(box.x, box.y, w, h, box.label, "")
        from silva.media.blur_redact import clamp_box

        self.boxes[self.selected] = clamp_box(self.boxes[self.selected], self.width, self.height)
        self._draw()

    def _release(self, _event) -> None:
        self._drag = ""
        self._box_start = None
        self._schedule_gpu_preview()

    def _delete_selected(self, _event) -> None:
        if not self.boxes:
            return
        index = min(self.selected, len(self.boxes) - 1)
        del self.boxes[index]
        self.selected = max(0, index - 1)
        self._set_status("Removed that blur.")
        self._draw()
        self._schedule_gpu_preview()

    def _ready_to_export(self) -> bool:
        if self.source and self.boxes:
            return True
        self._set_status("Place a blur first.")
        return False

    def _save_as(self) -> None:
        if not self._ready_to_export():
            return
        suffix = Path(self.source).suffix or ".png"
        chosen = filedialog.asksaveasfilename(
            title="Save the blurred file",
            initialfile=f"{Path(self.source).stem}-blurred{suffix}",
            defaultextension=suffix,
            filetypes=[("Blurred file", f"*{suffix}"), ("All files", "*.*")],
        )
        if chosen:
            self._export(Path(chosen), label="Saved")

    def _download(self) -> None:
        if not self._ready_to_export():
            return
        folder = Path.home() / "Downloads"
        folder.mkdir(parents=True, exist_ok=True)
        suffix = Path(self.source).suffix or ".png"
        dest = folder / f"{Path(self.source).stem}-blurred{suffix}"
        number = 2
        while dest.exists():
            dest = folder / f"{Path(self.source).stem}-blurred-{number}{suffix}"
            number += 1
        self._export(dest, label="Downloaded")

    def _render(self) -> None:
        if not self._ready_to_export():
            return
        self._export(None, label="Rendered")

    def _export(self, dest: Path | None, *, label: str) -> None:
        boxes = list(self.boxes)
        source = self.source
        kind = self.kind
        strength = blur_strength(self.sensitivity)
        self._set_status("Rendering the blur on the GPU.")

        def work() -> None:
            try:
                target = str(dest) if dest is not None else None
                if kind == "video":
                    saved = render_video(source, boxes, dest=target, strength=strength)
                else:
                    saved = render_image(source, boxes, dest=target, strength=strength)
            except Exception as exc:
                log_error("Blur render failed", exc=exc)
                self.dialog.after(0, lambda: self._set_status("The render did not finish."))
                return
            log_info(f"Blur {label.lower()} {saved}")

            def done() -> None:
                self.rendered = str(saved)
                self._set_status(f"{label} {saved}")

            self.dialog.after(0, done)

        threading.Thread(target=work, name="silva-blur-render", daemon=True).start()


def show_blur_popup(command: str = "") -> bool:
    if command:
        with _lock:
            _pending.append(command)

    def _build(parent: tk.Misc) -> None:
        global _popup
        with _lock:
            current = _popup
        if current is not None:
            try:
                current.dialog.lift()
                current.dialog.focus_force()
            except tk.TclError:
                current = None
        if current is None:
            try:
                current = BlurTool(parent)
            except Exception as exc:
                log_error("Blur tool failed to open", exc=exc)
                return
            with _lock:
                _popup = current
        with _lock:
            queued = list(_pending)
            _pending.clear()
        for line in queued:
            try:
                current.apply_command(line)
            except Exception as exc:
                log_error("Blur command failed", exc=exc)

    parent = _overlay_parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            return True
        except Exception as exc:
            log_error("Blur tool could not be scheduled", exc=exc)
    return False
