""""What are you doing right now?": the things Silva is really busy with (no games).

Answers only when something is actually running (an update, a program she's writing for you, her eyes,
a hologram, screen watching, the news, background work). With nothing going on, the question is left to
normal conversation.
"""

from __future__ import annotations

import re

_DOING = re.compile(r"\bwhat (?:are|were) you (?:doing|working on|busy with|up to)\b(?:.{0,24}\b(?:right now|at the moment|now|currently)\b)?"
                    r"|\bwhat are you currently (?:doing|working on)\b|\bare you (?:busy|working on anything|doing anything)\b")


def active(assistant=None) -> list[str]:
    items: list[str] = []
    if assistant is not None and getattr(assistant, "_update_apply_in_progress", False):
        items.append("The update is still running. I'll tell you when it finishes.")
    if assistant is not None and getattr(assistant, "_parallel_command_active", False):
        items.append("A command is still running while we talk.")
    try:
        from silva.memory import tasks

        if tasks._STATE.get("busy"):
            items.append("I'm working on the program you asked me to make.")
    except Exception:
        pass
    try:
        from silva.vision import eyes, holo

        if eyes.running():
            items.append("My eyes are on and following what's in front of the camera.")
        if holo.active():
            items.append("A hologram is up in my vision screen.")
    except Exception:
        pass
    try:
        from silva.planner.screen_refs import picture_count_sentence, watching

        if watching():
            items.append(picture_count_sentence())
    except Exception:
        pass
    try:
        from silva.commands.news_monitor import news_refresh_in_flight

        if news_refresh_in_flight():
            items.append("I'm putting the news briefing together.")
    except Exception:
        pass
    try:
        from silva.conversation.conversation_speech import background_snapshot

        for row in background_snapshot():
            label = str(row.get("label") or "")
            if label and label != "your command":
                items.append(f"I still have {label} going." + (f" {row.get('detail')}" if row.get("detail") else ""))
    except Exception:
        pass
    return [i for i in items if i]


def handle_activity_speech(assistant, text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not _DOING.search(line) or re.search(r"\bhow are you doing\b", line):
        return False
    items = active(assistant)
    if not items:
        return False  # nothing running: just talk
    assistant.say(" ".join(items[:4]), interruptible=True)
    return True
