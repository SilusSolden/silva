"""Custom Silva Camera app with extensible feature hooks and live vision integration."""

from __future__ import annotations

import os
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import cv2

from silva.config import CONFIG_DIR, load_config, save_config
from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info
from silva.media.camera import grab_frame, open_camera, select_camera_index, usable_camera_names

try:
    from PIL import Image, ImageTk
except Exception:  # pragma: no cover - Pillow is in requirements
    Image = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]

CAMERA_PHOTO_DIR = CONFIG_DIR / "camera_app" / "photos"

BG = "#121212"
CARD_BG = "#1B1B1B"
CONTROL_BG = "#242424"
TEXT = "#F5F5F5"
MUTED = "#B0BEC5"
ACCENT = "#FFB74D"
DANGER = "#EF5350"
SUCCESS = "#66BB6A"

TICK_MS = 45
CAPTURE_SLEEP = 0.02

_POSE_EDGES: tuple[tuple[str, str], ...] = (
    ("left_shoulder", "right_shoulder"),
    ("left_shoulder", "left_elbow"),
    ("left_elbow", "left_hand"),
    ("right_shoulder", "right_elbow"),
    ("right_elbow", "right_hand"),
    ("left_shoulder", "left_hip"),
    ("right_shoulder", "right_hip"),
    ("left_hip", "right_hip"),
    ("left_hip", "left_knee"),
    ("left_knee", "left_ankle"),
    ("right_hip", "right_knee"),
    ("right_knee", "right_ankle"),
)


@dataclass
class CameraFeature:
    """Extensible feature button or frame overlay registered with the Silva Camera app."""

    feature_id: str
    label: str
    kind: str = "button"
    enabled: bool = False
    description: str = ""
    on_activate: Callable[["CameraAppContext"], None] | None = None
    on_frame: Callable[[Any, "CameraAppContext"], Any | None] | None = None
    order: int = 100


class CameraAppContext:
    """Public handle passed to custom camera features."""

    def __init__(self, app: "SilvaCameraApp") -> None:
        self._app = app

    @property
    def window(self) -> tk.Toplevel:
        return self._app.dialog

    @property
    def mirror(self) -> bool:
        return self._app.mirror

    def camera_index(self) -> int:
        return self._app.camera_index

    def camera_name(self) -> str:
        return self._app.camera_name

    def latest_frame(self):
        return self._app.latest_raw_frame()

    def detections(self) -> list[dict]:
        return list(_get_live_detections())

    def is_feature_enabled(self, feature_id: str) -> bool:
        return self._app.is_feature_enabled(feature_id)

    def set_feature_enabled(self, feature_id: str, enabled: bool) -> None:
        self._app.set_feature_enabled(feature_id, enabled)

    def set_status(self, text: str) -> None:
        self._app.set_status(text)

    def take_photo(self, frame=None) -> Path | None:
        return self._app.save_photo(frame)


_feature_lock = threading.Lock()
_features: dict[str, CameraFeature] = {}

_state_lock = threading.Lock()
_app: "SilvaCameraApp | None" = None
_live_vision_active = False
_latest_live_frame = None
_latest_live_detections: list[dict] = []


def register_camera_feature(feature: CameraFeature) -> CameraFeature:
    """Register or replace a feature button/toggle/overlay in Silva Camera."""
    with _feature_lock:
        _features[feature.feature_id] = feature
    _refresh_open_app_features()
    return feature


def unregister_camera_feature(feature_id: str) -> bool:
    """Remove a registered camera feature by id."""
    with _feature_lock:
        removed = _features.pop(feature_id, None) is not None
    if removed:
        _refresh_open_app_features()
    return removed


def list_camera_features() -> list[CameraFeature]:
    """Return registered camera features in display order."""
    with _feature_lock:
        return sorted(_features.values(), key=lambda item: (item.order, item.label.lower()))


def _refresh_open_app_features() -> None:
    with _state_lock:
        app = _app
    if app is not None:
        app.schedule_feature_refresh()


def _get_live_detections() -> list[dict]:
    with _state_lock:
        return [dict(item) for item in _latest_live_detections]


