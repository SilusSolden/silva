"""What Silva can really do, worked out from her own code (not a fixed list), so she can answer:

  "what does the hologram command do", "in what detail does the mirror work", "explain the Ultron protocol",
  "tell me more about the program maker"         -> what it does, how to use it, example phrases, all of it on screen
  "how can you help me with my robot?"           -> the parts of her that fit, best first
  "can you do X for me?" / "are you able to X?" / "is there a way for you to X?"
                                                 -> she looks through everything she has (her features, her skills,
                                                    the programs she built) and says yes and how, or no and the closest
                                                    thing; "add it to your wishlist" then notes it
  "go into more detail of what each of them do" / "what are all your features"
                                                 -> every feature, by category, in a window like the command list
Each feature's description is read from the top of its own code file, so new features show up by themselves.
"""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]

# (name, category, code file, extra words people use for it)
FEATURES = (
    ("Eyes and the mirror", "Seeing", "vision/eyes.py", "camera webcam see look mirror glass window visual hud zoom who is here faces"),
    ("Teaching her what things are", "Seeing", "vision/teach.py", "teach name object thing what am i holding pointing remember describe"),
    ("Hand modes: draw, guitar, outline", "Seeing", "vision/hand_play.py", "draw air guitar strings instrument play music pinch outline point"),
    ("Holograms", "Seeing", "vision/holo.py", "hologram 3d model blender obj rotate spin assemble build steps"),
    ("Bigger vision brain (CLIP)", "Seeing", "vision/clip.py", "recognize objects neural network clip identify"),
    ("Making programs", "Making things", "memory/tasks.py", "program app script code tool make build write automate"),
    ("Program guide", "Making things", "memory/program_guide.py", "program guide open run control commands phrases"),
    ("Part designer", "Making things", "projects/design_talk.py", "design part bracket cad 3d print sketch plate mount solidworks"),
    ("Robot body planner", "Making things", "projects/robot_body.py", "robot body budget rover tank hexapod legs tracks wheels"),
    ("Design review and wiring", "Making things", "projects/design_review.py", "wiring cables plug connectors cooling fans review improve"),
    ("Parts library", "Making things", "projects/components.py", "servo camera raspberry pi esp32 gear tire motor battery speaker screen colour"),
    ("Coding help", "Making things", "commands/coding_tutor.py", "coding code python help explain bug error programming"),
    ("Research and reports", "Learning", "memory/research_report.py", "search internet web online research report learn look up"),
    ("Skills she learns", "Learning", "memory/skill_forge.py", "skill learn study practise practice knowledge facts"),
    ("Her skills report", "Learning", "memory/skill_report.py", "skills learned apply improve weakest types"),
    ("Her wishlist", "Learning", "memory/wishlist.py", "wishlist wish feature want approve notepad"),
    ("Ideas to help her improve", "Learning", "memory/self_ideas.py", "ideas improve help you better try"),
    ("Everything she learned from you", "Learning", "memory/learned_list.py", "learned list forget delete taught"),
    ("Task journal", "Keeping track", "memory/task_journal.py", "task steps walk through stuck continue resume history report done"),
    ("Seeing you come back (important reminders)", "Keeping track", "presence.py", "important remind back away welcome wake face see me"),
    ("Teaching her how you want things done", "Learning", "memory/house_rules.py", "rules supposed way from now on always never how to teach"),
    ("Updating GitHub", "Keeping herself healthy", "dev/github_publish.py", "github push publish update repo secret"),
    ("Ultron protocol (self-repair)", "Keeping herself healthy", "ultron.py", "ultron repair fix broken crash restore self heal break"),
    ("Microphone doctor", "Keeping herself healthy", "mic_doctor.py", "microphone mic hear hearing can't hear deaf listen"),
    ("Processor guard", "Keeping herself healthy", "cpu_guard.py", "processor cpu busy usage 60 percent freeze limit"),
    ("Low power mode", "Keeping herself healthy", "low_power.py", "low power eco saving light quiet"),
    ("Graphics card use", "Keeping herself healthy", "gpu_policy.py", "graphics card gpu video card nvidia"),
    ("Her brain (this PC)", "Keeping herself healthy", "memory/my_brain.py", "brain pc computer hardware specs parts upgrade"),
    ("Brain check (Task Manager)", "Keeping herself healthy", "memory/brain_check.py", "task manager usage psu power supply ram gpu cpu check"),
    ("Hearing fixes", "Talking and hearing", "conversation/hearing_fixes.py", "mishear misheard hearing fixes words wrong"),
    ("How she talks", "Talking and hearing", "conversation/speech_style.py", "tone talk speak casual chill professional robot voice wording"),
)
_STOP = {"the", "a", "an", "to", "of", "and", "or", "you", "your", "me", "my", "i", "it", "for", "do", "does", "can", "could", "what",
         "how", "is", "are", "in", "on", "with", "this", "that", "be", "able", "for", "please", "silva", "detail", "details", "command",
         "commands", "feature", "work", "works", "help", "tell", "more", "about", "explain", "thing", "things", "way", "there", "some"}


