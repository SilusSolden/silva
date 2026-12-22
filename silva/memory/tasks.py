"""Tasks: "make me a program that renames my photos by date", "write a script that ..." and she keeps
working at it until it works, within limits, then shows you a test and watches how you react.

How she works on one:
  1. Writes the program with the local coding model (Ollama, small model, processor only).
  2. Checks it before running: no deleting files, no running other programs, no changing Windows settings.
  3. Runs it in its own folder (~/.silva/tasks/<task>/), never in yours, for at most 30 seconds.
  4. If it fails, she reads the error and tries again (up to 6 tries by default, setting "task_attempts").
  5. When it works she shows you the test (on her screen and out loud) and watches your reaction: what you
     say, what you type, and, if her eyes are on, your face (a smile or a frown).
  6. Nothing is kept without your yes. "Yes" makes it a real program: its own folder in silva/my_programs/<name>/
     with main.py (the code, yours to edit), an "Open <name>.bat" you can double-click, a README, and older
     versions in versions/. "Change it so ..." makes her try again with your note. What you liked or didn't is
     remembered for next time.

Also:
  - "how long will it take?" / "how's the program coming?": which try she's on, a percentage and about how long,
    or the error she's fixing
  - she keeps working while she sleeps; the finished test waits on her Learning page (Keep / Drop), and she tells
    you about it when she wakes
  - "expand the drawing program so it saves pictures": she builds the next version from main.py as it is now
    (your own edits included), tests it, and asks again
  - "open my drawing program": it runs (live with her eyes if it uses them) until you close it
  - programs are tied into her: silva_view (what her eyes see, drawing on her windows) and silva_link
    (make her say something, ask her a question, show a note on her screen)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

TASK_DIR = CONFIG_DIR / "tasks"
TASKS_FILE = TASK_DIR / "tasks.json"
KEEP_DIR = Path(__file__).resolve().parents[2] / "my_programs"
_STATE: dict = {"asking": "", "until": 0.0, "busy": False}
_RUNNING: dict = {}   # id -> the task dict the worker is using (so your changes reach it mid-build)

_VISION_GOAL = re.compile(r"\b(?:camera|vision|visual|glass|mirror|hud|webcam|hands?|fingers?|face|faces|body|pose|posture|"
                          r"gestures?|wave|waving|holding|reps?|squats?|push ?ups?|jumping|tracking|track|points?|skeleton|eyes)\b")
VIEW_HELPER = '''"""silva_view: lets this program see what Silva's eyes see and draw on her visual / glass window.

    import silva_view as sv
    state = sv.read_state()          # everything her eyes see right now (a dict), {} if her eyes are off
    sv.hands()                       # [{"side": "Right", "gesture": "open hand", "fingers": 5, "points": [[x, y] x21]}]
    sv.body()                        # [[x, y, confidence] x17] for the main person (nose, eyes, ears, shoulders,
                                     #  elbows, wrists, hips, knees, ankles), or []
    sv.people()                      # faces: [{"name", "face": [x0, y0, x1, y1], "expression": {...}}]
    sv.held()                        # what's in your hands: [{"label", "box"}]
    sv.show([sv.text(0.05, 0.1, "Reps: 3"), sv.box(0.2, 0.2, 0.5, 0.6), sv.line(..), sv.dot(x, y)], window="both")
    sv.clear()
Positions are 0..1 across and down the camera picture. Drawings show on the visual and/or the glass window
("visual", "glass" or "both") and disappear 5 seconds after the last show().
"""
import json
import os
import time
from pathlib import Path

_DIR = Path(os.environ.get("SILVA_VISION_DIR", "."))


def read_state():
    try:
        data = json.loads((_DIR / "state.json").read_text(encoding="utf-8"))
        return data if time.time() - float(data.get("time", 0)) < 5 else {}
    except Exception:
        return {}


def hands():
    return read_state().get("hands") or []


def body():
    pts = read_state().get("body_points") or []
    return pts[0] if pts else []


def people():
    return read_state().get("people") or []


def held():
    return read_state().get("held") or []


def text(x, y, words, color="#3fe0ff"):
    return {"kind": "text", "x": x, "y": y, "text": str(words), "color": color}


def box(x0, y0, x1, y1, color="#5dffa0"):
    return {"kind": "box", "x0": x0, "y0": y0, "x1": x1, "y1": y1, "color": color}


def line(x0, y0, x1, y1, color="#ffb02e"):
    return {"kind": "line", "x0": x0, "y0": y0, "x1": x1, "y1": y1, "color": color}


def dot(x, y, r=5, color="#ff4d4d"):
    return {"kind": "dot", "x": x, "y": y, "r": r, "color": color}


def show(items, window="both"):
    tmp = _DIR / "overlay.tmp"
    tmp.write_text(json.dumps({"time": time.time(), "window": window, "items": list(items)[:60]}), encoding="utf-8")
    os.replace(tmp, _DIR / "overlay.json")


def clear():
    show([])
'''


BRIDGE = CONFIG_DIR / "program_bridge"   # programs talk to Silva through small files here (silva_link)
LINK_HELPER = '''"""silva_link: lets this program talk to Silva herself.

    import silva_link as sl
    sl.say("Ten reps, nice work!")            # Silva says it out loud (not while she's asleep)
    answer = sl.ask("what's 15% of 80?")       # ask Silva something; returns her answer as text ("" if no answer in 20 s)
    sl.note("Saved 3 drawings")                # puts a line on Silva's screen without speaking
"""
import json
import os
import time
import uuid
from pathlib import Path

_DIR = Path(os.environ.get("SILVA_BRIDGE_DIR", "."))


def _send(kind, text):
    rid = uuid.uuid4().hex[:10]
    inbox = _DIR / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    tmp = inbox / (rid + ".tmp")
    tmp.write_text(json.dumps({"id": rid, "kind": kind, "text": str(text)[:500], "time": time.time()}), encoding="utf-8")
    tmp.replace(inbox / (rid + ".json"))
    return rid


def say(text):
    _send("say", text)


def note(text):
    _send("note", text)


def ask(question, timeout=20.0):
    rid = _send("ask", question)
    path = _DIR / "outbox" / (rid + ".json")
    end = time.time() + timeout
    while time.time() < end:
        if path.exists():
            try:
                answer = json.loads(path.read_text(encoding="utf-8")).get("text", "")
                path.unlink()
                return answer
            except Exception:
                pass
        time.sleep(0.2)
    return ""
'''
_BRIDGE: dict = {"thread": None, "assistant": None}


def _bridge_loop() -> None:
    """Answer programs that talk to her (silva_link). Checks twice a second; nothing runs when nothing's waiting."""
    inbox, outbox = BRIDGE / "inbox", BRIDGE / "outbox"
    while True:
        time.sleep(0.5)
        try:
            jobs = sorted(inbox.glob("*.json")) if inbox.exists() else []
        except OSError:
            jobs = []
        for path in jobs[:5]:
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                path.unlink()
            except Exception:
                continue
            assistant = _BRIDGE.get("assistant")
            text = str(job.get("text") or "")[:500]
            if job.get("kind") == "say" and assistant is not None and not getattr(assistant, "_asleep", False):
                _say(assistant, text)
            elif job.get("kind") == "note":
                try:
                    from silva import screen_link

                    screen_link.send("reply", text=text)
                except Exception:
                    pass
            elif job.get("kind") == "ask":
                answer = ""
                try:
                    from silva.conversation import ConversationContext, try_conversation_with_context

                    answer, _ctx, _c = try_conversation_with_context(text, ConversationContext())
                except Exception:
                    answer = ""
                outbox.mkdir(parents=True, exist_ok=True)
                (outbox / f"{job.get('id', 'x')}.json").write_text(json.dumps({"text": answer or ""}), encoding="utf-8")


def bridge(assistant=None) -> None:
    if assistant is not None:
        _BRIDGE["assistant"] = assistant
    if _BRIDGE["thread"] is None:
        _BRIDGE["thread"] = threading.Thread(target=_bridge_loop, name="silva-program-bridge", daemon=True)
        _BRIDGE["thread"].start()


def is_vision_goal(goal: str) -> bool:
    return bool(_VISION_GOAL.search(str(goal or "").lower()))


_TASK_RE = re.compile(
    r"^(?:(?:hey )?silva,? )?(?:can you |could you |please |i want you to |i need you to |go )?(?:learn how to |figure out how to |try to )?"
    r"(?:make|write|build|create|code|program|put together) (?:me |us )?(?:a |an )?(?P<adj>(?:(?!program\b|script\b|app\b|task\b)[a-z-]+ ){0,3})"
    r"(?:python )?(?P<kind>program|script|app|application|tool|utility|bot|game|task(?= (?:to where|that|which|so that|so it|where)\b))\b"
    r"(?:\s+(?P<joiner>that|which|to where|to|for|so it|so that|where))?\s*(?P<rest>.*)$")
_BANNED = re.compile(r"\b(?:shutil\.rmtree|os\.remove|os\.unlink|os\.rmdir|send2trash|subprocess|os\.system|os\.popen|ctypes|winreg|"
                     r"socketserver|http\.server|eval\(|exec\(|__import__|format c:|del /)\b")


_BUILDING = re.compile(r"^(?:(?:hey )?silva,? )?(?:so |ok |okay |well |now )?(?:i'?m|i am|we'?re|we are|i'?m going to be|i want to be|"
                       r"i'?m trying to|i want to|i wanna|let'?s|help me|can you help me|could you help me|i need help)"
                       r" (?:building|making|writing|creating|coding|build|make|write|create|code)\b")


