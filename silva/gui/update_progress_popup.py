"""A progress bar window for live updates: 0% to 100%.

When Silva starts a live update, this small window pops up at the top of your
screen. It shows:
  - a big percentage (0% ... 100%)
  - a green bar that fills up
  - what she's doing right now ("Loading wake", "Refreshing Silva's memory", ...)

It reads ~/.silva/dev/update_progress.json, which the update writes as it goes.
When the update finishes it says "Update complete!" and closes by itself.
If something goes wrong it says so in red. You can drag it, or click X to hide it.

Runs as its own small program so it can never freeze or crash Silva:
    pythonw -m silva.gui.update_progress_popup

Built to be as light as possible (about 1% of one CPU core or less, no graphics card use):
  - draws the window once, then only changes the bar and text when they really change
  - updates 4 times a second, and reads the progress file only when it changed
  - runs at Windows' lowest priority on a single CPU core
  - no moving light / animation

Turn it off in ~/.silva/config.json:  "update_progress_popup": false
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

_POPUP: subprocess.Popen | None = None
_LAST_LAUNCH = {"at": 0.0}

BG = "#0d1117"
PANEL = "#111a12"
TRACK = "#1b2a1b"
GREEN = "#39ff14"
GREEN_MID = "#1fbf1f"
GREEN_DARK = "#0b3d0b"
TEXT = "#d7ffd0"
DIM = "#7fa87a"
RED = "#ff5a5a"
WIDTH, HEIGHT = 440, 150


# ---------------------------------------------------------------- starting it from Silva

def ensure_popup() -> None:
    """Start the progress window if it isn't already showing."""
    global _POPUP
    if sys.platform != "win32":
        return
    try:
        from silva.config import load_config, running_under_tests

        if running_under_tests() or not bool(load_config().get("update_progress_popup", True)):
            return
    except Exception:
        return
    if _POPUP is not None and _POPUP.poll() is None:
        return
    if time.time() - _LAST_LAUNCH["at"] < 3:
        return  # one window per update, even if progress is written quickly
    _LAST_LAUNCH["at"] = time.time()
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    root = Path(__file__).resolve().parents[2]
    try:
        _POPUP = subprocess.Popen(
            [exe, "-m", "silva.gui.update_progress_popup"],
            cwd=str(root),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        _POPUP = None


# ---------------------------------------------------------------- the window

def _read(progress_file: Path) -> dict:
    try:
        data = json.loads(progress_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


FRAME_MS = 250  # 4 small updates a second: smooth enough, and barely any CPU
CHECK_FILE_EVERY = 2  # look at the progress file every 2nd tick (twice a second)


def _go_easy_on_the_pc() -> None:
    """Lowest Windows priority, one CPU core. Tk draws with the CPU only, never the graphics card."""
    try:
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.GetCurrentProcess()
        kernel.SetPriorityClass(handle, 0x40)  # IDLE_PRIORITY_CLASS: only uses spare time
        kernel.SetProcessAffinityMask(handle, 1)  # stay on a single core
    except Exception:
        pass


class ProgressWindow:
    """Draws everything once, then only moves the bar and changes the text when needed."""

    def __init__(self, progress_file: Path):
        import tkinter as tk

        self.tk = tk
        self.file = progress_file
        self.shown = 0.0
        self.target = 0.0
        self.highest = 0.0
        self.step = "Starting the update"
        self.done = False
        self.error = ""
        self.done_at = 0.0
        self.started = time.time()
        self.last_change = time.time()
        self.last_mtime = 0.0
        self.ticks = 0
        self.drag = (0, 0)
        self._last_drawn: dict[str, object] = {}

        root = tk.Tk()
        self.root = root
        root.title("Updating Silva")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=GREEN_DARK)
        screen_w = root.winfo_screenwidth()
        root.geometry(f"{WIDTH}x{HEIGHT}+{(screen_w - WIDTH) // 2}+40")
        c = tk.Canvas(root, width=WIDTH, height=HEIGHT, bg=BG, highlightthickness=0, bd=0)
        self.canvas = c
        c.pack(fill="both", expand=True, padx=2, pady=2)
        c.bind("<ButtonPress-1>", self._start_drag)
        c.bind("<B1-Motion>", self._do_drag)
        c.bind("<ButtonRelease-1>", self._maybe_close)

        # Everything is drawn ONE time here.
        c.create_rectangle(1, 1, WIDTH - 3, HEIGHT - 3, outline=GREEN_DARK, width=3)
        self.border = c.create_rectangle(4, 4, WIDTH - 6, HEIGHT - 6, outline=GREEN_MID, width=1)
        self.title = c.create_text(20, 22, anchor="w", text="Updating Silva", fill=GREEN, font=("Segoe UI", 13, "bold"))
        c.create_text(WIDTH - 20, 22, anchor="e", text="\u2715", fill=DIM, font=("Segoe UI", 11))
        self.percent = c.create_text(WIDTH - 20, 62, anchor="e", text="0%", fill=TEXT, font=("Segoe UI", 22, "bold"))
        self.bar_box = (20, 82, WIDTH - 20, 104)
        x0, y0, x1, y1 = self.bar_box
        c.create_rectangle(x0, y0, x1, y1, fill=TRACK, outline=GREEN_DARK)
        self.bar = c.create_rectangle(x0 + 1, y0 + 1, x0 + 1, y1 - 1, fill=GREEN_MID, outline="")
        self.shine = c.create_rectangle(x0 + 1, y0 + 1, x0 + 1, y0 + 6, fill=GREEN, outline="")
        self.step_text = c.create_text(20, 62, anchor="w", text=self.step, fill=TEXT, font=("Segoe UI", 10))
        self.elapsed = c.create_text(20, 124, anchor="w", text="0s", fill=DIM, font=("Segoe UI", 9))
        self.note = c.create_text(WIDTH - 20, 124, anchor="e", text="Silva keeps running while she updates", fill=DIM, font=("Segoe UI", 9))

    # dragging the borderless window
    def _start_drag(self, event) -> None:
        self.drag = (event.x, event.y)

    def _do_drag(self, event) -> None:
        x = self.root.winfo_x() + event.x - self.drag[0]
        y = self.root.winfo_y() + event.y - self.drag[1]
        self.root.geometry(f"+{x}+{y}")

    def _maybe_close(self, event) -> None:
        if event.x > WIDTH - 34 and event.y < 30:  # the X in the corner
            self.root.destroy()

    def _poll(self) -> None:
        try:
            mtime = self.file.stat().st_mtime
        except OSError:
            return
        if mtime == self.last_mtime:
            return  # file unchanged: don't even open it
        self.last_mtime = mtime
        data = _read(self.file)
        if not data:
            return
        self.last_change = time.time()
        self.highest = max(self.highest, float(data.get("percent") or 0))  # never jump backwards
        self.target = self.highest
        if data.get("step"):
            self.step = str(data["step"])
        if data.get("error"):
            self.error = str(data["error"])
        if data.get("done") and not self.done:
            self.done = True
            self.done_at = time.time()
            if not self.error:
                self.target = 100.0

    def _set(self, key: str, item: int, **options) -> None:
        """Only touch the screen when something really changed."""
        if self._last_drawn.get(key) != options:
            self._last_drawn[key] = options
            self.canvas.itemconfigure(item, **options)

    def _draw(self) -> None:
        c = self.canvas
        color = RED if self.error else GREEN
        title = "Update stopped" if self.error else ("Update complete!" if self.done and self.shown >= 99.5 else "Updating Silva")
        self._set("title", self.title, text=title, fill=color)
        self._set("border", self.border, outline=RED if self.error else GREEN_MID)
        self._set("percent", self.percent, text=f"{int(round(self.shown))}%")
        step = self.error or self.step
        if not self.error and not self.done and time.time() - self.last_change > 45:
            step = f"{self.step} (still working...)"
        self._set("step", self.step_text, text=step[:46], fill=RED if self.error else TEXT)
        self._set("elapsed", self.elapsed, text=f"{int(time.time() - self.started)}s")
        if self.done:
            self._set("note", self.note, text="" if self.error else "Closing...")
        x0, y0, x1, y1 = self.bar_box
        fill_to = int(x0 + 1 + (x1 - x0 - 2) * max(0.0, min(100.0, self.shown)) / 100.0)
        if self._last_drawn.get("bar") != (fill_to, bool(self.error)):
            self._last_drawn["bar"] = (fill_to, bool(self.error))
            c.coords(self.bar, x0 + 1, y0 + 1, fill_to, y1 - 1)
            c.coords(self.shine, x0 + 1, y0 + 1, fill_to, y0 + 6)
            if self.error:
                c.itemconfigure(self.bar, fill=RED)
                c.itemconfigure(self.shine, fill="#ff8a8a")

    def _frame(self) -> None:
        try:
            self.ticks += 1
            if self.ticks % CHECK_FILE_EVERY == 0:
                self._poll()
            gap = self.target - self.shown
            if gap > 0:
                self.shown = min(self.target, self.shown + max(1.0, gap * 0.4))  # glide toward the real number
            elif not self.done and self.shown < 99:
                self.shown = min(self.shown + 0.1, self.highest + 4, 99)  # tiny creep so it never looks frozen
            self._draw()
            now = time.time()
            if self.done and (self.error and now - self.done_at > 10 or not self.error and self.shown >= 99.5 and now - self.done_at > 2.5):
                self.root.destroy()
                return
            if not self.done and now - self.last_change > 5 * 60:
                self.root.destroy()  # nothing happened for 5 minutes; don't sit on screen forever
                return
        except Exception:
            self.root.destroy()
            return
        self.root.after(FRAME_MS, self._frame)

    def run(self) -> None:
        self._poll()
        self.shown = min(self.target, 2.0)
        self._draw()
        self.root.after(FRAME_MS, self._frame)
        self.root.mainloop()


def main() -> None:
    from silva.dev.paths import PROGRESS_FILE

    _go_easy_on_the_pc()
    ProgressWindow(PROGRESS_FILE).run()


if __name__ == "__main__":
    main()
