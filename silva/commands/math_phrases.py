"""Natural-language math phrase matching."""

from __future__ import annotations

import re
from dataclasses import dataclass

MATH_PREFIXES: tuple[str, ...] = (
    "what is",
    "whats",
    "what's",
    "calculate",
    "compute",
    "solve",
    "work out",
    "figure out",
    "how much is",
    "tell me",
    "evaluate",
    "find",
)

MATH_KEYWORDS: tuple[str, ...] = (
    "plus",
    "minus",
    "times",
    "multiplied",
    "divide",
    "divided",
    "percent",
    "percentage",
    "square root",
    "sqrt",
    "power",
    "squared",
    "cubed",
    "factorial",
    "equals",
    "algebra",
    "equation",
    "convert",
    "conversion",
    "to meters",
    "to feet",
    "to inches",
    "to centimeters",
    "to kilometers",
    "to miles",
    "to pounds",
    "to kilograms",
    "to ounces",
    "to grams",
    "to liters",
    "to gallons",
    "earn",
    "earning",
    "earnings",
    "salary",
    "wage",
    "income",
    "paid",
    "pay",
    "profit",
    "commission",
    "tax",
    "overtime",
    "dollars",
    "bucks",
    "tip",
    "bill",
    "margin",
    "markup",
    "take home",
    "per hour",
    "per day",
    "per week",
    "per month",
    "per year",
    "a month",
    "this month",
    "a week",
    "a day",
    "an hour",
    "annual",
    "monthly",
    "weekly",
    "hourly",
    "worked",
    "compare",
    "versus",
    "price point",
    "price",
    "sale",
    "sales",
    "unit",
    "units",
    "sell",
    "selling",
    "customer",
    "order",
    "revenue",
    "each",
    "per sale",
    "per unit",
    "this price",
    "this number",
    "this amount",
    "that price",
    "number",
    "amount",
)

RECALL_PHRASES: tuple[str, ...] = (
    "recall my last calculation",
    "recall last calculation",
    "what was my last calculation",
    "what did you calculate",
    "repeat my last math",
    "last math result",
    "my last calculation",
)

LIST_HISTORY_PHRASES: tuple[str, ...] = (
    "show my calculations",
    "list my calculations",
    "calculation history",
    "math history",
)


@dataclass
class MathSpeech:
    action: str
    query: str = ""


def _normalize(text: str) -> str:
    text = text.strip().lower()
    text = text.replace("'", "")
    return re.sub(r"\s+", " ", text)


_WEATHER_WORDS: tuple[str, ...] = (
    "weather",
    "forecast",
    "forcast",
    "outlook",
    "rain",
    "raining",
    "storm",
    "temperature",
)

def _is_weather_context(text: str) -> bool:
    # whole words only: "train" and "brain" contain "rain" but aren't about weather
    return any(re.search(rf"\b{re.escape(word)}\b", text) for word in _WEATHER_WORDS)


def _is_schedule_context(text: str) -> bool:
    normalized = _normalize(text)
    if re.search(r"\b(remind|reminder|todo|meds|medication|medicine|pills|appointment)\b", normalized):
        return True
    if "to do" in normalized:
        return True
    if re.search(r"\b\d{1,2}(:\d{2})?\s*(a\.?\s*m\.?|p\.?\s*m\.?|am|pm)\b", normalized):
        return True
    if "in the morning" in normalized or "in the afternoon" in normalized or "in the evening" in normalized:
        return True
    return False


def _has_math_operator(text: str) -> bool:
    return bool(
        re.search(r"\b\d+\s*[+\-*/^=]\s*\d+", text)
        or re.search(r"\b\d+\s*x\b|\bx\s*[=+\-]", text)
    )


def _looks_like_math(text: str, *, allow_bare_digits: bool = False) -> bool:
    normalized = _normalize(text)
    if _is_weather_context(normalized) or _is_schedule_context(normalized):
        return False
    if _has_math_operator(normalized):
        return True
    if any(re.search(rf"\b{re.escape(word)}\b", normalized) for word in MATH_KEYWORDS):
        return True
    if allow_bare_digits and any(ch.isdigit() for ch in normalized):
        return True
    return False


