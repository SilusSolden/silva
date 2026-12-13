"""Conversation presence and what Silva may say while the user is chatting."""

from __future__ import annotations

import re
import time

_ACTIVE: dict[str, float] = {}
_BACKGROUND: dict[str, dict] = {}
_IDLE_SECONDS = 240.0
_SELF_START_QUIET_SECONDS = 60.0
_self_start_blocked_until = 0.0

_STATUS_RE = re.compile(
    r"\b(?:how(?:'s| is)|is)\b.{0,30}\b(?:update|install|download|planner|command|that)\b.{0,20}\b(?:going|doing|progress|coming)\b|"
    r"\b(?:status|progress)\s+(?:on|of)\s+(?:the\s+)?(?:update|command|background|planner)\b|"
    r"\bwhat happened with\b.{0,30}\b(?:update|command|planner)\b|"
    r"\bdid (?:the |that )?(?:update|command|planner)\b",
    re.I,
)

_PRIORITY_MARK = "_silva_priority_speech"
_CONVERSATION_REPLY_MARK = "_silva_conversation_reply"

_UPDATE_HINTS = (
    "update ",
    "updating silva",
    "applying an update",
    "already on the newest update",
    "newest update",
    "reload",
    "patch",
)
_NEWS_HINTS = ("news briefing", "daily briefing", "headlines", "briefing ready")
_ALERT_HINTS = ("weather alert", "severe", "tornado", "hurricane", "emergency")


def _user_id(assistant) -> str:
    getter = getattr(assistant, "_user_id", None)
    if callable(getter):
        try:
            return str(getter() or "guest")
        except Exception:
            return "guest"
    return "guest"


def mark_self_start_quiet_period(*, seconds: float | None = None) -> None:
    """Block unsolicited self-started speech briefly after boot or an update apply."""
    global _self_start_blocked_until
    span = float(seconds if seconds is not None else _SELF_START_QUIET_SECONDS)
    _self_start_blocked_until = max(_self_start_blocked_until, time.time() + max(0.0, span))


def may_self_start_speech() -> bool:
    return time.time() >= _self_start_blocked_until


def seconds_until_self_start() -> float:
    """How long until unsolicited self-started speech is allowed."""
    return max(0.0, _self_start_blocked_until - time.time())


def mark_conversation_turn(user_id: str) -> None:
    _ACTIVE[str(user_id or "guest")] = time.time()


def clear_conversation(user_id: str = "") -> None:
    _ACTIVE.pop(str(user_id or "guest"), None)


def is_in_conversation(user_id: str = "") -> bool:
    stamp = _ACTIVE.get(str(user_id or "guest"))
    if stamp is None:
        return False
    return (time.time() - float(stamp)) <= _IDLE_SECONDS


def note_background_task(user_id: str, label: str, *, detail: str = "") -> None:
    key = str(user_id or "guest")
    _BACKGROUND[key] = {
        "label": str(label or "background work").strip()[:80],
        "detail": str(detail or "").strip()[:200],
        "at": time.time(),
    }


def clear_background_task(user_id: str = "") -> None:
    _BACKGROUND.pop(str(user_id or "guest"), None)


def background_snapshot() -> list[dict]:
    """Work she still has going, so she can name it when asked."""
    now = time.time()
    rows: list[dict] = []
    for row in _BACKGROUND.values():
        if now - float(row.get("at") or 0) > 900:
            continue
        label = str(row.get("label") or "").strip()
        if not label:
            continue
        rows.append({"label": label, "detail": str(row.get("detail") or "").strip()})
    return rows


def with_conversation_reply(assistant):
    """Let Silva speak her own conversation lines while chat is active."""

    class _Guard:
        def __enter__(self):
            setattr(assistant, _CONVERSATION_REPLY_MARK, True)
            return assistant

        def __exit__(self, *_args):
            try:
                delattr(assistant, _CONVERSATION_REPLY_MARK)
            except AttributeError:
                setattr(assistant, _CONVERSATION_REPLY_MARK, False)
            return False

    return _Guard()


def with_priority_speech(assistant):
    """Context manager for update lines and other must-speak replies."""

    class _Guard:
        def __enter__(self):
            setattr(assistant, _PRIORITY_MARK, True)
            return assistant

        def __exit__(self, *_args):
            try:
                delattr(assistant, _PRIORITY_MARK)
            except AttributeError:
                setattr(assistant, _PRIORITY_MARK, False)
            return False

    return _Guard()


def _text_priority(text: str) -> bool:
    lowered = str(text or "").lower()
    if not lowered:
        return False
    if any(hint in lowered for hint in _UPDATE_HINTS):
        return True
    if any(hint in lowered for hint in _NEWS_HINTS):
        return True
    if any(hint in lowered for hint in _ALERT_HINTS):
        return True
    return False


def should_speak_during_chat(assistant, text: str) -> bool:
    """False means stay quiet while conversation is active."""
    if getattr(assistant, "_answering_user", False):
        return True
    if getattr(assistant, _CONVERSATION_REPLY_MARK, False):
        return True
    if getattr(assistant, _PRIORITY_MARK, False):
        return True
    if _text_priority(text):
        return True
    user = _user_id(assistant)
    if not is_in_conversation(user):
        return True
    if getattr(assistant, "_update_apply_in_progress", False) and _text_priority(text):
        return True
    return False


def handle_background_status_question(assistant, text: str) -> bool:
    """Only when the user asks — never volunteer routine status."""
    if not _STATUS_RE.search(str(text or "")):
        return False
    user = _user_id(assistant)
    row = _BACKGROUND.get(user) or {}
    label = str(row.get("label") or "").strip()
    if getattr(assistant, "_update_apply_in_progress", False):
        assistant.say("The update is still running in the background. I will tell you when it finishes.", interruptible=True)
        return True
    if getattr(assistant, "_parallel_command_active", False):
        assistant.say("A command is still running while we talk. Say what you want when it is done.", interruptible=True)
        return True
    if label == "your command":
        label = ""
    if label:
        detail = str(row.get("detail") or "").strip()
        line = f"I still have {label} in the background."
        if detail:
            line = f"{line} {detail}"
        assistant.say(line, interruptible=True)
        return True
    assistant.say("Nothing heavy is running back there right now. We can keep talking.", interruptible=True)
    return True


def reset_for_tests() -> None:
    global _self_start_blocked_until
    _ACTIVE.clear()
    _BACKGROUND.clear()
    _self_start_blocked_until = 0.0