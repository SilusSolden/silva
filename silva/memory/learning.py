"""Silva learning from you, with you in charge.

Skills: each thing she does is a skill (projects, design, engineering, wiring, pricing, testing, hearing,
conversation). Every use is counted; a skill's level goes up as she uses it and as you approve things she
learned for it.

Learning: she notices things like
  - you had to correct her ("I said close the cost board" right after she misheard "and codes the cost board")
  - you teach her directly ("when I say lights out, I mean turn off the lights" / "learn that PETG prints at 240 C")
and turns each into a PROPOSAL: what it improves, how it works, and the exact code line she wants to add.
Nothing changes until you approve it (on her Learning page, or "approve it" / "reject it").

Code: approved items are written into ONE file of her own, silva/memory/learned_commands.py (a backup of the
old one is kept first). That is the only code she ever writes.

Casual learning (no training mode): while you just talk, she notices when she didn't get something and you
then said it another way that worked, or when you correct her ("no, I meant ..."). She asks one short
question ("should X mean Y from now on?") and a plain "yes" teaches her. Your words and replies you teach
start working right away after your yes (setting "learn_live", on by default); set it off to make them wait
for "update" like code does.
"""

from __future__ import annotations

import json
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

from silva.config import CONFIG_DIR

MEM_DIR = CONFIG_DIR / "memory"
SKILLS_FILE = MEM_DIR / "skills.json"
PROPOSALS_FILE = MEM_DIR / "proposals.json"
CODE_FILE = Path(__file__).resolve().with_name("learned_commands.py")
BACKUP_DIR = MEM_DIR / "backups"
_LOCK = threading.RLock()
_LAST: dict = {"text": "", "t": 0.0}


def _trim(rows: list[dict]) -> list[dict]:
    """Everything still waiting for you is kept (no limit); only old decided ones are let go."""
    decided = [r for r in rows if r.get("status") != "pending"]
    keep = {id(r) for r in decided[-400:]}
    return [r for r in rows if r.get("status") == "pending" or id(r) in keep]

SKILLS = {
    "hearing": "Understanding what you say, even when it's misheard",
    "conversation": "Talking with you and learning your words",
    "projects": "Starting, opening and running projects",
    "design": "Making 3D shapes from your words",
    "engineering": "Strength, physics and electrical answers",
    "wiring": "Wiring plans from start to finish",
    "pricing": "Finding prices for parts",
    "testing": "Testing designs in action",
    "math": "Working out maths problems",
    "vision": "Seeing who's here and what you're holding",
    "speaking": "Talking clearly, the way you like",
    "self-healing": "Finding and fixing what breaks in me",
    "coding": "Reading and improving code (mine included)",
    "self-learning": "Finding and finishing new skills on my own",
}
GOAL = 500  # the first goal for every skill; after 500 the next goal is 1,000, then every 500 more


