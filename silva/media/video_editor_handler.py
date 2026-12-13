"""Open the video editor from speech."""

from __future__ import annotations

from silva.config import load_config
from silva.logger import log_error, log_info


def _speak(assistant, text: str) -> None:
    speaker = getattr(assistant, "_speak_now", None)
    if callable(speaker):
        speaker(text)
        return
    assistant.say(text, interruptible=False)


def _editor_module():
    """Open the editor from the file on disk so a live update is the one that runs."""
    live = None
    try:
        from silva.gui import video_editor_popup as live
    except Exception as exc:
        log_error("Video editor window unavailable", exc=exc)
        return None
    fresh = None
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.video_editor_popup")
    except Exception:
        fresh = None
    for module in (fresh, live):
        if module is not None and getattr(module, "_popup", None) is not None:
            return module
    if fresh is not None and hasattr(fresh, "show_video_editor_popup"):
        return fresh
    return live


def handle_video_editor_speech(assistant, text: str) -> bool:
    from silva.media.video_editor_phrases import match_video_editor_speech

    if match_video_editor_speech(text) != "open":
        return False
    log_info(f"Video editor voice command: {text[:120]}")
    if not bool(load_config().get("video_editor_enabled", True)):
        _speak(assistant, "The video editor is turned off.")
        return True
    module = _editor_module()
    if module is None:
        _speak(assistant, "I couldn't open the video editor.")
        return True
    opened = module.show_video_editor_popup()
    _speak(assistant, "The video editor is open." if opened else "I couldn't open the video editor.")
    return True
