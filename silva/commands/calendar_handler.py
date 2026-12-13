"""Open and close the calendar from speech, including after a live update."""

from __future__ import annotations

import sys

from silva.logger import log_error, log_info
from silva.users.features import FEATURE_APPOINTMENTS, feature_allowed
from silva.users.manager import get_active_user


def rebind_appointment_commands() -> None:
    """Point the running assistant at the appointment functions loaded from disk.

    Silva does not reload assistant.py during a live update, so the listen loop
    can keep the phrase matcher from when the process started. The live input
    path calls this before that loop handles the sentence.
    """
    assistant_mod = sys.modules.get("silva.assistant")
    if assistant_mod is None:
        return
    try:
        from silva.commands.appointment_handler import (
            continue_appointment_flow,
            handle_appointment_speech,
        )
        from silva.commands.appointment_phrases import (
            is_appointment_command,
            match_appointment_speech,
        )
    except Exception as exc:
        log_error("Could not rebind calendar commands", exc=exc)
        return
    assistant_mod.handle_appointment_speech = handle_appointment_speech
    assistant_mod.continue_appointment_flow = continue_appointment_flow
    assistant_mod.is_appointment_command = is_appointment_command
    assistant_mod.match_appointment_speech = match_appointment_speech


def _speak(assistant, text: str) -> None:
    speaker = getattr(assistant, "_speak_now", None)
    if callable(speaker):
        speaker(text)
        return
    assistant.say(text, interruptible=False)


def _calendar_module():
    """Use the calendar file on disk. Live update does not reload Tk modules."""
    live = None
    try:
        from silva.gui import calendar_popup as live
    except Exception as exc:
        log_error("Calendar window unavailable", exc=exc)
        return None
    fresh = None
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.calendar_popup")
    except Exception:
        fresh = None
    for module in (fresh, live):
        if module is not None and getattr(module, "_panel", None) is not None:
            return module
    if fresh is not None and hasattr(fresh, "show_calendar_popup"):
        return fresh
    return live


def handle_calendar_speech(assistant, text: str) -> bool:
    """Open or close the calendar. Other appointment sentences return False."""
    from silva.commands.appointment_phrases import match_appointment_speech

    speech = match_appointment_speech(text)
    if speech is None or speech.action not in {"open", "close", "list"}:
        return False

    user = get_active_user()
    if not feature_allowed(user, FEATURE_APPOINTMENTS):
        _speak(assistant, "The calendar is not enabled for your profile.")
        return True

    user_id = str(user.get("id") or "guest")
    if speech.action == "list":
        from silva.commands.appointments import format_calendar_agenda

        _speak(assistant, format_calendar_agenda(user_id, speech.query or "upcoming"))
        module = _calendar_module()
        refresh = getattr(module, "refresh_calendar_popup", None) if module is not None else None
        if callable(refresh):
            refresh(user_id)
        log_info(f"Calendar voice command: {text[:120]}")
        return True

    module = _calendar_module()
    if module is None:
        _speak(assistant, "I couldn't open the calendar.")
        return True

    if speech.action == "close":
        closer = getattr(module, "close_calendar_popup", None)
        if callable(closer):
            closer()
        log_info(f"Calendar voice command: {text[:120]}")
        _speak(assistant, "I closed the calendar.")
        return True

    opener = getattr(module, "show_calendar_popup", None)
    if not callable(opener):
        _speak(assistant, "I couldn't open the calendar.")
        return True
    opened = bool(opener(user_id))
    log_info(f"Calendar voice command: {text[:120]}")
    _speak(assistant, "I opened your calendar." if opened else "I couldn't open the calendar.")
    return True