def _words(text: str) -> set[str]:
    text = re.sub(r"\bto[ -]?dos?\b", "todo", str(text or "").lower())
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if w not in _STOP and len(w) > 1}


_CACHE: dict = {"rows": None, "t": 0.0}


def _doc(rel: str) -> str:
    try:
        return ast.get_docstring(ast.parse((PKG / rel).read_text(encoding="utf-8", errors="ignore"))) or ""
    except Exception:
        return ""


def catalog() -> list[dict]:
    """Every feature: {"name", "category", "summary", "text", "examples", "words"} (read fresh every 5 minutes)."""
    if _CACHE["rows"] is not None and time.time() - _CACHE["t"] < 300:
        return _CACHE["rows"]
    rows = []
    for name, cat, rel, extra in FEATURES:
        doc = _doc(rel)
        if not doc:
            continue
        paras = [p.strip() for p in re.split(r"\n\s*\n", doc) if p.strip()]
        summary = " ".join(paras[0].split())
        summary = re.sub(r"\s*\((?:silva/)?[\w/]+\.py\)", "", summary)  # no file names when she talks
        summary = re.sub(r"^" + re.escape(name.split(" (")[0]) + r":\s*", "", summary, flags=re.I)
        examples = [e for e in dict.fromkeys(re.findall(r'"([^"\n]{4,70})"', doc))
                    if " " in e.strip() and "_" not in e and not e.isupper() and re.match(r"[A-Za-z]", e)
                    and not re.fullmatch(r"(?:on it|undo|update|small|below normal|the last save)", e.strip().lower())][:10]
        rows.append({"name": name, "category": cat, "summary": summary, "text": doc, "examples": examples, "file": rel,
                     "words": _words(name) | _words(extra), "body": _words(doc)})
    try:  # the older features' own descriptions
        from silva.commands import help_phrases as hp

        for key, text in {**hp._OPTIONAL_FEATURE_SHORT, **hp._MAIN_FEATURE_DETAILS}.items():
            title = key.replace("_", " ").title().replace("Todo", "To-do list").replace("Stt", "Speech")
            rows.append({"name": title, "category": "Everyday", "summary": text, "text": text,
                         "examples": list(dict.fromkeys(re.findall(r"\b(?:say|like) ([a-z][^.,;]{3,50})", text)))[:6], "file": "",
                         "words": _words(key.replace("_", " ")) | _words(title), "body": _words(text)})
    except Exception:
        pass
    _CACHE.update(rows=rows, t=time.time())
    return rows


def search(question: str, k: int = 3) -> list[tuple[float, dict]]:
    """Her features that fit, best first: (score, feature). Name words count most, then the description."""
    want = _words(question)
    if not want:
        return []
    scored = []
    for f in catalog():
        name_hit = len(want & f["words"])
        body_hit = len(want & f["body"])
        score = name_hit * 3 + body_hit
        if score:
            scored.append((score / (len(want) + 1.0), f))
    scored.sort(key=lambda sf: -sf[0])
    return scored[:k]


def _skills_and_programs(question: str) -> list[str]:
    hits = []
    want = _words(question)
    try:
        from silva.memory import skill_forge

        for s in skill_forge.custom_skills().values():
            if want & _words(s["name"]):
                hits.append(f"my {s['name']} skill")
    except Exception:
        pass
    try:
        from silva.memory import tasks

        for p in tasks.programs():
            if want & _words(p["slug"].replace("_", " ") + " " + p.get("goal", "")):
                hits.append(f"the {p['title']} program I made")
    except Exception:
        pass
    return hits[:3]


