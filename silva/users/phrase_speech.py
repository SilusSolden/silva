"""Resolve misheard speech using saved phrase recordings — no popups."""

from __future__ import annotations

import re

import speech_recognition as sr

from silva.logger import log_info
from silva.users.phrase_recordings import match_phrase_recording, phrase_recording_enabled

_WORD_RE = re.compile(r"[a-z0-9']+")


def _close_mishear(heard_flat: str, intended_flat: str) -> bool:
    """True when the heard words are the command with a small slip, not a different phrase."""
    if heard_flat == intended_flat:
        return True
    if abs(len(heard_flat) - len(intended_flat)) > 2:
        return False
    if len(heard_flat) > 24 or len(intended_flat) > 24:
        return False
    previous = list(range(len(intended_flat) + 1))
    for index, heard_char in enumerate(heard_flat, 1):
        current = [index]
        for other_index, intended_char in enumerate(intended_flat, 1):
            current.append(
                min(
                    current[other_index - 1] + 1,
                    previous[other_index] + 1,
                    previous[other_index - 1] + (heard_char != intended_char),
                )
            )
        previous = current
    return previous[-1] <= 2


_FILLER_WORDS = frozenset(
    {
        "a",
        "an",
        "ahead",
        "and",
        "go",
        "hey",
        "just",
        "now",
        "ok",
        "okay",
        "please",
        "silva",
        "the",
        "to",
        "yeah",
        "yes",
    }
)


def phrase_may_replace(heard: str, intended: str) -> bool:
    """A saved command may replace a mishear of that command, not a longer sentence that mentions it."""
    try:
        from silva.interrupt import is_interrupt_command

        if is_interrupt_command(heard):
            return False
    except Exception:
        pass
    heard_words = _WORD_RE.findall(str(heard or "").lower())
    intended_words = _WORD_RE.findall(str(intended or "").lower())
    if not intended_words:
        return False
    if not heard_words:
        return True
    if _close_mishear("".join(heard_words), "".join(intended_words)):
        return True
    intended_set = set(intended_words)
    if not intended_set.issubset(heard_words):
        return False
    extra = [word for word in heard_words if word not in intended_set]
    if not extra or len(heard_words) > len(intended_words) + 3:
        return False
    return all(word in _FILLER_WORDS for word in extra)


def resolve_text_with_phrase_audio(
    text: str | None,
    audio: sr.AudioData | None,
    *,
    active_user_id: str | None = None,
    phrase_kinds: set[str] | None = None,
) -> tuple[str | None, bool]:
    """Return (resolved_text, used_phrase_audio). Silent — no UI."""
    if not phrase_recording_enabled() or audio is None:
        return text, False

    match = match_phrase_recording(
        audio,
        active_user_id=active_user_id,
        phrase_kinds=phrase_kinds,
    )
    if match is None:
        return text, False

    intended = match.intended_text.strip()
    if not intended:
        return text, False

    heard = (text or "").strip()
    if heard.lower() == intended.lower():
        return text, False
    if not phrase_may_replace(heard, intended):
        log_info(
            f"Phrase recording kept the spoken sentence. "
            f"{heard!r} does not match saved {intended!r}."
        )
        return text, False

    log_info(
        f"Phrase recording matched for {match.user_id}: "
        f"{match.intended_text!r} (score {match.score:.2f}, sample {match.sample_id})"
    )
    return intended, True
