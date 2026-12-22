"""The microphone doctor (part of the Ultron protocol): if the mic is there but Silva can't hear you, she works
out why, fixes it, checks it worked, and says what caused it and how she fixed it. What worked is remembered,
so next time she tries that first and fixes it faster.

What she watches (every 5 seconds, a few small numbers, no audio is saved):
  - the mic stream: is sound still coming in at all?
  - your voice level against the "you started talking" line: is it loud enough to be noticed?
  - the speech recognizer (Whisper): does it turn loud speech into words, or keep failing?
  - Windows: is the microphone muted?
  - her own hearing code: did a change break it? (then the Ultron protocol puts back the last working version)

The fixes, tried in order (what worked before goes first), up to 3 times per problem:
  reopen the mic stream          the stream froze (Windows slept, the BEACN or Fifine restarted, unplugged)
  re-learn your voice level      you talk but the level never crosses her "you started talking" line
  restart the speech recognizer  she hears sound but the recognizer fails or returns nothing, again and again
  roll back her hearing code     a change to her hearing code broke it (Ultron protocol)
  Muted in Windows: she tells you (she doesn't change Windows settings herself).
If none of it works, the error banner flashes and she says what's wrong and what you can check.
Stored: ~/.silva/ultron/mic_fixes.json (what worked) and mic_history.json (each time).
Ask: "why couldn't you hear me?", "what was wrong with the mic?".
"""

from __future__ import annotations

import collections
import json
import re
import threading
import time

import numpy as np

_LEVELS: collections.deque = collections.deque(maxlen=2400)   # (time, loudness) of the last ~60 seconds
_RECOG: collections.deque = collections.deque(maxlen=40)       # (time, loudness, got words?, error)
_STATE: dict = {"assistant": None, "thread": None, "cool": {}, "muted_told": 0.0, "fixing": False}

FIXES = {
    "stalled": ["reopen", "code"],
    "below_line": ["relevel", "reopen"],
    "recognizer": ["reload_recognizer", "code", "reopen"],
}
CAUSES = {
    "stalled": "the microphone stream froze and stopped sending sound",
    "below_line": "your voice was coming in, but quieter than my \"you started talking\" line, so I never started listening",
    "recognizer": "I could hear sound, but my speech recognizer kept failing to turn it into words",
}
ACTIONS = {
    "reopen": "reopening the microphone",
    "relevel": "re-learning your voice and room levels",
    "reload_recognizer": "restarting my speech recognizer",
    "code": "putting back the last working version of my hearing code",
}


# ------------------------------------------------------------------ notes from the hearing code (cheap)
def note_block(raw: bytes) -> None:
    """Every 1/16 second from the open mic: just its loudness."""
    try:
        samples = np.frombuffer(raw, dtype=np.int16)
        if samples.size:
            _LEVELS.append((time.time(), float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))))
    except Exception:
        pass


def note_recognition(audio, text: str | None, error: str = "") -> None:
    """After each phrase she tried to understand."""
    level = 0.0
    try:
        samples = np.frombuffer(audio.get_raw_data(convert_rate=16000, convert_width=2), dtype=np.int16).astype(np.float32)
        if samples.size:
            level = float(np.percentile(np.abs(samples), 90))
    except Exception:
        pass
    _RECOG.append((time.time(), level, bool(text), str(error)[:200]))


# ------------------------------------------------------------------ looking
def _paths():
    from silva.config import CONFIG_DIR

    folder = CONFIG_DIR / "ultron"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "mic_fixes.json", folder / "mic_history.json"


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _threshold() -> float:
    try:
        from silva import mic_levels

        return float(mic_levels.threshold())
    except Exception:
        return 300.0


def _noise() -> float:
    try:
        from silva import mic_levels

        return float(mic_levels.levels().get("noise") or 0.0)
    except Exception:
        return 0.0


def diagnose(now: float | None = None) -> str:
    """The problem right now, or "". Pure enough to test."""
    now = now or time.time()
    try:
        from silva import live_mic

        mic = live_mic._CURRENT.get("mic")
    except Exception:
        mic = None
    if mic is not None and (mic.stalled or mic.error):
        return "stalled"
    recent = [r for r in _RECOG if now - r[0] < 180]
    errors = [r for r in recent if r[3]]
    loud_no_words = [r for r in recent if not r[2] and not r[3] and r[1] > 2500]
    if len(errors) >= 3 or (len(recent) >= 6 and all(not r[2] for r in recent[-6:]) and len(loud_no_words) >= 6):
        return "recognizer"
    window = [lvl for t, lvl in _LEVELS if now - t < 60]
    line = _threshold()
    if len(window) > 600 and not [r for r in _RECOG if now - r[0] < 60]:
        noise = max(_noise(), float(np.percentile(window, 20)) if window else 0.0)
        voiced = [lvl for lvl in window if lvl > max(noise * 2.5, 40) and lvl < line]
        if len(voiced) > 40 and line > max(noise * 3.0, 60):  # ~2.5 seconds of voice-like sound under the line, nothing heard
            return "below_line"
    return ""


def _muted() -> bool:
    try:
        from silva.media.devices import capture_is_muted

        return bool(capture_is_muted())
    except Exception:
        return False


