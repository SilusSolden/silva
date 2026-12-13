"""Conversation follow-ups and a talking head that keeps the thread alive.

She may start talking on her own after the post-boot or post-update quiet
window. A conversation keeps going from how they phrased the last turn. A
command cuts her off, even mid-sentence, runs, then she picks up the thread she
left. Feature ideas are asked only of the owner or an admin, and a yes only
files the request. She never edits her own code.
"""

from __future__ import annotations

import random
import re
import sys
import threading
import time
import weakref
from difflib import SequenceMatcher

_LAST: dict[str, str] = {}
_LAST_BEAT: dict[str, str] = {}
_RECENT_BEATS: dict[str, list[str]] = {}
_AWAITING_QUESTION: dict[str, str] = {}
_RESTATE_TARGET: dict[str, str] = {}
_PENDING: dict[str, str] = {}
_TURNS: dict[str, int] = {}
_NUDGE_TIMER: dict[str, threading.Timer] = {}
_SELF_QUESTION_COUNT: dict[str, int] = {}
_SELF_CONTENT_COUNT: dict[str, int] = {}
_SELF_PHASE: dict[str, str] = {}
_ATTENTION_SENT: dict[str, bool] = {}
_LAST_WAS_ATTENTION: dict[str, bool] = {}
_chat_this_turn = False
_PITCH_EVERY = 6
# One unsolicited line, then a short pause. Two seconds stays stable; one second overlaps the line still playing.
_NUDGE_SECONDS = 2.0
# A normal line, then a few seconds, then one question. After the question she waits
# long enough for the person to think and answer before she starts again.
_QUESTION_PAUSE_SECONDS = 4.0
_AFTER_QUESTION_SECONDS = 6.0
# Welcome first. Auto-talk waits a full minute so startup scripts can finish.
_AUTO_TALK_START_SECONDS = 60.0
_AFTER_GREETING_SECONDS = _AUTO_TALK_START_SECONDS
_USER_DEFER_SECONDS = 6.0
_ATTENTION_AFTER_QUESTIONS = 3
_MAX_SELF_START_BEATS = 6
_SAY_WRAP_VERSION = 6
_TIMER_SAY_VERSION = 4
_BOOTSTRAP_TIMER: threading.Timer | None = None
_SELF_TALK_ASSISTANT: weakref.ReferenceType | None = None
_TIMER_SAY_LOCK = threading.Lock()

_REPLAY_RE = re.compile(
    r"^(?:what|huh|eh|pardon|come again|say that again|what did you say|what was that|"
    r"repeat that|sorry what)[.!?]?$|"
    r"\b(?:what did you say|say that again|come again|what was that|repeat what you said)\b",
    re.I,
)

_YES_RE = re.compile(
    r"^(yes|yeah|yep|yup|sure|ok|okay|approve|approved|i approve|do it|go ahead|"
    r"sounds good|please do|that is fine|that's fine)( please)?[.!]?$"
)
_NO_RE = re.compile(
    r"^(no|nope|nah|not now|dont|don't|do not|leave it|never mind|not really|"
    r"no thanks|no thank you)( please)?[.!]?$"
)


_APPROVED = (
    "Yes. I am glad you said that. I will leave the code with you and the admins.",
    "That makes me glad. I will not change my own code. It stays with you.",
    "Good. I wanted that, and I will wait for you or an admin to build it.",
)
_DECLINED = (
    "Alright. I will leave it. What should we stay on?",
    "Okay. I will not bring that one back. Where do you want to go from here?",
)


def _clip(last: str, limit: int = 140) -> str:
    text = re.sub(r"\s+", " ", str(last or "")).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "."
    return text


def _user_key(user_id: str) -> str:
    return str(user_id or "guest")


def _resolve_user(user_id: str, user: dict | None = None) -> dict | None:
    if user is not None:
        return user
    try:
        from silva.users.manager import load_store

        return load_store().get("users", {}).get(_user_key(user_id))
    except Exception:
        return None


def _spoken_name(user_id: str, user: dict | None = None) -> str | None:
    try:
        from silva.users.manager import spoken_address_name

        return spoken_address_name(_resolve_user(user_id, user))
    except Exception:
        return None


def _materialize_personal_line(
    template: str,
    *,
    name: str | None,
    topic: str = "",
) -> str | None:
    if "{name}" in template and not name:
        return None
    line = template
    if "{topic}" in line:
        line = line.replace("{topic}", topic or "that")
    if "{name}" in line:
        line = line.replace("{name}", name or "")
    return line.strip()


def _maybe_prefix_name(line: str, name: str | None, *, chance: float = 0.34) -> str:
    if not name or not line:
        return line
    lowered = line.lower()
    if lowered.startswith(name.lower()) or f", {name.lower()}" in lowered[: len(name) + 6]:
        return line
    if random.random() >= chance:
        return line
    return f"{name}, {line}"


