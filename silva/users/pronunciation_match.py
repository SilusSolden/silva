"""Turn a saved pronunciation recording into text pyttsx3 can say.

The recording is only a reference. Silva never plays it. She compares it with
her own voice and then speaks the spelling that sounds closest.
"""

from __future__ import annotations

import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

from silva.config import CONFIG_DIR
from silva.logger import log_info
from silva.users.word_pronunciations import normalize_word

_LOCK = threading.Lock()
_CACHE: dict[str, str] = {}
_CACHE_LOADED = False
_CACHE_FILE = CONFIG_DIR / "cache" / "recording_pronunciations.json"

# Extra spellings for words pyttsx3 pronounces more than one way.
_ALTERNATES: dict[str, tuple[str, ...]] = {
    "live": ("lyve", "laiv", "liv"),
    "read": ("reed", "red"),
    "lead": ("leed", "led"),
    "tear": ("teer", "tair"),
    "wind": ("wynd",),
    "bow": ("boh",),
    "close": ("cloze",),
    "bass": ("base",),
    "sow": ("soh",),
    "row": ("roh",),
    "does": ("duz",),
    "says": ("sez",),
    "of": ("uhv",),
}


def pronunciation_candidates(word: str, spoken_as: str = "") -> list[str]:
    """Spellings that can change how pyttsx3 says this word."""
    raw = (word or "").strip()
    spoken = (spoken_as or "").strip()
    values: list[str] = []

    def add(item: str) -> None:
        text = " ".join(item.split())
        if text and text not in values:
            values.append(text)

    add(spoken)
    add(raw)
    key = normalize_word(raw or spoken)
    if key:
        add(key)
        add(key.capitalize())
        if 2 <= len(key) <= 5:
            add(key.upper())
        for extra in _ALTERNATES.get(key, ()):
            add(extra)
    return values


def match_recorded_pronunciation(
    word: str,
    spoken_as: str,
    wav_file: str,
    *,
    allow_synth: bool = False,
) -> str:
    """Return the pyttsx3 spelling that best matches the recording."""
    spoken = " ".join((spoken_as or "").split())
    target = normalize_word(word)
    heard = normalize_word(spoken)
    if heard and target and heard != target:
        return spoken or word
    path = Path(wav_file) if wav_file else None
    if path is None or not path.is_file():
        return spoken or word
    try:
        stamp = path.stat()
        key = f"{path}|{stamp.st_mtime_ns}|{stamp.st_size}|{target}"
    except OSError:
        return spoken or word
    with _LOCK:
        _load_cache()
        cached = _CACHE.get(key)
    if cached:
        return cached
    if not allow_synth:
        return spoken or word
    try:
        chosen = _choose_spelling(target or word, spoken or word, path)
    except Exception:
        chosen = spoken or word
    with _LOCK:
        _CACHE[key] = chosen
        _save_cache()
    if chosen != (spoken or word):
        log_info(f"Pronunciation learned from recording: {target or word} -> {chosen}")
    return chosen


