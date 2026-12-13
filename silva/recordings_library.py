"""Folder Silva uses for recordings she saves, and the list of every folder she has used."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path

from silva.config import CONFIG_DIR, load_config, save_config

_LOCK = threading.Lock()
_pending = False
_declined_this_session = False

_MEDIA_SUFFIXES = {".mp4", ".wav", ".webm", ".mkv", ".avi", ".mov", ".m4a", ".png", ".jpg", ".jpeg"}


def default_recordings_dir() -> Path:
    return CONFIG_DIR / "captures" / "videos"


def current_recordings_dir() -> Path | None:
    raw = str(load_config().get("recordings_dir") or "").strip()
    if not raw:
        return None
    return Path(raw).expanduser()


def known_recording_dirs() -> list[Path]:
    config = load_config()
    found: list[Path] = []
    seen: set[str] = set()

    def _add(path: Path) -> None:
        try:
            key = str(path.expanduser().resolve()).lower()
        except OSError:
            key = str(path).lower()
        if key in seen:
            return
        seen.add(key)
        found.append(Path(path).expanduser())

    chosen = current_recordings_dir()
    if chosen is not None:
        _add(chosen)
    for item in config.get("recordings_dirs") or []:
        text = str(item or "").strip()
        if text:
            _add(Path(text))
    _add(default_recordings_dir())
    _add(CONFIG_DIR / "word_pronunciations")
    _add(CONFIG_DIR / "phrase_recordings")
    _add(CONFIG_DIR / "planner" / "screen_finds")
    _add(CONFIG_DIR / "measurements" / "screenshots")
    return found


def remember_used_dir(path: Path) -> None:
    folder = Path(path).expanduser()
    with _LOCK:
        config = load_config()
        known = [str(item) for item in (config.get("recordings_dirs") or []) if str(item).strip()]
        text = str(folder)
        if text not in known:
            known.append(text)
        config["recordings_dirs"] = known
        save_config(config)


def set_recordings_dir(path: Path) -> Path:
    folder = Path(path).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        config = load_config()
        config["recordings_dir"] = str(folder)
        known = [str(item) for item in (config.get("recordings_dirs") or []) if str(item).strip()]
        if str(folder) not in known:
            known.append(str(folder))
        config["recordings_dirs"] = known
        save_config(config)
    return folder


def location_pending() -> bool:
    return _pending


def begin_location_choice() -> None:
    global _pending
    _pending = True


def clear_location_choice() -> None:
    global _pending
    _pending = False


def path_from_speech(text: str) -> Path | None:
    """A spoken or typed folder. Named places land in a Silva Recordings folder there."""
    import re

    raw = (text or "").strip().strip('"').strip("'")
    if not raw:
        return None
    drive = re.search(r"([A-Za-z]:\\.*|\\\\[^\n]+)", raw)
    if drive:
        return Path(drive.group(1).strip().rstrip(" .,"))
    home = Path.home()
    named = {
        "desktop": home / "Desktop" / "Silva Recordings",
        "documents": home / "Documents" / "Silva Recordings",
        "downloads": home / "Downloads" / "Silva Recordings",
        "videos": home / "Videos" / "Silva Recordings",
        "pictures": home / "Pictures" / "Silva Recordings",
        "music": home / "Music" / "Silva Recordings",
    }
    lowered = raw.lower()
    for key, folder in named.items():
        if re.search(rf"\b{key}\b", lowered):
            return folder
    return None


def ask_directory(parent=None) -> str:
    """Folder picker. Returns '' when the owner closes it without choosing."""
    import tkinter as tk
    from tkinter import filedialog

    title = "Folder for Silva recordings"
    initial = current_recordings_dir() or default_recordings_dir()

    def _ask(host) -> str:
        try:
            initial.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        chosen = filedialog.askdirectory(
            parent=host,
            title=title,
            initialdir=str(initial),
            mustexist=False,
        )
        return str(chosen or "").strip()

    if parent is not None:
        return _ask(parent)

    try:
        from silva.gui.display_host import host_root

        host = host_root()
    except Exception:
        host = None
    if host is not None:
        holder: dict[str, str] = {}
        done = threading.Event()

        def _on_host() -> None:
            try:
                holder["path"] = _ask(host)
            except Exception:
                holder["path"] = ""
            finally:
                done.set()

        try:
            host.after(0, _on_host)
            done.wait(timeout=600)
            return holder.get("path", "")
        except Exception:
            pass

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass
    try:
        return _ask(root)
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


def _caller_is_owner() -> bool:
    try:
        from silva.users.manager import is_owner

        return is_owner()
    except Exception:
        return False


def folder_for_new_recording() -> Path:
    """Remembered folder, or a one-time picker right before the first save."""
    global _declined_this_session
    chosen = current_recordings_dir()
    if chosen is not None:
        try:
            chosen.mkdir(parents=True, exist_ok=True)
        except OSError:
            chosen = None
    if chosen is not None:
        remember_used_dir(chosen)
        return chosen
    if _caller_is_owner() and not _declined_this_session:
        picked = ask_directory()
        if picked:
            return set_recordings_dir(picked)
        _declined_this_session = True
    fallback = default_recordings_dir()
    fallback.mkdir(parents=True, exist_ok=True)
    remember_used_dir(fallback)
    return fallback


def list_saved_recordings(limit: int = 400) -> list[Path]:
    files: list[Path] = []
    for folder in known_recording_dirs():
        if not folder.is_dir():
            continue
        try:
            matches = folder.rglob("*")
        except OSError:
            continue
        for path in matches:
            if path.is_file() and path.suffix.lower() in _MEDIA_SUFFIXES:
                files.append(path)
    def _mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    files.sort(key=_mtime, reverse=True)
    return files[:limit]


def format_saved_time(path: Path) -> str:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
