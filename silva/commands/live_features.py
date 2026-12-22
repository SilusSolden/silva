"""Features the running assistant can pick up from a live update."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from silva.config import CONFIG_DIR

_FEELING_RE = re.compile(
    r"\b(?:how do you feel|how are you feeling|how you feeling|how she feels|"
    r"what emotion are you(?: in)?|what(?:'s| is) your mood|how is your mood)\b",
    re.I,
)
_ABOUT_RE = re.compile(r"\b(?:about|towards|toward)\b", re.I)
_VIEW_RE = re.compile(
    r"\b(?:open|show|start)\s+(?:the\s+)?(?:3d|three d|render)(?:\s+(?:view|viewer|render))?\b",
    re.I,
)
_LEAVE_RE = re.compile(
    r"\b(?:done with|leave|stop|forget|drop)\s+(?:the\s+)?(?:render|3d view|3d)\b|"
    r"\b(?:not for the render|stop adding to the render)\b",
    re.I,
)
_TOPIC_RE = re.compile(
    r"^(?:please\s+)?(?:let'?s|let us|can we|i want to|stay on|back to|work on)\b"
    r".{0,40}\b(?:render|3d view|3d)\b",
    re.I,
)
_NEW_RE = re.compile(
    r"^(?:please\s+)?(?:(?:make|start|open|begin|give me)\s+(?:a\s+)?)?new\s+render\b|"
    r"^(?:please\s+)?render\s+a\s+new\s+one\b",
    re.I,
)
_EXPLICIT_RES = (
    re.compile(r"\brender\s+in\s+(?:this|the render|the 3d(?: view)?)\s*(?P<what>.*)$", re.I),
    re.compile(
        r"\brender\s+(?P<what>.+?)\s+(?:in|on|into)\s+(?:this|the render|the 3d(?: view)?)"
        r"(?:\s+please)?\s*$",
        re.I,
    ),
    re.compile(
        r"\b(?:add|put|place)\s+(?P<what>.+?)\s+(?:in|on|into|onto|to)\s+(?:the\s+)?render"
        r"(?:\s+please)?\s*$",
        re.I,
    ),
    re.compile(
        r"\b(?:add|put|place)\s+(?P<what>.+?)\s+(?:in|on|into|onto)\s+(?:the\s+)?3d(?:\s+view)?"
        r"(?:\s+please)?\s*$",
        re.I,
    ),
    re.compile(r"\brender\s+this\s+(?P<what>.+?)(?:\s+please)?\s*$", re.I),
)
_AIMED_RE = re.compile(
    r"\brender\s+in\s+this\b|\b(?:to|in|on|into|onto)\s+(?:the\s+)?(?:render|3d)\b",
    re.I,
)
_BLURISH_RE = re.compile(r"\b(?:blur|video|picture|image|photo|it)\b", re.I)
_FOLLOW_RE = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+)?(?:add|put|place)\s+(?P<what>.+)$",
    re.I,
)
_QUESTION_RE = re.compile(r"\b(?:what|whats|what's|why|how|who|when|which|explain)\b", re.I)
_BARE = {
    "this", "that", "it", "something", "one", "stuff", "me", "you", "him", "her", "us", "them", "someone",
}
_REQUESTS = CONFIG_DIR / "render_requests.json"
_TOPIC_PATH = CONFIG_DIR / "render_topic.json"
_INBOX_PATH = Path(__file__).resolve().parents[2] / "render3d" / "web" / "inbox.js"
_TOPIC_SECONDS = 10 * 60

_FEELING_LINES = {
    "calm": "I'm calm. That's the mood I'm holding.",
    "happy": "I feel happy. It's a bright one.",
    "sad": "I feel sad right now. I'll stay with that.",
    "excited": "I feel excited. My head is a little ahead of me.",
    "playful": "I feel playful. I'm in a light mood.",
    "warm": "I feel warm toward you. That's the mood I'm in.",
}


def is_live_feature_speech(text: str) -> bool:
    raw = " ".join(str(text or "").split())
    if not raw:
        return False
    if _FEELING_RE.search(raw) and not _ABOUT_RE.search(raw):
        return True
    if classify_render_speech(raw, on_topic=render_topic_active()) is not None:
        return True
    from silva.commands.live_fixes import parse_live_fix

    return parse_live_fix(raw) is not None


def feeling_reply(text: str, user_id: str = "guest") -> str | None:
    raw = " ".join(str(text or "").split())
    if not _FEELING_RE.search(raw) or _ABOUT_RE.search(raw):
        return None
    try:
        from silva.conversation.thinking import current_emotion

        mood = current_emotion(user_id)
    except Exception:
        mood = "calm"
    return _FEELING_LINES.get(mood, f"I feel {mood}.")


def set_render_topic_path(path: Path) -> None:
    global _TOPIC_PATH
    _TOPIC_PATH = path


def set_render_inbox_path(path: Path) -> None:
    global _INBOX_PATH
    _INBOX_PATH = path


def render_topic_active() -> bool:
    if not _TOPIC_PATH.is_file():
        return False
    try:
        data = json.loads(_TOPIC_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict) or not data.get("active"):
        return False
    try:
        at = datetime.fromisoformat(str(data.get("at") or ""))
    except ValueError:
        return False
    now = datetime.now().astimezone()
    if at.tzinfo is None:
        at = at.replace(tzinfo=now.tzinfo)
    return (now - at).total_seconds() < _TOPIC_SECONDS


def touch_render_topic(user_id: str) -> None:
    _TOPIC_PATH.parent.mkdir(parents=True, exist_ok=True)
    _TOPIC_PATH.write_text(
        json.dumps(
            {
                "active": True,
                "user_id": user_id,
                "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        ),
        encoding="utf-8",
    )


def clear_render_topic() -> None:
    try:
        _TOPIC_PATH.unlink(missing_ok=True)
    except OSError:
        return


def _clean_what(value: str) -> str:
    text = str(value or "").strip(" .,!?:;\"'")
    return re.sub(r"\s+(?:please|thanks|thank you)$", "", text, flags=re.I).strip()


def _is_empty_object(text: str) -> bool:
    parts = text.lower().split()
    if not parts:
        return True
    if len(parts) == 1 and parts[0] in _BARE:
        return True
    return len(parts) == 2 and parts[0] in {"a", "an", "the"} and parts[1] in _BARE


def _owned_elsewhere(raw: str) -> bool:
    """Blur, voice, and recipe lines keep their own commands."""
    try:
        from silva.media.blur_phrases import is_blur_speech

        if is_blur_speech(raw):
            return True
    except Exception:
        pass
    try:
        from silva.media.voice_library_phrases import is_voice_library_speech

        if is_voice_library_speech(raw):
            return True
    except Exception:
        pass
    try:
        from silva.commands.recipe_phrases import is_recipe_command

        if is_recipe_command(raw):
            return True
    except Exception:
        pass
    return False


def _explicit_add(raw: str) -> str | None:
    for pattern in _EXPLICIT_RES:
        found = pattern.search(raw)
        if not found:
            continue
        what = _clean_what(found.group("what") or "")
        if _BLURISH_RE.search(what) and not _AIMED_RE.search(raw):
            continue
        if len(what.split()) > 12:
            return None
        if _is_empty_object(what):
            return ""
        return what
    return None


def _follow_add(raw: str) -> str | None:
    if _QUESTION_RE.search(raw):
        return None
    found = _FOLLOW_RE.search(raw)
    if not found:
        return None
    what = _clean_what(found.group("what") or "")
    what = re.sub(
        r"\s+(?:in|on|into|onto|to)\s+(?:the\s+)?(?:render|3d(?:\s+view)?)$",
        "",
        what,
        flags=re.I,
    ).strip()
    if len(what.split()) > 8:
        return None
    if _is_empty_object(what):
        return ""
    return what


def _render_tool(raw: str, *, on_topic: bool) -> str | None:
    named = re.search(
        r"\b(?:use|grab|get|switch to|select)\s+(?:the\s+)?(wall|move|look)\s+tool\b",
        raw,
        re.I,
    )
    if named:
        return named.group(1).lower()
    exact = re.match(r"^(?:please\s+)?(wall|move|look)\s+tool\s*$", raw, re.I)
    if exact:
        return exact.group(1).lower()
    aimed = on_topic or _AIMED_RE.search(raw) is not None
    if aimed and re.match(r"^(?:please\s+)?move\s+(?:the\s+)?walls?\b", raw, re.I):
        return "wall"
    if on_topic and re.match(r"^(?:please\s+)?move\s+(?!the\s+walls?\b).+", raw, re.I):
        return "move"
    return None


def classify_render_speech(text: str, *, on_topic: bool = False) -> tuple[str, str] | None:
    """Return open, add, new, topic, ask, or leave. None leaves the line alone."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    if _LEAVE_RE.search(raw):
        return ("leave", "")
    try:
        from silva.conversation.turn_gate import is_conversational_line

        if is_conversational_line(raw):
            return None
    except Exception:
        pass
    if _QUESTION_RE.search(raw):
        return None
    tool_name = _render_tool(raw, on_topic=on_topic)
    if tool_name and not _owned_elsewhere(raw):
        return ("tool", tool_name)
    added = _explicit_add(raw)
    if added is not None:
        return ("ask", "") if added == "" else ("add", added)
    if _owned_elsewhere(raw) and not _AIMED_RE.search(raw):
        return None
    if _NEW_RE.search(raw):
        return ("new", "")
    if _VIEW_RE.search(raw):
        return ("open", "")
    if _TOPIC_RE.search(raw):
        return ("topic", "")
    if not on_topic:
        return None
    follow = _follow_add(raw)
    if follow is None:
        return None
    return ("ask", "") if follow == "" else ("add", follow)


