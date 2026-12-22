"""Decide command or conversation before any line is acted on.

Every user line is one or the other. Talk about what she did, what the
user wants, or the conversation itself stays a conversation, even when
a command word is sitting inside it. A direct command is left for the
command handlers. Silva's own lines are speech, not commands.
"""

from __future__ import annotations

import re

from silva.logger import log_info

_DISCUSS_RE = re.compile(
    r"\b(?:why|how come)\b|"
    r"\b(?:i am|i'm|im)\s+(?:so\s+|really\s+|very\s+)?(?:tired|sad|happy|fine|good|sick|stressed|angry|upset|ready)\b|"
    r"\bi (?:said|did not|didn't|dont|don't|tell you|told you|feel)\b|"
    r"\byou (?:keep|always|never|wont|won't|dont|don't|are not|aren't|arent)\b|"
    r"\b(?:should i|do i have to|what do you mean|what did you mean|not what i)\b|"
    r"\b(?:that is not|that's not|thats not)\b",
    re.I,
)
_SPEECH_TOPIC_RE = re.compile(r"\b(?:talk|talking|speak|speaking|saying)\b", re.I)
_TOOL_RE = re.compile(
    r"\b(?:video|movie|song|music|playback|weather|forecast|news|"
    r"appointment|math|screenshot|camera|profile|pronunciation|recorder)\b",
    re.I,
)


def is_conversational_line(text: str) -> bool:
    """True when the line is talk, not an order to run a feature."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return False
    try:
        from silva.commands.monitor_phrases import is_monitor_startup_phrase

        if is_monitor_startup_phrase(raw):
            return False
    except Exception:
        pass
    try:
        from silva.conversation.opinion_replies import is_opinion_ask

        if is_opinion_ask(raw):
            return True
    except Exception:
        pass
    try:
        from silva.commands.update_phrases import is_whats_new_update_phrase

        if is_whats_new_update_phrase(raw):
            return False
    except Exception:
        pass
    try:
        from silva.commands.wiki_guide import is_crafting_query

        if is_crafting_query(raw):
            return False
    except Exception:
        pass
    if _DISCUSS_RE.search(raw):
        return True
    if _SPEECH_TOPIC_RE.search(raw) and not _TOOL_RE.search(raw):
        return True
    return False


def decide_turn(text: str, *, speaker: str = "user") -> str:
    """'conversation', 'command', or 'speech' for a line Silva is about to say."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return ""
    if speaker == "silva":
        return "speech"
    if is_conversational_line(raw):
        return "conversation"
    from silva.commands.intent import matches_registered_command

    if matches_registered_command(raw):
        return "command"
    return "conversation"


def note_outgoing(text: str) -> None:
    """Mark Silva's own line before it is spoken. It is not a user command."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return
    log_info(f"Turn gate: speech | {raw[:120]}")
