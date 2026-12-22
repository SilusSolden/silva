"""Typing in Silva's console without her talking over you or scrambling the line.

While you're typing in the console:
  - what Silva says is printed ABOVE your line, and your half-typed line is put
    back underneath, so it is never overwritten or erased
  - she holds her voice until you press Enter, clear the line, or stop typing
    for a few seconds (then she says it, unless you already typed something new)

Keys: Enter sends, Backspace deletes (hold it to keep erasing, even on long lines that
wrap onto more rows), Ctrl+Backspace erases a word, Esc clears the line, Ctrl+V pastes.
Works on Windows consoles. Anywhere else it falls back to normal line input.

Turn it off in ~/.silva/config.json:  "hold_voice_while_typing": false
"""

from __future__ import annotations

import sys
import threading
import time

PROMPT = "> "
IDLE_SECONDS = 6.0  # stopped typing this long (with text still on the line) = okay to talk again
MAX_HOLD_SECONDS = 90.0  # never hold her voice longer than this


class _State:
    """Shared across live updates (kept on the sys module, so a reload doesn't lose it)."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.buffer: list[str] = []
        self.line_shown = False
        self.last_key = 0.0
        self.submitted = 0  # counts lines you've sent
        self.active = False  # the key reader is running
        self.update_at = 0.0  # last time a live update wrote progress (0 = no update running)
        self.drawn_text = ""  # what's currently drawn after the prompt
        self.start = None  # (column, row) where your line starts on screen


def _state() -> _State:
    state = getattr(sys, "_silva_typing_state", None)
    if state is None:
        state = _State()
        sys._silva_typing_state = state  # type: ignore[attr-defined]
    for name, value in (("drawn_text", ""), ("update_at", 0.0), ("start", None), ("held", None)):
        if not hasattr(state, name):  # made by an older version before a live update
            setattr(state, name, value)
    return state


def is_typing() -> bool:
    """True while there's text on your line and you typed recently."""
    s = _state()
    return bool(s.active and s.buffer and time.time() - s.last_key < IDLE_SECONDS)


def lines_sent() -> int:
    return _state().submitted


UPDATE_QUIET_SECONDS = 180.0  # safety: if an update stops writing progress, she talks again after this


def mark_update_progress(done: bool) -> None:
    """Called by the live update. While the progress bar is up, Silva stays quiet and the
    console only shows "Updating Silva...": anything else printed meanwhile is held back and
    shown after the update says it has finished."""
    s = _state()
    s.update_at = 0.0 if done else time.time()
    if done:
        # safety: if nothing releases the held lines, show them a few seconds after 100%
        threading.Timer(4.0, release_held_output).start()


def _hold_line(data: str) -> bool:
    """True when this console text was held back because an update is running."""
    s = _state()
    if not update_running():
        return False
    if s.held is None:
        s.held = []
    if len(s.held) < 300:
        s.held.append(str(data))
    return True


def release_held_output() -> None:
    """Show what was printed during the update (after the 'finished' line)."""
    s = _state()
    with s.lock:
        held, s.held = (s.held or []), []
    if held:
        try:
            out = sys.stdout
            raw = getattr(out, "_raw", out)
            raw.write("".join(held))
            raw.flush()
        except Exception:
            pass


def update_running() -> bool:
    started = _state().update_at
    return bool(started and time.time() - started < UPDATE_QUIET_SECONDS)


def wait_until_not_typing(*, max_wait: float = MAX_HOLD_SECONDS) -> bool:
    """Hold speech while you type. Returns False if you sent a new line meanwhile
    (then the old line is not spoken; it's still on screen).

    Also returns False while a live update is running: the line is printed but not spoken."""
    if update_running():
        try:
            from silva.logger import log_info

            log_info("Quiet during the update (printed, not spoken).")
        except Exception:
            pass
        return False
    try:
        from silva.config import load_config

        if not bool(load_config().get("hold_voice_while_typing", True)):
            return True
    except Exception:
        pass
    if not is_typing():
        return True
    before = lines_sent()
    start = time.time()
    while is_typing() and time.time() - start < max_wait:
        time.sleep(0.15)
    return lines_sent() == before


# ---------------------------------------------------------------- keeping your line on screen

class _Console:
    """Windows console cursor control, so a long line that wraps onto several rows
    can still be erased and redrawn (plain backspace can't go back up a row)."""

    def __init__(self) -> None:
        self.ok = False
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            class _COORD(ctypes.Structure):
                _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

            class _RECT(ctypes.Structure):
                _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]

            class _INFO(ctypes.Structure):
                _fields_ = [("dwSize", _COORD), ("dwCursorPosition", _COORD), ("wAttributes", wintypes.WORD),
                            ("srWindow", _RECT), ("dwMaximumWindowSize", _COORD)]

            self._ct, self._COORD, self._INFO = ctypes, _COORD, _INFO
            self._k = ctypes.windll.kernel32
            self._h = self._k.GetStdHandle(-11)
            info = _INFO()
            self.ok = bool(self._k.GetConsoleScreenBufferInfo(self._h, ctypes.byref(info)))
        except Exception:
            self.ok = False

    def where(self) -> tuple[int, int, int]:
        info = self._INFO()
        self._k.GetConsoleScreenBufferInfo(self._h, self._ct.byref(info))
        return info.dwCursorPosition.X, info.dwCursorPosition.Y, max(1, info.dwSize.X)

    def go(self, x: int, y: int) -> None:
        self._k.SetConsoleCursorPosition(self._h, self._COORD(max(0, x), max(0, y)))


