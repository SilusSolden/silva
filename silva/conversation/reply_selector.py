"""Pick non-repeating replies from large local pools.

The reply pools stay local (no external AI).  When the learned user
style says the person talks with contractions ("I'm", "don't"),
informal words ("yeah", "sure", "mood", "bet"), or asks questions
(style["questions"] == 1), the picker filters the pool so the replies
sound like the user instead of a generic template.
"""

from __future__ import annotations

import random
import re

from silva.conversation.response_bank import RESPONSE_POOLS

_CONTRACTION_RE = re.compile(r"\b(?:i'm|you're|don't|can't|it's|that's|we're|they're|"
                              r"isn't|aren't|won't|couldn't|wouldn't|doesn't|"
                              r"let's|gonna|wanna)\b", re.I)

_INFORMAL_RE = re.compile(r"\b(?:yeah|sure|totally|for sure|valid|bet|word|"
                           r"gotcha|noted|copy that|no doubt|exactly|"
                           r"absolutely|for real|same here|sounds good|"
                           r"fair enough)\b", re.I)


def _style_from_context(context) -> dict:
    style = getattr(context, "style", None)
    if isinstance(style, dict):
        return style
    if isinstance(context, dict):
        style = context.get("style")
        if isinstance(style, dict):
            return style
    return {}


def _matches_style(item: str, style: dict) -> bool:
    """True when the reply can stand in for a user who talks that way."""
    if style.get("contractions") == 1.0 and not _CONTRACTION_RE.search(item):
        return False
    if style.get("informal") == 1.0 and not _INFORMAL_RE.search(item):
        return False
    return True


def _prefer_questions(pool: tuple[str, ...]) -> tuple[str, ...]:
    questions = tuple(item for item in pool if item.rstrip().endswith("?"))
    return questions if questions else pool


def _style_filter(pool: tuple[str, ...], style: dict) -> tuple[str, ...]:
    required = [item for item in pool if _matches_style(item, style)]
    if not required:
        return pool
    if style.get("questions") == 1.0:
        wanted = _prefer_questions(required)
        if wanted:
            return wanted
    return required


def _reply_pool(pool_name: str, context, *, fallback_pool: str | None = None) -> tuple[str, ...]:
    pool = RESPONSE_POOLS.get(pool_name)
    if not pool:
        pool = RESPONSE_POOLS.get(fallback_pool or "talk_more", ("I'm listening.",))
    style = _style_from_context(context)
    if style:
        pool = _style_filter(tuple(pool), style)
    return tuple(pool)


def pick_reply(pool_name: str, context, *, fallback_pool: str | None = None) -> str:
    pool = _reply_pool(pool_name, context, fallback_pool=fallback_pool)
    indices = getattr(context, "response_indices", None)
    if indices is None:
        indices = {}
        context.response_indices = indices
    index = int(indices.get(pool_name, 0))
    if index >= len(pool):
        index = 0
    reply = pool[index]
    indices[pool_name] = index + 1
    return reply


def pick_random(pool_name: str) -> str:
    pool = RESPONSE_POOLS.get(pool_name, ("I'm here if you want to keep talking.",))
    return random.choice(pool)


def spark_conversation(context) -> str:
    from silva.conversation.vocabulary import vocabulary_fallback

    return vocabulary_fallback("hello", context.response_indices or {})
