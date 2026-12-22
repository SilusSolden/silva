"""Low power mode (off by default; say "turn on low power mode"): Silva uses as little of the PC as she can.
With it off she learns in the background, and that work's heavy part (the local AI model) goes to a small
share of the graphics card when that's safe (see gpu_policy.py), so the processor stays free.

What it changes:
  - Silva runs at "below normal" priority, so Windows always gives your games and programs the processor first.
  - Her voice (Kokoro) uses 3 processor threads instead of 6: replies take a moment longer to start, but she
    can't push the processor up while she talks.
  - Background learning stops: no practising, no studying on her own, no looking up better wording, no
    reading her own code with the coding model, and no identifying saved pictures with the picture model
    (that one ran the picture model on the processor every 5 minutes).
    Skills she already has still work when you ask.
  - The Ultron protocol checks her files every 5 minutes instead of every minute, at the lowest priority.
  - The processor guard keeps the whole PC under 60%: if it stays over for 6 seconds, she ends her heaviest task
    (silva/cpu_guard.py). With low power mode off there's no 60% limit.
Voice: "turn on low power mode", "turn off low power mode", "are you in low power mode".
Setting: "low_power" in config.json (default false).
"""

from __future__ import annotations

import os
import re
import sys

BELOW_NORMAL = 0x00004000
NORMAL = 0x00000020
IDLE_PRIORITY = 0x00000040  # for small check programs she starts


def on() -> bool:
    try:
        from silva.config import load_config

        return bool(load_config().get("low_power", False))
    except Exception:
        return False


def voice_threads(default: int) -> int:
    """Her voice: 3 threads in low power mode, at most 4 otherwise (never the whole processor)."""
    return min(default, 3) if on() else min(default, 4)


def apply() -> None:
    """Set her own priority to match the mode."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), BELOW_NORMAL if on() else NORMAL)
    except Exception:
        pass


_SET = re.compile(r"^(?:(?:ok|okay|silva|please|now)[, ]+)*(?:turn|switch|put) (?P<a>on|off)? ?(?:the |your |you in |yourself in(?:to)? )?(?:low power|power sav(?:ing|er)|battery sav(?:ing|er)|eco)(?: mode)? ?(?P<b>on|off)?$|"
                  r"^(?:(?:ok|okay|silva)[, ]+)*(?:go|stay) (?:into |in )?(?:low power|power saving|eco)(?: mode)?$")
_ASK = re.compile(r"^(?:are you|is) (?:in )?(?:low power|power saving|eco)(?: mode)?(?: on)?$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    m = _SET.match(t)
    if m:
        want = (m.group("a") or m.group("b") or "on") == "on"
        from silva.config import load_config, save_config

        cfg = load_config()
        cfg["low_power"] = want
        save_config(cfg)
        apply()
        assistant.say("Low power mode on. I'll stay light: no background learning, a lighter voice, your programs come first, "
                      "and I'll keep the processor under 60%, ending my own heaviest task if it goes over."
                      if want else "Low power mode off. No 60% limit now, and I'm back to normal power.")
        return True
    if _ASK.match(t):
        assistant.say("Yes, low power mode is on. Say turn off low power mode if you want me learning in the background again."
                      if on() else "No, low power mode is off. Say turn on low power mode to keep me as light as possible.")
        return True
    return False


def child_flags() -> int:
    """Creation flags for small hidden check programs: no window, lowest priority."""
    return (0x08000000 | IDLE_PRIORITY) if os.name == "nt" else 0
