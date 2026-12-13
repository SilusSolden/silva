"""Spoken ways to open Silva's 3D building planner."""

from __future__ import annotations

import re

from silva.commands.help_phrases import should_yield_to_feature_help

_PUNCT_RE = re.compile(r"[^\w\s]")
_SPACE_RE = re.compile(r"\s+")

_WAKE_PREFIXES = (
    "hey silva ",
    "ok silva ",
    "okay silva ",
    "yo silva ",
    "silva ",
    "please ",
    "can you ",
    "could you ",
    "would you ",
)

_EXACT = frozenset(
    {
        "open the planner",
        "open planner",
        "open the 3d planner",
        "open 3d planner",
        "open the 3d graph",
        "open 3d graph",
        "open the floor plan",
        "open floor plan",
        "open the blueprint",
        "open blueprint",
        "open the building planner",
        "open building planner",
        "show the planner",
        "show the 3d planner",
        "show the floor plan",
        "show the 3d graph",
        "start the planner",
        "launch the planner",
        "open my floor plan",
        "open my planner",
        "switch to 3d",
        "switch to 2d",
        "show 3d",
        "show 2d",
        "3d view",
        "2d view",
        "open 2d planner",
        "open the 2d planner",
        "open 2d floor plan",
        "map me a building",
        "map a building",
        "map the building",
        "draw me a house",
        "draw a floor plan",
        "layout a house",
        "lay out a house",
        "add a site",
        "show the lot",
        "add the geological layout",
        "add topographic layout",
        "draw a line",
        "draw line",
        "draw walls",
        "draw a wall",
        "start drawing",
        "let me draw",
        "draw on the plan",
        "draw a room",
        "draw room",
        "close the planner",
        "close planner",
        "close the 3d planner",
        "close the 2d planner",
        "close the floor plan",
        "close the blueprint",
        "exit the planner",
        "hide the planner",
        "close that planner",
    }
)

_MAP_RE = re.compile(
    r"\b("
    r"map (me )?(a |an |the |this )?.{0,40}?\b(building|house|home|cabin|shop|floor plan)|"
    r"draw (me )?(a |an |the )?.{0,40}?\b(house|building|floor plan)|"
    r"lay(?:out| out) (a |an |the )?.{0,40}?\b(house|building)|"
    r"make me (a |an )?.{0,40}?\b(house|building|floor plan)|"
    r"(build|map|draw|make).{0,60}\b(room|rooms|furniture|off[\s-]?grid|painter|planner)"
    r")\b",
    re.I,
)

_OPEN_RE = re.compile(
    r"\b(open|show|start|launch)\b.{0,28}\b("
    r"3d planner|3d graph|floor plan|building planner|building project|"
    r"blueprint(?: planner)?|planner"
    r")\b",
    re.I,
)


def _fold(text: str) -> str:
    normalized = (text or "").strip().lower().replace("'", "")
    normalized = _PUNCT_RE.sub(" ", normalized)
    normalized = _SPACE_RE.sub(" ", normalized).strip()
    changed = True
    while changed and normalized:
        changed = False
        for prefix in _WAKE_PREFIXES:
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix) :].strip()
                changed = True
                break
    return normalized


def match_planner_draw_tool(text: str) -> str | None:
    normalized = _fold(text)
    if normalized in {
        "draw a line",
        "draw line",
        "draw walls",
        "draw a wall",
        "start drawing",
        "let me draw",
        "draw on the plan",
    }:
        return "line"
    if normalized in {"draw a room", "draw room"}:
        return "room"
    return None


def is_planner_close_ask(text: str) -> bool:
    normalized = _fold(text)
    return normalized in {
        "close the planner",
        "close planner",
        "close the 3d planner",
        "close the 2d planner",
        "close the floor plan",
        "close the blueprint",
        "exit the planner",
        "hide the planner",
        "close that planner",
    }


def is_planner_type_box_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized:
        return False
    return bool(re.search(r"\b(open|show|bring up)\b", normalized)) and bool(
        re.search(r"\b(text box|popup|pop up|type box)\b", normalized)
    )


