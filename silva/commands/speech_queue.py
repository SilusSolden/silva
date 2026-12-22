"""Hold extra speech until the current line finishes. Do not rerun work that already finished."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from silva.logger import log_info, log_response

_SPEAK_LIMIT = 3
_lock = threading.Lock()
_busy = False
_queue: list["Queued"] = []
_tasks: list["Task"] = []
_next_task = 1


@dataclass
class Queued:
    text: str
    kwargs: dict
    important: bool
    task_id: int = 0


@dataclass
class Task:
    id: int
    label: str
    status: str = "running"
    result: str = ""
    retried: bool = False
    rerun: object | None = field(default=None, repr=False)


def reset_for_tests() -> None:
    global _busy, _next_task
    with _lock:
        _busy = False
        _queue.clear()
        _tasks.clear()
        _next_task = 1


def begin_task(label: str, *, rerun=None) -> int:
    """Remember work that is still going. A finished task has no rerun."""
    global _next_task
    with _lock:
        task_id = _next_task
        _next_task += 1
        _tasks.append(Task(id=task_id, label=str(label or "that")[:80], rerun=rerun))
        del _tasks[:-12]
        return task_id


def finish_task(task_id: int, result: str, *, failed: bool = False, rerun=None) -> None:
    with _lock:
        task = _find(task_id)
        if task is None:
            return
        task.result = str(result or "").strip()
        task.status = "failed" if failed else "done"
        task.rerun = rerun if failed else None


def _find(task_id: int) -> Task | None:
    for task in _tasks:
        if task.id == task_id:
            return task
    return None


def latest_task() -> Task | None:
    with _lock:
        return _tasks[-1] if _tasks else None


def _mark(task_id: int, status: str) -> None:
    task = _find(task_id)
    if task is not None and task.status != "failed":
        task.status = status


def _post_console(text: str, task_id: int = 0) -> None:
    print(f"Silva: {text}")
    log_response(text)
    log_info(f"Posted speech to the console: {text[:80]}")
    if task_id:
        _mark(task_id, "posted")


def _enqueue(item: Queued) -> None:
    """Keep a short speak list. Extra lines are printed, and the work is not run again."""
    if len(_queue) >= _SPEAK_LIMIT:
        if item.important:
            for index, older in enumerate(_queue):
                if not older.important:
                    _post_console(older.text, older.task_id)
                    _queue.pop(index)
                    break
            else:
                _post_console(item.text, item.task_id)
                return
        else:
            _post_console(item.text, item.task_id)
            return
    _queue.append(item)


def _raw_say(assistant):
    original = getattr(assistant, "_silva_say_original", None)
    if callable(original):
        return original
    say = getattr(assistant, "say", None)
    return say


def deliver_speech(assistant, text: str, *, important: bool | None = None, task_id: int = 0, _speak=None, **kwargs) -> bool:
    """Speak now, or wait until the current line is done."""
    global _busy
    body = str(text or "").strip()
    if not body:
        return True
    try:
        from silva.conversation.conversation_speech import should_speak_during_chat

        if not should_speak_during_chat(assistant, body):
            log_info(f"Held routine speech during conversation: {body[:90]}")
            return True
    except Exception:
        pass
    if body.lower().rstrip(".!") in {"stopped", "okay, stopped", "ok, stopped"}:
        # You said stop: drop everything that was waiting to be said. If she was still
        # finishing a line, "Stopped." is only printed; queuing it made a late TTS error.
        with _lock:
            _queue.clear()
            still_talking = _busy or bool(getattr(assistant, "_speaking", False))
        if still_talking:
            log_info("Stop: cleared waiting speech; 'Stopped.' printed, not spoken.")
            return True
    if important is None:
        important = bool(getattr(assistant, "_answering_user", False))
    speak = _speak or _raw_say(assistant)
    kwargs.pop("important", None)
    with _lock:
        if _busy or _queue or getattr(assistant, "_speaking", False):
            _enqueue(Queued(body, dict(kwargs), bool(important), int(task_id or 0)))
            log_info(f"Queued speech until the current line finishes: {body[:80]}")
            return True
        _busy = True
    _speak_then_rest(assistant, speak, body, kwargs, int(task_id or 0))
    return True


def _speak_then_rest(assistant, speak, text: str, kwargs: dict, task_id: int) -> None:
    global _busy
    pending: Queued | None = None
    try:
        if callable(speak):
            if getattr(speak, "__self__", None) is not None:
                speak(text, **kwargs)
            else:
                speak(assistant, text, **kwargs)
        if task_id:
            with _lock:
                _mark(task_id, "spoken")
    finally:
        with _lock:
            if _queue:
                pending = _queue.pop(0)
            else:
                _busy = False
                pending = None
    if pending is None:
        return
    _speak_then_rest(assistant, speak, pending.text, pending.kwargs, pending.task_id)


def handle_done_question(assistant, text: str) -> bool:
    """Yes or no only when asked. A posted line is not run again."""
    import re

    line = " ".join(str(text or "").lower().split())
    if not re.search(
        r"\b(?:did you (?:do|finish)(?: it| that| what i asked)?|"
        r"have you (?:done|finished)(?: it| that| what i asked)?|"
        r"is (?:it|that) done|did that finish)\b",
        line,
    ):
        return False
    task = latest_task()
    if task is None:
        assistant.say("No. I don't have one waiting.", interruptible=True)
        return True
    if task.status in {"done", "spoken", "posted"}:
        assistant.say("Yes.", interruptible=True)
        if task.result:
            deliver_speech(assistant, task.result, important=True, task_id=task.id)
        return True
    if task.status == "running":
        assistant.say(f"No. I'm still working on {task.label}. I'll tell you when it finishes.", interruptible=True)
        return True
    rerun = task.rerun if not task.retried else None
    task.retried = True
    task.rerun = None
    if callable(rerun):
        assistant.say("No. I'll finish it in the background.", interruptible=True)
        import threading

        threading.Thread(target=rerun, name="silva-task-once", daemon=True).start()
        return True
    assistant.say("No. I didn't finish it, and I won't start it over on my own.", interruptible=True)
    return True
