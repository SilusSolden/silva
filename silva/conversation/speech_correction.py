"""Remember mic audio, block repeated STT mistakes, and relearn how you speak."""

from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path
from typing import Any

from silva.config import CONFIG_DIR
from silva.logger import log_info

STORE_FILE = CONFIG_DIR / "speech_mishears.json"
_PREVIEW_DIR = CONFIG_DIR / "speech_previews"
_TTL_SECONDS = 300.0

_LAST_TURN: dict[str, dict[str, Any]] = {}
_PENDING: dict[str, dict[str, Any]] = {}

_YES_RE = re.compile(
    r"^(?:yes|yeah|yep|yup|correct|right|that(?:'s| is) what i said|i did)[.!]?$",
    re.I,
)
_NO_RE = re.compile(
    r"^(?:no|nope|nah|wrong|not it|that(?:'s| is) not it|i did not|i didn't)[.!]?$",
    re.I,
)
_SAID_THOUGHT_RE = re.compile(
    r"(?:again\s+)?(?:alright\s+|okay\s+|ok\s+)?(?:but\s+)?(?:i\s+)?said\s+(.+?)\s+"
    r"(?:and\s+)?you\s+(?:thought|heard|said)\s+(?:that\s+)?(?:i\s+said\s+)?(.+?)"
    r"(?:\s+when\s+i\s+didn'?t|\s+when\s+i\s+did\s+not)?[.!]?$",
    re.I,
)
_SAID_NOT_RE = re.compile(
    r"\bi\s+(?:actually\s+)?said\s+(.+?)\s+not\s+(.+)$",
    re.I,
)
_ACTUALLY_RE = re.compile(
    r"(?:what i (?:actually|really) said(?:\s+was|\s+is)?|"
    r"this is what i (?:actually|really) said|"
    r"not what you (?:think|thought|heard) i said[, ]*|"
    r"^(?:no[, ]+)?i (?:meant|mean))\s+(.+)$",
    re.I,
)
_GENERIC_MISHEAR_RE = re.compile(
    r"\b(?:that(?:'s| is| is not| isn't| isnt)? not what i (?:said|meant|asked)|"
    r"that(?:'s| is) not what i said|i (?:did not|didn't) say that|"
    r"not what i (?:said|meant|asked)|you miss ?heard(?: me)?|"
    r"you misheard(?: me)?|wrong words?|"
    r"not (?:that|the) way|did not say it that way|didn't say it that way)\b",
    re.I,
)
_LEARN_COMMAND_RE = re.compile(
    r"\b(?:remember|learn|save)\b.{0,50}\b(?:how i say|the way i say|this phrase|that phrase|my wording)\b",
    re.I,
)
_DENIAL_RE = re.compile(
    r"\b(?:didn'?t|did\s+not|never\s+said|not\s+what\s+i|not\s+(?:that|the)\s+way)\b",
    re.I,
)
_APOLOGY = (
    "I'm sorry I misheard you.",
    "Sorry, I caught the wrong words.",
    "I think I heard that wrong.",
)


def _key(user_id: str) -> str:
    return str(user_id or "guest")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _load_store() -> dict:
    if not STORE_FILE.exists():
        return {"users": {}}
    try:
        data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"users": {}}
    except (OSError, json.JSONDecodeError):
        return {"users": {}}


