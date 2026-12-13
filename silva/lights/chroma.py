"""Chroma sync matches each strip to its saved screen.

Refresh reloads that sync and looks for the strips again.
"""

from __future__ import annotations

import socket
import subprocess
import threading

_CHROMA_PORT = 13331

_LOCK = threading.Lock()
_ENABLED = False
_STATUS = ""


def sync_enabled() -> bool:
    with _LOCK:
        return _ENABLED


def status() -> str:
    with _LOCK:
        return _STATUS


def set_sync(on: bool) -> None:
    global _ENABLED, _STATUS
    enabled = bool(on)
    with _LOCK:
        _ENABLED = enabled
        _STATUS = "Chroma sync is on. Matching each strip to its saved screen." if enabled else ""
    try:
        from silva.lights.match import remember_chroma

        remember_chroma(enabled)
        if enabled:
            from silva.lights.match import match_saved_screens

            threading.Thread(target=match_saved_screens, name="silva-chroma-match", daemon=True).start()
    except Exception:
        pass


def load_saved() -> None:
    """Use the chroma switch that was saved, including after Silva closes."""
    global _ENABLED, _STATUS
    try:
        from silva.lights.match import chroma_saved

        enabled = chroma_saved()
    except Exception:
        enabled = True
    with _LOCK:
        _ENABLED = enabled
        if enabled and not _STATUS:
            _STATUS = "Chroma sync is on. Matching each strip to its saved screen."


def note_started() -> None:
    global _STATUS
    with _LOCK:
        if _ENABLED:
            _STATUS = "Syncing…"


def note_result(found: int) -> None:
    global _STATUS
    count = max(0, int(found))
    with _LOCK:
        if not _ENABLED:
            return
        if count > 1:
            _STATUS = f"Chroma sync is sending to {count} separate strips."
        elif count == 1:
            _STATUS = "Chroma sync is sending to 1 strip. The other strip is not listed yet."
        else:
            _STATUS = "Chroma sync is on, but neither strip was listed."


def chroma_failure_message(monster_open: bool, port_open: bool, http_status: int | None) -> str:
    """Why the Monster Chroma RGB link did not take Silva. Empty when it did."""
    if not monster_open:
        return "Monster Smart Lighting is not open, so there is no Chroma RGB link to join."
    if not port_open:
        return "Monster Smart Lighting is open, but Chroma RGB is not accepting a connection."
    if http_status != 101:
        return "Chroma RGB refused Silva's connection. The strips stay with the Monster app."
    return ""


def _monster_open() -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Monster Smart Lighting.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "Monster Smart Lighting" in (result.stdout or "")


def _chroma_status() -> tuple[bool, int | None]:
    sock = socket.socket()
    sock.settimeout(1.0)
    try:
        sock.connect(("127.0.0.1", _CHROMA_PORT))
    except OSError:
        return False, None
    try:
        sock.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
        line = sock.recv(80).decode("latin1", errors="replace").split("\r\n", 1)[0]
    except OSError:
        return True, None
    finally:
        sock.close()
    parts = line.split()
    if len(parts) < 2 or not parts[1].isdigit():
        return True, None
    return True, int(parts[1])


def chroma_link_error() -> str:
    """The Chroma RGB result for this refresh. Empty when the link accepted Silva."""
    monster = _monster_open()
    port_open, status = _chroma_status() if monster else (False, None)
    return chroma_failure_message(monster, port_open, status)


def colorref(color: str) -> int:
    """COLORREF is 0x00BBGGRR. One solid color, not a segment frame."""
    text = str(color or "").lstrip("#")
    if len(text) != 6:
        return 0
    try:
        red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return 0
    return (blue << 16) | (green << 8) | red


def send_color(color: str) -> str:
    """Each strip gets its color on its own command. This does not load a broadcast DLL.

    Loading that DLL and calling it in this process access-violates and exits Silva.
    """
    del color
    return ""


def reset_for_tests() -> None:
    global _ENABLED, _STATUS
    with _LOCK:
        _ENABLED = False
        _STATUS = ""
