"""Wake and sleep phrase handling for Silva."""

from __future__ import annotations

import re

from silva.config import load_config

DEFAULT_WAKE_PHRASES: tuple[str, ...] = (
    "wake up silva",
    "silva wake up",
    "hey silva",
    "wake silva",
    "silva wake",
    "wake up",
    "im back silva",
    "i'm back silva",
    "silva please wake up",
    "please wake up silva",
    "hey silva wake up",
    "silva im back",
    "silva i'm back",
    "silva you there",
    "silva are you there",
    "silva come back",
    "silva wake up now",
    "yo silva",
    "okay silva",
    "ok silva wake up",
)

DEFAULT_SLEEP_PHRASES: tuple[str, ...] = (
    "go to sleep",
    "go to sleep silva",
    "go back to sleep",
    "going to sleep",
    "going back to sleep",
    "back to sleep",
    "silva sleep",
    "sleep mode",
    "sleep silva",
    "sleep now",
    "time to sleep",
    "silva go to sleep",
    "silva go back to sleep",
    "put silva to sleep",
    "put to sleep",
    "you can sleep",
    "you can go to sleep",
    "go sleep",
    "all right then go back to sleep",
    "all right now go back to sleep",
    "alright then go back to sleep",
    "alright now go back to sleep",
    "okay then go back to sleep",
    "okay now go back to sleep",
    "ok then go back to sleep",
    "ok now go back to sleep",
)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_CONFIRM_YES = frozenset({"yes", "yeah", "yep", "yup", "wake", "wake up", "correct"})
_CONFIRM_NO = frozenset({"no", "nope", "nah", "stay asleep", "go back to sleep", "keep sleeping"})


def get_wake_confirm_timeout() -> int:
    try:
        seconds = int(load_config().get("wake_confirm_timeout_seconds", 15))
    except (TypeError, ValueError):
        seconds = 15
    return max(5, seconds)


def is_wake_confirm_yes(text: str) -> bool:
    return _normalize(text) in _CONFIRM_YES


def is_wake_confirm_no(text: str) -> bool:
    return _normalize(text) in _CONFIRM_NO


def get_wake_phrases() -> tuple[str, ...]:
    config = load_config()
    custom = config.get("wake_phrases")
    if isinstance(custom, list) and custom:
        return tuple(str(p) for p in custom)
    return DEFAULT_WAKE_PHRASES


def get_sleep_phrases() -> tuple[str, ...]:
    config = load_config()
    custom = config.get("sleep_phrases")
    if isinstance(custom, list) and custom:
        return tuple(str(p) for p in custom)
    return DEFAULT_SLEEP_PHRASES


def is_wake_command(text: str) -> bool:
    """Wake phrases while Silva is asleep — includes natural Silva + wake wording."""
    from silva.wake_context import is_direct_wake_command

    return is_direct_wake_command(text)


_SLEEP_FILLER_RE = re.compile(
    r"^(?:(?:all right|alright|okay|ok|please|now|just|then|"
    r"none of them|none of those|none of you|no one|nobody)(?: then| now)?\s+)+",
    re.I,
)

_SLEEP_DIRECT_RE = re.compile(
    r"^(?:go (?:back )?to sleep|going (?:back )?to sleep|back to sleep|"
    r"silva sleep|sleep silva|sleep now|time to sleep|"
    r"put silva to sleep|put to sleep|you can (?:go to )?sleep|go sleep)\b(?!\s+(?:is|was|mode|means|works|thing))",
    re.I,
)

_SLEEP_QUESTION_RE = re.compile(
    r"^(?:what|how|can|could|would|should|do|does|did|is|are|tell|explain|describe)\b",
    re.I,
)
_SLEEP_QUESTION_COMMAND_RE = re.compile(
    r"^(?:are|can|could|would|will) you (?:please )?"
    r"(?:going|go) (?:back )?to sleep\b"
    r".{0,120}\b(?:so|because|cuz|cause|since)\b",
    re.I,
)


