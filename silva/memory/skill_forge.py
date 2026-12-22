"""Forging skills: Silva makes new skills with you, and practises her skills on her own.

Every skill (the built-in ones and the ones you add) works toward 500 solves:
  - with you:  each time she does it right for you (no "no, I meant ..." or "what?" after it)
  - on her own: practice she can check herself, a little at a time in the background:
        math         makes up a problem, solves it her normal way, checks the answer exactly
        engineering  Ohm's law and battery questions, checked against the formula
        hearing      re-checks that every phrase you taught her still means what you said
        your skills  quizzes herself on the facts the skill holds (can she find the right one?)
At 500 a skill is mastered. The Learning page shows each one as x / 500.

Learning on her own (setting "skill_auto", on by default):
  She picks topics herself and makes KNOWLEDGE skills without asking: things you asked her and she
  couldn't answer (the second time), things your projects need (a catapult project -> catapults), and
  deeper looks at skills she already has. A knowledge skill is only facts with where they came from:
  it never changes her code or settings, so it can't break anything. No limit on how many: she studies
  every few minutes (setting "skill_study_seconds", 180) whenever the PC is quiet and online, asleep or
  awake. When nothing is waiting she works down her study list: every kind of code, then everyday basics,
  and she keeps a skill about her own code (what each part of her does). Code changes she thinks of
  while studying her own code are tested on a copy of her and still wait for your yes. She tells you what she added, it's on the Learning page, and
  "forget the welding skill" / "that's wrong" (right after she used a fact) takes it back out.
  You can still hand her one: "figure out welding yourself" / "make a skill for welding".

Older flow (still used when she offers something that isn't plain knowledge):
  - you ask:   "make a skill for guitar chords", "learn about solar panels", "add a skill called welding"
               She looks it up (what she already knows first, then Wikipedia and a web skim when online),
               writes the skill (what it's for, the facts she found and where from, the words that call it)
               and asks you. Only your yes adds it.
  - she asks:  if you ask about the same topic three times and she can't answer, she offers to make a skill.
  - you add:   "add to my guitar chords skill: a G chord uses three fingers" (also needs your yes)

Practice is tiny and polite: one question every couple of minutes at most, only when the PC isn't busy,
never during a fullscreen game. Setting "skill_practice" (true/false), "skill_practice_per_hour" (20).
"""

from __future__ import annotations

import random
import re
import threading
import time

from silva.config import load_config
from silva.memory import learning

CUSTOM_FILE = learning.MEM_DIR / "custom_skills.json"
PRACTICE_FILE = learning.MEM_DIR / "practice.json"
CURIOUS_FILE = learning.MEM_DIR / "curious.json"
_STATE: dict = {"thread": None, "assistant": None, "done_this_hour": [], "pause_until": 0.0, "last_study": 0.0,
                "tell": [], "last_answer": None}
STUDY_FILE = learning.MEM_DIR / "self_study.json"   # topics waiting, and what she added on her own (per day)
_STOP = {"what", "is", "are", "the", "a", "an", "of", "to", "do", "does", "how", "why", "about", "you", "know", "tell", "me",
         "can", "could", "and", "for", "in", "on", "with", "it", "this", "that", "my", "i", "your", "explain", "learn", "skill",
         "make", "new", "add", "called", "some", "more", "please", "silva", "work", "works", "use", "used", "which", "who"}


# ------------------------------------------------------------------ the skills you approved
def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:40] or "skill"


def custom_skills(approved_only: bool = True) -> dict:
    data = learning._load(CUSTOM_FILE, {})
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if not approved_only or v.get("status") == "approved"}


def _save_custom(data: dict) -> None:
    learning._save(CUSTOM_FILE, data)


def _words(text: str) -> set[str]:
    return {w for w in learning._norm(text).split() if w not in _STOP and len(w) > 2}


def find_skill(name: str) -> tuple[str, dict] | None:
    want = _words(name)
    best, score = None, 0.0
    for key, skill in custom_skills().items():
        have = _words(skill["name"]) | set(skill.get("words") or [])
        same = len(want & have) / max(1, len(want))
        if same > score:
            best, score = (key, skill), same
    return best if score >= 0.5 else None


