"""Silva's thinking. She keeps a mood and speaks in it until it changes.

How the user says something can switch the mood. Asking her to speak normal
clears it and she repeats the last line plainly. Normal users only hear moods
an owner or admin has approved for them.
"""

from __future__ import annotations

import json
import re

from silva.config import CONFIG_DIR
from silva.conversation.attitude import ATTITUDES, classify_response_tone, normalize_attitude
from silva.users.manager import get_active_user, is_owner, load_store
from silva.users.tiers import normalize_tier

ACCESS_FILE = CONFIG_DIR / "emotion_access.json"
EVERYDAY = ("calm", "gentle", "happy", "hopeful", "shy", "excited")
_LINED_UP: dict[str, tuple] = {}
_HELD: dict[str, str] = {}
_LAST_PLAIN: dict[str, str] = {}
_LAST_REMARK: dict[str, str] = {}
_NORMAL_RE = re.compile(
    r"\b(?:say|speak|talk|repeat|tell|do|be|act|stay)(?:\s+\w+){0,6}\s+normal(?:ly)?\b|"
    r"\b(?:normal|plain|regular)\s+(?:voice|way|tone)\b|"
    r"\b(?:in a |the )?normal way\b|"
    r"\bspeak (?:plain|regular(?:ly)?)\b",
    re.I,
)

_MOOD = (
    "shy|skittish|skiddish|nervous|anxious|calm|gentle|happy|glad|joyful|excited|pumped|"
    "hopeful|tired|exhausted|gloomy|down|blue|sad|upset|depressed|hopeless|low|sassy|"
    "mad|angry|furious|mean|rude|savage|normal|nice"
)
_ASKED_RE = re.compile(
    r"\b(?:are you|aren't you|arent you|you sound|you seem|you look|sound|act|be|talk|stay)\s+"
    r"(?:a\s+bit\s+|a\s+little\s+|very\s+|so\s+|really\s+|extremely\s+)?"
    rf"({_MOOD})\b",
    re.I,
)
_ALLOW_RE = re.compile(
    r"\b(?:allow|approve|let)\s+(?P<moods>.+?)\s+for\s+(?P<who>[a-z][\w .'-]{0,40})\b",
    re.I,
)
_SET_RE = re.compile(
    r"\b(?P<who>[a-z][\w .'-]{0,40})\s+can\s+(?:use|sound|have|hear)\s+(?P<moods>.+)$",
    re.I,
)
_SHOW_RE = re.compile(
    r"\bwhat emotions can\s+(?P<who>.+?)\s+use\b",
    re.I,
)
_FELT_RE = re.compile(
    r"\b(?:i am|i'm|im|i feel|i'm feeling|im feeling|feeling|this is|that's|that is)\s+"
    r"(?:so\s+|really\s+|very\s+|a bit\s+|a little\s+)?"
    rf"({_MOOD})\b",
    re.I,
)


