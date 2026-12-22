"""Self-calibrating microphone threshold.

Silva learns two numbers from your real audio, phrase by phrase:
  - the room noise level (the quiet parts around what you say)
  - your speaking level (the loud parts of what you say)
and puts the "you started talking" line between them. So it isn't so low that keyboard clicks,
headset bleed or the BEACN gate opening start a recording, and not so high that the quiet ends
of your words get cut off. No model, no extra program: a few numbers per phrase.

Settings (config.json):
  "stt_auto_threshold": true     turn this off to go back to the fixed "stt_energy_threshold"
  "stt_threshold_min": 80        never go below this (low enough for a mic 2-3 ft away)
  "stt_threshold_max": 900       never go above this
  "stt_clean_audio": true        tidy each phrase before it's recognized (see clean_for_recognition)
Learned levels are kept in .silva/mic_levels.json so a restart starts from them.
"""

from __future__ import annotations

import json
import threading
import time

import numpy as np

from silva.config import CONFIG_DIR, load_config

_FILE = CONFIG_DIR / "mic_levels.json"
_LOCK = threading.RLock()
_STATE: dict = {"noise": None, "speech": None, "phrases": 0, "saved": 0.0, "loaded": False}
_DEFAULT = 150.0  # used until a few phrases have been heard: below your word endings (~230+)


def _cfg(key: str, default):
    try:
        return load_config().get(key, default)
    except Exception:
        return default


def enabled() -> bool:
    return bool(_cfg("stt_auto_threshold", True))


def _load() -> None:
    if _STATE["loaded"]:
        return
    _STATE["loaded"] = True
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
        for key in ("noise", "speech"):
            if isinstance(data.get(key), (int, float)):
                _STATE[key] = float(data[key])
        _STATE["phrases"] = int(data.get("phrases") or 0)
    except (OSError, ValueError):
        pass


def _save() -> None:
    now = time.time()
    if now - _STATE["saved"] < 60:
        return
    _STATE["saved"] = now
    try:
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: _STATE[k] for k in ("noise", "speech", "phrases")}), encoding="utf-8")
        tmp.replace(_FILE)
    except OSError:
        pass


def _samples(audio) -> np.ndarray:
    width = getattr(audio, "sample_width", 2)
    dtype = {2: np.int16, 4: np.int32}.get(width, np.int16)
    data = np.frombuffer(audio.get_raw_data(), dtype=dtype).astype(np.float32)
    if width == 4:
        data /= 65536.0  # same scale as 16-bit
    return data


def _frame_levels(samples: np.ndarray, rate: int, seconds: float = 0.03) -> np.ndarray:
    size = max(1, int(rate * seconds))
    count = len(samples) // size
    if count < 1:
        return np.zeros(0, dtype=np.float32)
    frames = samples[: count * size].reshape(count, size)
    return np.sqrt(np.mean(frames * frames, axis=1))


def observe(audio) -> None:
    """Learn from one captured phrase (cheap: one pass over a few seconds of audio)."""
    if audio is None or not enabled():
        return
    try:
        levels = _frame_levels(_samples(audio), int(audio.sample_rate))
    except Exception:
        return
    if len(levels) < 15:
        return
    noise = float(np.percentile(levels, 15))
    speech = float(np.percentile(levels, 85))
    with _LOCK:
        _load()
        old_noise = _STATE["noise"]
        _STATE["noise"] = noise if old_noise is None else old_noise * 0.8 + noise * 0.2
        if speech > max(noise * 3.0, 200.0):  # a real spoken phrase, not just a noise burst
            old_speech = _STATE["speech"]
            _STATE["speech"] = speech if old_speech is None else old_speech * 0.85 + speech * 0.15
            _STATE["phrases"] += 1
        _save()


def noise_reduction() -> float:
    """Audio panel "Noise reduction" slider, 0..1 (config "stt_noise_reduction", 0-100, default 60)."""
    try:
        return max(0.0, min(1.0, float(_cfg("stt_noise_reduction", 60)) / 100.0))
    except (TypeError, ValueError):
        return 0.6


def reduce_steady_noise(samples: np.ndarray, rate: int, strength: float) -> np.ndarray:
    """Turn down steady background noise (box fan, AC, PC fans, hum) in a phrase.

    A fan sits at the same level in each pitch band the whole time; speech keeps changing. So for
    every band, the quietest part of the phrase (15th percentile over the moments that aren't
    digital silence) is the fan's level, and about that much is taken off. This works even when a
    noise gate makes the gaps between words silent. A floor keeps voices natural (no robot sound)."""
    if strength <= 0.01 or len(samples) < rate // 4:
        return samples
    size = 1 << int(round(np.log2(max(256, rate * 0.032))))  # ~32 ms windows
    hop = size // 2
    count = 1 + (len(samples) - size) // hop
    if count < 8:
        return samples
    window = np.hanning(size).astype(np.float32)
    index = np.arange(size)[None, :] + hop * np.arange(count)[:, None]
    frames = samples[index] * window
    spectrum = np.fft.rfft(frames, axis=1)
    magnitude = np.abs(spectrum)
    loudness = np.sqrt(np.mean(frames * frames, axis=1))
    live = loudness > 2.0  # leave out gate silence
    if live.sum() < 6:
        return samples
    noise = np.percentile(magnitude[live], 15, axis=0)
    over = 1.0 + 1.5 * strength  # take off a bit more than the measured level
    floor = max(0.06, 1.0 - 0.9 * strength)
    gain = np.clip(1.0 - over * noise[None, :] / (magnitude + 1e-6), floor, 1.0)
    for i in range(1, count):  # smooth over time so it doesn't flutter
        gain[i] = 0.6 * gain[i] + 0.4 * gain[i - 1]
    cleaned = np.fft.irfft(spectrum * gain, n=size, axis=1) * window
    out = np.zeros(len(samples), dtype=np.float32)
    norm = np.zeros(len(samples), dtype=np.float32)
    np.add.at(out, index, cleaned.astype(np.float32))
    np.add.at(norm, index, np.broadcast_to(window * window, index.shape))
    covered = norm > 1e-3
    out[covered] /= norm[covered]
    out[~covered] = samples[~covered]
    return out


