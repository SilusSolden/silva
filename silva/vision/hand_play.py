"""Hand modes on the glass window (or the visual): draw in the air, play strings like a guitar, and point at
things so Silva outlines them.

  draw     - pinch (thumb and index together) to put the pen down, move, open your hand to lift it.
             Each line keeps its own colour. "clear the drawing", "undo that line".
             Rub lines out with a fist (every line it touches goes), or wave an open hand side to side to wipe it all.
  strings  - six strings across the screen. Swipe a fingertip across one to pluck it. Pinch a string to grab it,
             pull it to stretch it (higher note, louder), open your hand to let it go and it rings out.
             Where you grab along the string works like a fret: further along = higher.
             Pinch in empty space and pull: that line becomes a new string (longer = lower). "Make my own guitar"
             starts with none, so you build the whole instrument; "this is a harp" names it, saves it and makes it
             sound like one ("bring up my harp" next time).
  outline  - point at something and hold still: Silva's eyes outline it (silva/vision/vision.py does the work,
             this file just draws it): rings close in from outside and grow from inside until they meet the
             thing's edge, then the name and how sure she is.

Everything here uses the 21 hand points the eyes already send (state.json). No graphics card: the sound is a
tiny plucked-string synth (Karplus-Strong) made once per note and cached; lines are plain canvas lines.
"""

from __future__ import annotations

import io
import math
import os
import sys
import threading
import time
import wave

import numpy as np

PINCH_ON, PINCH_OFF = 0.30, 0.48       # thumb-to-index distance, as a share of the palm length (with a gap, so it doesn't flicker)
COLORS = ("#3fe0ff", "#ffb02e", "#5dffa0", "#ff6ad5", "#fff36b", "#ff5c5c")
STRING_Y = (0.30, 0.39, 0.48, 0.57, 0.66, 0.75)  # raw camera coords (0-1), top to bottom
STRING_X = (0.12, 0.88)
NOTES = (329.63, 246.94, 196.00, 146.83, 110.00, 82.41)  # high E, B, G, D, A, low E (a guitar's open strings)


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def pinch(points: list) -> tuple[float, tuple]:
    """(how closed the pinch is as a share of the palm, the point between thumb and index)."""
    if len(points) != 21:
        return 9.0, (0.0, 0.0)
    palm = max(1e-4, _dist(points[0], points[9]))
    t, i = points[4], points[8]
    return _dist(t, i) / palm, ((t[0] + i[0]) / 2, (t[1] + i[1]) / 2)


class Hand:
    """One hand's pinch, with hysteresis: closing under 0.30 starts it, opening past 0.48 ends it."""

    def __init__(self) -> None:
        self.down = False
        self.at = (0.0, 0.0)
        self.tip = None      # index fingertip, last frame
        self.tip_t = 0.0

    def update(self, points: list) -> tuple[str, tuple]:
        """-> ("start" | "move" | "end" | "", where)."""
        ratio, mid = pinch(points)
        event = ""
        if not self.down and ratio < PINCH_ON:
            self.down, event = True, "start"
        elif self.down and ratio > PINCH_OFF:
            self.down, event = False, "end"
        elif self.down:
            event = "move"
        if self.down:
            self.at = (0.6 * self.at[0] + 0.4 * mid[0], 0.6 * self.at[1] + 0.4 * mid[1]) if event == "move" else mid
        return event, self.at


