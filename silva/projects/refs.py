"""Reference pictures for a project ("Inspiration"), found on Wikimedia Commons.

Commons pictures are free to use with credit, so each one keeps its author, licence and page
link (shown under the picture). Small thumbnails only (about 320 px), saved in the project's
refs folder. No graphics card, no AI drawing.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from silva.logger import log_info

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "SilvaAssistant/1.0 (personal desktop assistant; project reference pictures)"}


def _plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", str(text or ""))).strip()[:80]


def parse(answer: dict[str, Any]) -> list[dict[str, str]]:
    pages = ((answer or {}).get("query") or {}).get("pages") or {}
    rows = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        thumb = info.get("thumburl") or ""
        if not thumb or not re.search(r"\.(jpe?g|png)$", thumb.split("?")[0], re.I):
            continue
        meta = info.get("extmetadata") or {}
        title = re.sub(r"^File:|\.\w+$", "", str(page.get("title") or "")).replace("_", " ")
        rows.append({
            "url": thumb,
            "title": title[:70],
            "source": str(info.get("descriptionurl") or ""),
            "credit": " · ".join(x for x in (_plain((meta.get("Artist") or {}).get("value")),
                                              _plain((meta.get("LicenseShortName") or {}).get("value"))) if x),
        })
    return rows


def search(words: str, count: int = 6) -> list[dict[str, str]]:
    import requests

    params = {"action": "query", "generator": "search", "gsrsearch": f"{words} filetype:bitmap",
              "gsrnamespace": 6, "gsrlimit": count * 2, "prop": "imageinfo",
              "iiprop": "url|extmetadata", "iiextmetadatafilter": "LicenseShortName|Artist",
              "iiurlwidth": 320, "format": "json"}
    reply = requests.get(API, params=params, headers=HEADERS, timeout=12)
    reply.raise_for_status()
    return parse(reply.json())[:count]


def fetch(slug_name: str, words: str, count: int = 6) -> list[dict[str, str]]:
    """Download thumbnails into the project's refs folder. Returns the saved entries."""
    from silva.projects.store import folder

    try:
        import requests

        found = search(words, count)
    except Exception as exc:
        log_info(f"Reference pictures: search failed ({exc})")
        return []
    out_dir = folder(slug_name) / "refs"
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for index, row in enumerate(found, 1):
        ext = ".png" if row["url"].lower().split("?")[0].endswith(".png") else ".jpg"
        name = re.sub(r"[^A-Za-z0-9 _-]+", "", row["title"]).strip().replace(" ", "_")[:40] or f"ref{index}"
        path = out_dir / f"{name}{ext}"
        try:
            data = requests.get(row["url"], headers=HEADERS, timeout=12).content
            if len(data) < 500 or len(data) > 3_000_000:
                continue
            path.write_bytes(data)
        except Exception as exc:
            log_info(f"Reference picture skipped ({exc})")
            continue
        saved.append({"file": f"refs/{path.name}", "title": row["title"], "source": row["source"], "credit": row["credit"]})
    return saved


def files_for(data: dict[str, Any]) -> list[tuple[Path, dict[str, str]]]:
    from silva.projects.store import folder

    base = folder(data.get("slug", ""))
    return [(base / r["file"], r) for r in data.get("refs") or [] if (base / r.get("file", "")).is_file()]
