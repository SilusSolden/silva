"""Lightweight network guard for TTS engine selection.

Before every sentence and reply Silva speaks, this does a silent, tiny
connectivity probe (one TCP socket, sub-second timeout, no downloads).
- Internet up (wifi or ethernet): stay on Edge-tts.
- No internet: fall back to pyttsx3 only.
- Speaks "Internet is off. Switching to offline fallback." exactly once
  per offline episode, never repeatedly while offline.
"""

from __future__ import annotations

import socket
import threading
import time

from silva.logger import log_info

_PROBE_TTL_SECONDS = 8.0
_lock = threading.Lock()
_state = {"up": None, "at": 0.0, "notified_offline": False}


def _probe() -> bool:
    """Small connectivity probe: one socket, short timeout, no data transfer."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return True
        except OSError:
            continue
    return False


def network_is_up(*, force: bool = False) -> bool:
    """Cached connectivity check. Light probe, short TTL so it stays fresh."""
    now = time.monotonic()
    with _lock:
        if (
            not force
            and _state["up"] is not None
            and (now - _state["at"]) < _PROBE_TTL_SECONDS
        ):
            return _state["up"]
    up = _probe()
    with _lock:
        changed = _state["up"] is None or up != _state["up"]
        _state["up"] = up
        _state["at"] = now
        if changed and not up:
            _state["notified_offline"] = False
    if changed:
        if up:
            log_info("Network guard: internet is up. Edge stays the voice.")
        else:
            log_info("Network guard: no internet on wifi or ethernet. Offline voice path.")
    return up


def should_announce_offline() -> bool:
    """True once per offline episode — speak the fallback cue, then stop."""
    with _lock:
        if not _state["notified_offline"]:
            _state["notified_offline"] = True
            return True
        return False


def reset_offline_notice() -> None:
    """Allow the offline cue to be spoken again after internet returns."""
    with _lock:
        _state["notified_offline"] = False