# ------------------------------------------------------------------ looking a topic up
def research(topic: str, limit: int = 20) -> list[dict]:
    """What she can find about a topic: what she already knows first, then Wikipedia and a web skim."""
    found: list[dict] = []
    words = _words(topic)
    try:
        from silva.memory import learned_commands

        for fact in getattr(learned_commands, "FACTS", []):
            if len(words & _words(fact)) >= max(1, len(words) // 2):
                found.append({"text": fact, "source": "something you taught me"})
    except Exception:
        pass
    try:
        from silva.knowledge import answers

        known = answers.answer(topic)
        if known and "don't know" not in known.lower():
            found.append({"text": known, "source": "my engineering knowledge"})
    except Exception:
        pass
    try:
        from silva.commands import wikipedia

        title = wikipedia._search_title(topic)
        text = wikipedia._fetch_summary(title) if title else ""
        if not text and title:
            text = wikipedia._fetch_article(title)[:2500]
        for sentence in re.split(r"(?<=[.!?])\s+", text or ""):
            sentence = sentence.strip()
            if 30 <= len(sentence) <= 260:
                found.append({"text": sentence, "source": f"Wikipedia: {title}"})
            if len(found) >= limit:
                break
    except Exception:
        pass
    if len(found) < 3:
        try:
            from silva.commands.wikipedia import search_snippets

            for item in search_snippets(topic, max_results=4):
                snippet = re.sub(r"\s+", " ", str(item.get("snippet") or "")).strip()
                if 30 <= len(snippet) <= 300:
                    found.append({"text": snippet, "source": str(item.get("title") or "the web")[:60]})
        except Exception:
            pass
    seen, out = set(), []
    for item in found:
        key = learning._norm(item["text"])[:80]
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out[:limit]


def forge(topic: str, *, by: str = "you") -> dict | None:
    """Write a new skill and put it up for your approval. None if it already exists or nothing was found."""
    name = " ".join(str(topic or "").split()).strip(" .?!")[:60]
    if not name or find_skill(name):
        return None
    facts = research(name)
    words = sorted(_words(name) | {w for f in facts[:3] for w in list(_words(f["text"]))[:2]})[:12]
    key = slug(name)
    item = learning._propose(
        "skill", key, f"New skill: {name}",
        f"I'll be able to answer questions about {name}" + (" (you asked for it)." if by == "you" else
                                                             " (you've asked me about it a few times)."),
        f"A skill holds what I found ({len(facts)} facts, each with where it came from) and the words that call it. "
        "When you ask about it, I answer from these facts. I practise them on my own, and every answer counts "
        "toward 500 solves.",
        f"CUSTOM_SKILLS.append({key!r})", {"key": key, "name": name, "facts": facts, "words": words, "by": by})
    return item


def on_approved(item: dict) -> None:
    """Your yes: the skill (or the fact, or the go-ahead to make one) goes in."""
    data = learning._load(CUSTOM_FILE, {})
    if item["kind"] == "skill":
        d = item["data"]
        _apply_skill(d["name"], d["facts"], by=d.get("by", "you"))
        return
    elif item["kind"] == "skill_fact":
        d = item["data"]
        if d["skill"] in data:
            data[d["skill"]].setdefault("facts", []).append({"text": d["fact"], "source": "you"})
            data[d["skill"]]["words"] = sorted(set(data[d["skill"]].get("words") or []) | _words(d["fact"]))
            _save_custom(data)
    elif item["kind"] == "skill_idea":
        threading.Thread(target=_forge_and_ask, args=(item["data"]["topic"], "me"), daemon=True).start()


def _forge_and_ask(topic: str, by: str) -> None:
    item = forge(topic, by=by)
    assistant = _STATE.get("assistant")
    if item and assistant is not None:
        learning._ask(item)
        try:
            assistant.say(learning.say_proposal(item), interruptible=True)
        except Exception:
            pass


# ------------------------------------------------------------------ skills she adds herself (knowledge only)
_BAD_FACT = re.compile(r"https?://|www\.|cookie|subscribe|click here|sign up|\bad\b|copyright|all rights reserved", re.I)


def _clean_facts(facts: list[dict]) -> list[dict]:
    """Only plain sentences: no links, adverts or page junk."""
    out, seen = [], set()
    for item in facts:
        text = " ".join(str(item.get("text") or "").split())
        key = learning._norm(text)[:80]
        if 25 <= len(text) <= 300 and not _BAD_FACT.search(text) and key not in seen:
            seen.add(key)
            out.append({"text": text, "source": str(item.get("source") or "")[:80]})
    return out


_CODE_TOPICS = re.compile(r"\b(code|coding|program|programming|language|python|javascript|typescript|html|css|sql|c\+\+|c#|java|"
                          r"rust|go|bash|powershell|lua|kotlin|swift|php|ruby|arduino|git|regular expressions|json|algorithm|"
                          r"data structure|debugg|software|object-oriented|script)", re.I)
_SELF_TOPICS = re.compile(r"\b(camera|webcam|facecam|elgato|microphone|mic|beacn|fifine|my own code|silva|kokoro|whisper|silero|"
                          r"mediapipe|yolo|ollama|speech recognition|text to speech)", re.I)
_TALK_TOPICS = re.compile(r"\b(grammar|public speaking|conversation|vocabulary|pronunciation|english|communication)", re.I)


def explain(name: str, facts: list[dict]) -> tuple[str, str]:
    """For the approval queue: what the skill is, how it works, and whether it makes her better."""
    what = facts[0]["text"] if facts else f"Knowing about {name}."
    if _CODE_TOPICS.search(name):
        better = "Yes: it helps me read, write and fix code, including my own."
    elif _SELF_TOPICS.search(name):
        better = "Yes: it's about one of my own parts, so I can use it better."
    elif _TALK_TOPICS.search(name):
        better = "Yes: it can help the way I talk and understand you."
    else:
        better = "Not directly: it doesn't change how I work, it means I can answer you and help with it."
    sources = sorted({f.get("source", "") for f in facts if f.get("source")})
    how = (f"{len(facts)} fact{'s' if len(facts) != 1 else ''} from {', '.join(sources[:3]) or 'what I know'}. When you ask about {name} I answer from "
           f"them, and I practise them on my own. Makes me better? {better}")
    return f"What it is: {what}", how


def _apply_skill(name: str, facts: list[dict], *, by: str) -> dict | None:
    """Put a knowledge skill in (after your yes, or your own fact)."""
    name = " ".join(str(name or "").split()).strip(" .?!")[:80]
    facts = _clean_facts(facts)
    if not name or not facts:
        return None
    data = learning._load(CUSTOM_FILE, {})
    key = slug(name)
    old = data.get(key, {})
    merged = _clean_facts((old.get("facts") or []) + facts)
    data[key] = {"name": old.get("name") or name, "about": f"Knowing about {name}" + ("" if by == "you" else " (self-taught)"),
                 "facts": merged, "words": sorted(_words(name) | {w for f in merged[:6] for w in list(_words(f["text"]))[:2]}),
                 "status": "approved", "made": old.get("made") or time.time(), "by": old.get("by") or by,
                 "checked": time.time()}
    _save_custom(data)
    return {"key": key, **data[key], "new_facts": len(merged) - len(old.get("facts") or [])}


add_skill = _apply_skill  # (older name)


def queue_skill(name: str, facts: list[dict], *, by: str, why: str = "") -> dict | None:
    """A finished skill goes into the line on the Learning page and waits for your yes. If one for the same
    topic is already waiting, the new facts join it. Facts she already has don't count twice."""
    name = " ".join(str(name or "").split()).strip(" .?!")[:80]
    key = slug(name)
    have = {learning._norm(f["text"])[:80] for f in (custom_skills().get(key, {}).get("facts") or [])}
    facts = [f for f in _clean_facts(facts) if learning._norm(f["text"])[:80] not in have]
    if not name or not facts:
        return None
    with learning._LOCK:
        rows = learning.proposals()
        waiting = next((p for p in rows if p["status"] == "pending" and p["kind"] == "skill" and p["data"].get("key") == key), None)
        if waiting is not None:
            waiting["data"]["facts"] = _clean_facts(waiting["data"]["facts"] + facts)
            waiting["improves"], waiting["how"] = explain(name, waiting["data"]["facts"])
            learning._save(learning.PROPOSALS_FILE, rows)
            return waiting
    grow = key in custom_skills()
    improves, how = explain(name, facts)
    words = sorted(_words(name) | {w for f in facts[:6] for w in list(_words(f["text"]))[:2]})
    return learning._propose(
        "skill", key, (f"Grow skill: {name} (+{len(facts)})" if grow else f"New skill: {name}") + (f" · {why}" if why else ""),
        improves, how, f"CUSTOM_SKILLS.append({key!r})",
        {"key": key, "name": name, "facts": facts, "words": words, "by": by, "t": time.time()})


def figure_out(topic: str, *, by: str = "you", why: str = "", journal: str = "") -> dict | None:
    """Look a topic up from a few angles, then put the finished skill in the approval line.
    journal: her task-journal entry, so every look-up is written down as a step."""
    name = re.sub(r"^(?:the|a|an|some|about|how to) ", "", " ".join(str(topic or "").split()).strip(" .?!"))[:80]
    if len(name) < 3:
        return None
    from silva.memory import activity

    reason = why or ("you asked me to" if by == "you" else "it's on my study list")
    with activity.working(name, "information gathering", reason):
        started = time.time()

        def note(text: str) -> None:
            if journal:
                from silva.memory import task_journal

                task_journal.step(journal, text)

        facts = research(name, limit=20)
        sources = sorted({f.get("source", "") for f in facts if f.get("source")})[:3]
        note(f"Looked up {name}: {len(facts)} facts" + (f" from {', '.join(sources)}" if sources else "") + ".")
        for angle in (f"how {name} works", f"{name} basics", f"{name} features", f"{name} safety", f"{name} tips"):
            if time.time() - started > float(load_config().get("skill_learn_seconds", 300)):
                note("Stopped looking after 5 minutes (I keep improving it later).")
                break  # five minutes per skill: she keeps improving it later instead
            more = research(angle, limit=8)
            facts += more
            note(f'Looked at "{angle}": {len(more)} more facts.')
        item = queue_skill(name, facts, by=by, why=why)
        if item:
            note(f"Cleaned out adverts and repeats, and put the {name} skill ({len(item['data']['facts'])} facts) in line for your OK.")
        return item


def forget_skill(name: str) -> str:
    found = find_skill(name)
    if not found:
        return ""
    data = learning._load(CUSTOM_FILE, {})
    data.pop(found[0], None)
    _save_custom(data)
    return found[1]["name"]


def add_fact_now(skill_name: str, fact: str) -> str:
    found = find_skill(skill_name)
    if not found:
        return ""
    added = _apply_skill(found[1]["name"], [{"text": fact, "source": "you"}], by="you")  # your own fact: no queue
    return found[1]["name"] if added else ""


def drop_last_answer() -> str:
    """You said "that's wrong" right after she answered from a skill: that fact goes."""
    last = _STATE.get("last_answer")
    if not last or time.time() - last["t"] > 60:
        return ""
    data = learning._load(CUSTOM_FILE, {})
    skill = data.get(last["skill"])
    if not skill:
        return ""
    skill["facts"] = [f for f in skill.get("facts") or [] if f["text"] != last["fact"]]
    _save_custom(data)
    learning.record(last["skill"], ok=False)
    _STATE["last_answer"] = None
    return skill["name"]


def _study() -> dict:
    data = learning._load(STUDY_FILE, {})
    return data if isinstance(data, dict) else {}


def queue_topic(topic: str, why: str) -> bool:
    data = _study()
    waiting = data.setdefault("waiting", [])
    if not any(learning._norm(w["topic"]) == learning._norm(topic) for w in waiting) and not find_skill(topic):
        waiting.append({"topic": topic, "why": why, "t": time.time()})
        data["waiting"] = waiting[-20:]
        learning._save(STUDY_FILE, data)
        return True
    return False


def _project_topics() -> list[str]:
    try:
        from silva.projects import store

        names = []
        for project in store.all_projects()[:12]:
            name = re.sub(r"^(?:build(?:ing)?|make|making) (?:a |an |the )?", "", str(project.get("name") or "").lower()).strip()
            if name and not find_skill(name):
                names.append(name)
        return names
    except Exception:
        return []


# what she works through when nothing else is waiting: all kinds of code, then everyday basics
CURRICULUM = (
    "Python programming", "JavaScript", "TypeScript", "HTML", "CSS", "SQL", "C programming language", "C++", "C#",
    "Java programming language", "Rust programming language", "Go programming language", "Bash shell scripting",
    "PowerShell", "Lua programming language", "Kotlin", "Swift programming language", "PHP", "Ruby programming language",
    "Arduino", "Git version control", "regular expressions", "JSON", "algorithms", "data structures", "debugging",
    "software testing", "object-oriented programming", "Windows troubleshooting", "computer hardware", "PC building",
    "home networking", "electronics", "soldering", "3D printing", "mechanical engineering", "physics", "basic chemistry",
    "geometry", "statistics", "first aid", "cooking basics", "personal finance", "English grammar", "public speaking",
)


_FORGOTTEN_FILES = {"coop_handler.py", "game_lessons.py"}


def _own_code_facts() -> list[dict]:
    """What each of her own files is for (the first line of its description), from her own code: no internet."""
    root = learning.MEM_DIR.parent  # ~/.silva; her code lives next to this file instead
    from pathlib import Path

    pkg = Path(__file__).resolve().parents[1]
    facts = []
    for path in sorted(pkg.rglob("*.py")):
        if "__pycache__" in path.parts or path.name == "__init__.py" or path.name in _FORGOTTEN_FILES or "factorio" in path.name:
            continue  # removed features (the old game bridge): never part of who she is
        try:
            import ast

            doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
        except Exception:
            continue
        line = doc.strip().splitlines()[0] if doc.strip() else ""
        if len(line) >= 12 and "factorio" not in line.lower():
            rel = path.relative_to(pkg.parent).as_posix()
            facts.append({"text": f"{rel} ({path.stem.replace('_', ' ')}): {line}"[:300], "source": "my own code"})
    del root
    return facts


def study_own_code() -> dict | None:
    """What each part of her does, from her own code, queued like any skill (only new parts after the first time)."""
    data = _study()
    if time.time() - float(data.get("own_code_at", 0)) < 86400:
        return None
    data["own_code_at"] = time.time()
    learning._save(STUDY_FILE, data)
    from silva.memory import activity

    with activity.working("my own code", "self-review", "so I know what each part of me does"):
        return queue_skill("my own code", _own_code_facts(), by="me", why="so I know what each part of me does")


def review_my_code() -> dict | None:
    """Look at one small piece of her own code with the local coding model. If it finds a real bug and
    the fix passes her tests on a copy of herself, it waits on the Learning page for your yes."""
    import ast
    from pathlib import Path

    from silva.memory import self_heal

    cfg = load_config()
    if not cfg.get("self_review", True):
        return None
    data = _study()
    pkg = Path(__file__).resolve().parents[1]
    files = [p for p in sorted(pkg.rglob("*.py")) if "__pycache__" not in p.parts and p.stat().st_size < 120_000
             and p.parent.name not in ("tests",) and p.name not in ("learned_commands.py",)]
    if not files:
        return None
    index = int(data.get("review_next", 0)) % len(files)
    data["review_next"] = index + 1
    learning._save(STUDY_FILE, data)
    path = files[index]
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    funcs = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and 8 <= (n.end_lineno or n.lineno) - n.lineno <= 50]
    if not funcs:
        return None
    fn = random.choice(funcs)
    lines = text.splitlines()
    code = "\n".join(lines[fn.lineno - 1:fn.end_lineno])
    answer = self_heal._ask_model(
        "You are reviewing one function from a Python voice assistant. Only report a REAL bug that would crash or "
        "give a wrong result (not style, not naming, not comments). If there is none, reply exactly: NO BUG.\n"
        "If there is one, reply with one sentence saying what the bug is, then the whole corrected function in one "
        f"```python block with the same name, arguments and indentation.\n\n```python\n{code}\n```")
    learning.record("coding", ok=True, alone=True)
    if not answer or "NO BUG" in answer.upper()[:40]:
        return None
    m = re.search(r"```(?:python)?\n(.*?)```", answer, re.S)
    if not m:
        return None
    new = m.group(1).rstrip("\n").splitlines()
    if not new or not any(re.match(rf"\s*def {fn.name}\(", ln) for ln in new[:3]) or new == lines[fn.lineno - 1:fn.end_lineno]:
        return None
    why = answer[:m.start()].strip().splitlines()[-1][:220] if answer[:m.start()].strip() else f"a possible bug in {fn.name}"
    rel = path.relative_to(pkg.parent).as_posix()
    return self_heal.propose_change(rel, fn.lineno, fn.end_lineno, new, why=why, what=f"Correct {fn.name}() in {rel}.")


