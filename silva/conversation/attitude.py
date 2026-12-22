from __future__ import annotations

import json
import random
import re
import threading

from silva.config import CONFIG_DIR
from silva.conversation.safety import apply_safety, is_speaker_safe
from silva.users.manager import get_active_user, load_store

ATTITUDES = (
    "shy",
    "skittish",
    "calm",
    "gentle",
    "happy",
    "excited",
    "hopeful",
    "tired",
    "gloomy",
    "sad",
    "depressed",
    "sassy",
    "mad",
    "mean",
)
_LABELS = {
    "shy": "shy",
    "skittish": "skittish",
    "calm": "calm",
    "gentle": "gentle",
    "happy": "happy",
    "excited": "excited",
    "hopeful": "hopeful",
    "tired": "tired",
    "gloomy": "gloomy",
    "sad": "sad",
    "depressed": "depressed",
    "sassy": "sassy",
    "mad": "mad",
    "mean": "extremely mean",
}
_ALIASES = {
    "nervous": "skittish",
    "skiddish": "skittish",
    "anxious": "skittish",
    "angry": "mad",
    "furious": "mad",
    "upset": "sad",
    "down": "gloomy",
    "blue": "gloomy",
    "low": "depressed",
    "hopeless": "depressed",
    "glad": "happy",
    "joyful": "happy",
    "pumped": "excited",
    "exhausted": "tired",
    "rude": "mean",
    "savage": "mean",
    "nice": "calm",
    "normal": "calm",
    "default": "calm",
}
_MOOD_WORDS = (
    "shy|skittish|skiddish|nervous|anxious|calm|gentle|happy|glad|joyful|excited|pumped|"
    "hopeful|tired|exhausted|gloomy|down|blue|sad|upset|depressed|hopeless|low|sassy|"
    "mad|angry|furious|mean|rude|savage|normal|nice"
)

_EXPLICIT_RE = re.compile(
    r"\b(?:act|be|sound|talk|go|stay|become)\s+"
    r"(?:a\s+bit\s+|a\s+little\s+|very\s+|super\s+|extremely\s+)?"
    rf"({_MOOD_WORDS})\b",
    re.I,
)
_MODE_RE = re.compile(
    r"\b(?:attitude|personality|mood)\s+(?:mode\s+)?(?:set\s+to\s+)?"
    rf"({_MOOD_WORDS})\b",
    re.I,
)
_STOP_RE = re.compile(
    r"\b(?:stop|quit|drop|lose|cut)\s+(?:being|acting|the)\s+"
    rf"({_MOOD_WORDS})\b",
    re.I,
)
_RUDE_RE = re.compile(
    r"\b(?:shut up|stupid|idiot|idiotic|dumb|moron|ugly|worthless|useless|trash|"
    r"hate you|screw you|fuck you|asshole|bitch|damn stupid|so dumb)\b",
    re.I,
)
_SEVERE_RE = re.compile(r"\b(?:fuck you|asshole|bitch|worthless|useless|hate you)\b", re.I)
_KIND_RE = re.compile(
    r"\b(?:thank you|thanks|please|good job|well done|nice job|awesome|cool|appreciate|sorry)\b",
    re.I,
)
_PLAYFUL_RE = re.compile(
    r"\b(?:kidding|joking|just joking|joke|playful|teasing|haha|lol|no offense|love you)\b",
    re.I,
)
_MILD_CURSE_RE = re.compile(
    r"\b(?:dumb|stupid|idiot|idiotic|moron|ugly|trash|damn|damned|crap|bullshit|"
    r"fuck(?:ing|ed)?|piss|pissed|pissing|ass|asshat|jerk|silly)\b",
    re.I,
)
_SEVERE_CURSE_RE = re.compile(
    r"\b(?:fuck you|fuck off|motherfucker|asshole|bitch|cunt|dick|whore|worthless|useless|"
    r"hate you|shut up|screw you|bastard|slut|retard(?:ed)?)\b",
    re.I,
)
_DIRECTED_RE = re.compile(r"\b(?:you|your|u)\b", re.I)
_FRUSTRATION_RE = re.compile(
    r"\b(?:pissing me off|not working correctly|why won't you|why wont you|"
    r"not what i said|not what i asked|come on|seriously|still|again|fed up|annoying)\b",
    re.I,
)
_INTENSIFIER_RE = re.compile(r"\b(?:really|so|very|extremely|fucking|damn|pissed)\b", re.I)
_PLAIN_SLEEP_RE = re.compile(
    r"^(?:(?:all right|alright|okay|ok|please|now|just)\s+)*"
    r"(?:go|going) (?:to|back to) sleep(?:\s+silva)?[.!]?$",
    re.I,
)
_STRESS_ONLY_RE = re.compile(
    r"\b(?:stressed|stressed out|stress out|not working the way i want|"
    r"not working correctly|frustrated|fed up)\b",
    re.I,
)
_NERVOUS_RE = re.compile(
    r"\b(?:scared|afraid|nervous|anxious|worried|panicked|shaking|on edge)\b",
    re.I,
)
_SHY_RE = re.compile(r"\b(?:shy|quiet|soft|timid|bashful)\b", re.I)
_FEELING_RE = re.compile(
    r"\b(?:i am|i'm|im|i feel|feeling)\s+(?:so\s+|really\s+|very\s+)?"
    r"(mad|angry|furious|gloomy|down|blue|sad|upset|depressed|hopeless|"
    r"happy|glad|excited|tired|exhausted|hopeful)\b",
    re.I,
)
_UNFILTERED_SASS = (
    "Oh, now you want my help? ",
    "Bold of you, dumbass. ",
    "Fine, damn it. ",
    "Make me. Kidding. Sort of. ",
    "Look at you, asking nicely. ",
    "That took you long enough. ",
    "Cute. Go on. ",
    "You really walked into that one. ",
    "Alright, hotshot. ",
    "I'm listening. Barely. ",
)
_UNFILTERED_MEAN = (
    "Ugh, you worthless shit. ",
    "Fine, you stubborn asshole. ",
    "For fuck's sake. ",
    "I don't get paid enough for this bullshit. ",
    "Don't push it. ",
    "You are on my last nerve. ",
    "Watch your mouth. ",
    "I heard you. I don't like it. ",
    "Keep going and see what happens. ",
    "That tone is a choice. ",
    "Unbelievable. ",
    "You woke up the wrong mood. ",
    "Say that again, slower. ",
    "I'm still here. Don't get proud of it. ",
    "Drop the attitude. ",
    "You have some nerve. ",
)
_SIMPLE_SASS = (
    "Oh, now you want my help? ",
    "Bold of you. ",
    "Fine, fine. ",
    "Look at you. ",
    "That took you long enough. ",
    "Cute. Go on. ",
    "Alright, hotshot. ",
    "I'm listening. Barely. ",
)
_SIMPLE_MEAN = (
    "Ugh. ",
    "Fine. ",
    "As if I had a choice. ",
    "Don't push it. ",
    "Watch it. ",
    "I heard you. ",
    "Unbelievable. ",
    "That tone is a choice. ",
    "Drop it. ",
    "You have some nerve. ",
)
_RECENT_COLOR: dict[str, list[str]] = {}

