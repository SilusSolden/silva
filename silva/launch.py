"""Stream Deck / shortcut entry: start Silva, or show the window if it is already on."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CREATE_NEW_CONSOLE = 0x00000010


def console_python(executable: str | None = None) -> str:
    """pythonw has no window; Stream Deck / shortcuts need python.exe so the console shows."""
    exe = Path(executable or sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def _screen_on() -> bool:
    try:
        from silva.screen_link import enabled

        return enabled()
    except Exception:
        return False


def start_silva_process(extra_args: list[str] | None = None) -> None:
    """Start Silva. With her screen on, the black console starts hidden and the screen opens right
    away (showing "Starting…") so nothing else flashes up while she loads."""
    try:  # the Ultron protocol: a code file that doesn't load is put back from her last save before she starts
        from silva import ultron

        ultron.preflight()
    except Exception:
        pass
    flags = CREATE_NEW_CONSOLE if sys.platform == "win32" else 0
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    command = [console_python(), "-u", "-m", "silva", "--console"]
    if extra_args:
        command.extend(extra_args)
    startup = None
    screen = sys.platform == "win32" and _screen_on()
    if screen:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0  # SW_HIDE: the console exists (the Console button shows it) but stays out of sight
    subprocess.Popen(
        command,
        cwd=str(ROOT),
        env=env,
        creationflags=flags,
        close_fds=True,
        startupinfo=startup,
    )
    if screen:
        windowless = Path(console_python()).with_name("pythonw.exe")
        try:
            subprocess.Popen([str(windowless if windowless.is_file() else console_python()), "-m", "silva.gui.silva_screen", "--starting"],
                             cwd=str(ROOT), creationflags=0x08000000, close_fds=True)  # CREATE_NO_WINDOW
        except OSError:
            pass


def _raise_screen() -> bool:
    """Silva is already running with her screen: bring the screen forward."""
    import json
    import socket

    try:
        from silva.config import CONFIG_DIR

        info = json.loads((CONFIG_DIR / "silva_screen.json").read_text(encoding="utf-8"))
        from silva.instance import _process_alive

        if not _process_alive(int(info["pid"])):
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(json.dumps({"kind": "raise"}).encode(), ("127.0.0.1", int(info["port"])))
        sock.close()
        return True
    except Exception:
        return False


def launch_or_show() -> int:
    """Start Silva with a visible console, or restore the one that is already running."""
    from silva.instance import handoff_to_running, silva_is_running

    if silva_is_running() and _screen_on() and _raise_screen():
        return 0  # her screen came to the front
    if silva_is_running() and handoff_to_running():
        return 0  # the open window came to the front
    start_silva_process()  # nothing running, or a hidden copy was just closed
    return 0


def main() -> None:
    raise SystemExit(launch_or_show())


if __name__ == "__main__":
    main()
