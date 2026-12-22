"""Interrupt phrase handling for Silva."""

from __future__ import annotations

import re

from silva.config import load_config

DEFAULT_INTERRUPT_PHRASES: tuple[str, ...] = (
    "stop",
    "stop it",
    "stop speaking",
    "silva stop",
    "silva stop talking",
    "please stop",
    "cancel",
    "interrupt",
    "quiet",
    "enough",
    "halt",
    "never mind",
    "nevermind",
    "stop talking",
    "be quiet",
)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def get_interrupt_phrases() -> tuple[str, ...]:
    config = load_config()
    custom = config.get("interrupt_phrases")
    if isinstance(custom, list) and custom:
        return tuple(str(p) for p in custom)
    return DEFAULT_INTERRUPT_PHRASES


def get_interrupt_min_chars() -> int:
    # Stop must work on every reply, not only long paragraphs — any non-empty
    # spoken line is interruptible regardless of a saved config threshold.
    return 1


def estimated_display_lines(text: str, *, chars_per_line: int | None = None) -> int:
    width = chars_per_line or int(load_config().get("interrupt_bar_chars_per_line", 52))
    lines = 0
    for paragraph in text.replace("\r", "").split("\n"):
        chunk = paragraph.strip()
        if not chunk:
            continue
        lines += max(1, (len(chunk) + width - 1) // width)
    return lines


def should_show_interrupt_bar(text: str) -> bool:
    if not bool(load_config().get("interrupt_bar_enabled", True)):
        return False
    min_lines = int(load_config().get("interrupt_bar_min_lines", 5))
    min_chars = int(load_config().get("interrupt_bar_min_chars", 550))
    stripped = text.strip()
    if len(stripped) < min_chars:
        return False
    return estimated_display_lines(stripped) >= min_lines


def is_interrupt_command(text: str) -> bool:
    normalized = _normalize(text)
    if not normalized:
        return False
    # "stop watching the screen" is a watcher command. A lone "stop" still cuts speech.
    if re.search(r"\b(watch|watching)\b", normalized) and re.search(
        r"\b(screen|screens|stream|streams|video|videos)\b", normalized
    ):
        return False
    # "stop watching me (on the visuals)", "stop the motion capture": her eyes' commands, not "stop talking"
    if re.search(r"\b(?:watch|watching|look|looking|tracking|recording)\b.{0,12}\b(?:me|us)\b", normalized) or re.search(
        r"\b(visual|visuals|vision|eyes|camera|webcam|hud|hologram|motion capture|tracking)\b", normalized
    ):
        return False
    # "stop the screen monitoring" closes that watch. It is not the word Stopped.
    try:
        from silva.commands.planner_phrases import screen_monitor_close_ask

        if screen_monitor_close_ask(text):
            return False
    except Exception:
        pass
    words = normalized.split()
    for phrase in get_interrupt_phrases():
        phrase_norm = _normalize(phrase)
        if not phrase_norm:
            continue
        if normalized == phrase_norm:
            return True
        phrase_words = phrase_norm.split()
        if len(phrase_words) == 1:
            if phrase_words[0] in words:
                return True
            continue
        width = len(phrase_words)
        for index in range(len(words) - width + 1):
            if words[index : index + width] == phrase_words:
                return True
    return False
