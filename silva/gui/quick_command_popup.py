"""Tiny type box from the background hotkey - does not stay over games."""

from __future__ import annotations

import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable

from silva.gui.display_manager import register, unregister, watch_shutdown
from silva.gui.monitors import geometry_on_monitor
from silva.logger import log_error, log_info

_lock = threading.Lock()
_open = False
_open_since = 0.0
# A box that was destroyed by anything other than its own close button must not
# block the hotkey forever.
_STALE_SECONDS = 180.0


def _parent() -> tk.Misc | None:
    try:
        from silva.gui.display_host import host_root

        return host_root()
    except Exception:
        return None


def show_quick_command_popup(on_command: Callable[[str], None]) -> None:
    parent = _parent()
    if parent is None:
        log_error("Quick command box skipped - display host not ready")
        return
    try:
        parent.after(0, lambda: _open_box(parent, on_command))
    except Exception as exc:
        log_error("Quick command box schedule failed", exc=exc)


def _focus(dialog: tk.Toplevel, entry: tk.Entry) -> None:
    try:
        dialog.deiconify()
        dialog.lift()
        dialog.attributes("-topmost", True)
        dialog.focus_force()
        entry.focus_set()
        entry.icursor("end")
    except tk.TclError:
        pass


def _open_box(parent: tk.Misc, on_command: Callable[[str], None]) -> None:
    global _open, _open_since
    now = time.monotonic()
    with _lock:
        if _open and now - _open_since < _STALE_SECONDS:
            return
        _open = True
        _open_since = now
    try:
        dialog = tk.Toplevel(parent)
    except tk.TclError as exc:
        log_error("Quick command box failed", exc=exc)
        _open = False
        return
    register(dialog)
    watch_shutdown(dialog)
    dialog.title("Silva")
    dialog.configure(bg="#FAFAFA")
    dialog.resizable(False, False)
    try:
        dialog.attributes("-topmost", True)
    except tk.TclError:
        pass
    dialog.geometry(geometry_on_monitor(420, 92, anchor="se"))
    body = tkfont.Font(family="Segoe UI", size=10)
    tk.Label(
        dialog,
        text="Type a command for Silva, then Enter. Esc closes.",
        font=body,
        bg="#FAFAFA",
        fg="#546E7A",
    ).pack(anchor="w", padx=12, pady=(10, 4))
    entry = tk.Entry(dialog, font=body, width=42)
    entry.pack(fill="x", padx=12, pady=(0, 12))
    entry.focus_set()

    closed = {"done": False}

    def close() -> None:
        global _open
        if closed["done"]:
            return
        closed["done"] = True
        try:
            unregister(dialog)
            dialog.destroy()
        except tk.TclError:
            pass
        _open = False

    def submit(_event=None) -> str:
        text = entry.get().strip()
        close()
        if text:
            log_info(f"Quick command typed: {text[:80]}")
            try:
                on_command(text)
            except Exception as exc:
                log_error("Quick command submit failed", exc=exc)
        return "break"

    dialog.bind("<Escape>", lambda _e: (close(), "break")[1])
    dialog.protocol("WM_DELETE_WINDOW", close)

    def _destroyed(event) -> None:
        global _open
        if event.widget is dialog:
            _open = False
            closed["done"] = True

    dialog.bind("<Destroy>", _destroyed, add="+")
    entry.bind("<Return>", submit)
    entry.bind("<KP_Enter>", submit)
    _focus(dialog, entry)
    # Fullscreen games sometimes steal focus right after the window maps.
    try:
        dialog.after(150, lambda: _focus(dialog, entry))
    except tk.TclError:
        pass
