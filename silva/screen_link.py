"""Silva's main screen (silva/gui/silva_screen.py) in place of the black console window.

Silva starts the screen as its own small program and talks to it over this PC only (127.0.0.1):
  Silva -> screen:  what she heard, what she said, her state (listening / speaking / asleep),
                    mic and voice level (so the sphere moves with the sound), "show project X".
  screen -> Silva:  lines you type, buttons (update, show console, exit). Each message carries a
                    secret token written in ~/.silva, so no other program can type into Silva.
The console stays hidden while the screen is up and comes back if the screen closes or fails.
Settings: "silva_screen" (true/false), "silva_screen_hides_console" (true/false).
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

SCREEN_FILE = CONFIG_DIR / "silva_screen.json"   # written by the screen: {"pid", "port"}
LINK_FILE = CONFIG_DIR / "silva_screen.link"     # written by Silva: {"pid", "port", "token"}
_S: dict = {"proc": None, "sock": None, "out": None, "assistant": None, "token": "", "port": 0,
            "screen_port": 0, "checked": 0.0, "state": "", "sent": {}, "started": False, "stopping": False}
_LOCK = threading.Lock()


def enabled() -> bool:
    """On by default on Windows (where the console it replaces lives)."""
    return bool(load_config().get("silva_screen", sys.platform == "win32"))


def screen_running() -> bool:
    proc = _S.get("proc")
    if proc is not None and proc.poll() is None:
        return True
    adopted = _S.get("adopted")
    return bool(adopted and _pid_alive(adopted))


def _pid_alive(pid: int) -> bool:
    try:
        from silva.instance import _process_alive

        return _process_alive(int(pid))
    except Exception:
        return False


def _adopt() -> bool:
    """The starter opened the screen before Silva finished loading: use that one instead of a second."""
    try:
        info = json.loads(SCREEN_FILE.read_text(encoding="utf-8"))
        pid = int(info.get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return False
    if not pid or not _pid_alive(pid):
        return False
    try:
        from silva.instance import _image_name

        name = _image_name(pid)
        if name and not name.startswith("python"):
            return False
    except Exception:
        pass
    _S["adopted"] = pid
    _S["checked"] = 0.0
    send("hello")
    log_info(f"Silva screen was already open (process {pid}); using it.")
    return True


def _screen_port() -> int:
    now = time.time()
    if now - _S["checked"] > 1.0:
        _S["checked"] = now
        try:
            info = json.loads(SCREEN_FILE.read_text(encoding="utf-8"))
            _S["screen_port"] = int(info.get("port") or 0)
        except (OSError, ValueError, TypeError):
            _S["screen_port"] = 0
    return _S["screen_port"]


def send(kind: str, **data) -> None:
    """Tell the screen something. Does nothing (and costs nothing) when the screen isn't open."""
    port = _screen_port() if _S["started"] else 0
    if not port:
        return
    try:
        if _S["out"] is None:
            _S["out"] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        payload = json.dumps({"kind": kind, **data})[:60000].encode("utf-8")
        _S["out"].sendto(payload, ("127.0.0.1", port))
    except OSError:
        pass


def _mic_line() -> float:
    """Silva's "this is speech" line (same one the audio panel shows), checked every 2 seconds."""
    now = time.time()
    if now - _S.get("line_at", 0.0) > 2.0:
        _S["line_at"] = now
        try:
            from silva import mic_levels

            _S["line"] = float(mic_levels.threshold())
        except Exception:
            _S["line"] = 300.0
    return max(40.0, _S.get("line", 300.0))


def level(kind: str, value: float) -> None:
    """Mic ("in") or voice ("out") loudness for the sphere, at most 15 times a second.
    Mic sound under the speech line (a fan, the room) counts as 0, so the sphere stays still."""
    if not _S["started"]:
        return
    if kind == "in":
        line = _mic_line()
        rms = float(value) * 32768.0
        value = 0.0 if rms < line * 1.3 else min(1.0, (rms - line) / (line * 25.0) + 0.08)
    else:
        value = min(1.0, float(value) * 3.0)
    if value <= 0.0 and _S["sent"].get(kind + "_zero"):
        return  # already told the screen it's quiet
    now = time.time()
    if value > 0 and now - _S["sent"].get(kind, 0.0) < 0.066:
        return
    _S["sent"][kind] = now
    _S["sent"][kind + "_zero"] = value <= 0.0
    send("level", which=kind, value=round(value, 3))