def screen_monitor_status_ask(text: str) -> bool:
    """They want to know if screen monitoring is closed, open, or not working."""
    normalized = _fold(text)
    if not normalized:
        return False
    named = bool(re.search(r"\b(?:screen monitoring|screen monitor)\b", normalized))
    state_word = bool(
        re.search(r"\b(?:closed|active|working|not working|running|open|on|off)\b", normalized)
    )
    if named and state_word and re.search(r"\b(?:is|are|was|still|or no|or not|right now)\b", normalized):
        return True
    if named and re.search(r"\bnot working\b", normalized):
        return True
    try:
        from silva.planner.screen_refs import screen_topic

        if not screen_topic():
            return False
    except Exception:
        return False
    if re.search(r"\b(?:is it|is this|is that)\b.{0,30}\b(?:closed|open|working|active|on|off)\b", normalized):
        return True
    return bool(
        re.search(r"\bnot working\b", normalized)
        and re.search(r"\b(?:it|this|that|monitoring|monitor|screen)\b", normalized)
    )


def screen_monitor_close_ask(text: str) -> bool:
    """Close screen monitoring. A bare 'close it' counts once that is the subject."""
    normalized = _fold(text)
    if not normalized:
        return False
    if re.search(r"\b(?:close|stop|shut)\b", normalized) and re.search(
        r"\b(?:screen monitoring|screen monitor|the monitoring)\b",
        normalized,
    ):
        return True
    try:
        from silva.planner.screen_refs import screen_topic

        if not screen_topic():
            return False
    except Exception:
        return False
    return bool(re.fullmatch(r"(?:please )?(?:close|shut) (?:it|that|this)(?: down| off)?", normalized))


def planner_screen_watch_action(text: str) -> str:
    """What the screen watcher should do: furniture, video, help, bugs, stop, or nothing."""
    normalized = _fold(text)
    if not normalized:
        return ""
    try:
        from silva.commands.measurement_phrases import is_monitor_look_phrase

        if is_monitor_look_phrase(text):
            return ""
    except Exception:
        pass
    try:
        from silva.commands.monitor_phrases import is_monitor_startup_phrase

        if is_monitor_startup_phrase(text):
            return ""
    except Exception:
        pass
    if screen_monitor_status_ask(text) or screen_monitor_close_ask(text):
        return ""
    stopping = bool(re.search(r"\b(stop|cancel|off|done)\b", normalized))
    watching = bool(re.search(r"\b(watch|watching|monitor)\b", normalized))
    screen = bool(re.search(r"\b(screen|screens|monitor|monitors)\b", normalized))
    video = bool(re.search(r"\b(video|videos|stream|streams|player)\b", normalized))
    if watching and video and not re.search(r"\b(pause|play|resume)\b", normalized):
        return "stop" if stopping else "video"
    if not watching or not screen:
        return ""
    if stopping:
        return "stop"
    if re.search(r"\b(bug|bugs|issue|issues|problem|problems|error|errors)\b", normalized):
        return "bugs"
    if re.search(r"\b(help|helping|talk|talking)\b", normalized):
        return "help"
    if re.search(r"\b(furniture|objects?|planner|pictures?|photos?)\b", normalized):
        return "furniture"
    return "help"


_LABEL_FIXES = (
    (re.compile(r"\bsexual sofas?\b"), "sectional sofa"),
    (re.compile(r"\bsection sofas?\b"), "sectional sofa"),
)


def _finish_label(raw: str) -> str:
    label = re.split(r"\b(?:but|though)\b", raw, maxsplit=1)[0]
    label = re.sub(r"\b(please|now|silva|silver|it is not|it's not|its not)\b", " ", label)
    for pattern, replacement in _LABEL_FIXES:
        label = pattern.sub(replacement, label)
    words = [word for word in label.split() if word]
    if not words or len(words) > 6:
        return ""
    if words in (["one"], ["it"], ["this"]):
        return "this"
    return " ".join(words)