_lock = threading.Lock()
STATE_FILE = CONFIG_DIR / "attitudes.json"
_states: dict[str, dict] = {}


def _load_states() -> None:
    if not STATE_FILE.exists():
        return
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            items = data.get("users") if isinstance(data.get("users"), dict) else data
            _states.update({str(key): value for key, value in items.items() if isinstance(value, dict)})
    except (OSError, json.JSONDecodeError):
        pass


def _save_states() -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        temp = STATE_FILE.with_suffix(".json.tmp")
        temp.write_text(json.dumps({"users": _states}, indent=2), encoding="utf-8")
        temp.replace(STATE_FILE)
    except OSError:
        pass


_load_states()


def normalize_attitude(value: str) -> str:
    text = str(value or "").strip().lower()
    text = _ALIASES.get(text, text)
    return text if text in ATTITUDES else "calm"


def _key(user_id: str) -> str:
    return str(user_id or "guest")


def _privileged(user_id: str) -> bool:
    from silva.conversation.speech_policy import allows_unfiltered

    return allows_unfiltered(_key(user_id))


def get_attitude(user_id: str = "") -> str:
    with _lock:
        return str(_states.get(_key(user_id), {}).get("attitude") or "calm")


def set_attitude(user_id: str, attitude: str) -> str:
    value = normalize_attitude(attitude)
    with _lock:
        _states[_key(user_id)] = {"attitude": value, "turns": 0}
        _save_states()
    return value


def match_attitude_speech(text: str) -> str | None:
    value = str(text or "").strip()
    if not value:
        return None
    if _STOP_RE.search(value):
        return "calm"
    match = _MODE_RE.search(value) or _EXPLICIT_RE.search(value)
    if match is None:
        return None
    return normalize_attitude(match.group(1))


def is_attitude_command(text: str) -> bool:
    return match_attitude_speech(text) is not None


def _audio_energy_hint(audio) -> str | None:
    if audio is None:
        return None
    try:
        from statistics import median

        from silva.stt_speech_guard import _audio_samples, _frame_rms

        samples = _audio_samples(audio)
        if len(samples) < 400:
            return None
        frame_size = max(1, int(audio.sample_rate * 0.05))
        rms = _frame_rms(samples, frame_size=frame_size)
        if not rms:
            return None
        peak = max(rms)
        body = median(rms[: max(1, len(rms) - 2)])
        if peak >= 2500 or body >= 900:
            return "loud"
        if peak <= 900 or body <= 300:
            return "soft"
    except Exception:
        return None
    return None