def _queue_render(action: str, text: str) -> None:
    _INBOX_PATH.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    payload = {
        "id": now.isoformat(timespec="milliseconds"),
        "at": int(now.timestamp() * 1000),
        "action": action,
        "text": text,
    }
    body = "window.silvaInbox = " + json.dumps(payload) + ";\n"
    temporary = _INBOX_PATH.with_suffix(".js.tmp")
    temporary.write_text(body, encoding="utf-8")
    temporary.replace(_INBOX_PATH)


def _open_render_view(assistant, line: str) -> None:
    try:
        from render3d.view import open_view

        open_view()
    except Exception:
        assistant.say("I couldn't open the 3D view.", interruptible=False)
        return
    assistant.say(line, interruptible=False)


def _save_render_request(text: str, user_id: str) -> None:
    _REQUESTS.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    if _REQUESTS.is_file():
        try:
            loaded = json.loads(_REQUESTS.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                rows = loaded
        except (OSError, json.JSONDecodeError):
            rows = []
    rows.append(
        {
            "text": text,
            "user_id": user_id,
            "saved": datetime.now().isoformat(timespec="seconds"),
        }
    )
    _REQUESTS.write_text(json.dumps(rows[-30:], indent=2), encoding="utf-8")


def dispatch_live_features(assistant, text: str) -> bool:
    """Run a feature loaded from disk. Called on every line after a live update."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return False
    getter = getattr(assistant, "_user_id", None)
    user_id = getter() if callable(getter) else "guest"

    feeling = feeling_reply(raw, str(user_id))
    if feeling:
        assistant.say(feeling, interruptible=False)
        return True

    from silva.commands.live_fixes import match_open_phrase, parse_live_fix, remember_open, remember_placement

    lesson = parse_live_fix(raw)
    if lesson is not None:
        kind, values = lesson
        if kind == "place":
            row = remember_placement(values["what"], values["where"])
            assistant.say(
                f"Saved. {row['what']} goes {row['where']}. I'll use that next time.",
                interruptible=False,
            )
            return True
        row = remember_open(values["phrase"], values["what"])
        assistant.say(
            f"Saved. When you say {row['phrase']}, I'll open {row['what']}.",
            interruptible=False,
        )
        return True

    opened = match_open_phrase(raw)
    if opened is not None:
        what = str(opened.get("what") or "")
        if _open_known(assistant, what, raw):
            return True
        assistant.say(f"Opening {what}.", interruptible=False)
        return True

    speech = classify_render_speech(raw, on_topic=render_topic_active())
    if speech is not None:
        action, what = speech
        if action == "leave":
            clear_render_topic()
            assistant.say(
                "Left the render. I won't add from conversation until you bring it back.",
                interruptible=False,
            )
            return True
        if action == "topic":
            touch_render_topic(str(user_id))
            assistant.say(
                "We're on the render. Say what to add, or type it in the view. Normal talk and other commands stay out of it.",
                interruptible=False,
            )
            return True
        if action == "ask":
            touch_render_topic(str(user_id))
            assistant.say("What should I add to the render?", interruptible=False)
            return True
        if action == "tool":
            touch_render_topic(str(user_id))
            _queue_render("tool", what)
            spoken = {
                "wall": "Wall tool is on. Drag a wall in the render.",
                "move": "Move tool is on. Drag furniture or a placed item. Walls stay put.",
            }.get(what, "Look tool is on.")
            _open_render_view(assistant, spoken)
            return True
        if action == "open":
            try:
                from render3d.view import open_view, opened_existing

                open_view()
            except Exception:
                assistant.say("I couldn't open the 3D view.", interruptible=False)
                return True
            if opened_existing():
                assistant.say("The 3D view is already open.", interruptible=False)
            else:
                assistant.say(
                    "The 3D view is open. Type what to add, or tell me to add it to the render.",
                    interruptible=False,
                )
            return True
        if action == "new":
            touch_render_topic(str(user_id))
            _queue_render("new", "")
            _open_render_view(assistant, "New render. It stays separate from the one you were on.")
            return True
        touch_render_topic(str(user_id))
        _save_render_request(what, str(user_id))
        _queue_render("add", what)
        _open_render_view(assistant, f"Added {what} to the render you have open.")
        return True

    try:
        from silva.media.voice_library_phrases import is_voice_library_speech
        from silva.media.voice_library_handler import handle_voice_library_speech

        if is_voice_library_speech(raw) and handle_voice_library_speech(assistant, raw):
            return True
    except Exception:
        pass
    try:
        from silva.media.blur_handler import handle_blur_speech

        if handle_blur_speech(assistant, raw):
            return True
    except Exception:
        pass
    return False


def _open_known(assistant, what: str, text: str) -> bool:
    lowered = what.lower()
    if "blur" in lowered:
        from silva.media.blur_handler import handle_blur_speech

        return bool(handle_blur_speech(assistant, text if "blur" in text.lower() else "open the blur tool"))
    if "3d" in lowered or "render" in lowered:
        try:
            from render3d.view import open_view, opened_existing

            open_view()
        except Exception:
            return False
        if opened_existing():
            assistant.say("The 3D view is already open.", interruptible=False)
        else:
            assistant.say("The 3D view is open. Drop a picture or a video, then walk around.", interruptible=False)
        return True
    if "voice" in lowered or "coqui" in lowered:
        from silva.media.voice_library_handler import handle_voice_library_speech

        return bool(handle_voice_library_speech(assistant, "open the voice library"))
    return False


def render_request_path() -> Path:
    return _REQUESTS
