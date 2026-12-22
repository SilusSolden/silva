"""After an update: restart Silva's small separate programs whose code changed, so they run the
new code too (no Silva restart). Each one comes back the way it was:
  - graph windows reopen on the same boards, where you left them
  - the home hub window reopens if it was open
  - live subtitles start again if they were on
  - the screen-light sync restarts if it was running
  - the stay-closed watchdog restarts with the new rules
  - Silva's main screen (sphere + projects) reopens with the new code
Programs that weren't running are left alone (they start with the new code next time).
"""

from __future__ import annotations

import time

from silva.logger import log_info


def _touches(rels: list[str], *prefixes: str) -> bool:
    return any(str(rel).replace("\\", "/").startswith(prefixes) for rel in rels)


def _graphs() -> str:
    from silva.commands import cost_board_handler as handler
    from silva.commands import cost_board_store as store

    open_now = list(store.open_windows())
    if not open_now:
        return ""
    store.send_window_command("*", "close")
    time.sleep(1.5)
    for name in open_now:
        if name:
            handler.launch_window(name)
    return f"{len(open_now)} graph window(s)"


def _home_hub() -> str:
    from silva.commands import home_handler

    proc = home_handler._PROC.get("p")
    if proc is None or proc.poll() is not None:
        return ""
    proc.terminate()
    try:
        proc.wait(3)
    except Exception:
        pass
    home_handler.open_window()
    return "home hub"


def _subtitles() -> str:
    from silva.commands import subtitles_handler

    if not subtitles_handler.running():
        return ""
    subtitles_handler.stop()
    time.sleep(1.5)
    subtitles_handler.start()
    return "subtitles"


def _screen_lights() -> str:
    from silva.lights import stay_on

    pid = stay_on._read_pid()
    if not (pid and stay_on._alive(pid) and stay_on._is_python(pid)):
        return ""
    stay_on.restart_background()
    return "screen-light sync"


def _watchdog() -> str:
    from silva import keep_alive

    try:
        pid = int(keep_alive.WATCHDOG_PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pid = 0
    if pid:
        try:
            from silva.instance import _process_alive

            if _process_alive(pid):
                import sys

                if sys.platform == "win32":
                    import ctypes

                    handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)
                    if handle:
                        ctypes.windll.kernel32.TerminateProcess(handle, 0)
                        ctypes.windll.kernel32.CloseHandle(handle)
                else:
                    import os
                    import signal

                    os.kill(pid, signal.SIGTERM)
                time.sleep(0.5)
        except Exception:
            pass
    keep_alive.WATCHDOG_PID_FILE.unlink(missing_ok=True)
    keep_alive.start_watchdog()
    return "watchdog"


def _silva_screen() -> str:
    from silva import screen_link

    if not screen_link.screen_running():
        return ""
    screen_link.restart()
    return "Silva's screen"


def restart_changed_helpers(rels: list[str]) -> list[str]:
    """Run after the code is loaded. Returns what was restarted (for the log)."""
    jobs = []
    if _touches(rels, "gui/cost_board", "commands/cost_board", "commands/board_"):
        jobs.append(_graphs)
    if _touches(rels, "gui/home_hub", "home/", "commands/home_handler"):
        jobs.append(_home_hub)
    if _touches(rels, "subtitles/", "commands/subtitles_handler", "stt_offline"):
        jobs.append(_subtitles)
    if _touches(rels, "lights/"):
        jobs.append(_screen_lights)
    if _touches(rels, "gui/silva_screen", "gui/screen_sphere", "projects/", "knowledge/", "memory/"):
        jobs.append(_silva_screen)
    if _touches(rels, "keep_alive", "instance"):
        jobs.append(_watchdog)
    done = []
    for job in jobs:
        try:
            what = job()
            if what:
                done.append(what)
        except Exception as exc:
            log_info(f"After-update restart of {job.__name__.strip('_')} skipped: {exc}")
    if done:
        log_info("Restarted with the new code (no Silva restart): " + ", ".join(done))
    return done
