"""Open the screen-light window by voice or by typing."""

from __future__ import annotations

import re

_OPEN_RE = re.compile(
    r"\b(?:monster lights|smart lights|led strips|light strips|screen ambiance|ambiance lights|match the lights|screen lights|open the lights)\b",
    re.I,
)


def is_light_phrase(text: str) -> bool:
    return bool(_OPEN_RE.search(" ".join(str(text or "").lower().split())))


def handle_light_speech(assistant, text: str) -> bool:
    if not is_light_phrase(text):
        return False
    from silva.gui.light_popup import show_light_popup
    from silva.lights.match import ensure_started, snapshot

    ensure_started()
    show_light_popup()
    found = snapshot().get("strips") or []
    if found:
        assistant.say(
            f"The light window is open. I found {len(found)} strip{'s' if len(found) != 1 else ''}. Show the layout to control each one.",
            interruptible=True,
        )
    else:
        assistant.say(
            "The light window is open. I don't see the strips yet. Turn on Chroma sync, then press Refresh to sync.",
            interruptible=True,
        )
    return True
