"""Hearing coach: Silva learns how YOU talk from normal conversation, and only keeps what you confirm.

How it works
  1. You correct her while you talk, any way you like:
       "no, I said sleep mode"   "that's not what I said"   "I meant open the hologram"
       "what I said was update"  "it's Mike, not Mic"       "you misheard me"
     She does what you actually said right away, then asks:
       'Should I remember that when I hear "sweet mode" you mean "sleep mode"? Yes or no.'
     Nothing is saved until you say yes (it also waits on her Learning page).
     If you only say "that's not what I said", she asks "What did you say?" and listens for it.
  2. When she isn't sure of a short line that sounds almost like one of her commands, she asks
     "Did you mean sleep mode?" instead of guessing. Yes does it (and that yes saves it); no asks what you said.
  3. What you confirmed is used every time after that, for that person only:
       - the exact line ("sweet mode" -> "sleep mode"), and the swapped words inside longer lines,
       - and the right words are given to Whisper as words to expect, so it hears them right
         in the first place (it decodes with your words in mind, not just fixing afterwards).
  Each fix counts how often it helped, so you can see what she learned about your voice.

Stored per person in ~/.silva/hearing/learned.json. Nothing goes online, no new models.
"""

from __future__ import annotations

import json
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

from silva.config import CONFIG_DIR

STORE = CONFIG_DIR / "hearing" / "learned.json"
_LOCK = threading.Lock()
_RECENT: dict[str, dict] = {}   # user -> {"heard", "t"}: the last thing she heard you say
_WAIT: dict[str, dict] = {}     # user -> {"heard", "t"}: she asked "what did you say?"
_DIDYOU: dict[str, dict] = {}   # user -> {"heard", "meant", "t"}: she asked "did you mean ...?"

_YES = re.compile(r"(?:yes|yeah|yep|yup|correct|right|exactly|that'?s right|that'?s it|i did|uh huh|sure)(?: silva)?")
_NO = re.compile(r"(?:no|nope|nah|wrong|not quite|that'?s not it|i didn'?t)(?: silva)?")

_NOT_WHAT = re.compile(
    r"^(?:no|nope|nah|wrong|uh no)?[\s,]*(?:"
    r"(?:that'?s|thats|that is|that was) not what i (?:said|meant|asked(?: for)?|say|was saying)"
    r"|you (?:misheard|mis heard|heard (?:me|that|it) wrong|got (?:me|that|it) wrong|didn'?t hear (?:me|that) (?:right|correctly))(?: me)?"
    r"|(?:that'?s|thats) not what i (?:wanted|want)"
    r"|i didn'?t say that"
    r")(?:[\s,.]+(?:i (?:said|meant|was saying|asked(?: for| you to)?)|it was|what i said was)[\s,:]+(?P<m>.+))?$")
_SAID = re.compile(
    r"^(?P<no>(?:no|nope|nah|wrong|actually)[\s,]+)?(?:i (?:actually |really |just )?(?:said|meant|was saying|asked for|asked you to|told you to)"
    r"|what i (?:said|meant) (?:was|is))[\s,:]+(?P<m>.+)$")
_SAID_NOT = re.compile(r"^(?:no[\s,]+)?(?:i said|i meant|it'?s|its|it was|it is)\s+(?P<m>.+?),?\s+not\s+(?P<w>.+)$")

# short commands she asks "did you mean ...?" about when she's unsure (plus everything you've confirmed)
COMMON = (
    "sleep mode", "go to sleep", "wake up", "update", "stop", "never mind", "help", "approve all", "approve the next one",
    "reject the next one", "what's waiting", "start learning", "stop learning", "turn on your eyes", "turn off your eyes",
    "show me what you see", "open the hologram", "close the hologram", "take it apart", "put it back together",
    "open it up", "what time is it", "what's the weather", "check yourself", "undo the last fix", "show your screen",
    "what am i holding", "who is here", "next model", "show the schematic", "make it bigger", "make it smaller",
)


# ------------------------------------------------------------------ store
def _norm(text: str) -> str:
    t = str(text or "").lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return " ".join(t.split()).strip(" '")


