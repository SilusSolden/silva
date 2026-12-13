"""Capture the primary display as a PNG image."""

from __future__ import annotations

from pathlib import Path

from silva.config import CONFIG_DIR

SCREENSHOT_DIR = CONFIG_DIR / "measurements" / "screenshots"


def capture_cursor_screen(*, save: bool = True) -> tuple[object, Path | None]:
    """Capture only the monitor under the mouse, so a second display stays out of the picture."""
    bbox = _cursor_bbox()
    return _grab(save=save, bbox=bbox, all_screens=bbox is None)


def _cursor_bbox() -> tuple[int, int, int, int] | None:
    try:
        import ctypes

        from silva.gui.monitors import list_monitors, monitor_from_point

        class _Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        point = _Point()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        mon = monitor_from_point(int(point.x), int(point.y), list_monitors())
    except Exception:
        return None
    if mon is None:
        return None
    return (mon.left, mon.top, mon.right, mon.bottom)


def capture_screen(*, save: bool = True) -> tuple[object, Path | None]:
    """Return (BGR numpy frame, saved path or None)."""
    return _grab(save=save, bbox=None, all_screens=True)


def capture_primary_monitor(*, save: bool = True) -> tuple[object, Path | None]:
    """The main display only, not the camera and not the other monitor."""
    frame, path = capture_ordered_monitor(0, save=save)
    if frame is None:
        return capture_screen(save=save)
    return frame, path


def capture_ordered_monitor(index: int, *, save: bool = True) -> tuple[object | None, Path | None]:
    """One display. Index 0 is the main monitor, 1 is the other."""
    try:
        from silva.gui.monitors import list_monitors, ordered_monitors

        monitors = ordered_monitors(list_monitors())
    except Exception:
        return None, None
    if not monitors:
        return None, None
    chosen = monitors[index] if 0 <= index < len(monitors) else monitors[0]
    bbox = (chosen.left, chosen.top, chosen.right, chosen.bottom)
    return _grab(save=save, bbox=bbox, all_screens=False)


def monitor_count() -> int:
    try:
        from silva.gui.monitors import list_monitors, ordered_monitors

        return len(ordered_monitors(list_monitors()))
    except Exception:
        return 1


def _grab(*, save: bool, bbox: tuple[int, int, int, int] | None, all_screens: bool) -> tuple[object, Path | None]:
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise RuntimeError("Pillow is required for screen capture. Install with: pip install pillow") from exc

    import numpy as np

    image = ImageGrab.grab(bbox=bbox, all_screens=all_screens)
    frame = np.array(image)
    if frame.ndim == 3 and frame.shape[2] >= 3:
        import cv2

        frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

    saved_path = None
    if save:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        saved_path = SCREENSHOT_DIR / f"screen_{_timestamp()}.png"
        import cv2

        cv2.imwrite(str(saved_path), frame)
    return frame, saved_path


def _timestamp() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y%m%d_%H%M%S")
