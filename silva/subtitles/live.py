"""Live subtitles for whatever is playing on this PC (browser, movie app, video player).

What it does, all on this PC:
  1. hears what your PC is playing (what goes to your headphones), never your microphone
  2. Whisper (offline) works out which language is being spoken and translates it to English;
     another language you pick is one more translation step after that
  3. finds the app that is making the sound (Chrome, Edge, VLC, Netflix app...) and shows the
     words at the bottom of THAT window, on whichever screen it's on. Never spoken.

Light on purpose:
  - its own small program at below-normal priority, so it can't freeze Silva or a game
  - Whisper on the processor only (no graphics card), "subtitles_threads" threads (default 3)
  - silence costs nothing; English speech is only "is this still English?" checks (a fraction
    of the work) unless you ask for English subtitles too
  - stops by itself when Silva closes

Settings (config.json):
  "subtitles_target": "en"          language the subtitles are shown in
  "subtitles_show_english": false   true = also subtitle English speech
  "subtitles_model": "small"        "base" is lighter, "medium" more accurate (slower)
  "subtitles_threads": 3
  "subtitles_font_size": 0          0 = sized to the video window
  "subtitles_audio_hints": [...]    capture device names to try (BEACN "Personal Mix", "Stereo Mix")
The first time, Whisper's multi-language model (~480 MB) downloads once; after that it's offline.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

import numpy as np

from silva.config import CONFIG_DIR, load_config

RATE = 16000
FOLDER = CONFIG_DIR / "subtitles"
STOP_FILE = FOLDER / "stop"
STATE_FILE = FOLDER / "state.json"
_HALLUCINATIONS = re.compile(
    r"^(?:thank you\.?|thanks for watching!?|subtitles? by .*|.*amara\.org.*|please subscribe.*|you\.?|\.+|music|\[.*\]|\(.*\))$",
    re.I,
)


def _cfg(key: str, default):
    try:
        return load_config().get(key, default)
    except Exception:
        return default


def _log(message: str) -> None:
    try:
        from silva.logger import log_info

        log_info(f"Subtitles: {message}")
    except Exception:
        pass


def _write_state(**fields) -> None:
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        data = {}
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8") or "{}")
        data.update(fields, at=time.time(), pid=os.getpid())
        STATE_FILE.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError):
        pass


def _go_easy_on_the_pc() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal
        else:
            os.nice(5)
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # window positions in real screen pixels
    except Exception:
        pass


# ---------------------------------------------------------------- hearing what the PC plays

def _to_16k_mono(block: np.ndarray, rate: int) -> np.ndarray:
    data = np.asarray(block, dtype=np.float32)
    if data.ndim == 2:
        data = data.mean(axis=1)
    if rate == RATE or len(data) == 0:
        return data
    if rate % RATE == 0:
        step = rate // RATE
        usable = len(data) - len(data) % step
        return data[:usable].reshape(-1, step).mean(axis=1)
    positions = np.linspace(0, len(data) - 1, int(len(data) * RATE / rate))
    return np.interp(positions, np.arange(len(data)), data).astype(np.float32)


class PlaybackAudio:
    """Gives 0.1 s blocks of what the PC is playing, as 16 kHz mono floats (-1..1).
    Tries, in order: Windows loopback of the default speakers (soundcard or PyAudioWPatch, if
    installed), then a recording device that carries the playback mix (BEACN Personal Mix,
    Stream Mix, Stereo Mix...)."""

    def __init__(self) -> None:
        self.name = ""
        self._read = None
        self._close = None

    def open(self) -> bool:
        for opener in (self._open_soundcard, self._open_wpatch, self._open_mix_device):
            try:
                if opener():
                    _log(f"listening to the PC's sound through {self.name}")
                    return True
            except Exception as exc:
                _log(f"{opener.__name__} not available ({str(exc)[:100]})")
        return False

    def read(self) -> np.ndarray | None:
        return self._read() if self._read else None

    def close(self) -> None:
        try:
            if self._close:
                self._close()
        except Exception:
            pass

    def _open_soundcard(self) -> bool:
        import soundcard as sc

        speaker = sc.default_speaker()
        loop = sc.get_microphone(id=str(speaker.name), include_loopback=True)
        recorder = loop.recorder(samplerate=48000, channels=2, blocksize=4800)
        recorder.__enter__()
        self.name = f"loopback of {speaker.name}"
        self._read = lambda: _to_16k_mono(recorder.record(numframes=4800), 48000)
        self._close = lambda: recorder.__exit__(None, None, None)
        return True

    def _open_wpatch(self) -> bool:
        import pyaudiowpatch as pyaudio

        pa = pyaudio.PyAudio()
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        speakers = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if not speakers.get("isLoopbackDevice"):
            for loop in pa.get_loopback_device_info_generator():
                if speakers["name"] in loop["name"]:
                    speakers = loop
                    break
            else:
                pa.terminate()
                return False
        rate = int(speakers["defaultSampleRate"])
        channels = max(1, int(speakers["maxInputChannels"]))
        frames = rate // 10
        stream = pa.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                         input_device_index=speakers["index"], frames_per_buffer=frames)
        self.name = f"loopback of {speakers['name']}"
        self._read = lambda: _to_16k_mono(
            np.frombuffer(stream.read(frames, exception_on_overflow=False), dtype=np.float32).reshape(-1, channels), rate)
        self._close = lambda: (stream.close(), pa.terminate())
        return True

    def _open_mix_device(self) -> bool:
        import pyaudio

        hints = [str(h).lower() for h in _cfg("subtitles_audio_hints", [])] or []
        hints += ["personal mix", "stream mix", "stereo mix", "what u hear", "wave out", "loopback", "monitor of"]
        pa = pyaudio.PyAudio()
        found = None
        for hint in hints:
            for index in range(pa.get_device_count()):
                info = pa.get_device_info_by_index(index)
                if info.get("maxInputChannels", 0) > 0 and hint in str(info.get("name", "")).lower():
                    found = info
                    break
            if found:
                break
        if not found:
            pa.terminate()
            return False
        rate = int(found.get("defaultSampleRate") or 48000)
        channels = 2 if found.get("maxInputChannels", 1) >= 2 else 1
        frames = rate // 10
        stream = pa.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                         input_device_index=int(found["index"]), frames_per_buffer=frames)
        self.name = str(found.get("name"))
        self._read = lambda: _to_16k_mono(
            np.frombuffer(stream.read(frames, exception_on_overflow=False), dtype=np.float32).reshape(-1, channels), rate)
        self._close = lambda: (stream.close(), pa.terminate())
        return True


class Segmenter:
    """Cuts the sound into spoken pieces: a piece ends at a short pause, or after 7 s."""

    def __init__(self) -> None:
        self.buffer: list[np.ndarray] = []
        self.noise = 0.003
        self.speech_seconds = 0.0
        self.quiet_seconds = 0.0
        self.pre: list[np.ndarray] = []

    def feed(self, block: np.ndarray) -> np.ndarray | None:
        if block is None or not len(block):
            return None
        level = float(np.sqrt(np.mean(block * block)))
        seconds = len(block) / RATE
        speaking = level > max(self.noise * 3.0, 0.004)
        if not speaking:
            self.noise = self.noise * 0.95 + level * 0.05  # follows the background level
        if not self.buffer:
            if speaking:
                self.buffer = self.pre[-2:] + [block]  # keep 0.2 s before the first sound
                self.speech_seconds, self.quiet_seconds = seconds, 0.0
            else:
                self.pre = (self.pre + [block])[-2:]
            return None
        self.buffer.append(block)
        if speaking:
            self.speech_seconds += seconds
            self.quiet_seconds = 0.0
        else:
            self.quiet_seconds += seconds
        total = sum(len(b) for b in self.buffer) / RATE
        if (self.quiet_seconds >= 0.45 and self.speech_seconds >= 0.8) or total >= 7.0 or \
                (self.quiet_seconds >= 1.2 and self.speech_seconds < 0.8):
            piece = np.concatenate(self.buffer)
            enough = self.speech_seconds >= 0.6
            self.buffer, self.pre = [], []
            return piece if enough else None
        return None


# ---------------------------------------------------------------- understanding it

class Translator:
    def __init__(self) -> None:
        from faster_whisper import WhisperModel

        name = str(_cfg("subtitles_model", "small") or "small")
        if name.endswith(".en"):
            name = name[:-3]  # English-only models can't hear other languages
        threads = max(1, min(6, int(_cfg("subtitles_threads", 3) or 3)))
        try:
            self.model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads, num_workers=1,
                                      local_files_only=True)
        except Exception:
            _log(f"downloading the Whisper '{name}' model once (about 480 MB for small)...")
            self.model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads, num_workers=1)
        self.english_run = 0
        _log(f"ready: Whisper {name} on the processor ({threads} threads)")

    def _language(self, audio: np.ndarray) -> tuple[str, float]:
        try:
            language, probability, _all = self.model.detect_language(audio)
            return str(language), float(probability)
        except Exception:
            return "", 0.0

    def hear(self, audio: np.ndarray) -> tuple[str, str]:
        """(language code, English text). Empty text when there's nothing to show."""
        show_english = bool(_cfg("subtitles_show_english", False))
        if not show_english and self.english_run >= 2:
            # it's been English lately: a quick language check instead of a full translation
            language, probability = self._language(audio)
            if language == "en" and probability >= 0.5:
                return "en", ""
        segments, info = self.model.transcribe(
            audio, task="translate", beam_size=2, vad_filter=True, condition_on_previous_text=False,
            vad_parameters={"threshold": 0.4, "min_speech_duration_ms": 200},
        )
        language = str(getattr(info, "language", "") or "")
        if language == "en" and getattr(info, "language_probability", 0) >= 0.5:
            self.english_run += 1
            if not show_english:
                return "en", ""
        else:
            self.english_run = 0
        parts = []
        for segment in segments:
            text = " ".join(str(segment.text or "").split())
            if not text or _HALLUCINATIONS.match(text):
                continue
            if float(getattr(segment, "no_speech_prob", 0) or 0) > 0.6 and float(getattr(segment, "avg_logprob", 0) or 0) < -0.8:
                continue
            parts.append(text)
        return language, " ".join(parts)


