"""Read the words painted on a monitor picture. The picture itself is not judged."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_SCRIPT = Path(__file__).with_name("screen_words.ps1")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'+-]{2,}")


def readable_words(text: str, *, limit: int = 24) -> str:
    """Keep real words from an OCR line, in the order they appeared."""
    kept: list[str] = []
    seen: set[str] = set()
    for token in _WORD_RE.findall(str(text or "")):
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        kept.append(token)
        if len(kept) >= limit:
            break
    return ", ".join(kept)


def read_screen_words(image_path: str | Path | None) -> str:
    path = Path(image_path) if image_path else None
    if path is None or not path.is_file() or not _SCRIPT.is_file():
        return ""
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-File",
                str(_SCRIPT),
                "-ImagePath",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return readable_words(result.stdout or "")
