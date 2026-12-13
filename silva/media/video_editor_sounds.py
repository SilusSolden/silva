"""Local sound clips, Stream Deck files, and a downloaded sound for the editor."""

from __future__ import annotations

import os
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.media.video_editor_model import AUDIO_EXTENSIONS

MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024


def sounds_directory() -> Path:
    folder = CONFIG_DIR / "video_editor" / "sounds"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def list_library_sounds() -> list[Path]:
    folder = sounds_directory()
    return sorted(path for path in folder.iterdir() if path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file())


def list_deck_sounds() -> list[Path]:
    roots = [
        CONFIG_DIR / "stream_deck" / "sounds",
        Path.home() / "AppData" / "Roaming" / "Elgato" / "StreamDeck",
    ]
    found: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.exists():
            continue
        for current, dirnames, filenames in os.walk(root):
            depth = len(Path(current).relative_to(root).parts)
            if depth >= 4:
                dirnames.clear()
            for name in filenames:
                path = Path(current) / name
                if path.suffix.lower() not in AUDIO_EXTENSIONS:
                    continue
                key = str(path).lower()
                if key in seen:
                    continue
                seen.add(key)
                found.append(path)
                if len(found) >= 200:
                    return found
    return found


def download_sound(url: str, dest_dir: Path | None = None) -> Path:
    import requests

    target = str(url or "").strip()
    if not target.lower().startswith(("http://", "https://")):
        raise ValueError("Paste a link that starts with http:// or https://.")
    folder = dest_dir or sounds_directory()
    folder.mkdir(parents=True, exist_ok=True)
    response = requests.get(target, timeout=30, stream=True)
    response.raise_for_status()
    name = target.rstrip("/").split("/")[-1].split("?")[0] or "download"
    if Path(name).suffix.lower() not in AUDIO_EXTENSIONS:
        name = f"{Path(name).stem or 'download'}.mp3"
    dest = folder / name
    size = 0
    try:
        with dest.open("wb") as handle:
            for chunk in response.iter_content(65536):
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise ValueError("That file is larger than 80 MB.")
                handle.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    if size < 32:
        dest.unlink(missing_ok=True)
        raise ValueError("That link did not return an audio file.")
    return dest