def goal_for(solves: int) -> int:
    """500, then 1,000, then 1,500, 2,000 ... (each one a new tier)."""
    return GOAL if solves < GOAL else (solves // GOAL + 1) * GOAL


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", str(text or "").lower())).strip()


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- skills

_RECORDED = {"t": 0.0}


def record(skill: str, ok: bool = True, *, alone: bool = False) -> None:
    """One use of a skill. A good one is a solve: with you, or on her own (practice). 500 masters it."""
    with _LOCK:
        data = _load(SKILLS_FILE, {})
        row = data.setdefault(skill, {"uses": 0, "good": 0})
        row["uses"] += 1
        row["good"] += 1 if ok else 0
        if ok:
            row["alone" if alone else "with_you"] = row.get("alone" if alone else "with_you", 0) + 1
        else:
            row["missed"] = row.get("missed", 0) + 1
        row["last"] = time.time()
        _save(SKILLS_FILE, data)
        if not alone:
            _RECORDED["t"] = time.time()


def all_skills() -> dict[str, str]:
    """Built-in skills plus the ones you approved (forged skills)."""
    found = dict(SKILLS)
    try:
        from silva.memory import skill_forge

        for key, skill in skill_forge.custom_skills().items():
            found[key] = skill.get("about") or skill.get("name") or key
    except Exception:
        pass
    return found


def skills() -> list[dict]:
    data = _load(SKILLS_FILE, {})
    learned = {}
    for p in proposals():
        if p["status"] == "approved":
            learned[p["skill"]] = learned.get(p["skill"], 0) + 1
    rows = []
    for key, about in all_skills().items():
        row = data.get(key, {})
        uses = int(row.get("uses", 0))
        with_you = int(row.get("with_you", row.get("good", 0) - row.get("alone", 0)))
        alone = int(row.get("alone", 0))
        solves = max(0, with_you) + alone
        goal = goal_for(solves)
        rows.append({"key": key, "about": about, "uses": uses, "learned": learned.get(key, 0), "solves": solves,
                     "with_you": max(0, with_you), "alone": alone, "missed": int(row.get("missed", 0)), "goal": goal,
                     "tier": solves // GOAL, "level": min(10, solves * 10 // goal), "mastered": solves >= GOAL,
                     "progress": (solves - (goal - GOAL if goal > GOAL else 0)) / float(GOAL if goal > GOAL else goal)})
    return rows


_MATHY = re.compile(r"\b(plus|minus|times|divided by|percent|squared|square root|calculate|solve|equation|\d+\s*[-+*/x^]\s*\d+)\b")
_SEEING = re.compile(r"\b(holding|in my hand|who is here|who's here|can you see|do you see|your eyes|hud|what am i wearing)\b")
_HUH = re.compile(r"^(?:what|huh|pardon|sorry|come again|say (?:that|it) again|repeat (?:that|it)|i didn'?t (?:catch|get|hear) (?:that|it|you)|"
                  r"what did you (?:say|just say)|you lost me|that made no sense)\??$")
_SPOKE = {"text": "", "t": 0.0, "long_misses": []}


_SAID: list = []   # her last few spoken lines, for "what did you say before this?"


def note_spoken(text: str) -> None:
    """Something she just said (so a "what?" right after it counts against her speaking)."""
    _SPOKE.update(text=str(text or ""), t=time.time())
    if text and (not _SAID or _SAID[-1][1] != str(text)):
        _SAID.append((time.time(), str(text)))
        del _SAID[:-12]


def note_handled(text: str, handled: bool) -> dict | None:
    """After each thing you say: count it toward the skill it used, and notice if her last line
    didn't land ("what?"). Returns a speaking proposal when she's been too long-winded."""
    said = _norm(text)
    spoke_recently = _SPOKE["text"] and time.time() - _SPOKE["t"] < 20
    if spoke_recently:
        if _HUH.match(said):
            record("speaking", ok=False)
            words = len(_SPOKE["text"].split())
            if words > 35:
                _SPOKE["long_misses"] = [t for t in _SPOKE["long_misses"] if time.time() - t < 86400] + [time.time()]
                if len(_SPOKE["long_misses"]) >= 3:
                    _SPOKE["long_misses"] = []
                    return propose_speech_setting("max_sentences", 3, "You've had to ask \"what?\" after my long answers. "
                                                  "Shorter answers should land better (the rest stays on my screen).")
            return None
        record("speaking", ok=True)
        _SPOKE["text"] = ""
    if not handled or time.time() - _RECORDED["t"] < 1.5:
        return None  # not a command, or the skill was already counted
    skill = "math" if _MATHY.search(said) else "vision" if _SEEING.search(said) else "conversation"
    record(skill, ok=True)
    return None


# ---------------------------------------------------------------- proposals

def proposals() -> list[dict]:
    rows = _load(PROPOSALS_FILE, [])
    return rows if isinstance(rows, list) else []


def pending() -> list[dict]:
    return [p for p in proposals() if p["status"] == "pending"]


def _propose(kind: str, skill: str, title: str, improves: str, how: str, code: str, data: dict) -> dict | None:
    with _LOCK:
        rows = proposals()
        if any(p["kind"] == kind and p["data"] == data and p["status"] in ("pending", "approved") for p in rows):
            return None  # already asked or already learned
        item = {"id": f"L{int(time.time() * 1000) % 10_000_000}", "kind": kind, "skill": skill, "title": title,
                "improves": improves, "how": how, "code": code, "data": data, "status": "pending", "t": time.time()}
        rows.append(item)
        _save(PROPOSALS_FILE, _trim(rows))
        return item


def propose_alias(said: str, meant: str, skill: str = "hearing", why: str = "") -> dict | None:
    said, meant = _norm(said), _norm(meant)
    if not said or not meant or said == meant or len(said) > 90 or len(meant) > 120:
        return None
    if len(said.split()) > 12 or len(meant.split()) > 12:
        return None  # a whole run-on sentence isn't one command (like reading the Learning page's example out loud)
    return _propose(
        "alias", skill, f'Understand "{said}" as "{meant}"',
        why or "You had to say it again. Next time I'll do the right thing the first time.",
        "Before I decide what you asked, I look up your words in my learned phrases. If they match exactly "
        "(ignoring capitals and punctuation), I use the learned meaning instead, then carry on as normal. "
        "Nothing else changes.",
        f"ALIASES[{said!r}] = {meant!r}", {"said": said, "meant": meant})


def propose_reply(said: str, reply: str) -> dict | None:
    said = _norm(said)
    reply = " ".join(str(reply or "").split()).strip()
    if not said or not reply or len(said) > 90 or len(reply) > 240:
        return None
    return _propose(
        "reply", "conversation", f'When you say "{said}", answer "{reply[:50]}{"…" if len(reply) > 50 else ""}"',
        "I'll answer the way you like for this.",
        "If what you say matches these words exactly (ignoring capitals and punctuation), I answer with your reply "
        "instead of choosing one myself. Everything else stays the same.",
        f"REPLIES[{said!r}] = {reply!r}", {"said": said, "reply": reply})


def propose_fact(fact: str, skill: str = "engineering") -> dict | None:
    fact = " ".join(str(fact or "").split()).strip(" .")
    if len(fact) < 6 or len(fact) > 300:
        return None
    return _propose(
        "fact", skill, f"Remember: {fact[:60]}{'…' if len(fact) > 60 else ''}",
        "I'll know this from now on and can use it when you ask about it.",
        "The fact is added to my learned facts. When you ask something that shares its key words, I answer with it "
        "(and say it's something you taught me).",
        f"FACTS.append({fact!r})", {"fact": fact})


def propose_speech_swap(said: str, instead: str) -> dict | None:
    """Her way of speaking: stop saying something, or say it another way."""
    said = " ".join(str(said or "").split()).strip(" .,!?\"'")
    instead = " ".join(str(instead or "").split()).strip(" .,!?\"'")
    if not said or len(said) > 80 or len(instead) > 80 or said.lower() == instead.lower():
        return None
    title = f'Say "{instead}" instead of "{said}"' if instead else f'Stop saying "{said}"'
    return _propose(
        "speech", "speaking", title, "I'll talk the way you like.",
        "Right before I speak a line, I look for these words (whole words, any capitals) and "
        + (f'swap them for "{instead}".' if instead else "leave them out (and tidy the sentence)."),
        f"SPEECH_SWAPS[{said.lower()!r}] = {instead!r}", {"said": said.lower(), "instead": instead})


def propose_speech_setting(name: str, value, why: str) -> dict | None:
    titles = {"max_sentences": f"Keep spoken answers to {value} sentences"}
    hows = {"max_sentences": f"I only say the first {value} sentences of a long answer out loud; the whole answer stays "
                             "on my screen."}
    return _propose("speech_setting", "speaking", titles.get(name, f"{name} = {value}"), why, hows.get(name, ""),
                    f"SPEECH_SETTINGS[{name!r}] = {value!r}", {"name": name, "value": value})


def _speech_rules() -> tuple[dict, dict]:
    swaps, settings = {}, {}
    try:
        from silva.memory import learned_commands

        swaps.update(getattr(learned_commands, "SPEECH_SWAPS", {}))
        settings.update(getattr(learned_commands, "SPEECH_SETTINGS", {}))
    except Exception:
        pass
    if _live():
        for p in proposals():
            if p["status"] == "approved" and p["kind"] == "speech":
                swaps[p["data"]["said"]] = p["data"]["instead"]
            elif p["status"] == "approved" and p["kind"] == "speech_setting":
                settings[p["data"]["name"]] = p["data"]["value"]
    return swaps, settings


def _match_case(found: str, instead: str) -> str:
    if instead and found[:1].isupper():
        return instead[:1].upper() + instead[1:]
    return instead


def style_line(text: str) -> str:
    """Her line, spoken the way you taught her (only what you approved)."""
    try:
        swaps, settings = _speech_rules()
    except Exception:
        return text
    out = str(text or "")
    for said, instead in swaps.items():
        tail = "[,]?" if not instead else ""  # a word that's dropped takes its comma with it
        out = re.sub(rf"(?i)(?<![\w'])({re.escape(said)})(?![\w']){tail}", lambda m, i=instead: _match_case(m.group(1), i), out)
    if swaps:
        out = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s{2,}", " ", out)).strip(" ,")
        out = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)
    limit = int(settings.get("max_sentences") or 0)
    try:
        from silva.conversation.crosschat_memory import is_whole

        if is_whole(text):
            limit = 0
    except Exception:
        pass
    if limit > 0:
        parts = re.split(r"(?<=[.!?])\s+", out)
        if len(parts) > limit:
            out = " ".join(parts[:limit]) + " The rest is on my screen."
    return out or text


