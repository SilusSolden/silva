"""Open the screen-light window by voice or by typing."""

from __future__ import annotations

import re

_OPEN_RE = re.compile(
    r"\b(?:monster lights|smart lights|led strips|light strips|screen ambiance|ambiance lights|match the lights|screen lights|open the lights)\b",
    re.I,
)


def is_light_phrase(text: str) -> bool:
    return bool(_OPEN_RE.search(" ".join(str(text or "").lower().split())))


_REFRESH_RE = re.compile(
    r"\b(?:refresh|reconnect|re-?sync|resync|find|look for|search for|scan for|fix|reset|restart)\s+(?:the |my |both )?"
    r"(?:monster )?(?:lights?|light strips?|led strips?|strips|leds)\b",
    re.I,
)


def is_light_refresh(text: str) -> bool:
    return bool(_REFRESH_RE.search(" ".join(str(text or "").lower().split())))


def handle_light_speech(assistant, text: str) -> bool:
    if is_light_refresh(text):
        # Same as the Refresh button: look for both strips again and restart the screen sync.
        import threading

        from silva.lights.match import ensure_started, refresh_lights, snapshot

        ensure_started()
        assistant.say("Looking for your light strips again. Keep Monster Smart Lighting open.", interruptible=True)

        def work() -> None:
            try:
                refresh_lights()
            except Exception as exc:
                assistant.say(f"The strips didn't reconnect: {exc}", interruptible=True)
                return
            found = snapshot().get("strips") or []
            if len(found) >= 2:
                assistant.say(f"Both strips are back: {', '.join(str(s.get('name')) for s in found[:2])}.", interruptible=True)
            elif found:
                assistant.say("I found one strip. Make sure the other one has power from the hub and is on Wi-Fi, then say refresh the lights again.", interruptible=True)
            else:
                assistant.say("I couldn't find the strips. Open Monster Smart Lighting, check both are on in the app, then say refresh the lights again.", interruptible=True)

        threading.Thread(target=work, name="silva-light-refresh", daemon=True).start()
        return True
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
