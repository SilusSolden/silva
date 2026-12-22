"""Offline speech-to-text with faster-whisper, so Silva can hear you without internet.

Silva hears you with a Whisper model that runs on your own graphics card: no internet,
nothing sent anywhere, and a flaky connection can't garble what you say. (Like Kokoro for
her voice, hearing is fully on your PC.)

Settings in config.json:
  "stt_engine":          "offline" -> always Whisper on this PC (default when faster-whisper is installed)
                         "auto"    -> Google when online, Whisper when offline
                         "online"  -> always Google
  "stt_offline_beam":    2 on the processor, 3 on the graphics card (guesses weighed per word;
                         1 = lightest, 5 = most careful)
  "stt_offline_hint_words": extra words Silva should expect (names, things you say a lot).
                         Silva's own feature words (graph, board, system panel...) are always hinted.
  "stt_offline_model":   "small.en" (about 1 GB of graphics memory; "base.en" is lighter,
                         "medium.en" is more accurate but slower)
  "stt_offline_device":  "cpu" (default: 2 processor threads, graphics card untouched)
                         "cuda" (graphics card; needs NVIDIA's cuBLAS library installed)
                         "auto" (graphics card if it works, else processor)
  "stt_offline_threads": 2   processor threads Whisper may use (your 7600X has 12)

Light on the PC on purpose: Whisper only works while you're talking (a short burst per
sentence), one sentence at a time, on 2 of 12 threads, in the compact int8 form (~300 MB).
Nothing runs while you're quiet.

Install once:  pip install faster-whisper
The model downloads the first time it is used, then works offline.
"""

from __future__ import annotations

import math
import threading

from silva.config import load_config
from silva.logger import log_error, log_info

_model = None
_model_key: tuple[str, str] | None = None
_run_lock = threading.Lock()  # one sentence at a time: never stacks up work
_gpu_broken: dict = {}
_load_lock = threading.Lock()
_load_failed_key: tuple[str, str] | None = None


def engine_mode() -> str:
    default = "offline" if offline_available() else "auto"
    mode = str(load_config().get("stt_engine", default) or default).strip().lower()
    return mode if mode in {"auto", "offline", "online"} else default


_AVAILABLE: dict = {}


def offline_available() -> bool:
    if "ok" not in _AVAILABLE:
        try:
            import importlib.util

            _AVAILABLE["ok"] = importlib.util.find_spec("faster_whisper") is not None
        except Exception:
            _AVAILABLE["ok"] = False
    return bool(_AVAILABLE["ok"])


# Words Silva's own features use. Whisper is told to expect them, so "graph" isn't heard as
# "garage" and "Silva" isn't "silver". This is a hint about vocabulary, not a list of
# misheard phrases: it changes nothing about which commands exist.
_FEATURE_WORDS = (
    "Silva, graph, graphs, board, chart, sheet, system panel, cost board, percentage, update, "
    "code, coding, Kokoro, BEACN, Fifine, Stream Deck, lights, light strips, volume, "
    "weather, forecast, reminder, timer, notes, recipe, calculator, fluid ounces, gallons, kilograms"
)


def _hint_text() -> str:
    """Words to expect. First what fits THIS moment (words from what Silva just asked you) and words you
    taught her she mishears (your confirmed fixes), then her feature words, then your own list."""
    extra = load_config().get("stt_offline_hint_words") or []
    if isinstance(extra, str):
        extra = [extra]
    learned: list[str] = []
    try:
        from silva.conversation import hearing_coach
        from silva.users.manager import get_active_user

        user = str(get_active_user().get("id", "guest"))
        learned = hearing_coach.context_words() + hearing_coach.hint_words(user)
    except Exception:
        learned = []
    parts = [", ".join(dict.fromkeys(learned))] if learned else []
    parts.append(_FEATURE_WORDS)
    if extra:
        parts.append(", ".join(str(w) for w in extra if str(w).strip()))
    return ", ".join(p for p in parts if p)[:600]


