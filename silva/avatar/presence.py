"""Silva drives the model in VTube Studio. The signed-in person does not pose it."""

from __future__ import annotations

import math
import sys
import threading
import time

_SPEAKING = False
_THREAD: threading.Thread | None = None
_TOKEN: object | None = None
_LAST_ERROR = 0.0

_MOOD_BLENDS = {
    "happy": ("Joy", "happy", 0.28),
    "excited": ("Joy", "happy", 0.4),
    "hopeful": ("Fun", "relaxed", 0.22),
    "sad": ("Sorrow", "sad", 0.34),
    "depressed": ("Sorrow", "sad", 0.42),
    "gloomy": ("Sorrow", "sad", 0.24),
    "mad": ("Angry", "angry", 0.36),
    "mean": ("Angry", "angry", 0.3),
    "sassy": ("Fun", "relaxed", 0.26),
    "tired": ("Sorrow", "sad", 0.12),
}


def mouth_open(speaking: bool, now: float) -> float:
    if not speaking:
        return 0.0
    return 0.12 + 0.5 * abs(math.sin(now * 14.0))


def blink_amount(now: float) -> float:
    phase = now % 4.2
    if phase < 0.12:
        return 1.0
    return 0.0


def begin_speech() -> None:
    global _SPEAKING
    _SPEAKING = True


def end_speech() -> None:
    global _SPEAKING
    _SPEAKING = False


def is_speaking() -> bool:
    return bool(_SPEAKING)


def _mood_name() -> str:
    try:
        from silva.conversation.thinking import current_emotion
        from silva.users.manager import get_active_user

        user = get_active_user()
        return current_emotion(str((user or {}).get("id") or "guest"))
    except Exception:
        return "calm"


def _session_active() -> bool:
    try:
        from silva.avatar.vroid_model import can_occupy, load_avatar
        from silva.users.manager import get_active_user

        avatar = load_avatar()
        if not avatar.get("occupied"):
            return False
        return can_occupy(get_active_user())
    except Exception:
        return False


def frame_parameters(now: float | None = None) -> dict[str, float]:
    """VTube Studio tracking names for this moment."""
    from silva.avatar.vroid_model import feature_enabled, load_avatar

    stamp = time.time() if now is None else float(now)
    avatar = load_avatar()
    values: dict[str, float] = {}
    if feature_enabled("mouth", avatar):
        values["MouthOpen"] = mouth_open(is_speaking(), stamp)
    else:
        values["MouthOpen"] = 0.0
    if feature_enabled("blink", avatar):
        closed = blink_amount(stamp)
        values["EyeOpenLeft"] = 1.0 - closed
        values["EyeOpenRight"] = 1.0 - closed
    if feature_enabled("mood", avatar):
        mood = _MOOD_BLENDS.get(_mood_name())
        if mood:
            _vrm0, _vrm1, level = mood
            if _mood_name() in {"happy", "excited", "hopeful", "sassy"}:
                values["MouthSmile"] = level
            elif _mood_name() in {"mad", "mean"}:
                values["BrowLeftY"] = -level
                values["BrowRightY"] = -level
            else:
                values["EyeOpenLeft"] = min(values.get("EyeOpenLeft", 1.0), 1.0 - level)
                values["EyeOpenRight"] = min(values.get("EyeOpenRight", 1.0), 1.0 - level)
    if feature_enabled("gaze", avatar):
        values["EyeX"] = 0.0
        values["EyeY"] = 0.12
    if feature_enabled("idle", avatar):
        values["FaceAngleZ"] = 4.0 * math.sin(stamp * 0.6)
    return values


def publish_frame(now: float | None = None) -> None:
    """One pose sent to VTube Studio."""
    global _LAST_ERROR
    try:
        from silva.avatar.avatar_controller import motion_active

        if motion_active():
            return
    except Exception:
        pass
    stamp = time.time() if now is None else float(now)
    try:
        from silva.avatar.vtube_studio import inject_parameters

        inject_parameters(frame_parameters(stamp))
    except OSError:
        if stamp - _LAST_ERROR > 30:
            _LAST_ERROR = stamp


def _loop(token: object) -> None:
    while True:
        module = sys.modules.get("silva.avatar.presence")
        if module is None or getattr(module, "_TOKEN", None) is not token:
            return
        try:
            if _session_active():
                publish_frame()
        except Exception:
            pass
        time.sleep(0.12)


def start_presence() -> None:
    global _THREAD, _TOKEN
    token = object()
    _TOKEN = token
    module = sys.modules.get("silva.avatar.presence")
    if module is not None:
        module._TOKEN = token
    thread = threading.Thread(target=_loop, args=(token,), name="silva-vtube", daemon=True)
    _THREAD = thread
    thread.start()


def stop_presence() -> None:
    global _TOKEN
    _TOKEN = object()
    module = sys.modules.get("silva.avatar.presence")
    if module is not None:
        module._TOKEN = _TOKEN


def attach_speech_presence(tts_cls) -> None:
    """Mark speaking around pyttsx3. This does not add another voice."""
    for name in ("speak", "speak_interruptible"):
        current = getattr(tts_cls, name, None)
        if current is None or getattr(current, "_silva_vroid_presence", False):
            continue

        def _wrapped(self, *args, _current=current, **kwargs):
            begin_speech()
            try:
                return _current(self, *args, **kwargs)
            finally:
                end_speech()

        _wrapped._silva_vroid_presence = True
        _wrapped.__wrapped__ = current
        setattr(tts_cls, name, _wrapped)
