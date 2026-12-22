"""Open the 3D planner window from speech."""

from __future__ import annotations

import inspect
import threading
from typing import Any, Callable

from silva.config import load_config
from silva.logger import log_command, log_error, log_info
from silva.users.features import FEATURE_PLANNER, feature_allowed
from silva.users.manager import get_active_user


def _fill_pictures_then_open(assistant: Any, show_fn: Callable[..., None], **kwargs: Any) -> None:
    """Save a picture for every object, then open the planner."""
    saved: list[str] = []
    total = 0
    try:
        from silva.planner.meshes import photo_catalog_ids, prepare_mesh_images, refresh_open_planner

        saved = list(
            prepare_mesh_images(kwargs.pop("extra_ids", None), force=bool(kwargs.pop("force", False))) or []
        )
        total = len(photo_catalog_ids())
        refresh_open_planner()
    except Exception as exc:
        log_error("Planner picture search failed", exc=exc)
    _call_show_planner(show_fn, **kwargs)
    if saved and total and len(saved) < total:
        spoken = (
            f"I saved {len(saved)} pictures. A few objects had no picture I could download. "
            "I opened the planner."
        )
    elif saved:
        spoken = f"I saved {len(saved)} pictures and opened the planner."
    else:
        spoken = "I could not download new pictures this time. I opened the planner."
    try:
        assistant.say(spoken, interruptible=True)
    except Exception as exc:
        log_error("Planner picture reply failed", exc=exc)


def _save_planner_pictures() -> None:
    """Look up object pictures without blocking speech or the microphone."""
    try:
        from silva.planner.meshes import prepare_mesh_images, refresh_open_planner

        saved = prepare_mesh_images()
        log_info(f"Planner pictures stored: {len(saved)}.")
        refresh_open_planner()
    except Exception as exc:
        log_error("Planner picture search failed", exc=exc)


def is_planner_enabled() -> bool:
    return bool(load_config().get("planner_enabled", True))


def _planner_window() -> Any:
    """Use the live window module. Live updates skip GUI reloads to avoid Tcl crashes."""
    live = None
    try:
        from silva.gui import planner_window as live
    except Exception as exc:
        log_error("Planner window module unavailable", exc=exc)
        return None
    if bool(getattr(live, "planner_is_open", lambda: False)()):
        return live
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.planner_window")
        if fresh is not None and hasattr(fresh, "show_planner_window"):
            return fresh
    except Exception:
        pass
    return live


def _call_show_planner(show_fn: Callable[..., None], **kwargs: Any) -> None:
    try:
        params = inspect.signature(show_fn).parameters
        has_var = any(item.kind == inspect.Parameter.VAR_KEYWORD for item in params.values())
        filtered = {key: value for key, value in kwargs.items() if has_var or key in params}
        show_fn(**filtered)
    except TypeError:
        show_fn(user_id=kwargs.get("user_id") or "guest", view_mode=kwargs.get("view_mode"))


def _variety_sentence(word: str, *, capturing: bool) -> str:
    from silva.planner.catalog import all_items

    stem = word[:-1] if word.endswith("s") and not word.endswith("ss") else word
    names: list[str] = []
    for item in all_items():
        name = str(item.get("name") or "")
        ident = str(item.get("id") or "").replace("_", " ")
        if stem and (stem in name.lower() or stem in ident.lower()):
            names.append(name)
    if not names:
        lead = f"I don't have a {stem} in the planner yet."
    elif len(names) == 1:
        lead = f"The planner has one {names[0].lower()} so far."
    else:
        lead = "The planner has " + ", ".join(names[:6]) + "."
    if capturing:
        return (
            f"{lead} I'm saving the pictures on the screen, "
            "and a different one is added as its own object."
        )
    return f"{lead} Say watch my screen if you want those pictures saved."


