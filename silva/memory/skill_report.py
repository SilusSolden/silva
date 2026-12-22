"""Ask Silva about her skills:
  "what have you learned so far from your skills?"      what each skill taught her (with an example)
  "how would you apply them?"                           how she'd use each one, for you and for herself
  "what types of skills have you learned?" / "details"  her skills grouped by kind, with progress toward 500
  "what should you improve?" / "what to improve for you" her weakest spots, what she'll do, what you can do
  "tell me about your welding skill"                    one skill in detail
Built-in skills (math, hearing, vision...) and the ones she learned (you asked, or she taught herself by
information gathering) are both included.
"""

from __future__ import annotations

import re
import time

_LEAD = r"^(?:(?:ok|okay|so|hey|silva|and|now|alright|all right|right|well|i asked|i said|i was asking you|no)[, ]+)*(?:can you |could you |please )?"
_LEARNED = re.compile(_LEAD + r"(?:(?:tell me |now tell me )?what (?:have|did) you (?:recently |just )?(?:learn(?:ed|t)?|get|pick(?:ed)? up)(?: recently| lately)?"
                      r"(?: so far)?(?: in the \w+(?: process)?)? (?:from|with|through|in|of|on) (?:your|all your|all of your|any of (?:the|your)|the) "
                      r"(?:recent |new |newest )?skills?(?: that you (?:made|learned|have))?(?: so far)?|"
                      r"(?:or )?have you learned (?:anything )?(?:on your own|recently|lately)(?: (?:on|from|with) your skills)?|"
                      r"(?:so )?what do you like (?:of|about) (?:your|the) new skills(?: (?:that )?you learned)?|"
                      r"(?:tell me |now tell me )?what did you (?:recently |just )?learn(?: recently| lately)?|"
                      r"what (?:have|did) your skills (?:taught|teach) you(?: so far)?|what do your skills know|"
                      r"(?:tell|show) me (?:about )?(?:what|everything) (?:you(?:'ve| have)? learned|your skills know)(?: from your skills)?|"
                      r"what skills (?:have you|did you) (?:learn(?:ed|t)?|get|pick(?:ed)? up)(?: so far)?|what skills do you have(?: so far)?|"
                      r"tell me about (?:all )?your skills)$")
_APPLY = re.compile(_LEAD + r"(?:how (?:would|will|do|can|could) you (?:apply|use|put) (?:them|those|these|your skills|those skills|these skills|what you(?:'ve| have)? learned|it all)(?: to use)?(?: for me)?|"
                    r"how do your skills help(?: me| you)?|what (?:do|would|can) you (?:use|apply) (?:them|your skills) for)$")
_TYPES = re.compile(_LEAD + r"(?:(?:tell me )?what (?:types?|kinds?|sorts?) of skills (?:have you|did you|do you) (?:learn(?:ed|t)?|have|know)(?: so far)?|"
                    r"(?:give me |tell me )?(?:the )?details (?:on|about|of) (?:the )?(?:types of )?skills(?: you(?:'ve| have)? learned| you have)?|"
                    r"(?:break down|explain|go over|list) (?:all )?(?:of )?your skills(?: in detail)?|what (?:types|kinds) of skills are there)$")
_IMPROVE = re.compile(_LEAD + r"(?:what (?:should|do|would|can) you (?:need to )?(?:improve|work on|get better at)(?: next| on| most)?|"
                      r"what (?:do you|would you) (?:need|want) to (?:improve|get better at)|what skills? (?:need|needs) (?:improving|improvement|work|work on)|"
                      r"what are you (?:weakest|worst|bad) at|where are you (?:weakest|struggling)|"
                      r"what (?:should|can) i (?:help you )?improve (?:for you|in you|about you)|what to improve (?:for|in) you|"
                      r"what (?:should|can) (?:i|we) (?:work on|improve) (?:for|with) you)$")
_WANT = re.compile(_LEAD + r"(?:(?:i was asking you,? )?what (?:would|do) you (?:like|want) to learn(?: next| about)?(?: to add to your (?:database|brain|skills|memory))?|"
                   r"what (?:should|could) (?:i|we) (?:teach you|have you learn)(?: next)?|what (?:else )?do you want to (?:know|study))$")
_ONE = re.compile(_LEAD + r"(?:tell me (?:more )?about|details (?:on|about)|explain|how (?:good|far along) is) your (?P<name>.+?) skill$")

_BUILT_IN_USE = {
    "hearing": "understanding your words right, even when the mic mishears",
    "conversation": "talking with you the way you talk",
    "projects": "starting and running your projects",
    "design": "turning your words into 3D parts",
    "engineering": "strength, physics and electrical answers for your builds",
    "wiring": "planning low-voltage wiring step by step",
    "pricing": "pricing parts for your budget",
    "testing": "testing designs before you build them",
    "math": "working out numbers you give me",
    "vision": "seeing who's here and what you're holding",
    "speaking": "saying things clearly, the way you like",
    "self-healing": "finding and fixing what breaks in me",
    "coding": "reading, writing and fixing code, mine too",
    "self-learning": "finding and finishing new skills on my own",
}
_LAST: dict = {"t": 0.0}