def self_study() -> dict | None:
    """One piece of self-study: a waiting topic, a project topic, or a deeper look at a thin skill.
    Returns what she added (or None)."""
    cfg = load_config()
    if not cfg.get("skill_auto", True):
        return None
    data = _study()
    today = time.strftime("%Y-%m-%d")
    done = data.get("done", {})
    cap = int(cfg.get("skill_auto_per_day", 0) or 0)  # 0 = no limit
    if cap and len(done.get(today, [])) >= cap:
        return None
    own = study_own_code()
    if own:
        return own
    topic, why = "", ""
    waiting = data.get("waiting") or []
    item = None
    if waiting:
        item = waiting.pop(0)
        topic, why = item["topic"], item["why"]
        data["waiting"] = waiting
    if not topic:
        for name in _project_topics():
            topic, why = name, "your project needs it"
            break
    if not topic:  # grow the skill with the fewest facts
        thin = sorted(custom_skills().items(), key=lambda kv: len(kv[1].get("facts") or []))
        thin = [kv for kv in thin if len(kv[1].get("facts") or []) < 25 and time.time() - kv[1].get("checked", 0) > 86400]
        if thin:
            topic, why = thin[0][1]["name"], "to know it better"
    if not topic:  # next thing on her own study list
        tried = set(data.get("curriculum_done", []))
        for name in CURRICULUM:
            if name not in tried and not find_skill(name):
                topic, why = name, "it's on my study list"
                data["curriculum_done"] = sorted(tried | {name})
                break
    if not topic:
        learning._save(STUDY_FILE, data)
        return None
    result = figure_out(topic, by="me", why=why)
    if not result and item is not None and item.get("tries", 0) < 2:  # nothing found (offline?): try again later
        data["waiting"].append({**item, "tries": item.get("tries", 0) + 1})
    data.setdefault("done", {}).setdefault(today, []).append(topic)
    data["done"] = {k: v for k, v in data["done"].items() if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))}
    learning._save(STUDY_FILE, data)
    if result:
        learning.record("self-learning", ok=True, alone=True)
        waiting = [p for p in learning.pending() if p["kind"] == "skill"]
        if len(waiting) and time.time() - _STATE.get("told_queue", 0) > 1800:
            _STATE["told_queue"] = time.time()
            _STATE["tell"].append(f"I've finished {len(waiting)} skill{'s' if len(waiting) != 1 else ''} that "
                                  f"{'are' if len(waiting) != 1 else 'is'} waiting for your OK on my Learning page. "
                                  "Say approve the next one, or approve all.")
    return result


