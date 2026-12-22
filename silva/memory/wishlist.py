"""Silva's wishlist: features she'd like to have, written in a Notepad file you can read.

When you ask her to DO something twice and she can't, she writes it down as a wish: what it is, why she wants
it, how it would work, and whether this PC can handle it (from her brain check, keeping her under 10%).
A few seconds later she shows you (opens the Notepad file, unless a game is in front or she's asleep; then she
tells you next time). Nothing is added until you say so:
  "approve wish 2"      skills (knowledge) are learned live in about 5 minutes, no update needed;
                        code features go on her build list and are tried in test mode before they stay
  "no to wish 2"        crossed out
  "show your wishlist", "what features do you want"
File: ~/.silva/wishlist.txt (and wishlist.json behind it).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time

from silva.config import CONFIG_DIR, load_config

TXT = CONFIG_DIR / "wishlist.txt"
STORE = CONFIG_DIR / "wishlist.json"
_LOCK = threading.Lock()
_SEEN = CONFIG_DIR / "memory" / "unhandled_requests.json"

_REQUEST = re.compile(r"^(?:(?:hey |ok |okay )?silva,? )?(?:can you|could you|would you|will you|please|i want you to|i need you to|"
                      r"turn|open|play|make|order|send|book|set|start|show me|find me|buy|call|text|email|download|record|connect|"
                      r"put|change|move|close|stop)\b")
_NOT_FEATURE = re.compile(r"\b(?:what|why|how|who|when|where|which|joke|story|tell me about|explain|you think|feel|love|like me)\b")
_HEAVY = re.compile(r"\b(?:video|image|picture|photo|draw|paint|generate|ai model|vision|camera|3d|render|stream|record)\b")


def _load() -> list[dict]:
    try:
        rows = json.loads(STORE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _write(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    lines = ["SILVA'S WISHLIST: things I'd like to be able to do", "",
             'Say "approve wish 2", "no to wish 2" or "show your wishlist". Nothing is added until you say yes.', ""]
    for i, w in enumerate(rows, 1):
        status = {"waiting": "waiting for your OK", "approved": "approved", "learned": "learned, in use",
                  "building": "approved, on my build list (test mode first)", "no": "no thanks"}.get(w["status"], w["status"])
        lines += [f"{i}. [{status}] {w['title']}", f"   Why: {w['why']}", f"   How it would work: {w['how']}",
                  f"   Can your PC handle it: {w['pc']}", ""]
    TXT.write_text("\r\n".join(lines), encoding="utf-8")


def _cost(text: str) -> dict:
    return {"ram_gb": 1.5, "vram_gb": 2.0, "cpu_pct": 8} if _HEAVY.search(text) else {"ram_gb": 0.1, "cpu_pct": 2}


def add(title: str, why: str, kind: str = "feature", topic: str = "") -> dict | None:
    """A wish of hers. kind: "skill" (knowledge she can learn herself) or "feature" (needs code)."""
    with _LOCK:
        rows = _load()
        if any(w["title"].lower() == title.lower() and w["status"] != "no" for w in rows):
            return None
        try:
            from silva.memory import brain_check

            ok, words = brain_check.can_handle(_cost(title))
            pc = words if ok else f"not really: {words}"
        except Exception:
            pc = "probably: it's small"
        how = ("I'd study it on my own (information gathering, about 5 minutes) and answer from what I find. "
               "It's only facts, so it can't break anything, and it works right away, no update." if kind == "skill" else
               "I'd need new code for it. It would be written and tested on a copy of me first, then you try it in "
               "test mode and say keep it or not. It only stays with your yes.")
        wish = {"id": f"W{len(rows) + 1}-{int(time.time() * 1000)}", "title": title, "why": why, "how": how, "pc": pc, "kind": kind,
                "topic": topic or title, "status": "waiting", "t": time.time()}
        rows.append(wish)
        _write(rows)
    threading.Thread(target=_show_soon, args=(wish,), name="silva-wishlist-show", daemon=True).start()
    return wish


def _assistant():
    try:
        from silva.memory import skill_forge

        return skill_forge._STATE.get("assistant")
    except Exception:
        return None


def _show_soon(wish: dict) -> None:
    time.sleep(float(load_config().get("wishlist_show_seconds", 5)))
    line = (f"I added something to my wishlist: {wish['title']}. {wish['why']} The details are in my wishlist file. "
            "Say approve wish " + str(_number(wish["id"])) + " if you want it, or no to it.")
    a = _assistant()
    busy = False
    try:
        from silva.gpu_policy import game_in_front

        busy = bool(game_in_front())
    except Exception:
        pass
    if a is not None and (getattr(a, "_asleep", False) or busy):
        try:
            from silva.memory import skill_forge

            skill_forge._STATE["tell"].append(line)
        except Exception:
            pass
        return
    if load_config().get("wishlist_open_notepad", True):
        open_file()
    if a is not None:
        try:
            a.say(line, interruptible=True)
        except Exception:
            pass


def open_file() -> None:
    if not TXT.exists():
        _write(_load())
    if os.name == "nt":
        try:
            subprocess.Popen(["notepad.exe", str(TXT)], close_fds=True)
        except OSError:
            pass


def _number(wish_id: str) -> int:
    for i, w in enumerate(_load(), 1):
        if w["id"] == wish_id:
            return i
    return 0


def consider(text: str) -> dict | None:
    """You asked her to DO something and it went to plain chat (she had no command for it). The second time
    in a week, it becomes a wish."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not _REQUEST.match(t) or _NOT_FEATURE.search(t) or len(t.split()) < 3 or len(t.split()) > 16:
        return None
    key = re.sub(r"^(?:(?:hey |ok |okay )?silva,? )?(?:can you|could you|would you|will you|please|i want you to|i need you to) ", "", t)
    key = " ".join(key.split()[:6])
    try:
        seen = json.loads(_SEEN.read_text(encoding="utf-8"))
    except Exception:
        seen = {}
    now = time.time()
    seen = {k: [x for x in v if now - x < 7 * 86400] for k, v in seen.items()}
    seen[key] = seen.get(key, []) + [now]
    try:
        _SEEN.parent.mkdir(parents=True, exist_ok=True)
        _SEEN.write_text(json.dumps(seen), encoding="utf-8")
    except OSError:
        pass
    if len(seen[key]) < 2:
        return None
    return add(f"Be able to {key}", f'You asked me twice ("{t}") and I couldn\'t do it.', "feature", key)