_CONSOLE: _Console | None = None


def _console() -> _Console:
    global _CONSOLE
    if _CONSOLE is None:
        _CONSOLE = _Console()
    return _CONSOLE


def _track_start(raw) -> None:
    """Keep the remembered start of your line right after text was written.

    We remember where the line STARTED instead of working backwards from the cursor:
    when a line exactly fills a row, Windows leaves the cursor on the last column
    (a "pending wrap"), which made the old math one spot off and scrambled the screen.
    If the window scrolled up while writing, the start moves up with it.
    """
    s = _state()
    con = _console()
    if not con.ok or s.start is None:
        return
    raw.flush()
    try:
        x, y, width = con.where()
    except Exception:
        return
    x0, y0 = s.start
    cells = x0 + len(PROMPT) + len(s.drawn_text)
    expected_y = y0 + cells // width
    if cells and cells % width == 0 and x == width - 1:
        expected_y -= 1  # pending wrap: still on the last column of the row
    shift = expected_y - y
    if shift > 0:
        s.start = (x0, max(0, y0 - shift))


def _erase_line(raw) -> None:
    """Remove your typed line from the screen, even if it wrapped onto several rows."""
    s = _state()
    if not s.line_shown:
        return
    drawn = len(PROMPT) + len(s.drawn_text)
    con = _console()
    raw.flush()
    if con.ok and s.start is not None:
        try:
            sx, sy = s.start
            con.go(sx, sy)
            raw.write(" " * drawn)
            raw.flush()
            con.go(sx, sy)
            s.line_shown = False
            s.drawn_text = ""
            s.start = None
            return
        except Exception:
            pass
    raw.write("\r" + " " * drawn + "\r")
    s.line_shown = False
    s.drawn_text = ""
    s.start = None


def _draw_line(raw) -> None:
    s = _state()
    s.drawn_text = "".join(s.buffer)
    con = _console()
    s.start = None
    if con.ok:
        raw.flush()
        try:
            x, y, _width = con.where()
            s.start = (x, y)
        except Exception:
            s.start = None
    raw.write(PROMPT + s.drawn_text)
    s.line_shown = True
    raw.flush()
    _track_start(raw)


def _redraw(raw) -> None:
    _erase_line(raw)
    if _state().buffer:
        _draw_line(raw)
    raw.flush()


class _GuardedStream:
    """Wraps the console so anything printed goes above your half-typed line."""

    def __init__(self, raw) -> None:
        self._raw = raw
        self._at_line_start = True

    def write(self, data):
        if not data:
            return 0
        s = _state()
        if _hold_line(data):  # quiet console during an update: only "Updating Silva..." shows
            return len(data)
        with s.lock:
            if s.line_shown:
                _erase_line(self._raw)
            count = self._raw.write(data)
            self._at_line_start = str(data).endswith("\n")
            if s.buffer and self._at_line_start:
                _draw_line(self._raw)
            return count

    def flush(self):
        try:
            return self._raw.flush()
        except Exception:
            return None

    def __getattr__(self, name):
        return getattr(self._raw, name)


def install_guard() -> None:
    if not isinstance(sys.stdout, _GuardedStream) and sys.stdout is not None:
        sys.stdout = _GuardedStream(sys.stdout)
    if not isinstance(sys.stderr, _GuardedStream) and sys.stderr is not None:
        sys.stderr = _GuardedStream(sys.stderr)


def _raw_out():
    out = sys.stdout
    return out._raw if isinstance(out, _GuardedStream) else out


# ---------------------------------------------------------------- reading keys

def can_read_keys() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import msvcrt  # noqa: F401

        return bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        return False


def read_line() -> str:
    """Read one typed line key by key (Windows console). Raises EOFError on Ctrl+Z."""
    import msvcrt

    s = _state()
    s.active = True
    raw = _raw_out()
    while True:
        key = msvcrt.getwch()
        with s.lock:
            if key in ("\x00", "\xe0"):  # arrow / function keys: ignore
                msvcrt.getwch()
                continue
            if key == "\x03":
                raise KeyboardInterrupt
            if key == "\x1a":
                raise EOFError
            if key in ("\r", "\n"):
                line = "".join(s.buffer)
                if not s.line_shown:
                    _draw_line(raw)
                raw.write("\n")
                raw.flush()
                s.buffer.clear()
                s.line_shown = False
                s.submitted += 1
                s.last_key = time.time()
                return line + "\n"
            s.last_key = time.time()
            if key == "\x08":  # Backspace (hold it down to keep erasing, even back up wrapped rows)
                if s.buffer:
                    s.buffer.pop()
                    if s.line_shown and _console().ok:
                        _redraw(raw)
                    elif s.line_shown:
                        raw.write("\b \b")
                        s.drawn_text = s.drawn_text[:-1]
                        if not s.buffer:
                            _erase_line(raw)
                raw.flush()
                continue
            if key == "\x7f":  # Ctrl+Backspace: erase the last word
                while s.buffer and s.buffer[-1] == " ":
                    s.buffer.pop()
                while s.buffer and s.buffer[-1] != " ":
                    s.buffer.pop()
                _redraw(raw)
                continue
            if key == "\x1b":  # Esc clears the line
                _erase_line(raw)
                s.buffer.clear()
                raw.flush()
                continue
            if key == "\t":
                key = " "
            if not key.isprintable():
                continue
            if not s.line_shown:
                _draw_line(raw)
            s.buffer.append(key)
            s.drawn_text += key
            raw.write(key)
            raw.flush()
            _track_start(raw)
