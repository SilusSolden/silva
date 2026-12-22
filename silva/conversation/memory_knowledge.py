"""Separate memory-knowledge store for speech style, lessons, and allowed recall."""

from __future__ import annotations

import json
import random
import re
import threading
import time
from difflib import SequenceMatcher
from typing import Any

from silva.config import CONFIG_DIR

STORE_FILE = CONFIG_DIR / "memory_knowledge.json"
_LOCK = threading.Lock()
_MAX_LOG = 120
_MAX_PHRASE_SAMPLES = 48
_RECENT_REPLY: dict[str, list[str]] = {}

_CONTRACTION_RE = re.compile(
    r"\b(?:i'm|you're|we're|they're|it's|don't|can't|won't|didn't|isn't|aren't|gonna|wanna)\b",
    re.I,
)
_QUESTION_START = ("what", "why", "how", "when", "where", "who", "can", "could", "do", "does", "is", "are")


def _key(user_id: str) -> str:
    return str(user_id or "guest")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _load() -> dict:
    if not STORE_FILE.exists():
        return {"users": {}}
    try:
        data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"users": {}}
    return data if isinstance(data, dict) else {"users": {}}


def _save(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _bucket(user_id: str) -> dict:
    with _LOCK:
        data = _load()
        bucket = data.setdefault("users", {}).setdefault(
            _key(user_id),
            {
                "log": [],
                "phrase_samples": [],
                "style": {},
                "blocked_openers": [],
            },
        )
        bucket.setdefault("log", [])
        bucket.setdefault("phrase_samples", [])
        bucket.setdefault("style", {})
        bucket.setdefault("blocked_openers", [])
        return bucket


def log_entry(
    user_id: str,
    kind: str,
    text: str,
    *,
    meta: dict[str, Any] | None = None,
) -> None:
    """Append an update line, command summary, or speech lesson — not small-talk pools."""
    line = re.sub(r"\s+", " ", str(text or "")).strip()
    if not line:
        return
    with _LOCK:
        data = _load()
        bucket = data.setdefault("users", {}).setdefault(_key(user_id), {"log": []})
        items = bucket.setdefault("log", [])
        items.append(
            {
                "kind": str(kind or "note")[:40],
                "text": line[:500],
                "meta": meta or {},
                "at": _now(),
            }
        )
        if len(items) > _MAX_LOG:
            del items[: len(items) - _MAX_LOG]
        _save(data)


def log_speech_lesson(user_id: str, wrong: str, intended: str) -> None:
    wrong = str(wrong or "").strip()
    intended = str(intended or "").strip()
    if not intended:
        return
    log_entry(
        user_id,
        "speech_lesson",
        f"Heard {wrong[:80]}; they meant {intended[:120]}",
        meta={"wrong": wrong[:200], "intended": intended[:200]},
    )


def _style_from_line(text: str) -> dict[str, float]:
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return {}
    words = raw.split()
    lowered = raw.lower()
    return {
        "avg_words": float(len(words)),
        "contractions": 1.0 if _CONTRACTION_RE.search(lowered) else 0.0,
        "questions": 1.0 if raw.endswith("?") or lowered.split()[:1] in [[w] for w in _QUESTION_START] else 0.0,
        "informal": 1.0 if re.search(r"\b(?:yeah|yep|nah|kinda|sorta|lol|haha)\b", lowered) else 0.0,
    }


def observe_user_line(user_id: str, text: str, *, every_nth: int = 1) -> None:
    """Learn how they phrase things from normal conversation — not every utterance."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(value) < 8:
        return
    key = _key(user_id)
    counter = int(getattr(observe_user_line, "_counts", {}).get(key, 0)) + 1
    counts = getattr(observe_user_line, "_counts", {})
    counts[key] = counter
    observe_user_line._counts = counts
    if counter % max(2, every_nth) != 0:
        return
    snap = _style_from_line(value)
    with _LOCK:
        data = _load()
        bucket = data.setdefault("users", {}).setdefault(
            key,
            {"phrase_samples": [], "style": {}},
        )
        samples = bucket.setdefault("phrase_samples", [])
        samples.append({"text": value[:220], "at": _now(), "style": snap})
        if len(samples) > _MAX_PHRASE_SAMPLES:
            del samples[: len(samples) - _MAX_PHRASE_SAMPLES]
        style = bucket.setdefault("style", {})
        for name, amount in snap.items():
            prev = float(style.get(name) or 0.0)
            style[name] = round(prev * 0.82 + float(amount) * 0.18, 3)
        _save(data)


def style_guidance(user_id: str) -> dict[str, float]:
    bucket = _bucket(user_id)
    return dict(bucket.get("style") or {})


# A memory is injected only when most of the question's content words are in it.
MEMORY_MIN_SCORE = 0.62
_MEMORY_STOP = frozenset(
    {
        "a", "an", "the", "i", "you", "your", "me", "my", "to", "of", "and", "or",
        "is", "are", "was", "were", "it", "that", "this", "what", "why", "how",
        "when", "where", "who", "do", "did", "does", "can", "could", "would",
        "should", "just", "for", "with", "about", "on", "in", "be", "have",
    }
)


def _memory_words(text: str) -> set[str]:
    return {
        word
        for word in re.findall(r"[a-z0-9']+", str(text or "").lower())
        if word not in _MEMORY_STOP and len(word) > 2
    }


def memory_score(query: str, text: str) -> float:
    """1.0 when the question's content is in the memory. Loose overlap stays low."""
    query_words = _memory_words(query)
    memory_words = _memory_words(text)
    if not query_words or not memory_words:
        return 0.0
    overlap = len(query_words & memory_words) / len(query_words)
    ratio = SequenceMatcher(
        None,
        " ".join(sorted(query_words)),
        " ".join(sorted(memory_words)),
    ).ratio()
    return round((0.75 * overlap) + (0.25 * ratio), 3)


def relevant_memories(
    user_id: str,
    query: str,
    *,
    min_score: float = MEMORY_MIN_SCORE,
    limit: int = 3,
) -> list[str]:
    """Old notes are used only on a strong match. Otherwise return nothing."""
    bucket = _bucket(user_id)
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for item in bucket.get("log") or []:
        text = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        key = text.lower()
        if not text or key in seen:
            continue
        score = memory_score(query, text)
        if score < min_score:
            continue
        seen.add(key)
        scored.append((score, text))
    scored.sort(key=lambda row: row[0], reverse=True)
    return [text for _score, text in scored[: max(0, limit)]]


def _too_similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.82


def vary_reply(reply: str, user_id: str) -> str:
    """Avoid saying the same sentence shape twice in a row."""
    text = str(reply or "").strip()
    if not text:
        return text
    key = _key(user_id)
    recent = _RECENT_REPLY.setdefault(key, [])
    if recent and _too_similar(text, recent[-1]):
        alts = (
            text.replace("Do you want", "Would you like").replace("What do you", "What would you"),
            text.replace("Alright", "Okay").replace("I hear that", "I get that"),
            text.replace(" stay ", " keep ").replace("Should we", "Want to"),
        )
        for alt in alts:
            alt = alt.strip()
            if alt and alt != text and not _too_similar(alt, recent[-1]):
                text = alt
                break
    recent.append(text)
    _RECENT_REPLY[key] = recent[-6:]
    return text


def tint_reply(reply: str, user_id: str) -> str:
    """Color replies from learned style — never copy the user verbatim."""
    text = str(reply or "").strip()
    if not text:
        return text
    guide = style_guidance(user_id)
    if not guide:
        return text
    informal = float(guide.get("informal") or 0.0)
    contractions = float(guide.get("contractions") or 0.0)
    avg_words = float(guide.get("avg_words") or 0.0)
    if informal >= 0.35 and random.random() < 0.25:
        text = text.replace("All right", "Alright").replace("Yes,", "Yeah,")
    if contractions >= 0.4 and random.random() < 0.35:
        text = (
            text.replace("I am ", "I'm ")
            .replace("you are ", "you're ")
            .replace("do not ", "don't ")
            .replace("cannot ", "can't ")
        )
    try:
        from silva.conversation.crosschat_memory import is_whole

        whole = is_whole(text)
    except Exception:
        whole = False
    if avg_words and avg_words < 9 and len(text.split()) > 16 and not whole and random.random() < 0.3:
        parts = re.split(r"(?<=[.!?])\s+", text)
        text = parts[0].strip() if parts else text
        if text and not text.endswith((".", "!", "?")):
            text += "."
    return text


def reset_for_tests() -> None:
    _RECENT_REPLY.clear()
    observe_user_line._counts = {}