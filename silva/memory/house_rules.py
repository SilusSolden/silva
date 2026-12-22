"""House rules: you teach Silva how you want things done or said, in plain words, and she does it that way from
then on, for everyone, until you correct her.

  "you're supposed to do it this way: put the date first"      "from now on, always ask before deleting anything"
  "next time, keep the answer short"                            "when I ask for the weather, just give the temperature"
  "say 'on it' instead of 'understood'"                         "don't use the word basically, say simply instead"
  "here's how to make my coffee order: large iced, oat milk"    "this is how you greet my mom: say hi Mama"
      -> she says it back so you know she understood, stores it, and uses it:
           - in how she talks and answers (her conversation brain gets your rules with every question),
           - "say X instead of Y" changes her wording right away,
           - "here's how to X" is what she answers when anyone asks "can you X" or "how do you X",
           - rules about code or programs go into every program she writes.
  "no, that's wrong, do it like this: ..."   -> she changes the last rule
  "what are your rules" / "what have I taught you to do"       -> the list, on screen
  "forget rule 3" / "forget that rule"                          -> gone
Things she doesn't know: when she says she can't do something, tell her "here's how to ..." and she learns it.
Stored in ~/.silva/memory/house_rules.json.
"""

from __future__ import annotations

import json
import re
import time

from silva.config import CONFIG_DIR

STORE = CONFIG_DIR / "memory" / "house_rules.json"
_LAST: dict = {"id": "", "t": 0.0}

_L = r"^(?:(?:ok|okay|so|hey|silva|and|now|also|no|nope|listen|look|actually|well)[, ]+)*"
_RULE = re.compile(_L + r"(?:you(?:'re| are) supposed to(?: do it| do that| say it| say that)?(?: (?:like )?this way)?[,:]? (?P<a>.+)|"
                   r"from now on,? (?P<b>.+)|next time,? (?P<c>.+)|(?:always|never) (?P<d>.+)|"
                   r"(?:the )?(?:right|proper|correct|best) way (?:to do (?:it|that)|is)[,:]? (?P<e>.+)|"
                   r"(?:remember|keep in mind) (?:that )?(?:you should|to always|to never|you have to|you need to) (?P<f>.+)|"
                   r"when (?:i|we|someone|anyone|people) (?:ask|asks|say|says|want|wants) (?P<g>.+?),? (?:you should |please |just )?"
                   r"(?P<h>(?:say|do|answer|reply|tell|give|show|use|open|put|read|play|start|check)\b.+)|"
                   r"(?:i want you to|i'?d like you to) (?:always|never|start|stop) (?P<i>.+))$")
_SAY = re.compile(_L + r"(?:say|use) ['\"]?(?P<new>[a-z][a-z' ,!?-]{1,40}?)['\"]? instead of ['\"]?(?P<old>[a-z][a-z' ,!?-]{1,40}?)['\"]?$|"
                  + _L + r"don'?t (?:say|use)(?: the word)? ['\"]?(?P<old2>[a-z][a-z' -]{1,30}?)['\"]?,? (?:say|use) ['\"]?(?P<new2>[a-z][a-z' -]{1,30}?)['\"]? instead$")
_HOW = re.compile(_L + r"(?:here'?s|this is|that'?s) how (?:to|you|i want you to) (?P<topic>.+?)[,:]+ (?P<how>.+)$|"
                  + _L + r"(?:here'?s|this is) how (?:to|you) (?P<topic2>[a-z ]{3,60}?) (?:it'?s|you) (?P<how2>.+)$|"
                  + _L + r"to (?P<topic3>[a-z ]{3,40}),? (?:you )?(?:have to|need to|should|just) (?P<how3>.+)$")
_FIX = re.compile(_L + r"(?:that'?s (?:wrong|not right|not what i meant)|not like that|you got (?:it|that) wrong)[,.]? (?:do it|it'?s|it should be|say it)"
                  r"(?: like this| this way)?[,:]? (?P<how>.+)$")
_LIST = re.compile(_L + r"(?:what are (?:your|the|my) (?:rules|house rules)|what have i taught you(?: to do)?|(?:list|show)(?: me)? (?:your|the|my) "
                   r"(?:rules|house rules)|how do i want things done)$")
_FORGET = re.compile(_L + r"(?:forget|delete|remove|drop) (?:rule (?:number )?(?P<n>\d+)|that rule|the last rule)$")


def _load() -> list[dict]:
    try:
        rows = json.loads(STORE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows, indent=1), encoding="utf-8")


def _who() -> str:
    try:
        from silva.users.manager import get_active_user

        u = get_active_user()
        return str(u.get("name") or "you")
    except Exception:
        return "you"


def _words(text: str) -> set[str]:
    stop = {"the", "a", "an", "to", "of", "and", "or", "you", "your", "me", "my", "i", "it", "for", "do", "is", "be", "that", "this", "with"}
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", str(text).lower()) if w not in stop and len(w) > 2}


def _kind(text: str) -> str:
    if re.search(r"\b(?:code|program|script|app|python|function)\b", text):
        return "programs"
    if re.search(r"\b(?:say|talk|speak|answer|reply|word|tone|voice|greet)\b", text):
        return "talking"
    return "everything"


