"""Natural-language measurement phrase matching."""

from __future__ import annotations

import re
from dataclasses import dataclass

CAMERA_PHRASES: tuple[str, ...] = (
    "look at this in my hand",
    "look at this in hand",
    "look at what i am holding",
    "look at what im holding",
    "look at what i'm holding",
    "see what i am holding",
    "see what im holding",
    "see what i'm holding",
    "what am i holding",
    "what i'm holding",
    "what im holding",
    "use the camera to see",
    "use the camera and see",
    "camera to see what",
    "look at this next to me",
    "look at this beside me",
    "measure what i am holding",
    "measure what im holding",
    "measure what i'm holding",
    "measure this in my hand",
    "measure this in hand",
    "can you look at this",
    "can you measure this",
    "tell me the measurements of what you see",
    "what are the measurements of what you see",
    "use the camera to measure",
    "turn on the camera and measure",
    "camera measure",
)

SCREEN_PHRASES: tuple[str, ...] = (
    "look at my screen",
    "look at the screen",
    "look at whats on my screen",
    "look at what's on my screen",
    "look at what is on my screen",
    "measure whats on my screen",
    "measure what's on my screen",
    "measure what is on my screen",
    "measure my screen",
    "measure the screen",
    "screenshot and measure",
    "take a screenshot and measure",
    "capture my screen and measure",
    "look at the picture on my screen",
    "look at this on my screen",
)

MEASURE_PREFIXES: tuple[str, ...] = (
    "measure",
    "how big is",
    "how large is",
    "how long is",
    "how wide is",
    "how tall is",
    "what size is",
    "what are the dimensions of",
    "what are the measurements of",
    "size of",
    "dimensions of",
)

RECALL_PHRASES: tuple[str, ...] = (
    "recall my last measurement",
    "recall last measurement",
    "what was my last measurement",
    "repeat my last measurement",
    "last measurement",
)

HISTORY_PHRASES: tuple[str, ...] = (
    "show my measurements",
    "list my measurements",
    "measurement history",
)

LIVE_VISION_START_RE = re.compile(
    r"\b(?:start|begin|turn on|enable)\b.{0,24}\b(?:live vision|person tracking|body tracking|"
    r"webcam tracking|track people|watch the room|track the room)\b",
    re.I,
)
LIVE_VISION_STOP_RE = re.compile(
    r"\b(?:stop|end|turn off|disable)\b.{0,24}\b(?:live vision|person tracking|body tracking|"
    r"webcam tracking|track people|watch the room|track the room)\b",
    re.I,
)
LIVE_VISION_STATUS_RE = re.compile(
    r"\b(?:what(?:'s| is) live vision (?:seeing|tracking)|"
    r"what do you see in (?:the )?(?:webcam|camera)|"
    r"what is (?:my|the)? ?vision (?:seeing|tracking)|"
    r"who do you see (?:on|in) (?:the )?(?:live|vibe|my)? ?vision|"
    r"who do you see (?:on|in) (?:the )?(?:webcam|camera)|"
    r"(?:can|could) you see (?:anybody|anyone|people|a person)|"
    r"do you see (?:anybody|anyone|people|a person)|"
    r"(?:live vision|person tracking|body tracking) status)\b",
    re.I,
)
CAMERA_APP_OPEN_RE = re.compile(
    r"\b(?:open|show|launch|start)\b.{0,12}\b(?:(?:silva(?:'s)?|custom|my|the) )?camera"
    r"(?: (?:app|preview|window))?(?!\s+(?:picture|photo|image|privacy|settings|setup|access|test)\b)\b",
    re.I,
)
CAMERA_APP_CLOSE_RE = re.compile(
    r"\b(?:close|hide|exit)\b.{0,12}\b(?:(?:silva(?:'s)?|custom|my|the) )?camera"
    r"(?: (?:app|preview|window))?(?!\s+(?:picture|photo|image|privacy|settings|setup|access|test)\b)\b",
    re.I,
)


@dataclass
class MeasurementSpeech:
    action: str
    query: str = ""
    source: str = "camera"
    focus: str = ""


