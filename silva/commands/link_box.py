"""Read a pasted link without opening a search page, and remember it."""

from __future__ import annotations

import json
import re
import threading
from html import unescape
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

_OPEN_RE = re.compile(r"\bopen\b.{0,24}\b(?:a\s+)?(?:text|link)\s+box\b", re.I)
_RECALL_RE = re.compile(
    r"\b(?:what was that (?:video|link) about|what did you think(?: of (?:it|the video|that))?|"
    r"did you like (?:it|the video|that)|tell me about (?:that|the) (?:link|video)|"
    r"would you (?:watch|see) more like (?:this|that)|what did you like|what didn't you like|"
    r"what(?:'s| is| was) (?:that|the|this) (?:link|video)|"
    r"tell me what (?:that|the|this) (?:link|video) is)\b",
    re.I,
)
_WATCH_RE = re.compile(r"\b(?:let's watch it|lets watch it|play that video|watch it with me)\b", re.I)
_URL_RE = re.compile(r"https?://[^\s<>\"]+", re.I)
_VIDEO_RE = re.compile(
    r"(?:youtube\.com/watch\?v=|youtube\.com/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.I,
)
_TAG_RE = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
_STRIP_RE = re.compile(r"<[^>]+>")
_CHILD_HARM_RE = re.compile(
    r"\b(?:child|minor|underage|preteen)\b.{0,24}\b(?:sex|porn|nude|naked)\b|"
    r"\b(?:sex|porn|nude|naked)\b.{0,24}\b(?:child|minor|underage|preteen)\b",
    re.I,
)


def is_link_box_phrase(text: str) -> bool:
    return bool(_OPEN_RE.search(" ".join(str(text or "").split())))


def follows_saved_record(text: str, record: dict | None) -> bool:
    """A later question about the saved page, even when it never says the word link."""
    if is_saved_link_question(text):
        return True
    if not record:
        return False
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:weather|news|notes|to-?dos|math|lookup)\b", line):
        return False
    if not re.search(r"\b(?:what|which|explain|tell|best|thought|think|detail|each|neither)\b", line):
        return False
    if re.search(r"\b(?:video|watched|watching)\b", line):
        return True
    blob = f"{record.get('title') or ''} {record.get('about') or ''}".lower()
    skip = {"every", "about", "which", "their", "there", "would", "could", "still", "where"}
    for word in re.findall(r"[a-z]{5,}", blob):
        if word in skip:
            continue
        plural = word[:-1] + "ies" if word.endswith("y") else word + "s"
        if word in line or plural in line:
            return True
    return bool(
        record.get("kind") == "video"
        and re.search(r"\b(?:which of them|the best|in detail|explain each)\b", line)
    )