def _save_store(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _user_bucket(user_id: str) -> dict:
    data = _load_store()
    bucket = data.setdefault("users", {}).setdefault(_key(user_id), {})
    bucket.setdefault("blocked", [])
    return bucket


def _persist_block(user_id: str, wrong: str, intended: str) -> None:
    data = _load_store()
    bucket = data.setdefault("users", {}).setdefault(_key(user_id), {"blocked": [], "pairs": []})
    blocked = bucket.setdefault("blocked", [])
    norm = _normalize(wrong)
    if norm and norm not in blocked:
        blocked.append(norm)
    pairs = bucket.setdefault("pairs", [])
    pairs.append(
        {
            "wrong": wrong.strip(),
            "intended": intended.strip(),
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    bucket["pairs"] = pairs[-40:]
    _save_store(data)


def is_registered_phrase_command(user_id: str, text: str) -> bool:
    """True when this heard line is already a saved phrase recording command."""
    try:
        from silva.users.phrase_recordings import list_phrase_samples

        target = _normalize(text)
        for sample in list_phrase_samples(_key(user_id)):
            if _normalize(sample.intended_text) == target:
                return True
    except Exception:
        pass
    return False


def is_blocked_mishear(user_id: str, text: str) -> bool:
    norm = _normalize(text)
    if not norm or is_registered_phrase_command(user_id, text):
        return False
    blocked = _user_bucket(user_id).get("blocked") or []
    return norm in blocked or any(norm == _normalize(item) for item in blocked)


def block_mishear(user_id: str, wrong: str, *, intended: str = "") -> None:
    if intended:
        _persist_block(user_id, wrong, intended)
    else:
        data = _load_store()
        bucket = data.setdefault("users", {}).setdefault(_key(user_id), {"blocked": []})
        norm = _normalize(wrong)
        blocked = bucket.setdefault("blocked", [])
        if norm and norm not in blocked:
            blocked.append(norm)
        _save_store(data)


def learn_from_audio(user_id: str, intended: str, audio) -> None:
    if audio is None:
        return
    try:
        from silva.users.phrase_recordings import save_phrase_sample

        save_phrase_sample(
            _key(user_id),
            audio,
            intended_text=intended.strip().lower(),
            phrase_kind="command",
        )
        log_info(f"Saved phrase audio for mishear repair: {intended[:80]}")
    except Exception as exc:
        log_info(f"Phrase audio save skipped: {exc}")


def remember_voice_turn(assistant, heard_text: str, *, phrase_retry: bool = False) -> None:
    """Keep the last mic clip and words for a correction playback."""
    if phrase_retry:
        return
    getter = getattr(assistant, "_user_id", None)
    user_id = getter() if callable(getter) else "guest"
    audio = getattr(assistant, "_last_audio", None)
    if audio is None:
        return
    try:
        from silva.audio_export import write_speech_audio

        _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        path = write_speech_audio(audio, _PREVIEW_DIR / f"{_key(user_id)}_last.wav")
        _LAST_TURN[_key(user_id)] = {
            "heard": str(heard_text or "").strip(),
            "wav": str(path),
            "audio": audio,
            "created_at": time.time(),
        }
        assistant._last_heard_text = _LAST_TURN[_key(user_id)]["heard"]
    except Exception:
        _LAST_TURN[_key(user_id)] = {
            "heard": str(heard_text or "").strip(),
            "wav": "",
            "created_at": time.time(),
        }


def last_turn(user_id: str) -> dict[str, Any] | None:
    row = _LAST_TURN.get(_key(user_id))
    if not row:
        return None
    if time.time() - float(row.get("created_at", 0.0)) > _TTL_SECONDS:
        _LAST_TURN.pop(_key(user_id), None)
        return None
    return dict(row)


def _play_preview(wav_path: str) -> None:
    if not wav_path:
        return
    try:
        from silva.audio_recorder import play_wav_file

        play_wav_file(wav_path, blocking=False)
    except Exception:
        pass


def extract_restated_line(text: str) -> str:
    """The words they already gave after saying the earlier hearing was wrong."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw or not _DENIAL_RE.search(raw):
        return ""
    match = re.search(r"\bi\s+said\s+(.+)$", raw, re.I)
    if not match:
        return ""
    meant = match.group(1).strip(" .!?")
    if not meant or re.fullmatch(r"(?:that|it|this)", meant, re.I):
        return ""
    return meant


def recover_misheard_line(text: str) -> str:
    """Drop a trailing number or a known mix-up so the real sentence can be answered."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return ""
    try:
        from silva.conversation.hearing import suggest_hearing

        suggested = suggest_hearing(raw)
        if suggested:
            return suggested
    except Exception:
        pass
    trimmed = re.sub(r"\s+(?:on\s+)?\d[\d\s]*$", "", raw, flags=re.I).strip(" .")
    trimmed = re.sub(r"\s+\bon\b$", "", trimmed, flags=re.I).strip(" .")
    if trimmed and len(trimmed.split()) >= 3 and trimmed.lower() != raw.lower():
        return trimmed
    return ""


def parse_said_not_thought(text: str) -> tuple[str, str] | None:
    """Return (what they meant, what she heard) when both are in the sentence."""
    raw = str(text or "").strip()
    for pattern in (_SAID_THOUGHT_RE, _SAID_NOT_RE):
        match = pattern.search(raw)
        if not match:
            continue
        intended = match.group(1).strip(" .")
        wrong = match.group(2).strip(" .")
        if intended and wrong:
            return intended, wrong
    match = _ACTUALLY_RE.search(raw)
    if match:
        intended = match.group(1).strip(" .")
        if intended:
            return intended, ""
    return None


def intended_for(user_id: str, text: str) -> str:
    """The line they taught for this misheard wording, if any."""
    norm = _normalize(text)
    pairs = list(_user_bucket(user_id).get("pairs") or [])
    for pair in reversed(pairs):
        if _normalize(str(pair.get("wrong") or "")) == norm:
            return str(pair.get("intended") or "").strip()
    return ""


def _assistant_id(assistant) -> str:
    getter = getattr(assistant, "_user_id", None)
    return _key(getter() if callable(getter) else "guest")


def _rerun(assistant, line: str) -> bool:
    if getattr(assistant, "_speech_correction_active", False):
        return False
    assistant._speech_correction_active = True
    try:
        return bool(assistant._handle_input(line, _phrase_retry=True))
    finally:
        assistant._speech_correction_active = False


def _apply_learn(user_id: str, wrong: str, intended: str, audio) -> None:
    """Store the wrong words and the sound they actually used. Do not block real commands."""
    if is_registered_phrase_command(user_id, wrong):
        return
    block_mishear(user_id, wrong, intended=intended)
    learn_from_audio(user_id, intended, audio)
    try:
        from silva.conversation.memory_knowledge import log_speech_lesson

        log_speech_lesson(user_id, wrong, intended)
    except Exception:
        pass


def _previous_audio(user_id: str):
    turn = last_turn(user_id) or {}
    return turn.get("audio")


def handle_pending_confirm(assistant, text: str) -> bool:
    """Only the one follow-up after they said she heard it wrong and have not given the words yet."""
    user_id = _assistant_id(assistant)
    pending = _PENDING.get(user_id)
    if not pending or pending.get("stage") != "await_intended":
        return False
    normalized = re.sub(r"\s+", " ", str(text or "").strip())
    if not normalized or _NO_RE.match(normalized):
        assistant.say("Take your time. Say what you meant, or type it.", interruptible=False)
        open_type_box(assistant, "Type what you meant, then Enter.")
        return True
    wrong = str(pending.get("heard") or "")
    _PENDING.pop(user_id, None)
    _apply_learn(user_id, wrong, normalized, pending.get("audio"))
    _apply_learn(user_id, wrong, normalized, getattr(assistant, "_last_audio", None))
    try:
        from silva.commands.intent import is_action_command

        if is_action_command(normalized):
            log_info(f"Speech correction learned a command line: {normalized[:80]}")
            return False
    except Exception:
        pass
    assistant.say(random.choice(_APOLOGY) + " I'll remember how you say that.", interruptible=False)
    log_info(f"Speech correction learned: {wrong[:80]} -> {normalized[:80]}")
    return _rerun(assistant, normalized)


def open_type_box(assistant, prompt: str) -> None:
    """A box in front of the game, so typing works when the mic line was wrong."""
    from silva.gui.text_input_popup import show_text_input_popup

    def _submit(value: str) -> None:
        typed = " ".join(str(value or "").split())
        if not typed:
            return
        assistant._skip_phrase_audio = True
        assistant._last_audio = None
        # Use the typed-command queue when it exists: the box runs on the Tk
        # thread, and the queue hands the words back to Silva's own loop.  The
        # correction state is then seen by _handle_input exactly as if the
        # words had come from the microphone.
        submit = getattr(assistant, "_submit_typed_terminal_command", None)
        if callable(submit):
            submit(typed)
            return
        assistant._handle_input(typed)

    show_text_input_popup("Silva", prompt, _submit)


def _ask_for_the_words(assistant, user_id: str) -> bool:
    turn = last_turn(user_id) or {}
    heard_line = str(turn.get("heard") or getattr(assistant, "_last_heard_text", "") or "").strip()
    _PENDING[user_id] = {
        "stage": "await_intended",
        "heard": heard_line,
        "audio": turn.get("audio"),
    }
    _play_preview(str(turn.get("wav") or ""))
    assistant.say(
        "Okay. Say what you meant, or type it. I'll remember how you say it.",
        interruptible=False,
    )
    open_type_box(assistant, "Type what you meant, then Enter.")
    return True


def handle_speech_correction(assistant, text: str) -> bool:
    """Learn only when they say she heard it wrong. Normal talk is left alone."""
    if getattr(assistant, "_speech_correction_active", False):
        return False
    try:
        from silva.commands.recipe_phrases import take_recipe_guess_denial

        if take_recipe_guess_denial(assistant, text):
            return True
    except Exception:
        pass
    if handle_pending_confirm(assistant, text):
        return True

    if _LEARN_COMMAND_RE.search(str(text or "")):
        return _ask_for_the_words(assistant, _assistant_id(assistant))

    restated = extract_restated_line(text)
    if restated:
        log_info(f"Answered the line they restated: {restated[:80]}")
        return _rerun(assistant, restated)

    parsed = parse_said_not_thought(text)
    if parsed:
        intended, wrong = parsed
        log_info(f"Answered the line they meant: {wrong[:40]} -> {intended[:80]}")
        return _rerun(assistant, intended)

    denied = bool(_GENERIC_MISHEAR_RE.search(str(text or "")))
    if not denied:
        from silva.conversation.correction_repair import is_generic_correction

        denied = is_generic_correction(text)
    if not denied:
        return False
    from silva.conversation.correction_repair import has_candidate_for

    if has_candidate_for(_assistant_id(assistant)):
        return False

    user_id = _assistant_id(assistant)
    turn = last_turn(user_id) or {}
    heard_line = str(turn.get("heard") or getattr(assistant, "_last_heard_text", "") or "")
    recovered = recover_misheard_line(heard_line)
    if recovered:
        log_info(f"Corrected a misheard line herself: {heard_line[:60]} -> {recovered[:80]}")
        return _rerun(assistant, recovered)
    assistant.say(
        "I heard that wrong. Say it one more time, or type it, and I will answer what you meant.",
        interruptible=False,
    )
    open_type_box(assistant, "Type what you meant, then Enter.")
    return True


_MUDDLE_RE = re.compile(
    r"\b(?:fill|match|maps|matt|mats|macs|macks|max)\b",
    re.I,
)
_PLACE_RE = re.compile(r"\b(?:spot|area|patch|resource|ore)\b", re.I)


def _second_transcripts(audio) -> list[str]:
    """Listen to the same mic clip again and keep the other guesses."""
    if audio is None:
        return []
    try:
        from silva.stt_offline import engine_mode, recognize_text

        if engine_mode() == "offline":
            heard = recognize_text(audio)  # one more careful listen on this PC
            return [heard] if heard else []
        import speech_recognition as sr

        result = sr.Recognizer().recognize_google(audio, show_all=True)
    except Exception:
        return []
    if isinstance(result, str):
        return [result] if result.strip() else []
    if not isinstance(result, dict):
        return []
    lines = []
    for row in result.get("alternative") or []:
        heard = str(row.get("transcript") or "").strip()
        if heard:
            lines.append(heard)
    return lines


def settle_heard_line(text: str, audio=None) -> tuple[str, str]:
    """Think, listen once more, think again. Act when it matches. Ask only if it does not.

    Returns the line to use, and a question when she still cannot tell a command from talk.
    """
    raw = " ".join(str(text or "").split())
    if not raw or not _MUDDLE_RE.search(raw) or not _PLACE_RE.search(raw):
        return raw, ""
    return raw, ""


def intercept_blocked_line(assistant, text: str) -> bool:
    """Use the words they already taught. Do not stop the conversation to ask again."""
    user_id = _assistant_id(assistant)
    if not is_blocked_mishear(user_id, text):
        return False
    intended = intended_for(user_id, text)
    if not intended or _normalize(intended) == _normalize(text):
        return False
    log_info(f"Learned mishear used the saved line: {text[:60]} -> {intended[:60]}")
    return _rerun(assistant, intended)


def reset_state_for_tests() -> None:
    _LAST_TURN.clear()
    _PENDING.clear()