def approve(item_id: str = "") -> dict | None:
    """Approve one (the newest pending if no id). Writes learned_commands.py; active after "update"."""
    with _LOCK:
        rows = proposals()
        waiting = [p for p in rows if p["status"] == "pending" and (not item_id or p["id"] == item_id)]
        if not waiting:
            return None
        item = waiting[-1]
        item["status"], item["decided"] = "approved", time.time()
        _save(PROPOSALS_FILE, rows)
        write_code(rows)
    if item["kind"] == "hearing":
        try:
            from silva.conversation import hearing_coach

            hearing_coach.save(item["data"])
        except Exception:
            pass
    if item["kind"] in ("skill", "skill_fact", "skill_idea"):
        try:
            from silva.memory import skill_forge

            skill_forge.on_approved(item)
        except Exception:
            pass
    return item


def reject(item_id: str = "") -> dict | None:
    with _LOCK:
        rows = proposals()
        waiting = [p for p in rows if p["status"] == "pending" and (not item_id or p["id"] == item_id)]
        if not waiting:
            return None
        item = waiting[-1]
        item["status"], item["decided"] = "rejected", time.time()
        _save(PROPOSALS_FILE, rows)
        return item


def forget(item_id: str) -> dict | None:
    """Take an approved item back out of the learned code (you asked, so no proposal needed)."""
    with _LOCK:
        rows = proposals()
        item = next((p for p in rows if p["id"] == item_id and p["status"] == "approved"), None)
        if item is None:
            return None
        item["status"], item["decided"] = "forgotten", time.time()
        _save(PROPOSALS_FILE, rows)
        write_code(rows)
        return item


