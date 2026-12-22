"""The error banner: a red warning triangle with an exclamation mark and the word ERROR beside it, inside a
red box, near the top of the screen. It flashes a few times, stays a moment, and closes by itself.
Light: one small window, one canvas, a handful of timers; nothing runs once it's closed."""

from __future__ import annotations

import threading
import time
import tkinter as tk

RED, DARK, WHITE = "#FF3B30", "#1A0B0B", "#FFFFFF"
W, H = 420, 96
_open: dict = {"win": None}


def _draw(canvas: tk.Canvas, detail: str) -> None:
    canvas.create_rectangle(4, 4, W - 4, H - 4, outline=RED, width=3)
    canvas.create_polygon(20, 78, 56, 16, 92, 78, fill=RED, outline=RED, width=2, joinstyle="round", tags="sign")
    canvas.create_text(56, 58, text="!", fill=WHITE, font=("Segoe UI", 30, "bold"), tags="sign")
    canvas.create_text(110, 38, text="ERROR", anchor="w", fill=RED, font=("Segoe UI", 26, "bold"), tags="sign")
    if detail:
        canvas.create_text(112, 70, text=detail[:52], anchor="w", fill=WHITE, font=("Segoe UI", 10))


def _show_on(parent: tk.Misc, detail: str, flashes: int, stay: float) -> None:
    old = _open.get("win")
    if old is not None:
        try:
            old.destroy()
        except tk.TclError:
            pass
    win = tk.Toplevel(parent)
    _open["win"] = win
    win.overrideredirect(True)
    try:
        win.attributes("-topmost", True)
    except tk.TclError:
        pass
    win.configure(bg=DARK)
    try:
        from silva.gui.monitors import preferred_monitor

        mon = preferred_monitor()
        x, y = mon.left + (mon.right - mon.left - W) // 2, mon.top + 40
    except Exception:
        x, y = 200, 40
    win.geometry(f"{W}x{H}+{x}+{y}")
    canvas = tk.Canvas(win, width=W, height=H, bg=DARK, highlightthickness=0)
    canvas.pack()
    _draw(canvas, detail)

    def flash(n: int) -> None:
        try:
            if n <= 0:
                canvas.itemconfigure("sign", state="normal")
                win.after(int(stay * 1000), close)
                return
            hidden = n % 2 == 0
            canvas.itemconfigure("sign", state="hidden" if hidden else "normal")
            win.after(260, lambda: flash(n - 1))
        except tk.TclError:
            pass

    def close() -> None:
        try:
            win.destroy()
        except tk.TclError:
            pass
        if _open.get("win") is win:
            _open["win"] = None

    flash(flashes * 2)


def show(detail: str = "", *, flashes: int = 4, stay: float = 3.5) -> bool:
    """Show the banner (from any thread). False if her screen host isn't running."""
    try:
        from silva.gui.display_host import host_root

        root = host_root()
    except Exception:
        root = None
    if root is None:
        return False
    try:
        root.after(0, lambda: _show_on(root, detail, flashes, stay))
        return True
    except (tk.TclError, RuntimeError):
        return False


def alert(assistant, spoken: str, detail: str = "", *, wait: bool = True) -> None:
    """Flash the banner first, then say what went wrong. wait=False returns at once (speaks from a helper thread)."""
    shown = show(detail)
    try:  # an error is said in full, even if she learned to keep answers short
        from silva.conversation.crosschat_memory import keep_whole

        keep_whole(spoken)
    except Exception:
        pass

    def speak() -> None:
        if shown:
            time.sleep(2.2)  # 4 flashes, then the words
        if assistant is not None and spoken:
            try:
                assistant.say(spoken, interruptible=True)
            except TypeError:
                assistant.say(spoken)
            except Exception:
                pass

    if wait:
        speak()
    else:
        threading.Thread(target=speak, name="silva-error-say", daemon=True).start()
