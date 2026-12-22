"""Everything Silva has learned from you, in one list, so you can delete anything she got wrong
(a mishear you said yes to by accident, a wrong name for something she saw, a word she stopped using).

Each row: {"id", "kind", "title", "detail", "t"}. forget(id) takes it out right away (no "update" needed).
Kinds:
  code     - approved on the Learning page (word meanings, replies, facts, speech swaps, skills)
  hearing  - "when I hear X you mean Y" fixes from the hearing coach
  phrase   - replies she learned for phrases
  thing    - things she can see (her vision training pictures)
  wording  - words she stopped using because you reacted badly
  skill    - knowledge skills (facts she looked up and you approved, or taught herself)
  circuit  - wiring guides you built with her (silva/knowledge/circuits.py)

explain(row) says, in plain words, what it is, HOW she learned it and what it changes.
"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import time


def _code_rows() -> list[dict]:
    from silva.memory import learning

    rows = []
    for p in learning.proposals():
        if p.get("status") == "approved":
            rows.append({"id": f"code:{p['id']}", "kind": "code", "title": p["title"],
                         "detail": f"{p.get('skill', '')} · approved", "t": float(p.get("decided") or p.get("t") or 0)})
    return rows


def _hearing_rows(user: str) -> list[dict]:
    from silva.conversation import hearing_coach

    return [{"id": f"hearing:{p['heard']}", "kind": "hearing", "title": f'Hear "{p["heard"]}" as "{p["meant"]}"',
             "detail": "hearing fix", "t": float(p.get("t") or 0)} for p in hearing_coach.learned(user)]


def _phrase_rows(user: str) -> list[dict]:
    from silva.conversation import learned_phrases

    rows = []
    for item in learned_phrases.list_learned(user_id=user, limit=500):
        text = str(item.get("text") or "")
        rows.append({"id": f"phrase:{text}", "kind": "phrase", "title": f'When you say "{text}"',
                     "detail": f'I reply: {str(item.get("reply") or "")[:80]}', "t": _when(item)})
    return rows


def _when(item: dict) -> float:
    from datetime import datetime

    for key in ("updated_at", "created_at"):
        try:
            return datetime.fromisoformat(str(item.get(key))).timestamp()
        except Exception:
            continue
    return 0.0


def current_user() -> str:
    try:
        from silva.users.manager import get_active_user

        return str(get_active_user().get("id") or "guest")
    except Exception:
        return "guest"


def _thing_rows() -> list[dict]:
    from silva.vision import eyes

    rows = []
    things = eyes.TRAINING / "things"
    for folder in sorted(things.iterdir()) if things.exists() else []:
        pics = list(folder.glob("*.jpg"))
        if not folder.is_dir() or not pics:
            continue
        name = folder.name.replace("_", " ")
        try:
            name = json.loads(sorted(folder.glob("*.json"))[-1].read_text(encoding="utf-8")).get("name") or name
        except Exception:
            pass
        rows.append({"id": f"thing:{folder.name}", "kind": "thing", "title": f"I can see: {name}",
                     "detail": f"{len(pics)} picture{'s' if len(pics) != 1 else ''}", "t": max(p.stat().st_mtime for p in pics)})
    return rows


def _wording_rows(user: str) -> list[dict]:
    from silva.conversation import speech_style

    u = speech_style._user(speech_style._load(), user)
    return [{"id": f"wording:{w}", "kind": "wording", "title": f'Stopped saying "{w}"', "detail": "you reacted badly to it", "t": 0.0}
            for w in u.get("avoid") or []]


def _skill_rows() -> list[dict]:
    from silva.memory import skill_forge

    rows = []
    for key, sk in skill_forge.custom_skills().items():
        facts = sk.get("facts") or []
        rows.append({"id": f"skill:{key}", "kind": "skill", "title": f"Skill: {sk.get('name') or key}",
                     "detail": f"{len(facts)} fact{'s' if len(facts) != 1 else ''}" + (" · self-taught" if sk.get("by") == "me" else ""),
                     "t": float(sk.get("checked") or sk.get("made") or 0)})
    return rows


def _circuit_rows() -> list[dict]:
    from silva.knowledge import circuits

    return [{"id": f"circuit:{g['slug']}", "kind": "circuit", "title": f"Wiring guide: {g['name']}",
             "detail": f"step {g.get('at', 0) + 1} of {len(g.get('steps') or [])}" + (" · finished" if g.get("done") else ""),
             "t": float(g.get("t") or 0)} for g in circuits.saved()]


def _program_rows() -> list[dict]:
    from silva.memory import tasks

    return [{"id": f"program:{r['slug']}", "kind": "program", "title": f"Program: {r['title']} (version {r['version']})",
             "detail": r["goal"][:80], "t": r["t"]} for r in tasks.programs()]


def everything(user: str = "guest") -> list[dict]:
    """Newest first."""
    rows: list[dict] = []
    for part in (_code_rows, lambda: _hearing_rows(user), lambda: _phrase_rows(user), _thing_rows, lambda: _wording_rows(user),
                 _skill_rows, _circuit_rows, _program_rows):
        try:
            rows += part()
        except Exception:
            continue
    return sorted(rows, key=lambda r: -r["t"])


def forget(row_id: str, user: str = "guest") -> str:
    """Delete one learned thing. -> what was forgotten ("" if not found)."""
    kind, _sep, key = str(row_id).partition(":")
    if kind == "code":
        from silva.memory import learning

        item = learning.forget(key)
        if not item:
            return ""
        try:  # take effect now, not after "update"
            from silva.memory import learned_commands

            importlib.reload(learned_commands)
        except Exception:
            pass
        if item.get("kind") == "hearing" or item.get("skill") == "hearing":
            try:
                from silva.conversation import hearing_coach

                hearing_coach.forget(item.get("data", {}).get("user") or user, item.get("data", {}).get("heard", ""))
            except Exception:
                pass
        return item["title"]
    if kind == "hearing":
        from silva.conversation import hearing_coach

        return f'hearing "{key}" as something else' if hearing_coach.forget(user, key) else ""
    if kind == "phrase":
        from silva.conversation import learned_phrases

        ok, _msg = learned_phrases.forget(key, user_id=user)
        return f'my reply to "{key}"' if ok else ""
    if kind == "thing":
        from silva.vision import eyes

        folder = eyes.TRAINING / "things" / key
        if not folder.exists() or "/" in key or "\\" in key or key in ("", ".", ".."):
            return ""
        shutil.rmtree(folder, ignore_errors=True)
        try:
            if eyes.running():
                eyes.send_command("reload", timeout=3.0)
        except Exception:
            pass
        return key.replace("_", " ")
    if kind == "skill":
        from silva.memory import skill_forge

        data = skill_forge.custom_skills()
        name = (data.get(key) or {}).get("name") or key
        return skill_forge.forget_skill(name) or ""
    if kind == "circuit":
        from silva.knowledge import circuits

        return circuits.forget(key)
    if kind == "program":  # moved aside, not destroyed: my_programs/_deleted/<name>
        from silva.memory import tasks

        folder = tasks.KEEP_DIR / key
        if not folder.exists() or "/" in key or "\\" in key or key in ("", ".", "..", "_deleted"):
            return ""
        bin_ = tasks.KEEP_DIR / "_deleted"
        bin_.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(bin_ / f"{key}_{int(time.time())}"))
        return f"the {key.replace('_', ' ')} program (moved to my_programs/_deleted)"
    if kind == "wording":
        from silva.conversation import speech_style

        with speech_style._LOCK:
            data = speech_style._load()
            u = speech_style._user(data, user)
            if key not in u["avoid"]:
                return ""
            u["avoid"] = [w for w in u["avoid"] if w != key]
            speech_style._save(data)
        return f'not saying "{key}"'
    return ""


def explain(row: dict, user: str = "guest") -> str:
    """What it is, how she learned it, and what it changes, in a few plain sentences."""
    kind, _sep, key = row["id"].partition(":")
    when = f" on {stamp(row['t'])}" if row.get("t") else ""
    if kind == "code":
        from silva.memory import learning

        p = next((x for x in learning.proposals() if x["id"] == key), None)
        if not p:
            return row["title"] + "."
        how_learned = {"alias": "You had to say something twice, so I offered to learn what you meant, and you said yes",
                       "reply": "You taught me how to answer those words, and you said yes",
                       "fact": "You told me to remember it, and you said yes",
                       "speech": "You told me how you want me to talk, and you said yes",
                       "skill": "I looked it up, and you approved it", "hearing": "I misheard you, you corrected me, and you said yes"}
        return (f"{p['title']}. How I learned it: {how_learned.get(p['kind'], 'you approved it on my Learning page')}{when}. "
                f"What it changes: {p.get('improves', '')} How it works: {p.get('how', '')}").strip()
    if kind == "hearing":
        return (f"{row['title']}. How I learned it: I misheard you{when}, you told me what you really said, and you said yes when "
                "I asked to remember it. What it changes: when I hear those words from you, I use what you meant, and my speech "
                "recognizer expects them from you.")
    if kind == "phrase":
        return (f"{row['title']}, {row['detail'][0].lower() + row['detail'][1:]}. How I learned it: you taught me that reply{when}. "
                "What it changes: when you say exactly those words in a chat, I answer with that reply.")
    if kind == "thing":
        return (f"{row['title']}. How I learned it: you held it up or pointed at it and told me what it is{when}; I kept "
                f"{row['detail']}. What it changes: I recognise it by its shape and colour, in any light, even when you don't say what it is.")
    if kind == "wording":
        return (f"{row['title']}. How I learned it: you reacted badly right after I said it. What it changes: I leave those words out.")
    if kind == "skill":
        from silva.memory import skill_forge

        sk = skill_forge.custom_skills().get(key) or {}
        facts = sk.get("facts") or []
        sources = sorted({str(f.get("source", "")) for f in facts if f.get("source")})[:3]
        first = facts[0]["text"] if facts else ""
        return (f"{row['title']}. How I learned it: " + ("I taught myself, by looking it up" if sk.get("by") == "me" else "you asked me to, so I looked it up")
                + (f" from {', '.join(sources)}" if sources else "") + f", and you approved it. I have {len(facts)} facts."
                + (f" The first one: {first}" if first else ""))
    if kind == "program":
        from silva.memory import tasks

        meta = tasks._program_meta(key)
        return (f"{row['title']}. How I made it: you asked for {meta.get('goal', key)}; I wrote it with my coding model, tested it on "
                f"its own (fixing errors until it worked), and you said keep it. It's in my_programs, {key}: double-click its Open file, "
                "or say open it. Say expand it to have me build the next version.")
    if kind == "circuit":
        from silva.knowledge import circuits

        g = circuits.load(key) or {}
        return (f"{row['title']}. How I learned it: we worked through it together, step by step, from my electrical rules "
                f"(Ohm's law, wire sizes, motor and battery limits). You're on {row['detail']}. Say \"continue the {g.get('name', key)} wiring\" "
                "to pick it back up.")
    return row["title"] + "."


_ASK_ALL = re.compile(r"^(?:(?:silva|hey silva|so|okay|ok|and)[, ]+)*(?:what (?:have|did) you (?:learned?|learnt|been learning)(?: (?:so far|lately|recently|today|from me))?|"
                      r"what(?:'s| is) (?:new )?(?:that )?you(?:'ve| have) learned|tell me what you(?:'ve| have)? learned|"
                      r"what do you know now|what are you learning|what did you learn (?:recently|lately|today)|"
                      r"what have you recently learned)(?: and how)?(?: from your skills)?$")
_ASK_ONE = re.compile(r"^(?:(?:silva|so|okay|ok|and)[, ]+)*(?:(?:explain|tell me (?:more )?about|how did you learn|details (?:on|about|of)|"
                      r"go into detail (?:on|about))) (?:(?:number|the) )?(?P<n>\d+|one|two|three|four|five|first|second|third|fourth|fifth|"
                      r"last|that|it|that one|the last one|the first one)(?: one)?$|^how did you learn (?:that|it)$|"
                      r"^(?:explain|tell me about|how did you learn) (?P<what>.{3,60})$")
_LAST_LIST: dict = {"rows": [], "t": 0.0}
_NUM = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4, "fourth": 4, "five": 5, "fifth": 5}


def handle(assistant, text: str, say) -> bool:
    """"What have you learned?" (and how) / "explain number 2" / "how did you learn that"."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .?!")
    user = current_user()
    if _ASK_ALL.match(t):
        rows = everything(user)
        if not rows:
            say(assistant, "Nothing yet. When you teach me words, names of things, replies or facts, they show up on my Learning page.")
            return True
        kinds = {}
        for r in rows:
            kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        names = {"code": "learned meanings and replies", "hearing": "hearing fixes", "phrase": "phrase replies", "thing": "things I can see",
                 "wording": "words I stopped saying", "skill": "knowledge skills", "circuit": "wiring guides", "program": "programs"}
        summary = ", ".join(f"{n} {names[k]}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
        top = rows[:5]
        _LAST_LIST.update(rows=top, t=time.time())
        lines = " ".join(f"{i}. {r['title']}." for i, r in enumerate(top, 1))
        say(assistant, f"So far I've learned {len(rows)} things: {summary}. The newest: {lines} Say \"explain number 2\" and I'll tell "
                       "you how I learned it and what it changes. Everything's on my Learning page, where you can delete anything wrong.")
        try:
            from silva import screen_link

            screen_link.send("learning")
        except Exception:
            pass
        return True
    m = _ASK_ONE.match(t)
    if m and (time.time() - _LAST_LIST["t"] < 900 or m.groupdict().get("what")):
        rows = _LAST_LIST["rows"] or everything(user)[:5]
        pick = None
        if m.groupdict().get("what"):
            words = {w for w in m.group("what").split() if len(w) > 3} - {"that", "your", "what", "does", "work", "works", "this",
                                                                            "with", "from", "about", "into", "they", "them", "learn"}
            pick = max(everything(user), key=lambda r: len(words & set(r["title"].lower().replace('"', "").split())), default=None)
            if pick and not words & set(pick["title"].lower().replace('"', "").split()):
                return False  # not about something she learned
        else:
            n = m.group("n") or "that"
            idx = int(n) if n.isdigit() else _NUM.get(n, len(rows) if "last" in n else 1)
            pick = rows[max(0, min(len(rows), idx) - 1)] if rows else None
        if pick:
            say(assistant, explain(pick, user))
            return True
    return False


def stamp(t: float) -> str:
    return time.strftime("%b %d", time.localtime(t)) if t else ""