# ------------------------------------------------------------------ drawing
class Sketch:
    def __init__(self) -> None:
        self.strokes: list[dict] = []
        self.hands: dict[str, Hand] = {}
        self.live: dict[str, dict] = {}

    def clear(self) -> None:
        self.strokes, self.live = [], {}

    def undo(self) -> None:
        if self.strokes:
            self.strokes.pop()

    def erase_near(self, at: tuple, radius: float) -> bool:
        """A fist moving over lines rubs them out (each line it touches goes)."""
        before = len(self.strokes)
        self.strokes = [s for s in self.strokes if s in self.live.values() or
                        min(_dist(at, p) for p in s["pts"]) > radius]
        return len(self.strokes) != before

    def _wave(self, key: str, x: float) -> bool:
        """An open hand waved side to side (three quick turns) wipes everything."""
        now = time.monotonic()
        hist = self.waves.setdefault(key, [])
        hist.append((now, x))
        del hist[:-30]
        hist[:] = [(t, v) for t, v in hist if now - t < 1.4]
        turns, last_dir, span = 0, 0, 0.0
        for (t0, a), (t1, b) in zip(hist, hist[1:]):
            d = 1 if b - a > 0.012 else -1 if a - b > 0.012 else 0
            if d and last_dir and d != last_dir:
                turns += 1
            if d:
                last_dir = d
        if hist:
            span = max(v for _t, v in hist) - min(v for _t, v in hist)
        if turns >= 3 and span > 0.15:
            hist.clear()
            return True
        return False

    def update(self, hands: list) -> bool:
        """True if something changed (so the window redraws)."""
        changed = False
        if not hasattr(self, "waves"):
            self.waves: dict = {}
        self.eraser = []
        for i, hand in enumerate(hands):
            pts = hand.get("points") or []
            if len(pts) == 21 and self.strokes:
                palm = max(1e-4, _dist(pts[0], pts[9]))
                tips = [_dist(pts[0], pts[t]) / palm for t in (8, 12, 16, 20)]
                reach = sum(tips) / 4
                centre = ((pts[0][0] + pts[9][0]) / 2, (pts[0][1] + pts[9][1]) / 2)
                if max(tips) < 1.2 and not (self.hands.get(str(hand.get("side") or i)) or Hand()).down:  # a fist (every finger curled): an eraser
                    self.eraser.append(centre)
                    if self.erase_near(centre, palm * 0.9):
                        changed = True
                    continue
                if reach > 1.6 and self._wave(str(hand.get("side") or i), centre[0]):  # open hand waved: wipe it all
                    self.clear()
                    return True
            key = str(hand.get("side") or i)
            h = self.hands.setdefault(key, Hand())
            event, at = h.update(hand.get("points") or [])
            if event == "start":
                stroke = {"pts": [at], "color": COLORS[len(self.strokes) % len(COLORS)]}
                self.strokes.append(stroke)
                self.live[key] = stroke
                changed = True
            elif event == "move" and key in self.live:
                pts = self.live[key]["pts"]
                if _dist(pts[-1], at) > 0.004:
                    pts.append(at)
                    changed = True
            elif event == "end":
                stroke = self.live.pop(key, None)
                if stroke and len(stroke["pts"]) < 2:
                    self.strokes.remove(stroke)  # a tap, not a line
                changed = True
        return changed

    def pen(self) -> list[tuple]:
        """Where each pen is down right now (to draw a little dot)."""
        return [h.at for k, h in self.hands.items() if h.down]


# ------------------------------------------------------------------ the sound
_SR = 22050
_CACHE: dict[tuple, np.ndarray] = {}
_LOCK = threading.Lock()
EVENTS: list[tuple[float, float, float]] = []   # (time, hz, loudness): for the demo recording

# how each instrument sounds: (how long a note rings, brightness 0-1, octave shift, seconds)
KINDS = {"guitar": (0.996, 0.25, 0, 1.6), "bass": (0.998, 0.05, -1, 2.0), "harp": (0.998, 0.45, 0, 2.4),
         "ukulele": (0.993, 0.35, 1, 1.0), "banjo": (0.990, 0.6, 0, 0.9), "violin": (0.997, 0.5, 1, 1.8),
         "cello": (0.998, 0.15, -1, 2.2), "piano": (0.997, 0.3, 0, 2.0), "sitar": (0.997, 0.7, 0, 2.2), "lyre": (0.997, 0.4, 0, 2.0)}


def kind_of(name: str) -> str:
    """"my sky harp" -> "harp"; anything else plays like a guitar."""
    words = str(name or "").lower()
    return next((k for k in KINDS if k in words), "bass" if "bass" in words else "guitar")


def pluck_wave(hz: float, seconds: float | None = None, kind: str = "guitar") -> np.ndarray:
    """A plucked string (Karplus-Strong): a noise burst that rings through a short delay line and softens."""
    decay, bright, octave, length = KINDS.get(kind, KINDS["guitar"])
    hz = hz * (2.0 ** octave)
    seconds = seconds or length
    key = (int(round(hz * 4)), kind, round(seconds, 2))
    if key in _CACHE:
        return _CACHE[key]
    n = max(2, int(_SR / hz))
    total = int(_SR * seconds)
    rng = np.random.default_rng(key[0])
    out = np.zeros(total + n + 1, dtype=np.float32)
    out[:n] = rng.uniform(-1, 1, n).astype(np.float32)
    for k in range(n, total, n):  # each period is the last one, smoothed a little (less smoothing = brighter)
        prev = out[k - n:k + 1]
        smooth = 0.5 * (prev[:-1] + prev[1:])
        out[k:k + n] = (decay * ((1 - bright) * smooth + bright * prev[:-1]))[:len(out[k:k + n])]
    if kind == "piano":  # a second string a hair out of tune: the piano shimmer
        out[:total] = 0.6 * out[:total] + 0.4 * np.interp(np.arange(total) * 1.002, np.arange(total), out[:total]).astype(np.float32)
    wave_ = out[:total] * np.linspace(1.0, 0.0, total, dtype=np.float32) ** 0.5
    wave_ /= max(1e-3, float(np.abs(wave_).max()))
    _CACHE[key] = wave_
    return wave_