def match_live_vision_speech(text: str) -> str:
    normalized = _normalize(text)
    if LIVE_VISION_START_RE.search(normalized):
        return "start"
    if LIVE_VISION_STOP_RE.search(normalized):
        return "stop"
    if LIVE_VISION_STATUS_RE.search(normalized):
        return "status"
    if CAMERA_APP_OPEN_RE.search(normalized):
        return "open_camera"
    if CAMERA_APP_CLOSE_RE.search(normalized):
        return "close_camera"
    return ""


def is_live_vision_command(text: str) -> bool:
    return bool(match_live_vision_speech(text))


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    return re.sub(r"\s+", " ", text)


_LOOK_RE = re.compile(
    r"\b(?:what do i look like|what i look like|how do i look|what am i wearing|"
    r"describe (?:me|how i look|my appearance))\b"
)
_ROOM_RE = re.compile(
    r"\b(?:what(?:s| is) in the room|what(?:s| is) around me|describe the room|"
    r"what do you see in the room)\b"
)
_LOOKING_RE = re.compile(
    r"\b(?:what are you looking at|what you looking at|what are you seeing|what do you see in front of you)\b"
)
_SEE_RE = re.compile(
    r"\b(?:describe what you see|what do you see|describe (?:this|the) (?:picture|image|photo)|"
    r"describe me and the room)\b"
)
_NAME_RE = re.compile(
    r"\b(?:name (?:it|this|that)|call (?:it|this|that)|the name is|it is called|its called|"
    r"save(?: this| the| that)? (?:image|picture|photo|it) as|"
    r"store(?: this| the| that)? (?:image|picture|photo) as)\s+(.+)$"
)
_DESCRIPTION_RE = re.compile(
    r"\b(?:the description is|describe it as|description is)\s+(.+)$"
)
_OPEN_DESCRIPTION_RE = re.compile(r"\bopen the description box\b")
_OPEN_SHOT_RE = re.compile(r"\bopen (?:a|the|my) (?:last )?screenshots?\b")
_CAMERA_APP_RE = re.compile(
    r"\b(?:refresh the camera|retake the picture|retake the photo|"
    r"take a screenshot instead|use the camera app)\b"
)
_LOCATE_RE = re.compile(
    r"\b(?:where (?:did you|you|is the (?:image|picture|photo)) sav|"
    r"show me (?:exactly )?where you saved|"
    r"open the (?:saved |last )?(?:image|picture|photo)(?! library)|"
    r"show me the (?:saved |last )(?:image|picture|photo))\b"
)


def _scene_focus(normalized: str) -> str | None:
    look = _LOOK_RE.search(normalized) is not None
    room = _ROOM_RE.search(normalized) is not None
    see = _SEE_RE.search(normalized) is not None
    if see:
        return "looking"
    if look and room:
        return "scene"
    if look:
        return "appearance"
    if room:
        return "room"
    return None


_LAST_MONITOR = {"which": "", "at": 0.0}


def note_monitor_subject(which: str) -> None:
    import time

    _LAST_MONITOR["which"] = which if which in {"main", "other", "both"} else "main"
    _LAST_MONITOR["at"] = time.time()


def recent_monitor_subject() -> str:
    import time

    which = str(_LAST_MONITOR.get("which") or "")
    if not which or time.time() - float(_LAST_MONITOR.get("at") or 0.0) > 180:
        return ""
    return which