def screen_watch_label(text: str) -> str:
    """The object name when the user points at the screen, such as 'these are king beds'."""
    normalized = _fold(text)
    if not normalized:
        return ""
    normalized = re.sub(r"^(?:i said|see this|look at this|look at that)\s+", "", normalized)
    supposed = re.search(r"\bsupposed to be\s+(?:a |an |the )?(.+)", normalized)
    if supposed:
        label = _finish_label(supposed.group(1))
        if label:
            return label
    match = re.search(
        r"\b(?:each of these are|these are|this is|that is|thats|it's|its|save this as|this one is)\s+"
        r"(?:a |an |the |some )?(.+)",
        normalized,
    )
    if match:
        label = _finish_label(match.group(1))
        if label:
            return label
    counted = re.search(r"\b(?:the\s+)?\d+\s+([a-z][a-z ]*)", normalized)
    if counted:
        label = _finish_label(counted.group(1))
        if label and catalog_for_label(label):
            return label
    return ""


def picture_folder_ask(text: str) -> bool:
    """The user wants to see the folder where the screen pictures were saved."""
    normalized = _fold(text)
    if not normalized or not re.search(r"\b(pictures?|photos?|images?)\b", normalized):
        return False
    if not re.search(r"\b(where|saved|save|folder|stored)\b", normalized):
        return False
    return bool(re.search(r"\b(where|show|open|saved|folder)\b", normalized))


def screenshot_ask(text: str) -> str:
    """A plain screenshot request. How-to questions stay with the visual guide."""
    normalized = _fold(text)
    if not normalized or re.search(r"\b(how to|how do i|step by step)\b", normalized):
        return ""
    if re.search(r"\b(screenshot|screen shot)\b", normalized) and re.search(
        r"\b(did you|have you|did it)\b", normalized
    ):
        return "confirm"
    if re.search(r"\b(screenshot|screen shot)\b", normalized):
        return "take"
    if re.search(r"\b(snap|capture)\b.{0,24}\b(screen|this)\b", normalized):
        return "take"
    return ""


def screen_problem(text: str) -> str:
    """The user is pointing at a planner object that does not match the screen."""
    normalized = _fold(text)
    if not re.search(r"\b(but it is not|but its not|does not match|doesnt match)\b", normalized):
        return ""
    if not re.search(r"\b(supposed to be|this is|that is|see this|screen)\b", normalized):
        return ""
    label = screen_watch_label(text) or "object"
    if label == "this":
        label = "object"
    return f"The {label} on the screen does not match the planner."


def planner_variety_ask(text: str) -> str:
    """'Is there a different types of computers' names the object to compare."""
    normalized = _fold(text)
    if not normalized:
        return ""
    match = re.search(r"\b(?:different|other)\s+(?:types?|kinds?)\s+of\s+([a-z]+)", normalized)
    if not match:
        return ""
    return match.group(1)


def bare_furniture_label(text: str) -> str:
    """A furniture name by itself, such as 'king beds', while the screen is being watched."""
    normalized = _fold(text)
    if not normalized or len(normalized.split()) > 4:
        return ""
    if re.search(r"\b(open|close|what|whats|how|why|when|watch|stop|play|weather|update)\b", normalized):
        return ""
    if not catalog_for_label(normalized):
        return ""
    return normalized


def catalog_for_label(label: str) -> str:
    """Match a spoken name to a planner object, including simple plurals."""
    from silva.planner.catalog import all_items

    words = [word[:-1] if word.endswith("s") and not word.endswith("ss") else word for word in label.lower().split()]
    spoken = " ".join(words)
    best = ""
    best_len = 0
    for item in all_items():
        names = {
            str(item.get("name") or "").lower(),
            str(item.get("id") or "").replace("_", " ").lower(),
        }
        for name in names:
            if name and name in spoken and len(name) > best_len:
                best = str(item.get("id") or "")
                best_len = len(name)
    return best