def what_i_taught_myself() -> str:
    mine = [s for s in custom_skills().values() if s.get("by") == "me"]
    if not mine:
        return "Nothing yet. I study a little when you're not using me and the PC is quiet."
    mine.sort(key=lambda s: -s.get("made", 0))
    return "On my own I've learned: " + ", ".join(f"{s['name']} ({len(s.get('facts') or [])} facts)" for s in mine[:6]) + "."


def propose_fact(skill_name: str, fact: str) -> dict | None:
    found = find_skill(skill_name)
    fact = " ".join(str(fact or "").split()).strip(" .")
    if not found or len(fact) < 6:
        return None
    key, skill = found
    return learning._propose("skill_fact", key, f"Add to {skill['name']}: {fact[:60]}",
                             f"My {skill['name']} skill will know this too.",
                             "The fact joins the skill's facts (with \"you\" as where it came from).",
                             f"# {key}: {fact[:80]!r}", {"skill": key, "skill_name": skill["name"], "fact": fact})


def answer(question: str) -> str:
    """A question one of your skills can answer, from its facts."""
    want = _words(question)
    if len(want) < 1:
        return ""
    best, score, skill_name = "", 0.0, ""
    for key, skill in custom_skills().items():
        call = set(skill.get("words") or []) | _words(skill["name"])
        if not want & call:
            continue
        topic = {w.rstrip("s") for w in _words(skill["name"])}
        # the skill's own name words (like "solar panel") match every fact, so they count for less
        weight = {w: (0.3 if w.rstrip("s") in topic else 1.0) for w in want}
        total = sum(weight.values()) or 1.0
        for fact in skill.get("facts") or []:
            have = {w.rstrip("s") for w in _words(fact["text"])}
            same = sum(weight[w] for w in want if w.rstrip("s") in have) / total
            if same > score:
                best, score, skill_name = fact["text"], same, key
    about_her = re.search(r"\b(?:you|your|yourself|silva)\b", str(question).lower())
    named = skill_name and (_words(custom_skills().get(skill_name, {}).get("name", "")) & want)
    if about_her and not named:
        return ""  # "what would you like to learn" / "what can I do to improve you" are about her, not a fact from a skill
    if best and score >= 0.5:
        learning.record(skill_name, ok=True)
        try:
            from silva.memory import activity

            activity.used(skill_name, question)
        except Exception:
            pass
        _STATE["last_answer"] = {"skill": skill_name, "fact": best, "t": time.time()}
        return best
    return ""