def is_saved_link_question(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _RECALL_RE.search(line) or _WATCH_RE.search(line):
        return True
    return bool(
        re.search(r"\b(?:link|video)\b", line)
        and re.search(r"\b(?:what|tell|about|describe|explain)\b", line)
    )


def _dir() -> Path:
    path = Path.home() / ".silva" / "links"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return _dir() / "index.json"


def _load_index() -> list[dict]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def _save_index(rows: list[dict]) -> None:
    _index_path().write_text(json.dumps(rows[-40:], indent=2), encoding="utf-8")


def latest_link() -> dict | None:
    rows = _load_index()
    return rows[-1] if rows else None


def follows_saved_link(text: str) -> bool:
    return follows_saved_record(text, latest_link())


def _fetch(url: str, limit: int = 1_500_000) -> str:
    request = Request(url, headers={"User-Agent": "Silva/1.0"})
    with urlopen(request, timeout=12) as response:
        raw = response.read(limit)
    return raw.decode("utf-8", errors="replace")


def _visible(html: str) -> str:
    text = _TAG_RE.sub(" ", html or "")
    text = _STRIP_RE.sub(" ", text)
    text = unescape(text)
    return " ".join(text.split())


def _description_from_blob(text: str) -> str:
    """Pull the video description out of a YouTube page instead of the page script."""
    if not text:
        return ""
    for pattern in (
        r'"shortDescription":"((?:\\.|[^"\\]){40,1800})"',
        r'"content":"((?:\\.|[^"\\]){40,1800})"',
    ):
        for match in re.finditer(pattern, text):
            raw = match.group(1)
            try:
                cleaned = json.loads('"' + raw + '"')
            except json.JSONDecodeError:
                cleaned = raw.replace("\\n", " ").replace('\\"', '"')
            cleaned = " ".join(str(cleaned).split())
            if "clickTracking" in cleaned or "ytInitialData" in cleaned or cleaned.startswith("http"):
                continue
            if len(cleaned) >= 40:
                return cleaned[:1600]
    return ""


def _clean_title(title: str) -> str:
    cleaned = re.sub(r"\s+-\s+YouTube\s*$", "", str(title or "").strip())
    return cleaned or "that link"


def _youtube_id(url: str) -> str:
    match = _VIDEO_RE.search(url or "")
    return match.group(1) if match else ""


def _captions(video_id: str, page: str) -> str:
    urls = re.findall(r"https://www\.youtube\.com/api/timedtext[^\"\\]+", page or "")
    if not urls:
        return ""
    track = urls[0].replace("\\u0026", "&").replace("\\/", "/")
    try:
        xml = _fetch(track, limit=2_000_000)
    except (OSError, URLError, TimeoutError):
        return ""
    return _visible(xml)


def _read_target(url: str) -> dict:
    video_id = _youtube_id(url)
    page = ""
    try:
        page = _fetch(url)
    except (OSError, URLError, TimeoutError):
        page = ""
    title = ""
    title_match = re.search(r"<title>(.*?)</title>", page, re.I | re.S)
    if title_match:
        title = _visible(title_match.group(1))
    about = _description_from_blob(page)
    captions = _captions(video_id, page) if video_id else ""
    if captions and len(captions) > len(about):
        about = captions[:8000]
    if not about:
        visible = _visible(page)
        if "ytInitialData" not in visible and "About Press Copyright" not in visible:
            about = visible[:4000]
    kind = "video" if video_id else "page"
    return {
        "url": url,
        "title": _clean_title(title or url),
        "kind": kind,
        "about": about[:8000],
        "watched": bool(kind == "video" and about),
    }


def _store(record: dict) -> None:
    folder = _dir()
    name = re.sub(r"[^a-z0-9]+", "-", record["title"].lower())[:40] or "link"
    path = folder / f"{name}.json"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    rows = _load_index()
    rows.append({"url": record["url"], "title": record["title"], "kind": record["kind"], "file": str(path)})
    _save_index(rows)


def _sentences(text: str, count: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+", " ".join((text or "").split()))
    kept = [part for part in parts if part][:count]
    return " ".join(kept)


def useful_text(record: dict) -> str:
    about = str(record.get("about") or "").strip()
    if about:
        return about
    return _description_from_blob(str(record.get("text") or ""))


def comment_on(record: dict, ask: str) -> str:
    title = _clean_title(record.get("title") or "that")
    text = useful_text(record)
    if not text:
        return f"I saved {title}. I don't have more than the title yet."
    summary = _sentences(text, 3)
    line = " ".join(str(ask or "").lower().split())
    author = title.split("-")[0].strip() or "them"
    if "more like" in line or "see more" in line or "watch more" in line:
        return f"I'd look for more from {author}. {summary}"
    if any(word in line for word in ("like", "think", "feel", "didn't")):
        adult = re.search(r"\b(?:sex|nude|naked|porn|fuck)\b", text, re.I)
        if adult:
            return f"I watched {title}. {summary} The adult parts belong in it, and I'd watch another from {author}."
        return f"I watched {title}. {summary} I'd look at another one like it."
    return f"{title} is about this. {summary}"


def recall_speech(text: str) -> str | None:
    row = latest_link()
    if not row:
        return None
    try:
        record = json.loads(Path(row["file"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    return comment_on(record, text)


def read_link(url: str) -> str:
    if _CHILD_HARM_RE.search(url):
        return "I won't keep that link."
    record = _read_target(url)
    if _CHILD_HARM_RE.search(record.get("title") or "") or _CHILD_HARM_RE.search(record.get("text") or ""):
        return "I won't keep that link."
    _store(record)
    title = record["title"]
    if record.get("watched"):
        return f"I skimmed {title} from the link and saved it. I didn't open a search page. Ask me about it when you want."
    if record.get("about"):
        return f"I skimmed the link and saved {title}. Ask me about it when you want."
    return f"I saved {title}. The page didn't give me a description."


def _worker(assistant, url: str) -> None:
    try:
        spoken = read_link(url)
    except Exception:
        spoken = "I couldn't read that link."
    try:
        assistant.say(spoken, interruptible=True)
    except Exception:
        return


def handle_link_speech(assistant, text: str) -> bool:
    line = " ".join(str(text or "").split())
    if is_link_box_phrase(line):
        from silva.gui.link_box_popup import open_link_box

        assistant.say("The box is open. Paste the link and I'll read it without opening a search page.", interruptible=True)

        def submit(raw: str) -> None:
            match = _URL_RE.search(raw)
            url = match.group(0) if match else ""
            if not url:
                assistant.say("That box didn't have a link.", interruptible=True)
                return
            threading.Thread(target=_worker, args=(assistant, url), daemon=True).start()

        open_link_box(submit)
        return True
    if _WATCH_RE.search(line):
        spoken = recall_speech(line)
        if not spoken:
            return False
        assistant.say(spoken, interruptible=True)
        return True
    if follows_saved_link(line):
        spoken = recall_speech(line)
        if not spoken:
            return False
        assistant.say(spoken, interruptible=True)
        return True
    return False
