"""Drive the model in VTube Studio.

Speech stays on the current voice engine. This module only sends motion.
"""

from __future__ import annotations

import math
import sys
import threading
import time

VTUBE_HOST = "127.0.0.1"
VTUBE_PORT = 8001
ELGATO_CABLE = "Elgato Virtual Audio Cable"

BLENDSHAPES = ("Joy", "Angry", "Sorrow", "Fun", "Surprised", "Neutral")

_EMOTION_BLEND = {
    "joy": "Joy",
    "happy": "Joy",
    "excited": "Joy",
    "angry": "Angry",
    "mad": "Angry",
    "mean": "Angry",
    "sorrow": "Sorrow",
    "sad": "Sorrow",
    "depressed": "Sorrow",
    "gloomy": "Sorrow",
    "fun": "Fun",
    "sassy": "Fun",
    "hopeful": "Fun",
    "surprised": "Surprised",
    "shy": "Surprised",
    "skittish": "Surprised",
    "neutral": "Neutral",
    "calm": "Neutral",
    "gentle": "Neutral",
    "tired": "Neutral",
}

_expression_token = 0
_expression_lock = threading.Lock()
_speaking = threading.Event()
_nod_started = False
_nod_lock = threading.Lock()
_motion_until = 0.0
_last_reply_at = 0.0


def pitch_quaternion(radians: float) -> tuple[float, float, float, float]:
    """Small nod around X. Identity is (0, 0, 0, 1)."""
    half = float(radians) * 0.5
    return (math.sin(half), 0.0, 0.0, math.cos(half))


def expression_parameters(name: str, level: float) -> dict[str, float]:
    amount = max(0.0, min(1.0, float(level)))
    if name == "Joy":
        return {"MouthSmile": amount}
    if name == "Angry":
        return {"BrowLeftY": -amount, "BrowRightY": -amount}
    if name == "Sorrow":
        return {"EyeOpenLeft": 1.0 - (0.45 * amount), "EyeOpenRight": 1.0 - (0.45 * amount)}
    if name == "Fun":
        return {"MouthSmile": 0.55 * amount}
    if name == "Surprised":
        return {"MouthOpen": 0.7 * amount, "EyeOpenLeft": 1.0, "EyeOpenRight": 1.0}
    return {"MouthSmile": 0.0, "MouthOpen": 0.0, "BrowLeftY": 0.0, "BrowRightY": 0.0}


def _send_parameters(values: dict[str, float]) -> None:
    from silva.avatar.vtube_studio import inject_parameters

    inject_parameters(values)


def blend_for_emotion(emotion: str) -> str:
    key = str(emotion or "").strip().lower()
    if key in _EMOTION_BLEND:
        return _EMOTION_BLEND[key]
    titled = key[:1].upper() + key[1:]
    if titled in BLENDSHAPES:
        return titled
    return "Neutral"


def emotion_for_reply(text: str, mood: str = "") -> str:
    """Pick a VRM blend from the reply, then from the mood she is already in."""
    lowered = str(text or "").lower()
    if any(word in lowered for word in ("sorry", "sad", "miss you", "unfortunately")):
        return "Sorrow"
    if any(word in lowered for word in ("angry", "mad", "stop it", "furious")):
        return "Angry"
    if any(word in lowered for word in ("wow", "whoa", "no way", "really?")):
        return "Surprised"
    if any(word in lowered for word in ("haha", "glad", "great", "love")):
        return "Joy"
    return blend_for_emotion(mood or "neutral")


def set_expression(emotion: str, weight: float = 1.0, duration: float = 2.5) -> str:
    """Show one expression, then ease back to Neutral without blocking the reply."""
    global _expression_token, _motion_until
    name = blend_for_emotion(emotion)
    level = max(0.0, min(1.0, float(weight)))
    hold = max(0.0, float(duration))
    with _expression_lock:
        _expression_token += 1
        token = _expression_token
    _motion_until = time.time() + hold + 0.6
    try:
        _send_parameters(expression_parameters(name, level))
    except Exception:
        return name

    def _reset() -> None:
        time.sleep(hold)
        steps = 8
        for step in range(1, steps + 1):
            with _expression_lock:
                if token != _expression_token:
                    return
            portion = step / steps
            try:
                _send_parameters(expression_parameters(name, level * (1.0 - portion)))
            except Exception:
                return
            time.sleep(0.05)

    if hold > 0:
        threading.Thread(target=_reset, name="silva-vtube-expression", daemon=True).start()
    return name


