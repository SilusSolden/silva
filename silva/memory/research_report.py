"""Research from the internet, with a report.

  "search the internet for solar panels", "learn about solar panels from the internet",
  "research solar panels online", "look up solar panels online and tell me what you learn"
      -> "On it." She waits her turn (silva/memory/work_gate.py), looks it up (Wikipedia and a web search),
         writes every step in her task journal, and when she's done she says what she learned and shows a
         report: a summary, the key points, where each came from, and how she could use it.
  "how would you apply it to yourself?" / "how could you use that?"
      -> how this knowledge could make her better, and what that would take
  "apply it to yourself" / "go ahead and use it" (the owner's permission)
      -> she adds it as a skill she answers from (live, no update). If it would need a change to her code,
         that goes on her wishlist and through test mode first, like always.
  "show me the report again", "what did you learn about solar panels"
Reports are kept in ~/.silva/reports/ as .txt files.
"""

from __future__ import annotations

import json
import re
import threading
import time

from silva.config import CONFIG_DIR

REPORTS = CONFIG_DIR / "reports"
_LAST: dict = {"slug": "", "t": 0.0}

_ASK = re.compile(
    r"^(?:(?:ok|okay|so|hey|silva|now|alright)[, ]+)*(?:can you |could you |please |i want you to |go )?"
    r"(?:(?:search|look|check|browse|scour|research|study|learn(?: about)?|find out(?: about)?|read up on|look into)"
    r"(?: up)? (?:the )?(?:internet|web|online|google)(?: for| about)? (?P<a>.+?)|"
    r"(?:search for|look up|research|study|learn(?: about)?|find out(?: about)?|read up on|look into|find info(?:rmation)? (?:on|about)) "
    r"(?P<b>.+?) (?:on|from|using|off|through) (?:the )?(?:internet|web|online|google)|"
    r"(?:search|look up|research|learn about|look into) (?P<c>.+?) online)"
    r"(?:,? and (?:tell|show|give) me (?:what you (?:learn(?:ed)?|find|found)|a report|the results))?(?: please| for me)?$")
_APPLY_Q = re.compile(r"^(?:(?:ok|okay|so|and|silva)[, ]+)*(?:how (?:would|could|can|will) you (?:apply|use) (?:it|that|this|what you learned)"
                      r"(?: (?:to|for|on) (?:yourself|you))?|how (?:would|could) (?:it|that|this) (?:help|improve) you|"
                      r"how (?:to|do you) apply (?:it|that|this) to yourself)$")
_APPLY = re.compile(r"^(?:(?:ok|okay|yes|yeah|sure|silva|then)[, ]+)*(?:go ahead and |you can |please )?(?:apply|use|add) "
                    r"(?:it|that|this|what you learned|the report)(?: to yourself| on yourself| as a skill)?(?: please| now)?$")
_SHOW = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:show|open|read)(?: me)? (?:the |your |that )?(?:last )?report(?: again)?$|"
                   r"^what did you learn about (?P<topic>.+?)(?: online| from the internet)?$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:50] or "report"


def match(text: str) -> str:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    m = _ASK.match(t)
    if not m:
        return ""
    topic = (m.group("a") or m.group("b") or m.group("c") or "").strip(" ,")
    topic = re.sub(r"^(?:about |for |on |how to |the |a |an )", "", topic).strip()
    if re.match(r"(?:the )?(?:weather|forecast|news|time|date)\b", topic):
        return ""  # her weather and news commands do those
    return topic if len(topic) >= 3 else ""


def _kind(topic: str) -> str:
    try:
        from silva.memory import skill_report

        return skill_report._kind(topic)
    except Exception:
        return "general knowledge"


