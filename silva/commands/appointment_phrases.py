"""Natural-language appointment / calendar phrase matching."""

from __future__ import annotations

import re
from dataclasses import dataclass

CREATE_PREFIXES: tuple[str, ...] = (
    "set appointment",
    "set an appointment",
    "schedule appointment",
    "schedule an appointment",
    "add appointment",
    "add an appointment",
    "create appointment",
    "create an appointment",
    "book appointment",
    "book an appointment",
    "set a reminder for",
    "remind me to",
    "remind me about",
    "add to my calendar",
    "add to calendar",
    "put on my calendar",
    "calendar appointment",
    "set this for",
    "schedule this for",
    "set for",
    "schedule for",
    "make an appointment",
    "make appointment",
)

LIST_PHRASES: tuple[str, ...] = (
    "list appointments",
    "list my appointments",
    "show appointments",
    "show my appointments",
    "my appointments",
    "whats my schedule",
    "what is my schedule",
    "whats on my schedule",
    "what is on my schedule",
    "what's on my calendar",
    "whats on my calendar",
    "what is on my calendar",
    "upcoming appointments",
    "what do i have scheduled",
)

CANCEL_PREFIXES: tuple[str, ...] = (
    "cancel appointment",
    "cancel my appointment",
    "delete appointment",
    "delete my appointment",
    "remove appointment",
    "remove my appointment",
)

COMPLETE_PREFIXES: tuple[str, ...] = (
    "complete appointment",
    "mark appointment done",
    "mark appointment complete",
    "appointment done",
    "finished appointment",
)

WHAT_TIME_PHRASES: tuple[str, ...] = (
    "what time is my",
    "when is my",
    "when is the appointment",
)

_CALENDAR_WORD = r"(?:calendars?|calenders?|calanders?|calandars?|calendr|calendra)"
_CALENDAR_NOUN = rf"(?:(?:the|my|your|a|silvas)\s+)?{_CALENDAR_WORD}(?:\s+thing)?"

_LEAD_IN = re.compile(
    r"^(?:(?:"
    r"i said|i say|i meant|i mean|"
    r"hey silva|ok silva|okay silva|yo silva|silva|"
    r"can you|could you|would you|will you|"
    r"please|now|okay|ok|hey|so|just|actually"
    r")[, ]+)+"
)

_OPEN_EXACT = frozenset({
    "calendar",
    "calendars",
    "calender",
    "calander",
    "calandar",
    "calendr",
    "my calendar",
    "the calendar",
    "your calendar",
    "calendar please",
    "calendar window",
    "calendar popup",
    "my schedule",
    "the schedule",
})

_OPEN_RE = re.compile(
    rf"^(?:"
    rf"(?:open|show|bring|pull|display|pop|launch|start|load|get|view)"
    rf"(?:\s+up|\s+out)?(?:\s+me)?"
    rf"|go\s+to|take\s+me\s+to|switch\s+to"
    rf"|let\s+me\s+(?:see|open|view|have)|lets\s+see"
    rf"|i\s+(?:need|want)(?:\s+to\s+see)?|i\s+wanna(?:\s+see)?|id\s+like|i\s+would\s+like"
    rf"|where\s+is|wheres"
    rf"|can\s+i\s+(?:see|open|have|view)|may\s+i\s+(?:see|open|view)"
    rf"|do"
    rf")\s+{_CALENDAR_NOUN}"
    rf"(?:\s+(?:please|now|up|window|popup|pop\s+up))?$"
)

_OPEN_TAIL_RE = re.compile(
    rf"^(?:bring|pull|get)\s+{_CALENDAR_NOUN}\s+up$"
)

_SCHEDULE_OPEN_RE = re.compile(
    r"^(?:open|show|see|view|bring\s+up|pull\s+up|go\s+to)\s+(?:the\s+|my\s+)?schedule$"
)

