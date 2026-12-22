"""Silva's task journal: every task you give her, from "on it" to done, step by step, kept so anyone can ask later.

  When you give her a task      she says "On it" and starts a journal entry.
  While she works               every step is written down; every 90 seconds or so she says what she's on
                                ("Still working on the rep counter: testing try 2").
  When she's done               she says what she did and how, and shows every step in a window (by category).
  If she gets stuck             the entry says how far she got and why:
                                  - the internet went down: she waits, and when it's back she asks the owner
                                    whether to continue where she left off
                                  - her coding model (Ollama) wasn't running: the same, when it's back
                                  - she closed (or was closed) mid-task: next start-up, she asks the same
                                  - it just didn't work: she asks you for more to go on
                                Only the owner's "continue" picks it back up.
  Ask any time (any user)       "how did you do it", "walk me through it step by step", "show me the steps",
                                "list your tasks", "what was task 3", "what are you working on",
                                "what was the task you got stuck on and how far did you get",
                                "continue" / "resume the task", "cancel the task".
Stored in ~/.silva/memory/task_journal.json (the last 200 tasks).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time

from silva.config import CONFIG_DIR, load_config

STORE = CONFIG_DIR / "memory" / "task_journal.json"
_LOCK = threading.RLock()
_STATE: dict = {"assistant": None, "thread": None, "last_beat": {}, "asked": {}, "checked_startup": False}
WAITING = ("stuck", "waiting_internet", "waiting_model", "interrupted")


# ------------------------------------------------------------------ the journal
def _load() -> list[dict]:
    try:
        rows = json.loads(STORE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-200:], indent=1), encoding="utf-8")
    os.replace(tmp, STORE)


def _who() -> str:
    try:
        from silva.users.manager import get_active_user

        u = get_active_user()
        return str(u.get("name") or u.get("display_name") or "you")
    except Exception:
        return "you"


def _update(task_id: str, fn) -> dict | None:
    with _LOCK:
        rows = _load()
        for row in rows:
            if row["id"] == task_id:
                fn(row)
                _save(rows)
                return dict(row)
    return None


def get(task_id: str) -> dict | None:
    return next((r for r in _load() if r["id"] == task_id), None)


def begin(kind: str, title: str, *, asked: str = "", resume: dict | None = None, ref: str = "", say: bool = True) -> str:
    """A new task. Returns its id."""
    with _LOCK:
        rows = _load()
        number = (max((int(r.get("n", 0)) for r in rows), default=0) + 1)
        task_id = f"J{number}-{int(time.time() * 1000)}"  # the number makes it unique even in the same millisecond
        rows.append({"id": task_id, "n": number, "kind": kind, "title": title[:160], "asked": asked[:300], "by": _who(),
                     "status": "running", "steps": [], "result": "", "stuck": "", "resume": resume or {}, "ref": ref,
                     "started": time.time(), "ended": 0.0, "pid": os.getpid()})
        _save(rows)
    if say:
        _say(f"On it: {title}. I'll keep you posted, and I'll walk you through it when it's done.")
    return task_id


def step(task_id: str, text: str) -> None:
    if not task_id:
        return
    _update(task_id, lambda r: r["steps"].append({"t": round(time.time(), 1), "text": str(text)[:300]}) if
            not r["steps"] or r["steps"][-1]["text"] != str(text)[:300] else None)


def by_ref(ref: str) -> str:
    row = next((r for r in reversed(_load()) if r.get("ref") == ref), None)
    return row["id"] if row else ""


def set_ref(task_id: str, ref: str) -> None:
    _update(task_id, lambda r: r.update(ref=ref))


def finish(task_id: str, result: str, *, say: bool = True, show: bool = True) -> None:
    row = _update(task_id, lambda r: r.update(status="done", result=str(result)[:600], ended=time.time(), stuck=""))
    if not row:
        return
    if say:
        steps = row["steps"]
        how = (" Here's how I got there: " + "; then ".join(s["text"].rstrip(".") for s in steps[:4])
               + (f"; and {len(steps) - 4} more steps" if len(steps) > 4 else "") + ".") if steps else ""
        _say(f"Done: {row['title']}. {result}{how} Say walk me through it any time to go over every step.")
    if show:
        show_window([row])


def stuck(task_id: str, reason: str, *, why: str = "other") -> None:
    """why: "internet", "model" (her coding model wasn't running), "closed", or "other"."""
    status = {"internet": "waiting_internet", "model": "waiting_model", "closed": "interrupted"}.get(why, "stuck")
    _update(task_id, lambda r: (r.update(status=status, stuck=str(reason)[:300], ended=time.time()),
                                r["steps"].append({"t": round(time.time(), 1), "text": f"Stopped here: {reason}"})))


def cancel(task_id: str) -> None:
    _update(task_id, lambda r: r.update(status="cancelled", ended=time.time()))


# ------------------------------------------------------------------ telling you
def _say(text: str) -> None:
    a = _STATE.get("assistant")
    if a is None or not text:
        return
    try:
        a.say(text, interruptible=True)
    except TypeError:
        a.say(text)
    except Exception:
        pass


def _ago(t: float) -> str:
    s = max(0, int(time.time() - float(t or 0)))
    if s < 90:
        return "just now"
    if s < 5400:
        return f"{s // 60} minutes ago"
    if s < 172800:
        return f"{s // 3600} hours ago"
    return time.strftime("on %A, %B %d", time.localtime(float(t)))


def _status_words(row: dict) -> str:
    return {"running": "still working on it", "done": "done", "stuck": "stuck", "waiting_internet": "waiting for the internet",
            "waiting_model": "waiting for my coding model", "interrupted": "stopped when I closed", "cancelled": "cancelled",
            "resumed": "picked back up"}.get(row["status"], row["status"])


def as_guide(row: dict) -> dict:
    """One task as a window page: categories like the command list."""
    started = time.strftime("%B %d at %I:%M %p", time.localtime(row["started"])).replace(" 0", " ")
    cats = [("The task", [row["title"], f"Asked by {row.get('by') or 'you'}, {started}" + (f': "{row["asked"]}"' if row.get("asked") else ""),
                          f"Status: {_status_words(row)}"])]
    steps = row.get("steps") or []
    cats.append(("What I did, step by step", [f"{i}. {s['text']}  ({time.strftime('%I:%M:%S %p', time.localtime(s['t'])).lstrip('0')})"
                                              for i, s in enumerate(steps, 1)] or ["No steps written down yet."]))
    if row.get("result"):
        cats.append(("Result", [row["result"]]))
    if row["status"] in WAITING:
        cats.append(("Where I got to", [f"Step {len(steps)} of the task: {steps[-1]['text'] if steps else 'the very start'}",
                                        f"Why I stopped: {row.get('stuck') or 'I was closed'}",
                                        'Say "continue" (the owner) and I\'ll pick it up where I left off, or "cancel the task".']))
    return {"title": f"#{row['n']} {row['title']}", "slug": row["id"], "categories": cats}


def show_window(rows: list[dict]) -> bool:
    guides = [as_guide(r) for r in rows]
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        popup = load_gui_module_from_disk("silva.gui.program_guide_popup")
        if popup is not None:
            return bool(popup.show_program_guide(guides, title="Silva tasks", header="Tasks: what I did, step by step"))
    except Exception:
        pass
    try:
        from silva.gui.program_guide_popup import show_program_guide

        return bool(show_program_guide(guides, title="Silva tasks", header="Tasks: what I did, step by step"))
    except Exception:
        return False


def walk_through(row: dict, limit: int = 8) -> str:
    steps = row.get("steps") or []
    if not steps:
        return f"For {row['title']} I haven't written any steps down yet."
    words = [f"Step {i}: {s['text'].rstrip('.')}" for i, s in enumerate(steps[:limit], 1)]
    more = f" And {len(steps) - limit} more on your screen." if len(steps) > limit else ""
    return (f"Here's {row['title']}, {_status_words(row)}, from {_ago(row['started'])}. " + ". ".join(words) + "." + more
            + (f" Result: {row['result']}" if row.get("result") else ""))


# ------------------------------------------------------------------ picking it back up
def _online() -> bool:
    try:
        from silva.memory import skill_forge

        return bool(skill_forge._online())
    except Exception:
        return False


def _model_up() -> bool:
    try:
        import requests

        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        requests.get(url + "/api/version", timeout=3)
        return True
    except Exception:
        return False


def resume(row: dict) -> bool:
    """Pick a task back up where it stopped. True if it started again."""
    a = _STATE.get("assistant")
    info = row.get("resume") or {}
    kind = info.get("kind") or row.get("kind")
    _update(row["id"], lambda r: (r.update(status="running", stuck="", pid=os.getpid()),
                                  r["steps"].append({"t": round(time.time(), 1), "text": "Picked it back up where I left off."})))
    try:
        if kind == "program":
            from silva.memory import tasks

            notes = [s["text"] for s in (row.get("steps") or []) if s["text"].startswith("Tested try")][-2:]
            tasks.start(a, info.get("goal") or row["title"], base=info.get("base", ""), journal=row["id"], notes=notes)
            return True
        if kind == "research":
            from silva.memory import research_report

            research_report.run(a, info.get("topic") or row["title"], row["id"])
            return True
        if kind == "skill":
            topic = info.get("topic") or row["title"]

            def work() -> None:
                from silva.memory import learning, skill_forge

                from silva.memory import work_gate

                work_gate.wait_turn(row["id"])
                try:
                    got = skill_forge.figure_out(topic, by="you", why="you asked", journal=row["id"])
                finally:
                    work_gate.done(row["id"])
                if got:
                    finish(row["id"], f"My {topic} skill is ready with {len(got['data']['facts'])} facts, waiting on my Learning page for your OK.",
                           say=True, show=True)
                    learning._ask(got)
                elif not _online():
                    stuck(row["id"], "the internet went down again", why="internet")
                else:
                    stuck(row["id"], f"I couldn't find anything about {topic}")

            threading.Thread(target=work, name="silva-task-resume", daemon=True).start()
            return True
    except Exception as exc:
        stuck(row["id"], f"it wouldn't start again: {exc}")
        return False
    _update(row["id"], lambda r: r.update(status="stuck", stuck="I don't know how to pick this kind of task back up on my own."))
    return False


def _owner() -> bool:
    try:
        from silva.users.manager import is_owner

        return bool(is_owner())
    except Exception:
        return True


def _ask_to_continue(row: dict, why: str) -> None:
    last = time.time() - _STATE["asked"].get(row["id"], 0)
    if last < 1800:
        return  # asked in the last half hour already
    _STATE["asked"][row["id"]] = time.time()
    done = _real_steps(row)
    where = (f"and got through {len(done)} step{'s' if len(done) != 1 else ''}, the last one: {done[-1]['text'].rstrip('.')}"
             if done else "but I hadn't finished the first step yet")
    _say(f"{why} I was on task {row['n']}, {row['title']}, {where}. "
         "Say continue and I'll pick it up where I left off, or say cancel the task.")


def _real_steps(row: dict) -> list[dict]:
    return [s for s in row.get("steps") or [] if not s["text"].startswith(("Stopped here", "Picked it back up"))]


def _watch() -> None:
    time.sleep(25)
    if not _STATE["checked_startup"]:  # tasks that were still running when she closed
        _STATE["checked_startup"] = True
        for row in _load():
            if row["status"] == "running" and int(row.get("pid") or 0) != os.getpid():
                stuck(row["id"], "I was closed (or updated with a restart) before I finished", why="closed")
                _ask_to_continue(get(row["id"]) or row, "Before I closed, I hadn't finished something.")
    while True:
        try:
            a = _STATE.get("assistant")
            idle = a is not None and not any(bool(getattr(a, n, False)) for n in ("_asleep", "_speaking", "_answering_user"))
            gap = float(load_config().get("task_update_seconds", 90) or 0)
            for row in _load():
                if row["status"] == "running" and gap and idle and int(row.get("pid") or 0) == os.getpid():
                    if time.time() - row["started"] > 45 and time.time() - _STATE["last_beat"].get(row["id"], row["started"]) > gap:
                        _STATE["last_beat"][row["id"]] = time.time()
                        steps = row.get("steps") or []
                        _say(f"Still working on {row['title']}" + (f": {steps[-1]['text'].rstrip('.')}." if steps else "."))
                elif row["status"] == "waiting_internet" and idle and _online():
                    _ask_to_continue(row, "The internet's back.")
                elif row["status"] == "waiting_model" and idle and _model_up():
                    _ask_to_continue(row, "My coding model is running again.")
        except Exception:
            pass
        time.sleep(15)


def start(assistant) -> None:
    _STATE["assistant"] = assistant
    t = _STATE.get("thread")
    if t is None or not t.is_alive():
        _STATE["thread"] = threading.Thread(target=_watch, name="silva-task-journal", daemon=True)
        _STATE["thread"].start()


# ------------------------------------------------------------------ talking
_L = r"^(?:(?:ok|okay|so|hey|silva|and|now|wait|um)[, ]+)*(?:can you |could you |please )?"
_STEPS = re.compile(_L + r"(?:how did you (?:do|finish|complete|make|get) (?:it|that|this|the task)(?: done)?|"
                    r"walk me through (?:it|that|this|the (?:last )?task|what you did|the steps)(?: step by step| again)?|"
                    r"(?:show|tell|give) me (?:the|your|all the) steps|lay (?:it|that) out(?: step by step)?|"
                    r"go (?:over|through) (?:it|that|the (?:last )?task)(?: step by step| again)?|what steps did you take|"
                    r"what did you do (?:for|on) (?:it|that|the (?:last )?task)|step by step(?: please)?)$")
_LIST = re.compile(_L + r"(?:(?:list|show me|show|what are) (?:all )?(?:your|the|my) (?:tasks|task history|past tasks)|"
                   r"what tasks have you (?:done|finished|worked on|completed)(?: so far)?|task history)$")
_ONE = re.compile(_L + r"(?:what was|tell me about|show me|walk me through) task (?:number )?(?P<n>\d+)$")
_STUCK = re.compile(_L + r"(?:what (?:was|is) the task (?:that )?you (?:got|were|are|get) stuck on|what task did you get stuck on|"
                    r"where did you get stuck|how far did you get)(?:.*)?$")
_NOW = re.compile(_L + r"(?:what (?:task )?are you (?:working on|doing)|how(?:'s| is) (?:the|my|that) task (?:going|coming along)|"
                  r"are you (?:done|finished)(?: yet)?(?: (?:with (?:it|the task)|looking))?(?: or no(?:t)?)?|"
                  r"how close are you(?: (?:until|to|from) (?:you'?re |being )?(?:done|finished))?(?: with (?:it|the task|the program))?|"
                  r"is that all you'?re working on|how much longer(?: (?:on|for) (?:it|the task))?)(?: right now| now)?$")
_NOTIFY = re.compile(_L + r"(?:\w+,? )?let me know when (?:it'?s|it is|the (?:project|program|task|research) is|you'?re) (?:done|finished|ready)$")
_CONTINUE = re.compile(r"^(?:(?:yes|yeah|ok|okay|silva|please|go ahead and)[, ]+)*(?:continue|resume|keep going|carry on|pick it (?:back )?up|"
                       r"finish it|continue (?:the|my|that|your) task|resume (?:the|my|that|your) task|continue where you left off|"
                       r"pick up where you left off)(?: please| now)?$")
_CANCEL = re.compile(r"^(?:(?:no|ok|okay|silva)[, ]+)*(?:cancel|forget|drop|stop|abandon) (?:the|that|this|your|my) task$")


def _latest(rows: list[dict], statuses=None) -> dict | None:
    for row in reversed(rows):
        if statuses is None or row["status"] in statuses:
            return row
    return None


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t:
        return False
    _STATE["assistant"] = _STATE["assistant"] or assistant
    rows = _load()
    say = assistant.say
    if _CONTINUE.match(t):
        row = _latest(rows, WAITING)
        if row is None:
            return False  # nothing waiting: "continue" means something else
        if not _owner():
            say("Only the owner can tell me to pick a task back up.")
            return True
        if row["status"] == "waiting_internet" and not _online():
            say(f"The internet's still down, so I can't continue {row['title']} yet. I'll ask again when it's back.")
            return True
        if row["status"] == "waiting_model" and not _model_up():
            say("My coding model still isn't running. Start the Ollama app, and I'll ask again when it's up.")
            return True
        say(f"Picking {row['title']} back up where I left off.")
        resume(row)
        return True
    if _CANCEL.match(t):
        row = _latest(rows, WAITING + ("running",))
        if row is None:
            return False
        cancel(row["id"])
        say(f"Okay, I cancelled task {row['n']}, {row['title']}. It stays in my task list if you want to look at it.")
        return True
    if _STUCK.match(t):
        row = _latest(rows, WAITING)
        if row is None:
            say("I'm not stuck on anything. Every task I was given got finished or cancelled.")
            return True
        done = _real_steps(row)
        say(f"Task {row['n']}, {row['title']}, from {_ago(row['started'])}. I got through {len(done)} step{'s' if len(done) != 1 else ''}"
            + (f", the last one: {done[-1]['text'].rstrip('.')}" if done else "")
            + f". I couldn't finish because {row.get('stuck') or 'I was closed'}. Say continue and I'll pick it up from there.")
        show_window([row])
        return True
    if _NOW.match(t):
        row = _latest(rows, ("running",))
        if row is None:
            return False  # nothing running: let her other answers ("what are you working on") take it
        steps = row.get("steps") or []
        say(f"I'm working on {row['title']}, started {_ago(row['started'])}. I'm on step {len(steps)}"
            + (f": {steps[-1]['text'].rstrip('.')}." if steps else ".") + " I won't stop until it's done.")
        return True
    if _NOTIFY.match(t):
        row = _latest(rows, ("running",))
        if row is None:
            return False
        say(f"I will. As soon as {row['title']} is done, I'll tell you what I did, step by step.")
        return True
    m = _ONE.match(t)
    if m:
        row = next((r for r in rows if r.get("n") == int(m.group("n"))), None)
        if row is None:
            say(f"I don't have a task {m.group('n')}.")
            return True
        say(walk_through(row))
        show_window([row])
        return True
    if _STEPS.match(t):
        row = _latest(rows)
        if row is None:
            return False
        say(walk_through(row))
        show_window([row])
        return True
    if _LIST.match(t):
        if not rows:
            say("You haven't given me any tasks yet.")
            return True
        recent = list(reversed(rows))[:3]
        say(f"I've had {len(rows)} task{'s' if len(rows) != 1 else ''}. The latest: "
            + "; ".join(f"task {r['n']}, {r['title']}, {_status_words(r)}" for r in recent)
            + ". They're all on your screen with every step.")
        show_window(list(reversed(rows))[:60])
        return True
    return False