def as_guide(f: dict) -> dict:
    paras = [" ".join(p.split()) for p in re.split(r"\n\s*\n", f["text"]) if p.strip()]
    lines = [ln.strip() for ln in f["text"].splitlines() if ln.strip()]
    return {"title": f["name"], "slug": f["file"] or f["name"], "categories": [
        ("What it does", [paras[0]] if paras else [f["summary"]]),
        ("What to say", [f'"{e}"' for e in f["examples"]] or ["(no example phrases written down)"]),
        ("In detail", lines[1:40] or [f["summary"]]),
    ]}


def show(features: list[dict], header: str) -> None:
    try:
        from silva.gui.program_guide_popup import show_program_guide

        show_program_guide([as_guide(f) for f in features], title="Silva features", header=header)
    except Exception:
        pass


# ------------------------------------------------------------------ talking
_L = r"^(?:(?:ok|okay|so|hey|silva|and|now|wait|um)[, ]+)*"
_DETAIL = re.compile(_L + r"(?:(?:can you )?(?:go into|give me|tell me)(?: more)? details? (?:on|about|of) |(?:in )?what details? does |"
                     r"what (?:does|do|can) |explain |tell me (?:more )?about |how does |how do(?:es)? (?:i|you) use )"
                     r"(?:the |your |my )?(?P<what>.+?)(?: command| feature| mode| thing| protocol)?(?: do| work| does| for)?(?: in detail| exactly)?$")
_ALL = re.compile(_L + r"(?:(?:can you )?go into (?:more )?details? (?:on|of|about) what (?:each|all) of them do|what (?:are|is) (?:all )?your features|"
                  r"what (?:all )?can you do(?: in detail)?|list (?:all )?your features|what do all your commands do|"
                  r"(?:tell|show) me everything you can do|what are all the things you can do)$")
_CAN = re.compile(_L + r"(?:(?:can|could|would) you (?:do|help (?:me )?with|handle|manage) (?P<a>.+?)|(?:are you able|would you be able|is it possible for you|"
                  r"is there a way for you|do you know how) to (?P<b>.+?)|(?:can|could) you even (?P<c>.+?)|"
                  r"do you have (?:a |any )?(?:feature|command|way|skill) (?:to|for|that) (?P<d>.+?)|"
                  r"can (?:it|you) do (?:this|that)(?: for me)?)(?: for me)?(?: please)?$")
_HOW_HELP = re.compile(_L + r"how (?:can|could|would) you help(?: me)?(?: with| on| in)? ?(?P<what>.*?)$")
_UPDATE = re.compile(_L + r"(?:(?:now )?(?:in detail,? )?(?:tell me )?what (?:do )?you like (?:about|of|that was) (?:your |the |my )?(?:newest|new|latest|recent|last) "
                     r"(?:update|features?|learning(?: features?| updates?)?|stuff)(?: or (?:your )?(?:new )?learning(?: features?| updates?)?)?(?: that i gave you)?(?: in detail)?|"
                     r"what do you like that was (?:recently |just )?added to you(?: from the (?:update|newest update))?|"
                     r"(?:how do you feel about|do you like|what do you think (?:of|about)) (?:about )?(?:the |your )?(?:newest|new|latest|last) update(?: that (?:i gave you|you own))?|"
                     r"(?:so,? )?do you like your new learning|what(?:'s| is| was) (?:new|in) (?:in )?(?:the|your) (?:newest|latest|last) update)$")
_STUFF = re.compile(_L + r"(?:can you )?(?:tell|show) me (?:all )?(?:of )?the (?P<what>.+?) (?:stuff|things|features|parts)(?: that)? (?:i|you|we) "
                    r"(?:added|gave you|put in|have|got)(?: to you| you)?$")
_WISH = re.compile(_L + r"(?:add (?:it|that) to your wish ?list|put (?:it|that) on your wish ?list)$")
_LAST: dict = {"ask": "", "t": 0.0}


def _say(assistant, text: str) -> None:
    try:
        assistant.say(text, interruptible=True)
    except TypeError:
        assistant.say(text)


def _answer_detail(assistant, f: dict) -> None:
    ex = f["examples"][:3]
    _say(assistant, f"{f['name']}: {f['summary'][:420]}" + (" You can say: " + "; ".join(f'"{e}"' for e in ex) + "." if ex else "")
         + " Everything about it is on your screen.")
    show([f], f"{f['name']}: what it does and how to use it")