def match(text: str) -> str:
    """What you want made, or ""."""
    said = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    b = _BUILDING.match(said)
    if b:  # "I'm building a program that ..." / "help me build an app to ...": the same as "build a program ..."
        said = "build " + said[b.end():].strip()
    m = _TASK_RE.match(said)
    if not m:
        return ""
    kind, joiner, rest = m.group("kind"), m.group("joiner") or "", (m.group("rest") or "").strip()
    kind = "program" if kind == "task" else kind  # "make a task to where ...": a program
    adj = re.sub(r"\b(?:little|small|simple|quick|new)\b", "", m.group("adj") or "").strip()
    kind = f"{adj} {kind}".strip() if adj else kind
    joiner = "where" if joiner == "to where" else joiner
    article = "an" if kind[:1] in "aeiou" else "a"
    return f"{article} {kind} {joiner} {rest}".replace("  ", " ").strip() if rest else f"a useful little {kind}"


def _load() -> list[dict]:
    try:
        rows = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _put(task: dict) -> None:
    rows = [t for t in _load() if t["id"] != task["id"]] + [task]
    TASK_DIR.mkdir(parents=True, exist_ok=True)
    TASKS_FILE.write_text(json.dumps(rows[-100:], indent=1), encoding="utf-8")


def get(task_id: str) -> dict | None:
    return next((t for t in _load() if t["id"] == task_id), None)


def asking() -> dict | None:
    if _STATE["asking"] and time.time() < _STATE["until"]:
        task = get(_STATE["asking"])
        return task if task and task.get("status") in ("review", "testing") else None  # (not if you decided on the screen)
    return None


def _python() -> str:
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe")) if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists() else str(exe)


def _preferences() -> str:
    """What you liked and didn't in earlier tasks, so the next try fits you better."""
    notes = []
    for t in _load()[-12:]:
        if t.get("verdict") == "liked":
            notes.append(f"liked: {t['goal'][:60]}")
        for note in t.get("notes") or []:
            notes.append(f"asked for: {note[:80]}")
    return "; ".join(notes[-8:])


LIVE_TOKENS = 700  # about how long a program reply is, for the percentage while she writes


def _ask_live(prompt: str, live: Path) -> str:
    """Ask the coding model and write what it types into live.json as it comes, so you can watch her write it
    (the program workshop window). Falls back to the normal one-shot ask."""
    from silva.memory import self_heal

    try:
        import requests

        from silva.commands.ollama_limits import OllamaGuard, performance

        perf = performance()
        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        options = {"num_ctx": perf["ctx"], "temperature": 0.1, "num_predict": 900}
        if perf["threads"] > 0:
            options["num_thread"] = perf["threads"]
        try:
            from silva.gpu_policy import ollama_options

            options = ollama_options(options, perf["model"])
        except Exception:
            pass
        text, tokens, wrote = [], 0, 0.0
        with OllamaGuard(perf):
            with requests.post(f"{url}/api/chat", json={"model": perf["model"], "stream": True, "options": options,
                                                       "keep_alive": perf["keep_alive"],
                                                       "messages": [{"role": "user", "content": prompt}]},
                               stream=True, timeout=(5, 240)) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line:
                        continue
                    part = json.loads(line)
                    text.append(str((part.get("message") or {}).get("content") or ""))
                    tokens += 1
                    if time.monotonic() - wrote > 0.4 or part.get("done"):
                        wrote = time.monotonic()
                        _write_live(live, "".join(text), tokens)
                    if part.get("done"):
                        break
        return "".join(text)
    except Exception:
        return self_heal._ask_model(prompt)


def _write_live(live: Path, text: str, tokens: int) -> None:
    try:
        live.parent.mkdir(parents=True, exist_ok=True)
        tmp = live.with_suffix(".tmp")
        tmp.write_text(json.dumps({"text": text[-12000:], "tokens": tokens, "t": time.time()}), encoding="utf-8")
        tmp.replace(live)
    except OSError:
        pass