_SHOW = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:show|open|read)(?: me)? (?:your|the) wish ?list$|^what(?:'s| is) on your wish ?list$|"
                   r"^what (?:features|skills|things) (?:do|would) you (?:want|like)(?: to have| to learn)?$")
_ABILITY = re.compile(r"^(?:(?:ok|okay|so|silva|now|for now)[, ]+)*(?:(?:can you |please |i want you to )?(?:learn|make|add|create|build|get) "
                      r"(?:a |an |yourself a )?(?:new )?skill (?:so that|so|to|for|that|where|which|where you|to where) (?P<what>.+))$")
_OWN_ON = re.compile(r"^(?:(?:ok|okay|so|silva|now|for now)[, ]+)*(?:(?:just )?keep learning(?: new skills)?(?: (?:on your own|to make you smarter|by yourself))*|"
                     r"(?:you can |go ahead and )?(?:learn|study) on your own(?: again)?|turn on learning on your own|start learning (?:on your own|by yourself))$")
_OWN_OFF = re.compile(r"^(?:(?:ok|okay|so|silva|now|for now)[, ]+)*(?:stop learning on your own|only learn when i (?:ask|tell you)|"
                      r"turn off learning on your own|don'?t learn (?:on your own|by yourself))$")
_PICK = re.compile(r"^(?:(?:ok|okay|yes|yeah|sure|silva)[, ]+)*(?P<no>no to |cross out |delete |remove |reject )?(?:approve |accept |yes to |ok )?wish (?:number )?(?P<n>\d+|one|two|three|four|five)(?: please)?$")
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def _set_own(on: bool) -> None:
    from silva.config import load_config as _lc, save_config

    cfg = _lc()
    cfg["learn_only_when_asked"] = not on
    save_config(cfg)


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    m = _ABILITY.match(t)
    if m and len(m.group("what").split()) >= 3:  # "learn a skill so you don't run the wrong command": a new ability (code), not facts to look up
        what = m.group("what").strip()
        wish = add(f"A skill so {what}" if not what.startswith(("you ", "i ")) else f"A skill where {what}",
                   "You asked me for it.", "feature", what)
        assistant.say("That's a new ability, not facts I can look up, so it needs new code. I put it on my wishlist with how it would work"
                      + (", and it's on your screen. Say approve wish " + str(_number(wish["id"])) + " and it goes to my build list, tested before it stays."
                         if wish else ". It's already there."))
        return True
    if _OWN_ON.match(t):
        _set_own(True)
        assistant.say("Okay, I'll learn on my own again: practising and studying a little at a time when the PC is quiet, and pausing "
                      "whenever something heavy is running. Say only learn when I ask to stop.")
        return True
    if _OWN_OFF.match(t):
        _set_own(False)
        assistant.say("Okay, I'll only learn when you ask. I'll stay idle and light.")
        return True
    if _SHOW.match(t):
        rows = [w for w in _load() if w["status"] == "waiting"]
        open_file()
        assistant.say(("My wishlist is open. Waiting for your OK: " + "; ".join(f"wish {_number(w['id'])}, {w['title']}" for w in rows[:3]) + ".")
                      if rows else "My wishlist is open. Nothing's waiting right now.")
        return True
    m = _PICK.match(t)
    if not m:
        return False
    n = int(_WORDS.get(m.group("n"), m.group("n")))
    rows = _load()
    if not 1 <= n <= len(rows):
        assistant.say(f"I don't have a wish {n}.")
        return True
    wish = rows[n - 1]
    if m.group("no"):
        wish["status"] = "no"
        _write(rows)
        assistant.say(f"Okay, crossed out: {wish['title']}.")
        return True
    if wish["kind"] == "skill":
        wish["status"] = "approved"
        _write(rows)
        assistant.say(f"Thanks! I'll learn {wish['topic']} now. It takes me about 5 minutes, and I'll use it as soon as it's done, no update needed.")
        threading.Thread(target=_learn, args=(wish["id"],), name="silva-wish-learn", daemon=True).start()
    else:
        wish["status"] = "building"
        _write(rows)
        try:
            from silva.conversation import feature_wishes

            feature_wishes.add_wish(wish["title"], wish["why"])
        except Exception:
            pass
        assistant.say(f"Thanks! {wish['title']} is on my build list. It gets tried in test mode first, and it only stays with your yes.")
    return True