def _handle_planner_tools(assistant, text: str) -> bool:
    """Picture lookup, the type box, screen watching, and a saved bug note."""
    from silva.commands.planner_phrases import (
        is_planner_picture_ask,
        is_planner_picture_count_ask,
        is_planner_type_box_ask,
        match_planner_view,
        screen_monitor_close_ask,
        screen_monitor_status_ask,
        personal_bug_message,
        planner_screen_watch_action,
        planner_variety_ask,
        bare_furniture_label,
        picture_folder_ask,
        screen_problem,
        screen_watch_label,
        screenshot_ask,
    )
    from silva.planner.screen_refs import (
        note_screen_subject,
        recent_screenshot_saved,
        reveal_screen_pictures,
        save_plain_screenshot,
        watching,
    )

    from silva.commands.measurement_phrases import is_monitor_look_phrase

    if is_monitor_look_phrase(text):
        from silva.commands.scene_look import describe_monitors_for

        assistant.say(describe_monitors_for(text), interruptible=True)
        return True

    if picture_folder_ask(text):
        assistant.say(reveal_screen_pictures(), interruptible=True)
        return True

    shot = screenshot_ask(text)
    if shot == "confirm":
        if recent_screenshot_saved():
            assistant.say("Yes. I saved a screenshot of the screen.", interruptible=True)
        else:
            save_plain_screenshot()
            assistant.say("I had not saved one yet. I saved a screenshot of the screen.", interruptible=True)
        return True
    if shot == "take":
        label = screen_watch_label(text) or bare_furniture_label(text)
        save_plain_screenshot(label)
        assistant.say("I saved a screenshot of the screen.", interruptible=True)
        return True

    problem = screen_problem(text)
    if problem:
        from silva.users.bug_reports import save_personal_bug

        label = screen_watch_label(text) or bare_furniture_label(text)
        note = save_personal_bug(problem, user=get_active_user(), source="screen")
        log_info(f"Planner screen mismatch: {note}")
        save_plain_screenshot(label)
        spoken = label if label and label != "this" else "object"
        assistant.say(
            f"I saved the screen. The {spoken} there does not match the planner, and I noted it.",
            interruptible=True,
        )
        return True

    variety = planner_variety_ask(text)
    if variety:
        if watching():
            note_screen_subject(variety)
        assistant.say(_variety_sentence(variety, capturing=watching()), interruptible=True)
        return True

    label = screen_watch_label(text) or bare_furniture_label(text)
    if label and watching():
        note_screen_subject(label)
        return True

    bug = personal_bug_message(text)
    if bug:
        from silva.users.bug_reports import save_personal_bug

        note = save_personal_bug(bug, user=get_active_user(), source="spoken")
        log_command("bug-note", query=text[:120])
        log_info(f"Personal bug note: {note}")
        assistant.say("I saved that bug report with the recent log so it can be fixed later.", interruptible=True)
        return True
    if is_planner_picture_count_ask(text):
        from silva.planner.screen_refs import picture_count_sentence

        assistant.say(picture_count_sentence(), interruptible=True)
        return True
    if screen_monitor_status_ask(text) or screen_monitor_close_ask(text):
        from silva.planner.screen_refs import note_screen_topic

        note_screen_topic()
    if screen_monitor_status_ask(text):
        if watching():
            assistant.say("Screen monitoring is open. It is still running.", interruptible=False)
        else:
            assistant.say("It's closed. Screen monitoring is not running.", interruptible=False)
        return True
    if screen_monitor_close_ask(text):
        from silva.planner.screen_refs import stop_screen_watch

        if watching():
            stop_screen_watch(quiet=True)
        assistant.say("It's closed.", interruptible=False)
        return True
    action = planner_screen_watch_action(text)
    if action:
        from silva.planner.screen_refs import start_screen_watch, stop_screen_watch

        spoken = stop_screen_watch() if action == "stop" else start_screen_watch(action)
        assistant.say(spoken, interruptible=True)
        return True
    if is_planner_type_box_ask(text):
        from silva.planner.type_box import show_planner_type_box

        opened = show_planner_type_box(lambda typed: _run_typed_planner_request(assistant, typed))
        assistant.say(
            "The text box is open. Type the pictures to look up, then press Look up."
            if opened
            else "I couldn't open the text box yet.",
            interruptible=True,
        )
        return True
    if not is_planner_picture_ask(text):
        return False
    if not is_planner_enabled():
        return False
    user = get_active_user()
    if not feature_allowed(user, FEATURE_PLANNER):
        assistant.say("The 3D planner is not enabled for your profile.", interruptible=False)
        return True
    pw = _planner_window()
    show_fn = getattr(pw, "show_planner_window", None) if pw is not None else None
    if not callable(show_fn):
        assistant.say("I couldn't open the planner window.", interruptible=False)
        return True
    log_command("planner", query=text[:120])
    assistant.say(
        "I'm filling in a picture for every object. I'll open the planner when they're saved.",
        interruptible=True,
    )
    threading.Thread(
        target=_fill_pictures_then_open,
        args=(assistant, show_fn),
        kwargs={
            "user_id": str(user.get("id") or "guest"),
            "view_mode": match_planner_view(text),
            "force": True,
        },
        name="silva-planner-photos",
        daemon=True,
    ).start()
    return True


