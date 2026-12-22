"""How a line is spoken.

The thought stays hers. What changes is the order, the join, and the
next beat, so the same idea does not come out in one frozen sentence.
Command lines keep their facts and only change shape.
"""

from __future__ import annotations

import re
import sys
import threading
from pathlib import Path
from silva.config import CONFIG_DIR

HINGES: tuple[str, ...] = (
    "and I stay on it",
    "so I don't skip ahead",
    "which pulls the next thought in",
    "and the next beat is right there",
    "so I keep my place",
    "which is the part I don't drop",
    "and I catch what follows",
    "so the thought finishes",
    "which turns me toward the rest",
    "and I hold the thread",
)

SHAPE_COUNT = 6
HINGE_COUNT = len(HINGES)

_LOCK = threading.Lock()
_OPINION_CURSOR = 0
_COMMAND_CURSOR = 0
_LOADED = False
_LAST_OPENING = ""

_HOLD_RE = re.compile(
    r"\b(?:going to sleep|stopped\.?$|wake up|access to that profile is blocked|"
    r"request cancelled)\b",
    re.I,
)
_DIGIT_RE = re.compile(r"\d")
_STALE_RE = re.compile(
    r"^(?:oh,\s*)?i (?:felt|feel) that\.\s*|^i hear you\.\s*",
    re.I,
)

_CONTRACT = (
    ("I will ", "I'll "),
    ("I am ", "I'm "),
    ("do not ", "don't "),
    ("cannot ", "can't "),
    ("it is ", "it's "),
    ("It is ", "It's "),
    ("is not ", "isn't "),
    ("are not ", "aren't "),
    ("does not ", "doesn't "),
    ("I have ", "I've "),
)
_EXPAND = tuple((dst, src) for src, dst in _CONTRACT)


def second_count(thought_count: int) -> int:
    return max(1, thought_count - 1)


def frame_span(thought_count: int, closer_count: int) -> int:
    return thought_count * closer_count * SHAPE_COUNT * second_count(thought_count)


def speak_sentence(text: str) -> str:
    sentence = " ".join(str(text or "").split()).strip()
    if not sentence:
        return ""
    sentence = sentence[0].upper() + sentence[1:]
    if sentence[-1] not in ".!?":
        sentence += "."
    return sentence


def opening_of(line: str, subject: str = "") -> str:
    head = str(line or "").split(".")[0].strip().lower()
    head = head.split(",")[0].strip()
    name = " ".join(str(subject or "").lower().split())
    if name:
        head = head.replace(name, " ")
    return " ".join(head.split())


def repeats_opening(line: str, subject: str = "") -> bool:
    opening = opening_of(line, subject)
    return bool(opening) and opening == _LAST_OPENING


def remember_opening(line: str, subject: str = "") -> None:
    global _LAST_OPENING
    _LAST_OPENING = opening_of(line, subject)


def assemble(thought: str, closer: str, second: str, shape: int) -> str:
    """Her own sentences, in a different order. Nothing extra is glued on."""
    first = speak_sentence(thought)
    end = speak_sentence(closer)
    other = speak_sentence(second)
    patterns = (
        f"{first} {other} {end}",
        f"{other} {first} {end}",
        f"{end} {first} {other}",
        f"{first} {end} {other}",
        f"{other} {end} {first}",
        f"{end} {other} {first}",
    )
    return patterns[shape % len(patterns)]


def _persist_ok() -> bool:
    return "unittest" not in sys.modules


def _path() -> Path:
    return CONFIG_DIR / "speech_cursor.txt"


def _read_cursors() -> tuple[int, int]:
    try:
        raw = _path().read_text(encoding="utf-8").split()
        opinion = int(raw[0]) if raw else 0
        command = int(raw[1]) if len(raw) > 1 else 0
        return max(0, opinion), max(0, command)
    except (OSError, ValueError):
        return 0, 0


def _write_cursors(opinion: int, command: int) -> None:
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{opinion} {command}\n", encoding="utf-8")
    except OSError:
        return


def _load() -> None:
    global _LOADED, _OPINION_CURSOR, _COMMAND_CURSOR
    if _LOADED:
        return
    _LOADED = True
    if _persist_ok():
        _OPINION_CURSOR, _COMMAND_CURSOR = _read_cursors()


def take_opinion_index(span: int) -> int:
    global _OPINION_CURSOR
    if span <= 0:
        return 0
    with _LOCK:
        _load()
        index = _OPINION_CURSOR % span
        _OPINION_CURSOR += 1
        if _persist_ok():
            _write_cursors(_OPINION_CURSOR, _COMMAND_CURSOR)
        return index


def _take_command_index() -> int:
    global _COMMAND_CURSOR
    with _LOCK:
        _load()
        index = _COMMAND_CURSOR
        _COMMAND_CURSOR += 1
        if _persist_ok():
            _write_cursors(_OPINION_CURSOR, _COMMAND_CURSOR)
        return index


def reset_for_tests() -> None:
    global _OPINION_CURSOR, _COMMAND_CURSOR, _LOADED, _LAST_OPENING
    with _LOCK:
        _OPINION_CURSOR = 0
        _COMMAND_CURSOR = 0
        _LOADED = True
        _LAST_OPENING = ""


def _flex(sentence: str, mode: int) -> str:
    text = sentence.strip()
    pairs = _CONTRACT if mode % 3 == 1 else _EXPAND if mode % 3 == 2 else ()
    for src, dst in pairs:
        text = text.replace(src, dst)
    return text


def _finish(sentence: str) -> str:
    text = sentence.strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


def cast_spoken(text: str) -> str:
    """Drop a stale opener if one is still stuck on the front. Leave the rest of her line."""
    raw = str(text or "").strip()
    cleaned = _STALE_RE.sub("", raw).strip()
    return cleaned or raw