# ------------------------------------------------------------------ she notices what you keep asking about
def notice_unanswered(text: str) -> dict | None:
    """A question she couldn't answer. The third time a topic comes up in a week, she offers a skill."""
    said = learning._norm(text)
    if not re.match(r"(?:what|how|why|who|when|where|tell me|do you know|explain)\b", said):
        return None
    topic_words = sorted(_words(said))
    if not topic_words:
        return None
    data = learning._load(CURIOUS_FILE, {})
    now = time.time()
    for word in topic_words:
        times = [t for t in data.get(word, []) if now - t < 7 * 86400] + [now]
        data[word] = times[-10:]
    learning._save(CURIOUS_FILE, {k: v for k, v in data.items() if now - v[-1] < 14 * 86400})
    hot = [w for w in topic_words if len(data.get(w, [])) >= 2]
    if not hot or find_skill(" ".join(hot)):
        return None
    hot.sort(key=lambda w: said.split().index(w) if w in said.split() else 99)  # the order you said them
    topic = " ".join(hot[:3])
    for word in hot:
        data[word] = []
    learning._save(CURIOUS_FILE, data)
    if load_config().get("skill_auto", True) and not only_when_asked():
        queue_topic(topic, "you asked me about it and I didn't know")  # she'll study it on her own
        return None
    return learning._propose("skill_idea", slug(topic), f"Make a skill for {topic}",
                             f"You've asked me about {topic} a few times and I didn't know.",
                             "If you say yes, I look it up and show you the skill before adding it (a second yes).",
                             f"# idea: {topic!r}", {"topic": topic})