def is_planner_picture_count_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized:
        return False
    return bool(re.search(r"\bhow many\b", normalized) and re.search(r"\b(pictures?|photos?|images?)\b", normalized))


def personal_bug_message(text: str) -> str:
    normalized = _fold(text)
    if not normalized:
        return ""
    match = re.search(r"\b(?:save|log|remember|store)(?: this| a| the)? bug(?: report)?\b\s*(.*)", normalized)
    if not match:
        return ""
    return (match.group(1) or normalized).strip()


def is_planner_picture_ask(text: str) -> bool:
    """Ask to look up a picture for every planner object before the window opens."""
    normalized = _fold(text)
    if not normalized:
        return False
    if not re.search(r"\b(images?|pictures?|photos?)\b", normalized):
        return False
    if not re.search(r"\b(fill|update|look up|lookup|download|find|gather|get|add)\b", normalized):
        return False
    return bool(re.search(r"\b(all|every|each|objects?|planner|furniture)\b", normalized))


def is_planner_command(text: str) -> bool:
    if should_yield_to_feature_help(text):
        return False
    try:
        from silva.commands.monitor_phrases import is_monitor_startup_phrase

        if is_monitor_startup_phrase(text):
            return False
    except Exception:
        pass
    if screen_monitor_status_ask(text) or screen_monitor_close_ask(text):
        return True
    normalized = _fold(text)
    if not normalized:
        return False
    if is_planner_close_ask(text):
        return True
    if normalized in _EXACT:
        return True
    if match_planner_draw_tool(text):
        return True
    if is_planner_walk_ask(text):
        return True
    if match_planner_view(text):
        return True
    if is_planner_map_ask(text) or is_planner_build_ask(text):
        return True
    if is_planner_picture_ask(text):
        return True
    if is_planner_type_box_ask(text) or is_planner_picture_count_ask(text) or personal_bug_message(text):
        return True
    if screenshot_ask(text) or screen_problem(text) or planner_variety_ask(text) or picture_folder_ask(text):
        return True
    if planner_screen_watch_action(text):
        return True
    return bool(_OPEN_RE.search(normalized))


def is_planner_map_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized:
        return False
    if normalized in {"map me a building", "map a building", "draw me a house", "draw a floor plan"}:
        return True
    if is_planner_build_ask(text):
        return True
    return bool(_MAP_RE.search(normalized))


def is_planner_build_ask(text: str) -> bool:
    """A spoken build request, including before the planner window is open."""
    normalized = _fold(text)
    if not normalized:
        return False
    if not re.search(r"\b(build|building|upgrade)\b", normalized):
        return False
    return bool(re.search(r"\b(house|home|room|rooms|bedroom|bath|shower|cabin|planner|painter|place)\b", normalized))


def is_planner_site_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized:
        return False
    if normalized in {
        "add a site",
        "show the lot",
        "add the geological layout",
        "add topographic layout",
    }:
        return True
    return bool(re.search(r"\b(geological|topograph\w*|site layout|show the lot)\b", normalized))


def is_planner_sit_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized:
        return False
    return bool(re.search(r"\b(?:sit|sitting|sat)\b", normalized))


def is_planner_walk_ask(text: str) -> bool:
    normalized = _fold(text)
    if not normalized or is_planner_sit_ask(text):
        return False
    if not re.search(r"\b(?:walk around|walk through|start walking|walk mode)\b", normalized):
        return False
    return bool(re.search(r"\b(?:planner|plan|house|room|model|floor|3d|2d)\b", normalized))


def match_planner_view(text: str) -> str | None:
    normalized = _fold(text)
    if not normalized:
        return None
    has_2d = bool(re.search(r"\b2d\b", normalized))
    has_3d = bool(re.search(r"\b3d\b", normalized))
    if has_2d == has_3d:
        return None
    contextual = any(
        token in normalized
        for token in (
            "planner",
            "floor plan",
            "graph",
            "view",
            "switch",
            "show",
            "open",
            "mode",
            "blueprint",
        )
    )
    if not contextual:
        return None
    return "2d" if has_2d else "3d"
