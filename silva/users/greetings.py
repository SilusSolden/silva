"""Startup and session greetings for Silva."""

from __future__ import annotations

STARTUP_GREETING = (
    "Hello, I'm Silva, your personal AI assistant. How can I help you today?"
)
LISTENING_PROMPT = "Listening."


def startup_greeting() -> str:
    """Her hello when she starts, in her current voice (casual, sassy, hype...), not the old fixed line."""
    try:
        from silva.conversation import fresh_talk
        from silva.users.manager import get_active_user, spoken_address_name

        user = get_active_user()
        return fresh_talk.greeting(str(user.get("id") or "guest"), spoken_address_name(user) or "") or STARTUP_GREETING
    except Exception:
        return STARTUP_GREETING


def listening_prompt() -> str:
    return LISTENING_PROMPT


def wake_greeting_for_user(user: dict | None = None) -> str:
    from silva.users.manager import spoken_address_name

    name = spoken_address_name(user)
    try:
        from silva.conversation import fresh_talk
        from silva.users.manager import get_active_user

        line = fresh_talk.wake_line(str((user or get_active_user()).get("id") or "guest"), name or "")
        try:  # a program she finished while asleep
            from silva.memory import tasks

            line += tasks.review_note()
        except Exception:
            pass
        if line:
            return line
    except Exception:
        pass
    if not name:
        return "I'm awake."
    return f"I'm awake, {name}."


def already_awake_line(user: dict | None = None) -> str:
    """Same wake line, when she is already up."""
    from silva.users.manager import spoken_address_name

    name = spoken_address_name(user)
    return f"I'm already up{', ' + name if name else ''}."
