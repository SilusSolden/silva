"""Recipe command phrase matching. Only active when explicitly asked."""

from __future__ import annotations

import re
from dataclasses import dataclass

from silva.commands.measurement_phrases import is_measurement_command


@dataclass
class RecipeSpeech:
    action: str
    query: str = ""
    store: bool = False
    heard: str = ""


_OPEN_RE = (
    "open recipe organizer",
    "open the recipe organizer",
    "recipe organizer",
    "recipe book",
    "open recipe book",
    "my recipes",
    "show my recipes",
    "list my recipes",
    "show recipe list",
    "recipe list",
    "view recipes",
)

_ADD_RE = (
    "add recipe",
    "add a recipe",
    "new recipe",
    "create recipe",
    "create a recipe",
    "save recipe",
    "store recipe",
    "write recipe",
    "record recipe",
)

_LOOKUP_RE = (
    "look up recipe",
    "look up a recipe",
    "find recipe",
    "find a recipe",
    "search recipe",
    "search for recipe",
    "search recipes",
    "find recipes",
    "web recipe",
    "internet recipe",
)

_VIEW_EXACT = (
    "view this item",
    "view the item",
    "look at this item",
    "look at the item",
    "scan this item",
    "scan the item",
    "read this label",
    "read the label",
    "view this label",
    "view the label",
    "what is this item",
    "whats this item",
    "what is this food",
    "whats this food",
)

_LOOKUP_THIS = (
    "look up this recipe",
    "look up the recipe",
    "find this recipe",
    "find the recipe",
    "how do i make this",
    "how to make this",
    "how is this made",
    "make this from scratch",
    "how do i make this from scratch",
    "how to make this from scratch",
)

_SAVE_EXACT = (
    "save this recipe",
    "store this recipe",
    "save the recipe",
    "keep this recipe",
)

_DELETE_RE = (
    "delete recipe",
    "remove recipe",
)

_EXPAND_RE = (
    "tell me about recipe",
    "tell me more about recipe",
    "recipe details",
    "recipe information",
    "what is in recipe",
    "what does recipe",
)

_NUTRITION_RE = (
    "recipe nutrition",
    "nutritional value",
    "nutrition info",
    "calories in recipe",
    "recipe calories",
)


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_prefixes(text: str) -> str:
    cleaned = text
    for prefix in (
        "please ", "silva ", "hey silva ", "can you ", "could you ", "would you ",
        "i want to ", "i'd like to ", "help me ", "show me ", "open ",
    ):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
    return cleaned.strip()


def _extract_after(text: str, prefixes: tuple[str, ...]) -> str | None:
    lowered = text.lower()
    for p in prefixes:
        if lowered.startswith(p):
            return text[len(p):].strip()
    return None


_SAFE_RECIPE_PHRASES = (
    "open the recipe organizer",
    "open recipe organizer",
    "open recipe book",
    "recipe organizer",
    "look up this recipe",
    "look up the recipe",
    "view this item",
    "view the item",
    "read this label",
    "read the label",
    "save this recipe",
)

_GUESS_NO_RE = re.compile(
    r"\b(?:no[, ]+)?i did(?: not|n't) say that\b|"
    r"\bthat(?:'s| is) not what i said\b|"
    r"\bi did(?: not|n't) say that\b",
    re.I,
)

_skip_completion_once = False


_NOT_A_FOOD = frozenset(
    {
        "",
        "how",
        "how to",
        "how to make",
        "how do i",
        "how do i make",
        "to",
        "make",
        "open",
        "open the",
        "the",
        "a",
        "this",
        "recipe",
        "look",
        "look up",
        "find",
        "search",
    }
)


def food_name(query: str) -> str:
    """The food only. 'how to make pancakes' stays 'pancakes'. A cut-off 'how to' is empty."""
    text = _clean_query(query)
    previous = None
    while text and text != previous:
        previous = text
        text = re.sub(
            r"^(?:how do i(?: make)?|how to(?: make)?|how i|make|cook|prepare|open the|open|a|the|this|some)\s+",
            "",
            text,
        )
        text = re.sub(r"\s+from scratch$", "", text).strip()
    if text in _NOT_A_FOOD:
        return ""
    return text


def complete_safe_recipe_phrase(text: str) -> str:
    """Finish a cut-off recipe command. Only the organizer phrases above qualify."""
    normalized = _normalize(text)
    if len(normalized) < 8:
        return ""
    if not re.search(r"\b(?:recipe|organ|label|item)\b", normalized):
        return ""
    hits = [phrase for phrase in _SAFE_RECIPE_PHRASES if phrase.startswith(normalized) and phrase != normalized]
    if len(hits) == 1:
        return hits[0]
    if re.search(r"\bopen\b", normalized) and re.search(r"\borgan\b", normalized):
        return "open recipe organizer"
    return ""


