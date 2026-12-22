"""Turn a saved link into a description, a normal topic skim, and a DIY folder when the video is a build."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from silva.config import CONFIG_DIR

_ADVANCED_RE = re.compile(
    r"\b(?:electrical|electricity|wiring|circuit|circuits|breaker|voltage|amperage|"
    r"transformer|inverter|conduit|subpanel|electronics|resistor|capacitor)\b",
    re.I,
)
_CRAFT_RE = re.compile(
    r"\b(?:how to|diy|do it yourself|tutorial|homemade|step by step|make your own|"
    r"wire up|wiring a|install a|installing a)\b",
    re.I,
)
_OPEN_SAVED_RE = re.compile(
    r"\b(?:let's watch it|lets watch it|play that video|watch it with me)\b|"
    r"\b(?:open|play|watch)\b.{0,32}\b(?:saved |that |the |this )?(?:video|link)\b|"
    r"\b(?:open|show)\b.{0,24}\b(?:diy(?: folder| guide)?|the guide|diagrams?)\b",
    re.I,
)
_DETAIL_RE = re.compile(
    r"\b(?:what are the parts|what parts|parts list|what are the steps|"
    r"how do i make it|how do you make it|how is it made|"
    r"describe (?:it|that|the video|the link)|what is it about|what's it about)\b",
    re.I,
)
_SHORT_DETAIL_RE = re.compile(
    r"^(?:can you |please )?(?:describe it|describe that|what is it|what is that|what's it about)\??$",
    re.I,
)
_PART_WORD_RE = re.compile(
    r"\b(?:wire|wires|cable|breaker|outlet|switch|screw|screws|bolt|bolts|nut|board|"
    r"plywood|pipe|fitting|connector|battery|panel|resistor|capacitor|solder|nail|"
    r"hinge|motor|pump|valve|tape|glue|clamp|lumber|stud|receptacle|conduit|inverter|"
    r"fuse|transformer|diode|bracket|washer|multimeter|subpanel)\b",
    re.I,
)
_STEP_RE = re.compile(
    r"^(?:first|next|then|now|after that|finally|step\s*\d+|\d+[.)])\b|"
    r"^(?:cut|attach|connect|install|place|drill|screw|solder|measure|strip|mount|"
    r"turn|remove|add|set|wire|run|secure|tighten|check|mark|clamp|glue|sand|"
    r"shut|kill|cap|splice|land)\b",
    re.I,
)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


_NEED_RE = re.compile(
    r"\b(?:what (?:do i|should i|would i|to) (?:get|buy|need)|what i need|"
    r"what(?:'s| is) needed|needed to|what to get|things to get|"
    r"items?(?: to get| do i need| i need)?|materials|supplies|shopping list|check ?list|"
    r"parts list|objects (?:in|from|for)|to copy (?:it|that|this)|on my own|"
    r"(?:do|make|build) (?:it|that|this) myself)\b",
    re.I,
)
_REMIND_RE = re.compile(
    r"\b(?:remind me (?:of |about )?(?:the )?(?:check ?list|list|items|parts)|"
    r"(?:read|what(?:'s| is) on) (?:the )?(?:check ?list|parts list)|"
    r"what did i need (?:for|from) (?:that|the|this) video)\b",
    re.I,
)
_SHOW_ITEMS_RE = re.compile(
    r"\b(?:show|open|display|pull up)(?: me)? (?:the |my )?(?:items|parts|check ?list)\b|"
    r"\blet me see (?:the |my )?(?:items|parts|check ?list)\b",
    re.I,
)
_ASSEMBLE_RE = re.compile(
    r"\b(?:how (?:do i |do you |can i |to )?assemble|"
    r"assembl(?:e|ing) (?:it|this|that|them)|assembly|"
    r"put (?:it|them|this|that) together|"
    r"the way (?:it|the video|he|she) shows|"
    r"how it goes together|"
    r"how (?:do i |do you |to |can i )(?:make|build) (?:it|this|that|them)|"
    r"how is it (?:made|built|assembled))\b",
    re.I,
)
_SPONSOR_RE = re.compile(
    r"\b(?:altium|jlcpcb|octopart|subscribe|sponsor|free trial|coupon|click here)\b|https?://",
    re.I,
)
_ITEM_MARK_RE = re.compile(
    r"\b(?:you(?:'ll| will)? need|we(?:'ll| will)? need|i need|i used|we used|using|"
    r"you use|we use|get some|get a|buy a|buy some|parts are|materials are|"
    r"the parts|made (?:from|of|with)|consists of|required)\b",
    re.I,
)
_CHAPTER_RE = re.compile(
    r"\b\d{1,2}:\d{2}(?::\d{2})?\s+([A-Za-z][^0-9\n]{1,40}?)(?=\s+\d{1,2}:\d{2}\b|\s*$)",
    re.I,
)
_BULLET_RE = re.compile(r"(?:^|\n)\s*(?:[-*•]|\d{1,2}[.)])\s+([^\n]{2,60})")
_LIST_HEADER_RE = re.compile(
    r"\b(?:materials|parts list|parts|tools|supplies|components|"
    r"you(?:'ll| will) need|what you need|shopping list)\s*:\s*([^\n]+)",
    re.I,
)
_THING_WORD_RE = re.compile(
    r"\b(?:magnets?|bearings?|coils?|bolts?|screws?|rotors?|stators?|shafts?|"
    r"housings?|diodes?|batter(?:y|ies)|plywood|motors?|pulleys?|resistors?|"
    r"capacitors?|inverters?|fuses?|transformers?|spools?|filaments?|"
    r"alkaline|lipo|nimh|lithium-ion|lead-acid|sodium-ion|solid-state|"
    r"wires?|cells?|boards?|panels?|belts?|steel|copper|pipes?|nuts?|"
    r"gears?|springs?|tapes?|glues?|holders?|cables?|plugs?|washers?|"
    r"brackets?|spacers?|hoses?|gaskets?|connectors?|terminals?|solder)\b",
    re.I,
)
_ITEM_SKIP = {
    "it", "them", "this", "that", "one", "video", "subscribe", "something", "anything",
    "here", "there", "today", "again", "more", "people", "intro", "outro",
    "introduction", "thanks", "thank you", "music", "preview", "welcome",
}
_NOT_MODIFIER = {
    "the", "a", "an", "and", "or", "of", "to", "for", "with", "on", "in", "from",
    "uses", "using", "use", "used", "need", "needs", "needed", "is", "are", "was",
    "this", "that", "these", "those", "my", "our", "your", "some", "into", "over",
    "then", "than", "its", "it's", "we", "i", "you", "get", "buy", "make", "made",
}
_BARE_THING = {
    "wire", "wires", "cell", "cells", "board", "boards", "panel", "panels",
    "belt", "belts", "steel", "copper", "pipe", "pipes", "nut", "nuts",
    "gear", "gears", "spring", "springs", "tape", "tapes", "glue", "glues",
    "holder", "holders", "cable", "cables", "plug", "plugs",
}


def is_video_needs_ask(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if not line or not _NEED_RE.search(line):
        return False
    if re.search(r"\b(?:dinner|lunch|breakfast|weather|today|tomorrow)\b", line):
        return False
    if re.search(r"\b(?:video|link|saved|checklist|materials|supplies|parts|items|myself|copy)\b", line):
        return True
    return bool(re.search(r"\b(?:get|buy|items|checklist|materials)\b", line) and re.search(r"\bneed", line))


def is_checklist_remind(text: str) -> bool:
    return bool(_REMIND_RE.search(" ".join(str(text or "").split())))


def is_show_items(text: str) -> bool:
    return bool(_SHOW_ITEMS_RE.search(" ".join(str(text or "").split())))


def is_assemble_ask(text: str) -> bool:
    """How to put the saved build together the way the video shows."""
    return bool(_ASSEMBLE_RE.search(" ".join(str(text or "").split())))


def _clean_item(piece: str) -> str:
    text = re.sub(r"\b(?:the|a|an|some|my|our|your|to|of|for|this|that|these|those)\b", " ", piece, flags=re.I)
    text = re.sub(r"[^A-Za-z0-9 .'/-]", " ", text)
    text = " ".join(text.split()).strip(" .,-/")
    key = text.lower()
    if not text or key in _ITEM_SKIP or len(text) < 3 or len(text) > 60:
        return ""
    if len(text.split()) > 8:
        return ""
    if _SPONSOR_RE.search(text):
        return ""
    return text


def _remember(found: list[str], seen: set[str], piece: str) -> bool:
    item = _clean_item(piece)
    key = item.lower()
    if not item or key in seen or key in _ITEM_SKIP:
        return False
    for older in list(found):
        other = older.lower()
        if key == other or key in other:
            return False
        if other in key:
            found.remove(older)
            seen.discard(other)
    seen.add(key)
    found.append(item)
    return True


def _thing_phrases(sentence: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'+-]*", sentence)
    phrases: list[str] = []
    for index, word in enumerate(words):
        if _THING_WORD_RE.fullmatch(word) is None:
            continue
        start = index
        taken = 0
        while start > 0 and taken < 3:
            prev = words[start - 1]
            if prev.lower() in _NOT_MODIFIER:
                break
            start -= 1
            taken += 1
        phrase = " ".join(words[start:index + 1])
        if phrase.lower() in _BARE_THING:
            continue
        phrases.append(phrase)
    return phrases


def items_from_transcript(text: str) -> list[str]:
    """Items the video's own words name. Sponsor lines are skipped."""
    found: list[str] = []
    seen: set[str] = set()
    for sentence in _sentences(text):
        if _SPONSOR_RE.search(sentence):
            continue
        pieces: list[str] = []
        mark = _ITEM_MARK_RE.search(sentence)
        if mark is not None:
            pieces.extend(re.split(r",|;| and ", sentence[mark.end():]))
        pieces.extend(_thing_phrases(sentence))
        for piece in pieces:
            _remember(found, seen, piece)
            if len(found) >= 16:
                return found
    return found