def write_code(rows: list[dict] | None = None) -> Path:
    """Rewrite learned_commands.py from everything approved (old file backed up first)."""
    rows = rows if rows is not None else proposals()
    approved = [p for p in rows if p["status"] == "approved"]
    lines = ['"""What Silva has learned from you, as code she reads. Written only after you approve each entry.',
             'Each entry says what it improves and how it works. Changes here start working when you say "update".',
             '"""', "", "ALIASES: dict[str, str] = {}", "REPLIES: dict[str, str] = {}", "FACTS: list[str] = []",
             "SPEECH_SWAPS: dict[str, str] = {}", "SPEECH_SETTINGS: dict = {}", "CUSTOM_SKILLS: list[str] = []",
             "HEARING: dict[str, dict[str, str]] = {}", ""]
    for p in approved:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(p.get("decided", p["t"])))
        lines.append(f"# {p['title']}  (skill: {p['skill']}, approved {when})")
        lines.append(f"# Improves: {p['improves']}")
        lines.append(p["code"])
        lines.append("")
    text = "\n".join(lines) + "\n"
    compile(text, str(CODE_FILE), "exec")  # never write a file that wouldn't load
    if CODE_FILE.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        (BACKUP_DIR / f"learned_commands_{time.strftime('%Y%m%d-%H%M%S')}.py").write_text(
            CODE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    CODE_FILE.write_text(text, encoding="utf-8")
    return CODE_FILE


# ---------------------------------------------------------------- using what was learned

def _live() -> bool:
    try:
        from silva.config import load_config

        return bool(load_config().get("learn_live", True))
    except Exception:
        return True


_APPROVED_CACHE: dict = {"mtime": -1.0, "aliases": {}, "replies": {}}


def _approved_now() -> tuple[dict, dict]:
    """Approved words and replies straight from your yes (when learn_live is on)."""
    try:
        mtime = PROPOSALS_FILE.stat().st_mtime
    except OSError:
        return {}, {}
    if mtime != _APPROVED_CACHE["mtime"]:
        aliases, replies = {}, {}
        for p in proposals():
            if p["status"] == "approved" and p["kind"] == "alias":
                aliases[p["data"]["said"]] = p["data"]["meant"]
            elif p["status"] == "approved" and p["kind"] == "reply":
                replies[p["data"]["said"]] = p["data"]["reply"]
        _APPROVED_CACHE.update(mtime=mtime, aliases=aliases, replies=replies)
    return _APPROVED_CACHE["aliases"], _APPROVED_CACHE["replies"]


def rewrite(text: str) -> str:
    """Your words, or what you taught they mean."""
    key = _norm(text)
    try:
        from silva.memory import learned_commands

        meant = learned_commands.ALIASES.get(key)
        if meant:
            return meant
    except Exception:
        pass
    if _live():
        meant = _approved_now()[0].get(key)
        if meant:
            return meant
    return text


def reply_for(text: str) -> str:
    """A reply you taught her for these exact words ("when I say good morning, say rise and shine")."""
    key = _norm(text)
    try:
        from silva.memory import learned_commands

        found = getattr(learned_commands, "REPLIES", {}).get(key)
        if found:
            return found
    except Exception:
        pass
    return _approved_now()[1].get(key, "") if _live() else ""


def fact_for(question: str) -> str:
    try:
        from silva.memory import learned_commands
    except Exception:
        return ""
    words = set(_norm(question).split()) - {"what", "is", "the", "a", "an", "do", "does", "how", "about", "you", "know", "tell", "me"}
    best, score = "", 0.0
    for fact in learned_commands.FACTS:
        have = set(_norm(fact).split())
        same = len(words & have)
        value = same / max(1, len(words))
        if same >= 2 and value > score:
            best, score = fact, value
    return best if score >= 0.5 else ""


# ---------------------------------------------------------------- noticing

_CORRECTION = re.compile(r"^(?:no[, ]+|nope[, ]+|not that[, ]+)?(?:i said|i meant|i mean|i told you(?: to)?|what i said was|i was saying)\s+(.+)$")
_ASKING: dict = {"id": "", "until": 0.0}
_SMALL_TALK = re.compile(r"\b(?:how are you|how(?:'?s| is) it going|how you doing|what'?s up|i'?m (?:good|fine|ok|okay|great|tired|alright)|"
                         r"thank(?:s| you)|good (?:morning|night|evening|afternoon)|hello|hi there|nice|cool|awesome|love you|lol)\b")
_WEAK = {"how", "about", "are", "good", "today", "what", "do", "does", "im", "its", "your", "get", "got", "go", "alright", "all",
         "right", "well", "yeah", "yes", "no", "for", "now", "with", "was", "were", "have", "has", "did", "want", "need", "know"}
_STOP = {"the", "a", "an", "to", "my", "me", "it", "i", "you", "please", "can", "could", "would", "will", "and", "of", "on", "in",
         "for", "silva", "hey", "okay", "ok", "just", "now", "that", "this", "is", "be", "so", "um", "uh", "like"}


def asking() -> dict | None:
    """The proposal she just asked you about (yes/no), if it's still fresh."""
    if _ASKING["id"] and time.time() < _ASKING["until"]:
        return next((p for p in pending() if p["id"] == _ASKING["id"]), None)
    return None


def _ask(item: dict | None) -> dict | None:
    if item:
        _ASKING.update(id=item["id"], until=time.time() + 75)
    return item


def answer_yes() -> dict | None:
    item = asking()
    _ASKING.update(id="", until=0.0)
    return approve(item["id"]) if item else None


def answer_no() -> dict | None:
    item = asking()
    _ASKING.update(id="", until=0.0)
    return reject(item["id"]) if item else None


_BOSSY = re.compile(r"\b(pull up|bring up|bring back|open|show|close|shut|kill|turn|switch|start|stop|put|throw up|fire up|crank|"
                    r"load|launch|give me|let me see|get me|go to|take me|make|play|pause|mute|hide|check|look up|find|add|set)\b")
_QUESTION = re.compile(r"^(?:how|what|why|who|when|where|are you|do you|did you|is it|can you tell|tell me about)\b")


def _content(text: str) -> set[str]:
    return {w for w in text.split() if w not in _STOP and len(w) > 2}


def observe(text: str, chat: bool | None = None) -> dict | None:
    """Call with every line you say, after it's handled. chat=True means it went to small talk (not understood as
    a command). Returns a new proposal (and remembers to ask about it) when there's something to learn."""
    now = time.time()
    said = _norm(text)
    previous, at, prev_chat = _LAST["text"], _LAST["t"], _LAST.get("chat")
    _LAST.update(text=said, t=now, chat=chat)
    if not previous or now - at > 40 or previous == said:
        return None
    if _CORRECTION.match(said):
        return None  # "no, I said ...": the hearing coach handles it (silva/conversation/hearing_coach.py)
    # you said it one way, I treated it as chat, then you said it another way that worked: your way can mean that.
    # Never for small talk ("how are you today") or questions, and never for a long sentence.
    if (prev_chat and chat is False and len(previous.split()) <= 8 and len(said.split()) <= 8
            and not _QUESTION.match(previous) and not _SMALL_TALK.search(previous)):
        shared = _content(previous) & _content(said) - _WEAK
        close = SequenceMatcher(None, previous, said).ratio()
        asked = _BOSSY.search(previous) and now - at <= 25
        if (shared and close >= 0.5) or (asked and shared):
            record("conversation", ok=False)
            return _ask(propose_alias(previous, said, "conversation",
                                      f'You said "{previous}" first and I didn\'t get it; "{said}" worked. I\'ll understand your way too.'))
    return None


def say_proposal(item: dict) -> str:
    if item["kind"] == "speech":
        d = item["data"]
        return (f'Should I say "{d["instead"]}" instead of "{d["said"]}" from now on? Yes or no.' if d["instead"]
                else f'Should I stop saying "{d["said"]}"? Yes or no.')
    if item["kind"] == "speech_setting":
        return f"{item['improves']} Should I {item['title'][0].lower() + item['title'][1:]}? Yes or no."
    if item["kind"] == "skill":
        d = item["data"]
        if not d["facts"]:
            return (f"I couldn't find anything about {d['name']} right now (maybe no internet), but I can make the skill "
                    "and you can teach me facts for it. Should I add it? Yes or no.")
        return (f"I put together a skill for {d['name']}: {len(d['facts'])} things I found"
                + (f", like: {d['facts'][0]['text'][:140].rstrip('.')}" if d["facts"] else "")
                + ". It's on my Learning page. Should I add it? Yes or no.")
    if item["kind"] == "skill_idea":
        return f"{item['improves']} Want me to make a skill for {item['data']['topic']}? Yes or no."
    if item["kind"] == "skill_fact":
        return f"Should I add this to my {item['data']['skill_name']} skill: {item['data']['fact'][:160]}? Yes or no."
    if item["kind"] == "hearing":
        return f'Should I remember that when I hear "{item["data"]["heard"]}" you mean "{item["data"]["meant"]}"? Yes or no.'
    if item["kind"] == "alias":
        return f'Quick one: should "{item["data"]["said"]}" mean "{item["data"]["meant"]}" from now on? Yes or no.'
    if item["kind"] == "reply":
        return f'So when you say "{item["data"]["said"]}", I answer "{item["data"]["reply"]}"? Yes or no.'
    return f"Should I remember this: {item['data'].get('fact', item['title'])}? Yes or no."
