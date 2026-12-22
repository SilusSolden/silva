"""Open the voice library and switch Edge, pyttsx3, or Coqui for the active user."""

from __future__ import annotations

from silva.config import load_config
from silva.logger import log_error, log_info


def _speak(assistant, text: str) -> None:
    speaker = getattr(assistant, "_speak_now", None)
    if callable(speaker):
        speaker(text)
        return
    assistant.say(text, interruptible=False)


def _popup_module():
    live = None
    try:
        from silva.gui import voice_library_popup as live
    except Exception as exc:
        log_error("Voice library window unavailable", exc=exc)
        return None
    fresh = None
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.voice_library_popup")
    except Exception:
        fresh = None
    for module in (fresh, live):
        if module is not None and getattr(module, "_popup", None) is not None:
            return module
    if fresh is not None and hasattr(fresh, "show_voice_library_popup"):
        return fresh
    return live


def handle_voice_library_speech(assistant, text: str) -> bool:
    from silva.media.voice_library import active_user_id, choice_for, reference_wavs, save_choice
    from silva.media.voice_library_phrases import match_voice_library_speech

    speech = match_voice_library_speech(text)
    if speech is None:
        return False
    log_info(f"Voice library command: {text[:120]}")
    if not bool(load_config().get("voice_library_enabled", True)):
        _speak(assistant, "The voice library is turned off.")
        return True
    user_id = active_user_id()
    if speech.action in {"edge", "pyttsx3", "coqui"}:
        choice = choice_for(user_id)
        if speech.action == "coqui" and not reference_wavs(user_id) and not choice.get("voice_ids"):
            _speak(assistant, "Add a wav in the voice library first. Edge is still the voice.")
        else:
            choice["engine"] = speech.action
            save_choice(user_id, choice)
            if speech.action == "edge":
                _speak(assistant, "Switched back to Edge.")
            elif speech.action == "pyttsx3":
                _speak(assistant, "Switched to pyttsx3.")
            else:
                _speak(assistant, "Coqui will render the next lines from the wavs you picked.")
    module = _popup_module()
    if module is None:
        if speech.action == "open":
            _speak(assistant, "I couldn't open the voice library.")
        return True
    opened = module.show_voice_library_popup(command=text)
    if not opened and speech.action == "open":
        _speak(assistant, "I couldn't open the voice library.")
        return True
    if speech.action == "open":
        _speak(assistant, "The voice library is open. Pick wavs, or switch back to Edge or pyttsx3.")
    return True
