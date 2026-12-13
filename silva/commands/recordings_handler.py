"""Choose where Silva saves recordings, and open every recording she has saved."""

from __future__ import annotations

import re
import threading

from silva.recordings_library import (
    ask_directory,
    begin_location_choice,
    clear_location_choice,
    current_recordings_dir,
    list_saved_recordings,
    location_pending,
    path_from_speech,
    set_recordings_dir,
)

_SET_RE = re.compile(
    r"\b(?:"
    r"for all (?:of )?my recordings"
    r"|save (?:all )?(?:of )?(?:my |the |your )?recordings"
    r"|store (?:all )?(?:of )?(?:my |the )?recordings"
    r"|put (?:all )?(?:of )?(?:my |the )?recordings"
    r"|keep (?:all )?(?:of )?(?:my |the )?recordings"
    r"|(?:change|update|move) (?:the )?recording(?:s)? (?:folder|location|place)"
    r"|recordings? folder"
    r")\b",
    re.IGNORECASE,
)
_SHOW_RE = re.compile(
    r"\b(?:show|open|bring up|pull up|list)(?: me)? (?:all )?(?:of )?(?:my |the |your |silvas |silva'?s )?recordings\b"
    r"|\bwhere (?:are|did you save) (?:my |the |your )?recordings\b",
    re.IGNORECASE,
)
_TYPED_SET_RE = re.compile(r"^(?:recordings? folder|save recordings?)(?:\s+(.+))?$", re.IGNORECASE)
_TYPED_SHOW_RE = re.compile(r"^(?:show|open|list) recordings?$", re.IGNORECASE)


def _owner() -> bool:
    from silva.users.manager import is_owner

    return is_owner()


def _confirm(assistant, folder) -> None:
    assistant.say(f"I'll save recordings in {folder}.", interruptible=False)


def _offer_choice(assistant) -> None:
    begin_location_choice()
    assistant.say(
        "Choose the folder in the window, or tell me the path. "
        "I'll remember it for every recording until you change it.",
        interruptible=False,
    )

    def _wait_for_pick() -> None:
        chosen = ask_directory()
        if not chosen or not location_pending():
            return
        folder = set_recordings_dir(chosen)
        clear_location_choice()
        _confirm(assistant, folder)

    threading.Thread(target=_wait_for_pick, name="silva-recording-folder", daemon=True).start()


def _show(assistant) -> None:
    from silva.gui.recordings_popup import show_recordings_popup

    files = list_saved_recordings()
    folder = current_recordings_dir()
    if not files:
        where = f" I'll use {folder}." if folder else ""
        assistant.say(f"I have not saved a recording yet.{where}", interruptible=False)
        return
    show_recordings_popup(files)
    assistant.say(
        f"I found {len(files)} recording{'s' if len(files) != 1 else ''}. Opening the list.",
        interruptible=False,
    )


def _place_reply(text: str) -> bool:
    """A follow-up that is a folder, not the next command."""
    if re.search(r"[A-Za-z]:\\|\\\\", text):
        return True
    return len(text.split()) <= 8


def _typed_path(match: re.Match | None):
    if match is None or not match.group(1):
        return None
    extra = match.group(1).strip().strip('"').strip("'")
    found = path_from_speech(extra)
    if found is not None:
        return found
    if ":" in extra or extra.startswith("\\\\"):
        from pathlib import Path

        return Path(extra)
    return None


def handle_recordings_speech(assistant, text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False

    typed_set = _TYPED_SET_RE.match(raw)
    typed_show = _TYPED_SHOW_RE.match(raw)
    choosing = location_pending()
    spoken_path = path_from_speech(raw) if choosing or _SET_RE.search(raw) or typed_set else None
    typed_path = _typed_path(typed_set)
    if typed_path is not None:
        spoken_path = typed_path

    if choosing and spoken_path is not None and _place_reply(raw):
        if not _owner():
            clear_location_choice()
            assistant.say("Only the owner can choose where recordings are saved.", interruptible=False)
            return True
        folder = set_recordings_dir(spoken_path)
        clear_location_choice()
        _confirm(assistant, folder)
        return True

    if typed_show or _SHOW_RE.search(raw):
        _show(assistant)
        return True

    if typed_set or _SET_RE.search(raw):
        if not _owner():
            assistant.say("Only the owner can choose where recordings are saved.", interruptible=False)
            return True
        if spoken_path is not None:
            _confirm(assistant, set_recordings_dir(spoken_path))
            return True
        _offer_choice(assistant)
        return True
    return False
