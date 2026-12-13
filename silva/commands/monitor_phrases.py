"""Open the monitor save popup again. Voice or typed: open monitor startup."""

from __future__ import annotations

import re

_OPEN_RE = re.compile(r"\bopen(?:\s+the)?\s+monitor\s+startup\b", re.I)


def is_monitor_startup_phrase(text: str) -> bool:
    raw = " ".join(str(text or "").split())
    if not raw:
        return False
    return bool(_OPEN_RE.search(raw))


def handle_monitor_startup(assistant, text: str) -> bool:
    if not is_monitor_startup_phrase(text):
        return False
    from silva.gui.monitor_choice_popup import reopen_monitor_choice

    return reopen_monitor_choice(assistant)