def _load() -> dict:
    try:
        data = json.loads(Path(STORE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"users": {}}
    except Exception:
        return {"users": {}}


def _save(data: dict) -> None:
    path = Path(STORE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def _user(user: str) -> str:
    return _norm(user) or "guest"


def learned(user: str) -> list[dict]:
    return list((_load().get("users", {}).get(_user(user)) or {}).get("pairs") or [])


def word_pairs(heard: str, meant: str) -> list[list[str]]:
    """The words that changed: "sweet mode" / "sleep mode" -> [["sweet", "sleep"]]."""
    a, b = _norm(heard).split(), _norm(meant).split()
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, b).get_opcodes():
        if op == "replace" and i2 - i1 <= 3 and j2 - j1 <= 3:
            out.append([" ".join(a[i1:i2]), " ".join(b[j1:j2])])
    return out


def save(data: dict) -> None:
    """A confirmed fix (from your yes, or approving it on the Learning page)."""
    user, heard, meant = _user(data.get("user", "")), _norm(data.get("heard", "")), _norm(data.get("meant", ""))
    if not heard or not meant or heard == meant:
        return
    with _LOCK:
        store = _load()
        bucket = store.setdefault("users", {}).setdefault(user, {"pairs": []})
        pairs = [p for p in bucket["pairs"] if p.get("heard") != heard]
        pairs.append({"heard": heard, "meant": meant, "words": data.get("words") or word_pairs(heard, meant),
                      "t": time.time(), "uses": 0})
        bucket["pairs"] = pairs[-500:]
        _save(store)
    try:
        from silva.logger import log_info

        log_info(f'Hearing coach: learned "{heard}" means "{meant}" for {user}.')
    except Exception:
        pass


def forget(user: str, heard: str = "") -> int:
    with _LOCK:
        store = _load()
        bucket = store.get("users", {}).get(_user(user)) or {"pairs": []}
        before = len(bucket["pairs"])
        bucket["pairs"] = [p for p in bucket["pairs"] if heard and p.get("heard") != _norm(heard)] if heard else []
        store.setdefault("users", {})[_user(user)] = bucket
        _save(store)
        return before - len(bucket["pairs"])


# ------------------------------------------------------------------ using what was learned
def repair(text: str, user: str) -> str:
    """Apply your confirmed fixes to what she just heard. Returns the line to use."""
    pairs = learned(user)
    if not pairs or not text:
        return text
    said = _norm(text)
    for p in pairs:
        if said == p["heard"]:
            _count(user, p["heard"])
            return p["meant"]
    fixed, used = f" {said} ", []
    for p in pairs:
        for wrong, right in p.get("words") or []:
            if wrong and f" {wrong} " in fixed:
                fixed = fixed.replace(f" {wrong} ", f" {right} ")
                used.append(p["heard"])
    if not used:
        return text
    for heard in used:
        _count(user, heard)
    return fixed.strip()


def _count(user: str, heard: str) -> None:
    try:
        with _LOCK:
            store = _load()
            for p in (store.get("users", {}).get(_user(user)) or {}).get("pairs") or []:
                if p.get("heard") == heard:
                    p["uses"] = int(p.get("uses", 0)) + 1
            _save(store)
    except Exception:
        pass


_STOPWORDS = {"the", "a", "an", "to", "my", "me", "it", "i", "you", "and", "of", "on", "in", "for", "is", "be", "that", "this",
              "what", "with", "your", "do", "now", "please", "can", "so", "up", "go"}


def hint_words(user: str, limit: int = 40) -> list[str]:
    """Words Whisper should expect from this person: the right side of every fix you confirmed."""
    words: list[str] = []
    for p in sorted(learned(user), key=lambda p: -int(p.get("uses", 0))):
        for w in p["meant"].split():
            if w not in _STOPWORDS and w not in words and len(w) > 2:
                words.append(w)
    return words[:limit]


def context_words(limit: int = 12) -> list[str]:
    """Words from what Silva just asked (an answer usually uses them): "yes or no", a skill's name..."""
    try:
        from silva.memory import learning

        spoke = learning._SPOKE
        if not spoke.get("text") or time.time() - float(spoke.get("t", 0)) > 30:
            return []
        words = [w for w in _norm(spoke["text"]).split() if w not in _STOPWORDS and len(w) > 2]
        out = ["yes", "no"] if "yes or no" in _norm(spoke["text"]) else []
        for w in words:
            if w not in out:
                out.append(w)
        return out[:limit]
    except Exception:
        return []


# ------------------------------------------------------------------ talking
_TYPED = {"t": 0.0}


def note_typed() -> None:
    """A typed line is coming: it can correct what she heard, but it was never misheard itself."""
    _TYPED["t"] = time.time()


def just_typed() -> bool:
    return time.time() - _TYPED["t"] < 3.0


def _id(assistant) -> str:
    getter = getattr(assistant, "_user_id", None)
    try:
        return _user(getter() if callable(getter) else "guest")
    except Exception:
        return "guest"


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=True)
    except TypeError:
        assistant.say(line)