def send_nod(angle: float) -> None:
    """Gentle pitch. VTube Studio reads FaceAngleX in degrees."""
    _send_parameters({"FaceAngleX": math.degrees(float(angle))})


def _nod_loop() -> None:
    while True:
        if not _speaking.is_set():
            time.sleep(0.08)
            continue
        angle = 0.07 * math.sin(time.time() * 2.3)
        try:
            send_nod(angle)
        except Exception:
            pass
        time.sleep(0.05)


def _ensure_nod_thread() -> None:
    global _nod_started
    with _nod_lock:
        if _nod_started:
            return
        _nod_started = True
    threading.Thread(target=_nod_loop, name="silva-vtube-nod", daemon=True).start()


def note_speaking(active: bool) -> None:
    if active:
        _speaking.set()
        _ensure_nod_thread()
    else:
        _speaking.clear()


def motion_active() -> bool:
    return _speaking.is_set() or time.time() < _motion_until


def _staff_may_drive() -> bool:
    try:
        from silva.avatar.vroid_model import can_occupy
        from silva.users.manager import get_active_user

        return bool(can_occupy(get_active_user()))
    except Exception:
        return False


def _current_mood() -> str:
    try:
        from silva.conversation.thinking import current_emotion
        from silva.users.manager import get_active_user

        user = get_active_user()
        return current_emotion(str((user or {}).get("id") or "guest"))
    except Exception:
        return "calm"


def on_reply_start(text: str) -> None:
    """Animate while this reply is spoken. Ignored for people still in the test limit."""
    global _last_reply_at
    if not _staff_may_drive():
        return
    now = time.time()
    note_speaking(True)
    if now - _last_reply_at < 0.35:
        return
    _last_reply_at = now
    set_expression(emotion_for_reply(text, _current_mood()), weight=0.85, duration=2.5)


def on_reply_end() -> None:
    note_speaking(False)
    try:
        send_nod(0.0)
    except Exception:
        pass


def list_sapi_outputs() -> list[str]:
    """Windows playback endpoints SAPI can target. Empty off Windows."""
    if sys.platform != "win32":
        return []
    try:
        import comtypes.client
    except Exception:
        return []
    try:
        category = comtypes.client.CreateObject("SAPI.SpObjectTokenCategory")
        category.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\AudioOutput", False)
        tokens = category.EnumerateTokens()
        names: list[str] = []
        for index in range(int(tokens.Count)):
            token = tokens.Item(index)
            try:
                names.append(str(token.GetDescription() or ""))
            except Exception:
                continue
        return [name for name in names if name]
    except Exception:
        return []


def list_wasapi_outputs() -> list[str]:
    """Optional WASAPI names. Listing only — speech is not played from here."""
    try:
        import sounddevice as sd
    except Exception:
        return []
    names: list[str] = []
    try:
        for device in sd.query_devices():
            if int(device.get("max_output_channels") or 0) > 0:
                host = sd.query_hostapis(int(device.get("hostapi") or 0)).get("name", "")
                if "wasapi" in str(host).lower():
                    names.append(str(device.get("name") or ""))
    except Exception:
        return []
    return [name for name in names if name]


def _output_token(device_name: str):
    import comtypes.client

    wanted = device_name.casefold()
    category = comtypes.client.CreateObject("SAPI.SpObjectTokenCategory")
    category.SetId(r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\AudioOutput", False)
    tokens = category.EnumerateTokens()
    fallback = None
    for index in range(int(tokens.Count)):
        token = tokens.Item(index)
        try:
            description = str(token.GetDescription() or "")
        except Exception:
            continue
        folded = description.casefold()
        if folded == wanted:
            return token
        if "elgato" in folded and "cable" in folded and fallback is None:
            fallback = token
        elif wanted in folded and fallback is None:
            fallback = token
    return fallback


def route_tts_engine(engine, device_name: str = ELGATO_CABLE) -> bool:
    """Send this pyttsx3 engine to one Windows device. The voice engine stays pyttsx3."""
    if sys.platform != "win32" or engine is None:
        return False
    driver = getattr(getattr(engine, "proxy", None), "_driver", None)
    voice = getattr(driver, "_tts", None)
    if voice is None:
        return False
    try:
        token = _output_token(device_name)
        if token is None:
            return False
        voice.AudioOutput = token
        return True
    except Exception:
        return False