def is_sleep_command(text: str) -> bool:
    normalized_raw = _normalize(text)
    normalized = _SLEEP_FILLER_RE.sub("", normalized_raw).strip()
    if not normalized:
        return False
    if re.search(
        r"\bwhy (?:are|is|won t|wont) you (?:not )?(?:going|go|going to) to sleep\b",
        normalized,
    ):
        return True
    if _SLEEP_DIRECT_RE.match(normalized):
        return True
    if _SLEEP_QUESTION_COMMAND_RE.match(normalized_raw):
        return True
    for phrase in ("go to sleep", "go back to sleep", "sleep now", "go sleep"):  # "how about you go to sleep?"
        at = normalized.rfind(phrase)
        if at >= 0 and _SUGGEST_RE.search(normalized[:at]) and _told_to_sleep(normalized, phrase):
            return True
    try:
        from silva.commands.help_phrases import should_yield_to_feature_help

        if should_yield_to_feature_help(text):
            return False
    except Exception:
        pass
    if _SLEEP_QUESTION_RE.match(normalized_raw):
        return False
    for phrase in get_sleep_phrases():
        phrase_norm = _normalize(phrase)
        if normalized == phrase_norm:
            return True
        if phrase_norm in normalized and _told_to_sleep(normalized, phrase_norm):
            return True
    return False


# "sleep mode" only counts when it's an instruction ("sleep mode", "turn on sleep mode", "go into sleep
# mode, silva"), not when you just talk about it ("I was telling my friend about your sleep mode").
_SLEEP_MODE_CMD_RE = re.compile(
    r"^(?:(?:hey )?silva,? )?(?:(?:please |now |ok(?:ay)? |alright |all right )*)"
    r"(?:(?:turn on|switch on|enable|enter|activate|start|go into|go in to|switch to|put yourself (?:in|into)|"
    r"go to|get into|time for|time to go into) )?(?:your )?sleep mode(?: on| now| please| silva| for now| for a bit)*$"
)
_NOT_ME_RE = re.compile(r"\b(?:i'?m|i am|im|we'?re|we are|he'?s|she'?s|they'?re|about|called|named|word|says|mean|means)\s+(?:\w+\s+){0,2}$")
_SUGGEST_RE = re.compile(r"\b(?:how about|what about|why don'?t|why dont|maybe|i think|i want|i need|you can|you could|you should|you need to|you may|"
                         r"you might want to|time (?:for you )?to|go ahead and|it'?s time to|its time to)\s+(?:you\s+)?(?:to\s+)?(?:just\s+)?$")
# someone else (or "I'll") going to sleep in a story: "my dog likes to go to sleep", "I think I'll go to sleep"
_SOMEONE_ELSE_RE = re.compile(r"\b(?:i|ill|i ll|we|well|he|she|they|it|my \w+|his \w+|her \w+|the \w+|likes to|like to|wants to|has to|"
                              r"have to|had to|needs to|used to|tried to|gonna|will|would|did|didnt|cant|never)\s+(?:\w+\s+){0,1}$")
_TAIL_OK = {"now", "silva", "please", "then", "ok", "okay", "for", "a", "bit", "while", "tonight", "idiot", "already", "girl"}


def _told_to_sleep(normalized: str, phrase: str) -> bool:
    """The sleep words were said TO Silva: at the end of what you said, not in the middle of a story."""
    if phrase == "sleep mode":
        return bool(_SLEEP_MODE_CMD_RE.match(normalized))
    at = normalized.rfind(phrase)
    before, after = normalized[:at], normalized[at + len(phrase):].split()
    if len(after) > 3 or any(word not in _TAIL_OK for word in after):
        return False  # more of a sentence after it: she's being told about sleep, not told to sleep
    if _SUGGEST_RE.search(before):  # "how about you go to sleep", "why don't you go to sleep": said to her
        return True
    return not _NOT_ME_RE.search(before) and not _SOMEONE_ELSE_RE.search(before)
