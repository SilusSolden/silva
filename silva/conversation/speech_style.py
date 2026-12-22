"""How Silva talks: her tone, the way YOU talk (learned from normal conversation), and better wording
she finds online when you allow it.

Tone (her old robotic way is just one of them now; the new default is casual):
  casual (default) - relaxed, contractions, "got it" instead of "understood", no "I understand." on every line
  friendly         - casual plus warm
  chill            - casual, short, laid back
  playful          - casual with some fun
  hype             - excited, upbeat
  calm             - gentle and soft
  professional     - polished, no slang
  sassy            - attitude, teasing, a little snarky
  robotic          - the old way, exactly as written (only if you clearly ask: "robot mode", "talk like you used to")
You switch it the way you'd tell a person: "talk more chill", "you sound like a robot", "be more professional",
"calm down a bit", "get hyped", "talk like you used to". She also leans toward how you talk on her own.

Learning how you talk (nothing to set up, she just listens while you two talk):
  - the words you use for the same thing ("bet" / "sounds good" / "got it", "no worries" / "you're welcome") - after
    you've used one a few times, she uses your word,
  - when you react badly right after she says something ("that sounded weird", "you sound like a robot", "too much",
    "don't talk like that"), she stops using the wording she just used and softens her tone.
  Kept per person, in ~/.silva/speech_style.json.

Learning from the internet (only if you say so, e.g. "you can look things up online to learn how to talk"):
  a quick DuckDuckGo skim for more natural ways to say the stiff lines she uses most, at most 6 an hour (you can
  allow more), never while a game is in front, also while she sleeps. What she finds is NOT used until you say yes:
  each one waits on her Learning page ("Say 'gotcha' instead of 'I understand'?").
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from collections import Counter
from pathlib import Path

from silva.config import CONFIG_DIR, load_config, save_config

STORE = CONFIG_DIR / "speech_style.json"
_LOCK = threading.RLock()
TONES = ("casual", "friendly", "chill", "playful", "hype", "calm", "professional", "sassy", "robotic")
DEFAULT_TONE = "casual"

# the same meaning, different words: once you use one a few times, she uses yours
GROUPS = (
    ("got it", "sounds good", "bet", "alright", "okay", "cool", "gotcha", "copy that", "for sure"),
    ("no worries", "no problem", "you're welcome", "anytime", "all good", "you got it"),
    ("my bad", "sorry", "oops"),
    ("hey", "hi", "hello", "yo", "what's up"),
    ("awesome", "nice", "great", "sweet", "perfect", "dope", "sick"),
    ("for real", "seriously", "really", "honestly"),
    ("see you", "later", "bye", "catch you later", "peace", "see ya"),
)
# stiff words -> plain ones (casual tones only)
_CASUAL = (
    (r"^I understand\.\s*", ""), (r"^Understood\.", "Got it."), (r"^Certainly[.!,]?", "Sure."), (r"^Affirmative[.!,]?", "Yep."),
    (r"^Absolutely[.!,]", "For sure."), (r"\bI apologi[sz]e\b", "Sorry"), (r"\bI am sorry\b", "Sorry"),
    (r"\bWould you like (?:me )?to\b", "Want me to"), (r"\bWould you like\b", "Want"), (r"\bDo you wish to\b", "Want to"),
    (r"\bAdditionally,\s*", "Also, "), (r"\bHowever,\s*", "But "), (r"\bTherefore,\s*", "So "), (r"\bapproximately\b", "about"),
    (r"\butili[sz]e\b", "use"), (r"\bcommence\b", "start"), (r"\bpurchase\b", "buy"), (r"\bassist you\b", "help you"),
    (r"\bassist\b", "help"), (r"\brequire\b", "need"), (r"\binquire\b", "ask"), (r"\bregarding\b", "about"),
    (r"\bHello there\b", "Hey"), (r"^Hello\b", "Hey"), (r"\bIs there anything else I can help you with\?", "Anything else?"),
    (r"\bHow can I help you today\?", "What's up?"), (r"\bWhat would you like to do next\?", "What's next?"),
    (r"\bPlease let me know if\b", "Tell me if"), (r"\bI will\b", "I'll"), (r"\bI am\b", "I'm"), (r"\bdo not\b", "don't"),
    (r"\bcannot\b", "can't"), (r"\bit is\b", "it's"), (r"\bthat is\b", "that's"), (r"\bYou are\b", "You're"),
)
_STIFF = ("i understand", "understood", "certainly", "affirmative", "i apologize", "how can i help you today",
          "is there anything else i can help you with", "what would you like to do next", "tell me more about your day",
          "i'm here to help", "please let me know", "that is correct", "no problem at all", "i see", "interesting")
_OPENERS = {
    "friendly": ("Aw, ", "Oh nice, ", ""), "playful": ("Ooh, ", "Ha, ", "Okay okay, ", ""),
    "hype": ("Let's go! ", "Oh heck yes, ", "Yes! ", ""), "calm": ("", "Mm, ", "Alright, "), "chill": ("", "Yeah, ", "Cool, "),
}
_EXCLAIM_TONES = {"hype", "playful"}

# switching tone, the way you'd say it to a person
_TONE_SWITCH = tuple(  # "go to sassy mode", "start talking casual", "switch to professional mode", "chill mode"
    (rf"^(?:(?:ok|okay|silva|now)[, ]+)*(?:(?:start|begin) (?:talking|speaking)(?: in)? |(?:go|switch|change|get) (?:to|into|back to) |"
     rf"(?:use|turn on|put on|be in) |(?:talk|speak)(?: in)? )?(?:a |the |your )?{tone}(?: mode| tone| voice| style| talk)?(?: please| now)?$", tone)
    for tone in ("casual", "friendly", "chill", "playful", "hype", "calm", "professional", "sassy")
) + (
    (r"\b(?:you sound(?:ed)? (?:like a|so) (?:robot|machine|computer)|(?:too|so|very) robotic|stop (?:sounding|talking) like a (?:robot|machine)|"
     r"(?:talk|sound|speak) (?:more )?(?:human|natural|normal|like a (?:person|human|normal person|friend))|less robotic|"
     r"(?:talk|speak|be) (?:more )?(?:casual|relaxed|laid back)|talk to me like a friend|loosen up|"
     r"(?:don'?t|do not|not|stop|quit|instead of|without|never|so you don'?t)\b.{0,40}\b(?:sound|speak|talk|be|act)\w* (?:so |like a |all )?"
     r"robot(?:ic|ically)?|(?:instead of|not|stop) (?:just )?(?:speaking|talking|sounding) (?:like a )?robot(?:ic|ically)?)\b", "casual"),
    (r"\b(?:be|get|talk|sound|act) (?:more |a (?:bit|little) )?(?:sassy|sassier|snarky|cheeky)\b|\bsass mode\b|\bgive me (?:some )?(?:sass|attitude)\b",
     "sassy"),
    (r"\b(?:be|sound|talk) (?:more )?(?:friendly|warm|sweet|kind|nice)(?:er)?\b|\bfriendlier\b|\bwarmer\b", "friendly"),
    (r"\b(?:be|talk|sound) (?:more )?(?:chill|chiller|laid ?back)\b|\bchill out\b|\btalk (?:short|shorter)\b", "chill"),
    (r"\b(?:be|talk|sound) (?:more )?(?:playful|funny|fun|silly|goofy)\b|\bhave (?:some|more) fun\b|\bjoke around\b", "playful"),
    (r"\b(?:get|be|sound|talk) (?:more )?(?:hyped|hype|excited|energetic|pumped|upbeat|enthusiastic)\b|\bmore energy\b", "hype"),
    (r"\b(?:calm down|be (?:more )?calm|talk (?:softer|calmer|more gently|quieter)|be (?:gentle|gentler|softer)|tone it down|too much energy|"
     r"too loud|chill with the energy)\b", "calm"),
    (r"\b(?:be|talk|sound|speak) (?:more )?(?:professional|formal|proper|serious|polite)\b|\bno slang\b|\bclean it up\b", "professional"),
    (r"^(?:(?:please|silva|okay|ok)[, ]+)?(?:(?:talk|speak) (?:like you used to|the old way|robotic(?:ally)?|like a robot)(?: again)?|"
     r"go back to (?:your )?(?:old|robot|robotic) (?:voice|way|style|self)|(?:turn on |switch to |use )?robot mode(?: on)?|be robotic(?: again)?)"
     r"(?: please)?$", "robotic"),
)
_BAD_REACTION = re.compile(r"\b(?:that sounded (?:weird|wrong|off|robotic|strange|fake|cringe)|that'?s cringe|cringe|too much|"
                           r"don'?t (?:talk|say it) like that|why (?:did|would) you say (?:it|that) like that|you sound weird|"
                           r"stop saying that|ugh|that was (?:awkward|weird))\b")
_GOOD_REACTION = re.compile(r"\b(?:i like (?:how|the way) you (?:said|talk|say)|love (?:that|how you said that)|that sounded (?:good|great|nice|natural)|"
                            r"perfect|nailed it|nice one)\b")
_WEB_OK = re.compile(r"\b(?:you can|you'?re allowed to|you are allowed to|go ahead and|feel free to|it'?s ok(?:ay)? (?:for you )?to|i want you to)\s+"
                     r"(?:look (?:things |stuff )?up|search|skim|use (?:the internet|google|duck ?duck ?go|the web)|go online|learn from the internet)"
                     r"(?:.{0,60}\b(?:talk|speak|say|words|speech|sound|conversation|wording)\w*)?")
_WEB_STOP = re.compile(r"\b(?:stop|don'?t|do not|quit|no more) (?:searching|looking (?:things |stuff )?up|going online|using the internet|skimming)"
                       r"(?: online| the internet| to learn how to talk)?\b")
_WEB_MORE = re.compile(r"\byou can (?:search|look (?:things )?up|learn) (?:more|as much as you (?:want|need)|more often)\b")


# ------------------------------------------------------------------ store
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


def _key(user: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "", str(user or "guest").lower()) or "guest"


def _user(data: dict, user: str) -> dict:
    u = data.setdefault("users", {}).setdefault(_key(user), {})
    u.setdefault("tone", DEFAULT_TONE)
    u.setdefault("words", {})
    u.setdefault("avoid", [])
    u.setdefault("liked", [])
    return u


def tone(user: str) -> str:
    return str(_user(_load(), user).get("tone") or DEFAULT_TONE)


def set_tone(user: str, value: str) -> None:
    with _LOCK:
        data = _load()
        _user(data, user)["tone"] = value if value in TONES else DEFAULT_TONE
        _save(data)


# ------------------------------------------------------------------ learning from you
_LAST_SPOKEN: dict[str, tuple[str, list[str], float]] = {}  # user -> (her line, wording she chose, when)
_HER_LINES: Counter = Counter()


def observe(user: str, line: str) -> None:
    """Every line you say: count your words for things (so she can use yours)."""
    t = " " + re.sub(r"[^a-z' ]+", " ", str(line or "").lower()) + " "
    hits = [w for group in GROUPS for w in group if f" {w} " in t]
    if not hits:
        return
    with _LOCK:
        data = _load()
        words = _user(data, user)["words"]
        for w in hits:
            words[w] = int(words.get(w, 0)) + 1
        _save(data)


def _your_word(u: dict, group: tuple) -> str:
    counted = [(int(u["words"].get(w, 0)), w) for w in group if w not in u["avoid"]]
    counted = [c for c in counted if c[0] >= 3]
    return max(counted)[1] if counted else ""


def apply(text: str, user: str) -> str:
    """Her line in her current tone, with your words, minus wording you reacted badly to."""
    line = str(text or "")
    data = _load()
    u = _user(data, user)
    mode = u["tone"]
    used: list[str] = []
    if mode == "robotic" or not line.strip():
        return line
    if mode != "professional":
        for pattern, plain in _CASUAL:
            new = re.sub(pattern, plain, line)
            if new != line:
                used.append(plain.strip(" .,").lower())
                line = new
        # your words for the same thing
        for group in GROUPS:
            yours = _your_word(u, group)
            if not yours:
                continue
            for w in group:
                if w != yours and re.search(rf"(?i)(?:^|(?<=[.!?] )){re.escape(w)}\b", line):
                    line = re.sub(rf"(?i)(?:^|(?<=[.!?] )){re.escape(w)}\b", yours.capitalize(), line, count=1)
                    used.append(yours)
                    break
    else:
        for pattern, plain in (("\\bgonna\\b", "going to"), ("\\bwanna\\b", "want to"), ("\\byeah\\b", "yes"), ("\\bnope\\b", "no")):
            line = re.sub(pattern, plain, line, flags=re.I)
    for bad in u["avoid"]:
        line = re.sub(rf"(?i)(?<![\w']){re.escape(bad)}(?![\w'])[,.!]?\s*", "", line)
    try:
        from silva.conversation import fresh_talk

        already = fresh_talk.is_mine(str(text or ""))  # written in her voice already: no extra "Oh nice, "
    except Exception:
        already = False
    opener = "" if already else random.choice(_OPENERS.get(mode, ("",)))
    if opener and len(line) < 220 and not line.lower().startswith(opener.lower().strip(", !")):
        line = opener + line[:1].lower() + line[1:] if line[:2] != "I " else opener + line
        used.append(opener.strip(" ,!").lower())
    if mode in _EXCLAIM_TONES and not already:
        line = re.sub(r"\.(\s|$)", r"!\1", line, count=1)
    line = re.sub(r"\s{2,}", " ", line).strip()
    if line:
        line = line[:1].upper() + line[1:]
    _LAST_SPOKEN[_key(user)] = (str(text or ""), [w for w in used if w], time.time())
    low = str(text or "").lower()
    for stiff in _STIFF:
        if stiff in low:
            _HER_LINES[stiff] += 1
    return line or str(text or "")


def _react(user: str, good: bool) -> bool:
    last = _LAST_SPOKEN.get(_key(user))
    if not last or time.time() - last[2] > 25:
        return False
    with _LOCK:
        data = _load()
        u = _user(data, user)
        if good:
            u["liked"] = list(dict.fromkeys(u["liked"] + last[1]))[-50:]
        else:
            for w in last[1]:
                if w and w not in u["avoid"] and w not in u["liked"]:
                    u["avoid"].append(w)
            if u["tone"] in ("hype", "playful"):
                u["tone"] = "calm"  # too much: soften
        _save(data)
    return True


def handle(assistant, text: str, say) -> bool:
    """Tone switches, internet permission, and reactions. True if it was one of those (reactions don't consume the line)."""
    getter = getattr(assistant, "_user_id", None)
    user = getter() if callable(getter) else "guest"
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if _WEB_STOP.search(t):
        cfg = load_config()
        cfg["style_web_learning"] = False
        save_config(cfg)
        say(assistant, "Okay, no more searching online to learn how to talk. I'll just learn from you.")
        return True
    if _WEB_MORE.search(t):
        cfg = load_config()
        cfg["style_web_learning"], cfg["style_web_per_hour"] = True, 20
        save_config(cfg)
        say(assistant, "Okay, up to 20 quick searches an hour. Still only things you say yes to get used.")
        return True
    if _WEB_OK.search(t):
        cfg = load_config()
        cfg["style_web_learning"] = True
        cfg.setdefault("style_web_per_hour", 6)
        save_config(cfg)
        start_web_learning()
        say(assistant, "Thanks! I'll do a quick skim online now and then, up to "
            f"{int(cfg['style_web_per_hour'])} times an hour, for more natural ways to say the stiff stuff I say. "
            "Anything I find waits on my Learning page until you say yes.")
        return True
    for pattern, value in _TONE_SWITCH:
        if re.search(pattern, t):
            set_tone(user, value)
            lines = {"casual": "Alright, I'll keep it relaxed.", "friendly": "Aw, okay, I can do warm.", "chill": "Cool. Short and chill.",
                     "playful": "Ooh, fun mode. Okay!", "hype": "Let's go! Energy's up!", "calm": "Okay. I'll keep it calm and gentle.",
                     "professional": "Understood. I'll keep it professional.", "sassy": "Oh, you want attitude? Fine. You asked for it.",
                     "robotic": "Switching to my original speaking style."}
            say(assistant, lines[value])
            return True
    if _BAD_REACTION.search(t):
        _react(user, good=False)  # she notes it; the line still goes on to be answered
    elif _GOOD_REACTION.search(t):
        _react(user, good=True)
    return False


# ------------------------------------------------------------------ learning online (only when you allow it)
_WEB = {"thread": None, "times": [], "searched": {}}


def _allowed() -> tuple[bool, int]:
    cfg = load_config()
    return bool(cfg.get("style_web_learning", True)), int(cfg.get("style_web_per_hour", 6) or 6)


def alternatives_from(lines: list[str], phrase: str) -> list[str]:
    """Pull short natural alternatives out of search snippets ("instead of 'I understand', try 'gotcha'")."""
    found: Counter = Counter()
    for line in lines:
        for q in re.findall(r"[\"“']([A-Za-z][A-Za-z' ,!?-]{1,32})[\"”']", line):
            q = q.strip(" ,.!?").lower()
            if q and q != phrase and phrase not in q and len(q.split()) <= 5 and not re.search(r"\b(?:http|www|click|subscribe)\b", q):
                found[q] += 1
    return [w for w, _n in found.most_common(3)]


def web_once() -> dict | None:
    """One quick skim for the stiffest line she uses most. Returns the proposal it made (waiting for your yes)."""
    ok, per_hour = _allowed()
    try:
        from silva import low_power
        from silva.memory import skill_forge

        if low_power.on() or skill_forge.only_when_asked():
            return None  # no learning on her own right now
    except Exception:
        pass
    if not ok:
        return None
    now = time.time()
    _WEB["times"] = [t for t in _WEB["times"] if now - t < 3600]
    if len(_WEB["times"]) >= per_hour:
        return None
    try:
        from silva.gpu_policy import game_in_front

        if game_in_front():
            return None
    except Exception:
        pass
    targets = [p for p, _n in _HER_LINES.most_common() if now - _WEB["searched"].get(p, 0) > 7 * 86400]
    if not targets:
        targets = [p for p in _STIFF if now - _WEB["searched"].get(p, 0) > 7 * 86400]
    if not targets:
        return None
    phrase = targets[0]
    _WEB["times"].append(now)
    _WEB["searched"][phrase] = now
    # how people say it, and how other chat assistants phrase it (only short wordings are taken, never whole passages)
    queries = (f'casual natural ways to say "{phrase}" in conversation', f'how AI chatbots and voice assistants say "{phrase}" more naturally')
    from silva.memory import activity

    with activity.working(f'a better way to say "{phrase}"', "information gathering", "to sound more natural when I talk"):
        try:
            from silva.conversation.live_facts import _from_ddgs

            lines = _from_ddgs(queries[len(_WEB["times"]) % 2], 8)
        except Exception:
            lines = []
    for alt in alternatives_from(lines, phrase):
        try:
            from silva.memory import learning

            item = learning.propose_speech_swap(phrase, alt)
            if item:
                item_note = f'Found online: people say "{alt}" instead of "{phrase}".'
                with learning._LOCK:
                    rows = learning.proposals()
                    for p in rows:
                        if p["id"] == item["id"]:
                            p["improves"] = item_note + " " + p["improves"]
                    learning._save(learning.PROPOSALS_FILE, rows)
                if load_config().get("style_self_apply", True):  # her own way of speaking: she may change it herself
                    learning.approve(item["id"])
                    activity.LAST_SPEECH.update(id=item["id"], said=phrase, instead=alt, t=time.time())
                    try:
                        from silva.memory import skill_forge

                        skill_forge._STATE["tell"].append(f'I picked up a more natural way to talk: I\'ll say "{alt}" instead of "{phrase}". '
                                                          "If you don't like it, say undo that speaking change.")
                    except Exception:
                        pass
                return item
        except Exception:
            return None
    return None


def _loop() -> None:
    time.sleep(120)
    while True:
        try:
            web_once()
        except Exception:
            pass
        ok, per_hour = _allowed()
        time.sleep(max(300.0, 3600.0 / max(1, per_hour)) if ok else 600.0)


def start_web_learning() -> None:
    thread = _WEB.get("thread")
    if thread is None or not thread.is_alive():
        _WEB["thread"] = threading.Thread(target=_loop, name="silva-style-web", daemon=True)
        _WEB["thread"].start()