def _wav_bytes(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 30000).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_SR)
        w.writeframes(pcm)
    return buf.getvalue()


class Mixer:
    """Plays notes over each other, like real strings still ringing. One small sound stream (opened on the first
    note, closed again after a few quiet seconds, so it uses nothing while you're not playing).
    Plays on the speakers / headphones picked in Silva's audio settings, else the RIG 600, else the Windows default."""

    def __init__(self) -> None:
        self.voices: list[list] = []   # [samples, position]
        self.stream = None
        self.channels = 1
        self.quiet_since = 0.0
        self.lock = threading.Lock()
        self.failed = False
        self.file_n = 0

    def _device(self, sd):
        try:
            from silva.audio_settings import output_device

            wanted = output_device().casefold()
        except Exception:
            wanted = ""
        try:
            rows = list(sd.query_devices())
        except Exception:
            return None
        outs = [(i, str(d.get("name") or "").casefold()) for i, d in enumerate(rows) if int(d.get("max_output_channels") or 0) > 0]
        for test in ((lambda n: wanted and (n == wanted or wanted.startswith(n[:28]))), (lambda n: "rig 600" in n or "rig600" in n)):
            picked = [i for i, n in outs if test(n) and "hands-free" not in n]
            if picked:
                return picked[0]
        return None

    def _open(self) -> bool:
        if self.stream is not None:
            return True
        if self.failed:
            return False
        try:
            import sounddevice as sd

            device = self._device(sd)
            for channels in (2, 1):
                for dev in (device, None) if device is not None else (None,):
                    try:
                        self.stream = sd.OutputStream(samplerate=_SR, channels=channels, dtype="float32", blocksize=256,
                                                      device=dev, latency="low", callback=self._fill)
                        self.stream.start()
                        self.channels = channels
                        return True
                    except Exception:
                        self.stream = None
        except Exception:
            pass
        self.failed = True  # no sound stream on this PC: play through Windows' own player instead
        return False

    def _fill(self, out, frames, _time, _status) -> None:
        mix = np.zeros(frames, dtype=np.float32)
        with self.lock:
            keep = []
            for v in self.voices:
                part = v[0][v[1]:v[1] + frames]
                mix[:len(part)] += part
                v[1] += frames
                if v[1] < len(v[0]):
                    keep.append(v)
            self.voices = keep
        mix = np.tanh(mix * 0.8)  # several loud notes at once never crackle
        out[:] = mix.reshape(-1, 1) if self.channels == 1 else np.repeat(mix.reshape(-1, 1), self.channels, axis=1)

    def add(self, samples: np.ndarray) -> None:
        if self._open():
            with self.lock:
                self.voices = self.voices[-12:] + [[samples, 0]]
                self.quiet_since = time.monotonic() + len(samples) / _SR
            return
        self._winsound(samples)

    def _winsound(self, samples: np.ndarray) -> None:
        """Fallback: mix what's still ringing and hand Windows a short sound file (it can't play from memory
        in the background, which is why you heard nothing before)."""
        if sys.platform != "win32":
            return
        now = time.monotonic()
        with self.lock:
            self.voices = [v for v in self.voices if now - v[1] < len(v[0]) / _SR] + [[samples, now]]
            length = max(len(v[0]) - int((now - v[1]) * _SR) for v in self.voices)
            mix = np.zeros(max(1, length), dtype=np.float32)
            for v in self.voices:
                part = v[0][int((now - v[1]) * _SR):]
                mix[:len(part)] += part * 0.6
        try:
            import tempfile
            import winsound

            self.file_n = (self.file_n + 1) % 4
            path = os.path.join(tempfile.gettempdir(), f"silva_pluck_{self.file_n}.wav")
            with open(path, "wb") as f:
                f.write(_wav_bytes(np.tanh(mix)))
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    def idle(self) -> None:
        """Close the stream after a few quiet seconds."""
        if self.stream is not None and not self.voices and time.monotonic() - self.quiet_since > 4.0:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None


