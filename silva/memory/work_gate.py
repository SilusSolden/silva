"""Silva's work gate: learning and researching wait their turn so she never overloads herself.

A learning or research job waits while something heavy is going on:
  - she's building a program (her coding model is busy),
  - another learning or research job is running,
  - you're talking to her, or she's talking,
  - the processor is already over 70% (your game, for example),
and starts a few seconds after everything has been quiet. While it waits, her task journal says what it's
waiting for, so "what are you working on" and "how's the task going" answer that too.
"""

from __future__ import annotations

import threading
import time

_LOCK = threading.Lock()
_RUNNING: dict = {"job": ""}


def heavy_now(me: str = "") -> str:
    """What's keeping her busy right now, in words, or "" when she's free."""
    try:
        from silva.memory import tasks

        if tasks._STATE.get("busy"):
            return "the program I'm building"
    except Exception:
        pass
    if _RUNNING["job"] and _RUNNING["job"] != me:
        return "another thing I'm learning"
    try:
        from silva.memory import skill_forge

        a = skill_forge._STATE.get("assistant")
        if a is not None and (getattr(a, "_speaking", False) or getattr(a, "_answering_user", False)):
            return "our conversation"
    except Exception:
        pass
    try:
        from silva.stt import user_is_mid_utterance

        if user_is_mid_utterance():
            return "you talking"
    except Exception:
        pass
    try:
        from silva import cpu_guard

        if float(cpu_guard._STATE.get("sys", 0.0)) > 70:
            return "the PC being busy"
    except Exception:
        pass
    return ""


def wait_turn(job_id: str, *, quiet_seconds: float = 4.0, give_up: float = 3600.0) -> bool:
    """Wait until nothing heavy is going on for a few seconds, then take the turn. False if it waited an hour."""
    from silva.memory import task_journal

    told = ""
    quiet_since = 0.0
    end = time.time() + give_up
    while time.time() < end:
        why = heavy_now(job_id)
        if why:
            quiet_since = 0.0
            if why != told:
                told = why
                task_journal.step(job_id, f"Waiting for {why} to finish first, so I don't overload myself.")
        else:
            quiet_since = quiet_since or time.time()
            if time.time() - quiet_since >= quiet_seconds:
                with _LOCK:
                    if not _RUNNING["job"] or _RUNNING["job"] == job_id:
                        _RUNNING["job"] = job_id
                        if told:
                            task_journal.step(job_id, "Everything's quiet now, so I'm starting.")
                        return True
        time.sleep(1.0)
    return False


def done(job_id: str) -> None:
    with _LOCK:
        if _RUNNING["job"] == job_id:
            _RUNNING["job"] = ""
