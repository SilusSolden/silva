"""Saved placement and open-phrase corrections. Applied on the next live call."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime

from silva.config import CONFIG_DIR

_LOCK = threading.RLock()
_STORE = CONFIG_DIR / "live_fixes.json"
_VAGUE = {"this", "that", "here", "there", "it", "thing"}

_PLACE_RE = re.compile(
    r"\b(?:remember\s+)?(?:the\s+)?(?P<what>[a-z0-9][\w\s]{1,40}?)\s+goes\s+(?:on|to|in|at)\s+(?P<where>.+)$",
    re.I,
)
_OPEN_RE = re.compile(
    r"\bwhen i (?:say|type|tell you)\s+(?P<phrase>.+?)\s+(?:it\s+)?(?:opens?|show|shows|start|starts)\s+(?:the\s+)?(?P<what>.+)$"
    r"|\b(?P<what2>.+?)\s+is supposed to open when i (?:say|type)\s+(?P<phrase2>.+)$",
    re.I,
)


def set_store_path(path) -> None:
    global _STORE
    _STORE = path


def _load() -> dict:
    if not _STORE.is_file():
        return {"placements": [], "opens": []}
    try:
        data = json.loads(_STORE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"placements": [], "opens": []}
    if not isinstance(data, dict):
        return {"placements": [], "opens": []}
    data.setdefault("placements", [])
    data.setdefault("opens", [])
    return data


def _save(data: dict) -> None:
    _STORE.parent.mkdir(parents=True, exist_ok=True)
    _STORE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _clean(text: str) -> str:
    return " ".join(str(text or "").strip(" .").split())


def _specific(text: str) -> bool:
    words = [word for word in _clean(text).lower().split() if word not in _VAGUE]
    return len(" ".join(words)) >= 3


def remember_placement(what: str, where: str) -> dict:
    row = {
        "what": _clean(what),
        "where": _clean(where),
        "saved": datetime.now().isoformat(timespec="seconds"),
    }
    with _LOCK:
        data = _load()
        kept = [
            item
            for item in data["placements"]
            if str(item.get("what") or "").lower() != row["what"].lower()
        ]
        kept.append(row)
        data["placements"] = kept[-40:]
        _save(data)
    _apply_known_place(row["what"], row["where"])
    return row


def remember_open(phrase: str, what: str) -> dict:
    row = {
        "phrase": _clean(phrase),
        "what": _clean(what),
        "saved": datetime.now().isoformat(timespec="seconds"),
    }
    with _LOCK:
        data = _load()
        kept = [
            item
            for item in data["opens"]
            if str(item.get("phrase") or "").lower() != row["phrase"].lower()
        ]
        kept.append(row)
        data["opens"] = kept[-40:]
        _save(data)
    return row


def placements() -> list[dict]:
    with _LOCK:
        return [dict(item) for item in _load().get("placements", []) if isinstance(item, dict)]


def opens() -> list[dict]:
    with _LOCK:
        return [dict(item) for item in _load().get("opens", []) if isinstance(item, dict)]


def match_open_phrase(text: str) -> dict | None:
    raw = _clean(text).lower()
    if not raw:
        return None
    for row in opens():
        phrase = str(row.get("phrase") or "").lower()
        if phrase and phrase in raw:
            return row
    return None


def parse_live_fix(text: str) -> tuple[str, dict] | None:
    raw = _clean(text)
    if not raw:
        return None
    opened = _OPEN_RE.search(raw)
    if opened:
        phrase = opened.group("phrase") or opened.group("phrase2")
        what = opened.group("what") or opened.group("what2")
        if _specific(phrase) and _specific(what):
            return "open", {"phrase": _clean(phrase), "what": _clean(what)}
    placed = _PLACE_RE.search(raw)
    if placed and _specific(placed.group("what")) and _specific(placed.group("where")):
        return "place", {"what": _clean(placed.group("what")), "where": _clean(placed.group("where"))}
    return None


def _apply_known_place(what: str, where: str) -> None:
    lowered = f"{what} {where}".lower()
    if "weather" not in lowered:
        return
    place = "primary"
    if "second" in lowered:
        place = "second"
    elif "main" in lowered or "first" in lowered or "primary" in lowered:
        place = "primary"
    else:
        return
    try:
        from silva.gui.monitors import save_weather_popup_place

        save_weather_popup_place(place, replace=False)
    except Exception:
        return
