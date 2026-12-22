"""Stay-active watchdog: when Silva closes, she STAYS closed until you open her again.

A small detached watcher keeps an eye on the Silva process. When it ends:
  - closed by you (window X, Ctrl+C, Task Manager, "goodbye", shutting down): stays closed
  - an error: stays closed, so the log can be read
  - a real crash (Windows reports a crash code, like an access violation): stays closed too,
    unless you turn on "keep_alive_restart_after_crash": true in config.json. Even then it
    restarts at most once every 10 minutes, so it can never loop.
Before this, any stop during sleep that didn't leave a "closed on purpose" flag (closing the
window doesn't always get to write it) restarted Silva every 20 seconds.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

KEEP_DIR = CONFIG_DIR / "keep_alive"
HEARTBEAT_FILE = KEEP_DIR / "heartbeat.txt"
STOP_FILE = KEEP_DIR / "stop.flag"
SLEEP_FILE = KEEP_DIR / "sleep.flag"
WATCHDOG_PID_FILE = KEEP_DIR / "watchdog.pid"
RESTART_FILE = KEEP_DIR / "last_restart.txt"
ERROR_LOG_FILE: Path | None = None

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

_handler_ref = None


def configure_paths(root: Path) -> None:
    """Point keep-alive files at a folder (tests)."""
    global KEEP_DIR, HEARTBEAT_FILE, STOP_FILE, SLEEP_FILE, WATCHDOG_PID_FILE, RESTART_FILE, ERROR_LOG_FILE
    KEEP_DIR = Path(root)
    HEARTBEAT_FILE = KEEP_DIR / "heartbeat.txt"
    STOP_FILE = KEEP_DIR / "stop.flag"
    SLEEP_FILE = KEEP_DIR / "sleep.flag"
    WATCHDOG_PID_FILE = KEEP_DIR / "watchdog.pid"
    RESTART_FILE = KEEP_DIR / "last_restart.txt"
    ERROR_LOG_FILE = None


def keep_alive_enabled() -> bool:
    if os.environ.get("SILVA_KEEP_ALIVE", "1").strip().lower() in {"0", "false", "no"}:
        return False
    if "unittest" in sys.modules:
        return False
    return bool(load_config().get("keep_alive_enabled", True))


def _ensure_dir() -> None:
    KEEP_DIR.mkdir(parents=True, exist_ok=True)


def _write(path: Path, text: str) -> None:
    _ensure_dir()
    path.write_text(text, encoding="utf-8")


def beat(*, pid: int | None = None) -> None:
    _write(HEARTBEAT_FILE, f"{int(pid or os.getpid())}:{time.time():.0f}")


def mark_running() -> None:
    try:
        STOP_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    beat()


def mark_sleep_active() -> None:
    _write(SLEEP_FILE, "1")
    beat()


def clear_sleep_active() -> None:
    try:
        SLEEP_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def mark_clean_stop() -> None:
    """Window close or a spoken close. The watchdog must not open Silva again."""
    _ensure_dir()
    with STOP_FILE.open("w", encoding="utf-8") as handle:
        handle.write("1")
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            pass
    clear_sleep_active()
    try:
        from silva.crash_record import record_clean_exit

        record_clean_exit()
    except Exception:
        pass


def _error_log_path() -> Path | None:
    if ERROR_LOG_FILE is not None:
        return ERROR_LOG_FILE
    try:
        from silva.logger import LOG_FILE

        return LOG_FILE
    except Exception:
        return None


def recent_exit_was_error() -> bool:
    """True when this session logged an error or a native fault. Do not pop the window back up."""
    path = _error_log_path()
    if path is not None and path.is_file():
        try:
            text = path.read_bytes()[-65536:].decode("utf-8", errors="ignore")
        except OSError:
            text = ""
        marker = text.rfind("Silva started")
        if marker >= 0:
            text = text[marker:]
        lowered = text.lower()
        if (
            " error:" in lowered
            or "\nerror:" in lowered
            or lowered.startswith("error:")
            or "traceback (most recent call last)" in lowered
            or "access violation" in lowered
            or "closed with a windows" in lowered
        ):
            return True
    if ERROR_LOG_FILE is not None or ("unittest" in sys.modules and ERROR_LOG_FILE is None):
        return False
    try:
        from silva.dev.log_spill import FAULT_FILE

        if not FAULT_FILE.is_file() or FAULT_FILE.stat().st_size <= 0:
            return False
        if time.time() - FAULT_FILE.stat().st_mtime > 30:
            return False
        fault = FAULT_FILE.read_bytes()[-4000:].decode("utf-8", errors="ignore").lower()
        return "access violation" in fault or "fatal python error" in fault
    except Exception:
        return False


def sleep_should_stay_active() -> bool:
    return SLEEP_FILE.exists() and not STOP_FILE.exists()


def _watchdog_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def _watchdog_alive() -> bool:
    if not WATCHDOG_PID_FILE.exists():
        return False
    try:
        pid = int(WATCHDOG_PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    from silva.instance import _process_alive

    return bool(pid and pid != os.getpid() and _process_alive(pid))


def start_watchdog(silva_pid: int | None = None) -> None:
    """Detach a watcher so closing the console does not kill the stay-active script."""
    if not keep_alive_enabled():
        return
    if _watchdog_alive():
        return
    pid = int(silva_pid or os.getpid())
    _ensure_dir()
    flags = 0
    if sys.platform == "win32":
        flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        if Path(_watchdog_python()).name.lower() == "python.exe":
            flags |= CREATE_NO_WINDOW
    try:
        import subprocess

        from silva.launch import ROOT

        subprocess.Popen(
            [_watchdog_python(), "-m", "silva.keep_alive", "--watch", str(pid)],
            cwd=str(ROOT),
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        log_info("Stay-active watchdog started.")
    except Exception as exc:
        log_info(f"Stay-active watchdog did not start: {exc}")


def install_console_stop_handler() -> None:
    """Clicking the window X or Ctrl+C stays closed. Do not open Silva again."""
    if sys.platform != "win32":
        return
    global _handler_ref
    try:
        import ctypes

        import silva.crash_record  # noqa: F401  loaded now, so closing never waits on an import

        Handler = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
        close_events = {2, 5, 6}  # close, logoff, shutdown

        def _handler(ctrl_type: int) -> int:
            mark_clean_stop()
            if int(ctrl_type) in close_events:
                os._exit(0)
            return 0

        _handler_ref = Handler(_handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_handler_ref, True)
    except Exception:
        pass


_CLOSED_BY_USER_CODES = {0, 1, 0xC000013A, 0x40010004}  # normal, Task Manager, Ctrl+C / window close, logoff
RESTART_GAP_SECONDS = 600.0


def is_crash_code(code: int | None) -> bool:
    """Windows crash codes start at 0xC0000000 (access violation 0xC0000005, stack overflow...).
    Closing the window is 0xC000013A, which is NOT a crash."""
    if code is None:
        return False
    code = int(code) & 0xFFFFFFFF
    return code >= 0xC0000000 and code not in _CLOSED_BY_USER_CODES


def _restart_after_crash_allowed() -> bool:
    try:
        return bool(load_config().get("keep_alive_restart_after_crash", False))
    except Exception:
        return False


def _restart_silva(exit_code: int | None = None) -> None:
    from silva.instance import silva_is_running
    from silva.launch import start_silva_process

    if not is_crash_code(exit_code):
        log_info(f"Stay-active: Silva was closed (exit code {exit_code if exit_code is not None else 'unknown'}). Staying closed until you open her.")
        return
    if not _restart_after_crash_allowed():
        log_info(f"Stay-active: Silva crashed (code {int(exit_code) & 0xFFFFFFFF:#x}). Staying closed; open her when you're ready.")
        return
    if STOP_FILE.exists() or not SLEEP_FILE.exists():
        log_info("Stay-active: closed on purpose. Staying closed.")
        return
    if recent_exit_was_error():
        log_info("Stay-active: an error stopped Silva. Leaving it closed so the log can be read.")
        return
    if silva_is_running():
        return
    now = time.time()
    try:
        last = float(RESTART_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        last = 0.0
    if now - last < RESTART_GAP_SECONDS:
        log_info("Stay-active: already restarted Silva in the last 10 minutes. Staying closed.")
        return
    _write(RESTART_FILE, f"{time.time():.0f}")
    log_info("Stay-active: Silva crashed during sleep — starting it again (once; restart-after-crash is on).")
    start_silva_process(["--resume-sleep"])


def _open_for_exit_code(pid: int):
    """Hold a handle to Silva's process so its exit code can be read after it ends."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        return ctypes.windll.kernel32.OpenProcess(0x1000 | 0x00100000, False, int(pid)) or None  # query + synchronize
    except Exception:
        return None