def items_from_description(text: str) -> list[str]:
    """Listed lines in a video description. Sponsor lines are left out."""
    raw = str(text or "").replace("\\n", "\n")
    kept = [sentence for sentence in _sentences(raw) if sentence and not _SPONSOR_RE.search(sentence)]
    body = "\n".join(kept)
    found: list[str] = []
    seen: set[str] = set()
    for match in _CHAPTER_RE.finditer(raw):
        label = match.group(1).strip(" .,-")
        if _SPONSOR_RE.search(label):
            continue
        _remember(found, seen, label)
    for match in _BULLET_RE.finditer(body):
        _remember(found, seen, match.group(1))
    for match in _LIST_HEADER_RE.finditer(body):
        for piece in re.split(r",|;| and ", match.group(1)):
            _remember(found, seen, piece)
    for item in items_from_transcript(body):
        _remember(found, seen, item)
        if len(found) >= 16:
            break
    return found[:16]


def _usable_about(text: str) -> str:
    body = " ".join(str(text or "").split())
    if not body or body.count("http") >= 2 or _SPONSOR_RE.search(body):
        return ""
    return body


def _cues_from_timedtext(xml: str) -> str:
    lines: list[str] = []
    blocks = re.findall(r"<p\b[^>]*>(.*?)</p>", xml or "", flags=re.S)
    if not blocks:
        blocks = re.findall(r"<text\b[^>]*>(.*?)</text>", xml or "", flags=re.S)
    for inner in blocks:
        words = re.sub(r"<[^>]+>", " ", inner)
        words = words.replace("&#39;", "'").replace("&amp;", "&").replace("&quot;", '"')
        words = " ".join(words.split())
        if words and not (words.startswith("[") and words.endswith("]")):
            lines.append(words)
    return " ".join(lines)