def _run_typed_planner_request(assistant, text: str) -> None:
    bug = personal_bug_message(text)
    if bug:
        _handle_planner_tools(assistant, text)
        return
    assistant.say("I'm looking up those pictures now.", interruptible=True)
    pw = _planner_window()
    show_fn = getattr(pw, "show_planner_window", None) if pw is not None else None
    if not callable(show_fn):
        assistant.say("I couldn't open the planner window.", interruptible=False)
        return
    threading.Thread(
        target=_fill_pictures_then_open,
        args=(assistant, show_fn),
        kwargs={"user_id": "owner", "force": True},
        name="silva-planner-typed-photos",
        daemon=True,
    ).start()


def handle_planner_speech(assistant, text: str) -> bool:
    if not text or not str(text).strip():
        return False

    try:
        from silva.commands.translate import handle_translate_speech

        if handle_translate_speech(assistant, text):
            return True
    except Exception as exc:
        log_error("Translate failed", exc=exc)

    try:
        from silva.commands.link_box import handle_link_speech

        if handle_link_speech(assistant, text):
            return True
    except Exception as exc:
        log_error("Link box failed", exc=exc)

    try:  # "what are you doing right now?" -> what she's really busy with
        from silva.commands.activity import handle_activity_speech

        if handle_activity_speech(assistant, text):
            return True
    except Exception as exc:
        log_error("Activity answer failed", exc=exc)

    try:
        from silva.commands.calendar_handler import (
            handle_calendar_speech,
            rebind_appointment_commands,
        )

        rebind_appointment_commands()
        if handle_calendar_speech(assistant, text):
            return True
    except Exception as exc:
        log_error("Calendar command failed", exc=exc)

    from silva.commands.planner_phrases import (
        is_planner_close_ask,
        is_planner_command,
        is_planner_map_ask,
        is_planner_picture_ask,
        is_planner_picture_count_ask,
        is_planner_site_ask,
        is_planner_type_box_ask,
        is_planner_walk_ask,
        match_planner_draw_tool,
        match_planner_view,
        personal_bug_message,
        planner_screen_watch_action,
    )

    pw = _planner_window()
    is_open = bool(getattr(pw, "planner_is_open", lambda: False)()) if pw is not None else False
    apply_fn = getattr(pw, "apply_planner_speech", None) if pw is not None else None
    if is_planner_close_ask(text):
        log_command("planner", query=text[:120])
        if is_open:
            close_fn = getattr(pw, "close_planner_window", None)
            if callable(close_fn):
                close_fn()
            elif callable(apply_fn):
                apply_fn(text)
            assistant.say("I closed the planner.", interruptible=True)
        else:
            assistant.say("The planner is already closed.", interruptible=True)
        return True
    if _handle_planner_tools(assistant, text):
        return True
    if is_open and callable(apply_fn):
        try:
            spoken = apply_fn(text) or ""
        except Exception as exc:
            log_error("Planner edit failed", exc=exc)
            spoken = ""
        if spoken:
            log_command("planner-edit", query=text[:120])
            assistant.say(spoken, interruptible=True)
            return True

    if not is_planner_command(text) and not is_planner_map_ask(text):
        return False
    if not is_planner_enabled():
        return False

    user = get_active_user()
    if not feature_allowed(user, FEATURE_PLANNER):
        assistant.say("The 3D planner is not enabled for your profile.", interruptible=False)
        return True

    show_fn = getattr(pw, "show_planner_window", None) if pw is not None else None
    if not callable(show_fn):
        assistant.say("I couldn't open the planner window.", interruptible=False)
        return True

    threading.Thread(target=_save_planner_pictures, name="silva-planner-photos", daemon=True).start()

    view = match_planner_view(text)
    walk = is_planner_walk_ask(text)
    if walk and view is None:
        view = "3d"
    log_command("planner", query=text[:120])
    map_ask = is_planner_map_ask(text)
    site_ask = is_planner_site_ask(text)
    detailed = map_ask and len(str(text).split()) >= 5
    _call_show_planner(
        show_fn,
        user_id=str(user.get("id") or "guest"),
        view_mode=view,
        apply_text=text if detailed or site_ask else None,
        open_map=map_ask and not detailed,
        map_text=text if map_ask else None,
        walk=walk,
    )
    log_info(f"Opened planner ({view or '2d'}).")
    if detailed:
        spoken = "I opened the planner. I'm saving pictures of the doors, windows, and furniture."
    elif map_ask:
        spoken = "I opened the planner."
    elif site_ask:
        spoken = "I turned on the lot."
    elif walk:
        spoken = "Walk is on. Click a chair, bed, door, or drawer to use it. W A S D moves, and Shift runs."
    elif view == "3d":
        spoken = "I opened the 3D planner."
    elif view == "2d":
        spoken = "I opened the 2D planner."
    else:
        spoken = "I opened the planner."
    assistant.say(spoken, interruptible=True)
    return True