def apply_plan(topic: str, kind: str) -> list[str]:
    """How this could make her better, in plain steps."""
    base = [f"Keep what I found as a {topic} skill, so I answer your questions about it from real facts (live, no update)."]
    extra = {"coding": ["Use it when you're coding or when I build programs, so the code I write follows what I learned.",
                        "If it suggests a change to my own code, that goes on my wishlist and through test mode first."],
             "about my own parts": ["Use it to understand and tune that part of me (settings only, and I'd tell you first).",
                                    "Anything that changes my code goes on my wishlist and through test mode first."],
             "talking and language": ["Pick up better ways of saying things from it (I tell you each change, and you can undo it)."],
             "for your projects": ["Use it when we design, price or build your project."]}.get(kind, [])
    return base + extra + ["Nothing changes until you say apply it."]


def research(topic: str, job_id: str) -> dict:
    """Look it up and write the report. Every step goes in her task journal."""
    from silva.memory import skill_forge, task_journal

    facts = skill_forge.research(topic, limit=20)
    task_journal.step(job_id, f"Looked up {topic} on Wikipedia and the web: {len(facts)} facts.")
    for angle in (f"{topic} explained", f"{topic} tips", f"{topic} problems and safety"):
        more = skill_forge.research(angle, limit=6)
        facts += more
        task_journal.step(job_id, f'Looked at "{angle}": {len(more)} more.')
    facts = skill_forge._clean_facts(facts)
    task_journal.step(job_id, f"Cleaned out adverts and repeats: {len(facts)} facts left.")
    sources = sorted({f.get("source", "") for f in facts if f.get("source")})
    kind = _kind(topic)
    report = {"topic": topic, "slug": _slug(topic), "t": time.time(), "facts": facts, "sources": sources, "kind": kind,
              "summary": " ".join(f["text"] for f in facts[:3]), "apply": apply_plan(topic, kind), "applied": False}
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / f"{report['slug']}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    lines = [f"WHAT I LEARNED ABOUT {topic.upper()}", time.strftime("%B %d, %Y %I:%M %p"), "", "Summary:", report["summary"], "",
             "Key points:"] + [f"- {f['text']} ({f.get('source', '')})" for f in facts] + ["", "Sources:"] + \
            [f"- {s}" for s in sources] + ["", "How I could use it:"] + [f"- {a}" for a in report["apply"]]
    (REPORTS / f"{report['slug']}.txt").write_text("\r\n".join(lines), encoding="utf-8")
    task_journal.step(job_id, f"Wrote the report: my .silva\\reports folder, {report['slug']}.txt.")
    return report


def as_guide(report: dict) -> dict:
    return {"title": f"Report: {report['topic']}", "slug": report["slug"], "categories": [
        ("Summary", [report["summary"] or "I didn't find much."]),
        ("Key points", [f"{f['text']}  ({f.get('source', '')})" for f in report["facts"][:25]] or ["Nothing found."]),
        ("Where it came from", report["sources"] or ["-"]),
        ("How I could use it", report["apply"] + (["Done: you said apply it."] if report.get("applied") else [])),
    ]}


def show(report: dict) -> None:
    try:
        from silva.gui.program_guide_popup import show_program_guide

        show_program_guide([as_guide(report)], title="Silva research", header="Research report: what I learned")
    except Exception:
        pass