def to_target(text: str, source: str) -> str:
    """English from Whisper -> the language you picked (English needs nothing more)."""
    target = str(_cfg("subtitles_target", "en") or "en").split("-")[0].lower()
    if not text or target == "en":
        return text
    if target == source:
        return text
    try:  # offline, if Argos Translate and the English->target package are installed
        import argostranslate.translate as argos

        done = argos.translate(text, "en", target)
        if done and done != text:
            return done
    except Exception:
        pass
    if bool(_cfg("subtitles_allow_online_translation", True)):
        try:
            from silva.commands.translate import translate_text

            done = translate_text(text, target, "en")
            if done:
                return done
        except Exception:
            pass
    return text


def language_name(code: str) -> str:
    try:
        from faster_whisper.tokenizer import _LANGUAGE_CODES  # noqa: F401
    except Exception:
        pass
    names = {"es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese", "ru": "Russian",
             "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "ar": "Arabic", "hi": "Hindi", "ur": "Urdu",
             "fa": "Persian", "tr": "Turkish", "nl": "Dutch", "pl": "Polish", "uk": "Ukrainian", "vi": "Vietnamese",
             "th": "Thai", "id": "Indonesian", "he": "Hebrew", "el": "Greek", "sv": "Swedish", "no": "Norwegian",
             "da": "Danish", "fi": "Finnish", "cs": "Czech", "hu": "Hungarian", "ro": "Romanian", "tl": "Tagalog",
             "ps": "Pashto", "pa": "Punjabi", "bn": "Bengali", "ta": "Tamil", "en": "English"}
    return names.get(code, code.upper() if code else "")


