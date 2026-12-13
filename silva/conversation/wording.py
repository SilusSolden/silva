"""Match reply rules by the words that are actually present.

Specific word sets are checked first, then a short ask that is only that
word, then a plain fallback that names the words. A word inside a longer
sentence does not fire a one-word rule.
"""

from __future__ import annotations

import re
from datetime import datetime

_ASK_FILL = frozenset(
    {
        "what",
        "whats",
        "is",
        "the",
        "it",
        "a",
        "an",
        "please",
        "me",
        "now",
        "current",
        "tell",
        "give",
    }
)


def match_keywords(user_words, required_words) -> bool:
    """True when every required word appears anywhere in the line."""
    return set(required_words).issubset(set(user_words))


def clean_words(text: str) -> list[str]:
    """Lowercase, strip punctuation, and return the words."""
    return re.sub(r"[^\w\s]", "", str(text or "").lower()).split()


def _only_synonym(words: list[str], choices: set[str]) -> bool:
    """A one-word rule counts only when the line is that ask and nothing else."""
    if not words or not any(word in choices for word in words):
        return False
    return all(word in choices or word in _ASK_FILL for word in words)


def _clock() -> str:
    return f"It is {datetime.now().strftime('%I:%M %p')}."


def _today() -> str:
    return f"Today is {datetime.now().strftime('%A, %B %d, %Y')}."


def get_answer(user_input: str) -> str:
    """Pick a reply from keyword rules. Unmatched lines name the words."""
    words = clean_words(user_input)
    if not words:
        return ""

    if match_keywords(words, ["what", "time"]) or match_keywords(words, ["current", "time"]):
        if _only_synonym(words, {"time", "clock"}):
            return _clock()
    if match_keywords(words, ["what", "date"]) or match_keywords(words, ["what", "day"]):
        if _only_synonym(words, {"date", "day", "today"}):
            return _today()

    if _only_synonym(words, {"time", "clock"}):
        return _clock()
    if _only_synonym(words, {"date", "day", "today"}):
        return _today()
    if _only_synonym(words, {"hello", "hi", "hey"}):
        return "Hello. Ready for your command."

    return f"No rule matched the words: {' '.join(words)}"


def compose_reply(user_text: str, *, earlier: str = "") -> str:
    """Keyword reply. Earlier lines are not rewritten into a new sentence."""
    del earlier
    return get_answer(user_text)


def reset_for_tests() -> None:
    return None
