"""Recognize thinking fillers without rewriting them into commands."""

from __future__ import annotations

import re

_FILLERS = frozenset({"uh", "uhh", "uhm", "umm", "um", "erm", "er", "hmm", "hm"})
_UNCERTAIN_TAILS = _FILLERS | {"on"}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", str(text or "").lower())


def is_filler_only(text: str) -> bool:
    tokens = words(text)
    return bool(tokens) and all(token in _FILLERS for token in tokens)


def is_trailing_uncertainty(text: str) -> bool:
    tokens = words(text)
    return bool(tokens) and tokens[-1] in _UNCERTAIN_TAILS


def should_ignore_movement_uncertainty(text: str, *, receding_audio: bool) -> bool:
    if not receding_audio or not is_trailing_uncertainty(text):
        return False
    # "what's going on" ends in "on", but a screenshot or screen-watch request is a command.
    if re.search(r"\b(screenshot|screen shot|screen|watch|watching|planner|furniture)\b", str(text or "").lower()):
        return False
    # "turn your eyes on", "switch the lights on": a command that ends in "on" on purpose.
    if re.match(r"^\s*(?:silva\s+)?(?:please\s+)?(?:turn|switch|put|flip|keep|leave|get|power|clock|log|hook|plug)\b",
                str(text or "").lower()) and len(words(text)) >= 3:
        return False
    # A full question with a stray number on the end is still something they said.
    tokens = words(text)
    if len(tokens) >= 4 and re.search(r"\d", str(text or "")):
        return False
    return True
