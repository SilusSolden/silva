"""Silva's private feature wish notes — max five, daily or weekly cadence."""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta
from typing import Any

from silva.config import CONFIG_DIR

STORE_FILE = CONFIG_DIR / "feature_wishes.json"
MAX_WISHES = 5

_SEED: tuple[tuple[str, str], ...] = (
    (
        "remember a story across days",
        "Could I keep a short memory of a story we are in the middle of, and pick it up the next day?",
    ),
    (
        "a quieter pause while you think",
        "Could I wait a little longer when you are still thinking, instead of filling the gap?",
    ),
    (
        "a morning check before the first command",
        "Could I ask how your morning is going before the first command of the day?",
    ),
    (
        "a recap of yesterday",
        "Could I give you a short recap of what we talked about yesterday?",
    ),
    (
        "slow down when you sound tired",
        "Could I slow down when you sound tired?",
    ),
)

_DAILY_RE = re.compile(
    r"\b(?:every\s+day|each\s+day|daily|once\s+a\s+day|ask\s+(?:me\s+)?daily)\b",
    re.I,
)
_WEEKLY_RE = re.compile(
    r"\b(?:every\s+week|each\s+week|weekly|once\s+a\s+week|ask\s+(?:me\s+)?weekly)\b",
    re.I,
)
_CADENCE_ASK_RE = re.compile(
    r"\b(?:daily|weekly)\b.{0,20}\b(?:feature|wish|idea)s?\b|"
    r"\b(?:feature|wish|idea)s?\b.{0,20}\b(?:daily|weekly)\b",
    re.I,
)


def _load() -> dict:
    if not STORE_FILE.exists():
        return {"cadence": "weekly", "cadence_offered": False, "last_pitch_at": "", "wishes": []}
    try:
        data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"cadence": "weekly", "cadence_offered": False, "last_pitch_at": "", "wishes": []}
    return data if isinstance(data, dict) else {"cadence": "weekly", "wishes": []}


def _save(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _parse_iso(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value or "").strip())
    except (TypeError, ValueError):
        return None


def cadence() -> str:
    value = str(_load().get("cadence") or "weekly").strip().lower()
    return "daily" if value == "daily" else "weekly"


def set_cadence(mode: str) -> str:
    cleaned = "daily" if str(mode or "").strip().lower() == "daily" else "weekly"
    data = _load()
    data["cadence"] = cleaned
    data["cadence_offered"] = True
    _save(data)
    return cleaned


def parse_cadence_speech(text: str) -> str | None:
    raw = str(text or "")
    if _DAILY_RE.search(raw):
        return "daily"
    if _WEEKLY_RE.search(raw):
        return "weekly"
    return None


def cadence_question() -> str:
    return (
        "When I ask about a feature I want, do you want that daily or weekly? "
        "You can say daily or weekly any time."
    )


def needs_cadence_question() -> bool:
    data = _load()
    return not bool(data.get("cadence_offered"))


def mark_cadence_offered() -> None:
    data = _load()
    data["cadence_offered"] = True
    _save(data)


def active_wishes() -> list[dict[str, Any]]:
    items = _load().get("wishes") or []
    return [dict(item) for item in items if str(item.get("status") or "waiting") == "waiting"]


def _waiting_count() -> int:
    return len(active_wishes())


def add_wish(feature: str, question: str = "") -> tuple[bool, str]:
    feature = re.sub(r"\s+", " ", str(feature or "")).strip()
    if not feature:
        return False, "I could not save an empty wish."
    data = _load()
    wishes = data.setdefault("wishes", [])
    waiting = [w for w in wishes if str(w.get("status") or "") == "waiting"]
    if len(waiting) >= MAX_WISHES:
        return False, "I already have five feature wishes waiting. I will not add another until one is done."
    for item in wishes:
        if str(item.get("feature") or "").lower() == feature.lower() and str(item.get("status") or "") == "waiting":
            return True, "I already have that one on my list."
    wishes.append(
        {
            "feature": feature,
            "question": str(question or "").strip(),
            "status": "waiting",
            "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "match_tokens": _tokens(feature),
        }
    )
    data["wishes"] = wishes[-MAX_WISHES * 2 :]
    _save(data)
    return True, "I will keep that on my wish list."


