"""Open the blur tool and pass a spoken spot, move, or render."""

from __future__ import annotations

from silva.config import load_config
from silva.logger import log_error, log_info


def _speak(assistant, text: str) -> None:
    speaker = getattr(assistant, "_speak_now", None)
    if callable(speaker):
        speaker(text)
        return
    assistant.say(text, interruptible=False)


def _blur_module():
    live = None
    try:
        from silva.gui import blur_popup as live
    except Exception as exc:
        log_error("Blur tool window unavailable", exc=exc)
        return None
    fresh = None
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.blur_popup")
    except Exception:
        fresh = None
    for module in (fresh, live):
        if module is not None and getattr(module, "_popup", None) is not None:
            return module
    if fresh is not None and hasattr(fresh, "show_blur_popup"):
        return fresh
    return live


def handle_blur_speech(assistant, text: str) -> bool:
    from silva.media.blur_phrases import match_blur_speech

    speech = match_blur_speech(text)
    if speech is None:
        return False
    log_info(f"Blur tool voice command: {text[:120]}")
    if not bool(load_config().get("blur_tool_enabled", True)):
        _speak(assistant, "The blur tool is turned off.")
        return True
    module = _blur_module()
    if module is None:
        _speak(assistant, "I couldn't open the blur tool.")
        return True
    opened = module.show_blur_popup(command=text)
    if not opened:
        _speak(assistant, "I couldn't open the blur tool.")
        return True
    if speech.action == "open":
        _speak(assistant, "The blur tool is open. Tell me who to blur and which part.")
    elif speech.action == "sensitivity_up":
        _speak(assistant, "Turning the blur sensitivity up.")
    elif speech.action == "sensitivity_down":
        _speak(assistant, "Turning the blur sensitivity down.")
    elif speech.action == "clear":
        _speak(assistant, "Cleared the blur spots.")
    elif speech.action == "save":
        _speak(assistant, "Pick where to save the blurred file.")
    elif speech.action == "download":
        _speak(assistant, "I'll put the blurred file in Downloads.")
    elif speech.action == "add":
        _speak(assistant, "I'll add that blur spot.")
    else:
        _speak(assistant, "I'll do that in the blur tool.")
    return True
