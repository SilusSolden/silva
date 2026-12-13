"""Record the primary display to an MP4 file."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_error, log_info

VIDEO_DIR = CONFIG_DIR / "captures" / "videos"


def record_screen(
    *,
    seconds: float | None = None,
    fps: int | None = None,
    track_mouse: bool = False,
) -> tuple[Path, list[tuple[int, int, float]]]:
    """Return (video path, mouse samples as x,y,t)."""
    config = load_config()
    duration = float(seconds or config.get("visual_capture_video_seconds", 30))
    duration = max(3.0, min(duration, 120.0))
    frame_rate = int(fps or config.get("visual_capture_fps", 2))
    frame_rate = max(1, min(frame_rate, 10))

    try:
        import cv2
        from PIL import ImageGrab
    except ImportError as exc:
        raise RuntimeError("opencv-python and Pillow are required for screen recording.") from exc

    from silva.recordings_library import folder_for_new_recording

    out_dir = folder_for_new_recording()
    out_path = out_dir / f"screen_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
    mouse_log: list[tuple[int, int, float]] = []

    start = time.time()
    first = ImageGrab.grab(all_screens=True)
    width, height = first.size
    writer = cv2.VideoWriter(
        str(out_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        float(frame_rate),
        (width, height),
    )
    if not writer.isOpened():
        raise RuntimeError("Could not open screen video writer.")

    try:
        interval = 1.0 / frame_rate
        next_frame = start
        while time.time() - start < duration:
            now = time.time()
            if now < next_frame:
                time.sleep(min(0.05, next_frame - now))
                continue
            image = ImageGrab.grab(all_screens=True)
            frame = cv2.cvtColor(__import__("numpy").array(image), cv2.COLOR_RGB2BGR)
            if frame.shape[1] != width or frame.shape[0] != height:
                frame = cv2.resize(frame, (width, height))
            writer.write(frame)
            if track_mouse:
                pos = _cursor_pos()
                if pos:
                    mouse_log.append((pos[0], pos[1], now - start))
            next_frame += interval
    finally:
        writer.release()

    return out_path, mouse_log


_record_stop = threading.Event()
_record_thread: threading.Thread | None = None
_record_path: Path | None = None
_bbox_provider = None

_BROWSER_MARKS = ("chrome", "edge", "firefox", "opera", "brave", "vivaldi")
_VIDEO_MARKS = ("youtube", "youtu.be", "netflix", "twitch", "vimeo", "hulu", "disney", "prime video", "video")


def player_recording() -> bool:
    thread = _record_thread
    return thread is not None and thread.is_alive()


def _list_windows() -> list[tuple[str, tuple[int, int, int, int]]]:
    """Visible window titles and screen rectangles. Does not focus or click them."""
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return []
    user32 = ctypes.windll.user32
    found: list[tuple[str, tuple[int, int, int, int]]] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.strip()
        if not title or "silva" in title.lower():
            return True
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        box = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        if box[2] - box[0] < 320 or box[3] - box[1] < 240:
            return True
        found.append((title, box))
        return True

    try:
        user32.EnumWindows(enum_proc(_visit), 0)
    except Exception:
        return []
    return found


def find_browser_video_window() -> tuple[str, tuple[int, int, int, int]] | None:
    """A browser tab that looks like a video, without opening or playing it."""
    windows = _list_windows()
    browsers = [
        (title, box)
        for title, box in windows
        if any(mark in title.lower() for mark in _BROWSER_MARKS)
    ]
    if not browsers:
        return None
    for title, box in browsers:
        lowered = title.lower()
        if any(mark in lowered for mark in _VIDEO_MARKS):
            return title, box
    return browsers[0]


def start_browser_video_watch() -> str:
    """Watch a browser tab and wait. Does not open a file or press play."""
    global _bbox_provider
    found = find_browser_video_window()
    if found is None:
        return (
            "I don't see a browser tab with a video. Open it in Chrome, Edge, or another browser, "
            "then press play yourself. I won't start it."
        )
    title, box = found
    wanted = title

    def _follow(fallback: tuple[int, int, int, int] = box, name: str = wanted):
        again = find_browser_video_window()
        if again is None:
            return fallback
        other_title, other_box = again
        if name.split(" - ")[0].lower() in other_title.lower():
            return other_box
        return other_box

    _bbox_provider = _follow
    if player_recording():
        log_info(f"Already watching a browser video: {title}")
        return f"I'm already watching the browser. Press play when you want. I won't start {title}."
    _begin_recording()
    log_info(f"Watching browser video without pressing play: {title}")
    return f"I'm watching {title}. Press play when you want. I won't start the video."


def start_player_recording() -> str:
    """Record the video player in the background until watching stops."""
    global _bbox_provider
    if player_recording():
        return "The recorder is already saving the video player."
    _bbox_provider = None
    _begin_recording()
    log_info(f"Player recording started: {_record_path}")
    return "The recorder is saving the video player. You can keep talking."


def _begin_recording() -> None:
    global _record_thread, _record_path
    _record_stop.clear()
    from silva.recordings_library import folder_for_new_recording

    out_dir = folder_for_new_recording()
    _record_path = out_dir / f"player_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
    _record_thread = threading.Thread(target=_record_player, name="silva-player-record", daemon=True)
    _record_thread.start()


def stop_player_recording() -> str:
    """Finish the player recording and say where it went, when one was running."""
    global _bbox_provider
    path = _record_path
    _bbox_provider = None
    was_running = player_recording()
    _record_stop.set()
    thread = _record_thread
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2.0)
    if was_running and path is not None:
        log_info(f"Player recording saved: {path}")
        return f"I saved the video in {path.parent}."
    return ""


def _player_bbox() -> tuple[int, int, int, int] | None:
    """The video player window, or the main screen when Silva itself is in front."""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = int(user32.GetWindowTextLengthW(hwnd))
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value.lower()
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width >= 320 and height >= 240 and "silva" not in title and "planner" not in title:
            return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        pass
    try:
        from silva.gui.monitors import list_monitors

        monitors = list(list_monitors() or [])
        primary = next((item for item in monitors if getattr(item, "is_primary", False)), None)
        if primary is None and monitors:
            primary = monitors[0]
        if primary is not None:
            return int(primary.left), int(primary.top), int(primary.right), int(primary.bottom)
    except Exception:
        return None
    return None


def _record_player() -> None:
    path = _record_path
    if path is None:
        return
    try:
        import cv2
        import numpy as np
        from PIL import ImageGrab
    except ImportError as exc:
        log_error("Player recording needs Pillow and opencv", exc=exc)
        return
    bbox = None
    provider = _bbox_provider
    if provider is not None:
        try:
            bbox = provider()
        except Exception:
            bbox = None
    if bbox is None:
        bbox = _player_bbox()
    if bbox is None:
        log_error("Player recording could not find a screen")
        return
    try:
        first = ImageGrab.grab(bbox=bbox, all_screens=True)
    except Exception as exc:
        log_error("Player recording could not grab the video player", exc=exc)
        return
    frame = np.array(first.convert("RGB"))
    height, width = frame.shape[:2]
    if width > 1280:
        height = int(height * (1280 / width))
        width = 1280
    width -= width % 2
    height -= height % 2
    if width < 2 or height < 2:
        return
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8.0, (width, height))
    if not writer.isOpened():
        log_error("Player recording could not open a video file")
        return
    started = time.time()
    try:
        while not _record_stop.is_set() and time.time() - started < 1200:
            current = bbox
            provider = _bbox_provider
            if provider is not None:
                try:
                    current = provider() or bbox
                except Exception:
                    current = bbox
            image = ImageGrab.grab(bbox=current, all_screens=True).convert("RGB")
            shot = np.array(image)
            if shot.shape[1] != width or shot.shape[0] != height:
                shot = cv2.resize(shot, (width, height))
            writer.write(cv2.cvtColor(shot, cv2.COLOR_RGB2BGR))
            if _record_stop.wait(0.125):
                break
    except Exception as exc:
        log_error("Player recording failed", exc=exc)
    finally:
        writer.release()


def _cursor_pos() -> tuple[int, int] | None:
    try:
        import sys

        if sys.platform == "win32":
            import ctypes

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
    except Exception:
        pass
    return None