# ------------------------------------------------------------------ practice on her own
def _number(text: str) -> float | None:
    m = re.findall(r"-?\d+(?:,\d{3})*(?:\.\d+)?", str(text or ""))
    return float(m[-1].replace(",", "")) if m else None


def _practice_math() -> dict:
    a, b = random.randint(2, 99), random.randint(2, 30)
    kind = random.choice(["plus", "minus", "times", "divided", "percent", "squared"])
    if kind == "divided":
        a = a * b
    question, expected = {
        "plus": (f"what is {a} plus {b}", a + b), "minus": (f"what is {a} minus {b}", a - b),
        "times": (f"what is {a} times {b}", a * b), "divided": (f"what is {a} divided by {b}", a / b),
        "percent": (f"what is {b} percent of {a * 4}", b * a * 4 / 100), "squared": (f"what is {b} squared", b * b),
    }[kind]
    from silva.commands.math import evaluate_math, match_math_speech

    speech = match_math_speech(question)
    got = evaluate_math(speech.query)[0] if speech is not None else ""
    value = _number(got)
    return {"skill": "math", "q": question, "expected": expected, "got": got,
            "ok": value is not None and abs(value - expected) < 1e-6 * max(1, abs(expected)) + 1e-9}


def _practice_engineering() -> dict:
    from silva.knowledge import answers

    volts, ohms = random.choice([3.3, 5, 9, 12, 24]), random.choice([100, 220, 330, 470, 1000, 2200])
    question = f"what current does a {ohms} ohm resistor draw at {volts} volts"
    got = answers.answer(question)
    amps = volts / ohms
    expected_ma = round(amps * 1000)
    m = re.search(r"(\d+(?:\.\d+)?)\s*milliamps", got or "")
    a = re.search(r"(\d+(?:\.\d+)?)\s*amps", got or "")
    value = float(m.group(1)) if m else (float(a.group(1)) * 1000 if a else None)
    return {"skill": "engineering", "q": question, "expected": f"{expected_ma} mA", "got": got,
            "ok": value is not None and abs(value - amps * 1000) <= 1.0}


