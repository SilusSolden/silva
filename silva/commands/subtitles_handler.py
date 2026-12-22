"""Voice and typed commands for live subtitles (silva/subtitles/live.py).

  "turn on subtitles" / "live subtitles" / "translate what they're saying"
  "translate this movie live" / "translate the video I'm watching"
  "subtitles in Spanish" / "translate the subtitles to French"   (default: English)
  "subtitle English too" / "only foreign languages"
  "turn off subtitles" / "subtitles off"
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from silva.logger import log_info

_SUBS = r"(?:live\s+)?(?:subtitles?|captions?|closed captions?|translation subtitles|live translation)"
_ON = re.compile(
    r"^(?:(?:can you|could you|please)\s+)?(?:turn on|start|show|enable|put on|give me|bring up|open)\s+(?:the\s+|some\s+)?" + _SUBS
    + r"(?:\s+(?:for|on)\s+(?:this|the|my)\s+(?:video|movie|show|film|stream|call))?(?:\s+(?:in|to|into)\s+([a-z][a-z .'-]{1,30}))?$"
    r"|^" + _SUBS + r"\s+on(?:\s+(?:in|to|into)\s+([a-z][a-z .'-]{1,30}))?$"
    r"|^(?:(?:can you|could you|please)\s+)?translate\s+what\s+(?:they're|they are|he's|he is|she's|she is|people are|it's|they)\s+(?:saying|say)(?:\s+(?:in|to|into)\s+([a-z][a-z .'-]{1,30}))?$"
    r"|^(?:(?:can you|could you|please)\s+)?translate\s+(?:this|the|my)\s+(?:video|movie|show|film|stream|call)\s+(?:live|as it plays|while i watch)(?:\s+(?:in|to|into)\s+([a-z][a-z .'-]{1,30}))?$"
    r"|^(?:(?:can you|could you|please)\s+)?translate\s+(?:the|this)\s+(?:video|movie|show|film)\s+(?:i'm|i am)\s+watching(?:\s+(?:in|to|into)\s+([a-z][a-z .'-]{1,30}))?$",
    re.I,
)
_OFF = re.compile(
    r"^(?:(?:can you|could you|please)\s+)?(?:turn off|stop|hide|disable|close|end|kill)\s+(?:the\s+)?" + _SUBS + r"$"
    r"|^" + _SUBS + r"\s+off$|^no more\s+" + _SUBS + r"$",
    re.I,
)
_LANG = re.compile(
    r"^(?:(?:set|change|switch|make|put)\s+(?:the\s+)?" + _SUBS + r"\s+(?:to|into|in)\s+([a-z][a-z .'-]{1,30})"
    r"|translate\s+(?:the\s+)?" + _SUBS + r"\s+(?:to|into)\s+([a-z][a-z .'-]{1,30})"
    r"|" + _SUBS + r"\s+in\s+([a-z][a-z .'-]{1,30}))$",
    re.I,
)
_ENGLISH_TOO = re.compile(r"^(?:subtitle|caption|translate)\s+(?:english|everything)(?:\s+too|\s+as well)?$|^(?:show|include)\s+english\s+(?:subtitles|captions)(?:\s+too)?$", re.I)
_FOREIGN_ONLY = re.compile(r"^(?:only|just)\s+(?:subtitle\s+)?(?:foreign|other)\s+languages?$|^(?:no|stop)\s+english\s+(?:subtitles|captions)$", re.I)


def _folder() -> Path:
    from silva.config import CONFIG_DIR

    return CONFIG_DIR / "subtitles"


def running() -> bool:
    state_file = _folder() / "state.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(state.get("running")) and time.time() - float(state.get("at") or 0) < 6 * 3600 and _alive(int(state.get("pid") or 0))


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        from silva.subtitles.live import _alive as alive

        return alive(pid)
    except Exception:
        return False


def _set(key: str, value) -> None:
    from silva.config import load_config, save_config

    config = load_config()
    config[key] = value
    save_config(config)


def _language(name: str) -> tuple[str, str] | None:
    """(Pretty name, code) for a language you named."""
    try:
        from silva.commands.translate import known_language

        found = known_language(name)
        if found:
            return found[0].title(), found[1]
    except Exception:
        pass
    return None


def _pretty(code: str) -> str:
    try:
        from silva.commands.translate import _LANGUAGES

        for name, (short, _locale) in _LANGUAGES.items():
            if short == code:
                return name.title()
    except Exception:
        pass
    return "English" if code == "en" else code


def start() -> bool:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stop").unlink(missing_ok=True)
    if running():
        return True
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    env = os.environ.copy()
    env["SILVA_PARENT_PID"] = str(os.getpid())  # closes by itself when Silva closes
    try:
        subprocess.Popen([exe, "-m", "silva.subtitles.live"], cwd=str(Path(__file__).resolve().parents[2]), env=env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except OSError as exc:
        log_info(f"Subtitles did not start: {exc}")
        return False


def stop() -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stop").write_text(str(time.time()), encoding="utf-8")


def _whisper_ready() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:
        return False


def handle_subtitles_speech(assistant, text: str) -> bool:
    line = " ".join(str(text or "").strip().lower().split()).rstrip(".!?")
    if not line or not re.search(r"\b(?:subtitles?|captions?|translat\w*)\b|\b(?:foreign|other)\s+languages?$", line):
        return False
    say = lambda words: assistant.say(words, interruptible=True)  # noqa: E731

    if _OFF.match(line):
        stop()
        say("Subtitles off.")
        return True

    m = _LANG.match(line)
    if m:
        named = next((g for g in m.groups() if g), "")
        found = _language(named)
        if not found:
            say(f"I don't know {named} as a language yet. Subtitles stay as they are.")
            return True
        _set("subtitles_target", found[1])
        say(f"Subtitles will be in {found[0]}." + ("" if running() else " Say turn on subtitles to start them."))
        return True

    if _ENGLISH_TOO.match(line):
        _set("subtitles_show_english", True)
        say("I'll subtitle English speech too.")
        return True
    if _FOREIGN_ONLY.match(line):
        _set("subtitles_show_english", False)
        say("Only other languages get subtitles now.")
        return True

    m = _ON.match(line)
    if not m:
        return False
    named = next((g for g in m.groups() if g), "")
    if named:
        found = _language(named)
        if found:
            _set("subtitles_target", found[1])
    if not _whisper_ready():
        say("Live subtitles need faster-whisper installed. It's the same offline hearing I use.")
        return True
    was_running = running()
    if not start():
        say("I couldn't start the subtitles. Check the log for why.")
        return True
    from silva.config import load_config

    target = str(load_config().get("subtitles_target", "en") or "en")
    if was_running:
        say("Subtitles are already on.")
    else:
        say(f"Subtitles on, in {_pretty(target)}. I'll show what's said in other languages at the bottom "
            "of whatever is playing. The first time takes a minute to get the language model ready.")
    return True