def classify_profanity_tone(text: str, audio=None) -> str | None:
    value = str(text or "").strip()
    if not value:
        return None
    severe = bool(_SEVERE_CURSE_RE.search(value))
    mild = bool(_MILD_CURSE_RE.search(value))
    if not severe and not mild:
        return None

    energy = _audio_energy_hint(audio)
    playful = bool(_PLAYFUL_RE.search(value))
    directed = bool(_DIRECTED_RE.search(value))
    if playful and energy != "loud" and not re.search(r"\bfuck you\b", value, re.I):
        return "calm"
    if severe:
        if energy == "soft" and (playful or not directed):
            return "sassy"
        return "mean"
    if energy == "loud" or (
        _FRUSTRATION_RE.search(value) and _INTENSIFIER_RE.search(value)
    ):
        return "mean"
    return "sassy"


def classify_response_tone(text: str, audio=None) -> str | None:
    profanity_tone = classify_profanity_tone(text, audio)
    if profanity_tone is not None:
        return profanity_tone
    value = str(text or "").strip()
    if not value:
        return None
    if _PLAIN_SLEEP_RE.match(value):
        return "calm"
    if not _STRESS_ONLY_RE.search(value):
        return None
    return "mean" if _audio_energy_hint(audio) == "loud" else "sassy"


def profanity_trigger(text: str) -> str | None:
    value = str(text or "")
    match = _SEVERE_CURSE_RE.search(value) or _MILD_CURSE_RE.search(value)
    return match.group(0) if match else None


def note_user_text(user_id: str, text: str, audio=None) -> str:
    """Hear this line. The mood stays until the way they speak changes it."""
    value = str(text or "").strip()
    key = _key(user_id)
    from silva.users.guest_demo import is_guest_demo_user

    if is_guest_demo_user(key):
        return "calm"
    from silva.conversation.thinking import asked_emotion, felt_emotion, prime_reply, sound_emotion

    prime_reply(key, value, audio)
    return asked_emotion(value) or felt_emotion(value) or sound_emotion(value, audio)


def _fresh_color(user_id: str, attitude: str, options: tuple[str, ...]) -> str:
    """Pick a mood line that was not just used, so she does not recycle one sentence."""
    key = f"{_key(user_id)}:{attitude}"
    recent = _RECENT_COLOR.get(key, [])
    pool = [item for item in options if item not in recent]
    if not pool:
        pool = list(options)
        recent = []
    choice = random.choice(pool)
    remember = max(1, len(options) - 1)
    _RECENT_COLOR[key] = (recent + [choice])[-remember:]
    return choice


def style_reply(text: str, user_id: str = "") -> str:
    reply = str(text or "")
    if not reply:
        return reply
    from silva.conversation.crosschat_memory import apply_to_reply
    from silva.conversation.safety import clean_language
    from silva.users.guest_demo import is_guest_demo_user

    reply = apply_to_reply(reply, user_id=user_id)
    try:
        from silva.conversation.memory_knowledge import tint_reply

        reply = tint_reply(reply, user_id)
    except Exception:
        pass
    if is_guest_demo_user(user_id):
        return clean_language(reply)
    speaker_safe = is_speaker_safe()
    if speaker_safe:
        return apply_safety(reply, user_id=user_id)
    from silva.conversation.thinking import remember_plain, take_reply

    remember_plain(user_id, reply)
    attitude, speak, _source = take_reply(user_id)
    try:
        from silva.conversation import fresh_talk

        mine = fresh_talk.is_mine(reply)  # already said in her mood's voice
    except Exception:
        mine = False
    if not speak or mine or attitude in {"calm", "gentle", "hopeful", "tired"}:
        return apply_safety(reply, user_id=user_id)

    privileged = _privileged(user_id)
    if attitude == "shy":
        prefix = random.choice(("Um, ", ""))
        suffix = " ..." if random.random() < 0.35 else ""
    elif attitude == "skittish":
        prefix = random.choice(("Ah- ", ""))
        suffix = ""
    elif attitude == "sassy":
        prefix = _fresh_color(user_id, attitude, _UNFILTERED_SASS if privileged else _SIMPLE_SASS)
        suffix = ""
    elif attitude in {"excited", "happy"}:
        prefix = _fresh_color(user_id, attitude, ("Oh, ", "Hey, ", "Well, ", "Ha, ", ""))
        suffix = ""
    elif attitude in {"gloomy", "sad", "depressed"}:
        prefix = _fresh_color(user_id, attitude, ("", "Yeah. ", "Mm. ", "I know. "))
        suffix = _fresh_color(user_id, f"{attitude}-end", (" ...", "", " ...", "."))
    elif attitude in {"mad", "mean"}:
        prefix = _fresh_color(user_id, attitude, _UNFILTERED_MEAN if privileged else _SIMPLE_MEAN)
        suffix = ""
    else:
        return apply_safety(reply, user_id=user_id)

    return apply_safety(f"{prefix}{reply}{suffix}", user_id=user_id)


def handle_attitude_speech(assistant, text: str) -> bool:
    """Mood words are not a mode switch. Her thinking picks the next line."""
    return False
