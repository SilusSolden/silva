"""US holidays for any year, including years that have not happened yet."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

# Short facts Silva can say. Names match holidays_for_year.
HOLIDAY_ABOUT: dict[str, str] = {
    "New Year's Day": "It opens the year, with people resting, making wishes, and starting fresh.",
    "Martin Luther King Jr. Day": "It honors Martin Luther King Jr. and the work for civil rights and fair treatment.",
    "Groundhog Day": "A groundhog's shadow is the old folk sign for how much winter is left.",
    "Valentine's Day": "People show love with notes, flowers, and time spent with someone they care about.",
    "Presidents Day": "It remembers the presidents, especially Washington and Lincoln.",
    "Mardi Gras": "It is the last celebration before Lent, with parades, music, and rich food.",
    "Ash Wednesday": "It begins Lent, the quiet weeks many Christians keep before Easter.",
    "St. Patrick's Day": "It honors Saint Patrick, and people wear green and gather with friends.",
    "April Fools' Day": "It is the day for harmless jokes and playful tricks.",
    "Palm Sunday": "It recalls the welcome given to Jesus as he entered Jerusalem before Easter.",
    "Good Friday": "It marks the crucifixion of Jesus, a solemn day in the Christian year.",
    "Easter": "It celebrates the resurrection of Jesus, and many families share a meal and eggs.",
    "Tax Day": "It is the usual deadline for filing a federal income tax return in the United States.",
    "Earth Day": "It is a day for looking after the land, water, and air we share.",
    "Cinco de Mayo": "It marks the Mexican victory at Puebla, and many people celebrate Mexican culture.",
    "Mother's Day": "It is a day to thank mothers and the people who mother us.",
    "Memorial Day": "It remembers the men and women who died while serving in the military.",
    "Flag Day": "It marks the adoption of the United States flag.",
    "Juneteenth": "It marks June 19, 1865, when freedom reached enslaved people in Galveston, Texas.",
    "Father's Day": "It is a day to thank fathers and the people who father us.",
    "Independence Day": "It marks the Declaration of Independence, with gatherings, cookouts, and fireworks.",
    "Labor Day": "It honors workers and usually brings a long weekend at the end of summer.",
    "Columbus Day": "It marks Columbus's 1492 voyage. Many places also keep this Monday as Indigenous Peoples' Day.",
    "Indigenous Peoples' Day": "It honors Native peoples, their history, and the land they have cared for.",
    "Halloween": "It is the evening for costumes, carved pumpkins, and neighbors sharing candy.",
    "Election Day": "It is the day Americans vote for many public offices.",
    "Veterans Day": "It thanks everyone who has served in the United States military.",
    "Thanksgiving": "It is a harvest feast day for gratitude, family, and a shared meal.",
    "Black Friday": "It is the busy shopping day after Thanksgiving.",
    "Cyber Monday": "It is the online shopping day that follows Thanksgiving weekend.",
    "Christmas Eve": "It is the evening before Christmas, often kept with a meal, church, or quiet at home.",
    "Christmas Day": "It celebrates the birth of Jesus, and people gather, share gifts, and make the day feel special.",
    "Kwanzaa": "It honors African heritage, community, and seven principles, beginning the day after Christmas.",
    "New Year's Eve": "It is the last evening of the year, kept with friends, reflection, and a countdown.",
}

_ALIASES: tuple[tuple[str, str], ...] = tuple(
    sorted(
        (
            ("new year's eve", "New Year's Eve"),
            ("new years eve", "New Year's Eve"),
            ("new year's day", "New Year's Day"),
            ("new years day", "New Year's Day"),
            ("new year", "New Year's Day"),
            ("mlk day", "Martin Luther King Jr. Day"),
            ("martin luther king", "Martin Luther King Jr. Day"),
            ("groundhog day", "Groundhog Day"),
            ("valentine's day", "Valentine's Day"),
            ("valentines day", "Valentine's Day"),
            ("valentine", "Valentine's Day"),
            ("presidents day", "Presidents Day"),
            ("presidents' day", "Presidents Day"),
            ("mardi gras", "Mardi Gras"),
            ("ash wednesday", "Ash Wednesday"),
            ("st patrick's day", "St. Patrick's Day"),
            ("st patricks day", "St. Patrick's Day"),
            ("saint patrick", "St. Patrick's Day"),
            ("april fools", "April Fools' Day"),
            ("palm sunday", "Palm Sunday"),
            ("good friday", "Good Friday"),
            ("easter", "Easter"),
            ("tax day", "Tax Day"),
            ("earth day", "Earth Day"),
            ("cinco de mayo", "Cinco de Mayo"),
            ("mother's day", "Mother's Day"),
            ("mothers day", "Mother's Day"),
            ("memorial day", "Memorial Day"),
            ("flag day", "Flag Day"),
            ("juneteenth", "Juneteenth"),
            ("father's day", "Father's Day"),
            ("fathers day", "Father's Day"),
            ("independence day", "Independence Day"),
            ("fourth of july", "Independence Day"),
            ("4th of july", "Independence Day"),
            ("july 4th", "Independence Day"),
            ("july 4", "Independence Day"),
            ("labor day", "Labor Day"),
            ("indigenous peoples day", "Indigenous Peoples' Day"),
            ("indigenous people's day", "Indigenous Peoples' Day"),
            ("columbus day", "Columbus Day"),
            ("halloween", "Halloween"),
            ("election day", "Election Day"),
            ("veterans day", "Veterans Day"),
            ("thanksgiving", "Thanksgiving"),
            ("black friday", "Black Friday"),
            ("cyber monday", "Cyber Monday"),
            ("christmas eve", "Christmas Eve"),
            ("christmas", "Christmas Day"),
            ("xmas", "Christmas Day"),
            ("kwanzaa", "Kwanzaa"),
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return first + timedelta(days=delta + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        cursor = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        cursor = date(year, month + 1, 1) - timedelta(days=1)
    return cursor - timedelta(days=(cursor.weekday() - weekday) % 7)


def easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday for any year."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _tax_day(year: int) -> date:
    day = date(year, 4, 15)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def holidays_for_year(year: int) -> list[tuple[date, str]]:
    """Federal holidays and the other days a normal US calendar marks."""
    easter = easter_sunday(year)
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    columbus = _nth_weekday(year, 10, 0, 2)
    fixed = [
        (date(year, 1, 1), "New Year's Day", True),
        (_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day", False),
        (date(year, 2, 2), "Groundhog Day", False),
        (date(year, 2, 14), "Valentine's Day", False),
        (_nth_weekday(year, 2, 0, 3), "Presidents Day", False),
        (easter - timedelta(days=47), "Mardi Gras", False),
        (easter - timedelta(days=46), "Ash Wednesday", False),
        (date(year, 3, 17), "St. Patrick's Day", False),
        (date(year, 4, 1), "April Fools' Day", False),
        (easter - timedelta(days=7), "Palm Sunday", False),
        (easter - timedelta(days=2), "Good Friday", False),
        (easter, "Easter", False),
        (_tax_day(year), "Tax Day", False),
        (date(year, 4, 22), "Earth Day", False),
        (date(year, 5, 5), "Cinco de Mayo", False),
        (_nth_weekday(year, 5, 6, 2), "Mother's Day", False),
        (_last_weekday(year, 5, 0), "Memorial Day", False),
        (date(year, 6, 14), "Flag Day", False),
        (date(year, 6, 19), "Juneteenth", True),
        (_nth_weekday(year, 6, 6, 3), "Father's Day", False),
        (date(year, 7, 4), "Independence Day", True),
        (_nth_weekday(year, 9, 0, 1), "Labor Day", False),
        (columbus, "Columbus Day", False),
        (columbus, "Indigenous Peoples' Day", False),
        (date(year, 10, 31), "Halloween", False),
        (_nth_weekday(year, 11, 0, 1) + timedelta(days=1), "Election Day", False),
        (date(year, 11, 11), "Veterans Day", True),
        (thanksgiving, "Thanksgiving", False),
        (thanksgiving + timedelta(days=1), "Black Friday", False),
        (thanksgiving + timedelta(days=4), "Cyber Monday", False),
        (date(year, 12, 24), "Christmas Eve", False),
        (date(year, 12, 25), "Christmas Day", True),
        (date(year, 12, 26), "Kwanzaa", False),
        (date(year, 12, 31), "New Year's Eve", False),
    ]
    marked: list[tuple[date, str]] = []
    seen: set[tuple[date, str]] = set()
    for day, name, shifts in fixed:
        _add(marked, seen, day, name)
        if shifts:
            observed = _observed(day)
            if observed != day:
                _add(marked, seen, observed, f"{name} observed")
    marked.sort(key=lambda item: (item[0], item[1]))
    return marked


def _add(marked: list[tuple[date, str]], seen: set[tuple[date, str]], day: date, name: str) -> None:
    key = (day, name)
    if key in seen:
        return
    seen.add(key)
    marked.append(key)


def holidays_between(start: datetime, end: datetime) -> list[dict]:
    """Holiday entries shaped like appointments, for any span of years."""
    if end <= start:
        return []
    rows: list[dict] = []
    for year in range(start.year, end.year + 1):
        for day, name in holidays_for_year(year):
            when = datetime(day.year, day.month, day.day)
            if start <= when < end:
                rows.append(
                    {
                        "id": f"holiday:{day.isoformat()}:{name}",
                        "title": name,
                        "when": when.isoformat(timespec="minutes"),
                        "holiday": True,
                        "all_day": True,
                        "completed": False,
                        "reminder": {"enabled": False, "offsets_minutes": []},
                    }
                )
    rows.sort(key=lambda item: (item["when"], item["title"]))
    return rows


def holiday_named_in(text: str) -> str | None:
    """The holiday a sentence is about. Longer names win, so Christmas Eve stays itself."""
    padded = f" {re.sub(r'[^a-z0-9]+', ' ', (text or '').lower())} "
    for alias, name in _ALIASES:
        if f" {alias} " in padded:
            return name
    return None


def next_holiday_date(name: str, today: date | None = None) -> date | None:
    today = today or date.today()
    for year in (today.year, today.year + 1):
        for day, label in holidays_for_year(year):
            if label == name and day >= today:
                return day
    return None


def holiday_when_phrase(name: str, today: date | None = None) -> str:
    day = next_holiday_date(name, today)
    if day is None:
        return name
    today = today or date.today()
    pretty = f"{day.strftime('%B')} {day.day}"
    if day == today:
        return f"{pretty}, which is today"
    gap = (day - today).days
    if gap == 1:
        return f"{pretty}, which is tomorrow"
    if gap < 60:
        return f"{pretty}, which is in {gap} days"
    return pretty


def holiday_reply(text: str, name: str, today: date | None = None, *, feeling: str = "calm") -> str:
    """Feelings stay feelings. The meaning is spoken only when they ask what it is."""
    about = HOLIDAY_ABOUT.get(name, "It is one of the days a US calendar keeps.")
    when = holiday_when_phrase(name, today)
    lowered = (text or "").lower()
    asking_about = bool(
        re.search(r"\b(?:what is|what's|whats|tell me about|information|info on|meaning of|why do we)\b", lowered)
    )
    asking_when = bool(re.search(r"\b(?:when is|what day|what date|how soon|how long)\b", lowered))
    if asking_about:
        return f"{name} is {when}. {about}"
    if asking_when:
        return f"{name} is {when}."
    mood = (feeling or "calm").strip().lower()
    lines = {
        "excited": f"Yes. I am looking forward to {name}. It feels warm to me.",
        "happy": f"Yes. {name} sits well with me.",
        "hopeful": f"A little. There is room ahead of {name}.",
        "calm": f"Yes. {name} is something to look toward.",
        "gentle": f"Yes. {name} can stay quiet and close.",
        "tired": f"{name} is there. I'm moving slow.",
        "gloomy": f"{name} is not lifting the day.",
        "sad": f"{name} feels heavy from here.",
        "depressed": f"{name} is out there. The day feels flat.",
        "shy": f"A little. {name} makes me quiet.",
        "skittish": f"Sort of. {name} makes me jump.",
        "sassy": f"Oh, {name}? A bit.",
        "mad": f"{name}. Fine.",
        "mean": f"{name}. Fine.",
    }
    return lines.get(mood, lines["calm"])
