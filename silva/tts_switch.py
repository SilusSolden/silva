"""Online Edge voice, CPU Kokoro when offline, pyttsx3 only if Kokoro is missing.

Playback goes straight to the system headphones at a reduced level. Kokoro is
pinned to CPUExecutionProvider, so this path does not take GPU memory.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import queue
import re
import socket
import sys
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from silva.config import CONFIG_DIR, load_config

TTS_MODE = "auto"
EDGE_VOICE = "en-US-AvaNeural"
EDGE_TIMEOUT_SECONDS = 15.0
KOKORO_VOICE = "af_bella"
PYTTSX3_FALLBACK_RATE = 165
# Edge audio is full scale. 0.4 keeps the headset well under that blast.
HEADPHONE_GAIN = 0.4
SENTENCE_PAUSE_SECONDS = 0.25
CABLE_NAME = "Elgato Virtual Audio Cable"
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_THREAD_PRIORITY_BELOW_NORMAL = -1

_MARKDOWN_FENCE = re.compile(r"```.*?```", re.S)
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MARKDOWN_CODE = re.compile(r"`([^`]*)`")
_MARKDOWN_MARKS = re.compile(r"[#>*_~]+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

_queue: queue.Queue | None = None
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_cancel = threading.Event()
_priority_set = False


def tts_mode() -> str:
    raw = str(load_config().get("TTS_MODE", TTS_MODE) or TTS_MODE).strip().lower()
    if raw not in {"auto", "online", "offline"}:
        return "auto"
    return raw


_ABBREVIATIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bDr\.", re.I), "Doctor"),
    (re.compile(r"\bMr\.", re.I), "Mister"),
    (re.compile(r"\bMrs\.", re.I), "Missus"),
    (re.compile(r"\bMs\.", re.I), "Miss"),
    (re.compile(r"\be\.g\.", re.I), "for example"),
    (re.compile(r"\bi\.e\.", re.I), "that is"),
    (re.compile(r"\betc\.", re.I), "and so on"),
    (re.compile(r"\bvs\.?", re.I), "versus"),
    (re.compile(r"\bw/o\b", re.I), "without"),
    (re.compile(r"\bw/", re.I), "with "),
    (re.compile(r"\basap\b", re.I), "as soon as possible"),
    (re.compile(r"\bbtw\b", re.I), "by the way"),
    (re.compile(r"\bok\b", re.I), "okay"),
)


def expand_for_speech(text: str) -> str:
    """Turn abbreviations and spoken symbols into words before any other cleanup."""
    cleaned = str(text or "")
    cleaned = re.sub(r"\$(\d+(?:\.\d+)?)", r"\1 dollars", cleaned)
    cleaned = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 percent", cleaned)
    cleaned = cleaned.replace("&", " and ")
    cleaned = cleaned.replace("@", " at ")
    cleaned = cleaned.replace("+", " plus ")
    cleaned = cleaned.replace("=", " equals ")
    for pattern, spoken in _ABBREVIATIONS:
        cleaned = pattern.sub(spoken, cleaned)
    return cleaned


def strip_markdown(text: str) -> str:
    cleaned = str(text or "")
    cleaned = _MARKDOWN_FENCE.sub(" ", cleaned)
    cleaned = _MARKDOWN_IMAGE.sub(" ", cleaned)
    cleaned = _MARKDOWN_LINK.sub(r"\1", cleaned)
    cleaned = _MARKDOWN_CODE.sub(r"\1", cleaned)
    cleaned = _MARKDOWN_MARKS.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def strip_unpronounceable(text: str) -> str:
    """Drop leftover markdown marks and characters the voice should not read."""
    cleaned = strip_markdown(text)
    cleaned = cleaned.replace("_", " ")
    cleaned = re.sub(r"[^\w\s.,!?;:'\"()-]", " ", cleaned, flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def prepare_for_tts(text: str) -> str:
    """Expand abbreviations and symbols, then strip leftover markdown."""
    return strip_unpronounceable(expand_for_speech(text))


def split_sentences(text: str) -> list[str]:
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def lines_for_playback(text: str) -> list[str]:
    """Speak a normal reply as one piece so a period does not cut off the rest."""
    sentences = split_sentences(prepare_for_tts(text))
    if not sentences:
        return []
    joined = " ".join(sentences)
    if len(joined) <= 420:
        return [joined]
    return sentences


def kokoro_model_paths() -> tuple[Path, Path]:
    folder = CONFIG_DIR / "models" / "kokoro"
    return folder / "kokoro-v1.0.onnx", folder / "voices-v1.0.bin"


def kokoro_available() -> bool:
    model, voices = kokoro_model_paths()
    if not model.is_file() or not voices.is_file():
        return False
    try:
        import kokoro_onnx  # noqa: F401
    except Exception:
        return False
    return True


_LINK_TTL_SECONDS = 8.0
_link_lock = threading.Lock()
_link_up = False
_link_at = 0.0
_link_known = False


def _probe_internet() -> bool:
    """Open a short connection. Do not enable, disable, or change wifi or ethernet."""
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)):
        try:
            with socket.create_connection((host, port), timeout=0.4):
                return True
        except OSError:
            continue
    return False


def internet_ready(*, force: bool = False) -> bool:
    """True when the current wifi or ethernet path can reach the internet."""
    global _link_up, _link_at, _link_known
    now = time.monotonic()
    with _link_lock:
        if not force and _link_known and (now - _link_at) < _LINK_TTL_SECONDS:
            return _link_up
    up = _probe_internet()
    with _link_lock:
        changed = (not _link_known) or (up != _link_up)
        _link_up = up
        _link_at = time.monotonic()
        _link_known = True
    if changed:
        from silva.logger import log_info

        if up:
            log_info("Voice link: internet is up. Edge stays the voice.")
        else:
            log_info("Voice link: no internet on wifi or ethernet. Offline voice.")
    return up


def choose_backend(mode: str, *, edge_failed: bool = False, online: bool | None = None) -> str:
    """edge while the internet is up. pyttsx3 only when it is not."""
    selected = mode if mode in {"auto", "online", "offline"} else "auto"
    if selected == "offline":
        return "pyttsx3"
    if selected == "auto" and not edge_failed:
        from silva.tts_network_guard import network_is_up

        if not network_is_up():
            return "pyttsx3"
        return "edge"
    if selected == "online" and edge_failed:
        return "pyttsx3"
    if selected == "auto" and edge_failed:
        return "pyttsx3"
    return "edge"


def _output_rows(devices: list[dict] | None = None) -> list[dict]:
    if devices is not None:
        return devices
    try:
        import sounddevice as sd

        apis = list(sd.query_hostapis())
        rows: list[dict] = []
        for item in sd.query_devices():
            row = dict(item)
            try:
                row["hostapi_name"] = str(apis[int(row.get("hostapi") or 0)].get("name") or "")
            except Exception:
                row["hostapi_name"] = ""
            rows.append(row)
        return rows
    except Exception:
        return []


def _wasapi(device: dict) -> bool:
    return "wasapi" in str(device.get("hostapi_name") or "").casefold()


def _prefer_wasapi(indexes: list[int], rows: list[dict]) -> int | None:
    for index in indexes:
        if 0 <= index < len(rows) and _wasapi(rows[index]):
            return index
    return indexes[0] if indexes else None


def _is_virtual_output(name: str) -> bool:
    lowered = name.casefold()
    return any(
        token in lowered
        for token in (
            "elgato",
            "virtual",
            "steam",
            "voicemod",
            "do not use",
            "wave mic",
            "rtx-audio",
        )
    )


def find_cable_device(devices: list[dict] | None = None) -> int | None:
    """Playback index for the Elgato virtual cable, preferring the WASAPI Voice bus."""
    rows = _output_rows(devices)
    matches: list[tuple[int, str]] = []
    for index, device in enumerate(rows):
        if int(device.get("max_output_channels") or 0) < 1:
            continue
        name = str(device.get("name") or "").casefold()
        if "elgato" in name and ("cable" in name or "virtual audio" in name):
            matches.append((index, name))
    voice = [index for index, name in matches if "voice" in name and "virtual audio" in name]
    picked = _prefer_wasapi(voice, rows)
    if picked is not None:
        return picked
    cables = [index for index, name in matches if "cable" in name]
    picked = _prefer_wasapi(cables, rows)
    if picked is not None:
        return picked
    return _prefer_wasapi([index for index, _name in matches], rows)


def find_heard_device(devices: list[dict] | None = None) -> int | None:
    """Headphones she speaks on directly."""
    rows = _output_rows(devices)
    rig: list[int] = []
    fallback: list[int] = []
    for index, device in enumerate(rows):
        if int(device.get("max_output_channels") or 0) < 1:
            continue
        name = str(device.get("name") or "").casefold()
        if _is_virtual_output(name):
            continue
        if "rig 600" in name or "rig600" in name:
            rig.append(index)
        elif any(token in name for token in ("headphone", "headset", "speaker")):
            fallback.append(index)
    return _prefer_wasapi(rig or fallback, rows)


def find_model_voice_device(devices: list[dict] | None = None) -> int | None:
    """Playback device that belongs to the model, when this profile turned one on."""
    rows = _output_rows(devices)
    hits: list[int] = []
    for index, device in enumerate(rows):
        if int(device.get("max_output_channels") or 0) < 1:
            continue
        name = str(device.get("name") or "").casefold()
        if "vtube" in name:
            hits.append(index)
    return _prefer_wasapi(hits, rows)


def playback_device_indexes(devices: list[dict] | None = None) -> list[int]:
    """Headphones, or only the VTube Studio output while that connection is up."""
    try:
        from silva.avatar.user_avatar import active_model_enabled
        from silva.avatar.vtube_studio import is_connected

        if is_connected() or active_model_enabled():
            model = find_model_voice_device(devices)
            if model is not None:
                return [model]
    except Exception:
        pass
    heard = find_heard_device(devices)
    if heard is None:
        return []
    return [heard]


def apply_playback_gain(samples: np.ndarray, gain: float = HEADPHONE_GAIN) -> np.ndarray:
    audio = np.asarray(samples, dtype=np.float32) * float(gain)
    return np.clip(audio, -1.0, 1.0)


def offline_core_budget(cpu_count: int | None = None) -> int:
    """At most half the processors, so offline speech stays near 50% CPU or under."""
    count = cpu_count if cpu_count is not None else (os.cpu_count() or 1)
    return max(1, int(count) // 2)


def half_affinity_mask(system_mask: int, budget: int | None = None) -> int:
    cpus = [bit for bit in range(int(system_mask).bit_length()) if system_mask & (1 << bit)]
    if not cpus:
        return 1
    keep = offline_core_budget(len(cpus)) if budget is None else max(1, int(budget))
    keep = min(keep, len(cpus))
    mask = 0
    for bit in cpus[:keep]:
        mask |= 1 << bit
    return mask


@contextmanager
def limit_offline_cores():
    """Give offline synthesis half the CPUs, then put the process mask back."""
    if sys.platform != "win32":
        yield
        return
    kernel32 = ctypes.windll.kernel32
    process = kernel32.GetCurrentProcess()
    process_mask = ctypes.c_size_t()
    system_mask = ctypes.c_size_t()
    kernel32.GetProcessAffinityMask.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.GetProcessAffinityMask.restype = ctypes.c_int
    kernel32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    kernel32.SetProcessAffinityMask.restype = ctypes.c_int
    if not kernel32.GetProcessAffinityMask(process, ctypes.byref(process_mask), ctypes.byref(system_mask)):
        yield
        return
    previous = int(process_mask.value)
    limited = half_affinity_mask(int(system_mask.value) or previous)
    kernel32.SetProcessAffinityMask(process, ctypes.c_size_t(limited))
    try:
        yield
    finally:
        kernel32.SetProcessAffinityMask(process, ctypes.c_size_t(previous or limited))


def _lower_worker_priority() -> None:
    global _priority_set
    if _priority_set or sys.platform != "win32":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS)
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), _THREAD_PRIORITY_BELOW_NORMAL)
        _priority_set = True
    except Exception:
        _priority_set = True


def _edge_mp3(text: str) -> bytes:
    import edge_tts

    async def _run() -> bytes:
        communicate = edge_tts.Communicate(text, EDGE_VOICE)
        chunks: list[bytes] = []
        async for piece in communicate.stream():
            if piece.get("type") == "audio":
                chunks.append(piece["data"])
        return b"".join(chunks)

    try:
        return asyncio.run(asyncio.wait_for(_run(), timeout=EDGE_TIMEOUT_SECONDS))
    except TimeoutError as exc:
        raise TimeoutError("edge-tts timed out") from exc


def _decode_mp3(data: bytes) -> tuple[np.ndarray, int]:
    import miniaudio

    decoded = miniaudio.decode(data, nchannels=1, sample_rate=24000)
    samples = np.frombuffer(decoded.samples, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, int(decoded.sample_rate)


def _kokoro_pcm(text: str) -> tuple[np.ndarray, int]:
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    model, voices = kokoro_model_paths()
    original = ort.InferenceSession

    def _cpu_session(path, *args, **kwargs):
        options = kwargs.get("sess_options")
        if options is None:
            options = ort.SessionOptions()
            kwargs["sess_options"] = options
        budget = offline_core_budget()
        options.intra_op_num_threads = budget
        options.inter_op_num_threads = 1
        kwargs["providers"] = ["CPUExecutionProvider"]
        return original(path, *args, **kwargs)

    ort.InferenceSession = _cpu_session
    try:
        engine = Kokoro(str(model), str(voices))
    finally:
        ort.InferenceSession = original
    samples, rate = engine.create(text, voice=KOKORO_VOICE, speed=1.0, lang="en-us")
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    return audio, int(rate)


def _pyttsx3_pcm(text: str, speaker=None) -> tuple[np.ndarray, int]:
    import tempfile

    import pyttsx3

    engine = None
    if speaker is not None and hasattr(speaker, "_build_engine"):
        try:
            engine = speaker._build_engine()
            engine.setProperty("rate", PYTTSX3_FALLBACK_RATE)
        except Exception:
            engine = None
    if engine is None:
        engine = pyttsx3.init()
        engine.setProperty("rate", PYTTSX3_FALLBACK_RATE)
    temp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    path = temp.name
    temp.close()
    try:
        engine.save_to_file(text, path)
        engine.runAndWait()
        try:
            engine.stop()
        except Exception:
            pass
        with wave.open(path, "rb") as handle:
            rate = handle.getframerate()
            channels = handle.getnchannels()
            frames = handle.readframes(handle.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1)
        return audio, int(rate)
    finally:
        Path(path).unlink(missing_ok=True)


def _edge_pcm(text: str) -> tuple[np.ndarray, int]:
    """Try Edge twice. A cold start can miss the first short sentence."""
    last: Exception | None = None
    for _attempt in range(2):
        try:
            pcm, rate = _decode_mp3(_edge_mp3(text))
            if pcm.size == 0:
                raise RuntimeError("edge-tts returned no audio")
            return pcm, rate
        except Exception as exc:
            last = exc
    raise last or RuntimeError("edge-tts failed")


def synthesize(text: str, *, speaker=None, backend: str | None = None) -> tuple[np.ndarray, int, str]:
    """Return samples, sample rate, and which engine spoke."""
    mode = tts_mode()
    chosen = backend or choose_backend(mode)
    if chosen == "edge":
        try:
            pcm, rate = _edge_pcm(text)
            if pcm.size > 0:
                return pcm, rate, "edge"
            raise RuntimeError("edge-tts returned no audio")
        except Exception:
            from silva.logger import log_info
            from silva.tts_network_guard import network_is_up, should_announce_offline

            still_up = network_is_up(force=True)
            if still_up and mode != "offline":
                # Edge failed but internet is up — do not fall back to pyttsx3.
                # Return silence so the next sentence retries Edge.
                log_info("Edge missed this line. Internet is up, next line stays on Edge.")
                return np.zeros(1, dtype=np.float32), 24000, "edge"
            log_info("No internet. This line uses the offline voice (pyttsx3).")
            if should_announce_offline():
                _speak_offline_cue()
    if chosen == "pyttsx3":
        try:
            from silva.tts_word_clips import build_speech_parts

            parts = build_speech_parts(text)
            text = "".join(value for _kind, value, _fallback in parts if value) or text
        except Exception:
            pass
    pcm, rate = _pyttsx3_pcm(text, speaker)
    return pcm, rate, "pyttsx3"


_playback_logged = False


def _device_rate(row: dict, fallback: int) -> int:
    try:
        rate = int(float(row.get("default_samplerate") or 0))
    except (TypeError, ValueError):
        rate = 0
    return rate or int(fallback)


def _resample_mono(audio: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    if mono.size == 0 or int(source_rate) == int(target_rate):
        return mono.reshape(-1, 1)
    length = max(1, int(round(mono.size * float(target_rate) / float(source_rate))))
    old_x = np.linspace(0.0, 1.0, mono.size, endpoint=False)
    new_x = np.linspace(0.0, 1.0, length, endpoint=False)
    return np.interp(new_x, old_x, mono).astype(np.float32).reshape(-1, 1)


def _as_channels(chunk: np.ndarray, channels: int) -> np.ndarray:
    mono = np.asarray(chunk, dtype=np.float32).reshape(-1, 1)
    count = max(1, int(channels))
    if count == 1:
        return mono
    return np.repeat(mono, count, axis=1)


def _log_playback_route(heard: int | None, rows: list[dict]) -> None:
    global _playback_logged
    if _playback_logged:
        return
    _playback_logged = True
    from silva.logger import log_info

    if heard is None or not (0 <= heard < len(rows)):
        name = "system default"
    else:
        name = str(rows[heard].get("name") or heard)
    log_info(f"Voice output: {name}, level {HEADPHONE_GAIN:.0%}.")


def _open_output(sd, device: int, sample_rate: int, block: int):
    for channels in (2, 1):
        try:
            stream = sd.OutputStream(
                samplerate=sample_rate,
                device=device,
                channels=channels,
                dtype="float32",
                blocksize=block,
            )
            stream.start()
            return stream, channels
        except Exception:
            continue
    return None, 0


def play_audio(samples: np.ndarray, sample_rate: int, stop_event: threading.Event | None = None) -> bool:
    import sounddevice as sd

    from silva.media.devices import portaudio_lock

    if samples.size == 0:
        return True
    rows = _output_rows()
    heard = find_heard_device(rows)
    _log_playback_route(heard, rows)
    target = heard if heard is not None and 0 <= heard < len(rows) else None
    rate = _device_rate(rows[target], sample_rate) if target is not None else int(sample_rate)
    audio = apply_playback_gain(_resample_mono(samples, sample_rate, rate))
    block = 2048

    def _stopped() -> bool:
        return _cancel.is_set() or (stop_event is not None and stop_event.is_set())

    phones = None
    channels = 2
    try:
        with portaudio_lock():
            if target is not None:
                phones, channels = _open_output(sd, target, rate, block)
        if phones is None:
            sd.play(audio.reshape(-1), rate, device=None)
            while True:
                if _stopped():
                    sd.stop()
                    return False
                try:
                    active = bool(sd.get_stream().active)
                except Exception:
                    active = False
                if not active:
                    return True
                time.sleep(0.05)
        offset = 0
        while offset < len(audio):
            if _stopped():
                return False
            chunk = audio[offset : offset + block]
            try:
                phones.write(_as_channels(chunk, channels))
            except Exception:
                return False
            offset += len(chunk)
        return True
    finally:
        if phones is not None:
            try:
                with portaudio_lock():
                    phones.stop()
                    phones.close()
            except Exception:
                pass


def _drop_pending(pending: queue.Queue) -> None:
    while True:
        try:
            item = pending.get_nowait()
        except queue.Empty:
            return
        if not isinstance(item, tuple) or len(item) < 3:
            continue
        done = item[1]
        holder = item[2]
        if isinstance(holder, dict):
            holder["ok"] = False
        if hasattr(done, "set"):
            done.set()


def request_stop() -> None:
    _cancel.set()
    pending = _queue
    if pending is None:
        return
    _drop_pending(pending)


def _play_sentences(sentences: list[str], stop_event: threading.Event | None, speaker) -> bool:
    locked: str | None = None
    mode = tts_mode()
    for index, sentence in enumerate(sentences):
        if _cancel.is_set() or (stop_event is not None and stop_event.is_set()):
            return False
        samples, rate, engine = synthesize(sentence, speaker=speaker, backend=locked)
        # A fallback does not stick. The next line checks wifi or ethernet again.
        locked = engine if mode == "offline" or engine == "edge" else None
        if not play_audio(samples, rate, stop_event):
            return False
        if index < len(sentences) - 1:
            time.sleep(SENTENCE_PAUSE_SECONDS)
    return True


def _ensure_worker() -> queue.Queue:
    global _queue, _worker
    with _worker_lock:
        if _queue is None:
            _queue = queue.Queue()
        if _worker is None or not _worker.is_alive():
            work_queue = _queue

            def _loop(work_queue: queue.Queue = work_queue) -> None:
                # The queue object is captured here. A live reload resets the
                # module global, and looking that name up again crashed the thread.
                _lower_worker_priority()
                while True:
                    done = None
                    holder: dict | None = None
                    try:
                        item = work_queue.get()
                        sentences, done, holder, stop_event, speaker = item
                        _cancel.clear()
                        if isinstance(holder, dict):
                            holder["ok"] = _play_sentences(sentences, stop_event, speaker)
                    except Exception:
                        if isinstance(holder, dict):
                            holder["ok"] = False
                    finally:
                        if hasattr(done, "set"):
                            done.set()

            _worker = threading.Thread(target=_loop, name="silva-tts-queue", daemon=True)
            _worker.start()
        return _queue


def speak_text(text: str, *, speaker=None, stop_event: threading.Event | None = None, block: bool = True) -> bool:
    """Queue sentences. The caller waits unless block is False.

    Before each reply, silently probes wifi/ethernet. Edge stays the voice
    while online. When offline, falls back to pyttsx3 and speaks the
    offline-fallback cue exactly once per offline episode.
    """
    sentences = lines_for_playback(text)
    if not sentences:
        return True

    from silva.tts_network_guard import network_is_up, should_announce_offline

    if not network_is_up() and should_announce_offline():
        _speak_offline_cue()

    done = threading.Event()
    holder = {"ok": True}
    _ensure_worker().put((sentences, done, holder, stop_event, speaker))
    if not block:
        return True
    done.wait()
    return bool(holder["ok"])


def _speak_offline_cue() -> None:
    """Speak the offline fallback notification once, then stop."""
    import pyttsx3

    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", PYTTSX3_FALLBACK_RATE)
        engine.say("Internet is off. Switching to offline fallback.")
        engine.runAndWait()
        try:
            engine.stop()
        except Exception:
            pass
    except Exception:
        pass
