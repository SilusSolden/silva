"""One recipe search at a time.

Finished unspoken results stay only until she says them, then they leave
so the queue does not sit on other work.
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Callable

from silva.logger import log_error

_lock = threading.Lock()
_jobs: deque[tuple[str, Callable[[], None]]] = deque()
_pending: set[str] = set()
_held: dict[str, str] = {}
_worker: threading.Thread | None = None


def _key(name: str) -> str:
    return " ".join(str(name or "").lower().split())


def held_id(name: str) -> str:
    with _lock:
        return _held.get(_key(name), "")


def hold(name: str, recipe_id: str) -> None:
    key = _key(name)
    if not key or not recipe_id:
        return
    with _lock:
        _held[key] = recipe_id


def drop_held(name: str) -> None:
    with _lock:
        _held.pop(_key(name), None)


def enqueue(name: str, job: Callable[[], None]) -> bool:
    """Start the search unless that food is already waiting. The worker exits when empty."""
    key = _key(name)
    if not key:
        return False
    with _lock:
        if key in _pending:
            return False
        _pending.add(key)
        _jobs.append((key, job))
        _ensure_worker()
    return True


def _ensure_worker() -> None:
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    _worker = threading.Thread(target=_run, name="silva-recipe-queue", daemon=True)
    _worker.start()


def _run() -> None:
    global _worker
    while True:
        with _lock:
            if not _jobs:
                _worker = None
                return
            key, job = _jobs.popleft()
        try:
            job()
        except Exception as exc:
            log_error("Recipe search queue failed", exc=exc)
        finally:
            with _lock:
                _pending.discard(key)


def quiet(assistant) -> bool:
    """True when she is asleep or already on the way to sleep."""
    if bool(getattr(assistant, "_asleep", False)):
        return True
    return bool(getattr(assistant, "_entering_sleep", False))
