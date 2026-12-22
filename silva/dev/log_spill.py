"""Write recent log errors while Silva is still running.

Say "look into the logs" and the latest errors print in the console and
land in ~/.silva/logs/latest_errors.txt. A crash hook keeps the traceback
even when the window closes.
"""

from __future__ import annotations

import faulthandler
import re
import sys
import threading
import traceback

from silva.config import CONFIG_DIR
from silva.logger import log_error, log_info

SPILL_FILE = CONFIG_DIR / "logs" / "latest_errors.txt"
CRASH_DIR = CONFIG_DIR / "logs" / "crashes"
FAULT_FILE = CRASH_DIR / "fault.log"
_OLD_FAULT_FILE = CONFIG_DIR / "logs" / "fault.log"
_LOG_RE = re.compile(
    r"\b(?:look into|check|read|show|spill|open|what(?:'s| is) in)\s+(?:the\s+)?logs?\b|"
    r"\blog errors?\b|\bwhy did (?:it|silva|you) crash\b",
    re.I,
)
_INSTALLED = False
_STALE_ERROR = (
    "feature override failed",
    "stays loaded until silva restarts",
    "weather alert fetch failed",
    "503 server error",
    "service unavailable for url: https://api.weather.gov",
)


def _is_stack_line(line: str) -> bool:
    text = line.strip()
    if not text:
        return True
    if text.startswith(("File ", "Thread ", "Traceback")):
        return True
    if "frozen runpy" in text or text.startswith("..."):
        return True
    return False


def speakable_error(body: str) -> str:
    """The last real error, not a thread-stack frame."""
    for line in reversed(str(body or "").splitlines()):
        text = line.strip()
        if _is_stack_line(text):
            continue
        if " ERROR:" in text:
            detail = text.split(" ERROR:", 1)[1].strip()
            return detail or text
        if "Error" in text or "Exception" in text:
            return text
    return "No errors in the recent log."


def recent_errors(limit: int = 8) -> str:
    path = CONFIG_DIR / "logs" / "silva.log"
    chunks: list[str] = []
    fault = _fault_text().strip()
    if fault:
        lowered = fault.lower()
        if fault and ("fatal" in lowered or "exception" in lowered or "error:" in lowered):
            useful = [line for line in fault.splitlines() if not _is_stack_line(line)]
            if useful:
                chunks.append("\n".join(useful[-limit:]))
    if not path.exists():
        return "\n\n".join(chunks).strip()
    try:
        raw = path.read_bytes()[-200_000:].decode("utf-8", errors="ignore")
    except OSError:
        return "\n\n".join(chunks).strip()
    blocks: list[str] = []
    current: list[str] = []
    for line in raw.splitlines():
        if line.startswith("Traceback (most recent call last):"):
            if current:
                blocks.append("\n".join(current))
            current = [line]
            continue
        if current:
            current.append(line)
            if line and not line.startswith(" ") and not line.startswith("Traceback"):
                blocks.append("\n".join(current))
                current = []
            continue
        if " ERROR:" in line or line.startswith("Error:"):
            blocks.append(line)
    if current:
        blocks.append("\n".join(current))
    fresh = [
        block
        for block in blocks
        if not any(marker in block.lower() for marker in _STALE_ERROR)
    ]
    if fresh:
        chunks.append("\n\n".join(fresh[-limit:]))
    return "\n\n".join(chunks).strip()


def spill_errors() -> str:
    text = recent_errors()
    CONFIG_DIR.joinpath("logs").mkdir(parents=True, exist_ok=True)
    body = text or "No errors in the recent log."
    try:
        SPILL_FILE.write_text(body, encoding="utf-8")
    except OSError:
        pass
    print(body, flush=True)
    log_info("Spilled recent log errors to the console and latest_errors.txt")
    return body


def _hook(exc_type, exc, tb) -> None:
    detail = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        from silva.instance import console_lost, quit_now

        if console_lost(exc):
            # Silva's window is gone (nowhere to print): close for good instead of running
            # invisibly and blocking the next start.
            try:
                log_error(f"Unhandled error: {exc}", exc=exc)
            except Exception:
                pass
            quit_now("its window was closed")
            return
    except SystemExit:
        raise
    except Exception:
        pass
    try:
        log_error(f"Unhandled error: {exc}", exc=exc)
    except Exception:
        try:
            CRASH_DIR.mkdir(parents=True, exist_ok=True)
            (CRASH_DIR / "unhandled.txt").write_text(detail, encoding="utf-8")
        except OSError:
            pass
    print(detail, flush=True)


def _thread_hook(args) -> None:
    _hook(args.exc_type, args.exc_value, args.exc_traceback)


def _fault_text() -> str:
    newest = None
    newest_time = -1.0
    for path in (FAULT_FILE, _OLD_FAULT_FILE):
        if not path.exists():
            continue
        try:
            stamp = path.stat().st_mtime
        except OSError:
            continue
        if stamp >= newest_time:
            newest = path
            newest_time = stamp
    if newest is None:
        return ""
    try:
        return newest.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def explain_fault(text: str) -> str:
    """One plain reason for the newest native crash."""
    body = str(text or "")
    marker = body.rfind("Current thread ")
    current = body[marker:] if marker >= 0 else body
    lowered = current.lower()
    if "comtypes" in lowered and ("com_guard.py" in lowered or "is_complete_command" in lowered):
        return (
            "Silva closed when she started checking what you said. "
            "That check made the garbage collector release a Windows audio object, "
            "and the release access-violated."
        )
    if "comtypes" in lowered and "_audio_median_rms" in lowered:
        return (
            "Silva closed while measuring the sound she just heard. "
            "That check loaded a math helper, and the garbage collector released "
            "a Windows audio object from the listen thread."
        )
    if "comtypes" in lowered and "release" in lowered:
        return (
            "Silva closed because the garbage collector released a Windows audio "
            "object from the wrong thread."
        )
    if "access violation" in body.lower():
        return "Silva closed with a Windows access violation. The stack below is the thread that faulted."
    return "No native crash is stored yet."


def write_latest_crash_note() -> None:
    text = _fault_text()
    if not text.strip():
        return
    marker = text.rfind("Current thread ")
    current = text[marker:] if marker >= 0 else ""
    # Keep the note to the faulting thread, not every background thread.
    stop = current.find("\nThread ")
    if stop > 0:
        current = current[:stop]
    try:
        CRASH_DIR.mkdir(parents=True, exist_ok=True)
        note = CRASH_DIR / "latest.txt"
        note.write_text(
            explain_fault(text) + "\n\n" + current.strip() + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def install_log_hooks() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    try:
        from silva.com_guard import install_com_guard

        install_com_guard()
    except Exception:
        pass
    sys.excepthook = _hook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_hook
    try:
        CRASH_DIR.mkdir(parents=True, exist_ok=True)
        handle = FAULT_FILE.open("a", encoding="utf-8")
        faulthandler.enable(handle, all_threads=True)
    except Exception:
        pass
    write_latest_crash_note()


def handle_log_spill_speech(assistant, text: str) -> bool:
    if not _LOG_RE.search(str(text or "")):
        return False
    install_log_hooks()
    body = spill_errors()
    spoken = speakable_error(body)
    if len(spoken) > 240:
        spoken = spoken[:240]
    assistant.say(f"I put the log errors on screen. The last one is: {spoken}", interruptible=False)
    return True