# ---------------------------------------------------------------- everyday ways of asking
# Turn "add 45 and 30", "subtract 25 from 100", "what do you get when you multiply 9 by 9",
# "can you do 300 divided by 6" ... into plain math (45 + 30, 100 - 25, 9 * 9, 300 / 6)
# before solving. Cheap text rules only: no model, nothing loaded.

_N = r"(-?\d[\d,]*(?:\.\d+)?)"

_LEAD_INS = (
    r"hey silva", r"silva", r"ok(?:ay)?", r"so", r"um+", r"uh+", r"real quick", r"quick(?:ly)?",
    r"(?:can|could|would|will) you(?: please)?(?: help me)?", r"please", r"help me(?: with| out with| figure out| solve| work out)?",
    r"i need(?: to know| help with)?", r"(?:do|run|try) (?:the |some |a )?(?:quick )?math(?: on| for)?",
    r"(?:a )?(?:quick )?math (?:problem|question)(?: for you)?", r"(?:quick )?math", r"(?:do|try)",
    r"calculate", r"compute", r"work out", r"figure out", r"tell me", r"find",
    r"what(?: i|)s(?: the answer to| the result of)?", r"what is(?: the answer to| the result of)?",
    r"what(?: does| do| would)", r"how much(?: is| does| would)?", r"how many(?: is| are)?", r"what do (?:i|you|we) get (?:when|if) (?:i|you|we)",
    r"what(?: i|)s the (?:answer|total) (?:for|of|to)",
)
_LEAD_RE = re.compile(r"^(?:" + "|".join(_LEAD_INS) + r")\b[\s,:]*")
_TAIL_RE = re.compile(r"[\s,]*\b(?:equal|equals|come to|make|give me|give you|for me|please|real quick|is|be|again)\s*$")

_REWRITES: tuple[tuple[str, str], ...] = (
    (r"\badd (?:up )?" + _N + r" (?:and|to|plus|with) " + _N + r"\b", r"\1 + \2"),
    (r"\bsubtract " + _N + r" from " + _N + r"\b", r"\2 - \1"),
    (r"\btake (?:away )?" + _N + r" (?:away )?from " + _N + r"\b", r"\2 - \1"),
    (_N + r" take away " + _N, r"\1 - \2"),
    (r"\bminus(?: out)? " + _N + r" from " + _N + r"\b", r"\2 - \1"),
    (r"\bmultiply " + _N + r" (?:by|and|times|with) " + _N + r"\b", r"\1 * \2"),
    (r"\bdivide " + _N + r" by " + _N + r"\b", r"\1 / \2"),
    (r"\bdivide " + _N + r" into " + _N + r"\b", r"\2 / \1"),
    (r"\bhow many times does " + _N + r" go into " + _N + r"\b", r"\2 / \1"),
    (_N + r" goes into " + _N + r" how many times", r"\2 / \1"),
    (r"\b(?:the )?difference between " + _N + r" and " + _N + r"\b", r"\1 - \2"),
    (r"\b(?:the )?product of " + _N + r" and " + _N + r"\b", r"\1 * \2"),
    (r"\b(?:the )?quotient of " + _N + r" (?:and|by|over) " + _N + r"\b", r"\1 / \2"),
    (r"\bhalf (?:of )?" + _N + r"\b", r"\1 / 2"),
    (r"\b(?:a|one) third of " + _N + r"\b", r"\1 / 3"),
    (r"\b(?:a|one) quarter of " + _N + r"\b", r"\1 / 4"),
    (r"\b(?:double|twice) " + _N + r"\b", r"2 * \1"),
    (r"\btriple " + _N + r"\b", r"3 * \1"),
    (r"\bhalve " + _N + r"\b", r"\1 / 2"),
    (_N + r" dozen\b", r"\1 * 12"),
    (r"(\d+/\d+) of " + _N + r"\b", r"\1 * \2"),
    (_N + r" (?:mod|modulo|modulus) " + _N, r"\1 % \2"),
    (r"\bremainder (?:of|when you divide) " + _N + r" (?:divided )?by " + _N, r"\1 % \2"),
    (_N + r" out of " + _N + r"(?: as a| in)? percent(?:age)?\b", r"what percent is \1 of \2"),
    (_N + r" is what percent(?:age)? of " + _N, r"what percent is \1 of \2"),
    (r"\bthe square root of\b", "square root of"),
    (r"\bthe cube root of\b", "cube root of"),
    (r"\bsolve for [a-z]\b[\s,:]*", "solve "),
    (r"\s*×\s*", " * "),
    (r"\s*÷\s*", " / "),
)
_REWRITE_RES = tuple((re.compile(pattern), repl) for pattern, repl in _REWRITES)


