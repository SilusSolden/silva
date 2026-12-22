"""One running Silva. A Stream Deck press shows that window instead of starting a second copy."""

from __future__ import annotations

import atexit
import os
import sys
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import log_info

LOCK_FILE = CONFIG_DIR / "silva.lock"
QUIT_FILE = CONFIG_DIR / "silva.quit"  # "please close": another start found this copy with no window
CONSOLE_TITLE = "Silva Assistant"


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # A program that has ended can still be "opened" while another program (like the watchdog)
        # holds on to it, so ask whether it is still running, not just whether it exists.
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE + QUERY_LIMITED_INFORMATION
        if not handle:
            handle = kernel32.OpenProcess(0x00100000, False, pid)
            if not handle:
                return False
            try:
                return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
            finally:
                kernel32.CloseHandle(handle)
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_lock_pid(path: Path | None = None) -> int:
    lock = path or LOCK_FILE
    if not lock.exists():
        return 0
    try:
        return int(lock.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def _release_lock() -> None:
    try:
        pid = _read_lock_pid()
        if pid == os.getpid() and LOCK_FILE.exists():
            LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _is_silva_process(pid: int) -> bool:
    """Alive AND a Python process. Windows reuses process numbers, so a lock left by a crashed
    Silva can point at some other program later; that must not count as 'Silva is running'."""
    if not _process_alive(pid):
        return False
    if sys.platform != "win32":
        return True
    name = _image_name(pid)
    return not name or name.startswith("python")  # unreadable name (other user/elevated): play safe


def silva_is_running(*, lock_file: Path | None = None) -> bool:
    pid = _read_lock_pid(lock_file or LOCK_FILE)
    return bool(pid and pid != os.getpid() and _is_silva_process(pid))


def acquire_silva_instance(*, lock_file: Path | None = None) -> bool:
    """Return True when this process should run Silva."""
    lock = lock_file or LOCK_FILE
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        pid = _read_lock_pid(lock)
        if pid == os.getpid() and lock.exists():
            return True
        if pid and pid != os.getpid() and _is_silva_process(pid):
            return False
        if pid and pid != os.getpid() and _process_alive(pid):
            log_info(f"Old Silva lock pointed at process {pid}, which isn't Silva any more. Cleared it.")
        try:
            if lock.exists():
                lock.unlink()
        except OSError:
            pass
        try:
            handle = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            continue
        try:
            os.write(handle, str(os.getpid()).encode("utf-8"))
        finally:
            os.close(handle)
        atexit.register(_release_lock)
        return True
    return False


def set_console_title(title: str = CONSOLE_TITLE) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW(title)
    except Exception:
        pass


def ensure_console() -> None:
    """Give pythonw / Stream Deck a real window so speech and errors can be read."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    if kernel32.GetConsoleWindow():
        set_console_title()
        return
    if not kernel32.AllocConsole():
        return
    try:
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    except OSError:
        pass
    try:
        os.dup2(sys.stdin.fileno(), 0)
        os.dup2(sys.stdout.fileno(), 1)
        os.dup2(sys.stderr.fileno(), 2)
    except (OSError, AttributeError):
        pass
    set_console_title()


def find_silva_window() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes

    hwnd = ctypes.windll.user32.FindWindowW(None, CONSOLE_TITLE)
    return int(hwnd or 0)


def handoff_to_running() -> bool:
    """Bring the already-running Silva console forward. True if a window was shown.

    If that copy has no window any more (its window was closed but the program kept going),
    it can't be shown or used, and it would block every new start. So it's asked to close,
    ended if it doesn't, and False is returned so a fresh Silva starts with a window."""
    try:
        from silva.gui.background_mode import show_console_front

        hwnd = find_silva_window()
        own = 0
        if sys.platform == "win32":
            import ctypes

            own = int(ctypes.windll.kernel32.GetConsoleWindow() or 0)
        # Only the OTHER Silva's window counts: never fall back to this process's own window
        if hwnd and hwnd != own and show_console_front(hwnd):
            log_info("Stream Deck / launcher showed the running Silva window.")
            return True
    except Exception:
        pass
    log_info("Silva is already running, but the console window was not found. Closing that hidden copy and starting fresh.")
    retire_hidden_copy()
    return False


def _image_name(pid: int) -> str:
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            try:
                size = wintypes.DWORD(260)
                buffer = ctypes.create_unicode_buffer(260)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                    return Path(buffer.value).name.lower()
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass
    # Windows wouldn't let us open it (a protected system program got the old number):
    # the process list still shows every program's name, without needing permission.
    return _image_name_from_list(pid)


def _image_name_from_list(pid: int) -> str:
    try:
        import ctypes
        from ctypes import wintypes

        class ENTRY(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # all processes
        if not snap or snap == wintypes.HANDLE(-1).value:
            return ""
        try:
            entry = ENTRY()
            entry.dwSize = ctypes.sizeof(ENTRY)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.th32ProcessID == pid:
                    return str(entry.szExeFile).lower()
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        pass
    return ""


def retire_hidden_copy(wait_seconds: float = 4.0) -> bool:
    """Close the windowless Silva that holds the lock. True when it's gone."""
    import time

    pid = _read_lock_pid()
    if not pid or pid == os.getpid() or not _process_alive(pid):
        _clear_stale_lock(pid)
        return True
    try:  # "closed on purpose": no watchdog (old or new) may bring it back
        from silva.keep_alive import mark_clean_stop

        mark_clean_stop()
    except Exception:
        pass
    try:
        QUIT_FILE.write_text(str(pid), encoding="utf-8")  # a copy with this version closes itself
    except OSError:
        pass
    end = time.time() + wait_seconds
    while time.time() < end and _process_alive(pid):
        time.sleep(0.25)
    if _process_alive(pid):
        name = _image_name(pid)
        if sys.platform == "win32" and name and not name.startswith("python"):
            _clear_stale_lock(pid)  # the lock pointed at some other program: not Silva at all
            log_info(f"Old Silva lock pointed at {name} (process {pid}). Cleared it.")
            return True
        if sys.platform == "win32" and name.startswith("python"):  # only ever a Python (Silva) process
            try:
                import ctypes

                handle = ctypes.windll.kernel32.OpenProcess(0x0001 | 0x00100000, False, pid)  # terminate + wait
                if handle:
                    ctypes.windll.kernel32.TerminateProcess(handle, 1)
                    ctypes.windll.kernel32.WaitForSingleObject(handle, 3000)
                    ctypes.windll.kernel32.CloseHandle(handle)
                log_info(f"Ended the hidden Silva copy (process {pid}) that had no window.")
            except Exception as exc:
                log_info(f"Couldn't end the hidden Silva copy: {exc}")
        elif sys.platform == "win32":
            log_info(f"Couldn't check or end the hidden Silva copy (process {pid}): Windows didn't allow it. "
                     "If Silva was started with \"Run as administrator\", close it from Task Manager (python).")
    gone = not _process_alive(pid)
    if gone:
        _clear_stale_lock(pid)
    try:
        QUIT_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    return gone


def _clear_stale_lock(pid: int) -> None:
    try:
        if _read_lock_pid() == pid and LOCK_FILE.exists():
            LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass


_QUIT: dict = {"callback": None, "started": False}


def quit_now(reason: str) -> None:
    """Close this Silva cleanly and for good (no watchdog restart)."""
    log_info(f"Closing Silva: {reason}")
    try:
        from silva.keep_alive import mark_clean_stop

        mark_clean_stop()
    except Exception:
        pass
    callback = _QUIT.get("callback")
    if callback is not None:
        import threading

        worker = threading.Thread(target=callback, name="silva-quit", daemon=True)
        worker.start()
        worker.join(4.0)  # tidy up, but never hang the close
    _release_lock()
    os._exit(0)


def start_quit_listener(on_quit=None) -> None:
    """Every 2 s: did a new start ask this (windowless) copy to close? Tiny file check only."""
    _QUIT["callback"] = on_quit
    if _QUIT["started"]:
        return
    _QUIT["started"] = True
    import threading
    import time

    def watch() -> None:
        while True:
            time.sleep(2.0)
            try:
                if QUIT_FILE.exists() and QUIT_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    QUIT_FILE.unlink(missing_ok=True)
                    quit_now("another start found this copy without a window")
            except OSError:
                pass

    threading.Thread(target=watch, name="silva-quit-listener", daemon=True).start()


def console_lost(exc: BaseException | None) -> bool:
    """True for the errors you get when Silva's window is gone (nowhere to print)."""
    if exc is None:
        return False
    if isinstance(exc, BrokenPipeError):
        return True
    return isinstance(exc, OSError) and getattr(exc, "winerror", None) in {232, 233}  # pipe closing / no process on the other end