def show_project(slug: str = "", view: str = "overview") -> None:
    send("project", slug=slug, view=view)


def reload_projects() -> None:
    send("reload")


# ---------------------------------------------------------------- printed lines -> screen

class _Tee:
    _silva_screen_tee = True

    def __init__(self, raw) -> None:
        self._raw = raw
        self._part = ""

    def write(self, data):
        count = self._raw.write(data)
        try:
            self._part += str(data)
            while "\n" in self._part:
                line, self._part = self._part.split("\n", 1)
                _forward_line(line.strip())
            if len(self._part) > 4000:
                self._part = ""
        except Exception:
            pass
        return count

    def flush(self):
        try:
            return self._raw.flush()
        except Exception:
            return None

    def __getattr__(self, name):
        return getattr(self._raw, name)


def _forward_line(line: str) -> None:
    if not line or not _S["started"]:
        return
    if line.startswith("Silva:"):
        send("reply", text=line[6:].strip())
    elif line.startswith("You:"):
        send("heard", text=line[4:].strip())
    elif line.lower().startswith(("error", "traceback")):
        send("note", text=line[:300], bad=True)
    else:
        send("note", text=line[:300])


def _install_tee() -> None:
    out = sys.stdout
    if out is None or getattr(out, "_silva_screen_tee", False):
        return
    probe = out
    for _ in range(4):  # already wrapped further down (after a live update)?
        probe = getattr(probe, "_raw", None)
        if probe is None:
            break
        if getattr(probe, "_silva_screen_tee", False):
            return
    sys.stdout = _Tee(out)


# ---------------------------------------------------------------- screen -> Silva

def _listen() -> None:
    sock = _S["sock"]
    while not _S["stopping"]:
        try:
            raw, addr = sock.recvfrom(65536)
        except OSError:
            break
        if addr[0] != "127.0.0.1":
            continue
        try:
            msg = json.loads(raw.decode("utf-8"))
        except ValueError:
            continue
        if not isinstance(msg, dict) or not secrets.compare_digest(str(msg.get("token") or ""), _S["token"]):
            continue
        try:
            _handle(msg)
        except Exception as exc:
            log_info(f"Silva screen message failed: {exc}")


def _type(text: str) -> None:
    assistant = _S.get("assistant")
    text = str(text or "").strip()[:500]
    if assistant is None or not text:
        return
    submit = getattr(assistant, "_submit_typed_terminal_command", None)
    if submit is not None:
        submit(text)


def _handle(msg: dict) -> None:
    kind = msg.get("kind")
    if kind == "typed":
        _type(msg.get("text", ""))
    elif kind == "ready":
        pid = int(msg.get("pid") or 0)
        proc = _S.get("proc")
        if pid and (proc is None or proc.poll() is not None or proc.pid != pid) and _S.get("adopted") != pid:
            _adopt()
        if bool(load_config().get("silva_screen_hides_console", True)):
            from silva.gui.background_mode import hide_console

            hide_console()
        send("state", state=_S["state"] or "idle")
    elif kind == "console":
        from silva.gui.background_mode import show_console_front

        show_console_front()
    elif kind == "exit":
        _type("exit")


# ---------------------------------------------------------------- start / watch

def _state(assistant) -> str:
    if getattr(assistant, "_asleep", False):
        return "asleep"
    if getattr(assistant, "_speaking", False):
        return "speaking"
    try:
        from silva.media.devices import is_capture_active

        if is_capture_active():
            return "listening"
    except Exception:
        pass
    return "thinking" if getattr(assistant, "_busy", False) else "idle"


