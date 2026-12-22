"""Voice lines for the Coqui voice library."""

from __future__ import annotations

import re
from dataclasses import dataclass

_OPEN_RE = re.compile(
    r"\b(?:the\s+)?(?:coqui\s+)?voice\s+library\b|"
    r"\b(?:open|show|start)\s+(?:the\s+)?(?:coqui\s+)?voice\s+library\b|"
    r"\b(?:open|show|start)\s+(?:the\s+)?coqui\s+(?:voice|voices|popup)\b",
    re.I,
)
_EDGE_RE = re.compile(
    r"\b(?:switch|go|change|use|back)\b.{0,32}\b(?:edge(?:\s*tts)?|original voice)\b",
    re.I,
)
_PYTTSX3_RE = re.compile(r"\b(?:switch|use|go|change)\b.{0,24}\bpyttsx3\b", re.I)
_COQUI_RE = re.compile(
    r"\b(?:use|turn on|switch to|enable)\b.{0,24}\bcoqui\b|\bcoqui\s+voice\b",
    re.I,
)
_QUESTION_RE = re.compile(r"\b(?:what|whats|what's|why|how|who|when|which|explain)\b", re.I)


@dataclass(frozen=True)
class VoiceLibrarySpeech:
    action: str


def match_voice_library_speech(text: str) -> VoiceLibrarySpeech | None:
    raw = " ".join(str(text or "").split())
    if not raw or _QUESTION_RE.search(raw):
        return None
    if _OPEN_RE.search(raw):
        return VoiceLibrarySpeech("open")
    if _EDGE_RE.search(raw):
        return VoiceLibrarySpeech("edge")
    if _PYTTSX3_RE.search(raw):
        return VoiceLibrarySpeech("pyttsx3")
    if _COQUI_RE.search(raw):
        return VoiceLibrarySpeech("coqui")
    return None


def is_voice_library_speech(text: str) -> bool:
    return match_voice_library_speech(text) is not None