def _read_live(task: dict) -> dict:
    try:
        return json.loads((TASK_DIR / task["id"] / "live.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _log(task: dict, line: str) -> None:
    """What she's doing, step by step (shown in the workshop window so you can follow along and learn),
    and written in her task journal so you can ask "walk me through it" later."""
    task.setdefault("log", []).append([round(time.time(), 1), line])
    task["log"] = task["log"][-40:]
    _journal("step", task, line)


def _alert(assistant, spoken: str, detail: str) -> None:
    """A task error: the red ERROR banner flashes, then she says it."""
    try:
        from silva.gui import error_banner

        error_banner.alert(assistant, spoken, detail)
    except Exception:
        _say(assistant, spoken)


def _journal(what: str, task: dict, text: str = "", **kw) -> None:
    """Her task journal (silva/memory/task_journal.py). Never lets a journal problem stop the work."""
    try:
        from silva.memory import task_journal as tj

        jid = task.get("journal") or ""
        if what == "begin" and not jid:
            title = (f"the next version of {_title(task['base'])}" if task.get("base") else f"a program: {task['goal'][:90]}")
            jid = tj.begin("program", title, asked=task["goal"], say=False,
                           resume={"kind": "program", "goal": task.get("asked_goal") or task["goal"], "base": task.get("base", "")})
            task["journal"] = jid
            tj.set_ref(jid, task["id"])
        elif what == "begin":
            tj.set_ref(jid, task["id"])
        elif what == "step":
            tj.step(jid, text)
        elif what == "finish":
            tj.finish(jid, text, **kw)
        elif what == "stuck":
            tj.stuck(jid, text, **kw)
    except Exception:
        pass


def _write(goal: str, previous: str, error: str, notes: list[str], base: str = "", live: Path | None = None) -> str:
    from silva.memory import self_heal

    prompt = (f"Write a complete Python 3 program that does this: {goal}.\n"
              "Rules: standard library only (or tkinter); it must run by itself without asking for input; it may only "
              "write files inside the current folder; it must not delete files, run other programs, use subprocess, "
              "os.system, ctypes or winreg; print a short summary of what it did. When the environment variable SILVA_TEST "
              "is set it is being tested: then close any window after 8 seconds and end loops within RUN_SECONDS seconds; "
              "when it is NOT set, keep running until the user closes it. Keep it small and light: read "
              "POWER = int(os.environ.get('SILVA_POWER', '10')) (percent of the PC it may use); at 25 or less, update at "
              "most 5 times a second, sleep between updates and do one thing well.\n"
              "It can talk to Silva with the module silva_link (already in the folder): " + LINK_HELPER.split('"""')[1] + "\n")
    if is_vision_goal(goal):
        prompt += ("This program works with Silva's camera tracking. Use the module silva_view (already in the folder, "
                   "`import silva_view as sv`). Here is its whole documentation:\n" + VIEW_HELPER.split('"""')[1] +
                   "\nIt must loop about 10 times a second (time.sleep(0.1) in the loop). When SILVA_TEST is set it stops after "
                   "SECONDS seconds, where SECONDS = int(os.environ.get('RUN_SECONDS', '15')). Draw what it finds with sv.show "
                   "so the user can see it, call sv.clear() before it ends, and print a short summary.\n")
    if notes:
        prompt += "The user asked for these changes: " + "; ".join(notes) + "\n"
    prefs = _preferences()
    if prefs:
        prompt += f"What this user has liked before: {prefs}\n"
    try:  # how the owner taught her to write programs ("always use big buttons", "put the date first")
        from silva.memory import house_rules

        taught = house_rules.for_programs()
        if taught:
            prompt += "How the owner wants programs done (follow these): " + "; ".join(taught) + "\n"
    except Exception:
        pass
    if base and not previous:
        prompt += ("\nThis is the NEXT VERSION of an existing program. Keep everything it already does (including any "
                   f"changes the user made by hand) and add what's asked. The current program:\n```python\n{base[-7000:]}\n```\n")
    if previous and error:
        prompt += f"\nThe last version failed with this error:\n{error[-1500:]}\n\nLast version:\n```python\n{previous[-6000:]}\n```\n"
    elif previous:
        prompt += (f"\nThe current version works. Keep what it does and make the user's changes listed above.\n"
                   f"Current version:\n```python\n{previous[-6000:]}\n```\n")
    prompt += ("Start the file with a docstring that says, in plain words for a beginner, what it does and HOW TO USE IT "
               "(which keys, clicks or hand moves do what, and how to close it).\n")
    prompt += "Reply with the whole program in one ```python block."
    answer = _ask_live(prompt, live) if live is not None else self_heal._ask_model(prompt)
    m = re.search(r"```(?:python)?\n(.*?)```", answer or "", re.S)
    return m.group(1).strip() + "\n" if m else ""


def _run(path: Path, folder: Path, seconds: float = 30.0) -> tuple[bool, str]:
    flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000) if sys.platform == "win32" else 0
    env = {"PATH": "", "SYSTEMROOT": str(Path("C:/Windows")), "HOME": str(folder), "USERPROFILE": str(folder),
           "PYTHONIOENCODING": "utf-8", "SILVA_SELF_HEAL": "0", "TEMP": str(folder), "TMP": str(folder),
           "SILVA_VISION_DIR": str(CONFIG_DIR / "vision"), "SILVA_TEST": "1", "RUN_SECONDS": "15",
           "SILVA_BRIDGE_DIR": str(BRIDGE)}
    try:
        res = subprocess.run([_python(), str(path)], cwd=str(folder), capture_output=True, text=True, timeout=seconds,
                             creationflags=flags, env=env)
    except subprocess.TimeoutExpired:
        return False, f"It ran longer than {seconds:.0f} seconds, so I stopped it."
    out = (res.stdout or "").strip()
    err = (res.stderr or "").strip()
    if res.returncode != 0 or "Traceback (most recent call last)" in err:
        return False, err[-2000:] or f"It stopped with code {res.returncode}."
    return True, out[-2000:] or "(it ran, and printed nothing)"


def work(assistant, task: dict) -> None:
    """Keep trying until it works (within the limits), then show a test and watch the reaction."""
    _STATE["busy"] = True
    try:
        folder = TASK_DIR / task["id"]
        folder.mkdir(parents=True, exist_ok=True)
        if is_vision_goal(task["goal"]):  # it works with her eyes: give it the helper, and open the visual to watch it
            (folder / "silva_view.py").write_text(VIEW_HELPER, encoding="utf-8")
            try:
                from silva.vision import eyes

                if not eyes.running():
                    eyes.start(remember=False)
                eyes.show_hud("glass")
            except Exception:
                pass
        (folder / "silva_link.py").write_text(LINK_HELPER, encoding="utf-8")
        tries = int(load_config().get("task_attempts", 6))
        code, error = task.get("code", ""), task.get("error", "")
        task.update(max_tries=tries, started=task.get("started") or time.time(), error="")
        given = task.pop("given", "") if not task.get("tries") else ""
        _RUNNING[task["id"]] = task
        live = folder / "live.json"
        attempt = 0
        while attempt < tries:
            attempt += 1
            _phase(task, "writing", attempt)
            began = time.time()
            notes_at = len(task.get("notes") or [])
            _write_live(live, "", 0)
            if given and attempt == 1:
                _log(task, "Using the code from the coding box as it is.")
                _write_live(live, "```python\n" + given + "```", LIVE_TOKENS)
            else:
                _log(task, f"Writing try {attempt}" + (": fixing the error from the last try." if error else
                                                         ": adding your changes." if code else "."))
            # the coding tutor's code ("make it a program"): test it as it is first, only rewrite it if it fails
            new = given if (given and attempt == 1) else _write(task["goal"], code, error, task.get("notes") or [], task.get("base_code", ""),
                                                                live)
            if not new:
                _alert(assistant, "I can't complete the task: I couldn't reach my coding model. Start the Ollama app, and when "
                                  "it's up I'll ask you whether to continue where I left off.", "Task stopped: coding model not running")
                task["status"] = "stopped"
                _put(task)
                why_text = "my coding model (the Ollama app) wasn't running"
                try:
                    from silva import cpu_guard

                    if any(e["task"] == "AI model job" and time.time() - e["t"] < 60 for e in cpu_guard._STATE.get("ended") or []):
                        why_text = "my processor guard stopped the coding model because the PC went over 60%"
                except Exception:
                    pass
                _journal("stuck", task, why_text, why="model")
                return
            if _BANNED.search(new):
                code, error = new, "Not allowed: the program deleted files, ran other programs or used system calls."
                continue
            try:  # keep it light enough for her brain (this PC): no runaway loops, extra processes or graphics card
                from silva.memory import my_brain

                risks = my_brain.code_risks(new)
            except Exception:
                risks = []
            if risks:
                lim = my_brain.limits()
                code, error = new, ("Too heavy for my brain (this PC): " + "; ".join(risks)
                                    + f". Keep it to {lim['threads']} thread(s), under {lim['memory_mb']} MB, no graphics card, and make loops end.")
                continue
            path = folder / f"try_{attempt}.py"
            path.write_text(new, encoding="utf-8")
            _phase(task, "testing", attempt)
            if _TAKES_OVER.search(new):  # it clicks or types for you: don't let a test take over your mouse, just check it's valid
                try:
                    compile(new, str(path), "exec")
                    ok, output = True, "(checked, not test-run: it moves your mouse or types, so it only runs when you open it)"
                except SyntaxError as exc:
                    ok, output = False, f"SyntaxError: {exc}"
            else:
                ok, output = _run(path, folder, 30.0 if not is_vision_goal(task["goal"]) else 40.0)
            _note_time(time.time() - began)
            task.update(code=new, tries=attempt, last_output=output[:600], file=str(path), error="" if ok else output[-400:])
            log_info(f"Task {task['id']} try {attempt}: {'works' if ok else 'failed'}")
            _log(task, f"Tested try {attempt}: it works." if ok else
                 f"Tested try {attempt}: it broke. {(output.strip().splitlines() or ['?'])[-1][:140]}")
            if ok and len(task.get("notes") or []) > notes_at and attempt < tries + 3:
                # you asked for a change while she was on this try: build it in before showing you
                _log(task, "You asked for a change while I was working, so I'm adding it now.")
                code, error = new, ""
                tries += 1
                _put(task)
                continue
            if ok:
                task["status"] = "testing"
                _put(task)
                _show(assistant, task, output)  # always test mode first: it only becomes a real program when you say yes
                return
            code, error = new, output
            _put(task)
        task.update(status="stuck", phase="stuck")
        _log(task, "I'm stuck. Tell me more about what you want, or say try again.")
        _put(task)
        _journal("stuck", task, f"after {tries} tries it still didn't work: "
                 + (error.strip().splitlines()[-1][:160] if error.strip() else "unknown error"))
        _alert(assistant, f"I can't complete the task yet: I tried {tries} times and couldn't make {task['goal']} work. "
                          f"The last problem was: {error.strip().splitlines()[-1][:160] if error.strip() else 'unknown'}. "
                          "Tell me more about what you want, or say continue to try again.", f"Task stuck: {task['goal'][:40]}")
    finally:
        _STATE["busy"] = False


_TAKES_OVER = re.compile(r"^\s*(?:import|from)\s+(?:pyautogui|pynput|keyboard|mouse|autoit|pydirectinput)\b", re.M)
_PIP_NAMES = {"cv2": "opencv-python", "PIL": "pillow", "yaml": "pyyaml", "sklearn": "scikit-learn", "bs4": "beautifulsoup4",
              "serial": "pyserial", "dotenv": "python-dotenv"}


# ------------------------------------------------------------------ "make it a program": the coding tutor's code, made for real
_FROM_TUTOR = re.compile(
    r"^(?:(?:ok|okay|now|so|alright|right|yes|yeah|silva|hey silva|can you|could you|please|go ahead and|i want you to|just)[\s,]+)*"
    r"(?:(?:make|turn|put|build|save|paste|set up) (?:it|that|this|the code|that code|this code|it all|the program|that program)"
    r"(?: (?:into|as|in))? (?:a |an |my |its own )?(?:real |actual )?(?:program|app|application)(?: (?:yourself|for me))?"
    r"|(?:make|do|build|paste|put) (?:it|that|this)(?: in)? (?:yourself|your ?self|for me yourself)"
    r"|(?:make|turn) (?:it|that|this) real"
    r"|(?:make|build|create|finish|do) (?:the|that|this|my) (?:program|app)(?: now| for me| yourself)?)"
    r"(?:,? (?:called|named) (?P<name>[a-z0-9 ]{2,40}))?(?: please)?$")
_TUTOR_FRESH = 6 * 3600  # the coding answer has to be from the last few hours


def wants_from_tutor(text: str) -> bool:
    return bool(_FROM_TUTOR.match(re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")))


def tutor_code() -> tuple[str, str, str]:
    """(question, code, name hint) from the coding tutor's last answer (the text box), or ("", "", "")."""
    latest = CONFIG_DIR / "code_tutor" / "latest.md"
    try:
        if time.time() - latest.stat().st_mtime > _TUTOR_FRESH:
            return "", "", ""
        body = latest.read_text(encoding="utf-8")
    except OSError:
        return "", "", ""
    question = body.split("# Answer", 1)[0].replace("# Question", "").strip()
    answer = body.split("# Answer", 1)[-1]
    blocks = re.findall(r"```([a-zA-Z0-9_+-]*)[^\n]*\n(.*?)```", answer, re.S)
    code = [b for lang, b in blocks if lang.lower() in ("python", "py", "python3")
            or (not lang and re.search(r"^\s*(?:import |from \w+ import |def |class |print\()", b, re.M))]
    if not code:
        return question, "", ""
    best = max(code, key=len).strip() + "\n"
    hint = re.search(r"`?([a-z][a-z0-9_]{2,40})\.py`?", answer.replace(best, ""))
    return question, best, (hint.group(1) if hint else "")


def _slug_from_question(question: str) -> str:
    stop = {"can", "you", "make", "me", "a", "an", "the", "program", "to", "where", "i", "that", "is", "on", "it", "when", "with",
            "up", "shows", "show", "for", "of", "and", "my", "please", "could", "would", "write", "build", "create", "app", "script",
            "so", "be", "able", "want", "need", "like", "this", "how", "do", "in", "what", "screen"}
    words = [w for w in re.findall(r"[a-z0-9]+", question.lower()) if w not in stop]
    return "_".join(words[:4]) or "my_program"


def _missing_modules(code: str) -> list[str]:
    mods = sorted({m.split(".")[0] for m in re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][\w.]*)", code, re.M)})
    if not mods:
        return []
    probe = "import importlib.util, sys\nprint(' '.join(m for m in sys.argv[1:] if importlib.util.find_spec(m) is None))"
    try:
        res = subprocess.run([_python(), "-c", probe, *mods], capture_output=True, text=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return [_PIP_NAMES.get(m, m) for m in (res.stdout or "").split()]
    except Exception:
        return []


def make_from_tutor(assistant, text: str) -> bool:
    if not wants_from_tutor(text):
        return False
    question, code, hint = tutor_code()
    if not question:
        return False  # no coding answer lately: "make it a program" means something else
    if not code:
        _say(assistant, "My last coding answer didn't have any Python code in it to make. Ask me to write the code first, "
                        "then say make it a program.")
        return True
    if _STATE["busy"]:
        _say(assistant, "I'm still making another program. Ask me how long it'll be, and I'll do this one right after.")
        return True
    m = _FROM_TUTOR.match(re.sub(r"\s+", " ", text.lower()).strip(" .!?"))
    named = re.sub(r"[^a-z0-9]+", "_", (m.group("name") or "") if m else "").strip("_")
    slug = named or hint or _slug_from_question(question)
    bridge(assistant)
    task = {"id": f"T{int(time.time())}", "goal": (question or slug.replace("_", " "))[:200], "status": "working", "t": time.time(),
            "notes": [], "given": code, "slug_hint": slug[:40], "needs": _missing_modules(code), "from": "coding tutor"}
    _put(task)
    _journal("begin", task)
    _log(task, "Started: making the code from the coding box into a real program.")
    threading.Thread(target=work, args=(assistant, task), name="silva-task", daemon=True).start()
    _say(assistant, f"Making {_title(slug)} from the code in the coding box. I'll test it, fix it if it breaks, and tell you when it's done. "
                    "Ask me what percent anytime.")
    return True


# ------------------------------------------------------------------ talking to her while she builds (and after)
_WATCH = re.compile(r"^(?:(?:can|could) (?:i|you)|let me|i want to|i wanna|please|silva|ok|okay|show me|)[ ,]*"
                    r"(?:watch|see|show me|let me see|let me watch|open|bring up|pull up)(?: you| her)?(?: how)?(?: (?:you'?re|you are))?"
                    r" ?(?:make|making|build|building|write|writing|code|coding|work|working)?(?: on)? ?(?:it|that|the program|my program|this|"
                    r"the code|your code|the workshop|the program workshop|program workshop)?(?: (?:in action|live|as you go|while you work))?$")
_CHANGE = re.compile(r"^(?:(?:ok|okay|and|also|oh|actually|silva|wait|so|now)[, ]+)*(?:can you |could you |please |i want you to |"
                     r"i want it to |i'?d like it to |let'?s |go ahead and )?(?P<what>(?:change|add|make|put|give|remove|take out|"
                     r"use|switch|turn|let|have|show|display|draw|color|colour|move|rename|replace)\b.+)$")
_ABOUT_PROGRAM = re.compile(r"\b(?:it|the program|my program|the app|that|this one|in it|to it)\b")
_TUTOR_PROGRESS = re.compile(r"\b(?:percent|percentage|how long|how much longer|are you (?:still )?(?:making|working on|writing)|is it done|"
                             r"how far|done yet|ready yet)\b")


def add_change(text: str) -> dict | None:
    """Your change to the program she's building (or just built): she builds it in and tests again."""
    task = current()
    if task is None:
        return None
    running = _RUNNING.get(task["id"])
    target = running if running is not None else task
    target.setdefault("notes", []).append(text.strip()[:300])
    _log(target, f"Your change: {text.strip()[:140]}")
    _put(target)
    return target


def open_workshop() -> bool:
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        mod = load_gui_module_from_disk("silva.gui.program_workshop")
        if mod is not None and mod.show_workshop():
            return True
    except Exception:
        pass
    try:
        from silva.gui.program_workshop import show_workshop

        return bool(show_workshop())
    except Exception:
        return False


def _tutor_busy() -> float:
    """Seconds the coding tutor has been writing an answer, or 0."""
    try:
        from silva.commands import coding_tutor

        if coding_tutor._busy.locked():
            return max(1.0, time.time() - float(_STATE.get("tutor_since") or time.time()))
    except Exception:
        pass
    return 0.0


def _after_tutor(assistant, text: str, since: float) -> None:
    """You said "make the program" while the tutor was still writing: make it as soon as the answer is in."""
    latest = CONFIG_DIR / "code_tutor" / "latest.md"
    end = time.time() + 600
    while time.time() < end:
        try:
            if latest.stat().st_mtime > since:
                time.sleep(1.0)
                make_from_tutor(assistant, text)
                return
        except OSError:
            pass
        time.sleep(2.0)


# ------------------------------------------------------------------ ideas: she suggests add-ons, you approve each one
IDEAS_FILE = TASK_DIR / "ideas.json"
_IDEAS_ASK = re.compile(r"^(?:(?:ok|okay|so|now|silva|alright)[, ]+)*(?:let'?s|can we|could we|i want to|we should|can you)? ?"
                        r"(?:add (?:more|some more|something|stuff|more stuff|more things)(?: to (?:it|that|this|my program|the program))?|"
                        r"expand (?:on )?(?:it|that|this)|improve (?:it|that|this)|"
                        r"what (?:else )?(?:could|can|should) (?:you|we|i) add(?: to (?:it|that|this|my program|the program))?|"
                        r"(?:give me|got any|any|suggest(?: some)?) (?:ideas|add ?ons|suggestions)(?: for (?:it|that|this|my program|the program))?)$")
_IDEA_PICK = re.compile(r"^(?:(?:ok|okay|yes|yeah|sure|silva)[, ]+)*(?:add|use|do|approve|go with|let'?s do|i like|build)(?: the)? "
                        r"(?:number |idea |#)?(?P<n>\d|one|two|three|four|first|second|third|fourth|all(?: of them)?)(?: one| idea)?"
                        r"(?: please)?$")
_IDEA_NO = re.compile(r"^(?:(?:no|nope|nah|ok|okay)[, ]+)*(?:delete|remove|drop|skip|not|no to|forget)(?: the)? (?:number |idea |#)?"
                      r"(?P<n>\d|one|two|three|four|first|second|third|fourth)(?: one| idea)?(?: please)?$")
_IDEA_CHANGE = re.compile(r"^(?:change|make|tweak)(?: the)? (?:number |idea |#)?(?P<n>\d|one|two|three|four|first|second|third|fourth)"
                          r"(?: one| idea)? (?:so (?:it )?|to |into )?(?P<what>.+)$")
_N = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4, "fourth": 4}


def _ideas() -> dict:
    try:
        return json.loads(IDEAS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_ideas(data: dict) -> None:
    TASK_DIR.mkdir(parents=True, exist_ok=True)
    IDEAS_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _target() -> tuple[str, str, str]:
    """(what it's for: "task:<id>" or "program:<slug>", its name, its code)."""
    task = current()
    if task is not None and task.get("status") in ("review", "working"):
        return f"task:{task['id']}", program_title(task), str(task.get("code") or "")
    rows = programs()
    if rows:
        last = max(rows, key=lambda r: r["t"])
        main = KEEP_DIR / last["slug"] / "main.py"
        return f"program:{last['slug']}", last["title"], main.read_text(encoding="utf-8", errors="ignore") if main.exists() else ""
    return "", "", ""


def suggest_ideas(assistant) -> None:
    """Ask the coding model for 3 add-ons, each with what it does and how it works. Shown in the workshop and said."""
    target, name, code = _target()
    if not target:
        _say(assistant, "There's no program yet to add to. Say make me a program that, and what it should do.")
        return
    from silva.memory import self_heal

    prompt = (f"Here is a small Python program called {name}:\n```python\n{code[-5000:]}\n```\n"
              "Suggest 3 useful, small add-ons for it. Keep each one light (no heavy libraries, no graphics card). Reply with JSON only: "
              '[{"title": "2-4 words", "what": "what it does for the user, one sentence", "how": "how it works inside, one sentence"}]')
    answer = self_heal._ask_model(prompt) or ""
    m = re.search(r"\[.*\]", answer, re.S)
    try:
        rows = json.loads(m.group(0)) if m else []
    except ValueError:
        rows = []
    rows = [{"title": str(r.get("title", "")).strip()[:40], "what": str(r.get("what", "")).strip()[:200],
             "how": str(r.get("how", "")).strip()[:200], "state": "idea"} for r in rows if isinstance(r, dict) and r.get("title")][:4]
    if not rows:
        _say(assistant, "I couldn't come up with ideas right now (my coding model didn't answer). Tell me what you'd like to add.")
        return
    _save_ideas({"for": target, "name": name, "t": time.time(), "ideas": rows})
    open_workshop()
    spoken = " ".join(f"{i}: {r['title']}. {r['what']} {r['how']}" for i, r in enumerate(rows, 1))
    _say(assistant, f"Ideas for {name}. {spoken} Say add number 1, no to number 2, or change number 3 so it ..., "
                    "and I'll build each one in test mode first.")


def _apply_idea(assistant, idea: dict, extra: str = "") -> None:
    """Build one approved add-on: in test mode first (the running test, or a new version of a kept program)."""
    data = _ideas()
    target = str(data.get("for", ""))
    text = f"{idea['title']}: {idea['what']}" + (f" ({extra})" if extra else "")
    task = current()
    if target.startswith("task:") and task is not None and task["id"] == target[5:] and task.get("status") in ("review", "working"):
        if task["status"] == "review":
            answer(assistant, "change it so " + text)
        else:
            add_change(text)
            _say(assistant, f"Adding {idea['title']} before I show you the test.")
    elif target.startswith("program:"):
        if _STATE["busy"]:
            _say(assistant, "I'm still working on another one. Ask me again when it's done.")
            return
        slug = target[8:]
        start(assistant, text, base=slug)
        _say(assistant, f"Building {idea['title']} into {_title(slug)}, in test mode. Your program stays as it is until you say yes.")
    idea["state"] = "building"
    _save_ideas(data)


def handle_ideas(assistant, t: str) -> bool:
    if _IDEAS_ASK.match(t):
        _say(assistant, "Let me think of some ideas, with what each one does and how it works. One moment.")
        threading.Thread(target=suggest_ideas, args=(assistant,), name="silva-ideas", daemon=True).start()
        return True
    data = _ideas()
    rows = data.get("ideas") or []
    if not rows or time.time() - float(data.get("t", 0)) > 6 * 3600:
        return False
    m = _IDEA_PICK.match(t) or _IDEA_NO.match(t) or _IDEA_CHANGE.match(t)
    if not m:
        return False
    raw = m.group("n")
    if raw.startswith("all") and m.re is _IDEA_PICK:
        for idea in [r for r in rows if r["state"] == "idea"]:
            _apply_idea(assistant, idea)
        return True
    n = int(raw) if raw.isdigit() else _N.get(raw, 0)
    if not 1 <= n <= len(rows):
        _say(assistant, f"I only have {len(rows)} ideas. Say add number 1 to {len(rows)}.")
        return True
    idea = rows[n - 1]
    if m.re is _IDEA_NO:
        idea["state"] = "no"
        _save_ideas(data)
        _say(assistant, f"Okay, no {idea['title']}.")
        return True
    if m.re is _IDEA_CHANGE:
        idea["what"] = m.group("what").strip()
        _save_ideas(data)
        _apply_idea(assistant, idea)
        return True
    _apply_idea(assistant, idea)
    return True


def handle_speech(assistant, text: str) -> bool:
    """Everything about programs she makes, before the coding tutor or chat can take it."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not t:
        return False
    now = time.time()
    from silva.memory import self_ideas
    from silva import ultron

    if ultron.handle(assistant, t):  # "run the Ultron protocol", "Ultron report", "this version works"
        return True
    from silva import mic_doctor
    from silva import presence
    from silva.memory import house_rules, task_journal

    presence.start(assistant)  # (already running after the first time)
    if presence.handle(assistant, t):  # "mark this as important and tell me when I get back", "keep an eye out for me"
        return True
    if house_rules.handle(assistant, t):  # "you're supposed to do it this way", "from now on...", "here's how to..."
        return True
    task_journal.start(assistant)  # (already running after the first time)
    mic_doctor.start(assistant)
    if mic_doctor.handle(assistant, t):  # "why couldn't you hear me?"
        return True
    if task_journal.handle(assistant, t):  # "walk me through it", "list your tasks", "what task did you get stuck on", "continue"
        return True
    from silva import cpu_guard, low_power

    cpu_guard.start(assistant)  # (already running after the first time)
    if cpu_guard.handle(assistant, t):  # "how busy is the processor", "what did you stop"
        return True
    if low_power.handle(assistant, t):  # "turn on low power mode"
        low_power.apply()
        return True
    from silva.memory import activity, brain_check, wishlist

    if brain_check.handle(assistant, t):  # "what is your current brain on", her PSU
        return True
    from silva.dev import github_publish

    if github_publish.handle(assistant, t):  # owner/admin: "update your github", then "yes, push it"
        return True
    from silva.memory import research_report

    if research_report.handle(assistant, t):  # "search the internet for X", "how would you apply it", "apply it to yourself"
        return True
    from silva.memory import program_guide, skill_report

    if program_guide.handle(assistant, t):  # "list all the ways I can bring my programs up", "show the program guide"
        return True

    if skill_report.handle(assistant, t):  # "what have you learned from your skills", "how would you apply them", "what should you improve"
        return True
    if activity.handle(assistant, t):  # "what skill are you working on", "why that one", "undo that speaking change"
        return True
    if wishlist.handle(assistant, t):  # "show your wishlist", "approve wish 2"
        return True
    from silva.memory import self_knowledge

    if self_knowledge.handle(assistant, t):  # "what does the hologram do", "can you do X for me?", "how can you help me with my robot"
        return True
    if self_ideas.handle(assistant, t):  # "what ideas would you like me to try to help you improve?"
        return True
    if handle_ideas(assistant, t):  # "let's add more to it", "add number 2", "no to number 3", "change number 1 so ..."
        return True
    # 1) "I'm building a program" (no details yet): this line is what it should do
    if _STATE.get("need_goal") and now < float(_STATE["need_goal"]) and not match(t) and len(t.split()) >= 3:
        _STATE["need_goal"] = 0
        if _STATE["busy"]:
            return False
        goal = f"a program that {re.sub(r'^(?:it should|i want it to|it needs to|it will|so it|that|to) ', '', t)}"
        start(assistant, goal)
        _say(assistant, f"Building {program_title({'goal': goal})}. Say let me watch to see me write it, or tell me changes anytime.")
        return True
    # 2) watch her work
    if _WATCH.match(t) and (re.search(r"\b(?:program|code|coding|workshop|make|making|build|building|writ)", t)
                            or (current() or {}).get("status") == "working"):
        if open_workshop():
            task = current()
            _say(assistant, "Here's my workshop. You'll see me write the code, test it, and fix it, step by step."
                 + ("" if task else " I'm not building anything right now, so it shows the last program."))
        else:
            _say(assistant, "I couldn't open the workshop window right now.")
        return True
    # 3) "make it a program" / "make the program" from the coding box
    if wants_from_tutor(t):
        busy = _tutor_busy()
        if busy:
            threading.Thread(target=_after_tutor, args=(assistant, t, now), name="silva-after-tutor", daemon=True).start()
            _say(assistant, "I'm still writing the code for that. As soon as it's done I'll make it a program, and tell you.")
            return True
        if make_from_tutor(assistant, t):
            return True
    # 4) how far along
    if _PROGRESS.match(t) or (_TUTOR_PROGRESS.search(t) and re.search(r"\b(?:program|it|that|code|app)\b", t)):
        task = current()
        busy = _tutor_busy()
        if task is not None and task.get("status") in ("working", "review", "stuck"):
            _say(assistant, progress_line(task))
            return True
        if busy:
            pct = int(min(95, busy / 75.0 * 100))
            _say(assistant, f"The coding answer: {pct}%. I'm still writing it; it usually takes about a minute.")
            return True
        if _PROGRESS.match(t):
            _say(assistant, progress_line())
            return True
    # 5) changes while she builds it (or while it waits for your yes)
    task = current()
    m = _CHANGE.match(t)
    if task is not None and task.get("status") in ("working", "review") and m and (_ABOUT_PROGRAM.search(t) or "program" in t):
        if task["status"] == "review":
            return answer(assistant, "change it so " + m.group("what"))
        add_change(m.group("what"))
        _say(assistant, "Got it, I'll build that in before I show you. Say let me watch to see me do it.")
        return True
    # 6) a new one
    goal = match(t)
    if goal:
        try:
            from silva.vision import eyes

            if any(p.match(t) for p in (eyes._DRAW_ON, eyes._STRINGS_ON, eyes._OUTLINE_ON)):
                return False  # those are built in
        except Exception:
            pass
        if goal == "a useful little program" and _BUILDING.match(t):
            _STATE["need_goal"] = now + 90
            _say(assistant, "Nice, let's build it. What should it do? Tell me and I'll write it, test it and fix it with you.")
            return True
        if _STATE["busy"]:
            _say(assistant, "I'm still working on the last one. Say how long, or let me watch.")
            return True
        start(assistant, goal)
        _say(assistant, f"On it: {program_title({'goal': goal})}. I'll write it, test it and fix it until it works. "
                        "Say let me watch to see me do it, tell me changes anytime, or ask what percent.")
        return True
    # 7) "add a timer to it" after it's kept: the next version of the last program
    if m and _ABOUT_PROGRAM.search(t) and programs() and not _STATE["busy"] and re.match(r"^(?:.*\b)?(?:add|change|make|put|give|remove)\b", t):
        last = max(programs(), key=lambda r: r["t"])
        if now - last["t"] < 6 * 3600:
            start(assistant, m.group("what"), base=last["slug"])
            _say(assistant, f"Building the next version of {last['title']} with that. I'll test it and ask you before it replaces anything.")
            return True
    return False


def _phase(task: dict, phase: str, attempt: int) -> None:
    task.update(phase=phase, attempt=attempt, phase_t=time.time(), status="working")
    _put(task)


_TIMES = TASK_DIR / "times.json"


def _note_time(seconds: float) -> None:
    """How long a try takes on this PC, so "how long?" gets a real answer."""
    try:
        rows = json.loads(_TIMES.read_text(encoding="utf-8"))
    except Exception:
        rows = []
    rows = (rows + [round(seconds, 1)])[-20:]
    TASK_DIR.mkdir(parents=True, exist_ok=True)
    _TIMES.write_text(json.dumps(rows), encoding="utf-8")


def _try_seconds() -> float:
    try:
        rows = json.loads(_TIMES.read_text(encoding="utf-8"))
        return max(20.0, sum(rows) / len(rows))
    except Exception:
        return 90.0  # first time: a small coding model on the processor takes about a minute and a half a try


def current() -> dict | None:
    rows = [t for t in _load() if t.get("status") in ("working", "review", "testing", "stuck")]
    return rows[-1] if rows else None


def overall_pct(task: dict) -> int:
    """0 to 100 for the whole program (not just this try): 100 only once it's done."""
    if task.get("status") in ("review", "kept"):
        return 100
    if task.get("status") != "working":
        return 0
    per = _try_seconds()
    attempt, most = int(task.get("attempt", 1)), int(task.get("max_tries", 6))
    into = time.time() - float(task.get("phase_t", time.time())) + (per * 0.7 if task.get("phase") == "testing" else 0)
    frac = min(0.95, into / per)
    live = _read_live(task)
    if task.get("phase") == "writing" and live.get("tokens"):  # she's typing it: how much of it she's written so far
        frac = min(0.7, 0.7 * float(live["tokens"]) / LIVE_TOKENS)
    expect = most if attempt >= most else max(2, attempt + 1)  # most work on the first or second try
    return int(max(1, min(95, (attempt - 1 + frac) / expect * 100)))


def program_title(task: dict) -> str:
    return _title(task.get("slug") or task.get("base") or _slug_for(task))


def progress_line(task: dict | None = None) -> str:
    """"How long will it be?" / "what percent?": the program's name and 0 to 100%, which try, about how long, or the error."""
    task = task or current()
    if task is None:
        return "I'm not making a program right now. Say make me a program that, and what it should do."
    name = program_title(task)
    pct = overall_pct(task)
    try:  # on screen too: the name with the number beside it
        from silva import screen_link

        screen_link.send("reply", text=f"{name}   {pct}%")
    except Exception:
        pass
    if task["status"] == "review":
        return f"{name}: 100%. It's done and tested. The test is on my Learning page: say keep it, drop it, or tell me what to change."
    if task["status"] == "stuck":
        err = (task.get("error") or "").strip().splitlines()
        return (f"I'm stuck on {name}. The error: {err[-1][:160] if err else 'unknown'}. Tell me more about what you want, "
                "or say try again.")
    if time.time() - float(task.get("phase_t", time.time())) > 20 * 60:
        return (f"I stopped working on {name} (I was probably restarted). Say try again and I'll pick it back up.")
    per = _try_seconds()
    attempt, most = int(task.get("attempt", 1)), int(task.get("max_tries", 6))
    into = min(per * 0.95, time.time() - float(task.get("phase_t", time.time())) + (per * 0.7 if task.get("phase") == "testing" else 0))
    left = max(5, int(per - into))
    when = f"about {left // 60} minute{'s' if left >= 120 else ''}" if left >= 60 else f"about {left} seconds"
    line = (f"{name}: {pct}%. {'Writing' if task.get('phase') == 'writing' else 'Testing'} try {attempt} of up to {most}, "
            f"{when} left if this try works.")
    err = (task.get("error") or "").strip().splitlines()
    if attempt > 1 and err:
        line += f" The last try failed with: {err[-1][:120]}. I'm fixing that."
    return line


def review_note() -> str:
    """When she wakes up: programs she finished while asleep."""
    waiting = [t for t in _load() if t.get("status") == "review" and t.get("while_asleep")]
    if not waiting:
        return ""
    for task in waiting:  # say it once
        task["while_asleep"] = False
        _put(task)
    return (f" While I slept I finished {waiting[-1]['goal'][:60]}. The test is on my Learning page: keep it, drop it, "
            "or tell me what to change.")


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=False)
    except TypeError:
        assistant.say(line)
    except Exception:
        pass


def _show(assistant, task: dict, output: str) -> None:
    """The test: what it did, on screen and out loud, while she watches your face."""
    first = next((ln for ln in output.splitlines() if ln.strip()), output)[:160]
    asleep = bool(getattr(assistant, "_asleep", False))
    task.update(status="review", phase="done", test_output=output[:1500], while_asleep=asleep, finished=time.time())
    _put(task)
    _log(task, f"Finished: it works after {task['tries']} {'try' if task['tries'] == 1 else 'tries'}, in test mode, waiting for your yes.")
    _journal("finish", task, f"{program_title(task)} works and is in test mode. Say keep it to make it a real program.", say=False, show=False)
    try:
        from silva import screen_link

        screen_link.send("reply", text=f"Test of \"{task['goal'][:60]}\" (try {task['tries']}):\n{output[:500]}")
        screen_link.send("learning")
    except Exception:
        pass
    _STATE.update(asking=task["id"], until=time.time() + (12 * 3600 if asleep else 300))
    if asleep:  # she doesn't wake you: the workshop window shows it (try it, keep it, change it, drop it) and waits for you
        log_info(f"Task {task['id']} finished while asleep; waiting in the workshop window and on the Learning page.")
        open_workshop()
        return
    checked = output.startswith("(checked, not test-run")
    _say(assistant, f"{program_title(task)} is ready to test, 100%. "
                    + ("I didn't test-run it, because it moves your mouse or types; I only checked the code. " if checked else
                       f"It works after {task['tries']} {'try' if task['tries'] == 1 else 'tries'}. Here's the test: {first}. ")
                    + "It's still in test mode: nothing is saved as a program until you say yes. "
                    + "Say walk me through it to hear how I built it, step by step.")
    reaction = {"verdict": "unsure", "seen": 0}
    try:
        from silva.vision import eyes

        if eyes.running():
            reaction = eyes.watch_reaction(6.0)
    except Exception:
        pass
    task["reaction"] = reaction
    _put(task)
    if reaction["verdict"] == "likes":
        _say(assistant, "You look happy with it. Should I keep it? Yes, no, or tell me what to change.")
    elif reaction["verdict"] == "dislikes":
        _say(assistant, "You don't look sold on it. Tell me what to change, or say yes to keep it anyway.")
    else:
        _say(assistant, "Do you like it? Say yes to keep it, no to drop it, or tell me what to change.")


def start(assistant, goal: str, *, base: str = "", journal: str = "", notes: list | None = None) -> dict:
    """base: the slug of a kept program to build the next version of ("expand ...").
    journal: a task-journal entry to carry on (picking a stuck task back up)."""
    bridge(assistant)
    task = {"id": f"T{int(time.time())}", "goal": goal[:200], "status": "working", "t": time.time(), "notes": list(notes or []),
            "journal": journal, "asked_goal": goal[:200]}
    if base:
        main = KEEP_DIR / base / "main.py"
        meta = _program_meta(base)
        task.update(base=base, base_code=main.read_text(encoding="utf-8") if main.exists() else "",
                    goal=(meta.get("goal", base.replace("_", " ")) + "; plus: " + goal)[:300], version=int(meta.get("version", 1)) + 1)
    _put(task)
    _journal("begin", task)
    _log(task, f"Started: {task['goal'][:160]}" if not base else f"Started version {task['version']} of {_title(base)}, from its main.py as it is now.")
    threading.Thread(target=work, args=(assistant, task), name="silva-task", daemon=True).start()
    return task


def answer(assistant, text: str) -> bool:
    """Your answer to "do you like it?" (yes / no / change it so ...)."""
    task = asking()
    if task is None:
        return False
    t = text.lower().strip(" .!?")
    change = re.match(r"(?:change it so|make it|can you make it|it should|i want it to|but|instead|change it to|try again,?)\s*(.*)", t)
    if re.fullmatch(r"(?:yes|yeah|yep|sure|keep it|save it|i like it|love it|perfect|that'?s good|good job|nice)(?: silva)?", t):
        target = keep(task)
        slug = target.parent.name
        _say(assistant, f"It's a real program now: my_programs, {slug}. I'm opening it so you can see it. " + how_to_use(slug)
             + " Say let's add more to it any time.")
        try:
            open_program(assistant, slug)
        except Exception:
            pass
        return True
    if re.fullmatch(r"(?:no|nope|nah|drop it|delete it|i don'?t like it|not really)(?: silva)?", t):
        drop(task)
        _say(assistant, "Okay, I dropped it. I'll remember that wasn't what you wanted.")
        return True
    if change and (change.group(1) or t.startswith("try again")):
        task.setdefault("notes", []).append(change.group(1) or "try a different way")
        task["status"] = "working"
        _put(task)
        _STATE["asking"] = ""
        _say(assistant, "Got it, I'll change it and show you again.")
        threading.Thread(target=work, args=(assistant, task), name="silva-task", daemon=True).start()
        return True
    return False


def _title(slug: str) -> str:
    return slug.replace("_", " ").strip().title()


def _program_meta(slug: str) -> dict:
    try:
        return json.loads((KEEP_DIR / slug / "program.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


# ------------------------------------------------------------------ how much of the PC each program may use ("power")
# For now every program is kept small (10% by default, 25% at most) so games stay smooth. When Silva moves to a bigger
# brain, raise the limit ("raise the program power limit to 75 percent") and give each program more ("give my mirror
# clock 50 percent power"). Power sets the program's priority, how many processor cores it may use, and SILVA_POWER
# (which the programs she writes read, to run slower or faster).
def power_on() -> bool:
    """Power limits are OFF for now (your choice): settings are only kept as suggestions until you turn them on
    yourself ("turn on program power limits"). Silva never turns them on by herself."""
    return bool(load_config().get("program_power_enabled", False))


def power_limit() -> int:
    return int(max(5, min(100, float(load_config().get("program_power_max", 25)))))


def power_default() -> int:
    return int(max(5, min(power_limit(), float(load_config().get("program_power_default", 10)))))


def power_of(slug: str) -> int:
    return int(min(power_limit(), float(_program_meta(slug).get("power") or power_default())))


def power_plan(power: int) -> tuple[int, int, str]:
    """(Windows priority flag, cores allowed, "start" switch for the launcher)."""
    cores = os.cpu_count() or 4
    allowed = max(1, min(cores, round(cores * power / 100)))
    if power <= 10:
        return 0x00000040, allowed, "/low"          # idle priority
    if power <= 50:
        return 0x00004000, allowed, "/belownormal"
    return 0x00000020, allowed, "/normal"


def _limit_process(proc, power: int) -> None:
    if not power_on():
        return
    try:
        import psutil

        _flag, allowed, _switch = power_plan(power)
        psutil.Process(proc.pid).cpu_affinity(list(range(allowed)))
    except Exception:
        pass


def set_power(slug: str, power: int) -> int:
    power = int(max(5, min(power_limit(), power)))
    meta_path = KEEP_DIR / slug / "program.json"
    meta = _program_meta(slug)
    meta["power"] = power
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    _write_launcher(KEEP_DIR / slug, _title(slug), power)
    return power


def _write_launcher(folder: Path, title: str, power: int) -> None:
    if not power_on():  # the plain launcher, like before (power limits are only a suggestion for now)
        (folder / f"Open {title}.bat").write_text(
            "@echo off\r\ncd /d \"%~dp0\"\r\n"
            f"set SILVA_VISION_DIR={CONFIG_DIR / 'vision'}\r\nset SILVA_BRIDGE_DIR={BRIDGE}\r\n"
            f"\"{_python()}\" main.py\r\nif errorlevel 1 pause\r\n", encoding="utf-8")
        return
    _flag, allowed, switch = power_plan(power)
    mask = format((1 << allowed) - 1, "X")
    (folder / f"Open {title}.bat").write_text(
        "@echo off\r\ncd /d \"%~dp0\"\r\n"
        f"set SILVA_VISION_DIR={CONFIG_DIR / 'vision'}\r\nset SILVA_BRIDGE_DIR={BRIDGE}\r\nset SILVA_POWER={power}\r\n"
        f"start \"{title}\" /wait {switch} /affinity {mask} \"{_python()}\" main.py\r\nif errorlevel 1 pause\r\n", encoding="utf-8")


def _slug_for(task: dict) -> str:
    if task.get("slug_hint"):
        return task["slug_hint"]
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"^(?:a|an) (?:useful little )?(?:program|script|app|application|tool|"
                                             r"utility|bot|game) (?:that|which|to|for|so it|so that|where)? ?",
                                             "", str(task.get("goal", "")).lower())).strip("_")[:40] or task.get("id", "program")


def keep(task: dict) -> Path:
    """Your yes: a real program in its own folder, with a double-click launcher; the last version kept in versions/."""
    slug = task.get("base") or _slug_for(task)
    folder = KEEP_DIR / slug
    folder.mkdir(parents=True, exist_ok=True)
    main = folder / "main.py"
    meta = _program_meta(slug)
    version = int(task.get("version") or (int(meta.get("version", 0)) + 1 if main.exists() else 1))
    if main.exists():  # the version before this one is kept, with any changes you made to it
        (folder / "versions").mkdir(exist_ok=True)
        main.replace(folder / "versions" / f"v{max(1, version - 1)}.py")
    main.write_text(task["code"], encoding="utf-8")
    (folder / "silva_view.py").write_text(VIEW_HELPER, encoding="utf-8")
    (folder / "silva_link.py").write_text(LINK_HELPER, encoding="utf-8")
    title = _title(slug)
    python = _python()
    pythonw = Path(python).with_name("pythonw.exe")
    power = int(meta.get("power") or power_default())
    _write_launcher(folder, title, power)
    (folder / "README.txt").write_text(
        f"{title} (version {version}), made by Silva.\n\nWhat it does: {task['goal']}\n\nOpen it: double-click \"Open {title}.bat\", "
        f"or say \"open {slug.replace('_', ' ')}\".\nChange it: edit main.py yourself, or say \"expand {slug.replace('_', ' ')} so ...\" and "
        "Silva builds the next version from main.py as it is (your edits included), tests it and asks you.\n"
        "Older versions are in the versions folder.\n", encoding="utf-8")
    missing = [m for m in task.get("needs") or [] if re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", m)]
    if missing:  # libraries it uses that aren't installed yet: one double-click installs them
        (folder / "Install what it needs.bat").write_text(
            "@echo off\r\ncd /d \"%~dp0\"\r\n" + f"\"{python}\" -m pip install --user " + " ".join(missing) + "\r\npause\r\n", encoding="utf-8")
    (folder / "program.json").write_text(json.dumps({"goal": task["goal"], "version": version, "task": task["id"], "t": time.time(),
                                                     "vision": is_vision_goal(task["goal"]), "pythonw": str(pythonw),
                                                     "power": power}), encoding="utf-8")
    task.update(status="kept", verdict="liked", kept=str(main), slug=slug, version=version)
    _put(task)
    _STATE["asking"] = ""
    try:
        from silva.memory import learning

        learning.record("coding", ok=True)
    except Exception:
        pass
    _log(task, f"You said keep it: saved as a real program in my_programs, {slug}.")
    return main


def drop(task: dict) -> None:
    task.update(status="dropped", verdict="disliked")
    _put(task)
    _STATE["asking"] = ""


def programs() -> list[dict]:
    """Every program you kept: {"slug", "title", "version", "goal", "t"}."""
    rows = []
    for meta_path in sorted(KEEP_DIR.glob("*/program.json")) if KEEP_DIR.exists() else []:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        rows.append({"slug": meta_path.parent.name, "title": _title(meta_path.parent.name), "version": meta.get("version", 1),
                     "goal": meta.get("goal", ""), "t": float(meta.get("t") or meta_path.stat().st_mtime)})
    return rows


def _find_program(words_text: str, strict: bool = False) -> str:
    """The kept program you mean. strict (no "program" said): most of its name has to be there, so "open the glass
    window" never opens a program that happens to have "glass" in its name."""
    def stem(w: str) -> str:  # "reps"/"rep", "counter"/"counts" count as the same word
        return w.rstrip("s")[:5]

    words = {stem(w) for w in re.findall(r"[a-z0-9]+", words_text.lower())} - {"my", "the", "a", "progr", "app", "tool", "scrip", "it", "that"}
    best, score = "", 0.0
    for row in programs():
        name = {stem(w) for w in row["slug"].split("_")} - {"a", "the", "and", "to", "of", "with", "on", "in"}
        hit = len(words & name) / max(1, len(name))
        if hit > score:
            best, score = row["slug"], hit
    return best if score >= (0.6 if strict else 0.01) else ""


_PROGRESS = re.compile(r"^(?:(?:so|ok|okay|hey|silva)[, ]+)*(?:how long (?:will|is|until) (?:it|that|the program|my program|this)(?: (?:be|take))?"
                       r"(?: to (?:be )?(?:done|finish(?:ed)?|make))?(?: done| finished)?|how(?:'s| is) (?:the|my) (?:program|app|tool|script)"
                       r"(?: (?:coming|going|doing))?(?: along)?|is (?:it|the program|my program) (?:done|ready|finished)(?: yet)?|"
                       r"what(?:'s| is) the (?:progress|percent|percentage|status)(?: (?:on|of) (?:the |my )?(?:program|app|tool))?|"
                       r"how far along (?:is it|are you)|how much longer|what percent(?:age)? (?:is it|are you) at)$")
_EXPAND = re.compile(r"^(?:(?:can you|could you|please|silva|ok|okay|now)[, ]+)*(?:expand|extend|improve|upgrade|add (?:more )?to|"
                     r"build (?:on|onto)|make (?:a )?(?:new|next|better) version of|work more on) (?:on )?(?:my |the |that |this )?"
                     r"(?P<name>.*?)(?: program| app| tool| script)?(?:(?:,| so| so that| to| and| with| by)(?: it)? (?P<what>.+))?$")
# ------------------------------------------------------------------ opening a program: hundreds of ways to say it
OPEN_LEADS = ("can you", "could you", "would you", "will you", "please", "silva", "hey silva", "ok", "okay", "now", "go ahead and",
              "i want to", "i wanna", "i'd like to", "let me", "let's", "can i", "could i", "time to", "i want you to", "just", "quickly")
OPEN_VERBS = ("open", "open up", "run", "start", "start up", "launch", "play", "fire up", "boot up", "boot", "load", "load up", "pull up",
              "bring up", "show me", "show", "let me see", "see", "try", "try out", "test out", "use", "execute", "kick off", "turn on",
              "spin up", "crank up", "get going", "switch to", "go to", "give me", "put up", "throw up", "pop up", "display", "check out")
OPEN_TAILS = ("", " please", " now", " for me", " again", " right now", " up", " on the mirror", " on the glass window", " on the visual")
_OPEN = re.compile(r"^(?:(?:" + "|".join(re.escape(x) for x in OPEN_LEADS) + r")[\s,]+)*(?:" +
                   "|".join(re.escape(v) for v in sorted(OPEN_VERBS, key=len, reverse=True)) +
                   r") (?:up )?(?:my |the |that |this |your )?(?P<name>.+?)(?: program| app| tool| script| thing)?(?:" +
                   "|".join(re.escape(x) for x in OPEN_TAILS if x) + r")*$")
_OPEN_LAST = re.compile(r"\b(?:(?:the |that |this |my )?(?:new |latest |last )?(?:program|app|thing) (?:you|we) (?:just )?(?:made|built|wrote|"
                        r"finished|kept)|(?:my|the) (?:new|newest|latest|last) (?:program|app|one)|what you (?:just )?(?:made|built)|"
                        r"the one you (?:just )?(?:made|built))\b")
_HOW_USE = re.compile(r"\bhow (?:do|can|would) (?:i|you|we) (?:use|open|run|start|control|work|play) (?:it|that|this|my |the )?"
                      r"(?P<name>[a-z0-9 ]*?)(?: program| app)?\??$|\bwhat (?:are|is) the (?:controls|keys|buttons)\b")


def open_ways() -> int:
    """How many ways there are to say "open it" (leads x verbs x tails, with or without "the/my")."""
    return (len(OPEN_LEADS) + 1) * len(OPEN_VERBS) * len(OPEN_TAILS) * 2


def how_to_use(slug: str) -> str:
    """The program's own "how to use" (its first docstring), plus how to open it."""
    main = KEEP_DIR / slug / "main.py"
    doc = ""
    try:
        import ast

        doc = (ast.get_docstring(ast.parse(main.read_text(encoding="utf-8", errors="ignore"))) or "").strip()
    except Exception:
        pass
    doc = re.sub(r"\s+", " ", doc)[:400]
    name = slug.replace("_", " ")
    return ((f"{doc} " if doc else "") + f"To open it: say open {name}, run {name}, show me {name}, or the program you just made; "
            f"or double-click Open {_title(slug)} in my_programs, {slug}. Say stop the program to close it.")


_POWER_LIMIT = re.compile(r"\b(?:raise|set|change|lower|put|make|increase|decrease)\b.*\b(?:program )?power limit\b.*?(?P<pct>\d+)|"
                          r"\blet (?:the |my )?programs use (?:up to )?(?P<pct2>\d+)")
_POWER_SET = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:give|set|put|make|let|change)(?: my| the)? (?P<name>.+?)"
                        r"(?:'s)?(?: power)?(?: to| at| use| have)? (?:(?P<pct>\d+) ?(?:%|percent)|(?P<dir>more|less|extra|a bit more|a bit less))"
                        r"(?: of the (?:pc|computer|processor))?(?: power)?$")
_POWER_Q = re.compile(r"\bhow much (?:power|of the (?:pc|computer|processor)) (?:does|can) (?:my |the )?(?P<name>.+?) "
                      r"(?:have|use|get)\b")


_POWER_SWITCH = re.compile(r"\bturn (?P<on>on|off) (?:the )?(?:program )?power limits?\b")


def _suggest_power(slug: str, power: int) -> int:
    meta_path = KEEP_DIR / slug / "program.json"
    meta = _program_meta(slug)
    meta["power_suggested"] = int(max(5, min(100, power)))
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return meta["power_suggested"]


def handle_power(assistant, t: str) -> bool:
    m = _POWER_SWITCH.search(t)
    if m:  # only you can switch this; she never does it by herself
        from silva.config import save_config

        cfg = load_config()
        cfg["program_power_enabled"] = m.group("on") == "on"
        save_config(cfg)
        _say(assistant, "Program power limits are on: each program gets its own share of the PC." if m.group("on") == "on" else
             "Program power limits are off. Any power settings stay saved as suggestions for later.")
        return True
    if not power_on():
        m = _POWER_SET.match(t)
        slug = _find_program(m.group("name")) if m and programs() else ""
        if slug:
            want = int(m.group("pct")) if m.group("pct") else 25 if "more" in (m.group("dir") or "") else 5
            got = _suggest_power(slug, want)
            _say(assistant, f"Saved as a suggestion: {_title(slug)} at {got}% power, for when you turn power limits on. They're off "
                            "for now, so nothing changes and I won't turn them on myself.")
            return True
        if _POWER_LIMIT.search(t):
            _say(assistant, "Power limits are off for now, so there's no limit to change. Say turn on program power limits when "
                            "you're ready; until then it's only a suggestion.")
            return True
        return False
    m = _POWER_LIMIT.search(t)
    if m:
        pct = int(max(5, min(100, int(m.group("pct") or m.group("pct2")))))
        from silva.config import save_config

        cfg = load_config()
        cfg["program_power_max"] = pct
        save_config(cfg)
        _say(assistant, f"Programs may now use up to {pct}% of the PC each. Each one keeps its own setting; say give it more "
                        "power to raise one." + (" That's a lot while you game." if pct > 50 else ""))
        return True
    m = _POWER_SET.match(t)
    if m and programs():
        slug = _find_program(m.group("name"), strict=False)
        if slug:
            now = power_of(slug)
            want = int(m.group("pct")) if m.group("pct") else now + (15 if "more" in (m.group("dir") or "") or "extra" in
                                                                       (m.group("dir") or "") else -10)
            got = set_power(slug, want)
            extra = f" The limit is {power_limit()}% for now; say raise the program power limit when I have a bigger brain." \
                if want > got else ""
            _say(assistant, f"{_title(slug)} now gets {got}% power. It takes effect next time you open it.{extra}")
            return True
    m = _POWER_Q.search(t)
    if m and programs():
        slug = _find_program(m.group("name"))
        if slug:
            _say(assistant, f"{_title(slug)} gets {power_of(slug)}% power, out of a {power_limit()}% limit per program.")
            return True
    return False


def try_program(task: dict) -> bool:
    """"Try it": run the tested version for real, before you keep it (at the default power)."""
    path = Path(str(task.get("file") or ""))
    if not path.is_file():
        return False
    stop_live()
    power = power_default()
    env = {"PATH": "", "SYSTEMROOT": str(Path("C:/Windows")), "PYTHONIOENCODING": "utf-8", "SILVA_SELF_HEAL": "0",
           "SILVA_VISION_DIR": str(CONFIG_DIR / "vision"), "SILVA_BRIDGE_DIR": str(BRIDGE), "SILVA_POWER": str(power),
           "TEMP": str(path.parent), "TMP": str(path.parent)}
    try:
        _LIVE["proc"] = subprocess.Popen([_python(), str(path)], cwd=str(path.parent), env=env,
                                         creationflags=(power_plan(power)[0] if power_on() else 0x00004000)
                                         if sys.platform == "win32" else 0,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _limit_process(_LIVE["proc"], power)
        _LIVE["name"] = program_title(task)
        return True
    except OSError:
        return False


def handle_programs(assistant, text: str) -> bool:
    """Progress, expanding a kept program, opening one, and how much power each one gets."""
    t = re.sub(r"\s+", " ", text.lower()).strip(" .!?")
    if handle_power(assistant, t):
        return True
    if _PROGRESS.match(t) and (current() is not None or re.search(r"\b(?:program|app|tool|script)\b", t)):
        _say(assistant, progress_line())
        return True
    m = _EXPAND.match(t)
    if m and programs():
        slug = _find_program(m.group("name") or "") or (programs()[-1]["slug"] if re.fullmatch(r"(?:it|that|this|)", m.group("name") or "") else "")
        if slug:
            what = (m.group("what") or "").strip() or "add more useful features and polish it"
            if _STATE["busy"]:
                _say(assistant, "I'm still working on another one. Ask me again when it's done, or say how long will it take.")
                return True
            start(assistant, what, base=slug)
            _say(assistant, f"Building version {int(_program_meta(slug).get('version', 1)) + 1} of {_title(slug)}, from main.py as it is now, "
                 "so your own changes stay. I'll test it and ask you before it replaces anything.")
            return True
    if programs() and _OPEN_LAST.search(t) and re.search(r"\b(?:" + "|".join(re.escape(v) for v in OPEN_VERBS) + r")\b", t):
        return open_program(assistant, max(programs(), key=lambda r: r["t"])["slug"])
    m = _HOW_USE.search(t)
    if m and programs():
        named = (m.groupdict().get("name") or "").strip()
        last = max(programs(), key=lambda r: r["t"])
        recent = time.time() - max(float(last["t"]), float(_LIVE.get("opened", 0))) < 1800
        slug = _find_program(named, strict=True) if named else (last["slug"] if recent else "")
        if slug:  # "how do I use the hologram" isn't about a program
            _say(assistant, how_to_use(slug))
            return True
    m = _OPEN.match(t)
    if m and programs():
        slug = _find_program(m.group("name"), strict=not re.search(r"\b(?:program|app|tool|script)\b", t))
        if slug:
            return open_program(assistant, slug)
    return False


def open_program(assistant, slug: str) -> bool:
    """Runs a kept program for real (until you close it); with her eyes and the glass window if it uses them."""
    folder = KEEP_DIR / slug
    meta = _program_meta(slug)
    main = folder / "main.py"
    if not main.exists():
        _say(assistant, "That program's main.py is missing.")
        return True
    stop_live()
    vision = bool(meta.get("vision")) or "silva_view" in main.read_text(encoding="utf-8", errors="ignore")
    if vision:
        try:
            from silva.vision import eyes

            if not eyes.running():
                eyes.start(remember=False)
            if not eyes.hud_running("glass") and not eyes.hud_running("visual"):
                eyes.show_hud("glass")
        except Exception:
            pass
    bridge(assistant)
    power = power_of(slug)
    env = {"PATH": "", "SYSTEMROOT": str(Path("C:/Windows")), "PYTHONIOENCODING": "utf-8", "SILVA_SELF_HEAL": "0",
           "SILVA_VISION_DIR": str(CONFIG_DIR / "vision"), "SILVA_BRIDGE_DIR": str(BRIDGE), "TEMP": str(folder), "TMP": str(folder),
           "SILVA_POWER": str(power)}
    flags = (power_plan(power)[0] if power_on() else 0x00004000) if sys.platform == "win32" else 0  # below normal: games stay smooth
    try:
        _LIVE["proc"] = subprocess.Popen([_python(), str(main)], cwd=str(folder), env=env, creationflags=flags,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _limit_process(_LIVE["proc"], power)
        _LIVE["name"] = _title(slug)
        _LIVE["opened"] = time.time()
    except OSError as exc:
        _say(assistant, f"It wouldn't start: {exc}")
        return True
    _say(assistant, f"Opened {_title(slug)}, version {meta.get('version', 1)}" + (f", at {power}% power." if power_on() else ".")
         + (" It's using my eyes on the glass window." if vision else "")
         + " Say stop the program to close it.")
    return True


# ------------------------------------------------------------------ running a program you kept, live with her eyes
_LIVE: dict = {"proc": None, "name": ""}
_RUN_RE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now|go ahead and)[\s,]+)*(?:run|start|launch|open|play|turn on|fire up) "
                     r"(?:my |the )?(?P<name>.+?) (?:program|script|app|tool)(?: (?:on|in|with) (?:the )?(?:visual|glass(?: window)?|mirror))?$")
_STOP_RE = re.compile(r"^(?:stop|end|close|kill|quit|turn off) (?:my |the )?(?:(?P<name>.+?) )?(?:program|script|app|tool)$")


def kept_programs() -> list[Path]:
    return sorted(p for p in KEEP_DIR.glob("*.py") if p.name != "silva_view.py") if KEEP_DIR.exists() else []


def run_kept(assistant, spoken: str) -> bool:
    """"run my rep counter program": the kept program runs live (her eyes on, the visual open) for a while."""
    words = set(re.findall(r"[a-z0-9]+", spoken.lower()))
    best, score = None, 0
    for path in kept_programs():
        have = set(path.stem.split("_"))
        hit = len(words & have)
        if hit > score:
            best, score = path, hit
    if best is None:
        _say(assistant, "I don't have a program by that name yet. Ask me to make one first.")
        return True
    stop_live()
    vision = is_vision_goal(best.stem.replace("_", " ")) or "silva_view" in best.read_text(encoding="utf-8", errors="ignore")
    minutes = float(load_config().get("live_program_minutes", 10))
    if vision:
        try:
            from silva.vision import eyes

            if not eyes.running():
                eyes.start(remember=False)
            eyes.show_hud("glass")
        except Exception:
            pass
    flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000) if sys.platform == "win32" else 0
    env = {"PATH": "", "SYSTEMROOT": str(Path("C:/Windows")), "PYTHONIOENCODING": "utf-8", "SILVA_SELF_HEAL": "0",
           "SILVA_VISION_DIR": str(CONFIG_DIR / "vision"), "RUN_SECONDS": str(int(minutes * 60)),
           "TEMP": str(KEEP_DIR), "TMP": str(KEEP_DIR)}
    try:
        _LIVE["proc"] = subprocess.Popen([_python(), str(best)], cwd=str(KEEP_DIR), env=env, creationflags=flags,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _LIVE["name"] = best.stem.replace("_", " ")
    except OSError as exc:
        _say(assistant, f"It wouldn't start: {exc}")
        return True
    threading.Timer(minutes * 60 + 5, stop_live).start()
    _say(assistant, f"Running {_LIVE['name']} for up to {minutes:g} minutes" + (" on the visual." if vision else ".")
         + " Say stop the program to end it sooner.")
    return True


def stop_live() -> bool:
    proc = _LIVE.get("proc")
    _LIVE["proc"] = None
    if proc is None or proc.poll() is not None:
        return False
    proc.terminate()
    try:
        (CONFIG_DIR / "vision" / "overlay.json").unlink()
    except OSError:
        pass
    return True


def handle_run(assistant, text: str) -> bool:
    t = text.lower().strip(" .!?")
    if handle_programs(assistant, t):
        return True
    if _STOP_RE.match(t) and _LIVE.get("proc") is not None:
        name = _LIVE.get("name", "the program")
        stop_live()
        _say(assistant, f"Stopped {name}.")
        return True
    m = _RUN_RE.match(t)
    if m and kept_programs():
        return run_kept(assistant, m.group("name"))
    return False