def _close(a: str, b: str) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def parse(text: str, heard: str) -> tuple[bool, str]:
    """Is this line correcting what she heard? -> (is_correction, what you meant or "")."""
    t = _norm(text)
    m = _NOT_WHAT.match(t)
    if m:
        return True, (m.group("m") or "").strip()
    m = _SAID_NOT.match(t)
    if m and heard and (_close(m.group("w"), heard) > 0.5 or m.group("w") in _norm(heard)):
        return True, m.group("m").strip()
    m = _SAID.match(t)
    if m and heard:
        meant = m.group("m").strip()
        if _norm(meant) == _norm(heard):
            return False, ""  # she heard it right: you're just repeating it
        if m.group("no") or _close(meant, heard) >= 0.45:
            return True, meant
    return False, ""


def note_heard(assistant, text: str) -> None:
    user = _id(assistant)
    old = _RECENT.get(user) or {}
    line = str(text or "").strip()
    if old.get("heard") == line and time.time() - float(old.get("t", 0)) < 3:
        return  # the same turn seen twice
    _RECENT[user] = {"heard": line, "t": time.time(), "prev": old.get("heard", ""), "prev_t": float(old.get("t", 0))}


def _propose(user: str, heard: str, meant: str) -> dict | None:
    from silva.memory import learning

    heard, meant = _norm(heard), _norm(meant)
    if not heard or not meant or heard == meant or len(heard.split()) > 14 or len(meant.split()) > 14:
        return None
    words = word_pairs(heard, meant)
    return learning._propose(
        "hearing", "hearing", f'Hear "{heard}" as "{meant}"',
        f'You told me I misheard you: I heard "{heard}" but you said "{meant}". Next time I\'ll hear it right.',
        "When I hear these words from you, I use what you really said, and I tell my speech recognizer to expect "
        + (", ".join(f'"{r}"' for _w, r in words) or f'"{meant}"') + " from you. Only for you. Makes me better? Yes: fewer "
        "times you have to repeat yourself.",
        f"HEARING.setdefault({user!r}, {{}})[{heard!r}] = {meant!r}", {"user": user, "heard": heard, "meant": meant, "words": words})


def _do(assistant, line: str) -> None:
    """Run what you actually said, as if she'd heard it right."""
    note_heard(assistant, line)
    if getattr(assistant, "_hearing_coach_active", False):
        return
    assistant._hearing_coach_active = True
    try:
        try:
            assistant._handle_input(line, _phrase_retry=True)
        except TypeError:
            assistant._handle_input(line)
    finally:
        assistant._hearing_coach_active = False


def _fix(assistant, user: str, heard: str, meant: str) -> None:
    from silva.memory import learning

    item = _propose(user, heard, meant)
    _say(assistant, f'Sorry, I heard "{heard}".')
    _do(assistant, meant)
    if item is None or getattr(assistant, "_asleep", False):
        return  # asleep (or already known): it waits on the Learning page
    learning._ask(item)
    _say(assistant, f'Should I remember that when I hear "{item["data"]["heard"]}" you mean "{item["data"]["meant"]}"? Yes or no.')


_OPPOSITE = {"on": "off", "off": "on", "open": "close", "close": "open", "start": "stop", "stop": "start", "show": "hide",
             "hide": "show", "up": "down", "down": "up", "in": "out", "out": "in", "wake": "sleep", "sleep": "wake",
             "enable": "disable", "disable": "enable", "louder": "quieter", "quieter": "louder", "unmute": "mute", "mute": "unmute"}


def _flips_meaning(said: str, option: str) -> bool:
    """"turn your eyes off" must never become "turn on your eyes": a word swapped for its opposite."""
    a, b = set(said.split()), set(option.split())
    return any(w in a and _OPPOSITE[w] in b and _OPPOSITE[w] not in a for w in _OPPOSITE)


def _same_words(a: str, b: str) -> bool:
    """"turn your eyes off" and "turn off your eyes": the same words in another order."""
    return sorted(a.split()) == sorted(b.split())


_NO_BUT = re.compile(r"^(?:no|nope|nah|wrong)[,.!]?\s+(?:(?:i|i'?ve) (?:said|told you|meant|asked you|was saying|wanted you)"
                     r"(?: to)?\s+)?(?P<rest>.+)$")


