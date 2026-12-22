"""Natural voice: Silva learns how you talk and how she should talk. No AI model.

Everything here is plain rules plus a small memory file
(~/.silva/natural_voice.json). Nothing is sent anywhere.

Teach her by talking normally:
  "you should have said hey what's up"      -> next time you say that line, she answers that way
  "next time just say sure thing"            -> same
  "that sounded weird"                       -> she asks "How would you say it?" and learns your answer
  "don't say affirmative, say got it"        -> she swaps those words in everything she says
  "instead of hello there say hey"           -> same
  "it's pronounced pee-can"  / "say pecan like pee-can" -> she pronounces the word your way
  "I like how you said that" / "perfect"     -> she keeps that answer for that line
  "talk more casual" / "talk more proper"    -> how relaxed her wording is
  "what have you learned"                    -> she tells you what you taught her
  "forget what I taught you about hello"     -> removes it

She also notices on her own:
  - the words you use (yeah / yep / alright, contractions) and mirrors them
  - how you feel from what you say (happy, excited, sad, stressed, tired, thankful, frustrated)
    and answers with a fitting opener and a matching tone of voice
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from collections import deque

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

STORE_FILE = CONFIG_DIR / "natural_voice.json"
_LOCK = threading.RLock()
_CACHE: dict | None = None

# Recent turns, kept in memory only.
_USER_LINES: dict[str, deque] = {}
_SILVA_LAST: dict[str, str] = {}
_PENDING_TEACH: dict[str, tuple[str, float]] = {}  # user -> (user line to teach, when asked)
_FEELING: dict[str, tuple[str, float, bool]] = {}  # user -> (feeling, when, opener still owed)
_OPENER_USED: dict[str, float] = {}
_LINE_PROSODY: dict[str, str] = {"rate": "+0%", "pitch": "+0Hz", "volume": "+0%"}

PENDING_SECONDS = 90.0
FEELING_SECONDS = 25.0
OPENER_COOLDOWN = 45.0

# ------------------------------------------------------------------ storage


def _default() -> dict:
    return {"users": {}}


def _read() -> dict:
    global _CACHE
    with _LOCK:
        if _CACHE is not None:
            return _CACHE
        try:
            data = json.loads(STORE_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("users"), dict):
                data = _default()
        except (OSError, ValueError):
            data = _default()
        _CACHE = data
        return data


def _write() -> None:
    with _LOCK:
        data = _read()
        try:
            STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = STORE_FILE.with_suffix(".json.tmp")
            temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temp.replace(STORE_FILE)
        except OSError:
            pass


def _key(user_id: str) -> str:
    return str(user_id or "guest").strip().lower() or "guest"


def _user(user_id: str) -> dict:
    data = _read()
    bucket = data["users"].setdefault(_key(user_id), {})
    bucket.setdefault("rewrites", [])
    bucket.setdefault("pronounce", {})
    bucket.setdefault("style", {"lines": 0, "contractions": 0, "words": {}, "mode": "mirror"})
    return bucket


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", str(text or "").lower())).strip()


def _strip_quotes(text: str) -> str:
    return _clean(text).strip(" \"'.,!?").strip()


# ------------------------------------------------------------------ feelings

FEELING_WORDS: dict[str, tuple[str, ...]] = {
    "excited": (
        "so excited", "i'm excited", "im excited", "can't wait", "cant wait", "let's go", "lets go",
        "hyped", "pumped", "awesome news", "guess what", "it worked", "finally works", "i did it",
        "we did it", "nailed it",
    ),
    "happy": (
        "i'm happy", "im happy", "so happy", "feeling good", "feel good", "feeling great", "great day",
        "good day", "love it", "that's awesome", "thats awesome", "amazing", "so glad",
        "yay", "haha", "lol", "lmao", "that's funny", "thats funny",
    ),
    "thankful": ("thank you", "thanks", "appreciate it", "appreciate you", "you're the best", "youre the best"),
    "sad": (
        "i'm sad", "im sad", "feeling down", "feel down", "depressed", "lonely", "miss them", "miss her",
        "miss him", "bad day", "rough day", "terrible day", "heartbroken", "upset", "crying", "i lost",
    ),
    "stressed": (
        "stressed", "anxious", "worried", "nervous", "overwhelmed", "freaking out", "scared", "panic",
        "too much going on",
    ),
    "tired": ("tired", "exhausted", "sleepy", "worn out", "drained", "long day", "no sleep", "barely slept"),
    "frustrated": (
        "frustrated", "annoyed", "annoying", "ugh", "this sucks", "that sucks", "so dumb", "not working",
        "doesn't work", "doesnt work", "keeps breaking", "broken again", "hate this", "fed up", "come on",
        "why won't", "why wont", "for real", "seriously",
    ),
}

OPENERS: dict[str, tuple[str, ...]] = {
    "excited": ("Oh nice!", "Yes! That's awesome.", "Whoa, that's great!", "Let's go!"),
    "happy": ("Aw, I love that.", "That's great.", "Nice!", "Oh, that's good to hear."),
    "sad": ("Aw, I'm sorry.", "That sounds hard.", "I'm really sorry to hear that.", "Oh no, I'm sorry."),
    "stressed": ("Hey, take a breath.", "Okay, one thing at a time.", "That's a lot, I get it.", "It's okay, we'll sort it out."),
    "tired": ("Sounds like a long day.", "Aw, you must be worn out.", "You deserve a break."),
    "frustrated": ("Ugh, that's annoying.", "Yeah, that's frustrating.", "Okay, let's figure it out.", "I hear you."),
}

# Same voice, small changes. (rate, pitch, volume) for Edge.
PROSODY: dict[str, tuple[str, str, str]] = {
    "excited": ("+10%", "+12Hz", "+5%"),
    "happy": ("+5%", "+6Hz", "+0%"),
    "thankful": ("+3%", "+4Hz", "+0%"),
    "hopeful": ("+2%", "+4Hz", "+0%"),
    "calm": ("-3%", "-2Hz", "+0%"),
    "gentle": ("-8%", "-4Hz", "-8%"),
    "sad": ("-10%", "-6Hz", "-10%"),
    "gloomy": ("-10%", "-6Hz", "-10%"),
    "stressed": ("-6%", "-3Hz", "-5%"),
    "tired": ("-10%", "-5Hz", "-10%"),
    "frustrated": ("-4%", "-2Hz", "+0%"),
    "shy": ("-6%", "+2Hz", "-12%"),
    "sassy": ("+4%", "+4Hz", "+0%"),
    "mad": ("+2%", "-4Hz", "+5%"),
    "mean": ("+2%", "-4Hz", "+5%"),
}
# How Silva answers each of your feelings.
HER_FEELING = {
    "excited": "excited", "happy": "happy", "thankful": "happy", "sad": "gentle",
    "stressed": "gentle", "tired": "gentle", "frustrated": "calm",
}


def detect_feeling(text: str) -> str:
    said = " " + _norm(text) + " "
    if not said.strip():
        return ""
    best, best_hits = "", 0
    for feeling, cues in FEELING_WORDS.items():
        hits = sum(1 for cue in cues if f" {cue} " in said)
        if hits > best_hits:
            best, best_hits = feeling, hits
    if not best and str(text).count("!") >= 2:
        return "excited"
    return best


def _settings() -> dict:
    config = load_config()
    return {
        "tone": bool(config.get("voice_emotion_tone", True)),
        "openers": bool(config.get("voice_empathy_openers", True)),
        "mirror": bool(config.get("voice_mirror_style", True)),
    }


def _her_mood(user_id: str) -> str:
    try:
        from silva.conversation.thinking import current_emotion

        return current_emotion(user_id)
    except Exception:
        return "calm"


def voice_feeling(user_id: str) -> str:
    """The feeling her next line should carry."""
    found = _FEELING.get(_key(user_id))
    if found and time.time() - found[1] < FEELING_SECONDS:
        return HER_FEELING.get(found[0], found[0])
    return _her_mood(user_id)


def set_line_prosody(user_id: str) -> None:
    if not _settings()["tone"]:
        _LINE_PROSODY.update(rate="+0%", pitch="+0Hz", volume="+0%")
        return
    rate, pitch, volume = PROSODY.get(voice_feeling(user_id), ("+0%", "+0Hz", "+0%"))
    _LINE_PROSODY.update(rate=rate, pitch=pitch, volume=volume)


def current_prosody() -> dict[str, str]:
    """Read by the voice engine for the line it is about to say."""
    return dict(_LINE_PROSODY)


# ------------------------------------------------------------------ your style

AFFIRM = ("yeah", "yep", "yup", "sure", "yes")
OKAY = ("alright", "okay", "ok", "aight")
CONTRACTION_RE = re.compile(r"\b\w+'(?:m|re|s|ll|ve|d|t)\b|\b(?:im|dont|cant|wont|didnt|isnt|thats|whats|gonna|wanna)\b", re.I)


def observe_user_line(user_id: str, text: str) -> None:
    line = _clean(text)
    if not line:
        return
    key = _key(user_id)
    lines = _USER_LINES.setdefault(key, deque(maxlen=4))
    lines.append(line)
    with _LOCK:
        style = _user(user_id)["style"]
        style["lines"] = int(style.get("lines", 0)) + 1
        if CONTRACTION_RE.search(line):
            style["contractions"] = int(style.get("contractions", 0)) + 1
        words = style.setdefault("words", {})
        for word in re.findall(r"[a-z']+", line.lower()):
            if word in AFFIRM or word in OKAY:
                words[word] = int(words.get(word, 0)) + 1
        if style["lines"] % 10 == 0:
            _write()
    feeling = detect_feeling(line)
    if feeling:
        _FEELING[key] = (feeling, time.time(), True)


def _favorite(words: dict, options: tuple[str, ...]) -> str:
    counted = [(int(words.get(o, 0)), o) for o in options if int(words.get(o, 0)) >= 3]
    return max(counted)[1] if counted else ""


_CONTRACT = (
    (r"\bI am\b", "I'm"), (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"),
    (r"\bcannot\b", "can't"), (r"\bcan not\b", "can't"), (r"\bwill not\b", "won't"),
    (r"\bit is\b", "it's"), (r"\bthat is\b", "that's"), (r"\byou are\b", "you're"),
    (r"\bI will\b", "I'll"), (r"\bI have\b(?= (?:been|got|to|done|seen|never))", "I've"),
    (r"\bI would\b", "I'd"), (r"\blet us\b", "let's"), (r"\bthere is\b", "there's"),
    (r"\bwhat is\b", "what's"), (r"\bis not\b", "isn't"), (r"\bare not\b", "aren't"),
    (r"\bdid not\b", "didn't"), (r"\bwe are\b", "we're"), (r"\bthey are\b", "they're"),
)
_EXPAND = (
    (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"), (r"\bgotta\b", "have to"),
    (r"\bkinda\b", "kind of"), (r"\bsorta\b", "sort of"), (r"\byeah\b", "yes"), (r"\bnope\b", "no"),
    (r"\baight\b", "alright"), (r"\bya\b", "you"),
)


def _match_case(original: str, new: str) -> str:
    return new[:1].upper() + new[1:] if original[:1].isupper() else new


def _apply_style(text: str, user_id: str) -> str:
    style = _user(user_id)["style"]
    mode = str(style.get("mode") or "mirror")
    if mode == "proper":
        for pattern, plain in _EXPAND:
            text = re.sub(pattern, lambda m, p=plain: _match_case(m.group(0), p), text, flags=re.I)
        return text
    # People talk in contractions ("I'm", "don't"); full forms sound robotic out loud.
    if bool(load_config().get("voice_contractions", True)):
        for pattern, short in _CONTRACT:
            text = re.sub(pattern, lambda m, s=short: _match_case(m.group(0), s), text, flags=re.I)
    if mode == "mirror" and _settings()["mirror"]:
        words = style.get("words", {})
        yes_word = _favorite(words, AFFIRM)
        if yes_word and yes_word != "yes":
            text = re.sub(r"(?:^|(?<=[.!?] ))Yes\b", yes_word.capitalize(), text)
        ok_word = _favorite(words, OKAY)
        if ok_word in {"alright", "okay"}:
            other = "Okay" if ok_word == "alright" else "Alright"
            text = re.sub(rf"(?:^|(?<=[.!?] )){other}\b", ok_word.capitalize(), text)
    return text


# ------------------------------------------------------------------ wording she was taught


def _apply_rewrites(text: str, user_id: str) -> str:
    for rule in _user(user_id)["rewrites"]:
        old, new = str(rule.get("from") or ""), str(rule.get("to") or "")
        if not old:
            continue
        pattern = re.compile(r"(?<!\w)" + re.escape(old) + r"(?!\w)", re.I)
        text = pattern.sub(lambda m, n=new: _match_case(m.group(0), n), text)
    return re.sub(r"\s{2,}", " ", text).strip()


def apply_respellings(text: str, user_id: str = "") -> str:
    """Words you taught her to pronounce. Only changes what is spoken, not what is shown."""
    if not text:
        return text
    if not user_id:
        try:
            from silva.users.manager import get_active_user

            user_id = str(get_active_user().get("id") or "guest")
        except Exception:
            user_id = "guest"
    forms = _user(user_id)["pronounce"]
    for word, said in sorted(forms.items(), key=lambda item: len(item[0]), reverse=True):
        text = re.sub(r"(?<!\w)" + re.escape(word) + r"(?!\w)", said, text, flags=re.I)
    return text


def _empathy_opener(user_id: str, text: str) -> str:
    key = _key(user_id)
    found = _FEELING.get(key)
    if not found or not found[2] or time.time() - found[1] > FEELING_SECONDS:
        return ""
    _FEELING[key] = (found[0], found[1], False)
    if not _settings()["openers"]:
        return ""
    feeling = found[0]
    if time.time() - _OPENER_USED.get(f"{key}:{feeling}", 0.0) < OPENER_COOLDOWN:
        return ""
    lowered = text.lower()
    if lowered.startswith(("oh", "aw", "ugh", "yes", "nice", "sorry", "i'm sorry", "anytime", "of course", "hey")):
        return ""
    _OPENER_USED[f"{key}:{feeling}"] = time.time()
    options = OPENERS.get(feeling)
    return random.choice(options) if options else ""


_SKIP_NEXT = threading.local()
_CHAT_LINE = {"at": 0.0}


def mark_conversation_line() -> None:
    """Called right before a chat reply (not a command result) is spoken."""
    _CHAT_LINE["at"] = time.time()


def polish_spoken(text: str, user_id: str, *, conversation: bool = True) -> str:
    """Last step before Silva speaks: your taught wording, your style, a feeling-aware opener."""
    line = _clean(text)
    if not line:
        return text
    if getattr(_SKIP_NEXT, "on", False):
        _SKIP_NEXT.on = False  # her own "I'll say X instead of Y" must not be rewritten
        set_line_prosody(user_id)
        return line
    try:
        line = _apply_rewrites(line, user_id)
        line = _apply_style(line, user_id)
        try:  # her tone and your words (silva/conversation/speech_style.py)
            from silva.conversation import speech_style

            line = speech_style.apply(line, user_id)
        except Exception:
            pass
        chat = time.time() - _CHAT_LINE["at"] < 3.0
        _CHAT_LINE["at"] = 0.0
        try:
            from silva.conversation import fresh_talk

            fresh = fresh_talk.is_mine(text)
        except Exception:
            fresh = False
        if conversation and chat and not fresh:  # openers answer chat, never a command result (fresh lines have their own)
            opener = _empathy_opener(user_id, line)
            if opener and not line.lower().startswith(opener.lower()[:6]):
                line = f"{opener} {line}"
    except Exception:
        pass
    _SILVA_LAST[_key(user_id)] = line
    set_line_prosody(user_id)
    return line


def last_silva_line(user_id: str) -> str:
    return _SILVA_LAST.get(_key(user_id), "")


# ------------------------------------------------------------------ teaching by voice

_SAY = r"(?:say|said|answer(?:ed)?|reply|replied|respond(?:ed)?|go with|tell me)"
_SHOULD_RE = re.compile(
    rf"^(?:no[, ]+|nah[, ]+|okay[, ]+|ok[, ]+|well[, ]+|hey[, ]+)?(?:silva[, ]+)?(?:"
    rf"you (?:should|could|shoulda|coulda|could've|should've|need to|ought to) (?:have |of )?{_SAY}|"
    rf"next time(?: just)? {_SAY}|(?:just|try) (?:saying|say)|"
    rf"(?:a )?better (?:answer|reply|response|way to say (?:it|that)) (?:would be|is|was)|"
    rf"it(?:'s| is| would be| sounds) (?:better|nicer|more natural) (?:to say|if you said|if you say|to just say)|"
    rf"the (?:right|proper|correct|normal) way to say (?:it|that) is|"
    rf"say it like(?: this)?|say it this way|a person would (?:say|just say)|people (?:usually )?say|"
    rf"normal people say|you can just say|instead you (?:should|could) say"
    rf")[:,]?\s+(.{{2,200}})$",
    re.I,
)
_SWAP_RE = (
    re.compile(r"^(?:please )?(?:don'?t|do not|stop|quit|never) (?:say(?:ing)?|use|using) (.{1,80}?)[,;]? (?:just |instead )?(?:say|use) (.{1,120})$", re.I),
    re.compile(r"^instead of (?:saying |using )?(.{1,80}?)[,;]? (?:just )?(?:say|use) (.{1,120})$", re.I),
    re.compile(r"^(?:say|use) (.{1,120}?) instead of (?:saying |using )?(.{1,80})$", re.I),
    re.compile(r"^(?:say|use) (.{1,120}?)[,;]? not (.{1,80})$", re.I),
)
_SWAP_ORDER = (False, False, True, True)  # True: groups are (new, old)
_PRONOUNCE_RE = (
    re.compile(r"^(?:it'?s|its|that'?s|thats) (?:pronounced|said) (?:like )?(.{1,40})$", re.I),
    re.compile(r"^(?:you'?re|youre|you are) (?:saying|pronouncing) (.{1,30}?) wrong[,.]? (?:it'?s|its|say) (?:pronounced |said )?(?:like )?(.{1,40})$", re.I),
    re.compile(r"^(?:say|pronounce) (?:the word )?(.{1,30}?) (?:like|as) (.{1,40})$", re.I),
    re.compile(r"^(.{1,30}?) is pronounced (?:like )?(.{1,40})$", re.I),
)
_BAD_RE = re.compile(
    r"^(?:that|it|you) (?:sounded|sounds|sound|was|is) (?:so |really |kinda |kind of |a bit |a little )?"
    r"(?:weird|robotic|off|awkward|strange|unnatural|odd|stiff|fake|like a robot)\b|"
    r"^(?:that|it) (?:doesn'?t|does not|didn'?t) sound (?:right|natural|normal|human)\b|"
    r"^(?:nobody|no one|people don'?t) (?:talks?|says?|talk) like that\b|"
    r"^(?:say|word) (?:that|it) (?:better|more naturally|more normal|differently|like a person|like a human|like a normal person|like a real person)\b|"
    r"^(?:that'?s|thats|that is) not how you say (?:it|that)\b|"
    r"^(?:you sound|stop sounding) like a robot\b",
    re.I,
)
_GOOD_RE = re.compile(
    r"^(?:i like(?:d)? (?:how|the way) you said (?:that|it)|that was (?:perfect|good|great|nice|better)|"
    r"(?:say it|keep saying it|talk) like that|perfect(?: answer)?|good answer|great answer|"
    r"that sounded (?:good|great|natural|better|human|right))\b",
    re.I,
)
_MODE_RE = (
    (re.compile(r"\b(?:talk|speak|be)(?: a bit| a little)? (?:more )?(?:casual|relaxed|chill|laid back)\b|\btalk like me\b", re.I), "casual"),
    (re.compile(r"\b(?:talk|speak)(?: a bit| a little)? (?:more )?(?:proper|properly|formal|correctly|professional)\b|\bspeak proper english\b", re.I), "proper"),
    (re.compile(r"\b(?:talk|speak) (?:your )?normal(?:ly)? again\b|\bstop copying how i talk\b|\bdefault (?:talking|speaking) style\b", re.I), "mirror"),
)
_LIST_RE = re.compile(r"^(?:what (?:have|did) you learn(?:ed)?(?: from me| so far)?|what did i teach you|what have i taught you|show (?:me )?what you learned)[?.!]*$", re.I)
_FORGET_RE = re.compile(r"^(?:forget|unlearn|remove) (?:what i (?:taught|told) you about |the (?:word|wording|rule) )(.{1,80})$", re.I)


def _teach_reply(user_id: str, user_line: str, reply: str) -> tuple[bool, str]:
    from silva.conversation.learned_phrases import teach

    ok, _message = teach(user_line, reply, category="taught_naturally", user_id=user_id, actor_id=user_id)
    return ok, reply


def _is_command(text: str) -> bool:
    try:
        from silva.commands.intent import is_action_command

        return bool(is_action_command(text))
    except Exception:
        return False


_WAKE_PREFIX_RE = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|yo)\s+)?silva\b[\s,.!?]*", re.I)


def _previous_user_line(user_id: str) -> str:
    """The line you said before this one, without a leading "hey Silva"."""
    lines = _USER_LINES.get(_key(user_id)) or deque()
    previous = lines[-2] if len(lines) >= 2 else ""
    return _WAKE_PREFIX_RE.sub("", previous).strip() or previous


def _say(assistant, text: str) -> None:
    _SKIP_NEXT.on = True
    try:
        assistant.say(text, interruptible=False)
    except TypeError:
        assistant.say(text)


def parse_teaching(text: str) -> tuple[str, dict] | None:
    """What kind of teaching this line is, or None for a normal line."""
    line = _clean(text).rstrip(".!")
    if not line:
        return None
    for pattern, flip in zip(_SWAP_RE, _SWAP_ORDER):
        match = pattern.match(line)
        if match:
            first, second = _strip_quotes(match.group(1)), _strip_quotes(match.group(2))
            old, new = (second, first) if flip else (first, second)
            if old and new and old.lower() != new.lower():
                return ("swap", {"old": old, "new": new})
    for index, pattern in enumerate(_PRONOUNCE_RE):
        match = pattern.match(line)
        if match:
            if index > 0 and _strip_quotes(match.group(1)).lower() in {"it", "that", "this", "them", "everything"}:
                continue  # "say it like this: ..." is teaching a reply, not a word
            if index == 0:
                return ("pronounce", {"word": "", "said": _strip_quotes(match.group(1))})
            return ("pronounce", {"word": _strip_quotes(match.group(1)), "said": _strip_quotes(match.group(2))})
    match = _SHOULD_RE.match(line)
    if match:
        return ("reply", {"reply": _strip_quotes(match.group(1))})
    if _BAD_RE.search(line):
        return ("ask_how", {})
    if _GOOD_RE.search(line):
        return ("keep", {})
    for pattern, mode in _MODE_RE:
        if pattern.search(line):
            return ("mode", {"mode": mode})
    if _LIST_RE.search(line):
        return ("list", {})
    match = _FORGET_RE.match(line)
    if match:
        return ("forget", {"what": _strip_quotes(match.group(1))})
    return None


def _last_word_she_said(user_id: str, guess_from: str) -> str:
    """For "it's pronounced X": pick the word in her last line that sounds most like X."""
    from difflib import SequenceMatcher

    words = re.findall(r"[A-Za-z][A-Za-z'\-]{2,}", last_silva_line(user_id))
    if not words:
        return ""
    target = re.sub(r"[^a-z]", "", guess_from.lower())
    return max(words, key=lambda w: SequenceMatcher(None, w.lower(), target).ratio())


def handle_natural_learning_speech(assistant, text: str) -> bool:
    """Runs on every line you say. Learns your style; handles teaching lines."""
    getter = getattr(assistant, "_user_id", None)
    user_id = getter() if callable(getter) else "guest"
    observe_user_line(user_id, text)
    key = _key(user_id)
    try:  # her tone ("you sound like a robot", "talk more chill"), learning online (only if you allow it), your reactions
        from silva.conversation import speech_style

        speech_style.observe(user_id, text)
        if speech_style.handle(assistant, text, _say):
            return True
    except Exception:
        pass

    pending = _PENDING_TEACH.pop(key, None)
    parsed = parse_teaching(text)

    if pending and parsed is None:
        user_line, asked_at = pending
        said = _norm(text)
        if time.time() - asked_at <= PENDING_SECONDS and said not in {"never mind", "nevermind", "forget it", "cancel", "no"}:
            if not _is_command(text):
                _teach_reply(user_id, user_line, _strip_quotes(text))
                log_info(f"Natural voice: taught reply for '{user_line[:60]}'")
                _say(assistant, f"Got it. Next time you say that, I'll say: {_strip_quotes(text)}")
                return True
        if said in {"never mind", "nevermind", "forget it", "cancel"}:
            _say(assistant, "Okay, no problem.")
            return True
    if parsed is None:
        return False

    action, values = parsed
    data_user = _user(user_id)
    if action == "swap":
        rules = [r for r in data_user["rewrites"] if str(r.get("from", "")).lower() != values["old"].lower()]
        rules.append({"from": values["old"], "to": values["new"], "at": time.strftime("%Y-%m-%d %H:%M")})
        data_user["rewrites"] = rules[-200:]
        _write()
        log_info(f"Natural voice: wording '{values['old']}' -> '{values['new']}'")
        _say(assistant, f"Okay. From now on I'll say {values['new']} instead of {values['old']}.")
        return True
    if action == "pronounce":
        word = values["word"] or _last_word_she_said(user_id, values["said"])
        if not word:
            _say(assistant, "Which word should I say that way? Try: say the word, like, and how it sounds.")
            return True
        data_user["pronounce"][word.lower()] = values["said"]
        _write()
        _say(assistant, f"Thanks. I'll say {word} like {values['said']}.")
        return True
    if action in {"reply", "ask_how", "keep"}:
        previous = _previous_user_line(user_id)
        if not previous:
            _say(assistant, "Say the line first, then tell me how I should answer it.")
            return True
        if _is_command(previous):
            _say(
                assistant,
                "That was a command, so I keep its facts the same. To change my words, say: "
                "don't say this, say that.",
            )
            return True
        if action == "reply":
            _teach_reply(user_id, previous, values["reply"])
            log_info(f"Natural voice: taught reply for '{previous[:60]}'")
            _say(assistant, f"Got it. Next time, I'll say: {values['reply']}")
            return True
        if action == "keep":
            mine = last_silva_line(user_id)
            if mine:
                _teach_reply(user_id, previous, mine)
            _say(assistant, "Thanks! I'll keep saying it that way.")
            return True
        _PENDING_TEACH[key] = (previous, time.time())
        _say(assistant, random.choice(("Sorry about that. How would you say it?", "Fair. How should I have said it?", "Okay, how would you say it?")))
        return True
    if action == "mode":
        data_user["style"]["mode"] = values["mode"]
        _write()
        replies = {
            "casual": "Okay, I'll keep it more relaxed.",
            "proper": "Alright. I'll speak more properly.",
            "mirror": "Okay, back to my normal way of talking.",
        }
        _say(assistant, replies[values["mode"]])
        return True
    if action == "list":
        rewrites = data_user["rewrites"]
        sounds = data_user["pronounce"]
        try:
            from silva.conversation.learned_phrases import list_learned

            replies = len(list_learned(user_id=user_id, limit=500))
        except Exception:
            replies = 0
        parts = [f"{replies} answers you taught me", f"{len(rewrites)} word swaps", f"{len(sounds)} pronunciations"]
        examples = "; ".join(f"{r['to']} instead of {r['from']}" for r in rewrites[-3:])
        _say(assistant, "So far I've learned " + ", ".join(parts) + "." + (f" Like: {examples}." if examples else ""))
        return True
    if action == "forget":
        what = values["what"].lower()
        before = len(data_user["rewrites"]) + len(data_user["pronounce"])
        data_user["rewrites"] = [
            r for r in data_user["rewrites"] if what not in str(r.get("from", "")).lower() and what not in str(r.get("to", "")).lower()
        ]
        data_user["pronounce"] = {w: s for w, s in data_user["pronounce"].items() if what not in w}
        removed = before - len(data_user["rewrites"]) - len(data_user["pronounce"])
        try:
            from silva.conversation.learned_phrases import forget

            ok, _m = forget(values["what"], user_id=user_id, actor_id=user_id)
            removed += 1 if ok else 0
        except Exception:
            pass
        _write()
        _say(assistant, "Done, I forgot that." if removed else "I didn't have anything saved about that.")
        return True
    return False
