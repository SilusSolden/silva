"""Silero VAD: tells speech from everything else (box fan, keyboard, music beds, clicks), every 32 ms.

Before this, Silva decided "you started / stopped talking" by loudness, which a box fan on high fools
(steady loud noise that isn't speech). Now a small neural network (Silero) decides, and loudness is only
used as a floor so far-away TV voices don't trigger her:
  - start:  Silero says speech (>= 0.5) for about 64 ms AND it's at least a bit above the room
  - keep going through short pauses between words
  - stop:   about 0.7 s of no speech (her normal end-of-sentence pause), or the phrase time limit
  - the 0.4 s just before you started is kept, so the first word is never cut off

The model is the one already inside faster-whisper (the offline hearing), so nothing is downloaded:
  faster-whisper 1.0.x: assets/silero_vad.onnx (one model)
  faster-whisper 1.1+ : assets/silero_encoder_v5.onnx + silero_decoder_v5.onnx (two parts)
A silero_vad.onnx put in ~/.silva/models/silero/ is used too. It runs on 1 processor thread, under a
millisecond per step. If anything about it fails, Silva goes back to the loudness method by herself.
Settings: "stt_vad": "silero" (default) or "energy"; "stt_vad_start" 0.5; "stt_vad_end" 0.35.
"""

from __future__ import annotations

import collections
import threading
import time
from pathlib import Path

import numpy as np

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

RATE = 16000
STEP = 512            # 32 ms at 16 kHz (what Silero expects)
CONTEXT = 64
_STATE: dict = {"model": None, "failed": False, "logged": False}
_LOCK = threading.Lock()


def _asset_dir() -> Path | None:
    try:
        import faster_whisper

        return Path(faster_whisper.__file__).resolve().parent / "assets"
    except Exception:
        return None


def find_model() -> tuple[str, list[Path]] | None:
    own = CONFIG_DIR / "models" / "silero" / "silero_vad.onnx"
    if own.is_file():
        return "single", [own]
    assets = _asset_dir()
    if assets is None:
        return None
    enc, dec = assets / "silero_encoder_v5.onnx", assets / "silero_decoder_v5.onnx"
    if enc.is_file() and dec.is_file():
        return "split", [enc, dec]
    one = assets / "silero_vad.onnx"
    if one.is_file():
        return "single", [one]
    return None


def enabled() -> bool:
    if _STATE["failed"]:
        return False
    return str(load_config().get("stt_vad", "silero")).lower() == "silero" and find_model() is not None


def disable_for_now(reason: str) -> None:
    _STATE["failed"] = True
    log_info(f"Silero voice detection turned off for this session ({reason}); using loudness instead.")


class _Model:
    def __init__(self) -> None:
        import onnxruntime as ort

        found = find_model()
        if found is None:
            raise FileNotFoundError("no Silero model")
        self.kind, paths = found
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        opts.log_severity_level = 4
        make = lambda p: ort.InferenceSession(str(p), sess_options=opts, providers=["CPUExecutionProvider"])  # noqa: E731
        self.sessions = [make(p) for p in paths]
        names = {i.name for i in self.sessions[0].get_inputs()}
        self.single_has_state = "state" in names


class Stream:
    """Feed sound in any size; get a speech probability for every 32 ms."""

    def __init__(self) -> None:
        with _LOCK:
            if _STATE["model"] is None:
                _STATE["model"] = _Model()
        self.model: _Model = _STATE["model"]
        self.reset()

    def reset(self) -> None:
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros((1, CONTEXT), dtype=np.float32)
        self.pending = np.zeros(0, dtype=np.float32)

    def _one(self, chunk: np.ndarray) -> float:
        x = np.concatenate([self.context, chunk.reshape(1, STEP)], axis=1)
        if self.model.kind == "single":
            out, self.state = self.model.sessions[0].run(None, {"input": x, "state": self.state, "sr": np.array(RATE, dtype=np.int64)})
        else:
            encoded = self.model.sessions[0].run(None, {"input": x})[0]
            out, self.state = self.model.sessions[1].run(None, {"input": encoded.reshape(1, -1)[:, :128], "state": self.state})
        self.context = x[:, -CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])

    def feed(self, samples_16k: np.ndarray) -> list[float]:
        self.pending = np.concatenate([self.pending, samples_16k.astype(np.float32)])
        probs = []
        while len(self.pending) >= STEP:
            chunk, self.pending = self.pending[:STEP], self.pending[STEP:]
            probs.append(self._one(chunk))
        return probs


