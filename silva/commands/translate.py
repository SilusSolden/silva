"""Translate from a free dictionary, and keep English unless the user picks a language.

Wiktionary stores the word entry for each language. A short free translation
service turns a whole sentence or a video caption into the language the user
set. Hearing never saves a language it only happened to catch.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from silva.config import CONFIG_DIR

_CORE = "en"
_PATH: Path | None = None

# Name the user can say -> Wiktionary language code, speech locale.
_LANGUAGES: dict[str, tuple[str, str]] = {
    "english": ("en", "en-US"),
    "spanish": ("es", "es-ES"),
    "french": ("fr", "fr-FR"),
    "german": ("de", "de-DE"),
    "italian": ("it", "it-IT"),
    "portuguese": ("pt", "pt-BR"),
    "russian": ("ru", "ru-RU"),
    "chinese": ("zh", "zh-CN"),
    "mandarin": ("zh", "zh-CN"),
    "japanese": ("ja", "ja-JP"),
    "korean": ("ko", "ko-KR"),
    "arabic": ("ar", "ar-SA"),
    "hindi": ("hi", "hi-IN"),
    "dutch": ("nl", "nl-NL"),
    "polish": ("pl", "pl-PL"),
    "turkish": ("tr", "tr-TR"),
    "vietnamese": ("vi", "vi-VN"),
    "swedish": ("sv", "sv-SE"),
    "greek": ("el", "el-GR"),
    "hebrew": ("he", "he-IL"),
    "ukrainian": ("uk", "uk-UA"),
    "romanian": ("ro", "ro-RO"),
    "hungarian": ("hu", "hu-HU"),
    "czech": ("cs", "cs-CZ"),
    "thai": ("th", "th-TH"),
    "indonesian": ("id", "id-ID"),
    "danish": ("da", "da-DK"),
    "finnish": ("fi", "fi-FI"),
    "norwegian": ("no", "nb-NO"),
}

_HEAR_AFTER_ENGLISH = ("es-ES", "fr-FR", "de-DE", "pt-BR", "zh-CN", "ja-JP", "ko-KR", "ru-RU", "ar-SA", "hi-IN")

_SET_RE = re.compile(
    r"\b(?:set (?:my |the )?language to|i speak|my language is|talk to me in|speak to me in|"
    r"from now on (?:use|speak))\s+([a-z][a-z .'-]{1,32})\s*$",
    re.I,
)
_TRANSLATE_INTO_RE = re.compile(r"^\s*translate (?:in)?to\s+([a-z][a-z .'-]{1,32})\s*$", re.I)
_TRANSLATE_RE = re.compile(
    r"\btranslate\s+(?P<body>.+?)\s+(?:to|into)\s+(?P<lang>[a-z][a-z .'-]{1,32})\s*$",
    re.I,
)
_FROM_RE = re.compile(r"\bfrom\s+([a-z][a-z .'-]{1,24})\b", re.I)
_MEAN_RE = re.compile(
    r"\bwhat does\s+([a-z][a-z'-]{1,40})\s+mean(?:\s+in\s+([a-z][a-z .'-]{1,24}))?\b",
    re.I,
)
_VIDEO_RE = re.compile(
    r"\btranslate\s+(?:that|the|this)\s+(?:saved\s+)?video(?:\s+(?:to|into)\s+([a-z][a-z .'-]{1,32}))?\s*$",
    re.I,
)
_ENGLISH_RE = re.compile(
    r"\b(?:back to english|use english|speak english|english only|leave the language alone|leave it in english)\b",
    re.I,
)
_HEAR_ON_RE = re.compile(r"\b(?:hear|listen)(?:\s+in)?\s+(?:other|every|all)\s+languages\b", re.I)
_HEAR_OFF_RE = re.compile(r"\b(?:stop hearing other languages|english only)\b", re.I)


def language_path() -> Path:
    return _PATH or (CONFIG_DIR / "language.json")


def set_language_path(path: Path | None) -> None:
    global _PATH
    _PATH = path


def _blank() -> dict:
    return {"language": _CORE, "set_by_user": False, "hear_all": False}


def _load() -> dict:
    try:
        data = json.loads(language_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _blank()
    if not isinstance(data, dict):
        return _blank()
    data.setdefault("language", _CORE)
    data.setdefault("set_by_user", False)
    data.setdefault("hear_all", False)
    return data


def _save(pref: dict) -> None:
    path = language_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pref, indent=2), encoding="utf-8")


def known_language(name: str) -> tuple[str, str, str] | None:
    cleaned = " ".join(str(name or "").lower().split())
    cleaned = re.sub(r"[^a-z .'-]", "", cleaned).strip(" .")
    found = _LANGUAGES.get(cleaned)
    if not found:
        return None
    return cleaned, found[0], found[1]


def language_name(code: str) -> str:
    base = str(code or "").split("-")[0].lower()
    for name, pair in _LANGUAGES.items():
        if pair[0] == base:
            return name
    return base or "english"


def explicit_language() -> str | None:
    """The language the user named. None means leave the core English setting alone."""
    pref = _load()
    if not pref.get("set_by_user"):
        return None
    code = str(pref.get("language") or _CORE).split("-")[0].lower()
    return code or _CORE


def hear_all() -> bool:
    return bool(_load().get("hear_all"))


def listen_languages() -> list[str]:
    """Locales to try, in order. A miss never becomes the saved language.

    English is always in the list. Other languages are added only when the
    user set one, or when they asked to hear other languages.
    """
    ordered: list[str] = []

    def add(locale: str) -> None:
        if locale and locale not in ordered:
            ordered.append(locale)

    chosen = explicit_language()
    if chosen and chosen != _CORE:
        add(dict((pair[0], pair[1]) for pair in _LANGUAGES.values()).get(chosen, f"{chosen}-{chosen.upper()}"))
    add("en-US")
    if hear_all():
        for locale in _HEAR_AFTER_ENGLISH:
            add(locale)
    return ordered


def set_user_language(name: str) -> str:
    found = known_language(name)
    if not found:
        return f"I don't have a dictionary for {name.strip() or 'that'} yet. English stays the language."
    label, code, _locale = found
    pref = _load()
    pref["language"] = code
    pref["set_by_user"] = True
    _save(pref)
    pretty = label[:1].upper() + label[1:]
    if code == _CORE:
        return "English stays the language. I'll translate into English when you ask."
    return (
        f"I'll use {pretty} when you ask me to translate, and for a saved video in another language. "
        "English stays the fallback if that listen misses."
    )


def use_english() -> str:
    pref = _blank()
    _save(pref)
    return "English is the language again. I left the other setting off."


def set_hear_all(enabled: bool) -> str:
    pref = _load()
    pref["hear_all"] = bool(enabled)
    _save(pref)
    if enabled:
        return (
            "I'll try other languages when English misses, then start the next listen in English again "
            "unless you set a language."
        )
    return "I'll listen in English, or in the language you set, and I won't hunt through the others."


def _script_source(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    if re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if re.search(r"[\u0600-\u06ff]", text):
        return "ar"
    if re.search(r"[\u0400-\u04ff]", text):
        return "ru"
    if re.search(r"[\u0590-\u05ff]", text):
        return "he"
    if re.search(r"[\u0e00-\u0e7f]", text):
        return "th"
    return ""


def _dictionary_dir(code: str) -> Path:
    folder = CONFIG_DIR / "dictionaries" / code
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _read_json(url: str, timeout: float = 8) -> dict | list | None:
    request = Request(url, headers={"User-Agent": "Silva/1.0"})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1_500_000)
    except (OSError, TimeoutError):
        return None
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, (dict, list)) else None


def dictionary_entry(word: str, code: str, *, fetch=None) -> str:
    """Look up one word on that language's Wiktionary and keep the entry."""
    token = re.sub(r"[^a-z0-9'-]+", "", str(word or "").lower())
    if not token or not code:
        return ""
    path = _dictionary_dir(code) / f"{token}.json"
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cached = None
        if isinstance(cached, dict) and cached.get("definition"):
            return str(cached["definition"])
    getter = fetch or _read_json
    url = f"https://{code}.wiktionary.org/api/rest_v1/page/definition/{quote(token)}"
    payload = getter(url)
    definition = _definition_text(payload)
    if not definition and code != "en":
        payload = getter(f"https://en.wiktionary.org/api/rest_v1/page/definition/{quote(token)}")
        definition = _definition_text(payload)
    if not definition:
        return ""
    try:
        path.write_text(
            json.dumps({"word": token, "language": code, "definition": definition}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass
    return definition


def _definition_text(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    for entries in payload.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for item in entry.get("definitions") or []:
                if isinstance(item, dict) and item.get("definition"):
                    text = re.sub(r"<[^>]+>", " ", str(item["definition"]))
                    return " ".join(text.split())[:400]
    return ""


def _mymemory(text: str, source: str, target: str) -> str:
    pair = f"{source}|{target}"
    url = "https://api.mymemory.translated.net/get?q=" + quote(text) + "&langpair=" + quote(pair)
    payload = _read_json(url)
    if not isinstance(payload, dict):
        return ""
    data = payload.get("responseData") or {}
    translated = " ".join(str(data.get("translatedText") or "").split())
    if not translated or translated.lower() == text.lower():
        return ""
    if "MYMEMORY WARNING" in translated or "QUERY LENGTH" in translated:
        return ""
    return translated


def translate_text(text: str, target: str, source: str = "", *, fetch=None) -> str:
    body = " ".join(str(text or "").split())
    target_code = str(target or _CORE).split("-")[0].lower()
    source_code = str(source or "").split("-")[0].lower() or _script_source(body)
    if not body or not target_code:
        return ""
    if source_code and source_code == target_code:
        return body
    words = re.findall(r"[A-Za-z][A-Za-z'-]{1,}", body)
    if len(words) == 1 and source_code and fetch is None:
        dictionary_entry(words[0], source_code)
    if fetch is not None:
        return str(fetch(body, source_code or "en", target_code) or "")
    if not source_code:
        if target_code == _CORE:
            return ""
        source_code = _CORE
    chunks = []
    remaining = body[:1400]
    while remaining and len(chunks) < 3:
        piece = remaining[:450]
        remaining = remaining[450:]
        translated = _mymemory(piece, source_code, target_code)
        if not translated:
            break
        chunks.append(translated)
    return " ".join(chunks)


def translate_saved_record(record: dict, *, target: str = "", source: str = "", translate=None) -> str:
    """Fill record['translation'] when the user has set a language. Otherwise leave the video alone."""
    chosen = target or explicit_language()
    if not chosen:
        return ""
    text = str(record.get("about") or record.get("description") or "").strip()
    if not text:
        return ""
    video_lang = str(source or record.get("speech_language") or "").split("-")[0].lower()
    if not video_lang:
        video_lang = _script_source(text)
    if not video_lang or video_lang == chosen:
        return ""
    if translate is None:
        translated = translate_text(text, chosen, video_lang)
    else:
        translated = str(translate(text, video_lang or "en", chosen) or "")
    if not translated:
        return ""
    record["translation"] = translated[:4000]
    record["translation_language"] = chosen
    record["translation_language_name"] = language_name(chosen)
    name = language_name(chosen)
    pretty = name[:1].upper() + name[1:]
    return f"I translated the video into {pretty}."


def _rewrite_saved(record: dict) -> None:
    from silva.commands.link_box import latest_link

    row = latest_link()
    if not row:
        return
    path = Path(str(row.get("file") or ""))
    if not path.is_file():
        return
    try:
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    except OSError:
        return


def handle_translate_speech(assistant, text: str) -> bool:
    line = " ".join(str(text or "").split())
    if not line:
        return False
    if _ENGLISH_RE.search(line) or _HEAR_OFF_RE.search(line):
        assistant.say(use_english(), interruptible=True)
        return True
    if _HEAR_ON_RE.search(line):
        assistant.say(set_hear_all(True), interruptible=True)
        return True
    video = _VIDEO_RE.search(line)
    if video:
        assistant.say(_translate_video_reply(video.group(1) or ""), interruptible=True)
        return True
    into = _TRANSLATE_INTO_RE.match(line)
    if into:
        assistant.say(set_user_language(into.group(1)), interruptible=True)
        return True
    setting = _SET_RE.search(line)
    if setting:
        assistant.say(set_user_language(setting.group(1)), interruptible=True)
        return True
    meaning = _MEAN_RE.search(line)
    if meaning:
        assistant.say(_meaning_reply(meaning.group(1), meaning.group(2) or ""), interruptible=True)
        return True
    request = _TRANSLATE_RE.search(line)
    if request and not request.group("body").lower().startswith("into"):
        assistant.say(_phrase_reply(request.group("body"), request.group("lang")), interruptible=True)
        return True
    return False


def _meaning_reply(word: str, language: str) -> str:
    target = known_language(language) if language else None
    code = target[1] if target else (explicit_language() or _CORE)
    entry = dictionary_entry(word, code if code != _CORE else "en")
    translated = translate_text(word, code, "" if code == _CORE else "en")
    bits = []
    if translated and translated.lower() != word.lower():
        bits.append(f"{word} in {language_name(code)} is {translated}.")
    if entry:
        bits.append(entry)
    if not bits:
        return f"I couldn't find {word} in the {language_name(code)} dictionary. English stays as it is."
    return " ".join(bits)


def _phrase_reply(body: str, language: str) -> str:
    found = known_language(language)
    if not found:
        return f"I don't have {language.strip()} in the dictionaries yet. I left the language as it is."
    source = ""
    named = _FROM_RE.search(body)
    if named:
        origin = known_language(named.group(1))
        if origin:
            source = origin[1]
            body = _FROM_RE.sub(" ", body)
            body = " ".join(body.split())
    translated = translate_text(body, found[1], source)
    if not translated:
        return f"I couldn't translate that into {found[0]}. I left it alone."
    return f"In {found[0]}: {translated}"


def _translate_video_reply(language: str) -> str:
    from silva.commands.link_study import _latest_record

    record = _latest_record()
    if not record:
        return "I don't have a saved video to translate."
    target = ""
    if language:
        found = known_language(language)
        if not found:
            return f"I don't have {language.strip()} in the dictionaries yet. I left the video as it is."
        target = found[1]
    elif explicit_language():
        target = explicit_language() or ""
    else:
        return "Tell me the language, or set your language first. I left the video as it is."
    note = translate_saved_record(record, target=target)
    if not note:
        return "That video is already in that language, or I couldn't read enough of it. I left it as it is."
    _rewrite_saved(record)
    text = str(record.get("translation") or "")
    clipped = text[:500]
    return f"{note} {clipped}"