def _load() -> dict:
    if not ACCESS_FILE.exists():
        return {}
    try:
        data = json.loads(ACCESS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    ACCESS_FILE.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def _user(user_id: str) -> dict | None:
    return load_store().get("users", {}).get(str(user_id or ""))


def _user_named(name: str) -> dict | None:
    wanted = re.sub(r"\s+", " ", str(name or "").strip().lower()).strip(" ?.!")
    if not wanted:
        return None
    for user in load_store().get("users", {}).values():
        if not isinstance(user, dict):
            continue
        if str(user.get("name") or "").strip().lower() == wanted:
            return user
        if str(user.get("id") or "").strip().lower() == wanted:
            return user
    return None


def can_set_emotions(user: dict | None) -> bool:
    person = user or {}
    if is_owner(person):
        return True
    role = str(person.get("role") or "")
    return role == "admin" or normalize_tier(person.get("tier")) >= 4


def _staff_default(user: dict | None) -> bool:
    return can_set_emotions(user)


def allowed_emotions(user_id: str) -> tuple[str, ...]:
    """Moods this profile is allowed to hear. Missing users get the everyday set."""
    custom = _load().get(str(user_id or ""))
    if isinstance(custom, list):
        cleaned = tuple(dict.fromkeys(normalize_attitude(item) for item in custom if normalize_attitude(item) in ATTITUDES))
        if cleaned:
            return cleaned
    user = _user(user_id)
    if user and _staff_default(user):
        return ATTITUDES
    return EVERYDAY


def set_allowed_emotions(reviewer: dict | None, user_id: str, emotions: list[str]) -> tuple[bool, str]:
    if not can_set_emotions(reviewer):
        return False, "Only an owner or admin can choose which emotions a user can hear."
    target = _user(user_id)
    if target is None:
        return False, "That profile is not on this computer."
    cleaned = []
    for item in emotions:
        name = normalize_attitude(item)
        if name in ATTITUDES and name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        return False, "Name at least one emotion, such as calm, happy, or sad."
    data = _load()
    data[str(user_id)] = cleaned
    _save(data)
    who = str(target.get("name") or user_id)
    return True, f"{who} can hear {', '.join(cleaned)}."


def asked_emotion(text: str) -> str:
    """A mood the user asked Silva to use."""
    match = _ASKED_RE.search(str(text or ""))
    if match is None:
        return ""
    return normalize_attitude(match.group(1))


def felt_emotion(text: str) -> str:
    """A mood in the way the user said this line."""
    match = _FELT_RE.search(str(text or ""))
    if match is None:
        return ""
    return normalize_attitude(match.group(1))


def sound_emotion(text: str, audio=None) -> str:
    """How this line sounds. Calm and playful lines do not pick a mood for her."""
    tone = classify_response_tone(text, audio)
    if tone in {"mean", "sassy"}:
        return tone
    return ""


def _hold(user_id: str, emotion: str) -> str:
    allowed = allowed_emotions(user_id)
    name = emotion if emotion in allowed else "calm"
    _HELD[str(user_id or "guest")] = name
    return name


def current_emotion(user_id: str) -> str:
    allowed = allowed_emotions(user_id)
    held = _HELD.get(str(user_id or "guest"), "calm")
    return held if held in allowed else "calm"


def remember_plain(user_id: str, text: str) -> None:
    plain = str(text or "").strip()
    if plain:
        _LAST_PLAIN[str(user_id or "guest")] = plain


def wants_normal_speech(text: str) -> bool:
    return bool(_NORMAL_RE.search(str(text or "")))


def release_mood(user_id: str) -> None:
    """Sleep ends the held mood so the next wake starts calm."""
    key = str(user_id or "guest")
    _HELD[key] = "calm"
    _LINED_UP.pop(key, None)


def normal_repeat(user_id: str) -> str:
    """Drop the mood and hand back the last line so she can say it plainly."""
    key = str(user_id or "guest")
    _HELD[key] = "calm"
    _LINED_UP[key] = ("calm", True, "held")
    return _LAST_PLAIN.get(key, "")


def set_last_remark(user_id: str, text: str) -> None:
    """Remember the user's most recent spoken remark so a reply can echo it back."""
    _LAST_REMARK[str(user_id or "guest")] = str(text or "").strip()


def take_last_remark(user_id: str) -> str:
    """Return and clear the stored remark for this user (spoken once, then dropped)."""
    key = str(user_id or "guest")
    return _LAST_REMARK.pop(key, "")


def consider(user_id: str, text: str = "", hint: str = "") -> tuple[str, bool, str]:
    """Keep the mood. A new one comes from how this line sounds, otherwise she stays."""
    allowed = allowed_emotions(user_id)
    asked = asked_emotion(text) or felt_emotion(text)
    if asked and asked in allowed:
        _hold(user_id, asked)
        return asked, True, "user"
    heard = normalize_attitude(hint) if hint else ""
    if heard == "calm":
        _hold(user_id, "calm")
        return "calm", True, "held"
    if heard and heard in allowed:
        _hold(user_id, heard)
        return heard, True, "user"
    emotion = current_emotion(user_id)
    return emotion, True, "held"


def prime_reply(user_id: str, text: str = "", audio=None) -> tuple[str, bool, str]:
    """Line up the next spoken line, then forget it after she says it."""
    hint = sound_emotion(text, audio)
    if not hint and classify_response_tone(text, audio) == "calm":
        hint = "calm"
    choice = consider(user_id, text, hint)
    _LINED_UP[str(user_id or "guest")] = choice
    return choice


def take_reply(user_id: str) -> tuple[str, bool, str]:
    key = str(user_id or "guest")
    lined = _LINED_UP.pop(key, None)
    if lined is None:
        lined = consider(key)
    if len(lined) == 2:
        emotion, speak = lined
        return emotion, bool(speak), "user"
    emotion, speak, source = lined
    return emotion, bool(speak), str(source)


def _mood_list(text: str) -> list[str]:
    parts = re.split(r"\s*(?:,|and)\s*", str(text or "").strip(" ."))
    return [part.strip() for part in parts if part.strip()]


def handle_emotion_access_speech(assistant, text: str, user: dict | None = None) -> bool:
    try:
        from silva.conversation.talking_head import install

        install(assistant)
    except Exception:
        pass
    from silva.dev.log_spill import handle_log_spill_speech

    if handle_log_spill_speech(assistant, text):
        return True
    raw = re.sub(r"\s+", " ", str(text or "").strip())
    if wants_normal_speech(raw):
        active = user or get_active_user() or {}
        last = normal_repeat(str(active.get("id") or "guest"))
        assistant.say(last or "I'll speak normally.", interruptible=False)
        return True
    if not raw:
        return False
    show = _SHOW_RE.search(raw)
    allow = _ALLOW_RE.search(raw)
    assign = _SET_RE.search(raw)
    if show is None and allow is None and assign is None:
        return False
    active = user or get_active_user() or {}
    if not can_set_emotions(active):
        assistant.say(
            "An owner or admin chooses which emotions I can use with each person.",
            interruptible=False,
        )
        return True
    if show is not None:
        target = _user_named(show.group("who") or "")
        if target is None:
            assistant.say("That profile is not on this computer.", interruptible=False)
            return True
        moods = ", ".join(allowed_emotions(str(target.get("id") or "")))
        assistant.say(f"{target.get('name', 'They')} can hear {moods}.", interruptible=False)
        return True
    match = allow or assign
    target = _user_named((match.group("who") if match else "") or "")
    if target is None:
        assistant.say("That profile is not on this computer.", interruptible=False)
        return True
    ok, message = set_allowed_emotions(active, str(target.get("id") or ""), _mood_list(match.group("moods") or ""))
    assistant.say(message, interruptible=False)
    return ok or True


try:
    from silva.dev.log_spill import install_log_hooks

    install_log_hooks()
except Exception:
    pass