def newest(k: int = 3) -> list[dict]:
    """Her features whose code changed most recently (what the newest updates brought)."""
    rows = [f for f in catalog() if f["file"]]
    rows.sort(key=lambda f: -(PKG / f["file"]).stat().st_mtime if (PKG / f["file"]).exists() else 0)
    return rows[:k]


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t:
        return False
    if _UPDATE.match(t):
        top = newest(4)
        if not top:
            return False
        _say(assistant, "What I like most from my newest updates: " + " ".join(f"my {f['name']}: {f['summary'][:140].rstrip('.')}." for f in top[:3])
             + " They're all on your screen if you want the details.")
        show(top, "What's new in me")
        return True
    m = _STUFF.match(t)
    if m:
        found = [f for s, f in search(m.group("what"), k=6) if s >= 0.4]
        if not found:
            return False
        _say(assistant, f"Here's the {m.group('what')} I have: " + ", ".join(f["name"] for f in found) + ". Each one is on your screen.")
        show(found, f"The {m.group('what')} I have")
        return True
    if _ALL.match(t):
        rows = catalog()
        cats: dict[str, list[str]] = {}
        for f in rows:
            cats.setdefault(f["category"], []).append(f["name"])
        _say(assistant, f"I have {len(rows)} features. " + " ".join(f"{c}: {', '.join(n[:5])}." for c, n in cats.items() if c != "Everyday")
             + " Each one, with what it does and what to say, is on your screen. Ask me about any of them.")
        show(sorted(rows, key=lambda f: (f["category"] == "Everyday", f["category"])), "Everything I can do, and how")
        return True
    if _WISH.match(t) and time.time() - _LAST["t"] < 600 and _LAST["ask"]:
        try:
            from silva.memory import wishlist

            wishlist.add(f"Be able to {_LAST['ask']}", "You asked if I could, and I can't yet.", "feature", _LAST["ask"])
            _say(assistant, "Added to my wishlist. It's on screen with how it would work; say approve wish and its number when you want it.")
        except Exception:
            _say(assistant, "I couldn't add it to my wishlist right now.")
        return True
    m = _CAN.match(t)
    if m:
        what = next((g for g in m.groupdict().values() if g), "") or _LAST["ask"]
        if not what:
            return False
        try:  # something you taught her how to do ("here's how to make my coffee order: ...")
            from silva.memory import house_rules

            taught = house_rules.how_to(what)
        except Exception:
            taught = None
        if taught:
            _say(assistant, f"Yes, you taught me how. To {taught['topic']}: {taught['rule']}.")
            return True
        found = search(what)
        extras = _skills_and_programs(what)
        best = found[0] if found else None
        if best and best[0] >= 0.75:
            f = best[1]
            ex = f["examples"][:2]
            _say(assistant, f"Yes. I looked through everything I have: that's my {f['name']}. {f['summary'][:300]}"
                 + (" Say " + " or ".join(f'"{e}"' for e in ex) + "." if ex else "")
                 + (f" I also have {', '.join(extras)}." if extras else ""))
            return True
        if extras:
            _say(assistant, f"Yes, with {extras[0]}." + (f" And {', '.join(extras[1:])}." if extras[1:] else ""))
            return True
        _LAST.update(ask=what, t=time.time())
        close = f" The closest thing I have is my {best[1]['name']}: {best[1]['summary'][:160]}" if best and best[0] >= 0.4 else ""
        _say(assistant, f"I looked through all my features, skills and programs, and I can't {what} yet.{close} "
             "Tell me how, like: here's how to " + what + ", and then the steps, and I'll do it that way. "
             "Or say add it to your wishlist, or ask me to research it.")
        return True
    m = _HOW_HELP.match(t)
    if m and not (m.group("what") or "").strip():
        return handle(assistant, "what are all your features")
    if m and (m.group("what") or "").strip():
        found = [f for s, f in search(m.group("what"), k=4) if s >= 0.4]
        if not found:
            return False
        _say(assistant, f"For {m.group('what')}, these parts of me help: " + "; ".join(f"my {f['name']}, {f['summary'][:120]}" for f in found[:3])
             + ". Details are on your screen.")
        show(found, f"How I can help with {m.group('what')}")
        return True
    if _ALL.match(t) is None and (m := _DETAIL.match(t)):
        what = m.group("what").strip()
        found = search(what)
        if found and found[0][0] >= 1.0:  # only when it's clearly one of her features ("what does a capacitor do" isn't)
            _answer_detail(assistant, found[0][1])
            return True
    return False