def handle(assistant, text: str, confidence: float | None = None) -> bool:
    """Call with each line before anything else. True when the coach handled it."""
    user = _id(assistant)
    now = time.time()
    said = _norm(text)
    # 1) she asked "did you mean X?"
    ask = _DIDYOU.get(user)
    if ask and now - ask["t"] < 45:
        if _YES.fullmatch(said):
            _DIDYOU.pop(user, None)
            save({"user": user, "heard": ask["heard"], "meant": ask["meant"]})  # your yes is the confirmation
            _do(assistant, ask["meant"])
            return True
        if _NO.fullmatch(said):
            _DIDYOU.pop(user, None)
            _WAIT[user] = {"heard": ask["heard"], "t": now}
            _say(assistant, "Okay. What did you say?")
            return True
        _DIDYOU.pop(user, None)
        m = _NO_BUT.match(said)
        if m:  # "no, I told you to turn it off": what she first heard was right (or here's what you meant)
            rest = m.group("rest").strip()
            heard_words = set(ask["heard"].split())
            if any(w in heard_words for w in rest.split() if w in _OPPOSITE) or _close(rest, ask["heard"]) >= 0.6:
                _say(assistant, "Sorry, got it.")
                _do(assistant, ask["heard"])
            else:
                _do(assistant, rest)
            return True
    # 2) she asked "what did you say?": this line is the answer
    wait = _WAIT.pop(user, None)
    if wait and now - wait["t"] < 60 and said and not _NO.fullmatch(said):
        _fix(assistant, user, wait["heard"], text)
        return True
    # 3) you're correcting what she heard
    last = dict(_RECENT.get(user) or {})
    if _norm(last.get("heard", "")) == said and now - float(last.get("t", 0)) < 3:  # this very line: look one further back
        last = {"heard": last.get("prev", ""), "t": last.get("prev_t", 0)}
    heard = last.get("heard", "") if now - float(last.get("t", 0)) < 90 else ""
    both = _SAID_NOT.match(said)
    if both and not heard and len(both.group("w").split()) <= 6 and _close(both.group("m"), both.group("w")) >= 0.4:
        heard = both.group("w").strip()  # "I said wake up, not break up": you told her both halves
    is_fix, meant = parse(text, heard)
    if is_fix and heard:
        if meant:
            _fix(assistant, user, heard, meant)
        else:
            _WAIT[user] = {"heard": heard, "t": now}
            _say(assistant, f'Sorry, I heard "{heard}". What did you say?')
        return True
    # 4) unsure of a short line that sounds almost like a command: ask instead of guessing
    if confidence is not None and confidence < 0.7 and 1 <= len(said.split()) <= 4:
        options = [o for o in list(COMMON) + [p["meant"] for p in learned(user)] if not _flips_meaning(said, o)]
        same = next((o for o in options if _same_words(said, o)), None)
        if same:  # the same words in another order: that's what you said, just do it
            _do(assistant, same)
            return True
        if options and said not in options:
            best = max(options, key=lambda o: _close(said, o))
            if _close(said, best) >= 0.75:
                _DIDYOU[user] = {"heard": said, "meant": best, "t": now}
                note_heard(assistant, text)  # so a correction after this refers to this line, not an older one
                _say(assistant, f"Did you mean {best}?")
                return True
    return False


def gate(assistant, text: str, phrase_retry: bool = False) -> tuple[bool, str]:
    """The one call both input paths make. -> (handled, line to use). Safe to call twice for one line."""
    if phrase_retry or not text:
        return False, text
    seen = getattr(assistant, "_hearing_gate_seen", None)
    if seen and seen[0] == text and time.time() - seen[1] < 2.0:
        return False, seen[2]  # the other input path already looked at this line
    typed = just_typed()
    line = text
    if not typed:
        fixed = repair(text, _id(assistant))
        if fixed != text:
            try:
                from silva.logger import log_info

                log_info(f"Hearing coach: {text[:100]} -> {fixed[:100]} (you confirmed this one)")
            except Exception:
                pass
            line = fixed
    confidence = None
    if not typed:
        try:
            from silva.stt import last_listen_confidence

            confidence = last_listen_confidence()
        except Exception:
            confidence = None
    if handle(assistant, line, confidence):
        assistant._hearing_gate_seen = (text, time.time(), line)
        return True, line
    if not typed:
        note_heard(assistant, line)
    assistant._hearing_gate_seen = (text, time.time(), line)
    try:  # "do this and then this": several commands in one line, done in order (silva/conversation/multi_task.py)
        from silva.conversation import multi_task

        if multi_task.run(assistant, line):
            return True, line
    except Exception:
        pass
    return False, line