_LIST_RE = re.compile(
    r"(?:"
    r"what(?:s| is) on\b.{0,48}\b(?:calend\w*|schedule|appointment|month)"
    r"|what do i have\b.{0,40}\b(?:calend\w*|schedule|appointment|month|today|week)"
    r"|any appointments?"
    r"|do i have (?:any )?appointments?"
    r"|what appointments?(?: do i have)?"
    r"|appointments? (?:this|next) month"
    r"|(?:this|next) months? (?:calend\w*|schedule|appointments?)"
    r"|what holidays|which holidays|upcoming holidays|holidays (?:this|next|coming|on)"
    r")"
)


def _list_scope(normalized: str) -> str:
    if "holiday" in normalized:
        return "holidays"
    if "next month" in normalized:
        return "next_month"
    if "this month" in normalized or re.search(r"\bmonth\b", normalized):
        return "month"
    if re.search(r"\btoday\b", normalized):
        return "today"
    if re.search(r"\bweek\b", normalized):
        return "week"
    return "upcoming"


_CLOSE_RE = re.compile(
    rf"^(?:(?:"
    rf"(?:close|hide|dismiss|shut|exit|leave)(?:\s+up|\s+out)?(?:\s+me)?"
    rf"|get\s+rid\s+of|put\s+away|take\s+down"
    rf")\s+{_CALENDAR_NOUN}"
    rf"|(?:close|hide|dismiss)\s+(?:the\s+|my\s+)?schedule)"
    rf"(?:\s+please)?$"
)

_WHEN_HINT = re.compile(
    r"\b(?:today|tomorrow|this day|that day|selected day|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"january|february|march|april|may|june|july|august|september|october|november|december|"
    r"noon|midnight|\d{1,2}(?::\d{2})?\s*(?:am|pm|a m|p m)|\d{1,2}[/-]\d{1,2})\b"
)

_NATURAL_ADD = (
    re.compile(
        r"^(?:please )?(?:can you |could you )?"
        r"(?:add|put|schedule|set) (?:it |this |that )?(?:on|to) "
        rf"(?:the |my )?{_CALENDAR_WORD} "
        r"(?P<when>.+?) (?:for|because|about) (?P<reason>.+)$"
    ),
    re.compile(
        r"^(?:please )?(?:can you |could you )?"
        r"(?:add|put|schedule|set) (?:it |this |that )?(?:on|to) "
        r"(?P<when>.+?) (?:for|because|about) (?P<reason>.+)$"
    ),
    re.compile(
        r"^(?:please )?(?:can you |could you )?"
        r"(?:add|put|schedule) (?P<reason>.+?) (?:on|to|for) "
        rf"(?:the |my )?(?:{_CALENDAR_WORD} )?(?P<when>.+)$"
    ),
    re.compile(
        r"^(?:on |for )(?P<when>.+?) (?:add|put|for|because|about) (?P<reason>.+)$"
    ),
)


@dataclass
class AppointmentSpeech:
    action: str
    query: str = ""


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    return re.sub(r"\s+", " ", text)


def _prepare(text: str) -> str:
    """Drop polite lead-ins such as 'I said' or 'can you' before matching."""
    normalized = _normalize(text)
    previous = None
    while normalized and normalized != previous:
        previous = normalized
        normalized = _LEAD_IN.sub("", normalized).strip(" ,")
    return normalized


def _looks_like_when(text: str) -> bool:
    return _WHEN_HINT.search(text) is not None


def _natural_calendar_add(normalized: str) -> AppointmentSpeech | None:
    """Day, time, and reason in one sentence, such as add to Friday at 3 for the dentist."""
    for pattern in _NATURAL_ADD:
        match = pattern.match(normalized)
        if not match:
            continue
        when = match.group("when").strip()
        reason = match.group("reason").strip()
        if not when or not reason or not _looks_like_when(when):
            continue
        return AppointmentSpeech("create", f"{reason} {when}".strip())
    return None


