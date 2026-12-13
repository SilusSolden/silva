"""Small typed-input popup used when the microphone is not available."""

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
# If a dialog is destroyed by something other than its own close button the
# flag could stay set and block every later box.  A long-lived box is treated
# as stale so typing always has a way back in.
_STALE_SECONDS = 180.0


def _display_root(timeout: float = 2.0) -> tk.Misc | None:
    """Return the shared Tk root, starting it if Silva has not done that yet."""
    try:
        from silva.gui.display_host import host_root, start_display_host
    except Exception:
        return None
    root = host_root()
    if root is not None:
        return root
    try:
        start_display_host()
    except Exception:
        return None
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        root = host_root()
        if root is not None:
            return root
        time.sleep(0.05)
    return root


def _parent() -> tk.Misc | None:
    return _display_root(timeout=0.0)


def _schedule(
    parent: tk.Misc,
    title: str,
    prompt: str,
    on_submit: Callable[[str], None],
    initial_value: str,
    width: int,
) -> None:
    try:
        parent.after(
            0,
            lambda: _open_box(parent, title, prompt, on_submit, initial_value, width),
        )
    except Exception as exc:
        log_error(f"{title} box schedule failed", exc=exc)


def show_text_input_popup(
    title: str,
    prompt: str,
    on_submit: Callable[[str], None],
    *,
    initial_value: str = "",
    width: int = 520,
) -> None:
    parent = _parent()
    if parent is not None:
        _schedule(parent, title, prompt, on_submit, initial_value, width)
        return

    # The display host may still be starting.  Wait for it off the caller's
    # thread so the listen loop is never held up, then open the box.
    def _later() -> None:
        root = _display_root(timeout=2.5)
        if root is None:
            log_error(f"{title} box skipped — display host not ready")
            return
        _schedule(root, title, prompt, on_submit, initial_value, width)

    threading.Thread(target=_later, name="silva-text-box", daemon=True).start()


def _focus(dialog: tk.Toplevel, entry: tk.Entry) -> None:
    try:
        dialog.deiconify()
        dialog.lift()
        dialog.attributes("-topmost", True)
        dialog.focus_force()
        entry.focus_set()
        entry.icursor("end")
        entry.selection_range(0, "end")
    except tk.TclError:
        pass


def _open_box(
    parent: tk.Misc,
    title: str,
    prompt: str,
    on_submit: Callable[[str], None],
    initial_value: str,
    width: int,
) -> None:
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
        log_error(f"{title} box failed", exc=exc)
        _open = False
        return
    register(dialog)
    watch_shutdown(dialog)
    dialog.title(title)
    dialog.configure(bg="#FAFAFA")
    dialog.resizable(False, False)
    try:
        dialog.attributes("-topmost", True)
    except tk.TclError:
        pass
    dialog.geometry(geometry_on_monitor(width, 124, anchor="center"))
    font = tkfont.Font(family="Segoe UI", size=10)
    tk.Label(dialog, text=str(prompt or ""), font=font, bg="#FAFAFA", fg="#546E7A").pack(
        anchor="w", padx=12, pady=(10, 4)
    )
    entry = tk.Entry(dialog, font=font, width=max(24, width // 10))
    entry.insert(0, str(initial_value or ""))
    entry.pack(fill="x", padx=12, pady=(0, 10))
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
            try:
                on_submit(text)
            except Exception as exc:
                log_error(f"{title} submit failed", exc=exc)
        return "break"

    dialog.bind("<Escape>", lambda _event: (close(), "break")[1])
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
    # Ask once more a moment later so typing lands in the box.
    try:
        dialog.after(150, lambda: _focus(dialog, entry))
    except tk.TclError:
        pass
    log_info(f"{title} text box open")