def _quiet_model_downloads() -> None:
    """Hide the harmless Hugging Face notice about HF_TOKEN.

    The Whisper model is downloaded once from Hugging Face without an account.
    That works fine; the site just prints a warning that sign-in would be faster.
    """
    import logging
    import os
    import warnings

    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    warnings.filterwarnings("ignore", message=r".*unauthenticated requests to the HF Hub.*")
    for name in ("huggingface_hub", "huggingface_hub.utils._http", "faster_whisper"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _settings() -> tuple[str, str]:
    config = load_config()
    name = str(config.get("stt_offline_model", "small.en") or "small.en").strip()
    device = str(config.get("stt_offline_device", "cpu") or "cpu").strip().lower()
    try:  # graphics card use is off: hearing stays on the processor whatever this says
        from silva.gpu_policy import mode as _gpu_mode

        if _gpu_mode() != "on":  # (the small share is only for the local AI model)
            device = "cpu"
    except Exception:
        pass
    if device in {"auto", "cuda"} and _gpu_broken.get("yes"):
        device = "cpu"  # the graphics card failed this session: stay on the processor
    return name, device


def _threads() -> int:
    try:
        return max(1, min(6, int(load_config().get("stt_offline_threads", 2))))
    except (TypeError, ValueError):
        return 2


def _smoke_test(model) -> None:
    """Run the model once on half a second of silence, so a missing library shows up now
    (at startup) and not on your first words."""
    import numpy as np

    segments, _info = model.transcribe(np.zeros(8000, dtype=np.float32), language="en", beam_size=1,
                                       vad_filter=False, condition_on_previous_text=False)
    list(segments)


def _load_model():
    """Load Whisper once. Tries the graphics card first, then the processor."""
    global _model, _model_key, _load_failed_key
    key = _settings()
    with _load_lock:
        if _model is not None and _model_key == key:
            return _model
        if _load_failed_key == key:
            return None
        _quiet_model_downloads()
        from faster_whisper import WhisperModel

        name, device = key
        attempts = []
        if device in {"auto", "cuda"}:
            attempts.append(("cuda", "int8_float16"))  # half the graphics memory of float16
        attempts.append(("cpu", "int8"))  # always the safe fallback
        last_error: Exception | None = None
        for dev, compute in attempts:
            try:
                extra = {"cpu_threads": _threads(), "num_workers": 1} if dev == "cpu" else {"num_workers": 1}
                try:
                    # Use the copy already on disk first: no internet, no download check.
                    candidate = WhisperModel(name, device=dev, compute_type=compute, local_files_only=True, **extra)
                except Exception:
                    candidate = WhisperModel(name, device=dev, compute_type=compute, **extra)
                _smoke_test(candidate)  # really works, not just loaded
                _model = candidate
                _model_key = key
                where = f"processor ({_threads()} threads)" if dev == "cpu" else "graphics card"
                log_info(f"Offline speech ready: Whisper {name} on the {where}.")
                return _model
            except Exception as exc:  # missing CUDA libraries (cublas64_12.dll), no GPU memory, ...
                last_error = exc
                if dev == "cuda":
                    _gpu_broken["yes"] = True
                    log_info(f"Whisper can't use the graphics card ({str(exc)[:120]}). Using the processor instead.")
        _load_failed_key = key
        log_error("Offline speech could not start (Whisper)", exc=last_error)
        return None


def transcribe(audio) -> tuple[str | None, float]:
    """Turn a speech_recognition AudioData clip into (text, confidence 0..1)."""
    global _model, _model_key
    import numpy as np

    model = _load_model()
    if model is None:
        return None, 0.0
    raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size < 1600:  # under 0.1 seconds
        return None, 0.0
    try:  # a light noise remover for steady noise (fan, hiss); a clean mic is left alone (silva/stt_denoise.py)
        from silva.stt_denoise import maybe_denoise

        samples, cleaned = maybe_denoise(samples)
        if cleaned and not _NOTED.get("denoise"):
            _NOTED["denoise"] = True
            log_info("Hearing: steady background noise found; cleaning it before Whisper listens.")
    except Exception:
        pass
    try:
        on_gpu = (_model_key or ("", "cpu"))[1] == "cuda"
        beam = max(1, min(5, int(load_config().get("stt_offline_beam", 3 if on_gpu else 2))))
    except (TypeError, ValueError):
        beam = 2
    options = dict(
        language="en",
        beam_size=beam,
        vad_filter=True,
        # gentle voice detection: soft or distant words (mic 2-3 ft away) are kept,
        # with a little padding so first and last sounds aren't clipped
        vad_parameters={"threshold": 0.3, "min_speech_duration_ms": 120, "speech_pad_ms": 300},
        condition_on_previous_text=False,
        no_speech_threshold=0.6,
    )
    hints = _hint_text()

    def run(active):
        try:
            found, _info = active.transcribe(samples, hotwords=hints, **options)
            return list(found)
        except TypeError:  # older faster-whisper without hotwords
            found, _info = active.transcribe(samples, initial_prompt=hints, **options)
            return list(found)

    with _run_lock:
        try:
            segments = run(model)
        except RuntimeError as exc:
            if not any(word in str(exc).lower() for word in ("cublas", "cudnn", "cuda", "dll")):
                raise
            # the graphics card can't do it: switch to the processor and hear this sentence again
            _gpu_broken["yes"] = True
            log_info(f"Whisper graphics card error ({str(exc)[:120]}). Switching to the processor.")
            _model, _model_key = None, None
            model = _load_model()
            if model is None:
                return None, 0.0
            segments = run(model)
    text, confidence = _read(segments, hints)
    # not sure, and a short line: listen again more carefully (more guesses per word, your words in mind)
    try:
        careful = int(load_config().get("stt_careful_beam", 5))
    except (TypeError, ValueError):
        careful = 5
    if text and confidence < 0.5 and samples.size < 16000 * 8 and careful > beam:
        options["beam_size"] = careful
        with _run_lock:
            try:
                again, again_conf = _read(run(model), hints)
            except Exception:
                again, again_conf = None, 0.0
        if again and again_conf > confidence:
            log_info(f"Hearing: listened again more carefully: {text[:60]} -> {again[:60]} ({confidence:.2f} -> {again_conf:.2f})")
            text, confidence = again, again_conf
    return text, confidence


_NOTED: dict = {}


def _read(segments, hints: str) -> tuple[str | None, float]:
    parts: list[str] = []
    logprobs: list[float] = []
    for segment in segments:
        text = str(segment.text or "").strip()
        no_speech = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
        avg = float(getattr(segment, "avg_logprob", -1.0))
        if no_speech > 0.6 and avg < -0.8:
            continue  # Whisper "hearing" words in noise ("Thank you.")
        if text and hints and text.lower().strip(" .,") in hints.lower() and len(text.split()) > 6:
            continue  # it read the hint list back instead of what you said
        if text:
            parts.append(text)
            logprobs.append(avg)
    text = " ".join(parts).strip()
    if not text:
        return None, 0.0
    confidence = math.exp(sum(logprobs) / len(logprobs)) if logprobs else 0.6
    return text, max(0.0, min(1.0, confidence))


def warm_up_in_background() -> None:
    """Load the model early so the first offline sentence is not slow."""
    # Pre-loads when hearing is offline (the default). In "auto" Whisper loads the first
    # time the internet is actually down, so it isn't sitting on the graphics card.
    if engine_mode() != "offline" or not offline_available():
        return
    if _model is not None:
        return
    threading.Thread(target=_load_model, name="silva-whisper-warmup", daemon=True).start()


def recognize_text(audio) -> str:
    """One place for 'what did they say' outside the main listener (word practice,
    corrections). Offline: Whisper. Otherwise Google, falling back to Whisper."""
    if audio is None:
        return ""
    if engine_mode() != "offline":
        try:
            import speech_recognition as sr

            return str(sr.Recognizer().recognize_google(audio) or "")
        except Exception:
            if not offline_available():
                return ""
    try:
        text, _confidence = transcribe(audio)
    except Exception:
        return ""
    return text or ""