def match_appointment_speech(text: str) -> AppointmentSpeech | None:
    normalized = _prepare(text)
    if not normalized:
        return None

    if (
        normalized in _OPEN_EXACT
        or _OPEN_RE.match(normalized)
        or _OPEN_TAIL_RE.match(normalized)
        or _SCHEDULE_OPEN_RE.match(normalized)
    ):
        return AppointmentSpeech("open")

    if _CLOSE_RE.match(normalized):
        return AppointmentSpeech("close")

    for phrase in LIST_PHRASES:
        if normalized == phrase or normalized.startswith(phrase + " "):
            return AppointmentSpeech("list", _list_scope(normalized))

    if _LIST_RE.search(normalized):
        return AppointmentSpeech("list", _list_scope(normalized))

    for prefix in CANCEL_PREFIXES:
        if normalized.startswith(prefix + " "):
            return AppointmentSpeech("cancel", normalized[len(prefix) + 1 :].strip())
        if normalized == prefix:
            return AppointmentSpeech("cancel")

    for prefix in COMPLETE_PREFIXES:
        if normalized.startswith(prefix + " "):
            return AppointmentSpeech("complete", normalized[len(prefix) + 1 :].strip())
        if normalized == prefix:
            return AppointmentSpeech("complete")

    for phrase in WHAT_TIME_PHRASES:
        if phrase in normalized:
            return AppointmentSpeech("when", normalized.replace(phrase, "").strip())

    natural = _natural_calendar_add(normalized)
    if natural is not None:
        return natural

    for prefix in CREATE_PREFIXES:
        if normalized.startswith(prefix + " "):
            return AppointmentSpeech("create", normalized[len(prefix) + 1 :].strip())
        if normalized == prefix:
            return AppointmentSpeech("create")

    if normalized.startswith("appointment "):
        return AppointmentSpeech("create", normalized[len("appointment ") :].strip())

    return None


def is_appointment_command(text: str) -> bool:
    return match_appointment_speech(text) is not None


def parse_reminder_preferences(text: str) -> dict:
    """Parse reminder options from speech."""
    normalized = _normalize(text)
    result = {
        "enabled": False,
        "offsets_minutes": [],
        "periodic_every_minutes": None,
        "periodic_start_minutes_before": 120,
    }

    if normalized in {"no", "nope", "nah", "no reminder", "skip", "none", "dont remind me", "don't remind me"}:
        return result

    if normalized in {"yes", "yeah", "yep", "sure", "ok", "okay", "please"}:
        result["enabled"] = True
        result["offsets_minutes"] = [30]
        return result

    if any(w in normalized for w in ("yes", "sure", "remind", "timer", "alert", "notify")):
        result["enabled"] = True

    for match in re.finditer(
        r"(\d+)\s*(minute|minutes|min|mins|hour|hours|hr|hrs|day|days|week|weeks)\b",
        normalized,
    ):
        amount = int(match.group(1))
        unit = match.group(2)
        if unit.startswith("week"):
            minutes = amount * 10080
        elif unit.startswith("day"):
            minutes = amount * 1440
        elif unit.startswith("hour") or unit.startswith("hr"):
            minutes = amount * 60
        else:
            minutes = amount
        if minutes > 0 and minutes not in result["offsets_minutes"]:
            result["offsets_minutes"].append(minutes)

    word_map = {
        "fifteen minutes": 15,
        "thirty minutes": 30,
        "half an hour": 30,
        "one hour": 60,
        "an hour": 60,
        "two hours": 120,
        "one day": 1440,
        "a day": 1440,
        "two days": 2880,
        "one week": 10080,
        "a week": 10080,
    }
    for phrase, minutes in word_map.items():
        if phrase in normalized and minutes not in result["offsets_minutes"]:
            result["offsets_minutes"].append(minutes)

    periodic = re.search(
        r"(?:every|check every|periodic(?:ally)? every)\s+(\d+)\s*(minute|minutes|min|mins|hour|hours|hr|hrs)\b",
        normalized,
    )
    if periodic:
        amount = int(periodic.group(1))
        unit = periodic.group(2)
        result["periodic_every_minutes"] = amount * 60 if unit.startswith("hour") or unit.startswith("hr") else amount
        result["enabled"] = True

    if result["enabled"] and not result["offsets_minutes"] and not result["periodic_every_minutes"]:
        result["offsets_minutes"] = [30]

    return result