def threshold() -> float:
    """Where 'you started talking' begins, for the next listen. The audio panel's "Listen at"
    slider can set it by hand in dB (config "stt_threshold_db"); otherwise it's learned."""
    manual = _cfg("stt_threshold_db", None)
    if manual not in (None, "", "auto"):
        try:
            return float(32768.0 * 10 ** (max(-70.0, min(-10.0, float(manual))) / 20.0))
        except (TypeError, ValueError):
            pass
    low = float(_cfg("stt_threshold_min", 80))
    high = float(_cfg("stt_threshold_max", 900))
    with _LOCK:
        _load()
        noise, speech = _STATE["noise"], _STATE["speech"]
    if noise is None:
        value = _DEFAULT
    else:
        value = max(noise * 2.5, noise + 60.0)  # clearly above the room
        if speech:
            value = min(value, speech * 0.3)  # but well under your voice, so word endings count
    return float(min(high, max(low, value)))


def levels() -> dict:
    with _LOCK:
        _load()
        found = {"noise": _STATE["noise"], "speech": _STATE["speech"], "phrases": _STATE["phrases"]}
    found["threshold"] = threshold()
    return found


def reset() -> None:
    with _LOCK:
        _STATE.update({"noise": None, "speech": None, "phrases": 0, "saved": 0.0, "loaded": True})
        try:
            _FILE.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- tidy the audio before recognition

def clean_for_recognition(audio, threshold_level: float | None = None):
    """Give the recognizer a cleaner phrase:
      - cut long stretches of quiet/noise before and after what you said (keeps 0.35 s each side,
        so soft first and last sounds stay)
      - remove low rumble under ~80 Hz (desk bumps, fans, mic stand) that hides nothing of a voice
      - bring a quiet or distant voice up to a steady level (at most 10x, never clipping), so a
        mic on a boom arm 2-3 ft away is heard like one close up
    Returns the same kind of audio object; None when the clip was only clicks or taps (nothing
    worth recognizing). Any problem: the original audio, untouched."""
    if audio is None or not bool(_cfg("stt_clean_audio", True)) or getattr(audio, "sample_width", 2) != 2:
        return audio
    try:
        import speech_recognition as sr

        rate = int(audio.sample_rate)
        samples = _samples(audio)
        if len(samples) < rate // 4:
            return audio
        level = float(threshold_level if threshold_level is not None else threshold())
        frame = max(1, int(rate * 0.03))
        frames = _frame_levels(samples, rate)
        above = (frames >= level).astype(np.float32)
        # a voice stays up for a while; a keyboard click or a tap is one 30 ms blip.
        # Count a frame as speech only when most of the 150 ms around it is loud too.
        if len(above) >= 5:
            around = np.convolve(above, np.ones(5, dtype=np.float32), mode="same")
            loud = np.nonzero((above > 0) & (around >= 3))[0]
        else:
            loud = np.nonzero(above)[0]
        if not len(loud) and int(above.sum()) <= 3:
            return None  # only a click or tap or two started this: no voice in it
        if len(loud):
            pad = int(0.35 / 0.03)
            start = max(0, int(loud[0]) - pad) * frame
            end = min(len(samples), (int(loud[-1]) + pad + 1) * frame)
            if end - start >= rate // 4:
                samples = samples[start:end]
        samples = reduce_steady_noise(samples, rate, noise_reduction())  # box fan, AC, hum
        # first-order high-pass around 80 Hz (also removes any DC offset)
        alpha = 1.0 / (1.0 + 2.0 * np.pi * 80.0 / rate)
        out = np.empty_like(samples)
        prev_in = prev_out = 0.0
        # vectorised enough for a few seconds of audio: run in blocks with numpy's lfilter if present
        try:
            from scipy.signal import lfilter

            out = lfilter([alpha, -alpha], [1.0, -alpha], samples).astype(np.float32)
        except Exception:
            for i, x in enumerate(samples):
                y = alpha * (prev_out + x - prev_in)
                out[i] = y
                prev_in, prev_out = x, y
        peak = float(np.percentile(np.abs(out), 99.5)) or 1.0
        max_gain = float(_cfg("stt_max_gain", 10.0))
        gain = min(max_gain, max(1.0, 12000.0 / peak))  # aim for a healthy level; distant voices up to 10x
        out = np.clip(out * gain, -32767, 32767).astype(np.int16)
        return sr.AudioData(out.tobytes(), rate, 2)
    except Exception:
        return audio
