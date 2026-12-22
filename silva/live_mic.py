"""Always-open microphone with a short memory, so nothing you say is lost.

Before: Silva opened the mic, listened for one phrase, CLOSED it, then worked out what you said
(Whisper takes a second or two) and opened it again. Anything said in that gap was gone, and
the first sound of a word was often clipped as the mic opened: "wake up" -> "break up", and
you had to say things twice.

Now one small thread keeps the mic open and puts every 1/16 second of sound into a queue. The
listener reads from that queue, so speech that arrives while Silva is still thinking about the
last phrase is waiting for her, and the moments just before you start talking are kept too.

Light: one 16-bit mono stream, a few small numbers per block (gain and the audio-panel meter).
Settings (config.json):
  "stt_continuous_mic": true      false = the old open/close-per-phrase way
  "stt_backlog_seconds": 4        how much waiting speech is kept between phrases
"""

from __future__ import annotations

import collections
import threading
import time

import speech_recognition as sr

from silva.config import load_config


class LiveMic(sr.AudioSource):
    """Looks like a speech_recognition microphone (SAMPLE_RATE, SAMPLE_WIDTH, CHUNK, stream.read)
    so the existing listener code uses it unchanged."""

    CHUNK = 1024
    SAMPLE_WIDTH = 2

    def __init__(self, device_index: int | None) -> None:  # noqa: D107 (AudioSource has no __init__ to call)
        self.device_index = device_index
        self.SAMPLE_RATE = 16000
        self._blocks: collections.deque = collections.deque(maxlen=int(30 * 16000 / self.CHUNK))  # 30 s at most
        self._ready = threading.Condition()
        self._stop = threading.Event()
        self._opened = threading.Event()
        self.error = ""
        self.last_block = time.time()  # when the mic last sent sound (a frozen mic stops sending)
        self.stream = self  # the listener calls source.stream.read(...)
        self._thread = threading.Thread(target=self._run, name="silva-live-mic", daemon=True)
        self._thread.start()
        self._opened.wait(3.0)

    # ---------------------------------------------------------- the capture thread
    def _run(self) -> None:
        try:
            import pyaudio

            from silva.media.devices import portaudio_lock
        except Exception as exc:
            self.error = str(exc)
            self._opened.set()
            return
        pa = stream = None
        try:
            with portaudio_lock():
                pa = pyaudio.PyAudio()
                if self.device_index is not None:
                    info = pa.get_device_info_by_index(self.device_index)
                    self.SAMPLE_RATE = int(info.get("defaultSampleRate") or 16000)
                else:
                    self.SAMPLE_RATE = int(pa.get_default_input_device_info().get("defaultSampleRate") or 16000)
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=self.SAMPLE_RATE, input=True,
                                 input_device_index=self.device_index, frames_per_buffer=self.CHUNK)
        except Exception as exc:
            self.error = str(exc)
            self._opened.set()
            if pa is not None:
                pa.terminate()
            return
        self.last_block = time.time()
        self._opened.set()
        try:
            while not self._stop.is_set():
                raw = stream.read(self.CHUNK, exception_on_overflow=False)
                raw = _gain_and_meter(raw)
                self.last_block = time.time()
                with self._ready:
                    self._blocks.append((time.time(), raw))
                    self._ready.notify_all()
        except Exception as exc:
            self.error = str(exc)
        finally:
            try:
                with portaudio_lock():
                    stream.stop_stream()
                    stream.close()
                    pa.terminate()
            except Exception:
                pass
            with self._ready:
                self._ready.notify_all()

    # ---------------------------------------------------------- what the listener uses
    STALL_SECONDS = 5.0

    @property
    def stalled(self) -> bool:
        """The mic stream froze: no sound at all for a few seconds (Windows slept, the BEACN or
        Fifine restarted, or the device was unplugged). A working mic sends ~40 blocks a second,
        even in a silent room, so this never happens while it works."""
        return self._thread.is_alive() and time.time() - self.last_block > self.STALL_SECONDS

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and not self.error and not self.stalled

    def read(self, size: int, *args, **kwargs) -> bytes:
        """The next block of sound (waits for it). Silence if the mic stopped, so a listen
        always ends instead of hanging."""
        with self._ready:
            if not self._blocks:
                self._ready.wait(1.0)
            if self._blocks:
                return self._blocks.popleft()[1]
        return b"\x00\x00" * size

    def keep_recent(self, seconds: float | None = None) -> None:
        """Before a new listen: drop sound older than a few seconds (keep what you JUST said)."""
        if seconds is None:
            try:
                seconds = float(load_config().get("stt_backlog_seconds", 4))
            except (TypeError, ValueError):
                seconds = 4.0
        cutoff = time.time() - max(0.5, seconds)
        with self._ready:
            while self._blocks and self._blocks[0][0] < cutoff:
                self._blocks.popleft()

    def recent(self, seconds: float = 0.6) -> bytes:
        """The last bit of sound, without taking it away from the listener."""
        cutoff = time.time() - seconds
        with self._ready:
            return b"".join(raw for at, raw in self._blocks if at >= cutoff)

    def clear(self) -> None:
        with self._ready:
            self._blocks.clear()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(0.3 if self.stalled else 2.0)  # a frozen stream never returns; don't wait on it

    # a speech_recognition source is used with "with source as s:"; the stream stays open
    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False


def _gain_and_meter(raw: bytes) -> bytes:
    try:  # the mic doctor (Ultron protocol) keeps the loudness of the last minute, to notice when she can't hear you
        from silva import mic_doctor

        mic_doctor.note_block(raw)
    except Exception:
        pass
    try:
        from silva import audio_settings

        raw = audio_settings.apply_gain(raw, 2)
        if audio_settings._panel_open():
            import numpy as np

            samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
            audio_settings.send_level("in", float(np.sqrt(np.mean(samples * samples))) / 32768.0 if samples.size else 0.0)
    except Exception:
        pass
    return raw


def enabled() -> bool:
    try:
        return bool(load_config().get("stt_continuous_mic", True))
    except Exception:
        return True


_CURRENT: dict = {"mic": None, "stalled": 0}
_LOCK = threading.Lock()


def get(device_index: int | None) -> LiveMic | None:
    """The always-open mic for this device (started once, restarted if the device changes)."""
    with _LOCK:
        mic = _CURRENT.get("mic")
        if mic is not None and mic.device_index == device_index and mic.alive:
            return mic
        if mic is not None:
            if mic.stalled or mic.error:
                _CURRENT["stalled"] = _CURRENT.get("stalled", 0) + 1
                try:
                    from silva.logger import log_info

                    log_info("Microphone stopped sending sound (" + (mic.error or "frozen stream") + "); reopening it.")
                except Exception:
                    pass
            mic.close()
        mic = LiveMic(device_index)
        if not mic.alive:
            _CURRENT["mic"] = None
            return None
        _CURRENT["mic"] = mic
        return mic


def take_stall() -> bool:
    """True once after the mic froze, so the listener can look for the device again
    (after a restart Windows can give the same mic a new number)."""
    with _LOCK:
        if _CURRENT.get("stalled"):
            _CURRENT["stalled"] = 0
            return True
    return False


def stop() -> None:
    """Let go of the mic (another window needs it, or the device went away)."""
    with _LOCK:
        mic = _CURRENT.get("mic")
        _CURRENT["mic"] = None
    if mic is not None:
        mic.close()
