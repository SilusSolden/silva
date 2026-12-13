"""Appointments, calendar storage, and reminder timers."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta

from silva.config import CONFIG_DIR
from silva.logger import log_info

APPOINTMENTS_FILE = CONFIG_DIR / "appointments.json"

WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def _now() -> datetime:
    return datetime.now().replace(second=0, microsecond=0)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    return re.sub(r"\s+", " ", text)


def _load() -> list[dict]:
    if not APPOINTMENTS_FILE.exists():
        return []
    try:
        data = json.loads(APPOINTMENTS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return []


def _save(items: list[dict]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    APPOINTMENTS_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def parse_clock_time(text: str) -> tuple[int, int] | None:
    """Hour and minute from phrases like 8 am, at 7:30 pm, noon."""
    return _parse_time(text)


_TIME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bat\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>am|pm|a m|p m)?\b"
    ),
    re.compile(
        r"\b(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?P<meridiem>am|pm|a m|p m)?\b"
    ),
    re.compile(r"\b(?P<hour>\d{1,2})\s*(?P<meridiem>am|pm|a m|p m)\b"),
)


def _parse_time(text: str) -> tuple[int, int] | None:
    """Clock time. A bare hour from 1 to 7 is treated as afternoon."""
    text = _normalize(text)
    match = None
    for pattern in _TIME_PATTERNS:
        match = pattern.search(text)
        if match:
            break
    if match is None:
        if re.search(r"\bnoon\b", text):
            return 12, 0
        if re.search(r"\bmidnight\b", text):
            return 0, 0
        return None
    hour = int(match.group("hour"))
    minute_text = match.groupdict().get("minute") or "0"
    minute = int(minute_text or 0)
    meridiem = (match.group("meridiem") or "").replace(" ", "")
    if not meridiem and 1 <= hour <= 7:
        hour += 12
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _next_weekday(target_weekday: int, now: datetime) -> datetime:
    days = (target_weekday - now.weekday()) % 7
    if days == 0:
        days = 7
    return now + timedelta(days=days)


def parse_datetime_from_text(text: str, *, now: datetime | None = None) -> datetime | None:
    """Best-effort parse of date/time phrases inside appointment speech."""
    now = now or _now()
    raw = text.strip()
    normalized = _normalize(raw)
    if not normalized:
        return None

    relative = re.search(r"\bin (\d+) (minute|minutes|min|hour|hours|hr|day|days)\b", normalized)
    if relative:
        amount = int(relative.group(1))
        unit = relative.group(2)
        if unit.startswith("hour") or unit == "hr":
            return now + timedelta(hours=amount)
        if unit.startswith("day"):
            return now + timedelta(days=amount)
        return now + timedelta(minutes=amount)

    hour_minute = _parse_time(normalized)
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)

    if "tomorrow" in normalized:
        base = base + timedelta(days=1)
    elif re.search(r"\b(this day|that day|selected day)\b", normalized):
        picked = _selected_calendar_day()
        if picked is not None:
            base = datetime(picked.year, picked.month, picked.day)
    elif "today" in normalized:
        pass
    else:
        next_day = re.search(r"next (monday|tuesday|wednesday|thursday|friday|saturday|sunday)", normalized)
        if next_day:
            base = _next_weekday(WEEKDAYS[next_day.group(1)], now)
        else:
            weekday = re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", normalized)
            if weekday:
                target = WEEKDAYS[weekday.group(1)]
                delta = (target - now.weekday()) % 7
                base = base + timedelta(days=delta)

    numeric_date = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", normalized)
    if numeric_date:
        month = int(numeric_date.group(1))
        day = int(numeric_date.group(2))
        year = int(numeric_date.group(3)) if numeric_date.group(3) else now.year
        if year < 100:
            year += 2000
        try:
            base = datetime(year, month, day)
        except ValueError:
            return None

    month_date = re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)"
        r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?",
        normalized,
    )
    if month_date:
        month_names = [
            "january", "february", "march", "april", "may", "june",
            "july", "august", "september", "october", "november", "december",
        ]
        month = month_names.index(month_date.group(1)) + 1
        day = int(month_date.group(2))
        year = int(month_date.group(3)) if month_date.group(3) else now.year
        try:
            base = datetime(year, month, day)
        except ValueError:
            return None

    if hour_minute is None:
        return None
    hour, minute = hour_minute
    when = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    named_day = bool(
        numeric_date
        or month_date
        or re.search(
            r"\b(today|tomorrow|this day|that day|selected day|"
            r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
            normalized,
        )
    )
    if when <= now and not named_day:
        when += timedelta(days=1)
    return when


def _selected_calendar_day():
    """Date highlighted in the open calendar, if that window is up."""
    try:
        from silva.gui.calendar_popup import selected_calendar_date
    except Exception:
        return None
    try:
        return selected_calendar_date()
    except Exception:
        return None


def split_title_and_when(text: str) -> tuple[str, datetime | None]:
    """Separate appointment title from embedded date/time phrase."""
    normalized = _normalize(text)
    when = parse_datetime_from_text(text)
    title = text.strip()

    strip_patterns = [
        r"\bin (\d+) (minute|minutes|min|hour|hours|hr|day|days)\b",
        r"\btomorrow\b",
        r"\btoday\b",
        r"\bthis day\b",
        r"\bthat day\b",
        r"\bselected day\b",
        r"\bnext (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b",
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(?:st|nd|rd|th)?(?:\s+\d{4})?\b",
        r"\bat \d{1,2}(?::\d{2})?\s*(?:am|pm|a m|p m)?\b",
        r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a m|p m)\b",
        r"\bnoon\b",
        r"\bmidnight\b",
        r"\bremind me\b.*",
        r"\b(\d+|thirty|fifteen|one|two)\s*(minute|minutes|min|hour|hours|hr)\b.*",
        r"\bevery (\d+) (minute|minutes|min|hour|hours|hr)\b.*",
    ]
    cleaned = normalized
    for pattern in strip_patterns:
        cleaned = re.sub(pattern, " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    cleaned = re.sub(r"^(?:for|because|about|to|on|at)\s+", "", cleaned)
    cleaned = re.sub(r"^(?:a|an|the)\s+", "", cleaned)
    cleaned = re.sub(r"\s+(?:and|plus)$", "", cleaned).strip(" ,.-")
    if cleaned:
        title = cleaned
    elif when is not None:
        title = "Appointment"
    return title.title() if title else "Appointment", when


def _format_when(when: datetime) -> str:
    return when.strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")


def create_appointment(
    user_id: str,
    *,
    title: str,
    when: datetime,
    reminder: dict | None = None,
) -> dict:
    items = _load()
    entry = {
        "id": uuid.uuid4().hex[:10],
        "user_id": user_id,
        "title": title.strip() or "Appointment",
        "when": when.isoformat(timespec="minutes"),
        "created_at": _now().isoformat(timespec="seconds"),
        "completed": False,
        "reminder": reminder
        or {
            "enabled": False,
            "offsets_minutes": [],
            "periodic_every_minutes": None,
            "periodic_start_minutes_before": 120,
            "notified_keys": [],
        },
    }
    items.append(entry)
    _save(items)
    log_info(f"Appointment created: {entry['title']} at {entry['when']}")
    return entry


def reminders_spec(
    offsets: list | None,
    *,
    enabled: bool | None = None,
    notified_keys: list | None = None,
    periodic_every_minutes: int | None = None,
    periodic_start_minutes_before: int = 120,
) -> dict:
    """Build a reminder with one timer per lead time. 0 is not stored; it means at the event."""
    cleaned: list[int] = []
    for item in offsets or []:
        try:
            minutes = int(item)
        except (TypeError, ValueError):
            continue
        if minutes > 0 and minutes not in cleaned:
            cleaned.append(minutes)
    cleaned.sort(reverse=True)
    if enabled is None:
        enabled = bool(cleaned)
    keys: list[str] = []
    for key in notified_keys or []:
        text = str(key)
        if text and text not in keys:
            keys.append(text)
    keys.sort()
    return {
        "enabled": bool(enabled),
        "offsets_minutes": cleaned,
        "periodic_every_minutes": periodic_every_minutes,
        "periodic_start_minutes_before": int(periodic_start_minutes_before or 120),
        "notified_keys": keys,
    }


def reminder_spec(offset_minutes: int | None) -> dict:
    """Build a reminder. None is off, 0 is at the event time, otherwise minutes before."""
    if offset_minutes is None:
        return reminders_spec([], enabled=False)
    if int(offset_minutes) <= 0:
        return reminders_spec([], enabled=True)
    return reminders_spec([int(offset_minutes)], enabled=True)


def calendar_entries(user_id: str, start: datetime, end: datetime) -> list[dict]:
    """Saved appointments plus holidays that fall in the same span."""
    from silva.commands.holidays import holidays_between

    rows = appointments_between(user_id, start, end)
    rows.extend(holidays_between(start, end))
    rows.sort(key=lambda item: (item.get("when", ""), item.get("title", "")))
    return rows


def appointments_between(user_id: str, start: datetime, end: datetime) -> list[dict]:
    """Non-cancelled appointments in [start, end)."""
    results = []
    for item in _load():
        if item.get("user_id") != user_id or item.get("completed"):
            continue
        try:
            when = datetime.fromisoformat(item["when"])
        except (KeyError, TypeError, ValueError):
            continue
        if start <= when < end:
            results.append(item)
    results.sort(key=lambda row: row["when"])
    return results


def update_appointment(
    user_id: str,
    appointment_id: str,
    *,
    title: str,
    when: datetime,
    reminder: dict | None = None,
) -> dict | None:
    items = _load()
    for item in items:
        if item.get("user_id") != user_id or item.get("id") != appointment_id:
            continue
        if item.get("completed"):
            return None
        new_when = when.isoformat(timespec="minutes")
        same_when = item.get("when") == new_when
        item["title"] = title.strip() or "Appointment"
        item["when"] = new_when
        fresh = dict(reminder if reminder is not None else reminder_spec(None))
        old_reminder = item.get("reminder") or {}
        fresh["notified_keys"] = _kept_notified_keys(old_reminder, fresh) if same_when else []
        item["reminder"] = fresh
        _save(items)
        log_info(f"Appointment updated: {item['title']} at {item['when']}")
        return item
    return None


def remove_appointment(user_id: str, appointment_id: str) -> bool:
    items = _load()
    for item in items:
        if item.get("user_id") != user_id or item.get("id") != appointment_id:
            continue
        if item.get("completed"):
            return False
        item["completed"] = True
        item["cancelled_at"] = _now().isoformat(timespec="seconds")
        _save(items)
        log_info(f"Appointment removed: {item.get('title', '')}")
        return True
    return False


def list_appointments(user_id: str, *, include_past: bool = False) -> list[dict]:
    now = _now()
    results = []
    for item in _load():
        if item.get("user_id") != user_id or item.get("completed"):
            continue
        when = datetime.fromisoformat(item["when"])
        if not include_past and when < now:
            continue
        results.append(item)
    results.sort(key=lambda row: row["when"])
    return results


def cancel_appointment(user_id: str, query: str) -> bool:
    query = _normalize(query)
    items = _load()
    for item in items:
        if item.get("user_id") != user_id or item.get("completed"):
            continue
        title = _normalize(item.get("title", ""))
        if query in title or title in query or query in item.get("id", ""):
            item["completed"] = True
            item["cancelled_at"] = _now().isoformat(timespec="seconds")
            _save(items)
            return True
    if items:
        upcoming = list_appointments(user_id)
        if len(upcoming) == 1:
            upcoming[0]["completed"] = True
            upcoming[0]["cancelled_at"] = _now().isoformat(timespec="seconds")
            _save(items)
            return True
    return False


def complete_appointment(user_id: str, query: str) -> bool:
    return cancel_appointment(user_id, query)


def _agenda_line(item: dict) -> str:
    when = datetime.fromisoformat(item["when"])
    title = str(item.get("title") or "Appointment")
    if item.get("holiday") or item.get("all_day"):
        return f"{when.strftime('%B')} {when.day}, {title}."
    return f"{_format_when(when)}, {title}."


def format_calendar_agenda(user_id: str, scope: str = "upcoming") -> str:
    """Read saved events and holidays for the span the person asked about."""
    now = _now()
    today = datetime(now.year, now.month, now.day)
    scope = scope or "upcoming"
    personal_only = False
    if scope == "today":
        start, end, label = today, today + timedelta(days=1), "today"
    elif scope == "week":
        start, end, label = today, today + timedelta(days=7), "this week"
    elif scope == "next_month":
        month = now.month + 1
        year = now.year + (1 if month == 13 else 0)
        month = 1 if month == 13 else month
        start = datetime(year, month, 1)
        end = datetime(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
        label = start.strftime("%B")
    elif scope == "month":
        start = datetime(now.year, now.month, 1)
        end = datetime(now.year + (1 if now.month == 12 else 0), 1 if now.month == 12 else now.month + 1, 1)
        label = start.strftime("%B")
    elif scope == "holidays":
        start = today
        try:
            end = today.replace(year=today.year + 1)
        except ValueError:
            end = today.replace(year=today.year + 1, day=28)
        label = "the next year"
    else:
        start = today
        month = now.month + 2
        year = now.year + (1 if month > 12 else 0)
        month = month - 12 if month > 12 else month
        end = datetime(year, month, 1)
        label = "coming up"
        personal_only = False
    rows = calendar_entries(user_id, start, end)
    if scope == "holidays":
        rows = [row for row in rows if row.get("holiday")]
    elif scope == "upcoming":
        later = [
            row for row in list_appointments(user_id)
            if row.get("when", "") >= end.isoformat(timespec="minutes")
        ]
        rows.extend(later)
        rows.sort(key=lambda item: (item.get("when", ""), item.get("title", "")))
    if personal_only:
        rows = [row for row in rows if not row.get("holiday")]
    if not rows:
        return f"Nothing is on the calendar for {label}."
    lines = [f"Here is what is on the calendar for {label}:"]
    for item in rows[:24]:
        lines.append(_agenda_line(item))
    if len(rows) > 24:
        lines.append(f"And {len(rows) - 24} more.")
    return " ".join(lines)


def format_appointment_list(user_id: str) -> str:
    return format_calendar_agenda(user_id, "upcoming")


_START_GRACE = timedelta(minutes=10)


def _lead_text(minutes: int) -> str:
    minutes = max(0, int(minutes))
    if minutes % 10080 == 0 and minutes:
        weeks = minutes // 10080
        return "1 week" if weeks == 1 else f"{weeks} weeks"
    if minutes % 1440 == 0 and minutes:
        days = minutes // 1440
        return "1 day" if days == 1 else f"{days} days"
    if minutes % 60 == 0 and minutes:
        hours = minutes // 60
        return "1 hour" if hours == 1 else f"{hours} hours"
    if minutes == 1:
        return "1 minute"
    return f"{minutes} minutes"


def _kept_notified_keys(old: dict, fresh: dict) -> list[str]:
    """Keep keys for timers that are still on this same event, so a save does not repeat them."""
    offsets: set[int] = set()
    for item in fresh.get("offsets_minutes") or []:
        try:
            minutes = int(item)
        except (TypeError, ValueError):
            continue
        if minutes > 0:
            offsets.add(minutes)
    kept: list[str] = []
    for key in old.get("notified_keys") or []:
        text = str(key)
        if text == "due" and fresh.get("enabled"):
            kept.append(text)
        elif text.startswith("offset:"):
            try:
                offset = int(text.split(":", 1)[1])
            except (TypeError, ValueError):
                continue
            if offset in offsets:
                kept.append(text)
        elif text.startswith("periodic:") and fresh.get("periodic_every_minutes"):
            kept.append(text)
    return sorted(set(kept))


def _blank_if_unused(reminder: dict) -> bool:
    return not (
        reminder.get("enabled")
        or reminder.get("offsets_minutes")
        or reminder.get("notified_keys")
        or reminder.get("periodic_every_minutes")
    )


def _scan_reminder(item: dict, now: datetime, *, deliver: bool) -> tuple[list[str], int]:
    """Speak a timer that is due, then drop any timer whose time has already passed.

    Returns the messages to speak and how many timers were removed.
    A timer that is due but not yet spoken stays put when deliver is false,
    so a restart during sleep can still say it once Silva is awake.
    """
    reminder = item.get("reminder") or {}
    if item.get("completed"):
        if _blank_if_unused(reminder):
            return [], 0
        item["reminder"] = reminders_spec([], enabled=False)
        return [], 1

    try:
        when = datetime.fromisoformat(item["when"])
    except (KeyError, TypeError, ValueError):
        return [], 0

    if _blank_if_unused(reminder):
        return [], 0

    title = item.get("title") or "your appointment"
    notified = {str(key) for key in (reminder.get("notified_keys") or [])}
    messages: list[str] = []
    removed = 0
    kept: list[int] = []
    seen: set[int] = set()
    for raw in reminder.get("offsets_minutes") or []:
        try:
            offset = int(raw)
        except (TypeError, ValueError):
            removed += 1
            continue
        if offset <= 0 or offset in seen:
            removed += 1
            continue
        seen.add(offset)
        trigger = when - timedelta(minutes=offset)
        key = f"offset:{offset}"
        if now < trigger:
            kept.append(offset)
            continue
        already = key in notified
        if already or now >= when:
            notified.discard(key)
            removed += 1
            continue
        if not deliver:
            kept.append(offset)
            continue
        remaining = max(0, int((when - now).total_seconds() // 60))
        when_text = "now" if remaining <= 0 else f"in {_lead_text(remaining)}"
        messages.append(f"Reminder: {title} is {when_text}, at {_format_when(when)}.")
        notified.discard(key)
        removed += 1

    periodic = reminder.get("periodic_every_minutes")
    try:
        every = int(periodic) if periodic else 0
    except (TypeError, ValueError):
        every = 0
    periodic_keys = {key for key in notified if key.startswith("periodic:")}
    if every > 0 and now < when:
        start_before = int(reminder.get("periodic_start_minutes_before") or 120)
        start = when - timedelta(minutes=start_before)
        if deliver and now >= start:
            elapsed = int((now - start).total_seconds() // 60)
            slot = elapsed - (elapsed % every)
            key = f"periodic:{slot}"
            if key not in notified:
                remaining = int((when - now).total_seconds() // 60)
                if remaining > 0:
                    messages.append(
                        f"Scheduled check-in: {title} is in about {remaining} minutes."
                    )
                periodic_keys.add(key)
        if len(periodic_keys) > 1:
            latest = max(periodic_keys)
            removed += len(periodic_keys) - 1
            periodic_keys = {latest}
    elif every > 0 or periodic_keys:
        removed += max(1, len(periodic_keys))
        every = 0
        periodic_keys = set()

    original_notified = {str(key) for key in (reminder.get("notified_keys") or [])}
    hold_due = False
    if reminder.get("enabled"):
        if now < when:
            hold_due = True
        else:
            already = "due" in original_notified
            missed = now >= when + _START_GRACE
            if not already and not missed and deliver:
                messages.append(f"It's time for {title}.")
                removed += 1
            elif not already and not missed and not deliver:
                hold_due = True
            else:
                removed += 1

    enabled = bool(kept or every or hold_due)
    fresh = reminders_spec(
        kept,
        enabled=enabled,
        notified_keys=sorted(periodic_keys) if every else [],
        periodic_every_minutes=every or None,
        periodic_start_minutes_before=int(reminder.get("periodic_start_minutes_before") or 120),
    )
    previous = reminders_spec(
        reminder.get("offsets_minutes"),
        enabled=bool(reminder.get("enabled")),
        notified_keys=reminder.get("notified_keys"),
        periodic_every_minutes=reminder.get("periodic_every_minutes"),
        periodic_start_minutes_before=int(reminder.get("periodic_start_minutes_before") or 120),
    )
    if fresh != previous or messages or removed:
        item["reminder"] = fresh
        return messages, removed
    return messages, 0


def check_due_reminders(user_id: str, *, deliver: bool = True) -> list[str]:
    """Return reminders to speak. Elapsed timers are deleted so they do not pile up."""
    now = _now()
    items = _load()
    messages: list[str] = []
    removed = 0
    changed = False
    for item in items:
        if item.get("user_id") != user_id:
            continue
        due, dropped = _scan_reminder(item, now, deliver=deliver)
        if due:
            messages.extend(due)
            changed = True
        if dropped:
            removed += dropped
            changed = True
    if changed:
        _save(items)
        if removed:
            log_info(f"Cleared {removed} elapsed calendar reminder(s).")
    check_due_reminders.changed = changed
    return messages


def deliver_appointment_reminders(assistant) -> None:
    """Silent cleanup plus any reminder that is due. Safe to call on every background pass."""
    try:
        if assistant._scheduled_alerts_paused():
            return
    except Exception:
        return
    from silva.users.features import FEATURE_APPOINTMENTS, feature_allowed
    from silva.users.manager import get_active_user

    user = get_active_user()
    user_id = user.get("id", "guest")
    asleep = bool(getattr(assistant, "_asleep", False))
    speak = feature_allowed(user, FEATURE_APPOINTMENTS) and not asleep
    messages = check_due_reminders(user_id, deliver=speak)
    if not getattr(check_due_reminders, "changed", False) and not messages:
        return
    try:
        from silva.gui.calendar_popup import refresh_calendar_popup

        refresh_calendar_popup(user_id)
    except Exception:
        pass
    if not speak:
        return
    for message in messages:
        try:
            assistant.say(message, interruptible=False)
        except Exception:
            pass
        try:
            from silva.gui.calendar_popup import show_calendar_reminder

            show_calendar_reminder(message)
        except Exception:
            pass


def set_reminder(user_id: str, appointment_id: str, reminder: dict) -> bool:
    items = _load()
    for item in items:
        if item.get("user_id") == user_id and item.get("id") == appointment_id:
            fresh = reminders_spec(
                reminder.get("offsets_minutes"),
                enabled=bool(reminder.get("enabled")),
                periodic_every_minutes=reminder.get("periodic_every_minutes"),
                periodic_start_minutes_before=int(
                    reminder.get("periodic_start_minutes_before") or 120
                ),
            )
            fresh["notified_keys"] = _kept_notified_keys(item.get("reminder") or {}, fresh)
            item["reminder"] = fresh
            _save(items)
            return True
    return False
