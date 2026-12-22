"""What Silva is working on in the background, so she can tell you: "what skill are you working on?",
"why that one?", "what skill did you just use?".

Every piece of background work is one of these kinds:
  information gathering   looking things up on her own to learn (Wikipedia, the web, her picture library,
                          better ways to talk). It never changes her code: it's facts and wording.
  practice                quizzing herself on skills she has (math, engineering, hearing, your skills)
  self-review             reading her own code to understand it or spot something to improve (changes wait for you)
  self-repair             the Ultron protocol putting back a working version of a broken file
Stored in ~/.silva/memory/activity.json (the last 50 things).
"""

from __future__ import annotations

import json
import re
import threading
import time

from silva.config import CONFIG_DIR

STORE = CONFIG_DIR / "memory" / "activity.json"
_LOCK = threading.Lock()
_NOW: dict = {}
_USED: dict = {}
LAST_SPEECH: dict = {}   # the last wording change she made to her own speaking (so you can undo it)


def _load() -> list:
    try:
        rows = json.loads(STORE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def note(what: str, kind: str, why: str = "") -> None:
    """Something she did (finished)."""
    with _LOCK:
        rows = _load()[-49:] + [{"what": what, "kind": kind, "why": why, "t": time.time()}]
        try:
            STORE.parent.mkdir(parents=True, exist_ok=True)
            STORE.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        except OSError:
            pass


class working:
    """with activity.working("solar panels", "information gathering", "you asked me about it twice"): ..."""

    def __init__(self, what: str, kind: str, why: str = "") -> None:
        self.item = {"what": what, "kind": kind, "why": why, "since": time.time()}

    def __enter__(self):
        _NOW.clear()
        _NOW.update(self.item)
        return self

    def __exit__(self, *exc) -> None:
        if _NOW.get("since") == self.item["since"]:
            _NOW.clear()
        note(self.item["what"], self.item["kind"], self.item["why"])


def used(skill: str, question: str) -> None:
    """She just answered from a skill."""
    _USED.update(skill=skill, question=question, t=time.time())


def current() -> dict:
    return dict(_NOW)


def last() -> dict:
    rows = _load()
    return rows[-1] if rows else {}


_WORKING = re.compile(r"^(?:(?:ok|okay|so|hey|silva|and)[, ]+)*(?:what|which) (?:skills?|things?|topics?) (?:are|is) (?:you|she) (?:working on|learning|studying|practi[cs]ing|doing)(?: right now| now| at the moment)?$|"
                      r"^(?:(?:ok|okay|so|hey|silva|and)[, ]+)*what are you (?:working on|learning|studying|practi[cs]ing|doing in the background)(?: right now| now| at the moment| in the background)?$|"
                      r"^(?:(?:ok|okay|so|silva)[, ]+)*what (?:did|have) you (?:just )?(?:learn|work on|study|practi[cs]e)(?:ed)?(?: last| lately| recently)?$")
_WHY = re.compile(r"^(?:(?:ok|okay|so|and|but)[, ]+)*why (?:that one|that skill|did you (?:pick|choose|go (?:to|for)|start) that(?: one| skill)?|are you (?:learning|studying|working on|doing) that)$")
_USED_Q = re.compile(r"^(?:(?:ok|okay|so|and)[, ]+)*(?:what|which) skill (?:did you (?:just )?use|was that|did that come from|answered that)$")
_KIND = re.compile(r"^(?:(?:ok|okay|so|and)[, ]+)*what (?:kind|type|sort|category) of (?:skill|thing|work) is (?:that|it)$")


def _ago(t: float) -> str:
    s = max(0, int(time.time() - t))
    return "just now" if s < 60 else f"{s // 60} minute{'s' if s // 60 != 1 else ''} ago" if s < 3600 else f"{s // 3600} hour{'s' if s // 3600 != 1 else ''} ago"


def _explain_kind(kind: str) -> str:
    return {"information gathering": "That's information gathering: I'm looking things up on my own to learn. It's only facts, so it can't change my code.",
            "practice": "That's practice: I quiz myself on a skill I already have and check my own answers.",
            "self-review": "That's self-review: I read my own code to understand it. Any change I think of waits for your yes.",
            "self-repair": "That's self-repair, the Ultron protocol: I put back a working version of something that broke."}.get(kind, f"That's {kind}.")


_SAID_Q = re.compile(r"^(?:(?:ok|okay|so|sorry|wait|what)[, ]+)*what (?:did|was it) you (?:just |recently )?(?:say|said)(?: (?:before (?:this|that)|"
                     r"recently|just now|last|again|a minute ago|earlier))*$|^(?:can you )?(?:repeat|say) (?:that|what you said) again$")
_UNDO_SPEECH = re.compile(r"^(?:(?:no|nah|ok|okay|silva)[, ]+)*(?:undo|take back|cancel|drop) (?:that|the|your) (?:last )?(?:speaking|speech|wording|talking) (?:change|tip)$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    say = getattr(assistant, "say")
    if _SAID_Q.match(t):
        from silva.memory import learning

        said = [s for _t, s in learning._SAID]
        before = "before this" in t or "before that" in t or "earlier" in t
        line = (said[-2] if before and len(said) >= 2 else said[-1]) if said else ""
        say(f"I said: {line}" if line else "I haven't said anything yet since I started.")
        return True
    if _UNDO_SPEECH.match(t):
        from silva.memory import learning

        if LAST_SPEECH.get("id") and learning.forget(LAST_SPEECH["id"]):
            say(f'Okay, I\'ll go back to saying "{LAST_SPEECH["said"]}".')
            LAST_SPEECH.clear()
        else:
            say("I haven't changed how I talk on my own lately.")
        return True
    if _WORKING.match(t):
        now, done = current(), last()
        if now:
            line = f"Right now I'm working on {now['what']}. " + _explain_kind(now["kind"]) + (f" I picked it because {now['why']}." if now.get("why") else "")
        elif done:
            line = (f"Nothing this second. The last thing was {done['what']}, {_ago(done['t'])}. " + _explain_kind(done["kind"])
                    + (f" I picked it because {done['why']}." if done.get("why") else ""))
        else:
            line = "Nothing yet. I study and practise a little at a time when the PC is quiet."
        say(line)
        return True
    if _WHY.match(t):
        item = current() or last()
        say(f"Because {item['why']}." if item.get("why") else "No special reason that time: it was next on my study list.")
        return True
    if _KIND.match(t):
        item = current() or last()
        if not item:
            return False
        say(_explain_kind(item["kind"]))
        return True
    if _USED_Q.match(t):
        if _USED and time.time() - _USED.get("t", 0) < 600:
            say(f"My {_USED['skill'].replace('_', ' ')} skill. I matched your question to the facts it holds.")
        else:
            say("I didn't use a skill of mine for that one. That came from my normal thinking.")
        return True
    return False
