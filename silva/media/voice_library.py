"""Wav library for Coqui voice rendering. Recordings are references, not playback."""

from __future__ import annotations

import json
import shutil
import threading
import uuid
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from silva.config import CONFIG_DIR

_LOCK = threading.RLock()
_ROOT: Path | None = None

ENGINES = ("edge", "pyttsx3", "coqui")

STYLES: dict[str, dict[str, float]] = {
    "natural": {"speed": 1.0, "temperature": 0.65, "pitch": 0.0},
    "calm": {"speed": 0.92, "temperature": 0.40, "pitch": -1.0},
    "bright": {"speed": 1.05, "temperature": 0.75, "pitch": 1.5},
    "warm": {"speed": 0.95, "temperature": 0.55, "pitch": -0.5},
    "fast": {"speed": 1.20, "temperature": 0.60, "pitch": 0.0},
    "slow": {"speed": 0.80, "temperature": 0.50, "pitch": -0.5},
}


def set_library_root(path: Path | None) -> None:
    global _ROOT
    _ROOT = path


def library_root() -> Path:
    root = _ROOT or (CONFIG_DIR / "voice_library")
    root.mkdir(parents=True, exist_ok=True)
    (root / "wavs").mkdir(parents=True, exist_ok=True)
    return root


def _store_path() -> Path:
    return library_root() / "library.json"


def _empty() -> dict:
    return {"voices": [], "styles": [], "choices": {}}


def _load() -> dict:
    path = _store_path()
    if not path.is_file():
        return _empty()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(data, dict):
        return _empty()
    data.setdefault("voices", [])
    data.setdefault("styles", [])
    data.setdefault("choices", {})
    return data


def _save(data: dict) -> None:
    path = _store_path()
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _default_choice() -> dict:
    base = dict(STYLES["natural"])
    base.update({"engine": "edge", "voice_ids": [], "style": "natural"})
    return base


def list_voices() -> list[dict]:
    with _LOCK:
        voices = []
        for row in _load().get("voices", []):
            if isinstance(row, dict) and row.get("id"):
                voices.append(dict(row))
        return voices


def voice_path(voice_id: str) -> Path | None:
    for row in list_voices():
        if row.get("id") == voice_id:
            path = library_root() / str(row.get("file") or "")
            if path.is_file():
                return path
    return None


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        raise ValueError("That recording was empty.")
    peak = float(np.max(np.abs(audio))) or 1.0
    if peak > 1.0:
        audio = audio / peak
    frames = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(frames)