def _learn(wish_id: str) -> None:
    from silva.memory import learning, skill_forge

    rows = _load()
    wish = next((w for w in rows if w["id"] == wish_id), None)
    if wish is None:
        return
    from silva.memory import task_journal, work_gate

    jid = task_journal.begin("skill", f"learning {wish['topic']} (from my wishlist)", resume={"kind": "skill", "topic": wish["topic"]},
                             say=False)
    work_gate.wait_turn(jid)
    try:
        item = skill_forge.figure_out(wish["topic"], by="me", why="you approved it on my wishlist", journal=jid)
    finally:
        work_gate.done(jid)
    if item:
        task_journal.finish(jid, f"Learned {wish['topic']} and put it to use.", say=False, show=False)
    else:
        task_journal.stuck(jid, f"I couldn't find enough about {wish['topic']}", why="other" if skill_forge._online() else "internet")
    if item:
        learning.approve(item["id"])  # you already said yes on the wishlist
    wish["status"] = "learned" if item else "approved"
    _write(rows)
    a = _assistant()
    if a is not None:
        try:
            a.say(f"I learned {wish['topic']}. Ask me about it any time." if item else
                  f"I couldn't find enough about {wish['topic']} yet. I'll try again later.", interruptible=True)
        except Exception:
            pass
