"""Read-only answers for why something did not work. She looks, she does not edit."""

from __future__ import annotations

import re
from pathlib import Path

_ISSUE_RE = re.compile(
    r"\b(?:why|how come)\b.{0,70}\b(?:"
    r"(?:not|didn.?t|did not|won.?t|wont|isn.?t|isnt|doesn.?t|does not|can.?t|cant)"
    r".{0,24}"
    r"(?:work(?:ing)?|connect(?:ing|ed)?|sync(?:ing|ed)?|show(?:ing)?|find|see)"
    r"|fail(?:ed)?"
    r")\b"
    r"|\bwhat went wrong\b",
    re.I,
)

_LIGHT_RE = re.compile(
    r"\b(?:lights?|strips?|monster|wi-?fi|bluetooth|leds?|ambiance|ambient)\b",
    re.I,
)

_EDIT_REFUSAL_RE = re.compile(
    r"[^.?!]*(?:will not|won't|wont|did not|do not|don't|never)\s+"
    r"(?:edit|change)(?:\s+(?:my own code|the source|any source files|the code))?[^.?!]*[.?!]?",
    re.I,
)


def is_issue_ask(text: str) -> bool:
    line = " ".join(str(text or "").split())
    if not line:
        return False
    return bool(_ISSUE_RE.search(line))


def _without_edit_refusal(text: str) -> str:
    cleaned = _EDIT_REFUSAL_RE.sub(" ", str(text or ""))
    return " ".join(cleaned.split()).strip()


def _lights_reason() -> str:
    from silva.lights.match import find_strips, scan_bluetooth

    wifi = (find_strips.__doc__ or "The Wi-Fi look keeps a light that answers on the network.").strip().rstrip(".")
    blue = (
        scan_bluetooth.__doc__ or "Bluetooth keeps a nearby device whose name looks like a light strip."
    ).strip().rstrip(".")
    reason = (
        f"{wifi}. {blue}. "
        "That look does not join the Monster app, so the strips can be connected there and still not show up here. "
        "Chroma sync waits until Refresh is pressed, and that press looks on the network."
    )
    try:
        from silva.lights.match import snapshot

        errors = [str(item) for item in (snapshot().get("errors") or []) if item]
    except Exception:
        errors = []
    if errors:
        reason = f"{reason} {' '.join(errors[:3])}"
    return _without_edit_refusal(reason)


def _code_reason(text: str) -> str:
    from silva.dev.code_assist import scan_codebase

    spots = scan_codebase(text)
    for spot in spots:
        line = _without_edit_refusal(spot.code)
        if not line:
            continue
        name = Path(spot.path).stem.replace("_", " ")
        if len(line) > 160:
            line = line[:160].rsplit(" ", 1)[0]
        return _without_edit_refusal(
            f"I looked through the code. The closest part is {name}. That line is {line}."
        )
    return (
        "I looked through the code and I do not see a failed step for that yet. "
        "Tell me which part you mean and I will look at that."
    )


def explain_issue(text: str, *, earlier: str = "") -> str:
    blob = f"{text} {earlier}"
    if _LIGHT_RE.search(blob):
        return _lights_reason()
    return _code_reason(blob)