MIXER = Mixer()
VOLUME = [0.4]   # 0 (muted) to 1 (full): "turn the guitar down", "guitar volume 30 percent" (the window sets this)


def play(hz: float, loud: float = 0.7, kind: str = "guitar") -> None:
    """Pluck a note. Strings still ringing keep ringing (they're mixed in), like a real guitar."""
    EVENTS.append((time.time(), hz, loud))
    log = os.environ.get("SILVA_PLAY_LOG")
    if log:  # the demo recording writes the notes down so the video can have the sound
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"{time.time():.3f} {hz:.2f} {loud:.2f} {kind}\n")
        except OSError:
            pass
    if sys.platform != "win32" and not os.environ.get("SILVA_SOUND_ANYWHERE"):
        return
    try:
        if VOLUME[0] <= 0:
            return  # muted
        MIXER.add(pluck_wave(hz, kind=kind) * max(0.15, min(1.0, loud)) * VOLUME[0])
    except Exception:
        pass


# ------------------------------------------------------------------ the strings (the six of a guitar, or ones you draw)
def _seg(p, a, b) -> tuple[float, float]:
    """(distance from p to the segment a-b, where along it 0-1)."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    ln = dx * dx + dy * dy or 1e-9
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / ln))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy)), t


def _side(p, a, b) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _crossed(p0, p1, a, b) -> bool:
    """Did the fingertip's move p0 -> p1 cross the string a-b?"""
    return _side(p0, a, b) * _side(p1, a, b) < 0 and _side(a, p0, p1) * _side(b, p0, p1) < 0


def length_note(length: float) -> float:
    """A string you draw: longer is lower, like real strings, snapped to a real note (low E to two octaves up)."""
    share = max(0.0, min(1.0, (0.85 - length) / 0.75))
    return 82.41 * 2 ** (round(share * 24) / 12)


def default_strings() -> list[dict]:
    return [{"a": (STRING_X[0], y), "b": (STRING_X[1], y), "hz": hz} for y, hz in zip(STRING_Y, NOTES)]


