"""Optional live snippets for factual questions. They go in the prompt, not a canned reply."""

from __future__ import annotations

import re

_FACT_RE = re.compile(
    r"\b(?:who is|who was|what is|what are|what was|when did|when is|when was|"
    r"where is|where was|how many|how much|latest|current|today|right now|"
    r"this week|price of|score of|news about|news on)\b",
    re.I,
)
_ABOUT_HER_RE = re.compile(
    r"\b(?:why should i|what do you mean|how are you|are you|can you connect|"
    r"take my time|did you say|you said)\b",
    re.I,
)
_SNIPPET_LIMIT = 180


def needs_live_facts(text: str) -> bool:
    """Factual or time-sensitive questions. Talk about her last line stays local."""
    raw = " ".join(str(text or "").split()).strip()
    if len(raw.split()) < 3 or _ABOUT_HER_RE.search(raw):
        return False
    return bool(_FACT_RE.search(raw))


def _clip(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(cleaned) <= _SNIPPET_LIMIT:
        return cleaned
    return cleaned[: _SNIPPET_LIMIT - 1].rstrip() + "."


def _from_ddgs(query: str, limit: int) -> list[str]:
    try:
        from ddgs import DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS
        except ImportError:
            return []
    lines: list[str] = []
    seen: set[str] = set()
    try:
        results = DDGS().text(query, max_results=max(limit, 3))
    except Exception:
        return []
    for item in results or []:
        if not isinstance(item, dict):
            continue
        title = _clip(item.get("title") or "")
        body = _clip(item.get("body") or item.get("snippet") or "")
        if len(body) < 24:
            continue
        line = f"{title}: {body}" if title and title.lower() not in body.lower()[:48] else body
        key = line[:80].lower()
        if key in seen:
            continue
        seen.add(key)
        lines.append(line)
        if len(lines) >= limit:
            break
    return lines


def _from_saved_search(query: str, limit: int) -> list[str]:
    try:
        from silva.commands.visual_guide_search import search_snippets
    except Exception:
        return []
    lines: list[str] = []
    try:
        results = search_snippets(query, max_results=limit)
    except Exception:
        return []
    for item in results or []:
        snippet = _clip(item.get("snippet") or "")
        title = _clip(item.get("title") or "")
        if len(snippet) < 24:
            continue
        if title and title.lower() not in snippet.lower()[:48]:
            lines.append(f"{title}: {snippet}")
        else:
            lines.append(snippet)
        if len(lines) >= limit:
            break
    return lines


def live_snippets(query: str, *, limit: int = 3) -> list[str]:
    """Top few concise snippets. Empty when the question is not a live fact."""
    if not needs_live_facts(query):
        return []
    found = _from_ddgs(query, limit)
    if found:
        return found[:limit]
    return _from_saved_search(query, limit)[:limit]