# ---------------------------------------------------------------- which window is playing

def _process_name(pid: int) -> str:
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # query limited information
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(260)
            buffer = ctypes.create_unicode_buffer(260)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return Path(buffer.value).name.lower()
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def loudest_app() -> str:
    """The program making the most sound right now (chrome.exe, vlc.exe...), not Silva."""
    if sys.platform != "win32":
        return ""
    try:
        from pycaw.pycaw import AudioUtilities

        try:
            from pycaw.pycaw import IAudioMeterInformation
        except ImportError:
            from pycaw.api.endpointvolume import IAudioMeterInformation

        best, loudest = "", 0.002
        for session in AudioUtilities.GetAllSessions():
            process = session.Process
            if process is None or process.pid == os.getpid():
                continue
            name = str(process.name() or "").lower()
            if not name or name.startswith("python") or "beacn" in name or name in {"audiodg.exe", "svchost.exe"}:
                continue
            try:
                meter = session._ctl.QueryInterface(IAudioMeterInformation)
                peak = float(meter.GetPeakValue())
            except Exception:
                continue
            if peak > loudest:
                best, loudest = name, peak
        return best
    except Exception:
        return ""


def window_for(app: str) -> tuple[int, int, int, int] | None:
    """Screen rectangle of the app's main window (the one you're looking at if several)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        found: list[tuple[int, int, tuple[int, int, int, int]]] = []
        foreground = user32.GetForegroundWindow()

        def rect_of(hwnd) -> tuple[int, int, int, int]:
            box = wintypes.RECT()
            try:  # the visible frame, without the invisible resize border
                ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(box), ctypes.sizeof(box))
            except Exception:
                user32.GetWindowRect(hwnd, ctypes.byref(box))
            return box.left, box.top, box.right, box.bottom

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if _process_name(pid.value) != app:
                return True
            box = rect_of(hwnd)
            area = max(0, box[2] - box[0]) * max(0, box[3] - box[1])
            if area > 200 * 150:
                found.append((1 if hwnd == foreground else 0, area, box))
            return True

        user32.EnumWindows(each, 0)
        if not found:
            return None
        found.sort(reverse=True)  # the one in front first, else the biggest
        return found[0][2]
    except Exception:
        return None


# ---------------------------------------------------------------- the subtitle bar

class Overlay:
    """Words at the bottom of the video window: white with a dark outline, no box,
    clicks go straight through to the video."""

    KEY = "#010203"  # this colour becomes see-through

    def __init__(self) -> None:
        import tkinter as tk

        self.tk = tk
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=self.KEY)
        try:
            self.root.attributes("-transparentcolor", self.KEY)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self.root, bg=self.KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.lines: list[tuple[str, str, float]] = []  # (language, text, shown at)
        self.box = (100, 600, 1100, 760)
        self.root.geometry("10x10+0+0")
        self.root.update_idletasks()
        self._click_through()
        self.root.withdraw()

    def _click_through(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            # layered + click-through + not in the taskbar + never takes focus from the video
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000)
        except Exception:
            pass

    def place(self, rect: tuple[int, int, int, int] | None) -> None:
        if rect is None:
            width = self.root.winfo_screenwidth()
            height = self.root.winfo_screenheight()
            rect = (0, 0, width, height)
        left, top, right, bottom = rect
        width, height = right - left, bottom - top
        bar_w = int(width * 0.86)
        bar_h = max(90, int(height * 0.2))
        x = left + (width - bar_w) // 2
        y = bottom - bar_h - int(height * 0.06)
        if (x, y, bar_w, bar_h) != self.box:
            self.box = (x, y, bar_w, bar_h)
            self.root.geometry(f"{bar_w}x{bar_h}+{x}+{y}")
            self.draw()

    def show(self, language: str, text: str) -> None:
        self.lines = (self.lines + [(language, text, time.time())])[-2:]
        self.draw()

    def tidy(self) -> None:
        now = time.time()
        keep = [line for line in self.lines if now - line[2] < 4.0 + len(line[1]) / 18.0]
        if keep != self.lines:
            self.lines = keep
            self.draw()

    def draw(self) -> None:
        c = self.canvas
        c.delete("all")
        if not self.lines:
            self.root.withdraw()
            return
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        _x, _y, width, height = self.box
        size = int(_cfg("subtitles_font_size", 0) or 0) or max(16, min(34, height // 5))
        font = ("Segoe UI", size, "bold")
        text = "\n".join(t for _lang, t, _at in self.lines)
        language = language_name(self.lines[-1][0])
        cx, cy = width // 2, height - 8
        for dx in (-2, -1, 0, 1, 2):  # dark outline so it reads on any picture
            for dy in (-2, 0, 2):
                if dx or dy:
                    c.create_text(cx + dx, cy + dy, text=text, fill="#000000", font=font, anchor="s",
                                  width=width - 20, justify="center")
        c.create_text(cx, cy, text=text, fill="#ffffff", font=font, anchor="s", width=width - 20, justify="center")
        if language and language != "English":
            c.create_text(12, 10, text=f"[{language}]", fill="#d8d8d8", font=("Segoe UI", max(10, size // 2)), anchor="nw")


# ---------------------------------------------------------------- running it

def main() -> None:
    _go_easy_on_the_pc()
    FOLDER.mkdir(parents=True, exist_ok=True)
    STOP_FILE.unlink(missing_ok=True)
    _write_state(running=True, status="starting")
    parent = int(os.environ.get("SILVA_PARENT_PID") or 0)
    pieces: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=3)
    shown: "queue.Queue[tuple[str, str]]" = queue.Queue()
    stop = threading.Event()

    audio = PlaybackAudio()
    if not audio.open():
        _write_state(running=False, status="no_audio")
        _log("couldn't hear the PC's sound: no loopback and no playback-mix recording device found")
        return

    def listen() -> None:
        cutter = Segmenter()
        while not stop.is_set():
            try:
                piece = cutter.feed(audio.read())
            except Exception as exc:
                _log(f"sound stopped ({str(exc)[:100]})")
                time.sleep(1.0)
                continue
            if piece is not None:
                try:
                    pieces.put_nowait(piece)
                except queue.Full:  # falling behind: drop the oldest so subtitles stay current
                    try:
                        pieces.get_nowait()
                        pieces.put_nowait(piece)
                    except queue.Empty:
                        pass

    def understand() -> None:
        try:
            translator = Translator()
        except Exception as exc:
            _log(f"Whisper couldn't start ({str(exc)[:160]})")
            _write_state(running=False, status="no_model")
            stop.set()
            return
        _write_state(running=True, status="listening")
        while not stop.is_set():
            try:
                piece = pieces.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                language, english = translator.hear(piece)
            except Exception as exc:
                _log(f"couldn't translate a piece ({str(exc)[:120]})")
                continue
            if english:
                shown.put((language, to_target(english, language)))
                _write_state(last_language=language)

    threading.Thread(target=listen, name="subtitles-listen", daemon=True).start()
    threading.Thread(target=understand, name="subtitles-understand", daemon=True).start()

    overlay = Overlay()
    last_place = [0.0]

    def tick() -> None:
        if stop.is_set() or STOP_FILE.exists() or (parent and not _alive(parent)):
            stop.set()
            audio.close()
            _write_state(running=False, status="stopped")
            overlay.root.destroy()
            return
        while not shown.empty():
            overlay.show(*shown.get_nowait())
        if time.time() - last_place[0] > 1.0:  # follow the video window if it moves or goes full screen
            last_place[0] = time.time()
            app = loudest_app()
            overlay.place(window_for(app) if app else None)
        overlay.tidy()
        overlay.root.after(150, tick)

    overlay.root.after(150, tick)
    overlay.root.mainloop()


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            ctypes.windll.kernel32.CloseHandle(handle)
            return code.value == 259  # still running
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    main()