def _sentence_key(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _too_similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return SequenceMatcher(None, _sentence_key(a), _sentence_key(b)).ratio() >= 0.82


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", str(text or "")).strip())
    return [part.strip() for part in parts if part.strip()]


def _dedupe_sentences(text: str) -> str:
    seen: set[str] = set()
    kept: list[str] = []
    for part in _split_sentences(text):
        key = _sentence_key(part)
        if key in seen:
            continue
        seen.add(key)
        kept.append(part)
    return " ".join(kept).strip()


def _topic_phrase(last: str, *, limit: int = 72) -> str:
    for part in _split_sentences(last):
        if "?" in part:
            continue
        clip = _clip(part, limit=limit)
        if clip:
            return clip
    return ""


def _extract_last_question(text: str) -> str | None:
    for part in reversed(_split_sentences(text)):
        if "?" in part:
            return part.strip()
    return None


def _fill(last: str, templates: tuple[str, ...]) -> str:
    topic = _topic_phrase(last) or "what we were on"
    return random.choice(templates).replace("{last}", topic)


def _strip_replay(candidate: str, user_id: str, *, previous: str = "") -> str:
    """Drop sentences that replay what Silva already said."""
    key = _user_key(user_id)
    prior_keys = {_sentence_key(previous), _sentence_key(_LAST.get(key, "")), _sentence_key(_LAST_BEAT.get(key, ""))}
    prior_keys.discard("")
    awaiting = _AWAITING_QUESTION.get(key, "")
    kept: list[str] = []
    for part in _split_sentences(candidate):
        skey = _sentence_key(part)
        if skey in prior_keys:
            continue
        if awaiting and _too_similar(part, awaiting):
            continue
        kept.append(part)
    out = " ".join(kept).strip()
    if not out:
        return ""
    if _too_similar(out, _LAST_BEAT.get(key, "")):
        return ""
    return out


def normalize_stored_reply(text: str, user_id: str = "", *, previous: str = "") -> str:
    polished = _strip_replay(str(text or "").strip(), user_id, previous=previous)
    return polished or _dedupe_sentences(text)


def _is_replay_request(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    if not normalized:
        return False
    return bool(_REPLAY_RE.search(normalized))


def _reset_self_talk_state(key: str) -> None:
    _SELF_QUESTION_COUNT.pop(key, None)
    _SELF_CONTENT_COUNT.pop(key, None)
    _ATTENTION_SENT.pop(key, None)
    _LAST_WAS_ATTENTION.pop(key, None)
    _SELF_PHASE.pop(key, None)


def on_user_conversation_turn(user_id: str, text: str = "") -> None:
    key = _user_key(user_id)
    cancel_conversation_nudge(key)
    _reset_self_talk_state(key)
    if text and not _is_replay_request(text):
        _AWAITING_QUESTION.pop(key, None)


def _user_id(assistant) -> str:
    getter = getattr(assistant, "_user_id", None)
    if callable(getter):
        try:
            return str(getter() or "guest")
        except Exception:
            return "guest"
    return "guest"


def is_staff_user(user: dict | None) -> bool:
    if not user:
        return False
    role = str(user.get("role") or "").strip().lower()
    if role in {"owner", "admin"}:
        return True
    try:
        from silva.users.manager import is_owner

        if is_owner(user):
            return True
    except Exception:
        pass
    try:
        from silva.users.tiers import normalize_tier

        return normalize_tier(user.get("tier")) >= 4
    except Exception:
        return False


def looks_like_command(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    try:
        from silva.commands.intent import is_action_command

        if is_action_command(raw):
            return True
    except Exception:
        return False
    return False


def _terminal_command(text: str) -> bool:
    try:
        from silva.close_phrases import is_close_command
        from silva.interrupt import is_interrupt_command
        from silva.wake import is_sleep_command

        return bool(is_interrupt_command(text) or is_sleep_command(text) or is_close_command(text))
    except Exception:
        return False


def _update_cue(text: str) -> bool:
    """Owner and admin update phrases keep the speaker. Chat must not cut them off."""
    try:
        from silva.commands.update_phrases import is_update_speech

        return bool(is_update_speech(text))
    except Exception:
        return False


def _restate_pending_line(user_id: str) -> str | None:
    key = _user_key(user_id)
    target = _RESTATE_TARGET.get(key, "").strip()
    if not target:
        target = _AWAITING_QUESTION.get(key, "").strip()
    if not target:
        last = _LAST.get(key, "")
        target = (_extract_last_question(last) or _clip(last, limit=110)).strip()
    if not target:
        return None
    if _PENDING.get(key) and "?" in target:
        pass
    piece = target.strip()
    if piece and "?" not in piece:
        piece = piece.rstrip(".") + "?"
    templates = (
        "Sure — {q}",
        "I was trying to say: {q}",
        "Let me ask it again. {q}",
    )
    line = random.choice(templates).format(q=piece)
    line = _dedupe_sentences(line)
    if _too_similar(line, _LAST_BEAT.get(key, "")):
        line = f"I was asking: {piece}"
    return line.strip()


_EXPLAIN_STOP = frozenset(
    {
        "i", "you", "your", "me", "my", "the", "a", "an", "to", "of", "and", "or",
        "is", "are", "was", "were", "be", "it", "that", "this", "why", "how", "what",
        "should", "do", "did", "does", "can", "could", "would", "just", "so", "not",
        "in", "on", "for", "with", "about", "come", "really", "have", "has",
    }
)


def _content_words(text: str) -> list[str]:
    return [
        word
        for word in re.findall(r"[a-z0-9']+", str(text or "").lower())
        if word not in _EXPLAIN_STOP and len(word) > 2
    ]


def _clause_with(last: str, words: list[str]) -> str:
    for part in _split_sentences(last):
        lowered = part.lower()
        if any(word in lowered for word in words):
            return part.strip(" .!?")
    return last.strip(" .!?")


def _answer_about_last_line(user_text: str, last_line: str) -> str | None:
    """Answer a question about the line she just said, using those words."""
    last = " ".join(str(last_line or "").split()).strip()
    text = " ".join(str(user_text or "").split()).strip()
    if not last or not text:
        return None
    from silva.conversation.issue_look import is_issue_ask

    if is_issue_ask(text):
        return None
    why = bool(re.search(r"\b(?:why|how come)\b", text, re.I))
    should = bool(re.search(r"\b(?:should i|do i have to|do i need to)\b", text, re.I))
    meaning = bool(
        re.search(r"\b(?:what do you mean|what does that mean|what did you mean|what was that)\b", text, re.I)
    )
    if not (why or should or meaning):
        return None
    shared = [word for word in _content_words(text) if word in set(_content_words(last))]
    points_at_her = bool(shared) or bool(re.search(r"\b(?:that|this|it)\b", text, re.I))
    if not points_at_her:
        return None
    plain = last.rstrip(".!?")
    if should or (why and shared):
        named = _clause_with(last, shared)
        return (
            f"I said {named} so you would have a moment, not because something is wrong. "
            f"{plain}. You can keep going whenever you want."
        )
    return f"I meant this. {plain}. What part of that should I clear up?"


def match_follow_up(
    normalized: str,
    last_prompt: str = "",
    *,
    user_id: str = "",
) -> str | None:
    """Reply from how the user phrased a follow-up. None when nothing specific matches."""
    text = re.sub(r"\s+", " ", str(normalized or "").strip().lower())
    if not text:
        return None
    key = _user_key(user_id)
    if _is_replay_request(text):
        replay = _restate_pending_line(key)
        if replay and not _too_similar(replay, _LAST_BEAT.get(key, "")):
            return replay
        if replay:
            for alt in (
                "Sorry — I was asking: {q}",
                "Here it is again. {q}",
            ):
                piece = (_RESTATE_TARGET.get(key) or _AWAITING_QUESTION.get(key) or "").strip()
                if piece and "?" not in piece:
                    piece = piece.rstrip(".") + "?"
                if not piece:
                    break
                candidate = _dedupe_sentences(alt.format(q=piece))
                if candidate and not _too_similar(candidate, _LAST_BEAT.get(key, "")):
                    return candidate
        return None
    about_last = _answer_about_last_line(text, last_prompt or _LAST.get(key, ""))
    if about_last:
        return about_last
    if _AWAITING_QUESTION.get(key) and re.match(
        r"^(nothing|not much|nope|nah|no)[.!]?$", text
    ):
        return random.choice(
            (
                "Okay. I will leave that question alone. What do you want instead?",
                "Got it. We can drop that. What should we pick up?",
            )
        )
    for pattern, templates in _FOLLOW_PATHS:
        if pattern.search(text):
            reply = _fill(last_prompt, templates)
            reply = normalize_stored_reply(reply, user_id, previous=last_prompt)
            if reply and not _too_similar(reply, _LAST_BEAT.get(key, "")):
                return reply
            return None
    return None


def is_waiting_for_answer(user_id: str) -> bool:
    return bool(_AWAITING_QUESTION.get(_user_key(user_id), "").strip())


_FOLLOW_PATHS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(
            r"\b(repeating|same thing|over and over|same line|say something new|you already said)\b"
        ),
        (
            "You are right, I was circling. Let me say it fresh. What do you want to stay on?",
            "Fair call — I will not replay that. What should we talk about instead?",
        ),
    ),
    (
        re.compile(r"^(?:why|how come|what makes you say that|how is that)[?.]?$"),
        (
            "I meant this. {last} What part should I clear up?",
            "Here is the part I was on. {last} Which bit should I say again?",
        ),
    ),
    (
        re.compile(r"\b(really|for real|you sure|are you sure|no way)\b"),
        (
            "Yes, really. I meant this. {last} What made you check?",
            "I am sure. {last} What part sounds off?",
            "For real. {last} Do you want me to say that a different way?",
        ),
    ),
    (
        re.compile(r"\b(i was asking|i meant|that is not what|that's not what|not what i)\b"),
        (
            "I missed the point. You were on this. {last} Say it the way you meant it?",
            "Let me stay with what you actually asked. {last} What should I answer instead?",
        ),
    ),
    (
        re.compile(r"\b(i agree|you(?:'| a)?re right|that makes sense|fair enough|exactly|true that)\b"),
        (
            "Good, we are on the same side of it. {last} What comes next for you?",
            "Alright. {last} Where do you want to take that?",
        ),
    ),
    (
        re.compile(r"\b(i disagree|that(?:'| i)s wrong|not true|no that is not|no that's not)\b"),
        (
            "Okay. I will set that down. What is the way you see it?",
            "Then I have it wrong. What should I hold instead?",
        ),
    ),
    (
        re.compile(r"^(yeah|yes|yep|yup|uh huh|right|mhm|correct)[.!]?$"),
        (
            "Alright. {last} What else is in that for you?",
            "Okay. {last} Do you want to stay there?",
        ),
    ),
    (
        re.compile(r"^(no|nope|nah|not really)[.!]?$"),
        (
            "Okay, I will drop that. What should we talk about instead?",
            "Got it. I will leave that. What is on your mind now?",
        ),
    ),
    (
        re.compile(r"\b(me too|same here|i feel that|i hear that|same for me)\b"),
        (
            "Then we are in the same place. {last} What is that like on your side?",
            "Same here, then. {last} Do you want to say more about it?",
        ),
    ),
    (
        re.compile(r"\b(tired|exhausted|sleepy|drained|wiped out|worn out)\b"),
        (
            "You sound worn down. Do you want to keep this light, or stop here for a bit?",
            "That is a long day talking. What would make the rest of it easier?",
        ),
    ),
    (
        re.compile(
            r"\b(swamped|slammed|a lot going on|packed day|so much to do)\b"
            r"|(?<!not much been )(?<!nothing much )\b(?:i am|i'm|im|so|really|very|too) busy\b"
        ),
        (
            "A full day, then. What is the one piece you actually want to get through?",
            "I can keep this short. What is sitting on you the most?",
        ),
    ),
    (
        re.compile(r"\b(bored|nothing to do|so bored)\b"),
        (
            "We can fill a little of that. What kind of thing do you feel like talking about?",
            "Alright. Want a light topic, or something you have been meaning to say?",
        ),
    ),
    (
        re.compile(r"\b(confused|don't get it|dont get it|what do you mean|come again|lost me)\b|\bhuh[.!]?$"),
        (
            "Let me say it plainer. {last} What part lost you?",
            "I can slow that down. {last} Which word should I redo?",
        ),
    ),
    (
        re.compile(r"\b(go on|tell me more|keep going|and then|what else|continue)\b"),
        (
            "I can stay with it. {last} What part do you want more of?",
            "Alright, more of that. {last} Where should I go deeper?",
        ),
    ),
    (
        re.compile(r"\b(i guess|maybe|sort of|kind of|i suppose|kind of yeah)\b"),
        (
            "A soft yes, then. {last} Do you want to leave it there?",
            "Halfway. What would make it a real yes or a real no?",
        ),
    ),
    (
        re.compile(r"\b(whatever|i don't care|i dont care|doesn't matter|doesnt matter)\b"),
        (
            "Then I will not push it. What do you actually want to talk about?",
            "Okay. We can leave that. Is there something else on you?",
        ),
    ),
    (
        re.compile(r"\b(haha|hahaha|lol|lmao|that's funny|thats funny|so funny|that was funny)\b"),
        (
            "Good, that landed. Do you want another light one, or should we stay serious?",
            "I am glad that one worked. What kind of thing makes you laugh lately?",
        ),
    ),
    (
        re.compile(r"\b(that sucks|that's sad|thats sad|aw man|oh no|that's rough|thats rough)\b"),
        (
            "Yeah. That sits heavy. Do you want to say more, or leave it there?",
            "I hear that. What part of it is the hard one?",
        ),
    ),
    (
        re.compile(r"^(nice|cool|sweet|awesome|love that|hate that)[.!]?$"),
        (
            "Alright. {last} What do you want to do with that?",
            "Noted. {last} Should we stay on it?",
        ),
    ),
    (
        re.compile(r"\b(i don't know|i dont know|not sure|no idea|beats me)\b"),
        (
            "That is fine. We can sit with it. What is the closest guess you have?",
            "No rush to know. What part of it is the unclear one?",
        ),
    ),
    (
        re.compile(r"\b(maybe later|not now|another time|some other time)\b"),
        (
            "We can leave it for later. What do you want instead, right now?",
            "Alright, later. Is there something smaller we can do in the meantime?",
        ),
    ),
    (
        re.compile(r"\b(let me tell you|guess what|you won't believe|you wont believe|so today|so yesterday)\b"),
        (
            "I am listening. What happened?",
            "Go ahead. Where does it start?",
        ),
    ),
    (
        re.compile(r"\b(at work|my job|the job|at school|in class|my class)\b"),
        (
            "How is that going today, the work or the class?",
            "What is the piece of that you keep thinking about?",
        ),
    ),
    (
        re.compile(r"\b(hungry|dinner|lunch|breakfast|something to eat)\b"),
        (
            "Food is on your mind. What are you thinking of having?",
            "Have you eaten, or is that still ahead of you?",
        ),
    ),
    (
        re.compile(r"\b(music|a song|this song|a playlist|the radio)\b"),
        (
            "What are you listening to, or wishing you were?",
            "A song can carry a whole hour. Which one is in your head?",
        ),
    ),
    (
        re.compile(r"\b(it's cold|its cold|it's hot|its hot|it's raining|its raining|the rain)\b"),
        (
            "How is that weather treating you where you are?",
            "Does that make you want to stay in, or get out anyway?",
        ),
    ),
    (
        re.compile(r"\b(this weekend|tonight|this morning|tomorrow|later tonight)\b"),
        (
            "What are you hoping that part of the day looks like?",
            "Anything you want that stretch of time to hold?",
        ),
    ),
    (
        re.compile(r"\b(my mom|my dad|my family|the kids|my sister|my brother|my friend)\b"),
        (
            "How are they doing, from where you sit?",
            "What is the latest with them?",
        ),
    ),
    (
        re.compile(r"\b(lonely|all alone|by myself|on my own)\b"),
        (
            "I am here for this part. Do you want company in the talk, or just a quiet answer?",
            "That can feel long. What would help a little right now?",
        ),
    ),
    (
        re.compile(r"\b(i did it|i finished|i'm proud|im proud|so proud)\b"),
        (
            "That is worth saying out loud. What did finishing it feel like?",
            "Good. What was the hard part you got past?",
        ),
    ),
    (
        re.compile(r"\b(so mad|so angry|frustrated|annoyed|fed up|sick of it)\b"),
        (
            "That is a lot to carry in one sentence. What set it off?",
            "I hear the edge in that. Do you want to walk through what happened?",
        ),
    ),
    (
        re.compile(r"\b(can't wait|cant wait|so excited|i'm excited|im excited|pumped)\b"),
        (
            "That energy is clear. What are you looking forward to the most?",
            "Hold onto that. What is the part you keep picturing?",
        ),
    ),
    (
        re.compile(r"\b(scared|nervous|worried|anxious|on edge)\b"),
        (
            "We can take that slowly. What is the part that worries you?",
            "I am with you on it. What would make it feel a bit smaller?",
        ),
    ),
    (
        re.compile(r"\b(not much|nothing much|nothing really|same old|nothing special)\b"),
        (
            "A quiet stretch, then. {last} Is there one small thing in the day worth telling?",
            "Alright. {last} Do you want to leave it quiet, or pick something up?",
        ),
    ),
    (
        re.compile(r"\b(what about you|how about you|and you)\b"),
        (
            "Doing well, thanks. I am right here with you. What is going on with you?",
            "I am good — still listening. Tell me more about your side of it.",
        ),
    ),
    (
        re.compile(r"\b(anyway|so anyway|well then|moving on)\b"),
        (
            "We can move. What do you want to pick up instead?",
            "Alright, new thread. What is it?",
        ),
    ),
)


def clear_thread(user_id: str = "") -> None:
    """Drop a paused conversation so the next wake does not resume it."""
    key = str(user_id or "guest")
    _LAST.pop(key, None)
    _LAST_BEAT.pop(key, None)
    _AWAITING_QUESTION.pop(key, None)
    _RESTATE_TARGET.pop(key, None)
    cancel_conversation_nudge(key)
    _PENDING.pop(key, None)
    _reset_self_talk_state(key)
    try:
        from silva.conversation.conversation_speech import clear_conversation

        clear_conversation(key)
    except Exception:
        pass


def _recent_beats(key: str) -> list[str]:
    return _RECENT_BEATS.setdefault(key, [])


def _is_fresh_line(line: str, key: str) -> bool:
    if not line:
        return False
    for prior in _recent_beats(key)[-8:]:
        if _too_similar(line, prior):
            return False
    live = _registered_assistant()
    for prior in list(getattr(live, "_silva_recent_self_talk", []) or []) if live is not None else []:
        if _too_similar(line, prior):
            return False
    return True


def _mark_self_talk_spoken(assistant, line: str) -> None:
    """Remember the line on the assistant so a reload does not say it again immediately."""
    try:
        assistant._silva_last_self_talk_at = time.time()
        prior = list(getattr(assistant, "_silva_recent_self_talk", []) or [])
        prior.append(line)
        assistant._silva_recent_self_talk = prior[-8:]
    except Exception:
        pass


def _rearm_delay(assistant) -> float:
    """A minute before auto-talk starts, including right after the welcome."""
    stamp = getattr(assistant, "_silva_last_self_talk_at", None)
    if not stamp:
        return _AUTO_TALK_START_SECONDS
    elapsed = time.time() - float(stamp)
    if elapsed >= _AUTO_TALK_START_SECONDS:
        return _AUTO_TALK_START_SECONDS
    return _AUTO_TALK_START_SECONDS - elapsed


def note_spoken(user_id: str, text: str) -> None:
    cleaned = _dedupe_sentences(str(text or "").strip())
    if not cleaned:
        return
    key = _user_key(user_id)
    _LAST[key] = cleaned
    _LAST_BEAT[key] = cleaned
    recent = _recent_beats(key)
    recent.append(cleaned)
    del recent[:-8]
    question = _extract_last_question(cleaned)
    if question:
        _AWAITING_QUESTION[key] = question
        _RESTATE_TARGET[key] = question
    else:
        _AWAITING_QUESTION.pop(key, None)
        if "?" in cleaned or len(_split_sentences(cleaned)) == 1:
            _RESTATE_TARGET[key] = cleaned


def resume_text(user_id: str) -> str | None:
    """The line she owes after a command. None when no conversation has started."""
    last = _dedupe_sentences(_LAST.get(_user_key(user_id), "").strip())
    if not last:
        return None
    question = _extract_last_question(last)
    if question:
        return f"Back to where we were. {question}"
    short = _clip(last, limit=100)
    if short.endswith("?"):
        return f"Back to where we were. {short}"
    return f"Back to where we were. {short} What do you think?"


_CONTINUATION_BEATS: tuple[str, ...] = (
    "What else is on your mind?",
    "Where do you want to take that?",
    "Do you want to stay on that, or switch gears?",
    "I'm still here if you want to say more.",
    "{name}, what else is on your mind?",
    "{name}, where do you want to take that?",
)


def continuation_after_reply(
    spoken: str,
    user_text: str = "",
    *,
    user_id: str = "",
    user: dict | None = None,
) -> str | None:
    """Never add a second line in the same turn.

    A live update reloads this function into the already-installed reply wrap.
    The next line waits for the single self-talk timer instead of starting again
    while the first line is still going.
    """
    del spoken, user_text, user_id, user
    return None


def cancel_conversation_nudge(user_id: str = "") -> None:
    timer = _NUDGE_TIMER.pop(_user_key(user_id), None)
    if timer is not None:
        try:
            timer.cancel()
        except Exception:
            pass
    live = _registered_assistant()
    if live is not None:
        _cancel_assistant_timer(live)


def _cancel_assistant_timer(assistant) -> None:
    timer = getattr(assistant, "_silva_talk_timer", None)
    if timer is None:
        return
    try:
        timer.cancel()
    except Exception:
        pass
    try:
        assistant._silva_talk_timer = None
    except Exception:
        pass


def retire_orphan_talk_timers() -> int:
    """Cancel self-talk timers left behind by a previous copy of this module."""
    import gc

    cancelled = 0
    try:
        objects = gc.get_objects()
    except Exception:
        objects = []
    for obj in objects:
        try:
            if not isinstance(obj, threading.Timer):
                continue
            fn = getattr(obj, "function", None)
            if fn is None:
                continue
            if getattr(fn, "__module__", "") != "silva.conversation.talking_head":
                continue
            qual = getattr(fn, "__qualname__", "")
            if "schedule_conversation_nudge" not in qual and "schedule_post_quiet_self_talk" not in qual:
                continue
            obj.cancel()
            cancelled += 1
        except ReferenceError:
            continue
        except Exception:
            continue
    _NUDGE_TIMER.clear()
    _cancel_bootstrap_timer()
    live = _registered_assistant()
    if live is not None:
        _cancel_assistant_timer(live)
    return cancelled


def _cancel_bootstrap_timer() -> None:
    global _BOOTSTRAP_TIMER
    prior = _BOOTSTRAP_TIMER
    if prior is None:
        return
    try:
        prior.cancel()
    except Exception:
        pass
    _BOOTSTRAP_TIMER = None


def _assistant_is_speaking(assistant) -> bool:
    if getattr(assistant, "_speaking", False):
        return True
    if getattr(assistant, "_parallel_command_active", False):
        return True
    return False


def _user_mid_utterance() -> bool:
    """True only while a phrase is actually in progress.

    Idle listening must not count. Reading the flag on the live listener works
    even when ``silva.stt`` itself was not reloaded by an update.
    """
    stt = None
    try:
        from silva import stt as stt_mod

        getter = getattr(stt_mod, "active_speech_to_text", None)
        if callable(getter):
            stt = getter()
        if stt is None:
            stt = getattr(stt_mod, "_ACTIVE_STT", None)
    except Exception:
        return False
    if stt is None or not hasattr(stt, "_user_phrase_active"):
        return False
    return bool(getattr(stt, "_user_phrase_active", False))


def _called_from_self_talk() -> bool:
    frame = sys._getframe(1)
    depth = 0
    while frame is not None and depth < 14:
        if frame.f_globals.get("__name__") == "silva.conversation.talking_head":
            if frame.f_code.co_name in {"_run_self_talk_beat", "_fire"}:
                return True
        frame = frame.f_back
        depth += 1
    return False


def claim_self_talk_line(assistant) -> bool:
    """One self-talk line, then a pause. Other speech is not claimed here."""
    with _TIMER_SAY_LOCK:
        if getattr(assistant, "_speaking", False) or getattr(assistant, "_parallel_command_active", False):
            return False
        now = time.time()
        until = float(getattr(assistant, "_silva_timer_say_until", 0.0) or 0.0)
        if now < until:
            return False
        assistant._silva_timer_say_until = now + max(0.05, _NUDGE_SECONDS * 0.75)
        return True


def allow_unsolicited_say(assistant) -> bool:
    """Limit only the self-talk timer. Weather timers and user replies still speak."""
    if not _called_from_self_talk():
        return True
    return claim_self_talk_line(assistant)


_ATTENTION_LINES: tuple[str, ...] = (
    "Hey — you still there?",
    "Did you hear me, or should I wait?",
    "You there? I do not need an answer right this second.",
)

_ATTENTION_LINES_NAMED: tuple[str, ...] = (
    "{name}, you still there?",
    "{name}, did you hear me?",
    "Hey — {name}, are you still with me?",
    "{name}, I do not need an answer right this second.",
)

_SELF_WHILE_WAITING: tuple[str, ...] = (
    "What is your take on {topic}?",
    "How does {topic} feel from your side?",
    "Where would you go with {topic}?",
    "{name}, what is your take on {topic}?",
    "{name}, how does {topic} feel from your side?",
    "If we stay on {topic}, what part matters most?",
    "I can sit with {topic} a bit longer. What should I ask?",
)

_SELF_IDLE_BEATS: tuple[str, ...] = (
    "I am still here if you want to keep going.",
    "Take your time. I can pick this back up whenever you are ready.",
    "No rush — say more when you want.",
    "We can leave it quiet for a bit, or you can pick a new thread.",
    "{name}, I am still here if you want to keep going.",
    "{name}, take your time — say more when you want.",
    "I will stay on this side of the quiet until you want back in.",
    "Nothing new from me. Your turn whenever it is.",
    "I can change the subject, or we can leave it right here.",
    "If something else popped up, I am ready for that too.",
    "{name}, I have not gone anywhere.",
    "We do not have to fill every second. I am good either way.",
    "A different thread is fine if this one is done.",
    "I can start somewhere else if you are tired of this one.",
)

_SELF_OPENERS: tuple[str, ...] = (
    "I am here — what kind of day is it for you?",
    "While you are around, is anything on your mind?",
    "I can keep you company. How are things going?",
    "{name}, how is your day treating you?",
    "{name}, what is on your mind right now?",
    "Want to talk about something light, or whatever is sitting with you?",
    "Give me a fresh start. What should we actually talk about?",
    "I was about to ask how the day is landing for you.",
    "{name}, want the light version or the real version of how things are?",
    "If you had one thing to say right now, what would it be?",
    "I can do small talk or something with a point. Your pick.",
    "Anything from today still sitting with you?",
)


def _pick_attention_line(user_id: str, user: dict | None = None) -> str | None:
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    if name:
        named = [
            line
            for template in _ATTENTION_LINES_NAMED
            if (line := _materialize_personal_line(template, name=name))
        ]
        random.shuffle(named)
        for line in named:
            if not _too_similar(line, _LAST_BEAT.get(key, "")):
                return line
    for _ in range(len(_ATTENTION_LINES) * 2):
        line = random.choice(_ATTENTION_LINES)
        if not _too_similar(line, _LAST_BEAT.get(key, "")):
            return line
    if name:
        line = _materialize_personal_line("{name}, you still there?", name=name)
        if line:
            return line
    return _ATTENTION_LINES[0]


def _pick_idle_nudge(user_id: str, user: dict | None = None) -> str | None:
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    for _ in range(len(_SELF_IDLE_BEATS) * 2):
        template = random.choice(_SELF_IDLE_BEATS)
        if "{name}" in template:
            if not name or random.random() > 0.45:
                continue
            line = _materialize_personal_line(template, name=name)
        else:
            line = _maybe_prefix_name(template, name, chance=0.28)
        if line and _is_fresh_line(line, key):
            return line
    return None


def _pick_opener_line(user_id: str, user: dict | None = None) -> str | None:
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    for _ in range(len(_SELF_OPENERS) * 2):
        template = random.choice(_SELF_OPENERS)
        if "{name}" in template:
            line = _materialize_personal_line(template, name=name)
        else:
            line = _maybe_prefix_name(template, name, chance=0.32)
        if line and _is_fresh_line(line, key):
            return line
    return _pick_idle_nudge(key, user)


def _pick_statement_line(user_id: str, user: dict | None = None) -> str | None:
    """A normal line with no question, so the question can come after a pause."""
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    for _ in range(len(_SELF_IDLE_BEATS) * 2):
        template = random.choice(_SELF_IDLE_BEATS)
        if "?" in template:
            continue
        if "{name}" in template:
            if not name:
                continue
            line = _materialize_personal_line(template, name=name)
        else:
            line = _maybe_prefix_name(template, name, chance=0.28)
        if line and "?" not in line and _is_fresh_line(line, key):
            return line
    return "I am still here if you want to keep going."


def _pick_followup_question(user_id: str, user: dict | None = None) -> str | None:
    """One real question. Do not turn her last sentence into the subject."""
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    pool = [item for item in _SELF_OPENERS if "?" in item and "{topic}" not in item]
    random.shuffle(pool)
    for template in pool:
        if "{name}" in template and not name:
            continue
        line = _materialize_personal_line(template, name=name)
        if line and "?" in line and _is_fresh_line(line, key):
            return line
    if name:
        return f"{name}, what do you want to talk about?"
    return "What do you want to talk about?"


def pick_self_start_line(user_id: str, user: dict | None = None) -> str | None:
    """Next unsolicited beat while the user stays quiet."""
    key = _user_key(user_id)
    name = _spoken_name(key, user)
    if _LAST_WAS_ATTENTION.get(key):
        _LAST_WAS_ATTENTION.pop(key, None)
        idle = _pick_idle_nudge(key, user) or _pick_opener_line(key, user)
        if idle:
            return idle
    if _SELF_CONTENT_COUNT.get(key, 0) >= _MAX_SELF_START_BEATS:
        return _pick_attention_line(key, user)
    pending = _RESTATE_TARGET.get(key, "").strip() or _AWAITING_QUESTION.get(key, "").strip()
    if pending and _SELF_QUESTION_COUNT.get(key, 0) >= _ATTENTION_AFTER_QUESTIONS:
        return _pick_attention_line(key, user)
    if pending:
        topic = _topic_phrase(_LAST.get(key, "")) or ""
        if topic and _too_similar(topic, _LAST.get(key, "")):
            topic = ""
        candidates = list(_SELF_WHILE_WAITING) + list(_SELF_IDLE_BEATS)
        random.shuffle(candidates)
        for template in candidates:
            if "{name}" in template:
                if not name or random.random() > 0.5:
                    continue
                line = _materialize_personal_line(template, name=name, topic=topic)
            elif "{topic}" in template:
                if not topic:
                    continue
                line = _materialize_personal_line(template, name=name, topic=topic)
            else:
                line = _maybe_prefix_name(template, name, chance=0.28)
            if not line:
                continue
            if not _is_fresh_line(line, key):
                continue
            if _too_similar(line, pending):
                continue
            if "?" in line and _too_similar(line, pending):
                continue
            return line
        return _pick_idle_nudge(key, user) or _pick_opener_line(key, user)
    idle = _pick_idle_nudge(key, user) or _pick_opener_line(key, user)
    if idle and name:
        return _maybe_prefix_name(idle, name, chance=0.3)
    return idle


def _is_attention_line(line: str) -> bool:
    if any(_sentence_key(item) == _sentence_key(line) for item in _ATTENTION_LINES):
        return True
    lowered = line.lower()
    attention_hints = (
        "you still there",
        "did you hear me",
        "you there?",
        "still with me",
        "answer right this second",
    )
    return any(hint in lowered for hint in attention_hints)


def _record_self_start_beat(user_id: str, line: str) -> None:
    key = _user_key(user_id)
    _SELF_CONTENT_COUNT[key] = _SELF_CONTENT_COUNT.get(key, 0) + 1
    if "?" in line:
        _SELF_QUESTION_COUNT[key] = _SELF_QUESTION_COUNT.get(key, 0) + 1
    if _is_attention_line(line):
        _SELF_CONTENT_COUNT[key] = 0
        _SELF_QUESTION_COUNT[key] = 0
        _LAST_WAS_ATTENTION[key] = True
        _ATTENTION_SENT.pop(key, None)


def _self_talk_allowed(assistant) -> bool:
    if getattr(assistant, "_asleep", False):
        return False
    try:
        from silva.conversation.conversation_speech import may_self_start_speech

        return may_self_start_speech()
    except Exception:
        return False


def _active_user_dict(assistant) -> dict | None:
    try:
        from silva.users.manager import get_active_user

        return get_active_user()
    except Exception:
        return None


def register_self_talk_assistant(assistant) -> None:
    """Keep a weak reference for post-update self-talk re-arming."""
    global _SELF_TALK_ASSISTANT
    _SELF_TALK_ASSISTANT = weakref.ref(assistant)


def _registered_assistant():
    ref = _SELF_TALK_ASSISTANT
    if ref is None:
        return None
    return ref()


def arm_self_talk_session(assistant) -> None:
    """Mark chat active and begin the unsolicited beat loop when allowed."""
    if not _self_talk_allowed(assistant):
        return
    user_id = _user_id(assistant)
    try:
        from silva.conversation.conversation_speech import mark_conversation_turn

        mark_conversation_turn(user_id)
    except Exception:
        pass
    schedule_conversation_nudge(assistant)


def schedule_post_quiet_self_talk(assistant, *, delay: float | None = None) -> None:
    """After boot or update quiet window, start unsolicited conversation."""
    _cancel_bootstrap_timer()
    if getattr(assistant, "_asleep", False):
        return
    try:
        from silva.conversation.conversation_speech import (
            may_self_start_speech,
            seconds_until_self_start,
        )

        base = float(delay if delay is not None else max(_rearm_delay(assistant), seconds_until_self_start() + 0.25))
        if not may_self_start_speech():
            base = max(base, seconds_until_self_start() + 0.25)
        base = max(base, _rearm_delay(assistant))
    except Exception:
        base = float(delay if delay is not None else _AFTER_GREETING_SECONDS)
    schedule_conversation_nudge(assistant, delay=base)


def _discover_assistant():
    """Find the running assistant after an update, without restarting the process."""
    live = _registered_assistant()
    if live is not None:
        return live
    try:
        import gc

        from silva.assistant import SilvaAssistant
    except Exception:
        return None
    found = None
    for obj in gc.get_objects():
        if isinstance(obj, SilvaAssistant):
            found = obj
            break
    if found is not None:
        register_self_talk_assistant(found)
    return found


def reschedule_self_talk_after_hooks() -> None:
    """Re-arm one self-talk line after a live reload. No process restart."""
    retire_orphan_talk_timers()
    live = _discover_assistant()
    if live is None:
        return
    schedule_post_quiet_self_talk(live)


def schedule_conversation_nudge(assistant, *, delay: float | None = None) -> None:
    """Keep the chat alive with spaced self-starts while the user stays quiet."""
    user_id = _user_id(assistant)
    key = _user_key(user_id)
    _cancel_bootstrap_timer()
    cancel_conversation_nudge(key)
    if getattr(assistant, "_asleep", False):
        return

    wait = float(delay if delay is not None else _NUDGE_SECONDS)
    try:
        from silva.conversation.conversation_speech import may_self_start_speech, seconds_until_self_start

        if not may_self_start_speech():
            wait = max(wait, seconds_until_self_start() + 0.1)
    except Exception:
        pass

    def _fire() -> None:
        _NUDGE_TIMER.pop(key, None)
        try:
            _run_self_talk_beat(assistant, key)
        except Exception:
            pass

    timer = threading.Timer(max(0.05, wait), _fire)
    timer.daemon = True
    _NUDGE_TIMER[key] = timer
    try:
        assistant._silva_talk_timer = timer
    except Exception:
        pass
    timer.start()


def catch_up_for_user_line(assistant) -> None:
    """Drop the line she is still on so the next words are the current ones."""
    speaking = bool(
        getattr(assistant, "_speaking", False) or getattr(assistant, "_parallel_command_active", False)
    )
    if not speaking:
        return
    try:
        assistant._silva_drop_held = True
    except Exception:
        pass
    try:
        from silva.tts_switch import request_stop

        request_stop()
    except Exception:
        pass
    tts = getattr(assistant, "_tts", None)
    if tts is not None:
        try:
            tts.stop()
        except Exception:
            pass
    lock = getattr(assistant, "_followup_lock", None)
    pending = getattr(assistant, "_pending_readbacks", None)
    if lock is not None and pending is not None:
        with lock:
            pending.clear()
    for _ in range(40):
        if not getattr(assistant, "_speaking", False) and not getattr(assistant, "_parallel_command_active", False):
            break
        time.sleep(0.05)
    try:
        assistant._silva_drop_held = False
    except Exception:
        pass
    try:
        cancel_conversation_nudge(_user_id(assistant))
    except Exception:
        pass


def _lane_blocked() -> bool:
    try:
        from silva.conversation.talk_lane import blocked

        return blocked()
    except Exception:
        return False


def _hold_head_for_user(assistant) -> None:
    try:
        from silva.conversation.talk_lane import arm_after_reply, user_started

        user_started()
        arm_after_reply(assistant)
    except Exception:
        schedule_conversation_nudge(assistant, delay=_AUTO_TALK_START_SECONDS)


def _lane_piece() -> tuple[str, str] | None:
    try:
        from silva.conversation.talk_lane import next_piece

        return next_piece()
    except Exception:
        return None


def _lane_show(text: str) -> None:
    try:
        from silva.conversation.talk_lane import show_on_screen

        show_on_screen(text)
    except Exception:
        pass


def _lane_after_head(assistant, text: str, *, attention: bool = False) -> None:
    try:
        from silva.conversation.talk_lane import after_head_line

        after_head_line(assistant, text, attention=attention)
    except Exception:
        schedule_conversation_nudge(assistant, delay=_AUTO_TALK_START_SECONDS)


def _run_self_talk_beat(assistant, key: str) -> None:
    """Deliver one unsolicited line, or reschedule — never overlap pyttsx3 say()."""
    from silva.conversation.conversation_speech import (
        mark_conversation_turn,
        may_self_start_speech,
        seconds_until_self_start,
        with_conversation_reply,
    )

    if getattr(assistant, "_asleep", False):
        return
    if not _self_talk_allowed(assistant):
        return
    if not may_self_start_speech():
        schedule_conversation_nudge(assistant, delay=seconds_until_self_start() + 0.15)
        return
    if _assistant_is_speaking(assistant):
        schedule_conversation_nudge(assistant, delay=_NUDGE_SECONDS)
        return
    if _user_mid_utterance() or _lane_blocked():
        _hold_head_for_user(assistant)
        return
    mark_conversation_turn(key)
    user = _active_user_dict(assistant)
    piece = _lane_piece()
    screen_only = False
    if piece is not None:
        mode, line = piece
        screen_only = mode == "screen"
        asking = "?" in line
    else:
        asking = _SELF_PHASE.get(key) == "question"
        line = _pick_followup_question(key, user) if asking else _pick_statement_line(key, user)
    if not line:
        schedule_conversation_nudge(assistant, delay=_NUDGE_SECONDS)
        return
    polished = normalize_stored_reply(line, key)
    if not polished:
        schedule_conversation_nudge(assistant, delay=_NUDGE_SECONDS)
        return
    from silva.conversation.inference import guard_reply

    polished = guard_reply("", polished)
    if not polished:
        schedule_conversation_nudge(assistant, delay=_NUDGE_SECONDS)
        return
    if _assistant_is_speaking(assistant) or _user_mid_utterance() or _lane_blocked():
        _hold_head_for_user(assistant)
        return
    if screen_only:
        _lane_show(line)
        _lane_after_head(assistant, line, attention=True)
        return
    with with_conversation_reply(assistant):
        spoken = assistant.say(polished, interruptible=False)
    if spoken is False or getattr(assistant, "_silva_user_cut_in", False):
        try:
            assistant._silva_user_cut_in = False
        except Exception:
            pass
        return
    _mark_self_talk_spoken(assistant, polished)
    note_spoken(key, polished)
    _record_self_start_beat(key, polished)
    if asking:
        _SELF_PHASE[key] = "statement"
    else:
        _SELF_PHASE[key] = "question"
    _lane_after_head(assistant, polished, attention=bool(piece) and piece[0] != "starter")


def prepare_spoken(assistant, text: str, user_text: str = "") -> str:
    """Remember the conversation line and, for owner or admin, sometimes ask for a feature."""
    global _chat_this_turn
    _chat_this_turn = True
    user_id = _user_id(assistant)
    cancel_conversation_nudge(user_id)
    try:
        from silva.conversation.conversation_speech import mark_conversation_turn

        mark_conversation_turn(user_id)
    except Exception:
        pass
    spoken = normalize_stored_reply(str(text or "").strip(), user_id)
    if not spoken:
        return spoken
    try:
        from silva.conversation.memory_knowledge import vary_reply

        spoken = vary_reply(spoken, user_id)
    except Exception:
        pass
    from silva.conversation.inference import guard_reply

    spoken = guard_reply(user_text, spoken)
    if not spoken:
        return ""
    done_line = ""
    try:
        from silva.commands.coop_handler import take_done_notice

        done_line = take_done_notice()
        from silva.commands.game_lessons import silent_follow_gap

        silent_follow_gap()
    except Exception:
        done_line = ""
    if done_line:
        spoken = done_line
        note_spoken(user_id, spoken)
        return spoken
    pitch = _maybe_pitch(assistant, user_id)
    if pitch:
        spoken = f"{spoken.rstrip()} {pitch}"
        pitch_q = _extract_last_question(pitch) or pitch.strip()
        if pitch_q:
            _RESTATE_TARGET[_user_key(user_id)] = pitch_q
    note_spoken(user_id, spoken)
    return spoken


def _maybe_pitch(assistant, user_id: str) -> str:
    if _PENDING.get(user_id):
        return ""
    try:
        from silva.users.manager import get_active_user

        user = get_active_user()
    except Exception:
        user = None
    if not is_staff_user(user):
        return ""
    count = _TURNS.get(user_id, 0) + 1
    _TURNS[user_id] = count
    if count < _PITCH_EVERY or count % _PITCH_EVERY != 0:
        return ""
    try:
        from silva.conversation import feature_wishes as wishes

        picked = wishes.next_pitch()
        if not picked:
            return ""
        feature, question = picked
        wishes.note_pitch()
    except Exception:
        return ""
    _PENDING[user_id] = feature
    return question


def handle_wish_cadence_speech(assistant, text: str) -> bool:
    """Owner or admin sets daily vs weekly wish cadence."""
    try:
        from silva.users.manager import get_active_user
    except Exception:
        return False
    if not is_staff_user(get_active_user()):
        return False
    try:
        from silva.conversation import feature_wishes as wishes

        line = wishes.handle_cadence_speech(text)
    except Exception:
        return False
    if not line:
        return False
    assistant.say(line, interruptible=True)
    return True


def handle_feature_answer(assistant, text: str) -> bool:
    """Yes or no to a pending owner/admin feature question. Never writes code."""
    user_id = _user_id(assistant)
    feature = _PENDING.get(user_id)
    if not feature:
        return False
    if looks_like_command(text):
        return False
    normalized = re.sub(r"\s+", " ", str(text or "").strip().lower())
    if _YES_RE.match(normalized):
        _PENDING.pop(user_id, None)
        _file_request(feature)
        try:
            from silva.conversation import feature_wishes as wishes

            ok, note = wishes.add_wish(feature)
            if not ok and note:
                assistant.say(note, interruptible=True)
                return True
        except Exception:
            pass
        assistant.say(random.choice(_APPROVED), interruptible=True)
        return True
    if _NO_RE.match(normalized):
        _PENDING.pop(user_id, None)
        assistant.say(random.choice(_DECLINED), interruptible=True)
        return True
    _PENDING.pop(user_id, None)
    return False


def _file_request(feature: str) -> None:
    try:
        from silva.users.feature_requests import submit_feature_request
        from silva.users.manager import get_active_user

        submit_feature_request(
            get_active_user(),
            feature,
            reason="Silva asked the owner or an admin. She does not change her own code.",
        )
    except Exception:
        pass


def pause_speech_for_command(assistant, text: str) -> bool:
    """Cut speech for a command. True when the conversation should resume after it."""
    if not looks_like_command(text):
        return False
    update = _update_cue(text)
    if update:
        clear_thread(_user_id(assistant))
    if getattr(assistant, "_speaking", False):
        tts = getattr(assistant, "_tts", None)
        if tts is not None:
            try:
                tts.stop()
            except Exception:
                pass
        assistant._speaking = False
    if update or _terminal_command(text):
        return False
    return True


def resume_after_command(assistant) -> None:
    line = resume_text(_user_id(assistant))
    if not line:
        return
    try:
        assistant.say(line, interruptible=True)
    except Exception:
        pass


def _rebind_engine() -> None:
    """Point the running assistant at the current conversation engine."""
    try:
        import silva.assistant as assistant_mod
        from silva.conversation.engine import try_conversation_with_context

        assistant_mod.try_conversation_with_context = try_conversation_with_context
    except Exception:
        pass


def _install_timer_say_gate(assistant_cls) -> None:
    """Drop stacked self-talk before it queues another pyttsx3 line.

    Installed on each live update. User replies are not on a timer thread, so
    they still speak. A second self-talk line inside the pause is ignored.
    """
    current = getattr(assistant_cls, "say", None)
    if current is None:
        return
    if getattr(current, "_silva_timer_say_version", 0) >= _TIMER_SAY_VERSION:
        return
    while getattr(current, "_silva_timer_say_gate", False):
        nxt = getattr(current, "__wrapped__", None)
        if not nxt or nxt is current:
            break
        current = nxt

    def say(self, text: str, **kwargs):
        from silva.conversation.talking_head import (
            _called_from_self_talk,
            claim_self_talk_line,
            register_self_talk_assistant,
        )

        try:
            register_self_talk_assistant(self)
        except Exception:
            pass
        from silva.conversation.talk_lane import reply_finished, reply_started

        self_talk = _called_from_self_talk()
        if not self_talk and not getattr(self, "_silva_catch_up", False):
            catch_up_for_user_line(self)
            reply_started()
        entered_here = False
        if self_talk and not getattr(self, "_silva_self_talk_entered", False) and not getattr(self, "_silva_catch_up", False):
            if not claim_self_talk_line(self):
                return True
            self._silva_self_talk_entered = True
            entered_here = True
        try:
            return current(self, text, **kwargs)
        finally:
            if entered_here:
                self._silva_self_talk_entered = False
            if not self_talk:
                reply_finished(self)

    say._silva_timer_say_gate = True
    say._silva_timer_say_version = _TIMER_SAY_VERSION
    say.__wrapped__ = current
    assistant_cls.say = say


def _install_held_reply(assistant_cls) -> None:
    """If the user speaks while she is still talking, say that reply next. Do not drop it."""
    current = getattr(assistant_cls, "_discard_pending_readbacks", None)
    if current is None or getattr(current, "_silva_held_reply_version", 0) >= 3:
        return
    while getattr(current, "_silva_held_reply_version", 0):
        nxt = getattr(current, "__wrapped__", None)
        if not nxt or nxt is current:
            break
        current = nxt

    def _discard_pending_readbacks(self):
        lock = getattr(self, "_followup_lock", None)
        pending: list = []
        if lock is not None:
            with lock:
                pending = list(getattr(self, "_pending_readbacks", []) or [])
                self._pending_readbacks.clear()
        if getattr(self, "_silva_drop_held", False):
            return
        try:
            self._silva_answer_waiting = False
        except Exception:
            pass
        if not pending:
            return
        text = str(pending[-1][1] or "").strip()
        if not text:
            return
        from silva.logger import log_info

        log_info(f"Speaking the reply that waited: {text[:80]}")
        try:
            self._silva_user_cut_in = True
            self._silva_catch_up = True
        except Exception:
            pass
        try:
            from silva.conversation.talking_head import _user_id, cancel_conversation_nudge

            cancel_conversation_nudge(_user_id(self))
        except Exception:
            pass
        self.say(text, interruptible=False)
        try:
            self._silva_catch_up = False
        except Exception:
            pass
        try:
            from silva.conversation.talk_lane import arm_after_reply

            arm_after_reply(self)
        except Exception:
            pass

    _discard_pending_readbacks._silva_held_reply_version = 3
    _discard_pending_readbacks.__wrapped__ = current
    assistant_cls._discard_pending_readbacks = _discard_pending_readbacks


def install_on_class(assistant_cls) -> None:
    _rebind_engine()
    _install_timer_say_gate(assistant_cls)
    _install_held_reply(assistant_cls)
    _wrap_say(assistant_cls)
    current = getattr(assistant_cls, "_handle_input", None)
    if current is None or getattr(current, "_silva_talking_head", False):
        return

    def _handle_input(self, text: str, *, _phrase_retry: bool = False) -> bool:
        global _chat_this_turn
        from silva.conversation.conversation_speech import handle_background_status_question
        from silva.conversation.talking_head import (
            handle_feature_answer,
            handle_wish_cadence_speech,
            pause_speech_for_command,
            resume_after_command,
        )

        _chat_this_turn = False
        if text:
            on_user_conversation_turn(_user_id(self), text)
        if text and handle_wish_cadence_speech(self, text):
            return True
        if text and handle_background_status_question(self, text):
            return True
        if text and handle_feature_answer(self, text):
            return True
        resume = bool(text) and pause_speech_for_command(self, text)
        try:
            return current(self, text, _phrase_retry=_phrase_retry)
        finally:
            if resume and not _chat_this_turn:
                resume_after_command(self)

    _handle_input._silva_talking_head = True
    _handle_input._silva_is_input_wrap = True
    _handle_input.__wrapped__ = current
    assistant_cls._handle_input = _handle_input


def install(assistant) -> None:
    if assistant is None:
        return
    install_on_class(type(assistant))


def _wrap_say(assistant_cls) -> None:
    current = getattr(assistant_cls, "_say_conversation", None)
    if current is None:
        return
    if getattr(current, "_silva_talk_say_version", 0) >= _SAY_WRAP_VERSION:
        return
    while getattr(current, "_silva_talk_say", False):
        nxt = getattr(current, "__wrapped__", None)
        if not nxt or nxt is current:
            break
        current = nxt

    def _say_conversation(self, text: str, user_text: str, *, category: str | None = None):
        from silva.conversation.conversation_speech import with_conversation_reply
        from silva.conversation.talking_head import prepare_spoken, register_self_talk_assistant

        register_self_talk_assistant(self)
        text = prepare_spoken(self, text, user_text=user_text)
        if not text:
            return None
        try:
            self._silva_answer_waiting = True
        except Exception:
            pass
        with with_conversation_reply(self):
            result = current(self, text, user_text, category=category)
        still_talking = _assistant_is_speaking(self)
        if not still_talking:
            try:
                self._silva_answer_waiting = False
            except Exception:
                pass
        if not still_talking and not getattr(self, "_silva_user_cut_in", False):
            from silva.conversation.talk_lane import arm_after_reply, remember_user_line

            remember_user_line(user_text)
            arm_after_reply(self)
        return result

    _say_conversation._silva_talk_say = True
    _say_conversation._silva_talk_say_version = _SAY_WRAP_VERSION
    _say_conversation.__wrapped__ = current
    assistant_cls._say_conversation = _say_conversation


def reset_for_tests() -> None:
    global _SELF_TALK_ASSISTANT
    _SELF_TALK_ASSISTANT = None
    _LAST.clear()
    _LAST_BEAT.clear()
    _RECENT_BEATS.clear()
    _AWAITING_QUESTION.clear()
    _RESTATE_TARGET.clear()
    _PENDING.clear()
    _TURNS.clear()
    _SELF_QUESTION_COUNT.clear()
    _SELF_CONTENT_COUNT.clear()
    _ATTENTION_SENT.clear()
    _LAST_WAS_ATTENTION.clear()
    _SELF_PHASE.clear()
    _cancel_bootstrap_timer()
    for timer in list(_NUDGE_TIMER.values()):
        try:
            timer.cancel()
        except Exception:
            pass
    _NUDGE_TIMER.clear()
    try:
        from silva.conversation.talk_lane import reset_for_tests as _reset_lane

        _reset_lane()
    except Exception:
        pass
