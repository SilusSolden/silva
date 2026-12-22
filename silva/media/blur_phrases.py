"""Voice lines for the blur tool."""

from __future__ import annotations

import re
from dataclasses import dataclass

_OPEN_RE = re.compile(
    r"\b(?:open|start|show)\s+(?:the\s+)?blur\b|"
    r"\b(?:open|start|show)?\s*(?:the\s+)?(?:auto\s+)?blur\s+(?:tool|editor)\b|"
    r"\b(?:auto\s+blur|blur\s+(?:a|an|this|the)\s+(?:picture|photo|image|video|file))\b",
    re.I,
)
_RENDER_RE = re.compile(r"\b(?:render|export)\b.{0,24}\bblur\b|\bblur\b.{0,24}\b(?:render|export)\b", re.I)
_DOWNLOAD_RE = re.compile(
    r"\b(?:download|downloads)\b.{0,24}\bblur\b|\bblur\b.{0,24}\b(?:download|downloads)\b",
    re.I,
)
_SAVE_RE = re.compile(
    r"\b(?:save|save as)\b.{0,24}\bblur\b|\bblur\b.{0,32}\b(?:save|save as)\b",
    re.I,
)
_MOVE_RE = re.compile(r"\bmove\s+(?:the\s+)?blur\s+(left|right|up|down)\b", re.I)
_SHRINK_RE = re.compile(r"\b(?:shrink|smaller)\b.{0,24}\bblur\b|\bblur\b.{0,16}\b(?:shrink|smaller)\b", re.I)
_GROW_RE = re.compile(r"\b(?:grow|bigger|larger)\b.{0,24}\bblur\b|\bblur\b.{0,16}\b(?:bigger|larger)\b", re.I)
_SENSITIVITY_UP_RE = re.compile(
    r"\b(?:increase|raise|higher|more|up)\b.{0,32}\bsensitivity\b|\bsensitivity\s+up\b|\bmore\s+sensitive\b",
    re.I,
)
_SENSITIVITY_DOWN_RE = re.compile(
    r"\b(?:decrease|lower|less|down)\b.{0,32}\bsensitivity\b|\bsensitivity\s+down\b|\bless\s+sensitive\b",
    re.I,
)
_CLEAR_RE = re.compile(r"\b(?:clear|remove|delete)\s+(?:all\s+)?(?:the\s+)?blurs?\b", re.I)
_ADD_RE = re.compile(
    r"\b(?:add|another|also)\s+(?:a\s+|another\s+)?blur(?:\s+(?:on|of|for|to))?\s*(.*)$",
    re.I,
)
_TARGET_RE = re.compile(
    r"\bblur\s+(?:the\s+|his\s+|her\s+|their\s+|my\s+)?(.+)$",
    re.I,
)
_QUESTION_RE = re.compile(r"\b(?:what|whats|what's|why|how|who|when|which|explain)\b", re.I)


@dataclass(frozen=True)
class BlurSpeech:
    action: str
    text: str = ""


def match_blur_speech(text: str) -> BlurSpeech | None:
    raw = " ".join(str(text or "").split())
    if not raw or _QUESTION_RE.search(raw):
        return None
    if re.search(r"\blinks?\b", raw, re.I) and not re.search(r"\bblur\b", raw, re.I):
        return None
    move = _MOVE_RE.search(raw)
    if move:
        return BlurSpeech("move", move.group(1).lower())
    if _SHRINK_RE.search(raw):
        return BlurSpeech("shrink")
    if _GROW_RE.search(raw):
        return BlurSpeech("grow")
    if _SENSITIVITY_UP_RE.search(raw):
        return BlurSpeech("sensitivity_up")
    if _SENSITIVITY_DOWN_RE.search(raw):
        return BlurSpeech("sensitivity_down")
    if _CLEAR_RE.search(raw):
        return BlurSpeech("clear")
    if _DOWNLOAD_RE.search(raw):
        return BlurSpeech("download")
    if _SAVE_RE.search(raw):
        return BlurSpeech("save")
    if _RENDER_RE.search(raw):
        return BlurSpeech("render")
    added = _ADD_RE.search(raw)
    if added:
        detail = added.group(1).strip(" .")
        return BlurSpeech("add", detail)
    if _OPEN_RE.search(raw):
        return BlurSpeech("open")
    target = _TARGET_RE.search(raw)
    if target:
        detail = target.group(1).strip(" .")
        if detail and detail.lower() not in {"tool", "editor"}:
            return BlurSpeech("target", detail)
    return None


def is_blur_speech(text: str) -> bool:
    return match_blur_speech(text) is not None


def blur_requests(text: str) -> list[str]:
    """One spoken line can name more than one spot."""
    raw = " ".join(str(text or "").split())
    if not re.search(r"\bblur\b", raw, re.I):
        return [raw] if raw else []
    body = re.sub(r"^.*?\bblur\s+", "", raw, count=1, flags=re.I)
    pieces = [piece.strip(" .") for piece in re.split(r"\s+and\s+", body) if piece.strip(" .")]
    if len(pieces) <= 1:
        return [raw]
    return [f"blur {piece}" for piece in pieces]
