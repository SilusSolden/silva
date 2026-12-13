"""Ask when a close-mic mishear or a tongue-tie likely changed the words.

Silva does not guess silently. If the sentence is a request and one word is a
known mix-up, she asks whether that was what you meant and waits.
"""

from __future__ import annotations

import random
import re

_PENDING: dict[str, str] = {}

_YES_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|i did|that(?:'s| is) what i said|correct|right)[.!]?$",
    re.I,
)
_NO_RE = re.compile(
    r"^(?:no|nope|nah|that(?:'s| is) not it|wrong|i didn't|i did not)[.!]?$",
    re.I,
)
_HYPHEN_STUTTER = re.compile(r"\b(?:[a-z]{1,2}-){2,}([a-z]{2,})\b", re.I)
_REPEATED_WORD = re.compile(r"\b([a-z]+)(?:\s+\1){2,}\b", re.I)
_LOG_ASK = re.compile(
    r"\b(?:check|look(?:\s+into)?|read|show|spill|open|see|get)\b.+\b(?:error|issue|problem|crash)s?\b",
    re.I,
)
_LOG_HEARD = {
    "balls": "logs",
    "ball": "logs",
    "bawls": "logs",
    "dogs": "logs",
    "dog": "logs",
    "dawgs": "logs",
    "docs": "logs",
    "doc": "logs",
    "locks": "logs",
    "lock": "logs",
    "blogs": "logs",
    "blog": "logs",
    "bog": "logs",
    "bogs": "logs",
    "lawgs": "logs",
    "loggs": "logs",
    "results": "logs",
    "result": "logs",
}
_ASKS = (
    "Did you mean, {line}?",
    "I might have misheard that. Did you mean {line}?",
    "Was that, {line}?",
)


def tidy_tongue_tie(text: str) -> str:
    """Collapse a stuck start or a repeated word. Leave a normal sentence alone."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    value = _HYPHEN_STUTTER.sub(r"\1", value)
    value = _REPEATED_WORD.sub(r"\1", value)
    return re.sub(r"\s+", " ", value).strip()


def suggest_hearing(text: str) -> str | None:
    """A clearer line to ask about, or None when the words can stand."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return None
    tidied = tidy_tongue_tie(raw)
    if tidied.lower() != raw.lower():
        return tidied
    if not _LOG_ASK.search(raw):
        return None
    words = raw.split()
    changed = False
    rebuilt: list[str] = []
    for word in words:
        stem = re.sub(r"[^a-z]", "", word.lower())
        meant = _LOG_HEARD.get(stem)
        if meant and stem != meant:
            rebuilt.append(meant)
            changed = True
        else:
            rebuilt.append(word)
    if not changed:
        return None
    return " ".join(rebuilt)


def handle_hearing(assistant, text: str) -> bool:
    """Do not stop a normal conversation to confirm words.

    A correction they speak themselves is handled by speech_correction.
    Suggesting a clearer line stays available for tests and later teaching.
    """
    del assistant, text
    return False


def _run_corrected(assistant, text: str) -> bool:
    from silva.logger import log_info

    log_info(f"Hearing confirmed: {text[:120]}")
    if getattr(assistant, "_hearing_active", False):
        return False
    assistant._hearing_active = True
    try:
        return bool(assistant._handle_input(text, _phrase_retry=True))
    finally:
        assistant._hearing_active = False


def _user_id(assistant) -> str:
    getter = getattr(assistant, "_user_id", None)
    if callable(getter):
        try:
            return str(getter() or "guest")
        except Exception:
            return "guest"
    return "guest"