def to_16k(raw: bytes, rate: int) -> np.ndarray:
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if rate == RATE or not len(samples):
        return samples
    count = int(round(len(samples) * RATE / rate))
    return np.interp(np.linspace(0, len(samples) - 1, count), np.arange(len(samples)), samples).astype(np.float32)


def speech_share(samples_16k: np.ndarray) -> float:
    """How much of a clip is speech (0..1)."""
    stream = Stream()
    probs = stream.feed(samples_16k)
    return sum(1 for p in probs if p >= 0.5) / len(probs) if probs else 0.0


_HEARD = {"voice_at": 0.0}


def user_is_talking(window: float = 0.5, *, ignore_before: float = 0.0) -> bool:
    """Is someone speaking right now? Silva waits for you to finish before she starts talking.
    Uses what the listener just heard, or a quick Silero check of the last half second."""
    now = time.time()
    if now - _HEARD["voice_at"] < window and _HEARD["voice_at"] > ignore_before:
        return True
    try:
        from silva import live_mic, mic_levels

        mic = live_mic._CURRENT.get("mic")
        if mic is None or not hasattr(mic, "recent") or not enabled():
            return False
        raw = mic.recent(window + 1.0)  # Silero needs a second of lead-in to judge noisy sound well
        if not raw or now - window < ignore_before:
            return False
        rate = int(mic.SAMPLE_RATE)
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        last = samples[-int(window * rate):]
        if not len(last) or float(np.sqrt(np.mean(last ** 2))) < max(20.0, mic_levels.threshold() * 0.6):
            return False
        probs = Stream().feed(to_16k(raw, rate))[-max(2, int(window * RATE / STEP)):]
        return sum(1 for p in probs if p >= 0.5) >= 2  # 64 ms of real speech, same as starting a listen
    except Exception:
        return False


def capture(source, *, timeout: float, phrase_limit: float | None, pause: float, on_start=None):
    """Listen on the live mic until a phrase is said and finished (decided by Silero). Returns
    (raw bytes, sample rate, sample width) or None if nobody spoke before the timeout."""
    from silva import mic_levels

    cfg = load_config()
    start_at = float(cfg.get("stt_vad_start", 0.5))
    end_at = float(cfg.get("stt_vad_end", 0.35))
    stream = Stream()
    rate = int(source.SAMPLE_RATE)
    block_s = source.CHUNK / float(rate)
    pre: collections.deque = collections.deque(maxlen=max(4, int(0.4 / block_s)))
    floor = max(20.0, mic_levels.threshold() * 0.6)  # far-away TV voices stay below this
    began, frames, voiced, quiet, first = 0.0, [], 0, 0.0, time.time()
    while True:
        raw = source.stream.read(source.CHUNK)
        if not raw:
            continue
        probs = stream.feed(to_16k(raw, rate))
        p = max(probs) if probs else 0.0
        loud = float(np.sqrt(np.mean(np.frombuffer(raw, dtype=np.int16).astype(np.float32) ** 2)))
        if p >= start_at and loud >= floor:
            _HEARD["voice_at"] = time.time()
        if not began:
            pre.append(raw)
            voiced = voiced + 1 if (p >= start_at and loud >= floor) else 0
            if voiced * max(block_s, STEP / RATE) >= 0.064:
                began = time.time()
                frames = list(pre)
                if on_start:
                    on_start()
            elif time.time() - first > timeout:
                return None
            continue
        frames.append(raw)
        quiet = quiet + block_s if p < end_at else 0.0
        if quiet >= pause or (phrase_limit and time.time() - began > phrase_limit):
            break
    if not _STATE["logged"]:
        _STATE["logged"] = True
        log_info(f"Silero voice detection is on ({stream.model.kind} model): speech is told apart from noise like the fan.")
    return b"".join(frames), rate, source.SAMPLE_WIDTH
