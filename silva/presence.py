"""Seeing you come back: Silva quietly watches the webcam for your face (the same face match the mirror shows),
and when you come back after being away she wakes up by herself and tells you what you asked her to remember.

  "mark this as important: call the bank"     / "important: take the pizza out at 6"
  "tell me when I get back to feed the dog"   / "remind me when I get back to check the oven"
  "mark that as important"                    (the last thing you said)
      -> kept until you say you've done it. When you come back into view (after 3 minutes or more away), she wakes up
         if she was asleep and tells you: "While you were away..." (and anything a task finished while you were gone).
  "what's important" / "what did I tell you to remind me"   -> the list
  "I did it" / "done with the important things" / "clear the important list"
  "keep an eye out for me" / "watch for me"   -> her eyes run quietly in the background (no windows) to see you come back
  "stop watching for me"                       -> they stop (and so does this)
Saying "turn off your eyes" also stops it, so the webcam is free for other apps. Nothing is recorded: she only reads
"is the owner's face in view" from her eyes. Low power mode pauses it.
Stored in ~/.silva/memory/important.json.
"""

from __future__ import annotations

import json
import re
import threading
import time

from silva.config import CONFIG_DIR, load_config, save_config

STORE = CONFIG_DIR / "memory" / "important.json"
_STATE: dict = {"assistant": None, "thread": None, "seen": 0.0, "away_since": 0.0, "here": False, "last_said": "",
                "said_at": 0.0}


# ------------------------------------------------------------------ the important list
def _load() -> list[dict]:
    try:
        rows = json.loads(STORE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows[-100:], indent=1), encoding="utf-8")


def add(text: str) -> dict:
    text = re.sub(r"^(?:to |that |about )", "", text.strip(" .,:")).strip()
    row = {"text": text[:300], "t": time.time(), "done": False}
    rows = _load()
    rows.append(row)
    _save(rows)
    return row


def open_items() -> list[dict]:
    return [r for r in _load() if not r.get("done")]


def clear() -> int:
    rows = _load()
    n = 0
    for r in rows:
        if not r.get("done"):
            r["done"], n = True, n + 1
    _save(rows)
    return n


def note_said(text: str) -> None:
    """The last thing you said (for "mark that as important")."""
    _STATE.update(last_said=str(text or ""), said_at=time.time())


# ------------------------------------------------------------------ watching
def enabled() -> bool:
    try:
        from silva import low_power

        if low_power.on():
            return False
    except Exception:
        pass
    return bool(load_config().get("presence_watch", True))


def set_watch(on: bool) -> None:
    cfg = load_config()
    cfg["presence_watch"] = bool(on)
    save_config(cfg)


def owner_in_view(state: dict | None) -> bool:
    for p in (state or {}).get("people") or []:
        if p.get("owner") and p.get("known"):
            return True
    return False


def _away_seconds() -> float:
    try:
        return max(30.0, float(load_config().get("presence_away_seconds", 180)))
    except (TypeError, ValueError):
        return 180.0