def _practice_hearing() -> dict | None:
    taught = [p for p in learning.proposals() if p["status"] == "approved" and p["kind"] == "alias"]
    if not taught:
        return None
    item = random.choice(taught)
    got = learning.rewrite(item["data"]["said"])
    return {"skill": "hearing", "q": item["data"]["said"], "expected": item["data"]["meant"], "got": got,
            "ok": learning._norm(got) == item["data"]["meant"]}


def _practice_skill(key: str) -> dict | None:
    skill = custom_skills().get(key)
    if not skill or not skill.get("facts"):
        return None
    fact = random.choice(skill["facts"])["text"]
    words = sorted(_words(fact), key=len, reverse=True)[:4]
    question = f"what about {' '.join(words)}"
    best, score = "", 0.0
    for item in skill["facts"]:
        same = len(set(words) & _words(item["text"])) / max(1, len(words))
        if same > score:
            best, score = item["text"], same
    return {"skill": key, "q": question, "expected": fact[:80], "got": best[:80], "ok": best == fact}


def practice_once() -> dict | None:
    """One practice question for the skill that needs it most. Returns what happened."""
    rows = {r["key"]: r for r in learning.skills()}
    options = [("math", _practice_math), ("engineering", _practice_engineering), ("hearing", _practice_hearing)]
    options += [(key, lambda k=key: _practice_skill(k)) for key in custom_skills()]
    if not options:
        return None
    options.sort(key=lambda kf: rows.get(kf[0], {}).get("solves", 0) + random.random() * 20)
    from silva.memory import activity

    for key, run in options:
        try:
            with activity.working(key.replace("_", " "), "practice", "it has the fewest solves of my skills"):
                result = run()
        except Exception as exc:
            result = {"skill": key, "q": "", "expected": "", "got": f"error: {exc}", "ok": False}
        if result is None:
            continue
        learning.record(result["skill"], ok=bool(result["ok"]), alone=True)
        log = learning._load(PRACTICE_FILE, [])
        log = (log if isinstance(log, list) else []) + [{**{k: str(v)[:160] for k, v in result.items()}, "t": time.time()}]
        learning._save(PRACTICE_FILE, log[-200:])
        return result
    return None


def practice_log(only_misses: bool = False) -> list[dict]:
    rows = learning._load(PRACTICE_FILE, [])
    rows = rows if isinstance(rows, list) else []
    return [r for r in rows if not only_misses or r.get("ok") in ("False", False)]


