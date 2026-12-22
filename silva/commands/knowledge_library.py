"""Food library. Every stored item is filed here with its pictures, memory, and logs."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import log_error, log_info

LIBRARY_DIR = CONFIG_DIR / "knowledge" / "library"
INDEX_FILE = LIBRARY_DIR / "index.json"
_STOP = {
    "a", "an", "the", "of", "on", "in", "for", "to", "and", "about", "information",
    "info", "item", "food", "meal", "this", "that", "with", "from",
}


def library_dir() -> Path:
    pictures = LIBRARY_DIR / "pictures"
    pictures.mkdir(parents=True, exist_ok=True)
    return LIBRARY_DIR


def file_item(recipe, *, user_id: str = "") -> dict:
    """Copy the full pictures into the library and tie the card to memory and the logs."""
    library_dir()
    name = str(getattr(recipe, "name", "") or getattr(recipe, "what_it_is", "") or "Untitled item").strip()
    item_id = str(getattr(recipe, "id", "") or _slug(name))
    folder = LIBRARY_DIR / "pictures" / item_id
    folder.mkdir(parents=True, exist_ok=True)
    pictures: list[str] = []
    roles = list(getattr(recipe, "picture_roles", []) or [])
    for index, source in enumerate(list(getattr(recipe, "image_paths", []) or [])):
        src = Path(str(source))
        if not src.is_file():
            continue
        dest = folder / f"{index:02d}-{_slug(roles[index] if index < len(roles) else 'picture')}{src.suffix.lower() or '.png'}"
        try:
            shutil.copy2(src, dest)
        except OSError:
            continue
        pictures.append(str(dest))
    card = {
        "id": item_id,
        "name": name,
        "meal_kind": str(getattr(recipe, "meal_kind", "") or ""),
        "what_it_is": str(getattr(recipe, "what_it_is", "") or name),
        "label_text": str(getattr(recipe, "label_text", "") or ""),
        "label_health": dict(getattr(recipe, "label_health", {}) or {}),
        "from_scratch": str(getattr(recipe, "from_scratch", "") or ""),
        "instructions": str(getattr(recipe, "instructions", "") or ""),
        "pictures": pictures,
        "picture_roles": roles[: len(pictures)],
        "recipe_id": item_id,
    }
    path = LIBRARY_DIR / f"{_slug(name)}-{item_id[:8]}.json"
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    _index_card(card, path)
    body = spoken_library_item(card)
    _file_knowledge(name, card, body)
    _file_memory(user_id or _active_user_id(), card, body)
    log_info(f"Knowledge library filed {name} ({card.get('meal_kind') or 'unsorted'}) with {len(pictures)} pictures")
    return card


def lookup_library(query: str) -> dict | None:
    """Find a filed item by name. The card includes the full picture paths."""
    words = [word for word in re.findall(r"[a-z0-9]+", str(query or "").lower()) if word not in _STOP and len(word) > 2]
    if not words:
        return None
    best: dict | None = None
    best_score = 0.0
    for row in _load_index().get("items", []):
        name = str(row.get("name") or "").lower()
        kind = str(row.get("meal_kind") or "").lower()
        blob = f"{name} {kind}"
        hits = sum(1 for word in words if word in blob)
        score = hits / len(words)
        if score > best_score:
            best_score = score
            best = row
    if best is None or best_score < 0.6:
        return None
    path = Path(str(best.get("path") or ""))
    if not path.is_file():
        return dict(best)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(best)
    return data if isinstance(data, dict) else dict(best)


def spoken_library_item(card: dict) -> str:
    name = str(card.get("name") or "that item")
    kind = str(card.get("meal_kind") or "").strip()
    parts = [f"{name} is a {kind}." if kind else f"{name} is filed in the knowledge library."]
    health = card.get("label_health") or {}
    bits = []
    if health.get("calories"):
        bits.append(f"{health['calories']} calories")
    if health.get("protein"):
        bits.append(f"{health['protein']} of protein")
    if health.get("fat"):
        bits.append(f"{health['fat']} of fat")
    if health.get("sodium"):
        bits.append(f"{health['sodium']} of sodium")
    if bits:
        parts.append("The label says " + ", ".join(bits) + ".")
    elif card.get("label_text"):
        parts.append("The package label is stored with it.")
    pictures = [path for path in card.get("pictures") or [] if path]
    if pictures:
        parts.append(f"{len(pictures)} full pictures are in the knowledge library, starting with the front of the package.")
    return " ".join(parts)


def _file_knowledge(name: str, card: dict, body: str) -> None:
    try:
        from silva.commands.knowledge_store import save_knowledge

        kind = str(card.get("meal_kind") or "food")
        cards = "\n\n".join(part for part in (card.get("from_scratch"), card.get("instructions")) if part)
        save_knowledge(name, "\n\n".join(part for part in (body, cards, _picture_note(card)) if part), category=_slug(kind) or "food")
    except Exception as exc:
        log_error("Knowledge library text save failed", exc=exc)


def _file_memory(user_id: str, card: dict, body: str) -> None:
    try:
        from silva.conversation.memory_knowledge import log_entry

        log_entry(
            user_id or "guest",
            "library",
            body,
            meta={
                "library_id": card.get("id") or "",
                "meal_kind": card.get("meal_kind") or "",
                "pictures": list(card.get("pictures") or []),
            },
        )
    except Exception as exc:
        log_error("Knowledge library memory save failed", exc=exc)


def _picture_note(card: dict) -> str:
    lines = ["", "Pictures:"]
    roles = list(card.get("picture_roles") or [])
    for index, path in enumerate(card.get("pictures") or []):
        role = roles[index] if index < len(roles) else "picture"
        lines.append(f"- {role}: {path}")
    return "\n".join(lines) if len(lines) > 2 else ""


def _index_card(card: dict, path: Path) -> None:
    data = _load_index()
    items = [row for row in data.get("items", []) if str(row.get("id") or "") != str(card.get("id") or "")]
    items.append(
        {
            "id": card.get("id") or "",
            "name": card.get("name") or "",
            "meal_kind": card.get("meal_kind") or "",
            "path": str(path),
            "pictures": list(card.get("pictures") or []),
        }
    )
    data["items"] = items[-500:]
    try:
        INDEX_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as exc:
        log_error("Knowledge library index save failed", exc=exc)


def _load_index() -> dict:
    if not INDEX_FILE.exists():
        return {"items": []}
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"items": []}
    if not isinstance(data, dict):
        return {"items": []}
    data.setdefault("items", [])
    return data


def _active_user_id() -> str:
    try:
        from silva.users.manager import get_active_user

        return str(get_active_user().get("id") or "guest")
    except Exception:
        return "guest"


def _slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(name or "").strip().lower()).strip("-")
    return text[:72] or "item"