def add_voice_samples(name: str, samples: np.ndarray, sample_rate: int, user_id: str) -> dict:
    voice_id = uuid.uuid4().hex[:12]
    relative = Path("wavs") / f"{voice_id}.wav"
    _write_wav(library_root() / relative, samples, sample_rate)
    row = {
        "id": voice_id,
        "name": " ".join(str(name or "Voice").split())[:48] or "Voice",
        "file": relative.as_posix(),
        "added_by": str(user_id or "guest"),
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    with _LOCK:
        data = _load()
        data["voices"].append(row)
        _save(data)
    return row


def add_wav_file(source: Path, name: str, user_id: str) -> dict:
    source = Path(source)
    if source.suffix.lower() != ".wav" or not source.is_file():
        raise ValueError("Choose a .wav file.")
    with wave.open(str(source), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError("Use a 16-bit wav.")
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return add_voice_samples(name or source.stem, audio, rate, user_id)


def remove_voice(voice_id: str) -> None:
    with _LOCK:
        data = _load()
        kept = []
        removed = None
        for row in data.get("voices", []):
            if isinstance(row, dict) and row.get("id") == voice_id:
                removed = row
            else:
                kept.append(row)
        data["voices"] = kept
        for choice in data.get("choices", {}).values():
            if isinstance(choice, dict):
                ids = [item for item in choice.get("voice_ids", []) if item != voice_id]
                choice["voice_ids"] = ids
        _save(data)
    if removed:
        path = library_root() / str(removed.get("file") or "")
        path.unlink(missing_ok=True)


def record_sentence(seconds: float = 6.0, sample_rate: int = 22050) -> tuple[np.ndarray, int]:
    """Record a reference sentence. The file is stored, not spoken back as Silva."""
    import sounddevice as sd

    from silva.media.devices import portaudio_lock

    count = int(max(1.0, seconds) * sample_rate)
    with portaudio_lock():
        audio = sd.rec(count, samplerate=sample_rate, channels=1, dtype="float32")
        sd.wait()
    return np.asarray(audio, dtype=np.float32).reshape(-1), sample_rate


def style_names() -> list[str]:
    with _LOCK:
        custom = [str(row.get("name")) for row in _load().get("styles", []) if isinstance(row, dict)]
    names = list(STYLES)
    for name in custom:
        if name and name not in names:
            names.append(name)
    return names


def style_values(name: str) -> dict[str, float]:
    key = str(name or "natural").strip().lower()
    if key in STYLES:
        return dict(STYLES[key])
    with _LOCK:
        for row in _load().get("styles", []):
            if isinstance(row, dict) and str(row.get("name") or "").lower() == key:
                return {
                    "speed": float(row.get("speed", 1.0)),
                    "temperature": float(row.get("temperature", 0.65)),
                    "pitch": float(row.get("pitch", 0.0)),
                }
    return dict(STYLES["natural"])


def save_style(name: str, speed: float, temperature: float, pitch: float) -> str:
    clean = " ".join(str(name or "").split())[:32]
    if not clean:
        raise ValueError("Name the style.")
    row = {
        "name": clean,
        "speed": float(speed),
        "temperature": float(temperature),
        "pitch": float(pitch),
    }
    with _LOCK:
        data = _load()
        styles = [item for item in data.get("styles", []) if str(item.get("name") or "").lower() != clean.lower()]
        styles.append(row)
        data["styles"] = styles
        _save(data)
    return clean


def _clamp_choice(raw: dict | None) -> dict:
    choice = _default_choice()
    if not isinstance(raw, dict):
        return choice
    engine = str(raw.get("engine") or "edge").strip().lower()
    choice["engine"] = engine if engine in ENGINES else "edge"
    ids = [str(item) for item in raw.get("voice_ids", []) if str(item).strip()]
    choice["voice_ids"] = ids
    style = str(raw.get("style") or "natural")
    choice["style"] = style if style.lower() in {name.lower() for name in style_names()} or style.lower() in STYLES else "natural"
    preset = style_values(choice["style"])
    choice["speed"] = float(raw.get("speed", preset["speed"]))
    choice["temperature"] = float(raw.get("temperature", preset["temperature"]))
    choice["pitch"] = float(raw.get("pitch", preset["pitch"]))
    choice["speed"] = min(1.4, max(0.7, choice["speed"]))
    choice["temperature"] = min(1.0, max(0.2, choice["temperature"]))
    choice["pitch"] = min(6.0, max(-6.0, choice["pitch"]))
    return choice


def choice_for(user_id: str) -> dict:
    with _LOCK:
        raw = _load().get("choices", {}).get(str(user_id or "guest"))
    return _clamp_choice(raw if isinstance(raw, dict) else None)


def save_choice(user_id: str, choice: dict) -> dict:
    stored = _clamp_choice(choice)
    known = {row["id"] for row in list_voices()}
    stored["voice_ids"] = [item for item in stored["voice_ids"] if item in known]
    with _LOCK:
        data = _load()
        data.setdefault("choices", {})[str(user_id or "guest")] = stored
        _save(data)
    return stored


def reference_wavs(user_id: str | None = None) -> list[Path]:
    """Selected library wavs for this user. These are model references, not speech."""
    if user_id is None:
        user_id = active_user_id()
    paths = []
    for voice_id in choice_for(user_id)["voice_ids"]:
        path = voice_path(voice_id)
        if path is not None:
            paths.append(path)
    return paths


def active_user_id() -> str:
    try:
        from silva.users.manager import get_active_user

        return str(get_active_user().get("id") or "guest")
    except Exception:
        return "guest"


def active_speak_engine(user_id: str | None = None) -> str:
    """edge and pyttsx3 stay available. coqui is used only when this user saved it."""
    if user_id is None:
        user_id = active_user_id()
    return str(choice_for(user_id)["engine"])


def describe_user(user: dict | None) -> str:
    if not user:
        return "guest"
    name = str(user.get("name") or user.get("id") or "guest")
    role = str(user.get("role") or "guest")
    parts = [role]
    try:
        from silva.users.admin_access import is_capability_enabled

        if is_capability_enabled(user, "live_chat_reply"):
            parts.append("chat rep")
    except Exception:
        pass
    return f"{name} ({', '.join(parts)})"
