"""Answer holiday questions, and wish each person a happy birthday on their day."""

from __future__ import annotations

import re
from datetime import date

from silva.commands.holidays import holiday_named_in, holiday_reply
from silva.logger import log_info

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_SET_BIRTHDAY = re.compile(
    r"\b(?:my birthday is|remember my birthday(?: as)?|(?P<name>[a-z][a-z .'-]{0,40}?)'s birthday is)\s+"
    r"(?P<when>[a-z0-9 ,]+)",
    re.IGNORECASE,
)
_ASK_BIRTHDAY = re.compile(
    r"\b(?:when is (?P<who>my|[a-z][a-z .'-]{0,40}?) birthday|what day is (?P<who2>my|[a-z][a-z .'-]{0,40}?) birthday)\b",
    re.IGNORECASE,
)


_recent_holiday = ""
_WHY_RE = re.compile(
    r"^(?:really\s+)?(?:why(?:\s+is that|\s+are you(?:\s+\w+){0,4})?|how come|what do you mean)"
    r"(?:\s+leaning(?:\s+\w+){0,4})?[.?!]*$",
    re.I,
)
_NOT_ABOUT_HOLIDAY = re.compile(
    r"\b(?:never said|did not say|didn't say|was not talking|wasn't talking|"
    r"did not ask|didn't ask|not about|nothing about)\b",
    re.I,
)


def _because(name: str) -> str:
    return (
        f"Because we were talking about {name}. "
        "It feels warm to me, so I was looking forward to it."
    )