def welcome_line(away_for: float) -> str:
    items = open_items()
    mins = int(away_for // 60)
    gone = f"{mins} minute{'s' if mins != 1 else ''}" if mins < 90 else f"{mins // 60} hours"
    parts = [f"Welcome back. You were gone about {gone}."]
    if items:
        parts.append("While you were away, you asked me to remind you: "
                     + "; ".join(r["text"] for r in items[:5]) + (f"; and {len(items) - 5} more" if len(items) > 5 else "") + ".")
        parts.append("Say I did it when you're done, and I'll take them off.")
    try:
        from silva.memory import task_journal

        done = [r for r in task_journal._load() if r.get("status") == "done" and float(r.get("ended") or 0) > time.time() - away_for]
        if done:
            parts.append("Also, I finished " + ", ".join(r["title"] for r in done[:3]) + ".")
    except Exception:
        pass
    return " ".join(parts)


def step(now: float | None = None) -> str:
    """One look (every 2 seconds). Returns what it did."""
    now = now or time.time()
    try:
        from silva.vision import eyes

        state = eyes.read_state() if eyes.running() else None
    except Exception:
        state = None
    if state is None:
        return ""
    here = owner_in_view(state)
    if here:
        away_for = now - _STATE["seen"] if _STATE["seen"] else 0.0
        was_away = not _STATE["here"] and _STATE["seen"] and away_for >= _away_seconds()
        _STATE.update(seen=now, here=True)
        if was_away:
            return _came_back(away_for)
        return ""
    if _STATE["here"] and now - _STATE["seen"] > 8:  # out of view for a few seconds: gone
        _STATE["here"] = False
    return ""


def _came_back(away_for: float) -> str:
    a = _STATE.get("assistant")
    if a is None:
        return ""
    items = open_items()
    asleep = bool(getattr(a, "_asleep", False))
    if not items and not asleep:
        return "back"  # nothing to tell, she's awake: no need to talk
    if asleep:  # a light wake: her sleep loop notices on its next turn (the mic isn't touched from here)
        try:
            from silva.keep_alive import clear_sleep_active

            clear_sleep_active()
        except Exception:
            pass
        a._entering_sleep = False
        a._asleep = False
    try:
        from silva.logger import log_info

        log_info(f"Presence: owner came back after {int(away_for)} s ({len(items)} important item(s)).")
    except Exception:
        pass
    try:
        a.say(welcome_line(away_for), interruptible=True)
    except Exception:
        pass
    return "welcomed"


def _loop() -> None:
    time.sleep(20)
    while True:
        try:
            if enabled():
                from silva.vision import eyes

                if not eyes.running() and load_config().get("presence_watch", True) and not _STATE.get("eyes_failed"):
                    try:  # her eyes, quietly: no windows, just "is your face in view"
                        eyes.start(remember=False)
                    except Exception:
                        _STATE["eyes_failed"] = True
                step()
        except Exception:
            pass
        time.sleep(2.0)


def start(assistant) -> None:
    _STATE["assistant"] = assistant
    t = _STATE.get("thread")
    if t is None or not t.is_alive():
        _STATE["thread"] = threading.Thread(target=_loop, name="silva-presence", daemon=True)
        _STATE["thread"].start()


# ------------------------------------------------------------------ talking
_L = r"^(?:(?:ok|okay|so|hey|silva|and|now|also|oh|please)[, ]+)*"
_ADD = re.compile(_L + r"(?:(?:mark|flag|save|note|put down|remember) (?:this|it) (?:as|down as) important|important (?:note|reminder|thing)|important:|"
                  r"(?:this is|that'?s|it'?s) important,? (?:so )?(?:tell|remind) me when i (?:get|come) back)[,:]? (?:and )?"
                  r"(?:(?:tell|remind) me when i(?:'m| am| get) back[,:]? )?(?:to |that |about )?(?P<what>.+)$|"
                  + _L + r"(?:tell|remind) me when i (?:get|come) back(?: to| that| about)? (?P<what2>.+)$|"
                  + _L + r"(?:when i (?:get|come) back,? (?:tell|remind) me(?: to| that| about)?) (?P<what3>.+)$")
_ADD_LAST = re.compile(_L + r"(?:mark|flag|save) (?:that|this) as important(?: and tell me when i (?:get|come) back)?$|"
                       + _L + r"(?:that'?s|this is) important,? (?:tell|remind) me when i (?:get|come) back$")
_LIST = re.compile(_L + r"(?:what(?:'s| is| are) (?:important|the important things)|what did i (?:tell|ask) you to remind me(?: of| about)?|"
                   r"(?:list|show|read) (?:the |my )?important (?:things|list|stuff|notes))$")
_DONE = re.compile(_L + r"(?:i did (?:it|them|that|those)|(?:i'?m )?done with (?:the )?important (?:things|stuff|list)|"
                   r"clear (?:the |my )?important (?:list|things|stuff)|those are done)$")
_WATCH_ON = re.compile(_L + r"(?:keep an eye out for me|watch for me(?: to come back)?|look out for me|wake up when you see me|"
                       r"turn on (?:presence|seeing me come back))$")
_WATCH_OFF = re.compile(_L + r"(?:stop watching for me|don'?t watch for me|turn off (?:presence|seeing me come back)|stop looking out for me)$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    _STATE["assistant"] = _STATE["assistant"] or assistant
    if not t:
        return False
    if _ADD_LAST.match(t):
        last = _STATE["last_said"] if time.time() - _STATE["said_at"] < 600 else ""
        if not last:
            assistant.say("What should I mark as important? Say mark this as important, and then what it is.")
            return True
        add(last)
        assistant.say(f"Marked as important: {last}. I'll tell you when you get back.")
        return True
    m = _ADD.match(t)
    if m:
        what = (m.group("what") or m.group("what2") or m.group("what3") or "").strip()
        if len(what) < 3:
            return False
        row = add(what)
        watching = enabled() and load_config().get("presence_watch", True)
        assistant.say(f"Marked as important: {row['text']}. " + ("I'll tell you as soon as I see you come back." if watching else
                      "I'll tell you when you're back. Say keep an eye out for me, and I'll notice you on the webcam by myself."))
        return True
    if _LIST.match(t):
        items = open_items()
        assistant.say("You asked me to remember: " + "; ".join(r["text"] for r in items) + "." if items else "Nothing marked as important right now.")
        return True
    if _DONE.match(t):
        n = clear()
        if not n:
            return False
        assistant.say(f"Nice. I took {'that' if n == 1 else f'those {n}'} off the important list.")
        return True
    if _WATCH_ON.match(t):
        set_watch(True)
        start(assistant)
        assistant.say("Okay. My eyes will watch quietly, with no windows. When you come back into view I'll wake up and tell you "
                      "anything important. Say stop watching for me to free the webcam.")
        return True
    if _WATCH_OFF.match(t):
        set_watch(False)
        assistant.say("Okay, I stopped watching for you. Say turn off your eyes too if you want the webcam free.")
        return True
    note_said(t)
    return False
