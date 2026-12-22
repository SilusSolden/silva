"""Save and load projects. Both Silva and her screen use this, so every write is atomic
(a temp file renamed over the old one) and every change re-reads the file first.

A project (project.json):
  name, brief, created, updated
  plan:    [{"text": str, "done": bool}]
  phases:  [{"name": str, "tasks": [{"text": str, "done": bool}]}]   (3 phases)
  parts:   [{"id", "name", "kind": "print"|"buy", "qty", "material", "desc",
             "color", "shapes": [{"type": "box"|"cylinder"|"cup", ...sizes in mm..., "pos": [x, y, z]}]}]
  ideas:   [str]
  next:    [str]                     next steps
  refs:    [{"file", "title", "source"}]   reference pictures (in refs/)
  activity:[{"t": time, "text": str}]      design activity log (newest last)
  version: int                       design version, +1 on every design change
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from silva.config import CONFIG_DIR

ROOT = CONFIG_DIR / "projects"
CURRENT_FILE = ROOT / "current.txt"
_LOCK = threading.RLock()

DEFAULT_PHASES = (
    ("Phase 1", ("Research", "Sketch", "Parts list")),
    ("Phase 2", ("Build", "Wiring", "Code")),
    ("Phase 3", ("Test", "Tune", "Film")),
)


def slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    return text[:48] or "project"


def folder(slug_name: str) -> Path:
    return ROOT / slug(slug_name)


def _file(slug_name: str) -> Path:
    return folder(slug_name) / "project.json"


def blank(name: str, brief: str = "") -> dict[str, Any]:
    now = time.time()
    return {
        "name": str(name).strip() or "New project",
        "brief": str(brief or "").strip(),
        "created": now,
        "updated": now,
        "plan": [],
        "phases": [{"name": p, "tasks": [{"text": t, "done": False} for t in tasks]} for p, tasks in DEFAULT_PHASES],
        "parts": [],
        "ideas": [],
        "next": [],
        "refs": [],
        "activity": [],
        "version": 0,
        "status": "",
        "history": [],
    }


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    base = blank(str(data.get("name") or "Project"))
    for key, value in base.items():
        if key not in data or type(data[key]) is not type(value) and not (isinstance(value, float) and isinstance(data[key], int)):
            data[key] = value
    return data


def load(slug_name: str) -> dict[str, Any] | None:
    path = _file(slug_name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    data = _clean(data)
    data["slug"] = slug(slug_name)
    return data


def save(data: dict[str, Any]) -> str:
    name = data.get("slug") or slug(data.get("name", ""))
    data = dict(data)
    data["slug"] = name
    data["updated"] = time.time()
    data["activity"] = list(data.get("activity") or [])[-60:]
    path = _file(name)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".project-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
            for attempt in range(5):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:  # the other program is reading it right now (Windows)
                    time.sleep(0.05 * (attempt + 1))
            else:
                os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    _write_plan_note(data)
    return name


def change(slug_name: str, edit: Callable[[dict[str, Any]], Any]) -> dict[str, Any] | None:
    """Re-read, edit, save. Returns the saved project (or None if it doesn't exist)."""
    with _LOCK:
        data = load(slug_name)
        if data is None:
            return None
        edit(data)
        save(data)
        return data


def create(name: str, brief: str = "") -> dict[str, Any]:
    base = slug(name)
    name_slug, n = base, 2
    while _file(name_slug).exists():
        name_slug, n = f"{base}-{n}", n + 1
    data = blank(name, brief)
    data["slug"] = name_slug
    save(data)
    set_current(name_slug)
    return data


def all_projects() -> list[dict[str, Any]]:
    rows = []
    if ROOT.is_dir():
        for child in ROOT.iterdir():
            if (child / "project.json").is_file():
                data = load(child.name)
                if data:
                    rows.append(data)
    rows.sort(key=lambda d: d.get("updated", 0), reverse=True)
    return rows


def find(spoken: str) -> dict[str, Any] | None:
    """The project whose name best matches what was said."""
    words = set(re.findall(r"[a-z0-9]+", str(spoken or "").lower())) - {"the", "a", "an", "my", "project", "called", "named"}
    best, score = None, 0.0
    for data in all_projects():
        have = set(re.findall(r"[a-z0-9]+", data["name"].lower()))
        if not have or not words:
            continue
        same = len(words & have)
        overlap = 0.7 * same / len(words) + 0.3 * same / len(have)  # "propeller" finds "Tiny Propeller Motor"
        if overlap > score:
            best, score = data, overlap
    return best if score >= 0.5 else None


def current() -> dict[str, Any] | None:
    try:
        name = CURRENT_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        name = ""
    data = load(name) if name else None
    if data is None:
        rows = all_projects()
        data = rows[0] if rows else None
    return data


def set_current(slug_name: str) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    CURRENT_FILE.write_text(slug(slug_name), encoding="utf-8")


def delete(slug_name: str) -> bool:
    """Moves a project to projects/_deleted (kept, never erased)."""
    src = folder(slug_name)
    if not src.is_dir():
        return False
    bin_dir = ROOT / "_deleted"
    bin_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(bin_dir / f"{src.name}-{int(time.time())}"))
    return True