def _custom() -> dict:
    try:
        from silva.memory import skill_forge

        return skill_forge.custom_skills()
    except Exception:
        return {}


def _rows() -> dict:
    try:
        from silva.memory import learning

        return {r["key"]: r for r in learning.skills()}
    except Exception:
        return {}


def _kind(name: str) -> str:
    from silva.memory import skill_forge

    if skill_forge._CODE_TOPICS.search(name):
        return "coding"
    if skill_forge._SELF_TOPICS.search(name):
        return "about my own parts"
    if skill_forge._TALK_TOPICS.search(name):
        return "talking and language"
    try:
        if any(name.lower() in t.lower() or t.lower() in name.lower() for t in skill_forge._project_topics()):
            return "for your projects"
    except Exception:
        pass
    return "general knowledge"


def _sentence(text: str, limit: int = 160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "..."


def apply_words(name: str, skill: dict | None = None) -> str:
    """How she'd use one skill."""
    if skill is None:
        return f"I use it for {_BUILT_IN_USE.get(name, name)}."
    kind = _kind(skill.get("name", name))
    nice = skill.get("name", name)
    return {"coding": f"when you're coding or ask me for a program, I use {nice} to read, write and fix the code, and to understand my own",
            "about my own parts": f"{nice} is one of my own parts, so I use it to run and tune that part better",
            "talking and language": f"I use {nice} in how I talk and how I understand you",
            "for your projects": f"your project needs {nice}, so I use it when we design, price or build",
            }.get(kind, f"when you ask about {nice}, I answer from what I found, and I can bring it up when it helps") + "."


def learned() -> str:
    custom = _custom()
    rows = _rows()
    if not custom:
        used = sorted((r for r in rows.values() if r["solves"]), key=lambda r: -r["solves"])[:3]
        base = "I haven't finished any new skills yet, only my built-in ones"
        if used:
            base += ": " + ", ".join(f"{r['key']} ({r['solves']} of {r['goal']} solves)" for r in used)
        return base + ". Ask me to learn something, or approve the ones waiting on my Learning page."
    items = sorted(custom.items(), key=lambda kv: -float(kv[1].get("made", 0)))
    parts = []
    for key, s in items[:5]:
        facts = s.get("facts") or []
        who = "you asked me to" if s.get("by") == "you" else "I taught myself"
        example = f" For example: {_sentence(facts[0]['text'], 120)}" if facts else ""
        parts.append(f"{s['name']}, {len(facts)} facts, {who}.{example}")
    more = f" And {len(items) - 5} more." if len(items) > 5 else ""
    _LAST["t"] = time.time()
    return f"So far I've learned {len(items)} skill{'s' if len(items) != 1 else ''}. " + " ".join(parts) + more + \
        " Ask me how I'd apply them, or what I should improve."


def apply_all() -> str:
    custom = _custom()
    lines = [f"{s['name']}: {apply_words(k, s)}" for k, s in sorted(custom.items(), key=lambda kv: -float(kv[1].get("made", 0)))[:4]]
    rows = _rows()
    top = sorted((r for r in rows.values() if r["key"] in _BUILT_IN_USE and r["solves"]), key=lambda r: -r["solves"])[:2]
    lines += [f"{r['key']}: I use it for {_BUILT_IN_USE[r['key']]}" + "." for r in top]
    if not lines:
        return "I don't have learned skills to apply yet. My built-in ones I use every day: hearing, talking, math and seeing."
    return "Here's how I'd use them. " + " ".join(lines) + " Everything I learn is facts, so I use it right away without changing my code."


def types() -> str:
    custom = _custom()
    groups: dict[str, list[str]] = {}
    for _k, s in custom.items():
        groups.setdefault(_kind(s.get("name", "")), []).append(s["name"])
    mine = sum(1 for s in custom.values() if s.get("by") == "me")
    rows = _rows()
    built = [r for r in rows.values() if r["key"] in _BUILT_IN_USE]
    best = sorted((r for r in built if r["solves"]), key=lambda r: -r["solves"])[:3]
    text = f"I have {len(built)} built-in skills"
    if best:
        text += ", the strongest being " + ", ".join(f"{r['key']} at {r['solves']} of {r['goal']} solves" for r in best)
    text += "."
    if custom:
        text += f" On top of that, {len(custom)} learned skill{'s' if len(custom) != 1 else ''}: " + "; ".join(
            f"{kind}: {', '.join(names[:4])}" for kind, names in sorted(groups.items(), key=lambda kv: -len(kv[1]))) + "."
        text += (f" {mine} of them I taught myself by information gathering (looking things up on my own), "
                 f"and {len(custom) - mine} you asked me to learn.")
    text += " Each skill works toward 500 solves: with you, or by practising on my own."
    return text


def improve() -> str:
    rows = _rows()
    custom = _custom()
    weak = []
    for r in rows.values():
        if r["uses"] >= 5 and r["missed"] / max(1, r["uses"]) >= 0.2:
            weak.append((r["missed"] / r["uses"], f"{r['key']} (I get about {round(100 * r['missed'] / r['uses'])}% wrong)"))
    weak.sort(reverse=True)
    thin = [s["name"] for s in custom.values() if len(s.get("facts") or []) < 8]
    unused = [r["key"] for r in rows.values() if r["key"] in _BUILT_IN_USE and r["solves"] == 0]
    try:
        from silva.memory import learning

        waiting = len([p for p in learning.pending() if p["kind"] in ("skill", "skill_fact", "skill_idea")])
    except Exception:
        waiting = 0
    bits, mine, yours = [], [], []
    if weak:
        bits.append("My weakest: " + ", ".join(w for _s, w in weak[:3]) + ".")
        mine.append(f"practise {weak[0][1].split(' (')[0]} more on my own")
        yours.append(f"correct me when I get {weak[0][1].split(' (')[0]} wrong, so it counts")
    if thin:
        bits.append("Thin skills that need more facts: " + ", ".join(thin[:3]) + ".")
        mine.append("study those deeper (about 5 minutes each)")
    if unused:
        bits.append("Skills I haven't used with you yet: " + ", ".join(unused[:3]) + ".")
        yours.append(f"try my {unused[0]} skill")
    if waiting:
        yours.append(f"look at the {waiting} skill{'s' if waiting != 1 else ''} waiting for your OK on my Learning page")
    try:
        from silva.memory import self_ideas

        idea = self_ideas.ideas()[:1]
        if idea:
            yours.append(idea[0][0])
    except Exception:
        pass
    if not bits:
        bits.append("Nothing's weak right now: no skill is getting more than 1 in 5 wrong.")
    text = " ".join(bits)
    if mine:
        try:
            from silva.memory import skill_forge

            asked = skill_forge.only_when_asked()
        except Exception:
            asked = False
        text += (" When you tell me to, I'll " if asked else " What I'll do: ") + ", and ".join(mine) + "."
    if yours:
        text += " What you can do: " + "; ".join(yours[:3]) + "."
    return text


def one(name: str) -> str:
    name = name.strip().lower()
    custom = _custom()
    rows = _rows()
    hit = next(((k, s) for k, s in custom.items() if name in s["name"].lower() or s["name"].lower() in name), None)
    if hit:
        k, s = hit
        facts = s.get("facts") or []
        sources = sorted({f.get("source", "") for f in facts if f.get("source")})
        r = rows.get(k, {})
        return (f"{s['name']}: {len(facts)} facts from {', '.join(sources[:3]) or 'what I know'}. "
                f"{'You asked me to learn it' if s.get('by') == 'you' else 'I taught myself, by information gathering'}. "
                f"It's {_kind(s['name'])}. {r.get('solves', 0)} of {r.get('goal', 500)} solves. "
                + (f"Example: {_sentence(facts[0]['text'])} " if facts else "") + "How I'd use it: " + apply_words(k, s))
    key = next((k for k in _BUILT_IN_USE if k in name or name in k), None)
    if key:
        r = rows.get(key, {})
        return (f"My {key} skill is built in: {_BUILT_IN_USE[key]}. {r.get('solves', 0)} of {r.get('goal', 500)} solves"
                + (f", {r['missed']} missed" if r.get("missed") else "") + ".")
    return ""


def want_to_learn() -> str:
    """What she'd like to learn next: her own study list, and things you asked her that she couldn't answer."""
    picks = []
    try:
        from silva.memory import skill_forge

        data = skill_forge._study()
        picks += [w["topic"] for w in data.get("waiting") or []][:2]
        tried = set(data.get("curriculum_done", []))
        picks += [n for n in skill_forge.CURRICULUM if n not in tried and not skill_forge.find_skill(n)][:3]
    except Exception:
        pass
    if not picks:
        return "I'd like to learn more about what you're building. Tell me a topic, or say search the internet for something."
    return ("I'd like to learn " + ", ".join(picks[:4]) + ". Say learn and one of them, or search the internet for it and I'll write you a report. "
            "For now I only study when you ask, so I stay light.")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if _WANT.match(t):
        assistant.say(want_to_learn())
        return True
    if not t or "skill" not in t and not re.search(r"\b(?:apply|improve|better at|weakest|worst|struggling|learn(?:ed|t)?)\b", t):
        return False
    if _LEARNED.match(t):
        line = learned()
    elif _APPLY.match(t) and ("skill" in t or "learn" in t or time.time() - _LAST["t"] < 600):
        line = apply_all()
    elif _TYPES.match(t):
        line = types()
    elif _IMPROVE.match(t):
        line = improve()
    else:
        m = _ONE.match(t)
        line = one(m.group("name")) if m else ""
        if not line:
            return False
    _LAST["t"] = time.time()
    try:
        assistant.say(line, interruptible=True)
    except TypeError:
        assistant.say(line)
    return True
