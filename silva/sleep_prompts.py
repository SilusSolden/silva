"""Varied reminders when users talk to Silva while she is asleep."""

from __future__ import annotations

import random

SLEEP_REMINDERS: tuple[str, ...] = (
    "Silva is sleeping.",
    "I'm asleep.",
    "Sleeping.",
    "I'm in sleep mode.",
    "Still asleep.",
)

REPEAT_REPLIES: tuple[str, ...] = (
    "Sorry, I didn't catch that. Could you repeat that?",
    "I'm sorry, could you say that again?",
    "Sorry, what was that?",
)

IDLE_SLEEP_REMINDERS: tuple[str, ...] = (
    "Just a reminder — I'm still in sleep mode. Say hey Silva when you're back.",
    "Silva is still resting. Wake me with wake up Silva whenever you need help.",
    "I'm here, but still asleep. Say Silva wake up or I'm back Silva to continue.",
    "Still in sleep mode. Say hey Silva or yo Silva when you're ready.",
    "Taking a break — use a wake phrase like wake up Silva when you return.",
)


def next_sleep_reminder(index: int | None = None) -> str:
    if index is None:
        return random.choice(SLEEP_REMINDERS)
    return SLEEP_REMINDERS[index % len(SLEEP_REMINDERS)]


def next_idle_sleep_reminder(index: int | None = None) -> str:
    if index is None:
        return random.choice(IDLE_SLEEP_REMINDERS)
    return IDLE_SLEEP_REMINDERS[index % len(IDLE_SLEEP_REMINDERS)]


def maybe_idle_sleep_reminder(_assistant) -> None:
    """Idle sleep nags are off. Remind only when the user tries to talk."""
    return


def _quiet_for_sleep(user_id: str) -> None:
    """Drop the open conversation and the held mood once she is actually asleep."""
    try:
        from silva.conversation.talking_head import clear_thread

        clear_thread(user_id)
    except Exception:
        pass
    try:
        from silva.conversation.thinking import release_mood

        release_mood(user_id)
    except Exception:
        pass


def speak_sleep_line(assistant, text: str) -> None:
    """Say a sleep line on the same pyttsx3 path used while Silva is awake.

    Speaking with ``tts.speak`` on the assistant thread can sit inside
    ``runAndWait`` and never be heard. The awake path speaks on a worker thread.
    """
    import threading

    from silva.conversation.attitude import style_reply
    from silva.conversation.safety import apply_safety
    from silva.logger import log_error, log_info, log_response

    if not text:
        return
    user_getter = getattr(assistant, "_user_id", None)
    user_id = user_getter() if callable(user_getter) else "guest"
    if text.startswith("Going to sleep. Say wake up Silva"):  # the old fixed line: say it in her voice instead
        try:
            from silva.conversation import fresh_talk

            text = fresh_talk.sleep_line(user_id) or text
        except Exception:
            pass
    spoken_text = apply_safety(style_reply(text, user_id), user_id=user_id)
    print(f"Silva: {spoken_text}")
    log_response(spoken_text)
    if not getattr(assistant, "_voice_mode", True):
        return
    tts = getattr(assistant, "_tts", None)
    if tts is None:
        return
    assistant._speaking = True
    try:
        try:
            tts.note_mic_used()
        except Exception:
            pass
        log_info("Speaking sleep line.")
        finished = tts.speak_interruptible(spoken_text, threading.Event())
        if finished is False:
            log_error(f"Sleep speech failed: {spoken_text[:120]}")
        else:
            log_info("Sleep line spoken.")
    finally:
        assistant._speaking = False
        assistant._asleep = True
        _quiet_for_sleep(user_id)


def speak_wake_line(assistant, text: str) -> None:
    """Say the wake line out loud. She stays awake after it."""
    import threading

    from silva.logger import log_error, log_info, log_response

    if not text:
        return
    print(f"Silva: {text}")
    log_response(text)
    assistant._asleep = False
    if not getattr(assistant, "_voice_mode", True):
        return
    tts = getattr(assistant, "_tts", None)
    if tts is None:
        return
    assistant._speaking = True
    try:
        try:
            tts.note_mic_used()
        except Exception:
            pass
        log_info("Speaking wake line.")
        finished = tts.speak_interruptible(text, threading.Event())
        if finished is False:
            log_error(f"Wake speech failed: {text[:120]}")
        else:
            log_info("Wake line spoken.")
    finally:
        assistant._speaking = False
        assistant._asleep = False


def remind_asleep(assistant, *, reason: str = "command", text: str = "") -> None:
    import time

    from silva.config import load_config
    from silva.logger import log_info

    if reason == "idle":
        return
    now = time.time()
    cooldown = float(load_config().get("sleep_reminder_cooldown_seconds", 12))
    last = float(getattr(assistant, "_last_sleep_reminder_at", 0.0) or 0.0)
    if now - last < cooldown:
        return
    assistant._last_sleep_reminder_at = now
    index = int(getattr(assistant, "_sleep_reminder_index", 0) or 0)
    message = next_sleep_reminder(index)
    if reason == "voice" and text.strip():
        message = REPEAT_REPLIES[index % len(REPEAT_REPLIES)]
    assistant._sleep_reminder_index = index + 1
    log_info(f"Sleep reminder ({reason}): {message[:120]}")
    if bool(load_config().get("sleep_reminder_speak", True)):
        assistant._say_while_asleep(message)
    else:
        print(f"Silva: {message}")


def looks_like_user_attempt(text: str) -> bool:
    """True when the user likely tried to talk to Silva, not background noise."""
    stripped = text.strip()
    if len(stripped) < 2:
        return False
    words = stripped.split()
    return len(words) >= 1 and len(stripped) >= 3