def _watch() -> None:
    failures = 0
    while not _S["stopping"]:
        time.sleep(0.1)  # listening / speaking shows on the screen within a tenth of a second
        assistant = _S.get("assistant")
        if assistant is not None:
            state = _state(assistant)
            if state != _S["state"]:
                _S["state"] = state
                send("state", state=state)
        adopted = _S.get("adopted")
        if adopted and not _pid_alive(adopted):
            _S["adopted"] = None
            try:
                from silva.gui.background_mode import show_console

                show_console()
            except Exception:
                pass
            if failures < 1 and not _S["stopping"]:
                failures += 1
                log_info("Silva screen stopped unexpectedly; starting it once more")
                _launch()
        proc = _S.get("proc")
        if proc is not None and proc.poll() is not None:
            code = proc.returncode
            _S["proc"] = None
            if _adopt():  # it stepped aside for a screen that was already open (the starter's)
                continue
            try:
                from silva.gui.background_mode import show_console

                show_console()
            except Exception:
                pass
            if code not in (0, None) and failures < 1 and not _S["stopping"]:
                failures += 1
                log_info(f"Silva screen stopped unexpectedly (code {code}); starting it once more")
                _launch()
            else:
                log_info("Silva screen closed; the console is back")


def _launch() -> None:
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    root = str(Path(__file__).resolve().parents[1])
    try:
        _S["proc"] = subprocess.Popen([exe, "-m", "silva.gui.silva_screen", "--silva-pid", str(os.getpid())], cwd=root,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        log_info(f"Silva screen did not open: {exc}")


def start(assistant=None) -> bool:
    """Open the screen (once). Safe to call again after an update."""
    with _LOCK:
        if assistant is not None:
            _S["assistant"] = assistant
        if not enabled():
            return False
        if screen_running():
            return True
        try:  # only the Silva that's really running opens the screen (not a copy that's about to step aside)
            from silva.instance import _read_lock_pid

            owner = _read_lock_pid()
            if owner and owner != os.getpid():
                return False
        except Exception:
            pass
        if _S["sock"] is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", 0))
            _S["sock"], _S["port"], _S["token"] = sock, sock.getsockname()[1], secrets.token_hex(16)
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            LINK_FILE.write_text(json.dumps({"pid": os.getpid(), "port": _S["port"], "token": _S["token"]}), encoding="utf-8")
            threading.Thread(target=_listen, name="silva-screen-in", daemon=True).start()
            threading.Thread(target=_watch, name="silva-screen-watch", daemon=True).start()
        _S["started"] = True
        _install_tee()
        if not _adopt():
            _launch()
        try:  # once: point the desktop shortcut at Silva.pyw so no console flashes at start
            from silva.desktop_shortcut import fix_in_background

            fix_in_background()
        except Exception:
            pass
        return True


def reopen() -> bool:
    """"show your screen": bring it back (or start it if it was closed)."""
    if screen_running():
        send("raise")
        return True
    return start(_S.get("assistant"))


def restart() -> None:
    """After an update to the screen's code: close it and open the new one where it was."""
    proc = _S.get("proc")
    adopted = _S.get("adopted")
    if adopted and _pid_alive(adopted):
        _S["adopted"] = None  # so the watcher doesn't treat this as a crash
        _end_pid(adopted)
        _launch()
        return
    if proc is None or proc.poll() is not None:
        return
    _S["proc"] = None  # so the watcher doesn't treat this as a crash
    proc.terminate()
    try:
        proc.wait(3)
    except Exception:
        pass
    _launch()


def _end_pid(pid: int) -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x0001 | 0x00100000, False, int(pid))
            if handle:
                ctypes.windll.kernel32.TerminateProcess(handle, 0)
                ctypes.windll.kernel32.WaitForSingleObject(handle, 3000)
                ctypes.windll.kernel32.CloseHandle(handle)
        else:
            import signal

            os.kill(int(pid), signal.SIGTERM)
    except Exception:
        pass


def stop() -> None:
    _S["stopping"] = True
    proc = _S.get("proc")
    if proc is not None and proc.poll() is None:
        proc.terminate()