class Strings:
    def __init__(self) -> None:
        self.hands: dict[str, Hand] = {}
        self.grab: dict[str, dict] = {}       # hand -> {"string", "t"}
        self.drawing: dict[str, dict] = {}    # hand -> {"a", "b"}: a new string you're pulling out with a pinch
        self.kind = "guitar"
        self.name = ""
        self.set_strings(default_strings())
        self.last_note = ""

    def set_strings(self, strings: list[dict]) -> None:
        self.strings = [dict(s, a=tuple(s["a"]), b=tuple(s["b"])) for s in strings]
        self.ring = [0.0] * len(self.strings)    # how much each string is still shaking
        self.bend = [0.0] * len(self.strings)    # how far it's pulled (sideways from the string)
        self.bend_t = [0.5] * len(self.strings)
        self.grab, self.drawing = {}, {}

    def custom(self, kind: str = "guitar") -> None:
        """Start an empty instrument: every line you pull out with a pinch becomes a string."""
        self.set_strings([])
        self.kind, self.name = kind, ""

    def undo(self) -> None:
        if self.strings:
            self.set_strings(self.strings[:-1])

    def _fret(self, t: float) -> float:
        """Further along the string (from where it starts) = shorter string = higher, up to an octave."""
        return 2 ** max(0.0, min(1.0, t))

    def _near(self, at) -> tuple[int, float, float]:
        best = (-1, 9.0, 0.5)
        for i, s in enumerate(self.strings):
            d, t = _seg(at, s["a"], s["b"])
            if d < best[1]:
                best = (i, d, t)
        return best

    def update(self, hands: list, dt: float) -> bool:
        changed = any(r > 0.01 for r in self.ring) or bool(self.drawing)
        self.ring = [r * math.exp(-dt * 2.5) for r in self.ring]
        for i, hand in enumerate(hands):
            pts = hand.get("points") or []
            if len(pts) != 21:
                continue
            key = str(hand.get("side") or i)
            h = self.hands.setdefault(key, Hand())
            event, at = h.update(pts)
            tip = tuple(pts[8])
            # swipe: the index fingertip crossed a string since last frame
            if h.tip is not None and not h.down and key not in self.grab:
                for s, st in enumerate(self.strings):
                    if _crossed(h.tip, tip, st["a"], st["b"]):
                        speed = _dist(tip, h.tip) / max(1e-3, time.monotonic() - h.tip_t)
                        play(st["hz"], min(1.0, 0.35 + speed * 0.4), self.kind)
                        self.ring[s] = 1.0
                        self.last_note = _name(st["hz"])
                        changed = True
            h.tip, h.tip_t = tip, time.monotonic()
            # pinch: on a string = grab it; in empty space = pull out a new string
            if event == "start":
                near, d, t = self._near(at)
                if near >= 0 and d < 0.045:
                    self.grab[key] = {"string": near, "t": t}
                else:
                    self.drawing[key] = {"a": at, "b": at}
            g = self.grab.get(key)
            if g and event == "move":
                s = g["string"]
                st = self.strings[s]
                self.bend[s] = max(-0.16, min(0.16, -_side(at, st["a"], st["b"]) / max(1e-3, _dist(st["a"], st["b"]))))
                self.bend_t[s] = g["t"]
                changed = True
            if g and event == "end":
                s = g["string"]
                stretch = abs(self.bend[s]) / 0.16
                hz = self.strings[s]["hz"] * self._fret(g["t"]) * (1 + 0.35 * stretch)
                play(hz, 0.35 + 0.65 * stretch, self.kind)
                self.ring[s], self.bend[s] = 1.0, 0.0
                self.last_note = _name(hz)
                self.grab.pop(key, None)
                changed = True
            new = self.drawing.get(key)
            if new and event == "move":
                new["b"] = at
                changed = True
            if new and event == "end":
                self.drawing.pop(key, None)
                length = _dist(new["a"], new["b"])
                if length > 0.08:  # a real line, not a tap: it's a string now
                    hz = length_note(length)
                    self.strings.append({"a": new["a"], "b": new["b"], "hz": hz})
                    self.ring.append(1.0)
                    self.bend.append(0.0)
                    self.bend_t.append(0.5)
                    play(hz, 0.6, self.kind)
                    self.last_note = _name(hz)
                changed = True
        if not hands:
            MIXER.idle()
        return changed

    def lines(self, t: float) -> list[list[tuple]]:
        """Each string as points: straight, pulled into a V where it's grabbed, or shaking after a pluck."""
        out = []
        for s, st in enumerate(self.strings):
            (ax, ay), (bx, by) = st["a"], st["b"]
            ln = math.hypot(bx - ax, by - ay) or 1e-6
            nx, ny = -(by - ay) / ln, (bx - ax) / ln   # sideways from the string
            if self.bend[s]:
                bt = self.bend_t[s]
                mx, my = ax + (bx - ax) * bt + nx * self.bend[s], ay + (by - ay) * bt + ny * self.bend[s]
                out.append([(ax, ay), (mx, my), (bx, by)])
                continue
            amp = 0.012 * self.ring[s]
            pts = []
            for k in range(25):
                f = k / 24
                wob = amp * math.sin(math.pi * f) * math.sin(t * 60 + s)
                pts.append((ax + (bx - ax) * f + nx * wob, ay + (by - ay) * f + ny * wob))
            out.append(pts)
        return out

    def saved(self) -> dict:
        return {"name": self.name, "kind": self.kind,
                "strings": [{"a": list(s["a"]), "b": list(s["b"]), "hz": round(float(s["hz"]), 2)} for s in self.strings]}


_NAMES = ("A", "A#", "B", "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#")


def _name(hz: float) -> str:
    n = int(round(12 * math.log2(hz / 110.0)))
    return f"{_NAMES[n % 12]}{2 + (n + 9) // 12}"


# ------------------------------------------------------------------ outline rings (the eyes find the edge; this animates it)
def rings(poly: list, center: tuple, age: float) -> list[tuple[list, float]]:
    """The outline coming in: one ring shrinking from outside and one growing from inside, meeting at the edge.
    -> [(points, strength 0-1)]."""
    if not poly:
        return []
    p = min(1.0, age / 1.1)
    ease = 1 - (1 - p) ** 3
    out = []
    for start, strength in ((1.9, 0.5), (1.45, 0.75), (0.35, 0.6)):
        k = start + (1.0 - start) * ease
        out.append(([(center[0] + (x - center[0]) * k, center[1] + (y - center[1]) * k) for x, y in poly], strength))
    if p >= 1.0:
        out.append((poly, 1.0))
    return out