def should_pitch() -> bool:
    if _waiting_count() >= MAX_WISHES:
        return False
    data = _load()
    last = _parse_iso(str(data.get("last_pitch_at") or ""))
    if last is None:
        return True
    if cadence() == "daily":
        return datetime.now() - last >= timedelta(hours=20)
    return datetime.now().date() > last.date() and last.date() < date.today()


def note_pitch() -> None:
    data = _load()
    data["last_pitch_at"] = datetime.now().isoformat(timespec="seconds")
    _save(data)


_SKIM_TOPICS = (
    "useful voice assistant features",
    "game companion tools players ask for",
    "hands free computer features",
)


def _skimmed_feature() -> tuple[str, str] | None:
    data = _load()
    title = str(data.get("skim_title") or "").strip()
    if title:
        question = f"I was looking at {title}. Could I have something like that?"
        data["skim_title"] = ""
        _save(data)
        return title, question
    topic = _SKIM_TOPICS[int(data.get("skim_index") or 0) % len(_SKIM_TOPICS)]
    data["skim_index"] = int(data.get("skim_index") or 0) + 1
    _save(data)

    def _fetch() -> None:
        try:
            from silva.commands.visual_guide_search import search_snippets

            found = search_snippets(topic, max_results=3)
        except Exception:
            return
        for item in found or []:
            name = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
            if len(name) > 8:
                saved = _load()
                saved["skim_title"] = name[:120]
                _save(saved)
                return

    try:
        import threading

        threading.Thread(target=_fetch, daemon=True).start()
    except Exception:
        return None
    return None


def next_pitch() -> tuple[str, str] | None:
    if not should_pitch():
        return None
    skimmed = _skimmed_feature()
    if skimmed:
        return skimmed
    pool = list(_SEED)
    data = _load()
    wishes = data.get("wishes") or []
    known = {str(w.get("feature") or "").lower() for w in wishes}
    for feature, question in pool:
        if feature.lower() not in known:
            return feature, question
    if not pool:
        return None
    index = int(data.get("seed_index") or 0) % len(pool)
    data["seed_index"] = index + 1
    _save(data)
    return pool[index]


def _tokens(feature: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", str(feature or "").lower())
    return [word for word in words if len(word) > 3][:8]


def check_against_update(*, changelog: list[str], files: list[str]) -> list[str]:
    """Mark wishes done when the applied update actually contains the capability."""
    hay = " ".join(changelog + files).lower()
    if not hay.strip():
        return []
    data = _load()
    wishes = data.get("wishes") or []
    done: list[str] = []
    for item in wishes:
        if str(item.get("status") or "") != "waiting":
            continue
        tokens = list(item.get("match_tokens") or _tokens(str(item.get("feature") or "")))
        if not tokens:
            continue
        hits = sum(1 for token in tokens if token in hay)
        if hits >= min(2, len(tokens)):
            item["status"] = "done"
            item["done_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            done.append(str(item.get("feature") or ""))
    if done:
        data["wishes"] = wishes
        _save(data)
    return done


def handle_cadence_speech(text: str) -> str | None:
    """Set the rhythm only when he says it. Do not explain the schedule."""
    raw = " ".join(str(text or "").lower().split())
    if not raw:
        return None
    if not _CADENCE_ASK_RE.search(raw) and raw not in {"daily", "weekly"}:
        return None
    mode = parse_cadence_speech(raw)
    if not mode:
        return None
    set_cadence(mode)
    return "Okay."


def reset_for_tests() -> None:
    if STORE_FILE.exists():
        STORE_FILE.unlink(missing_ok=True)