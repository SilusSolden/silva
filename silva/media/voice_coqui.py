"""Render speech with Coqui XTTS from library wavs. Never plays those wavs as Silva."""

from __future__ import annotations

import threading

import numpy as np

from silva.media.voice_library import active_user_id, choice_for, reference_wavs

_LOCK = threading.Lock()
_MODEL = None
_DEVICE = ""


class CoquiUnavailable(RuntimeError):
    pass


def coqui_installed() -> bool:
    try:
        from TTS.api import TTS  # noqa: F401
    except Exception:
        return False
    return True


def apply_pitch(samples: np.ndarray, semitones: float) -> np.ndarray:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size < 2 or abs(float(semitones)) < 0.05:
        return audio
    factor = 2.0 ** (float(semitones) / 12.0)
    shorter = max(2, int(round(audio.size / factor)))
    source_x = np.linspace(0.0, 1.0, audio.size, endpoint=False)
    pitched = np.interp(np.linspace(0.0, 1.0, shorter, endpoint=False), source_x, audio)
    return np.interp(source_x, np.linspace(0.0, 1.0, pitched.size, endpoint=False), pitched).astype(np.float32)


def xtts_kwargs(style: dict) -> dict:
    return {
        "speed": float(style.get("speed", 1.0)),
        "temperature": float(style.get("temperature", 0.65)),
        "repetition_penalty": 2.0,
        "top_p": 0.85,
        "top_k": 50,
    }


def render_from_model(model, text: str, wavs: list, style: dict) -> tuple[np.ndarray, int]:
    """Ask Coqui for new speech. The wav paths are speaker references only."""
    paths = [str(path) for path in wavs]
    if not paths:
        raise CoquiUnavailable("Pick at least one wav in the voice library.")
    spoken = " ".join(str(text or "").split())
    if not spoken:
        raise CoquiUnavailable("There is nothing to say.")
    kwargs = {
        "text": spoken,
        "speaker_wav": paths,
        "language": "en",
        "split_sentences": True,
    }
    kwargs.update(xtts_kwargs(style))
    try:
        audio = model.tts(**kwargs)
    except TypeError:
        audio = model.tts(text=spoken, speaker_wav=paths, language="en")
    samples = apply_pitch(np.asarray(audio, dtype=np.float32).reshape(-1), float(style.get("pitch") or 0.0))
    if samples.size == 0:
        raise CoquiUnavailable("Coqui returned no audio.")
    return samples, 24000


def load_model():
    """Load XTTS once. Uses the GPU when CUDA is available. Kokoro stays on CPU."""
    global _MODEL, _DEVICE
    with _LOCK:
        if _MODEL is not None:
            return _MODEL
        try:
            import torch
            from TTS.api import TTS
        except Exception as exc:
            raise CoquiUnavailable(
                "Coqui TTS is not installed. Silva is still on Edge."
            ) from exc
        _DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
        _MODEL = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(_DEVICE)
        return _MODEL


def render_line(text: str, user_id: str | None = None) -> tuple[np.ndarray, int]:
    if user_id is None:
        user_id = active_user_id()
    wavs = reference_wavs(user_id)
    style = choice_for(user_id)
    return render_from_model(load_model(), text, wavs, style)


def device_name() -> str:
    return _DEVICE or "not loaded"