def _watch_saved_video(url: str) -> tuple[str, str, str]:
    """Description, spoken words, and caption language from the video page."""
    from silva.commands.link_box import _youtube_id

    video_id = _youtube_id(url)
    if not video_id:
        return "", "", ""
    payload = {
        "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38", "hl": "en"}},
        "videoId": video_id,
    }
    request = Request(
        "https://www.youtube.com/youtubei/v1/player",
        data=json.dumps(payload).encode("utf-8"),
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
    except (OSError, URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return "", "", ""
    description = str((data.get("videoDetails") or {}).get("shortDescription") or "")
    tracks = (
        ((data.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get("captionTracks")
        or []
    )
    chosen = None
    language = ""
    for track in tracks:
        code = str(track.get("languageCode") or "")
        if code.lower().startswith("en"):
            chosen = track
            language = code
            break
    if chosen is None and tracks:
        chosen = tracks[0]
        language = str(chosen.get("languageCode") or "")
    spoken = ""
    base = str((chosen or {}).get("baseUrl") or "")
    if base:
        try:
            with urlopen(Request(base, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as response:
                spoken = _cues_from_timedtext(response.read().decode("utf-8", errors="replace"))
        except (OSError, URLError, TimeoutError, ValueError):
            spoken = ""
    return description, spoken, language


def _to_user_language(text: str, source: str, translate) -> str:
    code = str(source or "").split("-")[0].lower()
    if not text or code in {"", "en"}:
        return text
    fn = translate
    if fn is None:
        try:
            from silva.commands.translate import explicit_language, translate_text

            fn = translate_text
            target = explicit_language() or "en"
        except Exception:
            return text
    else:
        target = "en"
    pieces = []
    remaining = text[:2400]
    while remaining and len(pieces) < 6:
        chunk = remaining[:400]
        remaining = remaining[400:]
        try:
            turned = fn(chunk, target, code)
        except Exception:
            turned = ""
        pieces.append(str(turned or "").strip() or chunk)
    return " ".join(pieces)


def _write_saved_record(record: dict) -> None:
    try:
        from silva.commands.link_box import latest_link

        row = latest_link()
        if row and str(row.get("url") or "") == str(record.get("url") or ""):
            Path(str(row.get("file") or "")).write_text(json.dumps(record, indent=2), encoding="utf-8")
    except Exception:
        pass


def _write_checklist_file(record: dict) -> None:
    folder = str(record.get("diy") or "")
    if not folder or not Path(folder).is_dir():
        return
    items = [str(item).strip() for item in (record.get("checklist") or []) if str(item).strip()]
    steps = [str(step).strip() for step in (record.get("assembly") or []) if str(step).strip()]
    title = str(record.get("title") or "Checklist")
    lines = [title, "", "Items"]
    if items:
        lines.extend(f"{index}. {item}" for index, item in enumerate(items, start=1))
    else:
        lines.append("The video did not name the parts.")
    if steps:
        lines.extend(["", "How to assemble it"])
        lines.extend(f"{index}. {step}" for index, step in enumerate(steps, start=1))
    try:
        (Path(folder) / "checklist.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def _store_checklist(record: dict, items: list[str]) -> None:
    record["checklist"] = list(items)
    _write_saved_record(record)
    _write_checklist_file(record)


def _store_assembly(record: dict, steps: list[str]) -> None:
    record["assembly"] = list(steps)
    _write_saved_record(record)
    _write_checklist_file(record)


def build_checklist(
    record: dict,
    *,
    captions: str | None = None,
    translate=None,
    watch: bool = True,
    frames=None,
    see=None,
) -> list[str]:
    """Read the description, the words, and the frames, then store the item checklist."""
    stored = [str(item).strip() for item in (record.get("checklist") or []) if str(item).strip()]
    if stored and captions is None:
        return stored
    description = str(record.get("about") or record.get("description") or "")
    text = captions
    language = str(record.get("speech_language") or "")
    if text is None and watch and record.get("url"):
        live_description, text, live_language = _watch_saved_video(str(record.get("url") or ""))
        if live_description:
            description = live_description
        if live_language:
            language = live_language
    if "ytInitialData" in description or "clickTracking" in description:
        description = ""
    if text and language:
        text = _to_user_language(text, language, translate)
    items: list[str] = []
    seen: set[str] = set()
    for item in items_from_description(description):
        _remember(items, seen, item)
    for item in items_from_transcript(text or ""):
        _remember(items, seen, item)
        if len(items) >= 16:
            break
    if not items and not text:
        for item in items_from_transcript(_usable_about(description)):
            _remember(items, seen, item)
    if not items:
        for part in record.get("parts") or []:
            if str(part).strip() and not _SPONSOR_RE.search(str(part)):
                _remember(items, seen, str(part))
    if frames is None and watch:
        try:
            from silva.commands.link_frames import watch_items

            for item in watch_items(record, see):
                _remember(items, seen, item)
        except Exception:
            pass
    elif frames:
        from silva.commands.link_frames import items_from_frames, see_frame

        for item in items_from_frames(frames, see or see_frame):
            _remember(items, seen, item)
    items = items[:16]
    if items:
        _store_checklist(record, items[:16])
    return items[:16]


def checklist_speech(record: dict, items: list[str]) -> str:
    title = str(record.get("title") or "that video")
    if not items:
        return "I watched the video, but it never named what to get."
    body = ", ".join(f"{index} {item}" for index, item in enumerate(items, start=1))
    return f"Checklist for {title}. {body}."


def item_line(name: str) -> str:
    """The part, plus what it is."""
    label = " ".join(str(name or "").split())
    if not label:
        return ""
    try:
        from silva.commands.link_frames import note_for_item

        note = note_for_item(label)
    except Exception:
        note = ""
    if note:
        return f"{label} — {note}"
    return label


def assembly_from_text(text: str) -> list[str]:
    """Spoken or written build steps. Sponsor lines are left out."""
    steps: list[str] = []
    for sentence in _sentences(text):
        if _SPONSOR_RE.search(sentence):
            continue
        if not _STEP_RE.search(sentence):
            continue
        steps.append(sentence[:220])
        if len(steps) >= 8:
            break
    return steps


def build_assembly(
    record: dict,
    *,
    captions: str | None = None,
    translate=None,
    watch: bool = True,
    frames=None,
    see=None,
) -> list[str]:
    """How the video puts the parts together. Stored once it is known."""
    stored = [str(step).strip() for step in (record.get("assembly") or []) if str(step).strip()]
    if stored and captions is None and frames is None:
        return stored
    description = str(record.get("about") or record.get("description") or "")
    text = captions
    language = str(record.get("speech_language") or "")
    if text is None and watch and record.get("url"):
        live_description, text, live_language = _watch_saved_video(str(record.get("url") or ""))
        if live_description:
            description = live_description
        if live_language:
            language = live_language
    if "ytInitialData" in description or "clickTracking" in description:
        description = ""
    if text and language:
        text = _to_user_language(text, language, translate)
    steps = assembly_from_text(text or "")
    if not steps:
        steps = assembly_from_text(_usable_about(description))
    if not steps and frames is not None:
        from silva.commands.link_frames import scenes_from_frames, see_frame

        steps = scenes_from_frames(frames, see or see_frame)
    elif not steps and watch:
        try:
            from silva.commands.link_frames import watch_scenes

            steps = watch_scenes(record, see)
        except Exception:
            steps = []
    steps = steps[:8]
    if steps:
        _store_assembly(record, steps)
    return steps


def needed_reply(
    record: dict,
    *,
    captions: str | None = None,
    translate=None,
    watch: bool = True,
    frames=None,
    see=None,
) -> str:
    """Checklist of what the description, the words, and the frames show."""
    items = build_checklist(
        record,
        captions=captions,
        translate=translate,
        watch=watch,
        frames=frames,
        see=see,
    )
    return checklist_speech(record, items)


def is_saved_detail_ask(text: str) -> bool:
    line = " ".join(str(text or "").lower().split())
    if _DETAIL_RE.search(line):
        return True
    return bool(_SHORT_DETAIL_RE.match(line))


def is_open_saved_phrase(text: str) -> bool:
    line = " ".join(str(text or "").split())
    if re.search(r"\bbox\b", line, re.I):
        return False
    if re.search(r"\bsave this link\b|\bsaved links\b|\bopen the save\b", line, re.I):
        return False
    return bool(_OPEN_SAVED_RE.search(line))


def _slug(title: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")[:48]
    return text or "project"


def _sentences(text: str) -> list[str]:
    parts = _SENTENCE_RE.split(" ".join(str(text or "").split()))
    return [part.strip() for part in parts if part.strip()]


def _clock(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


def topic_flags(title: str, about: str = "") -> tuple[bool, bool]:
    blob = f"{title} {about}"
    return bool(_ADVANCED_RE.search(blob)), bool(_CRAFT_RE.search(blob))


def parts_from_text(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(chunk: str) -> None:
        cleaned = " ".join(chunk.split()).strip(" .,-")
        key = cleaned.lower()
        if not cleaned or key in seen or len(cleaned) < 3 or len(cleaned) > 80:
            return
        if not _PART_WORD_RE.search(cleaned):
            return
        for older in list(found):
            other = older.lower()
            if key in other:
                return
            if other in key:
                found.remove(older)
                seen.discard(other)
        seen.add(key)
        found.append(cleaned)

    for sentence in _sentences(text):
        if not re.search(r"\b(?:need|needs|using|use|parts|materials|tools|grab|get|with)\b", sentence, re.I):
            continue
        for chunk in re.split(r",| and ", sentence):
            add(chunk)
    for match in _PART_WORD_RE.finditer(text or ""):
        add(match.group(0))
    return found[:24]


def steps_from_text(text: str, cues: list[tuple[float, str]] | None = None) -> list[dict]:
    steps: list[dict] = []
    if cues:
        for start, words in cues:
            sentence = " ".join(str(words).split())
            if _STEP_RE.search(sentence):
                steps.append({"at": _clock(start), "text": sentence[:220]})
            if len(steps) >= 16:
                break
    if steps:
        return steps
    for sentence in _sentences(text):
        if _STEP_RE.search(sentence):
            steps.append({"at": "", "text": sentence[:220]})
        if len(steps) >= 16:
            break
    if steps:
        return steps
    for sentence in _sentences(text)[:6]:
        steps.append({"at": "", "text": sentence[:220]})
    return steps


def _description(title: str, about: str, advanced: bool, craft: bool) -> str:
    if craft and advanced:
        kind = "a how-to on the electrical work in the video"
    elif craft:
        kind = "a how-to"
    elif advanced:
        kind = "an electrical video"
    else:
        kind = "a video"
    lead = _sentences(about)[:2]
    detail = " ".join(lead)
    if detail:
        return f"{title} is {kind}. {detail}"
    return f"{title} is {kind}."


def _write_guide(folder: Path, record: dict, study: str) -> None:
    title = str(record.get("title") or "Untitled")
    parts = list(record.get("parts") or [])
    steps = list(record.get("steps") or [])
    diagrams = list(record.get("diagrams") or [])
    lines = [
        title,
        str(record.get("url") or ""),
        "",
        "What it is",
        str(record.get("description") or ""),
        "",
        "Parts",
    ]
    if parts:
        lines.extend(f"- {part}" for part in parts)
    else:
        lines.append("- The video did not name the parts in the words I could read.")
    lines.extend(["", "Steps"])
    if steps:
        for index, step in enumerate(steps, start=1):
            stamp = f" [{step['at']}]" if step.get("at") else ""
            lines.append(f"{index}.{stamp} {step.get('text') or ''}".strip())
    else:
        lines.append("1. The video did not give a spoken step I could separate.")
    lines.extend(["", "Diagrams"])
    if diagrams:
        lines.extend(f"- {path}" for path in diagrams)
    else:
        lines.append("- No still from the video was available.")
    if study:
        lines.extend(["", "What it's about", study[:4000]])
    if record.get("video_file"):
        lines.extend(["", "Video file", str(record["video_file"])])
    (folder / "guide.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / "guide.json").write_text(
        json.dumps(
            {
                "title": title,
                "url": record.get("url") or "",
                "description": record.get("description") or "",
                "parts": parts,
                "steps": steps,
                "diagrams": diagrams,
                "video_file": record.get("video_file") or "",
                "study": study[:4000],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _download(url: str, dest: Path, limit: int = 4_000_000) -> bool:
    request = Request(url, headers={"User-Agent": "Silva/1.0"})
    try:
        with urlopen(request, timeout=12) as response:
            raw = response.read(limit)
    except (OSError, URLError, TimeoutError):
        return False
    if len(raw) < 5000 or raw[:1] == b"<":
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    return True


def _save_diagrams(video_id: str, folder: Path) -> list[str]:
    if not video_id:
        return []
    saved: list[str] = []
    names = ("maxresdefault.jpg", "sddefault.jpg", "hqdefault.jpg")
    for name in names:
        dest = folder / "diagrams" / name
        url = f"https://i.ytimg.com/vi/{video_id}/{name}"
        if _download(url, dest):
            saved.append(str(dest))
        if len(saved) >= 2:
            break
    return saved


def _save_video_file(url: str, folder: Path) -> str:
    tool = shutil.which("yt-dlp") or shutil.which("youtube-dl")
    if not tool or not url:
        return ""
    folder.mkdir(parents=True, exist_ok=True)
    pattern = str(folder / "video.%(ext)s")
    command = [
        tool,
        "--no-playlist",
        "--max-filesize",
        "200M",
        "-f",
        "mp4/best[height<=720]",
        "-o",
        pattern,
        url,
    ]
    try:
        subprocess.run(command, timeout=90, check=False, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    found = sorted(folder.glob("video.*"))
    return str(found[0]) if found else ""


def _frames_from_video(video_file: str, steps: list[dict], folder: Path) -> list[str]:
    if not video_file or not steps:
        return []
    try:
        import cv2
    except Exception:
        return []
    capture = cv2.VideoCapture(video_file)
    if not capture.isOpened():
        return []
    saved: list[str] = []
    try:
        for index, step in enumerate(steps[:8], start=1):
            stamp = str(step.get("at") or "")
            if ":" not in stamp:
                continue
            minutes, seconds = stamp.split(":", 1)
            try:
                at = int(minutes) * 60 + int(seconds)
            except ValueError:
                continue
            capture.set(cv2.CAP_PROP_POS_MSEC, at * 1000)
            ok, frame = capture.read()
            if not ok or frame is None:
                continue
            dest = folder / "diagrams" / f"step-{index:02d}.jpg"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if cv2.imwrite(str(dest), frame):
                saved.append(str(dest))
    finally:
        capture.release()
    return saved


def _skim(query: str, skim) -> str:
    if skim is None:
        try:
            from silva.commands.knowledge_skim import skim_topic

            skim = skim_topic
        except Exception:
            return ""
    try:
        result = skim(query)
    except Exception:
        return ""
    full = getattr(result, "full", None)
    if full is None and isinstance(result, dict):
        full = result.get("full") or result.get("body") or ""
    return " ".join(str(full or "").split())[:4000]


def _store_knowledge(title: str, body: str, category: str, store) -> None:
    if not body:
        return
    if store is None:
        try:
            from silva.commands.knowledge_store import save_knowledge

            store = save_knowledge
        except Exception:
            return
    try:
        store(title, body, category=category)
    except TypeError:
        try:
            store(title, body)
        except Exception:
            return
    except Exception:
        return


def study_saved_link(
    record: dict,
    *,
    root: Path | None = None,
    skim=None,
    store=None,
    fetch_images: bool = True,
    fetch_video: bool = True,
) -> str:
    """Fill description, skim advanced topics, and file a craft video. Returns one spoken sentence."""
    title = str(record.get("title") or "that video")
    about = str(record.get("about") or "")
    advanced, craft = topic_flags(title, about)
    record["advanced"] = advanced
    record["craft"] = craft
    record["description"] = _description(title, about, advanced, craft)
    translation_note = ""
    try:
        from silva.commands.translate import translate_saved_record

        translation_note = translate_saved_record(record)
    except Exception:
        translation_note = ""
    record["parts"] = parts_from_text(about) if craft or advanced else []
    record["steps"] = steps_from_text(about) if craft else []
    study = ""
    if advanced or craft:
        study = _skim(title, skim)
        if study:
            record["study"] = study
            _store_knowledge(title, study, "diy" if craft else "electrical", store)
    notes: list[str] = []
    if advanced and study:
        notes.append("I looked it up the same way I look up a topic and saved what it's about.")
    if translation_note:
        notes.append(translation_note)
    if not craft:
        record["diy"] = ""
        record["diagrams"] = []
        if advanced and fetch_video and record.get("kind") == "video" and record.get("url"):
            video_dir = (root or CONFIG_DIR) / "links" / "videos" / _slug(title)
            record["video_file"] = _save_video_file(str(record["url"]), video_dir)
            if record["video_file"]:
                notes.append("The video file is saved with the link.")
        else:
            record["video_file"] = record.get("video_file") or ""
        return " ".join(notes)

    from silva.commands.link_box import _youtube_id

    cues: list[tuple[float, str]] = []
    if record.get("url"):
        try:
            from silva.commands.video_captions import timed_captions

            cues = timed_captions(str(record["url"]))
        except Exception:
            cues = []
    if cues:
        record["steps"] = steps_from_text(about, cues)

    slug = _slug(title)
    token = re.sub(r"[^a-z0-9]", "", str(record.get("url") or ""))[-6:] or "item"
    folder = (root or (CONFIG_DIR / "diy")) / f"{slug}-{token}"
    folder.mkdir(parents=True, exist_ok=True)
    diagrams: list[str] = []
    video_id = _youtube_id(str(record.get("url") or ""))
    if fetch_images and video_id:
        diagrams.extend(_save_diagrams(video_id, folder))
    video_file = ""
    if fetch_video and record.get("url"):
        video_file = _save_video_file(str(record["url"]), folder)
    if video_file:
        diagrams.extend(_frames_from_video(video_file, list(record.get("steps") or []), folder))
    record["diagrams"] = diagrams
    record["video_file"] = video_file
    record["diy"] = str(folder)
    _write_guide(folder, record, study)
    notes.append("I saved a DIY folder with the parts, the steps, and the pictures from the video.")
    if video_file:
        notes.append("The video file is in that folder.")
    return " ".join(notes)


def _latest_record() -> dict | None:
    from silva.commands.link_box import latest_link

    row = latest_link()
    if not row:
        return None
    try:
        data = json.loads(Path(row["file"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError, KeyError):
        return None
    return data if isinstance(data, dict) else None


def answer_saved(record: dict, ask: str) -> str | None:
    line = " ".join(str(ask or "").lower().split())
    if not is_saved_detail_ask(line) and not re.search(r"\b(?:parts|steps|describe|what is)\b", line):
        return None
    if re.search(r"\b(?:parts|part list)\b", line) and record.get("parts"):
        listed = ", ".join(str(part) for part in record["parts"][:8])
        return f"The parts named in the video are {listed}."
    if re.search(r"\b(?:steps|how do i make|how do you make|how is it made)\b", line) and record.get("steps"):
        clean = [
            step
            for step in record["steps"]
            if not _SPONSOR_RE.search(str(step.get("text") or ""))
        ]
        if clean:
            bits = []
            for index, step in enumerate(clean[:4], start=1):
                stamp = f" at {step['at']}" if step.get("at") else ""
                bits.append(f"{index}. {step.get('text')}{stamp}")
            extra = " The rest is in the DIY folder." if len(clean) > 4 else ""
            return "The steps go like this. " + " ".join(bits) + extra
    description = str(record.get("description") or "").strip()
    if description and re.search(
        r"\b(?:describe|what is it|what was it|what's it|what it is|what is that|what was that)\b",
        line,
    ):
        folder = str(record.get("diy") or "")
        if folder:
            spoken = f"{description} The DIY folder is saved with the parts and the steps."
        elif record.get("study"):
            spoken = f"{description} I also saved a longer note on what it's about."
        else:
            spoken = description
        translation = str(record.get("translation") or "").strip()
        if translation:
            name = str(record.get("translation_language_name") or "your language")
            return f"{spoken} Translated into {name}: {translation[:500]}"
        return spoken
    return None


def _open_target(path: str) -> bool:
    if not path:
        return False
    if not path.startswith("http") and not Path(path).exists():
        return False
    try:
        os.startfile(path)
    except OSError:
        return False
    return True


def saved_open_reply(text: str) -> str | None:
    if not is_open_saved_phrase(text):
        return None
    record = _latest_record()
    if not record:
        return "I don't have a saved link to open."
    line = " ".join(str(text or "").lower().split())
    if re.search(r"\b(?:diy|guide|diagrams?|folder)\b", line):
        folder = str(record.get("diy") or "")
        diagrams = folder and str(Path(folder) / "diagrams")
        target = diagrams if diagrams and "diagram" in line and Path(diagrams).is_dir() else folder
        guide = str(Path(folder) / "guide.txt") if folder else ""
        if target and _open_target(target):
            return "The DIY folder is open."
        if guide and _open_target(guide):
            return "The guide is open."
        return "That saved link does not have a DIY folder."
    video = str(record.get("video_file") or "")
    if video and _open_target(video):
        return "The saved video is open."
    url = str(record.get("url") or "")
    if url and _open_target(url):
        return "The saved link is open."
    return "I saved the note, but I couldn't open the video."
