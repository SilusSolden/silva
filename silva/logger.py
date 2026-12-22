"""Session logging for Silva."""

from __future__ import annotations

import traceback
from datetime import datetime
from enum import Enum
from pathlib import Path

from silva.config import CONFIG_DIR, load_config, save_config

LOG_DIR = CONFIG_DIR / "logs"
LOG_FILE = LOG_DIR / "silva.log"


class LogKind(str, Enum):
    INPUT = "INPUT"
    RESPONSE = "RESPONSE"
    COMMAND = "COMMAND"
    ERROR = "ERROR"
    INFO = "INFO"


def _timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# Size limits so the log folder can't grow forever (silva.log had reached 117 MB).
LOG_MAX_BYTES = 10 * 1024 * 1024  # start a fresh silva.log after 10 MB
LOG_KEEP_OLD = 3  # keep silva.log.1 .. silva.log.3 (about 40 MB in total)
CRASH_FILES_KEEP = 300  # newest crash reports to keep
_writes_since_check = 0


def _rotate_if_big() -> None:
    """Rename silva.log to silva.log.1 (and older ones up) once it is too big."""
    try:
        if not LOG_FILE.exists() or LOG_FILE.stat().st_size < LOG_MAX_BYTES:
            return
        oldest = LOG_DIR / f"silva.log.{LOG_KEEP_OLD}"
        if oldest.exists():
            oldest.unlink()
        for number in range(LOG_KEEP_OLD - 1, 0, -1):
            older = LOG_DIR / f"silva.log.{number}"
            if older.exists():
                older.replace(LOG_DIR / f"silva.log.{number + 1}")
        LOG_FILE.replace(LOG_DIR / "silva.log.1")
    except OSError:
        pass  # another program has the file open; try again on a later write


def _trim_crash_files(folder: Path) -> None:
    try:
        files = sorted(folder.glob("*.txt"))
        for old in files[:-CRASH_FILES_KEEP]:
            old.unlink()
    except OSError:
        pass


def _write(line: str) -> None:
    global _writes_since_check
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _writes_since_check += 1
    if _writes_since_check >= 200 or _writes_since_check == 1:
        _writes_since_check = 1
        _rotate_if_big()
    with open(LOG_FILE, "a", encoding="utf-8") as handle:
        handle.write(line)


def crash_dir() -> Path:
    folder = LOG_DIR / "crashes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_crash_file(message: str, detail: str = "") -> Path | None:
    """Full error text lives here. The session log keeps one short line."""
    body = str(detail or "").strip()
    text = str(message or "").strip() or "error"
    if not body and not text:
        return None
    try:
        folder = crash_dir()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        path = folder / f"{stamp}.txt"
        path.write_text(f"{text}\n\n{body}\n".rstrip() + "\n", encoding="utf-8")
    except OSError:
        return None
    _trim_crash_files(folder)
    return path


def log_event(kind: LogKind, message: str, *, detail: str = "") -> None:
    entry = f"[{_timestamp()}] {kind.value}: {message}"
    extra = str(detail or "").strip()
    if extra:
        write_crash_file(message, extra)
    _write(entry + "\n")


def log_input(text: str, *, mode: str) -> None:
    log_event(LogKind.INPUT, f"({mode}) {text}")


def log_response(text: str) -> None:
    log_event(LogKind.RESPONSE, text)


def log_command(name: str, *, query: str | None = None) -> None:
    if query:
        log_event(LogKind.COMMAND, f"{name} | query: {query}")
    else:
        log_event(LogKind.COMMAND, name)


def _exception_detail(exc: BaseException | None) -> str:
    if exc is None:
        return ""
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


def log_error(message: str, *, exc: BaseException | None = None, console: bool = True) -> None:
    log_event(LogKind.ERROR, message, detail=_exception_detail(exc))
    try:  # self-healing: she looks for the root cause in the background and asks before fixing anything
        from silva.memory import self_heal

        self_heal.note_error(message, exc)
    except Exception:
        pass
    if not console:
        return
    try:
        from silva.console_view import print_error

        print_error(message)
    except Exception:
        print(f"Error: {message}")


def update_check_errors_enabled() -> bool:
    return bool(load_config().get("show_update_check_errors", False))


def set_update_check_errors_enabled(enabled: bool) -> bool:
    config = load_config()
    value = bool(enabled)
    config["show_update_check_errors"] = value
    save_config(config)
    return value


def log_update_check_error(message: str, *, exc: BaseException | None = None) -> None:
    if update_check_errors_enabled():
        log_error(message, exc=exc)
        return
    log_event(LogKind.ERROR, message, detail=_exception_detail(exc))


def log_info(message: str) -> None:
    log_event(LogKind.INFO, message)


def log_path() -> Path:
    return LOG_FILE
