"""Each profile chooses its own model. VTube Studio stays disconnected until they ask."""

from __future__ import annotations

import json
import re

from silva.config import CONFIG_DIR

_SAFE = re.compile(r"[^a-z0-9_-]+")


def _path(user_id: str):
    safe = _SAFE.sub("", str(user_id or "guest").lower()) or "guest"
    return CONFIG_DIR / "avatars" / f"{safe}.json"


def _empty() -> dict:
    return {"enabled": False, "plugin": False, "model_path": "", "title": ""}


def load_user_avatar(user_id: str) -> dict:
    data = _empty()
    path = _path(user_id)
    if not path.exists():
        return data
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return data
    if isinstance(raw, dict):
        data.update({key: raw[key] for key in data if key in raw})
    data["enabled"] = bool(data.get("enabled"))
    data["plugin"] = False
    data["model_path"] = str(data.get("model_path") or "")
    data["title"] = str(data.get("title") or "")
    return data


def save_user_avatar(user_id: str, data: dict) -> dict:
    path = _path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = _empty()
    stored.update({key: data.get(key, stored[key]) for key in stored})
    stored["plugin"] = False
    path.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    return stored


def set_user_avatar(user_id: str, *, enabled: bool, model_path: str = "", title: str = "") -> dict:
    current = load_user_avatar(user_id)
    current["enabled"] = bool(enabled)
    current["plugin"] = False
    if model_path:
        current["model_path"] = model_path
    if title:
        current["title"] = title
    return save_user_avatar(user_id, current)


def active_model_enabled() -> bool:
    try:
        from silva.users.manager import get_active_user

        user = get_active_user() or {}
    except Exception:
        return False
    return bool(load_user_avatar(str(user.get("id") or "")).get("enabled"))


def plugin_allowed() -> bool:
    """Connect only after this profile turns a model on. Startup stays disconnected."""
    return active_model_enabled()
