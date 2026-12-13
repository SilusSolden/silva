from __future__ import annotations

import re

from silva.config import load_config
from silva.logger import log_info

_ABOUT_HER_RE = re.compile(
    r"\b(?:why did you|why are you|why do you|are you|do you hear|can you hear|"
    r"what i said|i said|not what|who are you|your name|about yourself|about you|"
    r"silva|live chat|system panel)\b",
    re.I,
)

_INFORMATION_SHAPE_RE = re.compile(
    r"\b(?:tell me(?: anything| something)? about|"
    r"what(?:'s| is| are)|who(?:'s| is)|"
    r"information (?:on|about)|info (?:on|about)|"
    r"anything about|something about|"
    r"do you know (?:about |what )?(?:a |an |the )?|"
    r"what do you know about|explain|describe)\b",
    re.I,
)
_TOPIC_RES = (
    re.compile(
        r"^(?:(?:can|could|would|will) you (?:please )?)?"
        r"(?:tell me )?(?:anything |something )?(?:about |on )(.+)$",
        re.I,
    ),
    re.compile(r"^(?:what(?:'s| is| are)|who(?:'s| is)|whats) (.+)$", re.I),
    re.compile(r"^(?:information|info) (?:on|about) (.+)$", re.I),
    re.compile(r"^(?:do you know|what do you know) (?:about |what )?(?:a |an |the )?(.+)$", re.I),
    re.compile(r"^(?:explain|describe) (.+)$", re.I),
)

_REJECT_TOPICS = frozenset(
    {
        "by the way",
        "that",
        "this",
        "it",
        "you",
        "yourself",
        "silva",
        "the options",
        "available options",
        "whatever",
        "something",
        "anything",
    }
)


def _clean_topic(topic: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(topic or "")).strip(" ?.")
    cleaned = re.sub(r"^(?:the|a|an|your|my)\s+", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s+(?:right now|please|for me)$", "", cleaned, flags=re.I).strip()
    return cleaned


def unknown_information_topic(text: str) -> str:
    value = re.sub(r"\s+", " ", str(text or "").strip())
    if not value:
        return ""
    if not bool(load_config().get("unknown_information_wikipedia_fallback_enabled", True)):
        return ""
    if _ABOUT_HER_RE.search(value):
        return ""

    from silva.commands.help_phrases import is_capability_ask, is_feature_detail_ask, is_help_request
    from silva.conversation.correction_repair import is_correction_repair_command, parse_correction

    if is_correction_repair_command(value) or parse_correction(value):
        return ""
    if is_help_request(value) or is_feature_detail_ask(value) or is_capability_ask(value):
        return ""
    if not _INFORMATION_SHAPE_RE.search(value):
        return ""
    try:
        from silva.commands.math_phrases import is_math_command
        from silva.commands.news_phrases import is_news_command
        from silva.commands.weather_forecast_phrases import is_weather_forecast_command

        if is_math_command(value) or is_news_command(value) or is_weather_forecast_command(value):
            return ""
    except Exception:
        pass

    topic = ""
    for pattern in _TOPIC_RES:
        match = pattern.match(value)
        if match:
            topic = _clean_topic(match.group(1))
            break
    if not topic or topic.lower() in _REJECT_TOPICS:
        return ""
    if topic.lower() in {"weather", "the weather", "news", "my news"}:
        return ""
    if re.search(r"\b(?:weather|forecast)\b", topic, re.I) and not re.search(
        r"\b(?:game|gta|minecraft|fortnite)\b", topic, re.I
    ):
        return ""
    if len(topic.split()) > 12:
        return ""
    return topic


def _saved_game_name() -> str:
    try:
        from silva.commands.game_library import STORE_FILE
        import json

        data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return ""
    if not isinstance(data, dict):
        return ""
    games = data.get("games") if isinstance(data.get("games"), dict) else {}
    record = games.get(str(data.get("current") or "")) or {}
    return str(record.get("name") or "").strip()


def _script_answer(text: str, topic: str) -> str:
    try:
        from silva.commands.game_library import answer_owned_game, answer_playing_now, answer_saved_game

        for answer in (answer_playing_now, answer_owned_game, answer_saved_game):
            line = answer(text)
            if line:
                return line
    except Exception:
        pass
    try:
        from silva.commands.knowledge_store import read_saved

        found = read_saved(topic)
    except Exception:
        found = None
    if found:
        body, path = found
        spoken = re.sub(r"\s+", " ", body).strip()
        if len(spoken) > 500:
            spoken = spoken[:499].rsplit(" ", 1)[0]
        return f"From what I already saved about {topic}: {spoken}"
    return ""


def handle_unknown_information_speech(assistant, text: str) -> bool:
    topic = unknown_information_topic(text)
    if not topic:
        return False

    saved = _script_answer(text, topic)
    if saved:
        log_info(f"Information from a saved script: {topic[:120]}")
        assistant.say(saved, interruptible=True)
        return True

    query = topic
    game = _saved_game_name()
    if game and game.lower() not in topic.lower():
        query = f"{topic} in {game}"

    from silva.commands.knowledge_skim import skim_topic

    result = skim_topic(query)
    if result.spoken:
        log_info(f"Information skim: {query[:120]}")
        assistant.say(f"I looked up {query}. {result.spoken}", interruptible=True)
    else:
        assistant.say(f"I could not find a clear answer for {query}.", interruptible=False)
    return True
