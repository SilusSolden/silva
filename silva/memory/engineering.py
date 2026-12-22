"""Engineering memory: problems found in your projects, fixes applied, and lessons.

Kept in ~/.silva/memory/engineering.json. Used to recognise a problem she has seen before
("this came up in the Catapult project too") and to log what was improved.
"""

from __future__ import annotations

import json
import re
import threading
import time

from silva.config import CONFIG_DIR

FILE = CONFIG_DIR / "memory" / "engineering.json"
_LOCK = threading.Lock()


def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def _key(title: str) -> str:
    """'Catapult Base could snap' and 'Lid could snap' are the same kind of problem."""
    text = title.lower()
    for kind in ("could snap", "floppy", "tip over", "knocked over", "layer line", "shear", "too thin", "holds the pivot",
                 "electrical problem", "stall", "lithium", "below what the motor", "more than the motors", "usb alone"):
        if kind in text:
            return kind
    return re.sub(r"[^a-z ]", "", text)[:40]


def remember_review(project: str, findings: list[dict]) -> dict[str, list[str]]:
    """Log the problems; returns {title: [other projects where the same kind of problem came up]}."""
    seen: dict[str, list[str]] = {}
    with _LOCK:
        data = _load()
        problems = data.setdefault("problems", {})
        for f in findings:
            if f["level"] == "good":
                continue
            key = _key(f["title"])
            where = problems.setdefault(key, [])
            others = sorted({w["project"] for w in where if w["project"] != project})
            if others:
                seen[f["title"]] = others
            if not any(w["project"] == project and w["title"] == f["title"] for w in where):
                where.append({"project": project, "title": f["title"], "t": time.time()})
            problems[key] = where[-30:]
        _save(data)
    return seen


def log_fix(project: str, what: str) -> None:
    with _LOCK:
        data = _load()
        data.setdefault("fixes", []).append({"project": project, "what": what, "t": time.time()})
        data["fixes"] = data["fixes"][-300:]
        _save(data)


def lessons(limit: int = 5) -> list[str]:
    """The kinds of problem that keep coming up, most common first."""
    data = _load()
    rows = sorted(((len(v), k) for k, v in (data.get("problems") or {}).items()), reverse=True)
    return [f"{k} ({n} times)" for n, k in rows[:limit] if n > 1]