def _load_cache() -> None:
    global _CACHE_LOADED, _CACHE
    if _CACHE_LOADED:
        return
    _CACHE_LOADED = True
    if not _CACHE_FILE.is_file():
        return
    try:
        import json

        data = json.loads(_CACHE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _CACHE = {str(key): str(value) for key, value in data.items()}
    except (OSError, ValueError):
        _CACHE = {}


def _save_cache() -> None:
    import json

    try:
        _CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_FILE.write_text(json.dumps(_CACHE, indent=2), encoding="utf-8")
    except OSError:
        pass


def _choose_spelling(word: str, spoken: str, path: Path) -> str:
    user_rate, user_samples = _read_wav(path)
    if user_samples.size == 0 or float(np.max(np.abs(user_samples))) < 400:
        return spoken or word
    user_features = _features(user_samples, user_rate)
    best_score = None
    best = spoken or word
    for spelling in pronunciation_candidates(word, spoken):
        rendered = _render(spelling)
        if rendered is None:
            continue
        rate, samples = rendered
        score = _dtw(user_features, _features(samples, rate))
        if best_score is None or score < best_score:
            best_score = score
            best = spelling
    return best


def _render(text: str) -> tuple[int, np.ndarray] | None:
    import pyttsx3

    engine = pyttsx3.init()
    try:
        for voice in engine.getProperty("voices") or []:
            if "zira" in str(getattr(voice, "name", "")).lower():
                engine.setProperty("voice", voice.id)
                break
        engine.setProperty("rate", 170)
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "said.wav"
            engine.save_to_file(text, str(dest))
            engine.runAndWait()
            if not dest.is_file():
                return None
            return _read_wav(dest)
    finally:
        try:
            engine.stop()
        except Exception:
            pass
        del engine


def _read_wav(path: Path) -> tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate() or 16000
        channels = handle.getnchannels() or 1
        raw = handle.readframes(handle.getnframes())
    if not raw:
        return rate, np.zeros(0, dtype=np.float64)
    width = len(raw) // max(1, (len(raw) // 2))
    if width != 2:
        return rate, np.zeros(0, dtype=np.float64)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float64)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return rate, samples


def _features(samples: np.ndarray, rate: int) -> np.ndarray:
    samples = _trim(samples, rate)
    if samples.size < int(rate * 0.04):
        return np.zeros((1, 20), dtype=np.float64)
    peak = float(np.max(np.abs(samples))) or 1.0
    samples = samples / peak
    frame = int(rate * 0.025)
    hop = max(1, int(rate * 0.010))
    window = np.hanning(frame)
    n_fft = 1
    while n_fft < frame:
        n_fft *= 2
    weights = _mel_filter(rate, n_fft)
    rows = []
    for start in range(0, samples.size - frame, hop):
        chunk = samples[start : start + frame] * window
        spec = np.abs(np.fft.rfft(chunk, n=n_fft)) ** 2
        mel = np.log(weights @ spec[: weights.shape[1]] + 1e-8)
        rows.append(mel)
    if not rows:
        return np.zeros((1, weights.shape[0]), dtype=np.float64)
    data = np.vstack(rows)
    data -= data.mean(axis=0, keepdims=True)
    return data


def _trim(samples: np.ndarray, rate: int) -> np.ndarray:
    if samples.size == 0:
        return samples
    level = float(np.max(np.abs(samples))) or 1.0
    loud = np.where(np.abs(samples) > level * 0.12)[0]
    if loud.size == 0:
        return samples
    pad = int(rate * 0.04)
    start = max(0, int(loud[0]) - pad)
    end = min(samples.size, int(loud[-1]) + pad)
    return samples[start:end]


def _mel_filter(rate: int, n_fft: int, n_mels: int = 20) -> np.ndarray:
    def hz_to_mel(hz: float) -> float:
        return 2595.0 * np.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel: float) -> float:
        return 700.0 * (10 ** (mel / 2595.0) - 1.0)

    low = hz_to_mel(80)
    high = hz_to_mel(min(4000, rate / 2 - 1))
    points = np.linspace(low, high, n_mels + 2)
    hz = np.array([mel_to_hz(float(point)) for point in points])
    bins = np.floor((n_fft + 1) * hz / rate).astype(int)
    weights = np.zeros((n_mels, n_fft // 2 + 1))
    for index in range(n_mels):
        left, center, right = int(bins[index]), int(bins[index + 1]), int(bins[index + 2])
        if center <= left or right <= center:
            continue
        for freq in range(left, center):
            weights[index, freq] = (freq - left) / (center - left)
        for freq in range(center, right):
            weights[index, freq] = (right - freq) / (right - center)
    return weights


def _dtw(left: np.ndarray, right: np.ndarray) -> float:
    n = left.shape[0]
    m = right.shape[0]
    cost = np.full((n + 1, m + 1), 1e6)
    cost[0, 0] = 0.0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dist = float(np.mean((left[i - 1] - right[j - 1]) ** 2))
            cost[i, j] = dist + min(cost[i - 1, j], cost[i, j - 1], cost[i - 1, j - 1])
    return float(cost[n, m] / (n + m))