def monitor_look_which(text: str) -> str | None:
    """Which display to describe: main, other, or both. None keeps the camera path."""
    normalized = _normalize(text)
    if not normalized:
        return None
    if re.search(r"\b(?:watch|watching|start monitoring|stop monitoring|stop watching)\b", normalized):
        return None
    display = bool(re.search(r"\b(?:monitor|screen)\b", normalized))
    picture = bool(re.search(r"\b(?:any image|image that you see|graphic)\b", normalized))
    asks = bool(
        re.search(
            r"\b(?:what do you see|what am i seeing|what i am seeing|what im seeing|"
            r"what(?:'s| is) on|tell me what|describe|in detail|any way)\b",
            normalized,
        )
    )
    about = bool(re.search(r"\b(?:talking about|i mean)\b", normalized)) and display
    if not ((display and asks) or picture or about):
        if asks and recent_monitor_subject() and re.search(r"\b(?:it|that|this|image)\b", normalized):
            return recent_monitor_subject()
        return None
    if re.search(r"\b(?:both|every|either|all|any)\b", normalized) and display:
        return "both"
    if re.search(r"\b(?:other|second|left|right)\b", normalized) and display:
        return "other"
    if re.search(r"\b(?:main|primary|first)\b", normalized) and display:
        return "main"
    recent = recent_monitor_subject()
    if recent:
        return recent
    if picture and re.search(r"\bany\b", normalized):
        return "both"
    return "main"


def is_monitor_look_phrase(text: str) -> bool:
    """What is on a monitor. A camera question and a watch command stay out."""
    return monitor_look_which(text) is not None


def match_measurement_speech(text: str) -> MeasurementSpeech | None:
    normalized = _normalize(text)
    if not normalized:
        return None
    if is_monitor_look_phrase(normalized):
        return MeasurementSpeech("monitor", "", source="screen", focus="monitor")

    if _OPEN_DESCRIPTION_RE.search(normalized):
        return MeasurementSpeech("open_description")
    if _OPEN_SHOT_RE.search(normalized):
        return MeasurementSpeech("open_screenshot")
    if _CAMERA_APP_RE.search(normalized):
        return MeasurementSpeech("camera_app")
    named = _NAME_RE.search(normalized)
    if named:
        label = re.sub(r"^(?:a |an |the )", "", named.group(1).strip(" ."))
        return MeasurementSpeech("name", label)
    described = _DESCRIPTION_RE.search(normalized)
    if described:
        return MeasurementSpeech("describe_text", described.group(1).strip(" ."))

    if "library" not in normalized and "reference" not in normalized and _LOCATE_RE.search(normalized):
        return MeasurementSpeech("locate")

    if _LOOKING_RE.search(normalized):
        return MeasurementSpeech("describe", "", source="camera", focus="looking")

    focus = _scene_focus(normalized)
    if focus:
        return MeasurementSpeech("describe", "", source="camera", focus=focus)

    for phrase in RECALL_PHRASES:
        if normalized == phrase or normalized.startswith(phrase):
            return MeasurementSpeech("recall")

    for phrase in HISTORY_PHRASES:
        if normalized == phrase or normalized.startswith(phrase):
            return MeasurementSpeech("history")

    for phrase in SCREEN_PHRASES:
        if phrase in normalized:
            query = normalized.replace(phrase, "").strip(" ,.")
            return MeasurementSpeech("measure", query, source="screen")

    for phrase in CAMERA_PHRASES:
        if phrase in normalized:
            query = normalized.replace(phrase, "").strip(" ,.")
            if "measure" in phrase:
                return MeasurementSpeech("measure", query, source="camera")
            return MeasurementSpeech("describe", query, source="camera", focus="holding")

    for prefix in MEASURE_PREFIXES:
        if normalized.startswith(prefix + " "):
            query = normalized[len(prefix) + 1 :].strip()
            source = "screen" if "screen" in normalized else "camera"
            return MeasurementSpeech("measure", query, source=source)
        if normalized == prefix:
            return MeasurementSpeech("measure", "", source="camera")

    if normalized.startswith("hey silva") or normalized.startswith("silva"):
        tail = normalized.replace("hey silva", "", 1).replace("silva", "", 1).strip(" ,.")
        for phrase in CAMERA_PHRASES:
            if phrase in tail:
                query = tail.replace(phrase, "").strip(" ,.")
                if "measure" in phrase:
                    return MeasurementSpeech("measure", query, source="camera")
                return MeasurementSpeech("describe", query, source="camera", focus="holding")

    return None


def is_measurement_command(text: str) -> bool:
    return match_measurement_speech(text) is not None
