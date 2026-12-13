from __future__ import annotations

import re

from silva.gui.live_chat_instance import open_live_chat_popup
from silva.users.live_chat import submit_live_chat_message
from silva.users.manager import get_active_user

_LIVE_CHAT_RE = re.compile(
    r"\b(?:help|live|admin|owner)\s+chat\b|"
    r"\badmin(?:s)?(?:'s)?\s+(?:chat\s+)?room\b|"
    r"\b(?:date and time of (?:the |their |your )?logs|see (?:the |their |your )?logs)\b|"
    r"\b(?:tell|ask)\s+(?:the\s+)?(?:admins?(?:\s+and\s+(?:the\s+)?owner)?|owner)\b",
    re.I,
)
_ADMIN_ROOM_RE = re.compile(r"\badmin(?:s)?(?:'s)?\s+(?:chat\s+)?room\b", re.I)
_LOG_ACCESS_RE = re.compile(
    r"\b(?:date and time of (?:the |their |your )?logs|see (?:the |their |your )?logs)\b",
    re.I,
)
_OPEN_RE = re.compile(
    r"\b(?:open|show|launch|bring up|display)\b.{0,30}\b(?:help|live|admin|owner)\s+chat\b",
    re.I,
)
_POPUP_RE = re.compile(
    r"\b(?:own|separate|standalone|popup|pop up)\b.{0,50}\b(?:help|live|admin|owner)\s+chat\b|"
    r"\b(?:help|live|admin|owner)\s+chat\b.{0,50}\b(?:own|separate|standalone|popup|pop up)\b",
    re.I,
)
_SEND_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:send|submit|post)\s+(?:a\s+|an\s+)?(?:help|live|admin|owner)\s+chat"
    r"\s*(?:message\s*)?(?:that\s*)?(?:saying\s*)?",
    re.I,
)
_TELL_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:tell|ask)\s+(?:the\s+)?"
    r"(?:admins?(?:\s+and\s+(?:the\s+)?owner)?|owner(?:\s+and\s+(?:the\s+)?admins?)?)\s*(?:that\s*)?",
    re.I,
)
_UPDATE_RE = re.compile(r"\b(?:update|version|patch|check|install)\w*\b", re.I)


_STAFF_HELP_RE = re.compile(
    r"^(?:please\s+)?(?:i\s+)?(?:need|want|could use)\s+(?:some\s+|a\s+little\s+)?help\.?$|"
    r"^(?:please\s+)?help(?:\s+me)?\.?$|"
    r"^(?:can|could|will)\s+you\s+help(?:\s+me)?(?:\s+out)?\.?$|"
    r"^(?:can|could)\s+i\s+(?:get|have)\s+(?:some\s+)?help\.?$|"
    r"^(?:open|show|bring up|display)\s+(?:the\s+)?help(?:\s+chat)?\.?$|"
    r"\bhelp\s+(?:popup|pop up|chat)\b|"
    r"\b(?:talk|speak|chat)\s+(?:to|with)\s+(?:(?:a|an|the)\s+)?(?:chat\s+rep|rep|admin|owner|someone|somebody)\b|"
    r"\b(?:message|contact|reach)\s+(?:(?:a|an|the)\s+)?(?:chat\s+rep|admin|owner)\b|"
    r"\bi\s+need\s+to\s+talk\s+to\s+(?:someone|somebody|an?\s+admin|the\s+owner|a\s+chat\s+rep)\b",
    re.I,
)
_NOT_STAFF_HELP_RE = re.compile(
    r"\b(?:what can you|what do you|how can you help|what help can you|commands|what does|what is|how does)\b",
    re.I,
)


def wants_staff_help(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    if not normalized or _NOT_STAFF_HELP_RE.search(normalized):
        return False
    return bool(_STAFF_HELP_RE.search(normalized))


def open_staff_help(assistant, text: str, user: dict | None = None) -> bool:
    """Open the help chat when someone asks for a person, by voice or by typing."""
    if not wants_staff_help(text):
        return False
    active = user or get_active_user() or {}
    open_live_chat_popup(user_id=str(active.get("id") or "guest"), reason="help_request")
    assistant.say(
        "Opening help chat. Type there to reach the owner, an admin, or a chat rep.",
        interruptible=False,
    )
    return True


def is_live_chat_speech(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    return bool(normalized) and bool(_LIVE_CHAT_RE.search(normalized))


def _message_text(text: str) -> str:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    normalized = _SEND_PREFIX_RE.sub("", normalized, count=1)
    normalized = _TELL_PREFIX_RE.sub("", normalized, count=1)
    return normalized.strip(" ,.")


def handle_live_chat_speech(assistant, text: str, user: dict | None = None) -> bool:
    if not is_live_chat_speech(text):
        return False
    active = user or get_active_user() or {}

    if _ADMIN_ROOM_RE.search(str(text or "")):
        from silva.users.live_chat import can_reply_live_chat

        if not can_reply_live_chat(active):
            assistant.say("The admin room is for admins. The owner can join them there.", interruptible=False)
            return True
        open_live_chat_popup(user_id=str(active.get("id") or ""), reason="admin_room")
        assistant.say("Opening the admin room. The owner can join this chat too.", interruptible=False)
        return True

    if _LOG_ACCESS_RE.search(str(text or "")):
        from silva.users.live_chat import can_reply_live_chat
        from silva.users.log_access import ask_log_access, recent_log_times

        if not can_reply_live_chat(active):
            assistant.say(
                "An owner or admin has to ask. You can also post a screenshot in live chat yourself.",
                interruptible=False,
            )
            return True
        if ask_log_access(active, active):
            times = recent_log_times()
            spoken = ", ".join(times[-4:]) if times else "there are no log times yet"
            assistant.say(f"They allowed it. The log times are {spoken}.", interruptible=False)
        else:
            assistant.say("They said no. The log times stay on their profile.", interruptible=False)
        return True

    if _OPEN_RE.search(str(text or "")) or _POPUP_RE.search(str(text or "")):
        open_live_chat_popup(user_id=str(active.get("id") or "guest"), reason="voice_open")
        assistant.say("Opening the live chat popup.", interruptible=False)
        return True

    message = _message_text(text)
    if not message:
        assistant.say("What would you like me to send to the admins and owner?", interruptible=False)
        return True

    kind = "update" if _UPDATE_RE.search(message) else "help"
    submit_live_chat_message(active, message, kind=kind)
    assistant.say("Sent to the live admin and owner chat.", interruptible=False)
    return True