def _can_practise() -> bool:
    cfg = load_config()
    if not cfg.get("skill_practice", True) or time.time() < _STATE["pause_until"]:
        return False
    hour = [t for t in _STATE["done_this_hour"] if time.time() - t < 3600]
    _STATE["done_this_hour"] = hour
    cap = int(cfg.get("skill_practice_per_hour", 0) or 0)  # 0 = no limit (pace comes from skill_practice_seconds)
    if cap and len(hour) >= cap:
        return False
    try:
        from silva.vision.winload import Load

        load = _STATE.setdefault("load", Load())
        if load.factor() > 1.0:
            return False  # busy PC or a fullscreen game
    except Exception:
        pass
    try:  # heavy work going on (a program being built, something being researched or learned): practice waits
        from silva.memory import work_gate

        if work_gate.heavy_now("practice"):
            return False
    except Exception:
        pass
    try:  # the processor guard: no background work when the PC is already near the 60% limit
        from silva import cpu_guard

        if cpu_guard.active() and cpu_guard._STATE.get("sys", 0.0) > cpu_guard.limit() - 15:
            return False
    except Exception:
        pass
    assistant = _STATE.get("assistant")
    return assistant is None or not (getattr(assistant, "_speaking", False) or getattr(assistant, "_answering_user", False))


def _online() -> bool:
    try:
        import socket

        socket.create_connection(("en.wikipedia.org", 443), timeout=3).close()
        return True
    except OSError:
        return False


def _tell_when_idle() -> None:
    assistant = _STATE.get("assistant")
    if not _STATE["tell"] or assistant is None:
        return
    if any(bool(getattr(assistant, n, False)) for n in ("_asleep", "_speaking", "_answering_user")):
        return
    line = _STATE["tell"].pop(0)
    try:
        assistant.say(line, interruptible=True)
    except Exception:
        pass


def only_when_asked() -> bool:
    """Setting "learn_only_when_asked" (default true for now): she stays idle and only learns, practises or
    studies when you tell her to ("learn welding", "practise your math"), or when you approve a wish."""
    return bool(load_config().get("learn_only_when_asked", True))


def _asked_topics() -> None:
    """Topics YOU asked for that couldn't be found earlier (no internet): she tries those again, nothing else."""
    data = _study()
    waiting = data.get("waiting") or []
    mine = [w for w in waiting if str(w.get("why", "")).startswith("you asked me to")]
    if not mine or time.time() - _STATE["last_study"] < float(load_config().get("skill_study_seconds", 180)) or not _online():
        return
    _STATE["last_study"] = time.time()
    item = mine[0]
    data["waiting"] = [w for w in waiting if w is not item]
    learning._save(STUDY_FILE, data)
    result = figure_out(item["topic"], by="you", why="you asked me to")
    if not result and item.get("tries", 0) < 2:
        data = _study()
        data.setdefault("waiting", []).append({**item, "tries": item.get("tries", 0) + 1})
        learning._save(STUDY_FILE, data)


def _loop() -> None:
    try:  # everything this thread does is background work: its AI-model part goes to the small graphics card share
        from silva import gpu_policy  # when the card is fine, otherwise 2 processor threads

        gpu_policy.mark_background_thread()
    except Exception:
        pass
    time.sleep(240)  # let start-up finish first
    while True:
        try:
            from silva import low_power

            if low_power.on():  # low power mode: no practising, studying or code reading in the background
                _tell_when_idle()
                time.sleep(120)
                continue
            if only_when_asked():  # idle until you ask: no practising, self-study, code reading or picture study
                if _can_practise():
                    _asked_topics()
                _tell_when_idle()
                time.sleep(60)
                continue
            if _can_practise():
                if practice_once() is not None:
                    _STATE["done_this_hour"].append(time.time())
                cfg = load_config()
                if time.time() - _STATE["last_study"] > float(cfg.get("skill_study_seconds", 180)) and _online():
                    _STATE["last_study"] = time.time()
                    self_study()
                if time.time() - _STATE.get("last_review", time.time() - 3000) > 3600 * float(cfg.get("self_review_hours", 6)):
                    _STATE["last_review"] = time.time()
                    review_my_code()
                try:  # pictures of things the eyes saved: work out what (and which make and model) they are
                    from silva.vision import eyes

                    eyes.study_library()
                    eyes.learn_my_camera()  # once per camera: what it is and everything it can do
                except Exception:
                    pass
            _tell_when_idle()
        except Exception:
            pass
        time.sleep(float(load_config().get("skill_practice_seconds", 60)) + _own_load_pause())


def _own_load_pause() -> float:
    """She keeps her own use under 10% of the processor: if her background work went over, she rests longer."""
    try:
        import psutil

        proc = _STATE.setdefault("proc", psutil.Process())
        share = proc.cpu_percent(interval=None) / max(1, psutil.cpu_count() or 1)
        return 0.0 if share < float(load_config().get("own_cpu_limit_pct", 8)) else 180.0
    except Exception:
        return 0.0


def start(assistant) -> None:
    _STATE["assistant"] = assistant
    thread = _STATE.get("thread")
    if thread is None or not thread.is_alive():
        _STATE["thread"] = threading.Thread(target=_loop, name="silva-skill-practice", daemon=True)
        _STATE["thread"].start()