def tidy_math_question(text: str) -> str:
    """The math part of an everyday question, in a form the solver reads."""
    q = _normalize(text).rstrip("?.! ")
    q = q.replace("what's", "whats")
    for _ in range(4):  # "can you please help me with what is ..." has several lead-ins
        shorter = _LEAD_RE.sub("", q, count=1).strip()
        if shorter == q:
            break
        q = shorter
    q = _TAIL_RE.sub("", q).strip()
    for pattern, repl in _REWRITE_RES:
        q = pattern.sub(repl, q)
    q = re.sub(r"\b(?:you|we|i) get\b|\bwhen you\b", "", q)
    return " ".join(q.split()).strip(" ,")


_CLEAR_MATH = re.compile(
    r"\d\s*(?:[+*/^%x×÷]|-(?=\s*\d)|plus|minus|times|multiplied by|divided by|over|to the power of|mod|modulo)\s*-?\d"
    r"|\d\s*(?:squared|cubed|factorial|!)"
    r"|\b(?:square root|cube root|sqrt) of \d"
    r"|^what percent is \d"
    r"|\d\s*(?:%|percent) of \d"
    r"|^(?:the )?(?:sum|total|average|mean|median) of \d"
    r"|^solve .*=",
)


def is_clear_math(text: str) -> bool:
    """True for questions that are plainly a math problem ("what is 190 - 125"), so math gets
    them before anything else (like looking up the 'Fw 190' plane)."""
    normalized = _normalize(text)
    if not normalized or not any(ch.isdigit() for ch in normalized):
        return False
    if _is_weather_context(normalized) or _is_schedule_context(normalized):
        return False
    if re.search(r"\b(?:call|text|dial|phone|remind|timer|alarm|board|chart|graph|sheet|score|version|update)\b", normalized):
        return False  # "call 555-1234", "add rent 40 to the board", "version 2.1"
    tidy = tidy_math_question(normalized)
    if not _CLEAR_MATH.search(tidy):
        return False
    # every word left must be a math word ("24/7 fitness" is a gym, not a sum)
    extra = [w for w in re.findall(r"[a-z]+", tidy) if len(w) > 1 and w not in _MATH_WORDS]
    return not extra


_MATH_WORDS = frozenset(
    "plus minus times multiplied divided by over to the power of mod modulo squared cubed factorial "
    "square cube root sqrt what percent percentage is sum total average mean median solve and "
    "for with as in a an".split()
)


def match_math_speech(text: str) -> MathSpeech | None:
    if is_clear_math(text):
        # plainly a math problem: nothing else gets to claim it ("5 cubed" is not a screen label)
        return MathSpeech("calculate", tidy_math_question(text))

    from silva.commands.help_phrases import should_yield_to_feature_help

    if should_yield_to_feature_help(text):
        return None
    try:
        from silva.commands.planner_phrases import screen_watch_label

        if screen_watch_label(text):
            return None
    except Exception:
        pass
    normalized = _normalize(text)
    if not normalized:
        return None

    for phrase in RECALL_PHRASES:
        if normalized == phrase or normalized.startswith(phrase):
            return MathSpeech("recall")

    for phrase in LIST_HISTORY_PHRASES:
        if normalized == phrase or normalized.startswith(phrase):
            return MathSpeech("history")

    for prefix in MATH_PREFIXES:
        if normalized.startswith(prefix + " "):
            query = normalized[len(prefix) + 1 :].strip()
            if query and _looks_like_math(query, allow_bare_digits=True):
                return MathSpeech("calculate", query)

    if _looks_like_math(normalized, allow_bare_digits=False):
        return MathSpeech("calculate", normalized)

    try:
        from silva.commands.math_advanced import is_word_problem, looks_advanced

        if not _is_weather_context(normalized) and not _is_schedule_context(normalized) and (
            looks_advanced(normalized) or is_word_problem(normalized)
        ):
            return MathSpeech("calculate", normalized)
    except Exception:
        pass

    return None


def is_math_command(text: str) -> bool:
    return match_math_speech(text) is not None
