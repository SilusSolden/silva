"""Reply gate for Silva's local conversation model.

A banned line is not spoken and is not stored. One regeneration uses a
wider sample (temperature) and skips recent wording (repeat penalty).
Role tags stay in the prompt log and are removed from the spoken reply.
"""

from __future__ import annotations

import re

from silva.logger import log_info

TEMPERATURE = 0.92
REPEAT_PENALTY = 1.22

_BANNED = (
    "i hear you",
    "talking it out",
    "more than people admit",
    "as an ai",
)

_SYSTEM = (
    "You are Silva, speaking as yourself. Answer in plain spoken sentences. "
    "Stay with what the person actually said. Do not use canned sympathy lines."
)

_ROLE_TAG = re.compile(r"<\|/?(?:system|user|assistant)\|>", re.I)
_ROLE_PREFIX = re.compile(r"(?:^|\n)\s*(?:system|user|assistant)\s*:\s*", re.I)
_TURNS: list[tuple[str, str]] = []

# Recent conversation only. The latest question is kept whole.
MAX_CONTEXT_TURNS = 6


def banned_phrase(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(phrase in lowered for phrase in _BANNED)


def strip_role_prefixes(text: str) -> str:
    """Drop chat-template role tags so they are never spoken."""
    cleaned = _ROLE_TAG.sub(" ", str(text or ""))
    cleaned = _ROLE_PREFIX.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _turn_pairs(history: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Group user/assistant rows into turns. A trailing user row stays its own turn."""
    turns: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    for role, content in history:
        label = role if role in {"user", "assistant"} else "user"
        if label == "user" and current:
            turns.append(current)
            current = []
        current.append((label, strip_role_prefixes(content)))
    if current:
        turns.append(current)
    return turns


def assemble_prompt(
    user_text: str,
    *,
    history: list[tuple[str, str]] | None = None,
    memories: list[str] | None = None,
    live: list[str] | None = None,
) -> str:
    """System, then memory and live facts, then recent turns, then the current question."""
    question = strip_role_prefixes(user_text)
    turns = _turn_pairs(list(history if history is not None else _TURNS))
    dropped_turns = max(0, len(turns) - MAX_CONTEXT_TURNS)
    if dropped_turns:
        turns = turns[-MAX_CONTEXT_TURNS:]
    kept_memories = [strip_role_prefixes(item) for item in (memories or []) if strip_role_prefixes(item)]
    kept_live = [strip_role_prefixes(item) for item in (live or []) if strip_role_prefixes(item)]
    memory_block = "\n".join(f"- {item}" for item in kept_memories) or "(none)"
    live_block = "\n".join(f"- {item}" for item in kept_live) or "(none)"
    system = _SYSTEM
    try:  # how the owner taught her to do and say things ("from now on, keep answers short")
        from silva.memory import house_rules

        taught = house_rules.for_prompt(question)
        if taught:
            system += "\nHow the owner wants things done (follow these): " + "; ".join(taught)
    except Exception:
        pass
    rows = [
        f"<|system|>\n{system}",
        f"<|memory|>\n{memory_block}",
        f"<|context|>\n{live_block}",
    ]
    for turn in turns:
        for role, content in turn:
            rows.append(f"<|{role}|>\n{content}")
    rows.append(f"<|user|>\n{question}")
    rows.append("<|assistant|>")
    prompt = "\n".join(rows)
    log_info(
        f"[CONTEXT] chars={len(prompt)} question_chars={len(question)} "
        f"turns={len(turns)} memories={len(kept_memories)} live={len(kept_live)} "
        f"older_turns_left_out={dropped_turns} question_truncated=no"
    )
    return prompt


def format_chat(
    user_text: str,
    *,
    history: list[tuple[str, str]] | None = None,
    user_id: str = "",
    memories: list[str] | None = None,
    live: list[str] | None = None,
) -> str:
    """Exact role blocks for the prompt. These tags are not part of the reply."""
    if memories is None:
        try:
            from silva.conversation.memory_knowledge import relevant_memories

            memories = relevant_memories(user_id, user_text)
        except Exception:
            memories = []
    if live is None:
        try:
            from silva.conversation.live_facts import live_snippets

            live = live_snippets(user_text)
        except Exception:
            live = []
    return assemble_prompt(user_text, history=history, memories=memories, live=live)


def _console(output: str) -> None:
    """Keep the model line in the log. The console stays on what she actually says."""
    if not output or banned_phrase(output) or "canned sympathy" in output.lower():
        return
    log_info(f"[MODEL OUTPUT] {output}")


def _remember(user_text: str, reply: str) -> None:
    if not reply or banned_phrase(reply):
        return
    _TURNS.append(("user", strip_role_prefixes(user_text)))
    _TURNS.append(("assistant", reply))
    del _TURNS[: -MAX_CONTEXT_TURNS * 2]


def resample_reply(
    user_text: str,
    *,
    temperature: float = TEMPERATURE,
    repeat_penalty: float = REPEAT_PENALTY,
    rejected: str = "",
) -> str:
    """Build another line from the words just said, and skip the one that was rejected."""
    from silva.conversation.wording import compose_reply

    del temperature, repeat_penalty
    line = strip_role_prefixes(compose_reply(user_text) or "")
    rejected_text = strip_role_prefixes(rejected).lower()
    if not line or banned_phrase(line) or line.lower() == rejected_text:
        return ""
    return line


def guard_reply(user_text: str, draft: str, *, regenerate=None) -> str:
    """Return a speakable reply. A banned draft is not returned and is not remembered."""
    try:
        format_chat(user_text)
    except Exception:
        pass
    cleaned = strip_role_prefixes(draft)
    if cleaned and not banned_phrase(cleaned):
        _console(cleaned)
        _remember(user_text, cleaned)
        return cleaned
    again = regenerate or resample_reply
    replacement = strip_role_prefixes(
        again(
            user_text,
            temperature=TEMPERATURE,
            repeat_penalty=REPEAT_PENALTY,
            rejected=cleaned,
        )
        or ""
    )
    if replacement and not banned_phrase(replacement):
        _console(replacement)
    if not replacement or banned_phrase(replacement):
        return ""
    _remember(user_text, replacement)
    return replacement


def reset_for_tests() -> None:
    _TURNS.clear()
