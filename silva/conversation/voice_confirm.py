"""Ask before acting on a voice line the recognizer wasn't sure about.

When Google (or the offline recognizer) reports low confidence for something you SAID, and
that line would open, close, delete, send or start something, Silva repeats what she heard
and waits for yes / no instead of doing it. Typed lines are never questioned.
Normal chat and questions are never questioned either: only lines that would do something.

Settings (config.json):
  "voice_confirm_enabled": true
  "voice_confirm_below": 0.6     ask when the recognizer's confidence is under this
"""

from __future__ import annotations

import re
import time

from silva.config import load_config

_ACTION = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+|hey silva\s+|silva\s+)?"
    r"(?:open|launch|start|run|close|quit|exit|shut ?down|restart|reboot|log ?off|delete|remove|uninstall|"
    r"kill|end|send|email|e-mail|text|message|call|dial|buy|order|pay|install|revert|roll ?back|"
    r"place|put the code|apply|wipe|clear|erase|reset|format|turn off)\b",
    re.I,
)
_YES = re.compile(r"^(?:yes|yeah|yep|yup|ya|sure|correct|right|do it|go ahead|that's right|thats right|affirmative|ok(?:ay)?(?: do it)?)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|cancel|never ?mind|don't|do not|stop|wrong|that's wrong|not that)\b", re.I)

_PENDING: dict = {}
_VOICE: dict = {"text": "", "confidence": 1.0, "at": 0.0}


def note_voice_line(text: str, confidence: float) -> None:
    """Called when a line comes from the microphone (not typed)."""
    _VOICE.update(text=str(text or ""), confidence=float(confidence), at=time.time())


def note_typed_line() -> None:
    """A typed line: never question it."""
    _VOICE.update(text="", at=0.0)


def _from_voice(text: str) -> bool:
    # the line may have been reworded a little on its way here, so this checks "the current
    # turn came from the microphone" rather than an exact text match
    return bool(_VOICE["text"]) and time.time() - _VOICE["at"] < 30


def needs_confirm(text: str) -> bool:
    config = load_config()
    if not bool(config.get("voice_confirm_enabled", True)) or not _from_voice(text):
        return False
    confidence = float(_VOICE["confidence"])
    # 0 means "no score given" (not "unsure"): don't nag about those
    try:
        from silva.stt_offline import engine_mode

        default = 0.45 if engine_mode() == "offline" else 0.6  # Whisper's scores run a bit lower
    except Exception:
        default = 0.6
    if confidence <= 0.0 or confidence >= float(config.get("voice_confirm_below", default)):
        return False
    return bool(_ACTION.match(" ".join(str(text).split())))


def handle(assistant, text: str) -> bool:
    """True when this line was handled here (asked, confirmed or cancelled)."""
    pending = _PENDING.get("line")
    if pending and time.time() - _PENDING.get("at", 0) < 30:
        said = " ".join(str(text or "").lower().split())
        if _YES.match(said):
            _PENDING.clear()
            _VOICE["text"] = ""  # the confirmed line runs without being asked again
            try:
                from silva.logger import log_info

                log_info(f"Voice confirm: yes, running '{pending}'")
            except Exception:
                pass
            assistant._handle_input(pending)
            return True
        if _NO.match(said):
            _PENDING.clear()
            assistant.say("Okay, I won't. Say it again, or type it, and I'll do it.", interruptible=True)
            return True
        _PENDING.clear()  # something else: carry on with that instead
    if not needs_confirm(text):
        return False
    _PENDING.update(line=str(text), at=time.time())
    _VOICE["text"] = ""
    try:
        from silva.logger import log_info

        log_info(f"Voice confirm: unsure ({_VOICE['confidence']:.2f}), asking before '{text}'")
    except Exception:
        pass
    assistant.say(f"I think you said: {text}. Should I do that?", interruptible=True)
    return True


def reset_for_tests() -> None:
    _PENDING.clear()
    _VOICE.update(text="", confidence=1.0, at=0.0)
