"""Voice phrases that open the video editor."""

from __future__ import annotations

import re

_EDITOR_RE = re.compile(r"\bvideo\s+editors?\b", re.I)
_QUESTION_RE = re.compile(
    r"\b(?:what|whats|what's|why|how|who|when|where|which|explain|describe|tell me about|help me understand)\b",
    re.I,
)


def match_video_editor_speech(text: str) -> str | None:
    value = str(text or "").strip()
    if not value or _EDITOR_RE.search(value) is None:
        return None
    if _QUESTION_RE.search(value):
        return None
    return "open"


def is_video_editor_speech(text: str) -> bool:
    return match_video_editor_speech(text) is not None