def _load(slug: str) -> dict | None:
    try:
        return json.loads((REPORTS / f"{slug}.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def _latest() -> dict | None:
    if _LAST["slug"]:
        r = _load(_LAST["slug"])
        if r:
            return r
    files = sorted(REPORTS.glob("*.json"), key=lambda p: p.stat().st_mtime) if REPORTS.exists() else []
    return _load(files[-1].stem) if files else None


def start(assistant, topic: str, asked: str = "") -> None:
    from silva.memory import task_journal

    jid = task_journal.begin("research", f"researching {topic} on the internet", asked=asked,
                             resume={"kind": "research", "topic": topic}, say=False)
    _say(assistant, f"On it: researching {topic} on the internet. I'll start as soon as I'm not busy, and give you a report.")
    run(assistant, topic, jid)


def run(assistant, topic: str, jid: str) -> None:
    """The research itself, in the background (also used to pick a stuck one back up)."""
    from silva.memory import task_journal, work_gate

    def work() -> None:
        try:
            if not work_gate.wait_turn(jid):
                task_journal.stuck(jid, "I was busy for an hour and never got a quiet moment")
                return
            if not _online():
                _error(assistant, jid, "I can't complete the research: the internet's down. When it's back I'll ask you whether to continue.",
                       "Research stopped: no internet", why="internet")
                return
            report = research(topic, jid)
            if not report["facts"]:
                _error(assistant, jid, f"I couldn't find anything useful about {topic}. Try other words for it.", "Research: nothing found")
                return
            _LAST.update(slug=report["slug"], t=time.time())
            task_journal.finish(jid, f"Report on {topic}: {len(report['facts'])} key points from {len(report['sources'])} sources.",
                                say=False, show=False)
            show(report)
            _say(assistant, f"Done researching {topic}. Here's what I learned: {report['summary'][:400]} "
                 f"The full report, with {len(report['facts'])} key points and where each came from, is on your screen. "
                 "Ask me how I'd apply it to myself, or say apply it.")
        finally:
            work_gate.done(jid)

    threading.Thread(target=work, name="silva-research", daemon=True).start()


def _online() -> bool:
    try:
        from silva.memory import skill_forge

        return bool(skill_forge._online())
    except Exception:
        return True


def _error(assistant, jid: str, spoken: str, detail: str, why: str = "other") -> None:
    from silva.memory import task_journal

    task_journal.stuck(jid, spoken.split(": ", 1)[-1], why=why)
    try:
        from silva.gui import error_banner

        error_banner.alert(assistant, spoken, detail)
    except Exception:
        _say(assistant, spoken)


def _say(assistant, text: str) -> None:
    try:
        assistant.say(text, interruptible=True)
    except TypeError:
        assistant.say(text)
    except Exception:
        pass


def apply(report: dict) -> str:
    """The owner said apply it: the facts become a skill she answers from (live)."""
    from silva.memory import learning, skill_forge

    item = skill_forge.queue_skill(report["topic"], report["facts"], by="you", why="you told me to apply what I researched")
    if item:
        learning.approve(item["id"])
    report["applied"] = True
    (REPORTS / f"{report['slug']}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    words = f"Done. I added what I learned about {report['topic']} as a skill, and I'm using it now: ask me about it any time."
    if report["kind"] in ("coding", "about my own parts"):
        try:
            from silva.memory import wishlist

            wishlist.add(f"Use what I learned about {report['topic']} in my own code", "You told me to apply my research to myself.",
                         "feature", report["topic"])
            words += " Changing my own code with it is on my wishlist; it goes through test mode before anything changes."
        except Exception:
            pass
    return words


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t:
        return False
    topic = match(t)
    if topic:
        start(assistant, topic, asked=text)
        return True
    recent = time.time() - _LAST["t"] < 3600
    if _APPLY_Q.match(t) and (recent or _latest()):
        r = _latest()
        if not r:
            return False
        _say(assistant, f"Here's how I'd use what I learned about {r['topic']}: " + " ".join(r["apply"]))
        return True
    if _APPLY.match(t) and recent:
        r = _latest()
        if not r:
            return False
        try:
            from silva.users.manager import is_owner

            if not is_owner():
                _say(assistant, "Only the owner can tell me to apply something to myself.")
                return True
        except Exception:
            pass
        _say(assistant, apply(r))
        return True
    m = _SHOW.match(t)
    if m:
        topic = (m.groupdict().get("topic") or "").strip()
        r = _load(_slug(topic)) if topic else _latest()
        if not r:
            return False if topic else (_say(assistant, "I haven't written a report yet. Say search the internet for, and a topic.") or True)
        _LAST.update(slug=r["slug"], t=time.time())
        show(r)
        _say(assistant, f"Here's my report on {r['topic']}: {r['summary'][:300]} The rest is on your screen.")
        return True
    return False
