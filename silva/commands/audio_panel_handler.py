"""Voice and typed commands for Silva's audio settings (window: silva/gui/audio_panel.py).

  "open the audio panel" / "open audio settings" / "show my mic levels" / "open microphone settings"
  "set mic gain to 150" / "mic gain 120 percent" / "turn my mic gain up" / "turn the mic gain down"
  "set your voice volume to 50" / "set silva's volume to 30" / "speak louder" / "speak quieter"
  "use the voice chat mic as my mic" / "listen with the fifine"
  "speak through my headphones" / "use aux 1 for your voice"
  "save audio settings"  (changes already save themselves; this just confirms)
  "automatic audio devices"  (Silva picks the mic and speakers herself again)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from silva import audio_settings
from silva.logger import log_info

_PROC: dict = {"p": None}


def open_panel() -> None:
    proc = _PROC.get("p")
    if proc is not None and proc.poll() is None:
        return
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    try:
        _PROC["p"] = subprocess.Popen([exe, "-m", "silva.gui.audio_panel"], cwd=str(Path(__file__).resolve().parents[2]),
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        log_info(f"Audio panel did not open: {exc}")


def _names() -> tuple[list[str], list[str]]:
    try:
        from silva.gui.audio_panel import _device_names

        return _device_names()
    except Exception:
        return [], []


def _match(spoken: str, names: list[str]) -> str:
    words = set(re.findall(r"[a-z0-9]+", spoken.lower())) - {"the", "my", "a", "your", "mic", "microphone", "input", "output", "for", "as"}
    if not words:
        return ""
    best, score = "", 0.0
    for name in names:
        have = set(re.findall(r"[a-z0-9]+", name.lower()))
        overlap = len(words & have) / len(words)
        if overlap > score:
            best, score = name, overlap
    return best if score >= 0.5 else ""


def handle_audio_panel_speech(assistant, text: str) -> bool:
    low = " ".join(str(text or "").lower().split()).rstrip(".!?")
    if not low:
        return False
    say = lambda words: assistant.say(words, interruptible=True)  # noqa: E731

    if re.match(r"^(?:open|show|bring up|pull up)\s+(?:me\s+)?(?:the\s+|my\s+|your\s+)?(?:audio\s+(?:panel|settings|levels)|"
                r"(?:mic|microphone)\s+(?:settings|levels|meter|panel)|sound\s+settings for silva|voice\s+and\s+mic\s+settings)$", low):
        open_panel()
        say("Here are my audio settings. Talk normally, and your voice should reach the green box.")
        return True

    m = re.match(r"^(?:set|put|change|make)\s+(?:the\s+|my\s+)?(?:mic|microphone)\s+(?:gain|boost|level|sensitivity)\s+(?:to|at)\s+(\d{1,3})\s*(?:percent|%)?$", low) \
        or re.match(r"^(?:mic|microphone)\s+(?:gain|boost)\s+(\d{1,3})\s*(?:percent|%)?$", low)
    if m:
        gain = max(0, min(200, int(m.group(1))))
        audio_settings.save(audio_input_gain=gain)
        say(f"Mic gain is {gain} percent. Saved.")
        return True
    m = re.match(r"^(?:turn|bump|push)\s+(?:the\s+|my\s+)?(?:mic|microphone)\s+(?:gain\s+|boost\s+|sensitivity\s+)?(up|down)$", low)
    if m:
        now = int(round(audio_settings.input_gain() * 100))
        gain = max(0, min(200, now + (20 if m.group(1) == "up" else -20)))
        audio_settings.save(audio_input_gain=gain)
        say(f"Mic gain is {gain} percent now. Saved.")
        return True

    m = re.match(r"^(?:set|put|change|make)\s+(?:your|silva'?s|the)\s+(?:voice\s+)?volume\s+(?:to|at)\s+(\d{1,3})\s*(?:percent|%)?$", low) \
        or re.match(r"^(?:set|put|change|make)\s+(?:the\s+|your\s+)?voice\s+volume\s+(?:to|at)\s+(\d{1,3})\s*(?:percent|%)?$", low)
    if m:
        volume = max(0, min(100, int(m.group(1))))
        audio_settings.save(audio_output_volume=volume)
        say(f"My voice is at {volume} percent now. Saved.")
        return True
    m = re.match(r"^(?:speak|talk)\s+(louder|quieter|softer|up)$", low)
    if m:
        now = int(round(audio_settings.output_volume() * 100))
        volume = max(5, min(100, now + (10 if m.group(1) in {"louder", "up"} else -10)))
        audio_settings.save(audio_output_volume=volume)
        say(f"Okay, {volume} percent. Saved.")
        return True

    m = re.match(r"^(?:use|switch to|listen (?:with|on|through))\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:as|for)\s+(?:my|your|the)\s+(?:mic|microphone|input))?$", low)
    if m and (re.search(r"\b(?:mic|microphone|input|listen)\b", low)):
        inputs, _outputs = _names()
        name = _match(m.group(1), inputs)
        if not name:
            say("I don't see a microphone by that name. Say open the audio panel to see the list.")
            return True
        audio_settings.save(audio_input_device=name)
        say(f"I'll listen with {name}. Saved.")
        return True
    m = re.match(r"^(?:speak|talk|play your voice)\s+(?:through|on|from|out of)\s+(?:the\s+|my\s+)?(.+)$", low) or \
        re.match(r"^use\s+(?:the\s+|my\s+)?(.+?)\s+for\s+your\s+(?:voice|output|speech)$", low)
    if m:
        _inputs, outputs = _names()
        name = _match(m.group(1), outputs)
        if not name:
            say("I don't see speakers or headphones by that name. Say open the audio panel to see the list.")
            return True
        audio_settings.save(audio_output_device=name)
        say(f"I'll speak through {name}. Saved.")
        return True

    if re.match(r"^save\s+(?:the\s+|my\s+)?(?:audio|mic|microphone|sound)\s+settings$", low):
        say("Saved. Your mic, speakers, gain and voice volume are remembered at every startup.")
        return True
    if re.match(r"^(?:automatic|auto)\s+audio\s+devices$|^(?:pick|choose)\s+(?:the\s+)?audio\s+devices\s+(?:yourself|automatically)$", low):
        audio_settings.save(audio_input_device="", audio_output_device="")
        say("I'll pick the mic and speakers myself again.")
        return True
    return False