# ------------------------------------------------------------------ fixing
def _do(fix: str) -> bool:
    try:
        if fix == "reopen":
            from silva.stt import active_speech_to_text

            stt = active_speech_to_text()
            if stt is None:
                return False
            stt.recover_microphone()
            return True
        if fix == "relevel":
            from silva import mic_levels

            mic_levels.reset()
            from silva.stt import active_speech_to_text

            stt = active_speech_to_text()
            if stt is not None:
                stt._recognizer.energy_threshold = mic_levels.threshold()
            return True
        if fix == "reload_recognizer":
            from silva import stt_offline

            with stt_offline._load_lock:
                stt_offline._model = None
                stt_offline._model_key = None
                stt_offline._load_failed_key = None
            return stt_offline._load_model() is not None
        if fix == "code":
            from silva import ultron

            report = ultron._run("hearing", modules=["silva.stt", "silva.live_mic", "silva.stt_offline", "silva.voice_listener",
                                                     "silva.mic_levels"])
            return bool(report.get("fixed"))
    except Exception:
        return False
    return False


def _verify(symptom: str, wait: float = 8.0) -> bool:
    _RECOG.clear() if symptom == "recognizer" else None
    time.sleep(wait)
    return diagnose() != symptom


def _order(symptom: str) -> list[str]:
    learned, _hist = _paths()
    worked = (_read(learned, {}) or {}).get(symptom, {})
    return sorted(FIXES[symptom], key=lambda f: -int(worked.get(f, 0)))


def _remember(symptom: str, fix: str, ok: bool, tried: list[str]) -> None:
    learned, hist = _paths()
    data = _read(learned, {})
    if ok:
        data.setdefault(symptom, {})[fix] = int(data.get(symptom, {}).get(fix, 0)) + 1
        learned.write_text(json.dumps(data, indent=1), encoding="utf-8")
    rows = _read(hist, [])
    rows = (rows if isinstance(rows, list) else [])[-49:] + [{"t": time.time(), "symptom": symptom, "cause": CAUSES[symptom],
                                                             "fixed_by": fix if ok else "", "tried": tried, "ok": ok}]
    hist.write_text(json.dumps(rows, indent=1), encoding="utf-8")


def _say(text: str) -> None:
    a = _STATE.get("assistant")
    if a is not None and text:
        try:
            a.say(text, interruptible=True)
        except Exception:
            pass


def treat(symptom: str) -> bool:
    """Up to 3 tries at fixing it, fastest-known fix first. True when it's fixed."""
    if _STATE["fixing"] or time.time() < _STATE["cool"].get(symptom, 0.0):
        return False
    _STATE["fixing"] = True
    tried: list[str] = []
    try:
        from silva.logger import log_info

        log_info(f"Mic doctor: {CAUSES[symptom]}. Fixing it.")
        order = _order(symptom)
        for attempt in range(3):
            fix = order[attempt % len(order)]
            tried.append(fix)
            if not _do(fix):
                continue
            if _verify(symptom):
                _remember(symptom, fix, True, tried)
                _STATE["cool"][symptom] = time.time() + (1800 if symptom == "below_line" else 300)
                again = " I've seen this before, so I went straight to the fix." if attempt == 0 and _seen_before(symptom, fix) else ""
                _say(f"I couldn't hear you properly: {CAUSES[symptom]}. I fixed it by {ACTIONS[fix]}, and checked it's working."
                     f"{again} I've saved what worked, so next time it's faster.")
                log_info(f"Mic doctor: fixed by {fix}.")
                return True
        _remember(symptom, "", False, tried)
        _STATE["cool"][symptom] = time.time() + 600
        try:
            from silva.gui import error_banner

            error_banner.alert(_STATE.get("assistant"),
                               f"Something's wrong with my hearing: {CAUSES[symptom]}. I tried "
                               + ", then ".join(dict.fromkeys(ACTIONS[f] for f in tried))
                               + ", but it's not fixed. Check the microphone is plugged in and switched on, and the BEACN is on. "
                               "I'll keep trying every few minutes.", "Can't hear the microphone")
        except Exception:
            pass
        return False
    finally:
        _STATE["fixing"] = False


def _seen_before(symptom: str, fix: str) -> bool:
    learned, _hist = _paths()
    return int((_read(learned, {}) or {}).get(symptom, {}).get(fix, 0)) > 1


def _loop() -> None:
    time.sleep(30)
    last_mute_check = 0.0
    while True:
        try:
            from silva import ultron

            if ultron.enabled():
                symptom = diagnose()
                if symptom:
                    treat(symptom)
                if time.time() - last_mute_check > 30:
                    last_mute_check = time.time()
                    if _muted() and time.time() - _STATE["muted_told"] > 1800:
                        _STATE["muted_told"] = time.time()
                        _say("I can't hear you: your microphone is muted in Windows (or on the mic). Unmute it and I'll hear you again.")
        except Exception:
            pass
        time.sleep(5)


def start(assistant) -> None:
    _STATE["assistant"] = assistant
    t = _STATE.get("thread")
    if t is None or not t.is_alive():
        _STATE["thread"] = threading.Thread(target=_loop, name="silva-mic-doctor", daemon=True)
        _STATE["thread"].start()


_ASK = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:why (?:couldn'?t|could not|can'?t|didn'?t) you hear me|"
                  r"what (?:was|is|went) wrong with (?:the|my|your) (?:mic|microphone|hearing)|what happened to (?:the|my|your) (?:mic|microphone|hearing))(?: earlier| before)?$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not _ASK.match(t):
        return False
    _learned, hist = _paths()
    rows = _read(hist, [])
    if not rows:
        assistant.say("My hearing hasn't had a problem since I started keeping track.")
        return True
    r = rows[-1]
    when = time.strftime("%A at %I:%M %p", time.localtime(r["t"])).replace(" 0", " ")
    assistant.say(f"Last time was {when}: {r['cause']}. " + (f"I fixed it by {ACTIONS.get(r['fixed_by'], r['fixed_by'])}." if r["ok"] else
                  "I couldn't fix it myself that time.") + f" That's happened {len(rows)} time{'s' if len(rows) != 1 else ''} in all.")
    return True
