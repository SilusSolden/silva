"""Timed captions for a video link (YouTube), used by video learning and link study."""

from __future__ import annotations

import html
import re

from silva.commands.link_box import _fetch, _visible, _youtube_id

_CUE_RE = re.compile(r'<text[^>]*\bstart="([\d.]+)"[^>]*>(.*?)</text>', re.I | re.S)


def timed_captions(url: str) -> list[tuple[float, str]]:
    """(start_seconds, words) cues for a video, empty when none are offered."""
    video_id = _youtube_id(url)
    if not video_id:
        return []
    try:
        page = _fetch(url)
    except Exception:
        return []
    urls = re.findall(r"https://www\.youtube\.com/api/timedtext[^\"\\]+", page or "")
    if not urls:
        return []
    track = urls[0].replace("\\u0026", "&").replace("\\/", "/")
    try:
        xml = _fetch(track, limit=2_000_000)
    except Exception:
        return []
    cues: list[tuple[float, str]] = []
    for start, raw in _CUE_RE.findall(xml or ""):
        words = " ".join(html.unescape(_visible(raw)).split())
        if words:
            try:
                cues.append((float(start), words))
            except ValueError:
                continue
    return cues