def keep_version(data: dict[str, Any]) -> None:
    """Remember the parts as they are now, so "undo" can bring them back (last 15 kept)."""
    import copy

    history = list(data.get("history") or [])
    history.append({"version": int(data.get("version", 0)), "parts": copy.deepcopy(data.get("parts") or [])})
    data["history"] = history[-15:]


def undo(data: dict[str, Any]) -> bool:
    """Put back the design from before the last change. False if there's nothing to undo."""
    history = list(data.get("history") or [])
    if not history:
        return False
    last = history.pop()
    data["history"] = history
    data["parts"] = last.get("parts") or []
    data["version"] = int(data.get("version", 0)) + 1
    note(data, f"Undo: back to the design from version {last.get('version', '?')}")
    return True


def restore(spoken: str) -> dict[str, Any] | None:
    """Bring back the newest deleted project whose name matches."""
    bin_dir = ROOT / "_deleted"
    if not bin_dir.is_dir():
        return None
    words = set(re.findall(r"[a-z0-9]+", str(spoken or "").lower())) - {"the", "my", "project"}
    best, score = None, 0.0
    for path in sorted(bin_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            name = json.loads((path / "project.json").read_text(encoding="utf-8")).get("name", path.name)
        except (OSError, ValueError):
            continue
        have = set(re.findall(r"[a-z0-9]+", name.lower()))
        same = len(words & have)
        value = same / max(1, len(words)) if have else 0
        if value > score:
            best, score = (path, name), value
    if not best or score < 0.5:
        return None
    path, name = best
    target = ROOT / slug(name)
    n = 2
    while target.exists():
        target = ROOT / f"{slug(name)}-{n}"
        n += 1
    shutil.move(str(path), str(target))
    set_current(target.name)
    return load(target.name)


def note(data: dict[str, Any], text: str) -> None:
    data.setdefault("activity", []).append({"t": time.time(), "text": str(text)[:200]})


def files(slug_name: str) -> list[Path]:
    base = folder(slug_name)
    if not base.is_dir():
        return []
    rows = [p for p in base.rglob("*") if p.is_file() and not p.name.startswith(".") and p.name != "project.json"]
    return sorted(rows, key=lambda p: (p.parent != base, str(p).lower()))


def safe_sub(slug_name: str, sub: str = "") -> Path:
    """A folder inside the project (never outside it)."""
    base = folder(slug_name).resolve()
    target = (base / str(sub or "").replace("\\", "/").strip("/")).resolve()
    return target if target == base or base in target.parents else base


def make_folder(slug_name: str, name: str, inside: str = "") -> Path | None:
    clean = re.sub(r"[^\w .-]+", "", str(name or "")).strip(" .")[:60]
    if not clean:
        return None
    path = safe_sub(slug_name, inside) / clean
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_folder(slug_name: str, sub: str = "") -> tuple[list[Path], list[Path]]:
    """(folders, files) directly inside a project folder."""
    here = safe_sub(slug_name, sub)
    if not here.is_dir():
        return [], []
    rows = [p for p in here.iterdir() if not p.name.startswith(".") and p.name not in ("project.json",)]
    return (sorted([p for p in rows if p.is_dir()], key=lambda p: p.name.lower()),
            sorted([p for p in rows if p.is_file()], key=lambda p: p.name.lower()))


def find_folder(slug_name: str, spoken: str) -> str:
    """Relative path of the project folder whose name best matches what was said ("" if none)."""
    base = folder(slug_name)
    words = set(re.findall(r"[a-z0-9]+", str(spoken or "").lower())) - {"the", "my", "folder", "a", "open", "show"}
    best, score = "", 0.0
    for path in base.rglob("*"):
        if path.is_dir() and not path.name.startswith("."):
            have = set(re.findall(r"[a-z0-9]+", path.name.lower()))
            same = len(words & have)
            value = same / max(1, len(have | words))
            if same and value > score:
                best, score = path.relative_to(base).as_posix(), value
    return best


def add_file(slug_name: str, source: str | Path, inside: str = "files") -> Path | None:
    src = Path(source)
    if not src.is_file():
        return None
    dest_dir = safe_sub(slug_name, inside)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    n = 2
    while dest.exists():
        dest = dest_dir / f"{src.stem} ({n}){src.suffix}"
        n += 1
    shutil.copy2(src, dest)
    return dest


def _write_plan_note(data: dict[str, Any]) -> None:
    """Plan.md beside the project, so it opens in any text editor."""
    lines = [f"# {data.get('name', 'Project')}", ""]
    if data.get("brief"):
        lines += ["## Project brief", data["brief"], ""]
    if data.get("plan"):
        lines.append("## Plan")
        lines += [f"- [{'x' if s.get('done') else ' '}] {s.get('text', '')}" for s in data["plan"]]
        lines.append("")
    for phase in data.get("phases") or []:
        lines.append(f"## {phase.get('name', 'Phase')}")
        lines += [f"- [{'x' if t.get('done') else ' '}] {t.get('text', '')}" for t in phase.get("tasks") or []]
        lines.append("")
    if data.get("parts"):
        lines.append("## Parts")
        for part in data["parts"]:
            lines.append(f"- {part.get('qty', 1)} x {part.get('name', 'Part')} ({part.get('kind', 'print')})")
        lines.append("")
    if data.get("ideas"):
        lines.append("## Ideas")
        lines += [f"- {idea}" for idea in data["ideas"]]
    try:
        (folder(data["slug"]) / "Plan.md").write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    except (OSError, KeyError):
        pass
