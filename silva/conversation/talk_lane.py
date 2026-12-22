"""One lane for every spoken line.

Talking head stays quiet while the user is speaking or a reply is still going.
After a normal reply, it waits a minute. If that idle line gets no answer, she
asks what they think, out loud or on screen. They can leave it. If they move
on, the next idle line stays on what they said, and only sometimes offers a
new subject.
"""

from __future__ import annotations

import threading

from silva.logger import log_info

_MINUTE = 60.0
_ATTENTION_WAIT = 20.0
_RELEASE_GRACE = 8.0

_lock = threading.Lock()
_user_hold = False
_reply_hold = False
_awaiting = False
_attention_left = 0
_last_user = ""
_last_starter = ""
_offer_new = False
_release_timer: threading.Timer | None = None

_ATTENTION = (
    "What do you think about this?",
    "Want to stay on that, or move on? You do not have to answer.",
    "I can talk it through, or leave it on the screen.",
)


def reset_for_tests() -> None:
    global _user_hold, _reply_hold, _awaiting, _attention_left
    global _last_user, _last_starter, _offer_new, _release_timer
    with _lock:
        _user_hold = False
        _reply_hold = False
        _awaiting = False
        _attention_left = 0
        _last_user = ""
        _last_starter = ""
        _offer_new = False
        timer = _release_timer
        _release_timer = None
    if timer is not None:
        try:
            timer.cancel()
        except Exception:
            pass


def blocked() -> bool:
    with _lock:
        return _user_hold or _reply_hold


def remember_user_line(text: str) -> None:
    """The user moved on. Drop the attention wait and keep their words."""
    global _last_user, _awaiting, _attention_left, _offer_new
    said = " ".join(str(text or "").split()).strip()
    if not said:
        return
    with _lock:
        _last_user = said
        _awaiting = False
        _attention_left = 0
        _offer_new = False
    log_info(f"Talk lane: staying with what they said | {said[:80]}")


def user_started() -> None:
    """The user is speaking. Do not start the talking head."""
    global _user_hold, _awaiting
    with _lock:
        _user_hold = True
        _awaiting = False
    _cancel_head_timer()
    log_info("Talk lane: user is speaking, talking head waits.")


def user_phrase_ended() -> None:
    """Phrase capture ended. Hold until the reply, then release if none comes."""
    global _release_timer
    with _lock:
        prior = _release_timer
        timer = threading.Timer(_RELEASE_GRACE, _release_if_no_reply)
        timer.daemon = True
        _release_timer = timer
    if prior is not None:
        try:
            prior.cancel()
        except Exception:
            pass
    timer.start()


def reply_started() -> None:
    global _reply_hold
    with _lock:
        _reply_hold = True
        _user_hold = True
    _cancel_head_timer()


def reply_finished(assistant) -> None:
    """The reply is done. The talking head waits a minute of quiet."""
    global _reply_hold, _user_hold, _awaiting
    with _lock:
        _reply_hold = False
        _user_hold = False
        _awaiting = False
    arm_after_reply(assistant)


def arm_after_reply(assistant) -> None:
    _schedule(assistant, _MINUTE)


def after_head_line(assistant, text: str, *, attention: bool = False) -> None:
    """She just spoke an idle line. Wait, then ask once if nobody answers."""
    global _awaiting, _attention_left, _last_starter, _offer_new
    if attention:
        with _lock:
            _attention_left = max(0, _attention_left - 1)
            left = _attention_left
            _awaiting = left > 0
        if left > 0:
            _schedule(assistant, _ATTENTION_WAIT)
            return
        with _lock:
            _offer_new = True
        _schedule(assistant, _MINUTE)
        return
    with _lock:
        _last_starter = " ".join(str(text or "").split()).strip()
        _awaiting = True
        _attention_left = 2
    _schedule(assistant, _ATTENTION_WAIT)


def next_piece() -> tuple[str, str] | None:
    """('starter'|'attention'|'screen', text), or None to use the normal idle line."""
    global _offer_new
    with _lock:
        if _awaiting and _attention_left > 0:
            index = 2 - _attention_left
            line = _ATTENTION[index % len(_ATTENTION)]
            if _last_starter and index == 0:
                line = "So, what do you think?"
            if index % 2 == 1:
                return ("screen", line)
            return ("attention", line)
        said = _last_user
        offer = _offer_new
        if said:
            _offer_new = not offer
    if not said:
        return None
    if offer:
        return (
            "starter",
            "Want to keep going on that, or talk about something else?",
        )
    # her new way of talking: a real follow-up about what you said, not your own words read back to you
    try:
        from silva.conversation import fresh_talk
        from silva.users.manager import get_active_user

        line = fresh_talk.follow_up(said, str(get_active_user().get("id") or "guest"))
    except Exception:
        line = ""
    return ("starter", line) if line else None


def show_on_screen(text: str) -> None:
    """Put the line on screen and do not speak it."""
    message = " ".join(str(text or "").split()).strip()
    if not message:
        return
    log_info(f"Talk lane on screen: {message[:120]}")
    try:
        from silva.gui.display_host import host_root

        root = host_root()
    except Exception:
        root = None
    if root is None:
        return
    try:
        root.after(0, lambda: _popup(root, message))
    except Exception:
        return


def _popup(root, message: str) -> None:
    import tkinter as tk

    try:
        from silva.gui.display_manager import register, unregister, watch_shutdown
        from silva.gui.monitors import geometry_on_monitor
    except Exception:
        return
    try:
        dialog = tk.Toplevel(root)
    except tk.TclError:
        return
    register(dialog)
    watch_shutdown(dialog)
    dialog.title("Silva")
    dialog.configure(bg="#FAFAFA")
    dialog.attributes("-topmost", True)
    dialog.resizable(False, False)
    dialog.geometry(geometry_on_monitor(420, 140, anchor="ne"))
    tk.Label(
        dialog,
        text=message,
        bg="#FAFAFA",
        fg="#263238",
        wraplength=380,
        justify="left",
        font=("Segoe UI", 11),
    ).pack(anchor="w", padx=16, pady=16)

    def _close() -> None:
        try:
            if dialog.winfo_exists():
                unregister(dialog)
                dialog.destroy()
        except tk.TclError:
            pass

    dialog.protocol("WM_DELETE_WINDOW", _close)
    dialog.after(15000, _close)


def _release_if_no_reply() -> None:
    global _user_hold
    with _lock:
        if _reply_hold:
            return
        _user_hold = False
    assistant = _live_assistant()
    if assistant is not None:
        arm_after_reply(assistant)


def _live_assistant():
    try:
        from silva.conversation.talking_head import _registered_assistant

        return _registered_assistant()
    except Exception:
        return None


def _cancel_head_timer() -> None:
    try:
        from silva.conversation.talking_head import retire_orphan_talk_timers

        retire_orphan_talk_timers()
    except Exception:
        pass


def _schedule(assistant, delay: float) -> None:
    if assistant is None:
        return
    try:
        from silva.conversation.talking_head import schedule_conversation_nudge

        schedule_conversation_nudge(assistant, delay=delay)
    except Exception:
        pass
