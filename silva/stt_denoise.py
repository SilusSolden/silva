"""Cleaner sound before Whisper hears it: a light noise remover for steady background noise
(your box fan, a PC fan, air conditioning, mic hiss).

It's "spectral gating", the same method the popular `noisereduce` package uses, written here in a
few lines of numpy so nothing new has to be installed and no model is downloaded:
  1. split the sentence into tiny slices of sound and look at each pitch band separately,
  2. learn how loud the steady noise is in each band (the quietest part of the sentence),
  3. turn down only the parts that are about as loud as that noise (a Wiener-style gain), gently (never to silence),
     so your voice and word endings stay untouched.

It only runs on a finished sentence (a few milliseconds of processor time, nothing while you're quiet),
and only when there IS steady noise: a clean or gated mic (like your BEACN) is passed through as is.

config.json:
  "stt_denoise": "auto"   ("auto" = only when there's noise, "on" = always, "off" = never)
  "stt_denoise_strength": 0.8   (0 = nothing, 1 = strongest; 0.8 keeps it natural)
"""

from __future__ import annotations

import numpy as np

N_FFT = 512      # 32 ms slices at 16 kHz
HOP = 128        # 75% overlap: smooth, no clicks
NOISE_FLOOR_ON = 0.0025  # about -52 dBFS: quieter than this is a clean (or gated) mic, left alone


def _frames(x: np.ndarray) -> np.ndarray:
    pad = np.pad(x, (N_FFT // 2, N_FFT // 2 + HOP), mode="reflect" if len(x) > N_FFT else "constant")
    count = 1 + (len(pad) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(count)[:, None]
    return pad[idx]


def noise_level(x: np.ndarray) -> float:
    """How loud the steady background is (RMS of the quietest tenth of the sentence)."""
    if x.size < N_FFT * 4:
        return 0.0
    f = _frames(x)
    rms = np.sqrt(np.mean(f * f, axis=1))
    return float(np.percentile(rms, 10))


def denoise(x: np.ndarray, strength: float = 0.8, *, force: bool = False) -> np.ndarray:
    """x: float32 mono samples at 16 kHz in -1..1. Returns the same length, cleaned (or unchanged)."""
    x = np.asarray(x, dtype=np.float32)
    if x.size < N_FFT * 4 or strength <= 0:
        return x
    if not force and noise_level(x) < NOISE_FLOOR_ON:
        return x  # clean already
    window = np.hanning(N_FFT).astype(np.float32)
    frames = _frames(x) * window
    spec = np.fft.rfft(frames, axis=1)
    mag = np.abs(spec)
    # noise in each band: a low percentile over time (speech comes and goes, a fan doesn't)
    noise = np.percentile(mag, 20, axis=0)[None, :]
    # Wiener-style gain (the classic for speech): parts near the noise level fade, louder parts (your voice) pass
    gain = np.clip(1.0 - (1.8 * noise) ** 2 / (mag * mag + 1e-12), 0.0, 1.0)
    # smooth the mask a little over time and pitch so it doesn't warble ("musical noise")
    k = np.array([0.25, 0.5, 0.25], dtype=np.float32)
    gain = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 0, gain)
    gain = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, gain)
    floor = 1.0 - float(min(1.0, max(0.0, strength)))
    gain = floor + (1.0 - floor) * gain
    out_frames = np.fft.irfft(spec * gain, n=N_FFT, axis=1) * window
    # overlap-add back to one signal
    out = np.zeros(HOP * (len(out_frames) - 1) + N_FFT, dtype=np.float32)
    norm = np.zeros_like(out)
    for i, fr in enumerate(out_frames):
        out[i * HOP:i * HOP + N_FFT] += fr
        norm[i * HOP:i * HOP + N_FFT] += window * window
    out = out / np.maximum(norm, 1e-6)
    start = N_FFT // 2
    return out[start:start + x.size].astype(np.float32)


def maybe_denoise(samples: np.ndarray) -> tuple[np.ndarray, bool]:
    """Apply it according to config. -> (samples, was it cleaned)."""
    try:
        from silva.config import load_config

        cfg = load_config()
        mode = str(cfg.get("stt_denoise", "auto")).lower()
        strength = float(cfg.get("stt_denoise_strength", 0.8))
    except Exception:
        mode, strength = "auto", 0.8
    if mode in ("off", "false", "0", "no"):
        return samples, False
    cleaned = denoise(samples, strength, force=(mode in ("on", "true", "1", "yes")))
    return cleaned, cleaned is not samples