def _draw_grid_overlay(frame, _ctx: CameraAppContext):
    out = frame.copy()
    height, width = out.shape[:2]
    color = (200, 200, 200)
    for frac in (1 / 3, 2 / 3):
        x = int(width * frac)
        y = int(height * frac)
        cv2.line(out, (x, 0), (x, height), color, 1, cv2.LINE_AA)
        cv2.line(out, (0, y), (width, y), color, 1, cv2.LINE_AA)
    return out


def _draw_timestamp_overlay(frame, _ctx: CameraAppContext):
    out = frame.copy()
    height = out.shape[0]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cv2.putText(
        out,
        stamp,
        (14, max(24, height - 16)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (245, 245, 245),
        2,
        cv2.LINE_AA,
    )
    return out


def _mirror_point(x: float, width: int, mirror: bool) -> int:
    return int(round(width - x)) if mirror else int(round(x))


def draw_pose_overlay(frame, detections: list[dict], *, mirror: bool = False):
    """Draw YOLO Pose bounding boxes and skeleton keypoints onto a BGR frame."""
    if frame is None or not detections:
        return frame
    out = frame.copy()
    width = out.shape[1]
    box_color = (77, 183, 255)
    bone_color = (102, 187, 106)
    joint_color = (245, 245, 245)

    for person in detections:
        bbox = person.get("bbox") or []
        if len(bbox) == 4:
            bx, by, bw, bh = [int(v) for v in bbox]
            x1 = width - (bx + bw) if mirror else bx
            x2 = x1 + bw
            cv2.rectangle(out, (x1, by), (x2, by + bh), box_color, 2)
            conf = float(person.get("confidence") or 0.0)
            cv2.putText(
                out,
                f"Person {int(round(conf * 100))}%",
                (max(4, x1), max(20, by - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                box_color,
                2,
                cv2.LINE_AA,
            )

        keypoints = person.get("keypoints") or {}
        for a_name, b_name in _POSE_EDGES:
            a = keypoints.get(a_name)
            b = keypoints.get(b_name)
            if not a or not b:
                continue
            if float(a.get("confidence", 0.0)) < 0.35 or float(b.get("confidence", 0.0)) < 0.35:
                continue
            pt_a = (_mirror_point(float(a["x"]), width, mirror), int(round(float(a["y"]))))
            pt_b = (_mirror_point(float(b["x"]), width, mirror), int(round(float(b["y"]))))
            cv2.line(out, pt_a, pt_b, bone_color, 2, cv2.LINE_AA)

        for name, point in keypoints.items():
            if float(point.get("confidence", 0.0)) < 0.35:
                continue
            pt = (_mirror_point(float(point["x"]), width, mirror), int(round(float(point["y"]))))
            radius = 5 if name == "torso" else 3
            cv2.circle(out, pt, radius, joint_color, -1, cv2.LINE_AA)
    return out


def _draw_pose_feature(frame, ctx: CameraAppContext):
    detections = ctx.detections()
    if not detections:
        return frame
    return draw_pose_overlay(frame, detections, mirror=ctx.mirror)


def _register_default_features() -> None:
    defaults = (
        CameraFeature(
            feature_id="pose_overlay",
            label="Pose Overlay",
            kind="toggle",
            enabled=True,
            description="Draw live YOLO Pose boxes and body landmarks on the preview.",
            on_frame=_draw_pose_feature,
            order=10,
        ),
        CameraFeature(
            feature_id="grid",
            label="Grid",
            kind="toggle",
            enabled=False,
            description="Show rule-of-thirds framing lines.",
            on_frame=_draw_grid_overlay,
            order=20,
        ),
        CameraFeature(
            feature_id="timestamp",
            label="Timestamp",
            kind="toggle",
            enabled=False,
            description="Show date and time on the preview and saved photos.",
            on_frame=_draw_timestamp_overlay,
            order=30,
        ),
    )
    with _feature_lock:
        for feature in defaults:
            _features.setdefault(feature.feature_id, feature)


_register_default_features()


def _overlay_parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


def _fit_frame_size(src_w: int, src_h: int, max_w: int, max_h: int) -> tuple[int, int]:
    if src_w <= 0 or src_h <= 0:
        return max(1, max_w), max(1, max_h)
    scale = min(max(1, max_w) / src_w, max(1, max_h) / src_h)
    return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))


def _frame_to_photo(frame, target_w: int, target_h: int, master: tk.Misc):
    if Image is None or ImageTk is None or frame is None:
        return None
    try:
        src_h, src_w = frame.shape[:2]
        out_w, out_h = _fit_frame_size(src_w, src_h, target_w, target_h)
        resized = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        return ImageTk.PhotoImage(Image.fromarray(rgb), master=master)
    except Exception:
        return None


class SilvaCameraApp:
    """Custom Silva Camera window modeled after the Windows Camera app."""

    def __init__(self, parent: tk.Misc, *, managed_by_live_vision: bool = False) -> None:
        self._closed = False
        self._managed_by_live_vision = managed_by_live_vision
        self._stop_capture = threading.Event()
        self._capture_lock = threading.Lock()
        self._capture_thread: threading.Thread | None = None
        self._camera = None
        self._raw_frame = None
        self._photo = None
        self._countdown_until = 0.0
        self._timer_seconds = 0
        self._last_photo_path: Path | None = None
        self._feature_buttons: dict[str, tk.Button] = {}
        self._feature_states: dict[str, bool] = {
            feature.feature_id: bool(feature.enabled) for feature in list_camera_features()
        }
        self.mirror = True
        self.camera_index = select_camera_index()
        self.camera_name = self._resolve_camera_name(self.camera_index)
        self._context = CameraAppContext(self)

        self.dialog = tk.Toplevel(parent)
        register(self.dialog, persistent=True)
        watch_shutdown(self.dialog)
        self.dialog.title("Silva Camera")
        self.dialog.configure(bg=BG)
        self.dialog.geometry(geometry_on_monitor(920, 620, anchor="center"))
        self.dialog.minsize(680, 480)
        self.dialog.protocol("WM_DELETE_WINDOW", self.close)
        self.dialog.bind("<space>", self._on_space)
        self.dialog.bind("<Escape>", lambda _event: self.close())

        self._title_font = tkfont.Font(family="Segoe UI", size=14, weight="bold")
        self._body_font = tkfont.Font(family="Segoe UI", size=10)
        self._small_font = tkfont.Font(family="Segoe UI", size=9)

        self._build_ui()
        self._start_or_sync_capture()
        self._tick()

    def _resolve_camera_name(self, index: int) -> str:
        names = usable_camera_names()
        if 0 <= index < len(names):
            return names[index]
        saved = str(load_config().get("saved_camera_name") or "").strip()
        return saved or f"Camera {index}"

    def _build_ui(self) -> None:
        header = tk.Frame(self.dialog, bg=CARD_BG, padx=14, pady=10)
        header.pack(fill="x")

        tk.Label(header, text="Silva Camera", font=self._title_font, fg=TEXT, bg=CARD_BG).pack(
            side="left"
        )
        self._camera_badge = tk.Label(
            header,
            text=self.camera_name,
            font=self._small_font,
            fg=MUTED,
            bg=CARD_BG,
        )
        self._camera_badge.pack(side="left", padx=(12, 0))

        self._mode_badge = tk.Label(
            header,
            text="Preview",
            font=self._small_font,
            fg=BG,
            bg=ACCENT,
            padx=8,
            pady=2,
        )
        self._mode_badge.pack(side="right")

        tk.Button(
            header,
            text="Switch Camera",
            font=self._small_font,
            command=self._switch_camera,
            bg=CONTROL_BG,
            fg=TEXT,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            padx=10,
            pady=4,
        ).pack(side="right", padx=(0, 8))

        body = tk.Frame(self.dialog, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=10)

        self._preview_frame = tk.Frame(body, bg="#000000")
        self._preview_frame.pack(side="left", fill="both", expand=True)

        self._video = tk.Label(
            self._preview_frame,
            text="Starting camera...",
            font=self._body_font,
            fg=MUTED,
            bg="#000000",
        )
        self._video.pack(fill="both", expand=True)

        rail = tk.Frame(body, bg=CARD_BG, width=156, padx=12, pady=14)
        rail.pack(side="right", fill="y", padx=(10, 0))
        rail.pack_propagate(False)

        self._timer_btn = tk.Button(
            rail,
            text="Timer: Off",
            font=self._body_font,
            command=self._cycle_timer,
            bg=CONTROL_BG,
            fg=TEXT,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            pady=8,
        )
        self._timer_btn.pack(fill="x", pady=(0, 12))

        self._shutter_btn = tk.Button(
            rail,
            text="Take Photo",
            font=self._title_font,
            command=self._trigger_photo,
            bg=TEXT,
            fg=BG,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            pady=16,
        )
        self._shutter_btn.pack(fill="x", pady=12)

        self._mirror_btn = tk.Button(
            rail,
            text="Mirror: On",
            font=self._body_font,
            command=self._toggle_mirror,
            bg=ACCENT,
            fg=BG,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            pady=8,
        )
        self._mirror_btn.pack(fill="x", pady=(12, 8))

        self._vision_btn = tk.Button(
            rail,
            text="Start Tracking",
            font=self._body_font,
            command=self._toggle_live_vision,
            bg=CONTROL_BG,
            fg=TEXT,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            pady=8,
        )
        self._vision_btn.pack(fill="x", pady=8)

        self._photos_btn = tk.Button(
            rail,
            text="Photos",
            font=self._body_font,
            command=self._open_last_photo,
            bg=CONTROL_BG,
            fg=TEXT,
            activebackground=ACCENT,
            activeforeground=BG,
            relief="flat",
            pady=8,
        )
        self._photos_btn.pack(side="bottom", fill="x")

        footer = tk.Frame(self.dialog, bg=CARD_BG, padx=14, pady=8)
        footer.pack(fill="x")

        self._features_bar = tk.Frame(footer, bg=CARD_BG)
        self._features_bar.pack(fill="x")
        self._rebuild_features_bar()

        self._status = tk.StringVar(value="Opening camera...")
        tk.Label(
            footer,
            textvariable=self._status,
            font=self._small_font,
            fg=MUTED,
            bg=CARD_BG,
            anchor="w",
        ).pack(fill="x", pady=(6, 0))

    def _rebuild_features_bar(self) -> None:
        if self._closed or not self.dialog.winfo_exists():
            return
        for child in self._features_bar.winfo_children():
            child.destroy()
        self._feature_buttons.clear()

        tk.Label(
            self._features_bar,
            text="Features:",
            font=self._small_font,
            fg=MUTED,
            bg=CARD_BG,
        ).pack(side="left", padx=(0, 8))

        for feature in list_camera_features():
            self._feature_states.setdefault(feature.feature_id, bool(feature.enabled))
            active = feature.kind == "toggle" and self._feature_states.get(feature.feature_id, False)
            button = tk.Button(
                self._features_bar,
                text=feature.label,
                font=self._small_font,
                command=lambda item=feature: self._activate_feature(item),
                bg=ACCENT if active else CONTROL_BG,
                fg=BG if active else TEXT,
                activebackground=ACCENT,
                activeforeground=BG,
                relief="flat",
                padx=10,
                pady=4,
            )
            button.pack(side="left", padx=(0, 6))
            self._feature_buttons[feature.feature_id] = button

    def schedule_feature_refresh(self) -> None:
        self._ui(self._rebuild_features_bar)

    def _activate_feature(self, feature: CameraFeature) -> None:
        if feature.kind == "toggle":
            next_state = not self._feature_states.get(feature.feature_id, False)
            self.set_feature_enabled(feature.feature_id, next_state)
        if feature.on_activate is not None:
            try:
                feature.on_activate(self._context)
            except Exception as exc:
                log_error(f"Camera feature '{feature.feature_id}' failed", exc=exc)
                self.set_status(f"{feature.label} failed: {exc}")

    def is_feature_enabled(self, feature_id: str) -> bool:
        return bool(self._feature_states.get(feature_id, False))

    def set_feature_enabled(self, feature_id: str, enabled: bool) -> None:
        self._feature_states[feature_id] = bool(enabled)
        button = self._feature_buttons.get(feature_id)
        if button is not None and button.winfo_exists():
            button.configure(
                bg=ACCENT if enabled else CONTROL_BG,
                fg=BG if enabled else TEXT,
            )

    def _ui(self, fn: Callable[[], None]) -> None:
        if self._closed:
            return
        try:
            self.dialog.after(0, fn)
        except tk.TclError:
            pass

    def set_status(self, text: str) -> None:
        self._ui(lambda: self._status.set(text))

    def latest_raw_frame(self):
        with self._state_lock:
            live_active = _live_vision_active
            live_frame = _latest_live_frame
        if live_active and live_frame is not None:
            return live_frame.copy()
        with self._capture_lock:
            if self._raw_frame is not None:
                return self._raw_frame.copy()
        return None

    def _start_or_sync_capture(self) -> None:
        with _state_lock:
            live_active = _live_vision_active
        if live_active:
            self.set_status("Live vision tracking is active.")
            return
        self._start_capture_thread()

    def _start_capture_thread(self) -> None:
        with self._capture_lock:
            if self._capture_thread is not None and self._capture_thread.is_alive():
                return
            self._stop_capture.clear()
            thread = threading.Thread(
                target=self._capture_loop,
                name="silva-camera-app-capture",
                daemon=True,
            )
            self._capture_thread = thread
            thread.start()

    def stop_capture_and_wait(self, timeout: float = 2.0) -> None:
        """Release standalone webcam capture cleanly so Live Vision can own it."""
        self._stop_capture.set()
        with self._capture_lock:
            thread = self._capture_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._capture_lock:
            camera = self._camera
            self._camera = None
        if camera is not None:
            try:
                camera.release()
            except Exception:
                pass

    def resume_standalone_capture(self) -> None:
        if self._closed:
            return
        self._ui(self._start_capture_thread)

    def _capture_loop(self) -> None:
        try:
            camera, first = open_camera(index=self.camera_index, wait_for_plugin=False)
        except Exception as exc:
            log_error("Silva Camera could not open webcam", exc=exc)
            self.set_status(str(exc))
            self._ui(lambda msg=str(exc): self._video.configure(image="", text=msg))
            return

        with self._capture_lock:
            if self._stop_capture.is_set() or self._closed:
                camera.release()
                return
            self._camera = camera
            self._raw_frame = first
        self.set_status(f"Camera ready ({self.camera_name}).")
        try:
            while not self._stop_capture.is_set() and not self._closed:
                frame = grab_frame(camera, retries=1)
                if frame is not None:
                    with self._capture_lock:
                        self._raw_frame = frame
                time.sleep(CAPTURE_SLEEP)
        finally:
            with self._capture_lock:
                if self._camera is camera:
                    self._camera = None
            try:
                camera.release()
            except Exception:
                pass

    def _apply_frame_pipeline(self, raw_frame):
        frame = cv2.flip(raw_frame, 1) if self.mirror else raw_frame.copy()
        for feature in list_camera_features():
            if feature.on_frame is None:
                continue
            if feature.kind == "toggle" and not self.is_feature_enabled(feature.feature_id):
                continue
            try:
                updated = feature.on_frame(frame, self._context)
                if updated is not None:
                    frame = updated
            except Exception as exc:
                log_error(f"Camera frame feature '{feature.feature_id}' failed", exc=exc)

        if self._countdown_until > 0:
            remaining = self._countdown_until - time.time()
            if remaining <= 0:
                self._countdown_until = 0.0
                self.save_photo(frame)
            else:
                self._draw_countdown(frame, int(remaining) + 1)
        return frame

    @staticmethod
    def _draw_countdown(frame, seconds_left: int) -> None:
        height, width = frame.shape[:2]
        label = str(seconds_left)
        cv2.putText(
            frame,
            label,
            (max(20, width // 2 - 28), max(60, height // 2 + 24)),
            cv2.FONT_HERSHEY_SIMPLEX,
            3.0,
            (77, 183, 255),
            6,
            cv2.LINE_AA,
        )

    def _tick(self) -> None:
        if self._closed or not self.dialog.winfo_exists():
            return
        with _state_lock:
            live_active = _live_vision_active
            live_frame = _latest_live_frame
            detections = list(_latest_live_detections)

        if live_active:
            self._mode_badge.configure(text=f"Tracking ({len(detections)})", bg=SUCCESS, fg=BG)
            self._vision_btn.configure(text="Stop Tracking", bg=DANGER, fg=TEXT)
        else:
            self._mode_badge.configure(text="Preview", bg=ACCENT, fg=BG)
            self._vision_btn.configure(text="Start Tracking", bg=CONTROL_BG, fg=TEXT)

        raw = live_frame if live_active and live_frame is not None else None
        if raw is None and not live_active:
            with self._capture_lock:
                raw = self._raw_frame

        if raw is not None:
            rendered = self._apply_frame_pipeline(raw)
            target_w = max(320, self._preview_frame.winfo_width())
            target_h = max(240, self._preview_frame.winfo_height())
            photo = _frame_to_photo(rendered, target_w, target_h, self.dialog)
            if photo is not None:
                self._photo = photo
                self._video.configure(image=photo, text="")

        self.dialog.after(TICK_MS, self._tick)

    def _on_space(self, _event) -> None:
        self._trigger_photo()

    def _cycle_timer(self) -> None:
        cycle = {0: 3, 3: 5, 5: 0}
        self._timer_seconds = cycle.get(self._timer_seconds, 0)
        label = "Timer: Off" if self._timer_seconds == 0 else f"Timer: {self._timer_seconds}s"
        self._timer_btn.configure(text=label)

    def _toggle_mirror(self) -> None:
        self.mirror = not self.mirror
        self._mirror_btn.configure(
            text="Mirror: On" if self.mirror else "Mirror: Off",
            bg=ACCENT if self.mirror else CONTROL_BG,
            fg=BG if self.mirror else TEXT,
        )

    def _trigger_photo(self) -> None:
        if self._timer_seconds > 0 and self._countdown_until <= 0:
            self._countdown_until = time.time() + self._timer_seconds
            self.set_status(f"Taking photo in {self._timer_seconds}s...")
            return
        self._countdown_until = 0.0
        self.save_photo()

    def save_photo(self, processed_frame=None) -> Path | None:
        frame = processed_frame
        if frame is None:
            raw = self.latest_raw_frame()
            if raw is None:
                self.set_status("No camera frame available yet.")
                return None
            frame = self._apply_frame_pipeline(raw)
        CAMERA_PHOTO_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        path = CAMERA_PHOTO_DIR / f"photo_{stamp}.png"
        if not cv2.imwrite(str(path), frame):
            self.set_status("Could not save photo.")
            return None
        self._last_photo_path = path
        self.set_status(f"Saved {path.name}")
        log_info(f"Silva Camera saved photo: {path}")
        return path

    def _open_last_photo(self) -> None:
        path = self._last_photo_path
        if path is None or not path.exists():
            CAMERA_PHOTO_DIR.mkdir(parents=True, exist_ok=True)
            photos = sorted(CAMERA_PHOTO_DIR.glob("photo_*.png"))
            path = photos[-1] if photos else None
        if path is None:
            try:
                os.startfile(str(CAMERA_PHOTO_DIR))
            except Exception:
                self.set_status("No photos saved yet.")
            return
        try:
            from silva.gui.media_library_popup import ImageViewer

            ImageViewer(self.dialog, path=str(path), title=path.name)
        except Exception as exc:
            log_error("Could not open photo viewer", exc=exc)
            self.set_status(str(path))

    def _switch_camera(self) -> None:
        names = usable_camera_names(force=True)
        count = max(len(names), 1)
        if count <= 1:
            self.set_status("Only one camera is connected.")
            return
        self.camera_index = (self.camera_index + 1) % count
        self.camera_name = self._resolve_camera_name(self.camera_index)
        self._camera_badge.configure(text=self.camera_name)

        config = load_config()
        config["camera_index"] = self.camera_index
        config["live_vision_camera_index"] = self.camera_index
        config["saved_camera_name"] = self.camera_name
        save_config(config)

        with _state_lock:
            live_active = _live_vision_active
        if live_active:
            self.set_status(f"Switched default camera to {self.camera_name}. Restart tracking to apply.")
            return
        self.stop_capture_and_wait()
        self._start_capture_thread()

    def _toggle_live_vision(self) -> None:
        with _state_lock:
            live_active = _live_vision_active
        if live_active:
            from silva.media.live_vision import stop_live_vision

            threading.Thread(target=stop_live_vision, name="silva-camera-stop-lv", daemon=True).start()
            self.set_status("Stopping live vision tracking...")
            return
        self.stop_capture_and_wait()
        from silva.media.live_vision import start_live_vision

        threading.Thread(target=start_live_vision, name="silva-camera-start-lv", daemon=True).start()
        self.set_status("Starting live vision tracking...")

    def close(self) -> None:
        global _app
        if self._closed:
            return
        self._closed = True
        self.stop_capture_and_wait(timeout=1.5)
        if self.dialog.winfo_exists():
            unregister(self.dialog)
            self.dialog.destroy()
        with _state_lock:
            if _app is self:
                _app = None


def yield_camera_for_live_vision(timeout: float = 2.0) -> None:
    """Pause standalone camera capture before Live Vision opens the webcam."""
    with _state_lock:
        global _live_vision_active
        _live_vision_active = True
        app = _app
    if app is not None:
        app.stop_capture_and_wait(timeout=timeout)


def release_camera_from_live_vision() -> None:
    """Return webcam ownership to the custom Camera window if it is still open."""
    with _state_lock:
        global _live_vision_active, _latest_live_frame, _latest_live_detections
        _live_vision_active = False
        _latest_live_frame = None
        _latest_live_detections = []
        app = _app
    if app is not None:
        app.resume_standalone_capture()


def push_live_vision_frame(frame, detections: list[dict] | None = None) -> None:
    """Publish the newest Live Vision frame and YOLO detections to Silva Camera."""
    with _state_lock:
        global _latest_live_frame, _latest_live_detections
        _latest_live_frame = frame.copy() if frame is not None else None
        _latest_live_detections = [dict(row) for row in (detections or [])]


def show_camera_app(*, managed_by_live_vision: bool = False) -> bool:
    """Open or focus Silva's own custom Camera window (no external Camera app needed)."""
    with _state_lock:
        existing = _app
    if existing is not None:
        try:
            existing._ui(lambda: (existing.dialog.deiconify(), existing.dialog.lift()))
            return True
        except Exception:
            pass

    ready = threading.Event()
    opened = {"ok": False}

    def _build(parent: tk.Misc) -> None:
        global _app
        try:
            window = SilvaCameraApp(parent, managed_by_live_vision=managed_by_live_vision)
            with _state_lock:
                _app = window
            opened["ok"] = True
        except Exception as exc:
            log_error("Silva Camera window failed to open", exc=exc)
        finally:
            ready.set()

    parent = _overlay_parent()
    if parent is not None:
        try:
            parent.after(0, lambda: _build(parent))
            ready.wait(timeout=2.0)
            return opened["ok"]
        except Exception as exc:
            log_error("Silva Camera schedule failed", exc=exc)

    def _run() -> None:
        root = tk.Tk()
        root.withdraw()
        register(root, persistent=True)
        _build(root)
        root.mainloop()

    threading.Thread(target=_run, name="silva-camera-app", daemon=True).start()
    ready.wait(timeout=2.0)
    return opened["ok"]


def close_camera_app() -> None:
    """Close Silva's custom Camera window if open."""
    with _state_lock:
        app = _app
    if app is not None:
        app._ui(app.close)