def arm_skip_recipe_completion() -> None:
    """The next heard line is typed on purpose, so it is not rewritten."""
    global _skip_completion_once
    _skip_completion_once = True


def _consume_skip() -> bool:
    global _skip_completion_once
    if not _skip_completion_once:
        return False
    _skip_completion_once = False
    return True


def take_recipe_guess_denial(assistant, text: str) -> bool:
    """They rejected a finished recipe phrase. The retype box is what she does."""
    if not getattr(assistant, "_recipe_guess", None):
        return False
    if not _GUESS_NO_RE.search(str(text or "")):
        return False
    assistant._recipe_guess = None
    arm_skip_recipe_completion()
    say = getattr(assistant, "say", None)
    if callable(say):
        say("Okay. Type what you meant and I will do that.", interruptible=False)
    from silva.conversation.speech_correction import open_type_box

    open_type_box(assistant, "Type what you meant, then Enter.")
    return True


def match_recipe_speech(text: str) -> RecipeSpeech | None:
    if not text or not text.strip():
        return None
    normalized = _lead_in(_normalize(text))
    if not normalized:
        return None
    if not _consume_skip():
        finished = complete_safe_recipe_phrase(normalized)
        if finished:
            speech = _match_recipe_body(finished)
            if speech is not None:
                speech.heard = str(text).strip()
                return speech
    return _match_recipe_body(normalized)


def _match_recipe_body(normalized: str) -> RecipeSpeech | None:
    if is_measurement_command(normalized):
        return None

    # Open organizer
    if normalized in _OPEN_RE:
        return RecipeSpeech("open_organizer")

    if normalized in _VIEW_EXACT:
        return RecipeSpeech("view_item")

    if normalized in _LOOKUP_THIS:
        return RecipeSpeech("lookup_recipe", "")

    if normalized in _SAVE_EXACT:
        return RecipeSpeech("save_pending")

    # Add recipe
    for p in _ADD_RE:
        if normalized.startswith(p):
            remainder = _extract_after(normalized, (p,))
            if remainder and remainder not in {"that", "it", "this"}:
                return RecipeSpeech("add_recipe", remainder)
            return RecipeSpeech("add_recipe", "")

    # "open the recipe" is the organizer, even if the line got cut off and repeated.
    if re.search(r"\bopen\b", normalized) and "recipe" in normalized:
        leftover = [
            word
            for word in normalized.split()
            if word not in {"open", "the", "a", "recipe", "please", "my"}
        ]
        if not leftover:
            return RecipeSpeech("open_organizer")

    # Look up recipe on web
    for p in _LOOKUP_RE:
        if normalized.startswith(p):
            remainder = food_name(_extract_after(normalized, (p,)) or "")
            if not remainder:
                return None
            return RecipeSpeech("lookup_recipe", remainder)

    named = re.match(
        r"^(?:look up|find|search for|search)\s+(?:how to make\s+|how do i make\s+|how to\s+)?(.+?)(?:\s+recipe)?$",
        normalized,
    )
    if named:
        food = food_name(named.group(1))
        if not food:
            return None
        return RecipeSpeech("lookup_recipe", food)

    # Delete recipe
    for p in _DELETE_RE:
        if normalized.startswith(p):
            remainder = _extract_after(normalized, (p,))
            if remainder and remainder not in {"that", "it", "this"}:
                return RecipeSpeech("delete_recipe", remainder)
            return RecipeSpeech("delete_recipe", "")

    # Expand / details
    for p in _EXPAND_RE:
        if normalized.startswith(p):
            remainder = _extract_after(normalized, (p,))
            return RecipeSpeech("recipe_details", remainder or "")

    # Nutrition
    for p in _NUTRITION_RE:
        if normalized.startswith(p):
            remainder = _extract_after(normalized, (p,))
            return RecipeSpeech("recipe_nutrition", remainder or "")

    # Generic recipe mention
    if "recipe" in normalized:
        remainder = food_name(normalized.replace("recipe", " "))
        if remainder:
            return RecipeSpeech("lookup_recipe", remainder)
        if re.search(r"\bopen\b", normalized):
            return RecipeSpeech("open_organizer")
        return None

    return None


def _lead_in(text: str) -> str:
    cleaned = text
    changed = True
    while changed and cleaned:
        changed = False
        for prefix in (
            "please ",
            "silva ",
            "hey silva ",
            "can you ",
            "could you ",
            "would you ",
            "tell me to ",
            "tell me ",
        ):
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix):].strip()
                changed = True
                break
    return cleaned


def _clean_query(text: str) -> str:
    cleaned = re.sub(r"^(?:for|a|the|this|that|it)\s+", "", str(text or "").strip())
    cleaned = re.sub(r"\s+recipe$", "", cleaned).strip()
    if cleaned in {"", "this", "that", "it", "the", "recipe"}:
        return ""
    return cleaned


def is_recipe_command(text: str) -> bool:
    return match_recipe_speech(text) is not None