def add(rule: str, *, topic: str = "", kind: str = "") -> dict:
    rows = _load()
    n = max((int(r.get("n", 0)) for r in rows), default=0) + 1
    row = {"id": f"R{n}-{int(time.time() * 1000)}", "n": n,
           "rule": rule.strip(" .")[:300], "topic": topic.strip(" .")[:80], "kind": kind or _kind(rule + " " + topic),
           "by": _who(), "t": time.time()}
    rows.append(row)
    _save(rows)
    _LAST.update(id=row["id"], t=time.time())
    return row


def rules() -> list[dict]:
    return _load()


def for_prompt(question: str = "", k: int = 8) -> list[str]:
    """The rules that fit this question best (all "everything" and "talking" rules first)."""
    rows = [r for r in _load() if r["kind"] in ("everything", "talking")]
    want = _words(question)
    rows.sort(key=lambda r: (-len(want & _words(r["rule"] + " " + r.get("topic", ""))), -r["t"]))
    return [("How to " + r["topic"] + ": " if r.get("topic") else "") + r["rule"] for r in rows[:k]]


def for_programs() -> list[str]:
    return [r["rule"] for r in _load() if r["kind"] == "programs"][-10:]


def how_to(question: str) -> dict | None:
    """A "here's how to X" rule that fits "can you X" / "how do you X"."""
    want = _words(question)
    best, score = None, 0
    for r in _load():
        if not r.get("topic"):
            continue
        s = len(want & _words(r["topic"]))
        if s > score and s >= max(1, len(_words(r["topic"])) // 2):
            best, score = r, s
    return best


def _say(assistant, text: str) -> None:
    try:
        assistant.say(text, interruptible=True)
    except TypeError:
        assistant.say(text)


def _clean(rule: str) -> str:
    return re.sub(r"^(?:that )?(?:you )?(?:should )?", "", rule.strip(" .,")).strip()


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t:
        return False
    m = _SAY.match(t)
    if m:
        new, old = (m.group("new") or m.group("new2")).strip(" ,"), (m.group("old") or m.group("old2")).strip(" ,")
        try:
            from silva.memory import learning

            item = learning.propose_speech_swap(old, new)
            if item:
                learning.approve(item["id"])
        except Exception:
            pass
        add(f'say "{new}" instead of "{old}"', kind="talking")
        _say(assistant, f'Got it: I\'ll say "{new}" instead of "{old}", starting now.')
        return True
    m = _FIX.match(t)
    if m and _LAST["id"] and time.time() - _LAST["t"] < 1800:
        rows = _load()
        for r in rows:
            if r["id"] == _LAST["id"]:
                r["rule"], r["t"] = _clean(m.group("how"))[:300], time.time()
                _save(rows)
                _say(assistant, f"Thanks, fixed. From now on: {r['rule']}.")
                return True
    m = _HOW.match(t)
    if m:
        topic = (m.group("topic") or m.group("topic2") or m.group("topic3") or "").strip()
        how = (m.group("how") or m.group("how2") or m.group("how3") or "").strip()
        if len(how.split()) >= 2 and len(topic.split()) >= 1:
            row = add(how, topic=topic)
            _say(assistant, f"Got it. To {row['topic']}: {row['rule']}. I'll do it that way from now on, for everyone, "
                 "unless you tell me that's wrong.")
            return True
    m = _RULE.match(t)
    if m:
        groups = m.groupdict()
        if groups.get("g") and groups.get("h"):
            rule = f"when someone asks {groups['g'].strip()}, {groups['h'].strip()}"
            topic = groups["g"].strip()
        else:
            rule, topic = _clean(next(v for k, v in groups.items() if v and k not in ("g", "h"))), ""
            if t.startswith(("always ", "never ")) or re.match(_L + r"(?:always|never) ", t):
                rule = ("always " if "always " in t[:20] else "never ") + rule
        if len(rule.split()) < 3:
            return False  # "always" alone, "next time, sure"
        row = add(rule, topic=topic)
        _say(assistant, f"Got it. From now on: {row['rule']}. That goes for everyone, unless you tell me that's wrong.")
        return True
    if _LIST.match(t):
        rows = _load()
        if not rows:
            _say(assistant, "You haven't taught me any rules yet. Tell me things like: you're supposed to do it this way, or from now on, always...")
            return True
        try:
            from silva.gui.program_guide_popup import show_program_guide

            show_program_guide([{"title": f"#{r['n']} " + (r["topic"] or r["kind"]), "slug": r["id"],
                                 "categories": [("The rule", [r["rule"]]), ("Taught by", [f"{r['by']}, " + time.strftime('%B %d', time.localtime(r['t']))]),
                                                ("Used for", [r["kind"]])]} for r in rows],
                               title="Silva house rules", header="How you want things done")
        except Exception:
            pass
        _say(assistant, f"You've taught me {len(rows)} rule{'s' if len(rows) != 1 else ''}. The latest: "
             + "; ".join(f"{r['n']}, {r['rule']}" for r in rows[-3:]) + ". They're all on your screen.")
        return True
    m = _FORGET.match(t)
    if m:
        rows = _load()
        target = next((r for r in rows if m.group("n") and r["n"] == int(m.group("n"))), None) if m.group("n") else \
            next((r for r in rows if r["id"] == _LAST["id"]), rows[-1] if rows else None)
        if target is None:
            _say(assistant, "I don't have that rule.")
            return True
        _save([r for r in rows if r["id"] != target["id"]])
        _say(assistant, f"Forgotten: {target['rule']}.")
        return True
    return False