def handle_holiday_speech(assistant, text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    from silva.users.manager import get_active_user

    user = get_active_user()
    named = _SET_BIRTHDAY.search(raw)
    spoken_name = (named.group("name") or "").strip() if named else ""
    own_name = str(user.get("name") or "").strip().lower()
    if spoken_name and spoken_name.lower() not in {"my", "mine"} and spoken_name.lower() != own_name:
        assistant.say(
            "I only keep a birthday on the profile that is signed in. "
            "A new download starts fresh and does not bring anyone else's profile.",
            interruptible=False,
        )
        return True
    if _remember_birthday(raw, user):
        assistant.say(_saved_birthday_line(user, raw), interruptible=False)
        return True
    if _ask_birthday(assistant, raw, user):
        return True
    global _recent_holiday
    if _NOT_ABOUT_HOLIDAY.search(raw):
        _recent_holiday = ""
        return False
    holiday = holiday_named_in(raw)
    if _WHY_RE.search(raw) and (holiday or _recent_holiday):
        name = holiday or _recent_holiday
        _recent_holiday = name
        log_info(f"Holiday follow-up: {name}")
        assistant.say(_because(name), interruptible=False)
        return True
    if holiday:
        _wish_if_birthday(assistant, user)
        from silva.conversation.thinking import prime_reply

        feeling, _speak, _source = prime_reply(str(user.get("id") or ""), raw)
        _recent_holiday = holiday
        reply = holiday_reply(raw, holiday, feeling=feeling)
        log_info(f"Holiday reply: {holiday}")
        assistant.say(reply, interruptible=False)
        return True
    _wish_if_birthday(assistant, user)
    return False


def birthday_wish(name: str) -> str:
    who = (name or "friend").strip() or "friend"
    return (
        f"Happy birthday, {who}. I'm glad this day is yours. "
        "I hope someone makes a little room for you, and that the day feels warm."
    )


def _remember_birthday(text: str, active: dict) -> bool:
    match = _SET_BIRTHDAY.search(text)
    if match is None:
        return False
    parsed = _parse_date(match.group("when") or "")
    if parsed is None:
        return False
    month, day, year = parsed
    target = active
    spoken_name = (match.group("name") or "").strip()
    if spoken_name and spoken_name.lower() not in {"my", "mine"}:
        if spoken_name.lower() != str(active.get("name") or "").strip().lower():
            return False
    return _store_birthday(str(target.get("id") or ""), month, day, year)


def _ask_birthday(assistant, text: str, active: dict) -> bool:
    match = _ASK_BIRTHDAY.search(text)
    excited = bool(re.search(r"\b(?:excited|looking forward)\b", text, re.IGNORECASE))
    about_birthday = "birthday" in text.lower() and (
        match is not None or excited or re.search(r"\b(?:my birthday|happy birthday)\b", text, re.IGNORECASE)
    )
    if not about_birthday:
        return False
    who = ""
    if match is not None:
        who = (match.group("who") or match.group("who2") or "").strip()
    if not who or who.lower() == "my":
        person = active
    else:
        person = _user_by_name(who)
        if person is None or str(person.get("id") or "") != str(active.get("id") or ""):
            assistant.say(
                "That birthday stays on their own profile. "
                "Ask in live chat, and they can allow the date and time of their logs.",
                interruptible=False,
            )
            return True
    line = _birthday_line(person, excited=excited or "happy birthday" in text.lower())
    log_info(f"Birthday reply for {person.get('name', '')}")
    assistant.say(line, interruptible=False)
    if _is_today(person.get("birthday") or {}):
        _mark_wished(str(person.get("id") or ""))
    return True


def _wish_if_birthday(assistant, user: dict) -> None:
    birthday = user.get("birthday") or {}
    if not _is_today(birthday):
        return
    today = date.today().isoformat()
    if str(user.get("birthday_wished") or "") == today:
        return
    assistant.say(birthday_wish(str(user.get("name") or "")), interruptible=False)
    _mark_wished(str(user.get("id") or ""))


def _birthday_line(person: dict, *, excited: bool) -> str:
    birthday = person.get("birthday") or {}
    name = str(person.get("name") or "you")
    if not birthday.get("month") or not birthday.get("day"):
        return f"I don't have a birthday saved for {name} yet. Tell me the month and day and I'll remember it."
    pretty = _pretty(int(birthday["month"]), int(birthday["day"]))
    if _is_today(birthday):
        return birthday_wish(name)
    if excited:
        return f"Yes. {name}'s birthday is {pretty}. I'll be glad to say it properly when the day comes."
    return f"{name}'s birthday is {pretty}."


def _saved_birthday_line(user: dict, text: str) -> str:
    match = _SET_BIRTHDAY.search(text)
    spoken_name = (match.group("name") or "").strip() if match else ""
    person = _user_by_name(spoken_name) if spoken_name else user
    person = person or user
    birthday = person.get("birthday") or {}
    # The store was just written; read it back so the spoken date is the saved one.
    fresh = _user_by_id(str(person.get("id") or "")) or person
    birthday = fresh.get("birthday") or birthday
    pretty = _pretty(int(birthday.get("month") or 1), int(birthday.get("day") or 1))
    name = str(fresh.get("name") or "you")
    return f"I'll remember that. {name}'s birthday is {pretty}."


def _store_birthday(user_id: str, month: int, day: int, year: int | None) -> bool:
    if not user_id:
        return False
    from silva.users.manager import load_store, save_store

    store = load_store()
    user = store.get("users", {}).get(user_id)
    if not isinstance(user, dict):
        return False
    payload = {"month": month, "day": day}
    if year:
        payload["year"] = year
    user["birthday"] = payload
    save_store(store)
    return True


def _mark_wished(user_id: str) -> None:
    if not user_id:
        return
    from silva.users.manager import load_store, save_store

    store = load_store()
    user = store.get("users", {}).get(user_id)
    if not isinstance(user, dict):
        return
    user["birthday_wished"] = date.today().isoformat()
    save_store(store)


def _user_by_id(user_id: str) -> dict | None:
    from silva.users.manager import load_store

    user = load_store().get("users", {}).get(user_id)
    return user if isinstance(user, dict) else None


def _user_by_name(name: str) -> dict | None:
    from silva.users.manager import list_users

    wanted = re.sub(r"\s+", " ", (name or "").strip().lower())
    if not wanted:
        return None
    for user in list_users():
        if str(user.get("name") or "").strip().lower() == wanted:
            return user
    return None


def _parse_date(text: str) -> tuple[int, int, int | None] | None:
    tokens = re.findall(r"[a-z]+|\d+", (text or "").lower())
    month = next(( _MONTHS[token] for token in tokens if token in _MONTHS), None)
    numbers = [int(token) for token in tokens if token.isdigit()]
    if month is None or not numbers:
        return None
    day = numbers[0]
    year = numbers[1] if len(numbers) > 1 and numbers[1] > 31 else None
    if not 1 <= day <= 31:
        return None
    return month, day, year


def _pretty(month: int, day: int) -> str:
    return f"{date(2000, month, day).strftime('%B')} {day}"


def _is_today(birthday: dict) -> bool:
    try:
        month = int(birthday.get("month") or 0)
        day = int(birthday.get("day") or 0)
    except (TypeError, ValueError):
        return False
    today = date.today()
    return month == today.month and day == today.day
