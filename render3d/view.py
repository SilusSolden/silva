"""Open the local 3D walk view in the browser."""

from __future__ import annotations

import os
import time
import webbrowser
from pathlib import Path

VIEW_HTML = Path(__file__).resolve().parent / "web" / "index.html"
reused_open = False
_last_open = 0.0


def _focus_existing() -> bool:
    """Bring an already open Silva 3D window forward instead of a new tab."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length < 8:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if "Silva 3D" in buf.value:
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(_enum, 0)
    if not found:
        return False
    hwnd = found[0]
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    return True


def opened_existing() -> bool:
    return reused_open


def open_view() -> str:
    """Open the page once. A later call focuses that window."""
    global reused_open, _last_open
    if not VIEW_HTML.is_file():
        raise FileNotFoundError("The 3D view is not on disk.")
    if _focus_existing():
        reused_open = True
        return str(VIEW_HTML)
    now = time.monotonic()
    if now - _last_open < 3.0:
        reused_open = True
        return str(VIEW_HTML)
    reused_open = False
    _last_open = now
    target = VIEW_HTML.as_uri()
    if os.name == "nt":
        os.startfile(VIEW_HTML)  # noqa: S606 - the owner asked to open this local page
    else:
        webbrowser.open(target, new=0)
    return str(VIEW_HTML)