def _exit_code(handle) -> int | None:
    if not handle:
        return None
    try:
        import ctypes

        code = ctypes.c_ulong()
        if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None if code.value == 259 else int(code.value)  # 259 = still running
    except Exception:
        pass
    finally:
        try:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass
    return None


def silva_running_now() -> bool:
    try:
        from silva.instance import silva_is_running

        return bool(silva_is_running())
    except Exception:
        return False


def watch_loop(silva_pid: int) -> int:
    from silva.instance import _process_alive

    _ensure_dir()
    _write(WATCHDOG_PID_FILE, str(os.getpid()))
    handle = _open_for_exit_code(silva_pid)
    try:
        while _process_alive(silva_pid):
            time.sleep(3.0)
        code = _exit_code(handle)
        handle = None
        if STOP_FILE.exists():
            return 0  # you closed her on purpose: she stays closed
        try:  # the Ultron protocol: an error stopped her -> repair, check 3 times, start her again hidden
            from silva import ultron

            if ultron.enabled() and ultron.ended_with_error(code):
                time.sleep(1.5)
                if not silva_running_now():
                    ultron.after_crash(code)
                return 0
        except Exception as exc:
            log_info(f"Ultron after a crash: {exc}")
        if not SLEEP_FILE.exists():
            return 0
        time.sleep(1.5)
        _restart_silva(code)
        return 0
    finally:
        try:
            if WATCHDOG_PID_FILE.exists() and WATCHDOG_PID_FILE.read_text(encoding="utf-8").strip() == str(
                os.getpid()
            ):
                WATCHDOG_PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 2 and args[0] == "--watch":
        try:
            pid = int(args[1])
        except ValueError:
            return 1
        return watch_loop(pid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
