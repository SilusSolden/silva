"""Voice and typed commands for projects (window: silva/gui/silva_screen.py, data: silva/projects).

  "start a project to build a tiny propeller motor" / "new project called catapult"
  "open my projects" / "open the catapult project" / "switch to the propeller project"
  "show the plan" / "open the design" / "show the parts" / "show the files" / "show the ideas" / "project overview"
  "design it" / "design the parts" / "redesign this project"
  "revise the design: make the base wider" / "make the base 20 mm wider" / "make the lever 90 mm long"
  "add a part called lid 60 by 40 by 5" / "remove the cup" / "add an idea: use a rubber band"
  "undo the design change" / "go back to the last design"
  "add a step: sand the parts" / "mark research done" / "step 3 is done" / "what's the next step"
  "export the parts for printing" / "find pictures for this project"
  "what projects do I have" / "delete the catapult project" / "delete this project" (moved to projects\\_deleted, not erased)
  "restore the catapult project"  /  "price the parts" / "put the parts on the cost board"
  "show your screen" / "go home" / "close projects" (back to just the sphere) / "go full screen" / "exit full screen"
  "check the design" / "is it structurally sound" / "will it hold" / "fix the problems" / "how do I wire it"
  "make a folder called wiring" / "open the wiring folder"
  "test it" / "show me it working" / "fire it" / "drive it"  (plays the test on the Design page)
  "build it step by step" / "show me how it goes together"
  Make anything from words: "add a base 120 by 80 by 6", "put a 40 mm ball on top of the base", "add a cone 30 wide 50 tall",
  "add a ramp 100 long 40 wide 30 tall", "add a tube 20 across 60 long", "draw a line from the base to the ball",
  "add four wheels 60 across 8 thick", "connect the post to the cup"
  More ways to start: "I want to build a robot arm", "let's make a fan car", "help me design a bird feeder",
  "I have an idea for a marble run", "new build: rc boat", "project idea: solar charger"
  Engineering questions any time: see silva/knowledge/answers.py
"""

from __future__ import annotations

import re
import threading
import time
from difflib import SequenceMatcher

from silva import screen_link
from silva.logger import log_error, log_info
from silva.projects import cad, store

_BUSY: dict = {"job": ""}
_ASKED: dict = {"until": 0.0}  # she asked "what do you want to build?"; the next thing you say is the answer
_LOOSE_START = re.compile(
    r"\b(?:start|begin|create|make|do|open|set up|work on)\b.{0,24}\bnew project\b|\bnew project\b|"
    r"\b(?:start|begin|create|make)\b.{0,12}\b(?:a|another)\s+project\b|"
    r"\b(?:help me|i want to|i wanna|i'd like to|let'?s|can we|could we)\s+(?:build|make|design|create)\s+(?:something|stuff|a thing|things)\b",
    re.I,
)
_THING_AFTER = re.compile(r"\b(?:to build|to make|to design|for|called|named|about)\s+(?:a |an |my |the )?(.+?)(?:[.?!,]| can you| could you| please|$)", re.I)
_FILLER = re.compile(r"^(?:and|so|okay|ok|um+|uh+|well|hey|alright|right|now)\b[\s,]*", re.I)
_VIEW_WORDS = {"overview": "overview", "plan": "plan", "phases": "plan", "steps": "plan", "design": "design",
               "3d": "design", "model": "design", "cad": "design", "parts": "parts", "parts list": "parts",
               "files": "files", "ideas": "ideas", "inspiration": "ideas", "pictures": "ideas"}

_NEW = re.compile(
    r"^(?:(?:can you|could you|please|let'?s|lets|i want to|i'd like to)\s+)*"
    r"(?:start|create|make|begin|open|set up|setup|plan)\s+(?:a\s+|an\s+|me\s+a\s+)?new\s+project\b[\s:,-]*(?P<a>.*)$"
    r"|^(?:(?:can you|could you|please|let'?s|lets|i want to)\s+)*"
    r"(?:start|create|make|begin|set up|setup)\s+(?:a|an|me a)\s+project\b[\s:,-]*(?P<b>.*)$"
    r"|^new project\b[\s:,-]*(?P<c>.*)$",
    re.I,
)
_NEW_MORE = re.compile(
    r"^(?:(?:hey |ok |okay )?silva[, ]+)?(?:(?:can you|could you|please|will you)\s+)*"
    r"(?:(?:i want to|i wanna|i'd like to|i would like to|let'?s|lets|help me|can we|could we|we should|i'm going to|i am going to|"
    r"i'm gonna|i plan to|i'm planning to)\s+)"
    r"(?:build|make|design|create|engineer|prototype|put together|3d print|print)\s+(?:a|an|me a|my own|our own|some)\s+(?P<d>.+)$"
    r"|^(?:i have|i've got|i got|here'?s)\s+(?:a|an)\s+(?:new\s+)?(?:project\s+)?idea\s+(?:for|about|to build|to make)\s+(?:a|an)?\s*(?P<e>.+)$"
    r"|^(?:new|start a|start a new|another)\s+(?:build|invention|design project|maker project)\b[\s:,-]*(?P<f>.*)$"
    r"|^(?:project idea|build idea)[\s:,-]+(?P<g>.+)$",
    re.I,
)
# things that are someone else's job: the building planner, coding help, food, lists, media
_NOT_A_BUILD = re.compile(
    r"\b(house|home|building|room|kitchen|floor ?plan|blueprint|app|apps|website|web ?site|script|program|code|function|bot|mod|"
    r"game|playlist|video|song|beat|music|list|todo|to do|note|reminder|appointment|schedule|plan for|meal|dinner|lunch|breakfast|"
    r"cake|recipe|food|sandwich|coffee|tea|drink|call|joke|story|picture|image|photo|drawing|account|password|budget|graph|chart|"
    r"spreadsheet|sheet|doc|document|email|message)\b",
    re.I,
)
_LEAD = re.compile(r"^(?:called|named|for|about|to (?:build|make|design|create)|where i (?:build|make)|on)\s+", re.I)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s:'%.-]", " ", str(text or "").lower())).strip(" .")


_VAGUE = re.compile(r"(?:something|stuff|it|this|that|things?|a thing|anything|whatever|a project|one)(?: new| cool| fun| else)?", re.I)
_ABBREV = {"rc": "RC", "led": "LED", "leds": "LEDs", "usb": "USB", "diy": "DIY", "3d": "3D", "pc": "PC", "ai": "AI", "cnc": "CNC"}


def _wanted(rest: str) -> str:
    """The thing to build from what was said, or "" if it was vague ("something", "can you help me")."""
    rest = _LEAD.sub("", str(rest or "").strip())
    rest = re.split(r"[.?!]|\b(?:can you|could you|will you|would you|please|for me|help me|if you can)\b", rest)[0].strip(" ,")
    rest = re.sub(r"^(?:a|an|the|my|some|me a)\s+", "", rest, flags=re.I)
    if not rest or _VAGUE.fullmatch(rest):
        return ""
    return rest


def _ask_what(assistant) -> bool:
    _ASKED["until"] = time.time() + 90
    _say(assistant, "Sure. What do you want to build? Say it in a few words, like \"a tiny propeller motor\" or \"a phone stand\".")
    return True


def _title(words: str) -> str:
    words = re.sub(r"^(?:a|an|the|my|some)\s+", "", words.strip(" .:,-"), flags=re.I)
    words = re.split(r"\s+(?:that|which|so|to|with|using|for)\s+", words, maxsplit=1)[0]
    small = {"a", "an", "the", "of", "and", "for", "with", "to", "on", "in"}
    parts = words.split()[:6]
    return " ".join(_ABBREV.get(w.lower()) or (w if (i and w in small) else w[:1].upper() + w[1:]) for i, w in enumerate(parts)) or "New Project"


def _say(assistant, text: str) -> None:
    try:
        assistant.say(text, interruptible=False)
    except TypeError:
        assistant.say(text)


def _background(name: str, job) -> bool:
    if _BUSY["job"]:
        return False
    _BUSY["job"] = name

    def run():
        try:
            job()
        except Exception as exc:
            log_error(f"Project {name} failed", exc=exc)
        finally:
            _BUSY["job"] = ""

    threading.Thread(target=run, name=f"silva-project-{name}", daemon=True).start()
    return True


def _current_or_say(assistant):
    data = store.current()
    if data is None:
        _say(assistant, 'There are no projects yet. Say "start a project to build" and what you want to make.')
    return data


# ---------------------------------------------------------------- jobs

def _plan_job(assistant, slug: str, name: str, brief: str) -> None:
    from silva.projects import planner_ai, refs

    plan, by_model = planner_ai.make_plan(name, brief)
    from silva.projects import kinds

    category = kinds.label(name, brief)

    def apply(d):
        d["category"] = category
        d["brief"] = plan["brief"]
        d["plan"] = [{"text": t, "done": False} for t in plan["plan"]]
        d["phases"] = [{"name": ph["name"], "tasks": [{"text": t, "done": False} for t in ph["tasks"]]} for ph in plan["phases"]]
        d["ideas"] = plan["ideas"]
        d["next"] = plan["next"]
        d["wanted_parts"] = plan["parts"]
        d["search"] = plan["search"]
        store.note(d, "Plan made" + ("" if by_model else " (starter plan; the local model wasn't running)"))

    store.change(slug, apply)
    screen_link.show_project(slug, "plan")
    steps = len(plan["plan"])
    fresh = store.load(slug) or {}
    shopping = kinds.shopping_list(fresh)
    if category == "Computer build" and shopping:
        _say(assistant, f"I've labelled {name} as a computer build and saved the plan: {steps} steps. "
                        f"Now I'm looking up prices for {len(shopping)} parts and putting them on a cost board, one at a time.")
        _price_job(assistant, slug, shopping)
    else:
        _say(assistant, f"The plan for {name} is ready ({category.lower()}): {steps} steps in three phases. "
                        'Say "design it" when you want the 3D parts. When it\'s designed, do you want a 3D render, a solid picture, '
                        "or a 3D model you can grab and take apart?")
        import time as _time

        _OUTPUT_ASK.update(slug=slug, t=_time.time())
    found = refs.fetch(slug, plan["search"], 6)
    if found:
        store.change(slug, lambda d: (d.__setitem__("refs", found), store.note(d, f"Found {len(found)} reference pictures")))
        screen_link.reload_projects()


def _price_job(assistant, slug: str, items: list[dict]) -> None:
    """Prices searched first, then pasted onto the project's cost board one by one."""
    from silva.projects import kinds

    data = store.load(slug)
    if not data or not items:
        return

    def landed(label: str, price):
        screen_link.send("note", text=f"Cost board: {label} " + (f"${price:,.0f}" if price else "(price not found yet)"))

    board, total, found = kinds.fill_cost_board(data, items, on_item=landed)

    def apply(d):
        d["shopping"] = items
        d["cost_board"] = board
        store.note(d, f"Cost board '{board}': {len(items)} parts, about ${total:,.0f}")

    store.change(slug, apply)
    screen_link.reload_projects()
    missing = len(items) - found
    _say(assistant, f"The {board} cost board has {len(items)} parts, about ${total:,.0f} so far."
                    + (f" {missing} price{'s were' if missing != 1 else ' was'}n't found yet; the board keeps checking." if missing else "")
                    + " Prices come from a web search, so check them before you buy.")


def _design_job(assistant, slug: str) -> None:
    from silva.projects import planner_ai

    data = store.load(slug)
    if data is None:
        return
    wanted = data.get("wanted_parts") or [{"name": p["name"], "kind": p.get("kind", "print"), "qty": p.get("qty", 1)}
                                          for p in data.get("parts") or []]
    parts, by_model = planner_ai.make_design(data["name"], data.get("brief", ""), wanted)
    rows = cad.fit_checks(parts)

    def apply(d):
        store.keep_version(d)
        d["parts"] = parts
        d["version"] = int(d.get("version", 0)) + 1
        store.note(d, f"Design version {d['version']}: {len(parts)} parts" + ("" if by_model else " (starter shapes; the local model wasn't running)"))
        for ok, text in rows:
            if not ok:
                store.note(d, "Check: " + text)

    store.change(slug, apply)
    screen_link.show_project(slug, "design")
    checks = "Geometry checks passed." if cad.checks_passed(rows) else f"{sum(1 for ok, _ in rows if not ok)} check(s) need a look."
    extra = "" if by_model else " These are placeholder shapes. Tell me sizes, like \"make the base 120 mm wide\"."
    output = str(data.get("output") or "")
    shown = {"render": " Here's the 3D render.", "model": " Here's the 3D model, use your hands on it.", "both": " Here's the render and the model."}
    _say(assistant, f"Design ready: {len(parts)} parts. {checks}{extra}" + shown.get(output, ""))
    if output:
        _show_output(assistant, store.load(slug) or data, output)
    look_over(assistant, slug)  # she examines it even if you don't ask


def _refs_job(assistant, slug: str) -> None:
    from silva.projects import refs

    data = store.load(slug)
    if not data:
        return
    found = refs.fetch(slug, data.get("search") or data["name"], 6)
    if not found:
        _say(assistant, "I couldn't get reference pictures right now.")
        return
    store.change(slug, lambda d: (d.__setitem__("refs", found), store.note(d, f"Found {len(found)} reference pictures")))
    screen_link.show_project(slug, "ideas")
    _say(assistant, f"I found {len(found)} reference pictures. They're on the Ideas page.")


# ---------------------------------------------------------------- matching helpers

def _match_task(data: dict, spoken: str):
    """Best plan step or phase task for what was said. Returns (where, i, j) or None."""
    num = re.search(r"\bstep (\d+)\b", spoken)
    if num and 1 <= int(num.group(1)) <= len(data.get("plan") or []):
        return ("plan", int(num.group(1)) - 1, -1)
    words = re.sub(r"\b(mark|check off|tick off|tick|as|is|are|done|finished|complete|completed|the|step|task|off|i|have|ve)\b", " ", spoken)
    words = re.sub(r"\s+", " ", words).strip()
    if not words:
        return None
    best, score = None, 0.0
    for i, step in enumerate(data.get("plan") or []):
        ratio = SequenceMatcher(None, words, step.get("text", "").lower()).ratio()
        if words in step.get("text", "").lower():
            ratio = max(ratio, 0.8)
        if ratio > score:
            best, score = ("plan", i, -1), ratio
    for i, phase in enumerate(data.get("phases") or []):
        for j, task in enumerate(phase.get("tasks") or []):
            ratio = SequenceMatcher(None, words, task.get("text", "").lower()).ratio()
            if ratio > score:
                best, score = ("phase", i, j), ratio
    return best if score >= 0.6 else None


def _view_for(text: str) -> str:
    match = re.search(r"\b(?:show|open|go to|switch to|bring up|take me to|view)\s+(?:me\s+)?(?:the\s+|my\s+)?(?:project(?:'s)?\s+)?"
                      r"(overview|plan|phases|steps|design|3d|model|cad|parts list|parts|files|ideas|inspiration|pictures)\b"
                      r"(?:\s+(?:page|view|tab|for (?:this|the|my) project))?$", text)
    if match:
        return _VIEW_WORDS[match.group(1)]
    if re.fullmatch(r"(?:project|projects) (overview|plan|design|parts|files|ideas)", text):
        return _VIEW_WORDS[text.split()[1]]
    return ""


# ---------------------------------------------------------------- main entry

_SKILL_WORDS = [("engineering", r"\b(resistor|ohm|volts?|amps?|battery|wire gauge|torque|filament|pla|petg|strong|beam|hole size)\b"),
                 ("wiring", r"\bwir(e|ing)\b"), ("pricing", r"\b(price|cost board|cost)\b"), ("testing", r"\b(test|simulate|in action|fire it|drive it|build it)\b"),
                 ("design", r"\b(add|put|draw|paint|colou?r|make|wider|taller|thicker|longer|connect|wheels?|ball|cone|ramp|tube|line)\b")]


def handle_projects_speech(assistant, raw: str) -> bool:
    """Projects, design, engineering and learning commands. Each one handled counts toward that skill."""
    handled = _handle(assistant, raw)
    if handled:
        try:
            from silva.memory import learning

            text = _clean(raw)
            learning.record(next((k for k, pattern in _SKILL_WORDS if re.search(pattern, text)), "projects"))
        except Exception:
            pass
    return handled


_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly|that'?s right|do it|go ahead|please do|yes please|"
                  r"yeah do that|sounds good|of course|definitely|uh huh)(?: silva)?")
_NO = re.compile(r"(?:no|nope|nah|don'?t|no thanks|not really|wrong|that'?s wrong|never mind|leave it)(?: silva)?")


_FORGET_LAST = re.compile(r"^(?:(?:please|silva|okay|ok|no)[, ]+)*(?:forget|delete|remove|undo|unlearn|take back|get rid of) "
                         r"(?:the )?(?:last|latest|newest) (?:thing|one|word|phrase|skill) (?:you learned|you learnt|you saved|i taught you)"
                         r"(?: please)?$|^(?:forget|unlearn|delete) (?:what|the thing) you (?:just )?learned$")
_FORGET_THAT = re.compile(r"^(?:(?:please|silva|okay|ok|no)[, ]+)*(?:forget|unlearn|delete) (?:that )?(?:you learned |what you learned about )?"
                          r"[\"']?(?P<what>.+?)[\"']? (?:means|is the same as) [\"']?(?P<meant>.+?)[\"']?$")


def _forget_learned(assistant, text: str) -> bool:
    """"forget the last thing you learned", "forget that turn off your visuals means turn off your eyes"."""
    from silva.memory import learned_list

    user = learned_list.current_user()
    if _FORGET_LAST.match(text):
        rows = [r for r in learned_list.everything(user) if r["kind"] in ("code", "hearing", "phrase")]
        if not rows:
            _say(assistant, "I haven't learned anything from you yet.")
            return True
        gone = learned_list.forget(rows[0]["id"], user)
        _say(assistant, f"Forgotten: {rows[0]['title']}." if gone else "I couldn't take that one out. Try the Learning page.")
        screen_link.send("learning")
        return True
    m = _FORGET_THAT.match(text)
    if m:
        said = m.group("what").strip().lower()
        for row in learned_list.everything(user):
            if row["kind"] in ("code", "hearing") and f'"{said}"' in row["title"].lower():
                learned_list.forget(row["id"], user)
                _say(assistant, f"Forgotten: {row['title']}.")
                screen_link.send("learning")
                return True
        _say(assistant, f"I don't have anything learned for \"{said}\". You can see everything on my Learning page.")
        return True
    return False


def _learning_commands(assistant, text: str, raw: str) -> bool:
    from silva.memory import learning

    if _forget_learned(assistant, text):
        return True
    from silva.memory import learned_list

    if learned_list.handle(assistant, text, _say):  # "what have you learned (and how)?", "explain number 2"
        return True

    # she just asked "should X mean Y from now on?": a plain yes or no answers it
    if learning.asking():
        if _YES.fullmatch(text):
            item = learning.answer_yes()
            live = learning._live() or (item or {}).get("kind") == "hearing"
            _say(assistant, "Got it, I'll remember that." + (" It works from now on." if live else " It starts after you say \"update\"."))
            screen_link.send("learning")
            return True if item else False
        if _NO.fullmatch(text):
            learning.answer_no()
            _say(assistant, "Okay, I won't.")
            return True
    elif _YES.fullmatch(text) or _NO.fullmatch(text):
        # a yes/no right after you already decided it on the Learning page: say so instead of small talk
        import time as _time

        just = [p for p in learning.proposals() if p.get("decided") and _time.time() - float(p["decided"]) < 90]
        if just:
            done = just[-1]
            _say(assistant, f"You already {'approved' if done['status'] == 'approved' else 'answered'} that one on my Learning page"
                 + (f": {done['title'][:60]}." if done.get("title") else "."))
            return True

    if re.fullmatch(r"(?:show|open|what are) (?:me )?(?:your |what you'?ve |what you have )?(?:learned|learnt|learning|skills|proposals|"
                    r"learning page|improvements)(?: page)?|what have you learned|what did you learn", text):
        screen_link.start(assistant)
        screen_link.send("learning")
        waiting = learning.pending()
        _say(assistant, "Here's what I've learned and my skills." + (f" {len(waiting)} thing{'s are' if len(waiting) != 1 else ' is'} "
                        "waiting for your OK." if waiting else ""))
        return True
    if learning.pending() and re.fullmatch(r"(?:yes,? )?(?:approve|accept)(?: it| that| the change| the proposal)?|yes,? (?:add|learn) (?:it|that)|"
                                           r"(?:ok|okay),? (?:learn|add) (?:it|that)", text):
        item = learning.approve()
        screen_link.send("learning")
        _say(assistant, f"Added to my learned code: {item['title']}. It starts working after you say \"update\".")
        return True
    if learning.pending() and re.fullmatch(r"(?:no,? )?(?:reject|decline)(?: it| that| the change| the proposal)?|(?:no,? )?don'?t (?:learn|add) (?:it|that)", text):
        item = learning.reject()
        screen_link.send("learning")
        _say(assistant, f"Okay, I won't learn that: {item['title']}.")
        return True
    reply = re.fullmatch(r"(?:when|if|whenever) i say (.+?),? (?:you |then you |you should |just )?(?:say|reply|answer|respond(?: with)?|tell me)\s+(.+)", text)
    if reply:
        cut = re.search(r"\b(?:say|reply|answer|respond(?: with)?|tell me)\s+", str(raw)[len(str(raw)) - len(reply.group(2)) - 30:], re.I)
        said_raw = reply.group(2)
        item = learning._ask(learning.propose_reply(reply.group(1), said_raw))
        if item:
            screen_link.send("learning")
            _say(assistant, learning.say_proposal(item))
        else:
            _say(assistant, "I already have that one.")
        return True
    teach = re.fullmatch(
        r"(?:when|if|whenever) i (?:say|tell you) (.+?),? (?:i mean|it means|that means|do|you should|then|just|i want you to) (.+)"
        r"|(?:learn that|from now on,?) (.+?) means (.+)|(.{3,40}?) (?:means|is the same as|is another way of saying) (.+)"
        r"|(?:you can also say|i also say|i sometimes say|i might say) (.+?) (?:for|instead of|when i mean) (.+)", text)
    if teach and not re.match(r"(?:that|it|this|what|which|who) ", text):
        groups = [g for g in teach.groups() if g is not None]
        said, meant = groups[0], groups[1]
        item = learning._ask(learning.propose_alias(said, meant, "conversation", f'You taught me that "{said}" means "{meant}".'))
        if item:
            screen_link.send("learning")
            _say(assistant, learning.say_proposal(item))
        else:
            _say(assistant, "I already have that one, or it's waiting for your OK on the Learning page.")
        return True
    fact = re.match(r"(?:learn this|learn that|add (?:this )?to your knowledge|remember this fact|teach yourself)[:,]?\s+(.+)", text)
    if fact:
        cut = re.search(r"(?:learn this|learn that|knowledge|fact|teach yourself)[:,]?\s+", str(raw), re.I)
        item = learning._ask(learning.propose_fact(str(raw)[cut.end():] if cut else fact.group(1)))
        if item:
            screen_link.send("learning")
            _say(assistant, learning.say_proposal(item))
        else:
            _say(assistant, "I already know that, or it's waiting for your OK.")
        return True
    if re.match(r"(?:what|how|why|when|which|do you know|tell me)\b", text):
        known = learning.fact_for(text)
        if known:
            _say(assistant, f"You taught me this: {known}")
            return True
    return False


def _say_fn(assistant):
    return lambda line: _say(assistant, line)


def _handle(assistant, raw: str) -> bool:
    text = _clean(raw)
    if not text:
        return False
    try:  # programs and her eyes can ask her to say things ("What is it?" after you drag an outline): keep that inbox open
        from silva.memory import tasks

        tasks.bridge(assistant)
    except Exception:
        pass
    try:  # the part designer and Silva's robot body ("design a bracket like the reference", "design a robot body for $500")
        from silva.projects import design_talk

        if design_talk.handle(assistant, raw, _say_fn(assistant)):
            return True
    except Exception as exc:
        log_error("Part designer failed", exc=exc)
    try:  # step-by-step wiring guides, safely ("help me wire two motors", "next", "why?", "help me build your robot body")
        from silva.knowledge import circuits

        if circuits.handle(assistant, raw, _say):
            return True
    except Exception as exc:
        log_error("Wiring guide failed", exc=exc)
    try:  # her brain = this PC ("this is your brain", "treat it well", "I'm getting you a new brain", "your new GPU is ...")
        from silva.memory import my_brain

        if my_brain.handle(assistant, raw, _say):
            return True
    except Exception as exc:
        log_error("Brain command failed", exc=exc)
    try:  # self-healing, skills and her way of speaking ("check yourself", "make a skill for ...", "don't say ...")
        from silva.commands import growth_handler

        if growth_handler.handle(assistant, text, raw):
            return True
    except Exception as exc:
        log_error("Growth command failed", exc=exc)
    try:
        if _learning_commands(assistant, text, raw):
            return True
    except Exception as exc:
        log_error("Learning command failed", exc=exc)
    try:  # her voice and accent ("use a British accent", "make a new voice called Nova...")
        from silva import voice_style

        if voice_style.handle(assistant, text):
            return True
    except Exception as exc:
        log_error("Voice style command failed", exc=exc)
    try:  # her eyes and the HUD ("turn on your eyes", "what am I holding?", "who is here?", "show the HUD")
        from silva.vision import eyes

        if eyes.handle(assistant, text):
            return True
    except Exception as exc:
        log_error("Eyes command failed", exc=exc)

    # graphics card ("stop using the graphics card", "you can use the gpu", "what's using the graphics card")
    gpu = r"(?:the )?(?:graphics card|gpu|video card)"
    if re.fullmatch(rf"(?:stop|don'?t|do not|never) (?:use|using|touch) {gpu}(?: at all| anymore)?|{gpu} off|turn off {gpu}(?: use)?|"
                    rf"keep off {gpu}|(?:go|run) (?:on )?(?:the )?(?:processor|cpu) only", text):
        from silva import gpu_policy

        gpu_policy.set_mode("off")
        _say(assistant, "Okay. I won't use the graphics card. Everything of mine runs on the processor now.")
        return True
    if re.fullmatch(rf"(?:you can|go ahead and|please)? ?(?:use|allow) {gpu}(?: again| for (?:short jobs|the model))?|{gpu} on|"
                    rf"turn on {gpu}(?: use)?", text):
        from silva import gpu_policy

        gpu_policy.set_mode("on")
        _say(assistant, "Okay. I'll use the graphics card for short jobs, never while a game or anything full screen is running.")
        return True
    if re.fullmatch(rf"(?:(?:you can |please )?use (?:a little|a bit|a tiny bit|a small (?:bit|share|part)|some) of {gpu}(?: when (?:you(?:'re| are)|the (?:processor|cpu) is) busy)?|"
                    rf"(?:turn on |use )?(?:the )?small {gpu}(?: share| mode)|go back to (?:the )?small (?:share|gpu|graphics card)(?: mode)?)", text):
        from silva import gpu_policy

        gpu_policy.set_mode("small")
        _say(assistant, f"Okay, a small share: when the processor is 60% busy or more, part of my AI model's work moves to the "
                        f"graphics card, at most about {gpu_policy.small_budget_gb():.1f} GB of it. Never if the card is busy, hot or short on memory.")
        return True
    if re.fullmatch(rf"(?:what'?s|what is|is anything|are you) (?:using|on) {gpu}(?: right now)?|(?:are you using|do you use) {gpu}(?: right now)?", text):
        from silva import gpu_policy

        _say(assistant, gpu_policy.report())
        return True

    # the screen itself
    if re.fullmatch(r"(?:show|open|bring up|bring back)\s+(?:your|the|silva'?s?)\s+(?:main\s+)?screen", text):
        screen_link.start(assistant) if not screen_link.screen_running() else screen_link.reopen()
        screen_link.show_project("", "home")
        _say(assistant, "Here's my screen.")
        return True

    # back to the main screen (just the sphere)
    if re.fullmatch(r"(?:close|hide|exit|leave) (?:my |the )?projects?(?: page| view)?|(?:go|take me) (?:back )?home|"
                    r"(?:show|go to|back to) (?:the |your )?(?:main|home) (?:screen|page)", text) and screen_link.screen_running():
        screen_link.show_project("", "home")
        _say(assistant, "Back to the main screen.")
        return True

    # engineering questions, any time ("what resistor for a blue led on 5 volts", "how do I wire a servo")
    try:
        from silva.knowledge.answers import answer as engineering_answer

        reply = engineering_answer(raw)
        if reply:
            _say(assistant, reply)
            return True
    except Exception as exc:
        log_error("Engineering answer failed", exc=exc)

    # full screen
    if re.fullmatch(r"(?:go |make it |make yourself |switch to |turn on )?full ?screen(?: mode)?(?: please)?|"
                    r"(?:fill|take up) the (?:whole )?screen", text) and screen_link.screen_running():
        screen_link.send("fullscreen", on=True)
        _say(assistant, "Full screen.")
        return True
    if re.fullmatch(r"(?:exit|leave|stop|turn off|get out of|close) full ?screen(?: mode)?|(?:go )?windowed(?: mode)?|"
                    r"make (?:it|yourself) smaller", text) and screen_link.screen_running():
        screen_link.send("fullscreen", on=False)
        _say(assistant, "Back to a window.")
        return True

    # she asked what to build: this answer starts the project
    if time.time() < _ASKED["until"] and not (_NEW.match(_FILLER.sub("", text)) or _NEW_MORE.match(_FILLER.sub("", text))
                                             or _LOOSE_START.search(text)):
        _ASKED["until"] = 0.0
        answer = _FILLER.sub("", text).strip()
        answer = re.sub(r"^(?:i want to |i'd like to |let'?s |maybe |probably |how about )?(?:build|make|design|create)?\s*(?:a |an |some )?", "", answer)
        if answer and answer not in ("nothing", "never mind", "nevermind", "no", "cancel", "stop") and len(answer.split()) <= 15 \
                and not _NOT_A_BUILD.search(answer):
            answer = _wanted(answer) or answer
            return _start_project(assistant, answer)

    # new project
    loose = _FILLER.sub("", text)
    if not _NEW.match(loose) and not _NEW_MORE.match(loose) and _LOOSE_START.search(loose):
        thing = _THING_AFTER.search(loose)
        wanted = _wanted(thing.group(1)) if thing else ""
        if wanted and not _NOT_A_BUILD.search(wanted):
            return _start_project(assistant, wanted)
        return _ask_what(assistant)
    text = loose
    found = _NEW.match(text)
    more = None if found else _NEW_MORE.match(text)
    if more:
        wanted = next((g for g in more.groups() if g is not None), "").strip()
        if wanted and not _NOT_A_BUILD.search(wanted) and len(wanted.split()) <= 12:
            found = more
    if found:
        rest = _wanted(next((g for g in found.groups() if g is not None), ""))
        if not rest:
            return _ask_what(assistant)
        return _start_project(assistant, rest)
    return _rest_of_commands(assistant, raw, text)


def _start_project(assistant, rest: str) -> bool:
    if True:
        name = _title(rest)
        data = store.create(name, rest)
        screen_link.start(assistant)
        screen_link.show_project(data["slug"], "overview")
        if _background("plan", lambda: _plan_job(assistant, data["slug"], name, rest)):
            _say(assistant, f"Starting the {name} project. I'm putting the plan together now.")
        else:
            _say(assistant, f"Started the {name} project. I'm still busy with another one, so say \"make the plan\" in a moment.")
        return True


def _rest_of_commands(assistant, raw: str, text: str) -> bool:
    """Opening, switching, pages, design changes, review, folders... (after the new-project checks)."""
    if re.fullmatch(r"(?:what|which) projects? (?:do i have|have i got|are there)|list (?:my )?projects", text):
        rows = store.all_projects()
        if not rows:
            _say(assistant, "You don't have any projects yet.")
        else:
            _say(assistant, f"You have {len(rows)} project{'s' if len(rows) != 1 else ''}: " + ", ".join(r["name"] for r in rows[:8]) + ".")
        return True

    # open / switch
    opened = re.fullmatch(r"(?:open|show|switch to|go to|load|bring up)\s+(?:my\s+|the\s+)?(?:(.+?)\s+)?projects?(?:\s+(?:called|named)\s+(.+))?", text)
    if opened and not _view_for(text):
        which = (opened.group(2) or opened.group(1) or "").strip()
        if which in ("", "my", "the", "all", "all my", "all the"):
            data = store.current()
        elif re.search(r"\b(building|floor|blueprint|planner|coding|code|python|script)\b", which):
            return False  # the 3D building planner and coding help have their own "project" words
        else:
            data = store.find(which)
            if data is None:
                if not opened.group(2):
                    return False  # not clearly one of these projects; let Silva's other commands try
                _say(assistant, f"I couldn't find a project called {which}.")
                return True
        screen_link.start(assistant)
        if data:
            store.set_current(data["slug"])
            screen_link.show_project(data["slug"], "overview")
            _say(assistant, f"I've opened the {data['name']} project for you.")
        else:
            screen_link.reopen()
            _say(assistant, 'No projects yet. Say "start a project to build" and what you want to make.')
        return True

    if re.fullmatch(r"(?:delete|remove|get rid of|trash) (?:this|the|my current|the current) project", text):
        data = store.current()
        if not data:
            _say(assistant, "There's no project open.")
            return True
        store.delete(data["slug"])
        screen_link.show_project("", "home")
        _say(assistant, f"I moved {data['name']} to the deleted projects folder. Say \"restore the {data['name']} project\" to bring it back.")
        return True
    restoring = re.fullmatch(r"(?:restore|undelete|bring back|recover) (?:the |my )?(.+?) project", text)
    if restoring:
        back = store.restore(restoring.group(1))
        if back is None:
            _say(assistant, f"I couldn't find a deleted project called {restoring.group(1)}.")
            return True
        screen_link.show_project(back["slug"], "overview")
        _say(assistant, f"{back['name']} is back.")
        return True
    deleting = re.fullmatch(r"(?:delete|remove|get rid of|trash)\s+(?:the\s+|my\s+)?(.+?)\s+project", text)
    if deleting:
        data = store.find(deleting.group(1))
        if not data:
            _say(assistant, f"I couldn't find a project called {deleting.group(1)}.")
            return True
        store.delete(data["slug"])
        screen_link.show_project("", "overview")
        _say(assistant, f"I moved the {data['name']} project to the deleted projects folder. It isn't erased, so it can come back.")
        return True

    # from here on, only when there's a project and the words are clearly about it
    view = _view_for(text)
    about_project = "project" in text or "design" in text or screen_link.screen_running()
    if view and about_project:
        data = _current_or_say(assistant)
        if data:
            screen_link.start(assistant)
            screen_link.show_project(data["slug"], view)
            _say(assistant, f"Here's the {view if view != 'overview' else 'project overview'}.")
        return True

    if re.fullmatch(r"(?:design it|design (?:the|my|this) (?:parts|project|thing)|make (?:the|a) 3d (?:design|model|parts)|"
                    r"(?:re ?design|regenerate|redo) (?:it|the design|this project|the parts|this))", text):
        data = _current_or_say(assistant)
        if data:
            if _background("design", lambda: _design_job(assistant, data["slug"])):
                screen_link.show_project(data["slug"], "design")
                _say(assistant, f"Designing the parts for {data['name']}. This takes a minute.")
            else:
                _say(assistant, "I'm still working on the last one. Give me a moment.")
        return True

    if re.fullmatch(r"(?:make|redo|create) (?:the|a) (?:project )?plan(?: again)?", text) and store.current():
        data = store.current()
        if _background("plan", lambda: _plan_job(assistant, data["slug"], data["name"], data.get("brief") or data["name"])):
            _say(assistant, f"Working out the plan for {data['name']}.")
        return True

    if re.fullmatch(r"find (?:some |more )?(?:reference )?(?:pictures|photos|images|inspiration)(?: for (?:this|the|my) project)?", text):
        data = _current_or_say(assistant)
        if data:
            if _background("pictures", lambda: _refs_job(assistant, data["slug"])):
                _say(assistant, "Looking for reference pictures.")
        return True

    if re.fullmatch(r"(?:price|find prices for|look up prices for|cost|add|put) (?:the |all the |my )?(?:parts|shopping list|things to buy)"
                    r"(?: (?:on|to|onto) (?:the |a )?cost board)?|(?:make|start) (?:a )?cost board for (?:this|the|my) project", text):
        data = _current_or_say(assistant)
        if data:
            from silva.projects import kinds

            items = kinds.shopping_list(data)
            if not items:
                _say(assistant, "There's nothing to buy on this project yet. Mark a part as \"buy\" on the Parts page, or add bought parts.")
            elif _background("prices", lambda: _price_job(assistant, data["slug"], items)):
                _say(assistant, f"Looking up prices for {len(items)} parts, then adding them to the {data['name']} cost board.")
        return True
    if re.fullmatch(r"(?:export|save) (?:the )?(?:parts|design|stl files?|stls?)(?: for (?:printing|the printer|3d printing))?|"
                    r"get (?:the )?parts ready (?:for|to) print", text):
        data = _current_or_say(assistant)
        if data:
            parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
            out = cad.export_parts(parts, store.folder(data["slug"]) / "exports")
            if out:
                store.change(data["slug"], lambda d: store.note(d, f"Exported {len(out)} STL files"))
                screen_link.show_project(data["slug"], "files")
                _say(assistant, f"Saved {len(out)} STL file{'s' if len(out) != 1 else ''} in the project's exports folder, ready for a slicer.")
            else:
                _say(assistant, "There are no printed parts to export yet.")
        return True

    data = store.current()
    if data is None:
        return False

    # how you want to see it (a 3D render picture, or the 3D model / hologram), and questions about it
    if _project_questions(assistant, data, text):
        return True

    if re.fullmatch(r"(?:undo|reverse|take back) (?:the |that |my )?(?:last )?design(?: change)?|undo (?:the |that )?(?:last )?(?:design )?change "
                    r"(?:to|on) the design|(?:go|put it) back to the (?:last|previous|old) design|put the design back", text):
        result = {}
        fresh = store.change(data["slug"], lambda d: result.__setitem__("ok", store.undo(d)))
        if not result.get("ok"):
            _say(assistant, "There's no earlier design to go back to.")
            return True
        screen_link.show_project(data["slug"], "design")
        _say(assistant, f"Done. The design is back the way it was (now version {fresh['version']}).")
        return True

    test = re.fullmatch(r"(?:test it|run (?:a |the )?(?:test|simulation)|test (?:it|the design|the build|the project|this)(?: out)?|"
                        r"simulate (?:it|the design|this)|show (?:me )?(?:it|how it) (?:working|works|in action|work)|"
                        r"show (?:me )?what it (?:does|will do)|what will it do|try it(?: out)?|put it to the test|fire it|launch it|drive it|"
                        r"(?:let'?s )?see (?:it|how it) (?:work|works|in action))", text)
    build = re.fullmatch(r"(?:build it|assemble it)(?: step by step| for me| in order)?|show (?:me )?(?:how it goes together|the assembly|the build(?: order)?)|"
                         r"how does it go together|(?:show|play) (?:the )?(?:assembly|build) (?:steps|animation)", text)
    if test or build:
        from silva.projects import simulate

        parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
        words = data.get("brief", "") + " " + data.get("name", "")
        sim = simulate.plan_build(parts, words) if build else simulate.plan(parts, words)
        if sim["kind"] == "none":
            _say(assistant, "There's nothing to test yet. Tell me what to make, or say \"design it\".")
            return True
        screen_link.start(assistant)
        screen_link.send("simulate", slug=data["slug"], mode="build" if build else "test")
        _say(assistant, sim["text"])
        return True
    if re.fullmatch(r"(?:check|review|inspect|test|analy[sz]e|look over|go over) (?:the |my |this )?(?:design|project|build|parts)"
                    r"(?: for (?:problems|issues|me))?|is (?:it|the design|this|my design) (?:structurally )?(?:sound|strong enough|safe|ok|good)"
                    r"(?: enough)?|will it (?:hold|work|break|tip over|stand)|(?:how can i |help me )?improve (?:it|the design|my design|this)|"
                    r"what(?:'s| is) wrong with (?:it|the design|my design)|(?:do an |run an? )?engineering (?:check|review)", text):
        _review(assistant, data)
        return True
    if re.fullmatch(r"(?:fix|apply) (?:the |all the |those )?(?:problems|issues|fixes|suggestions|it)(?: for me)?|make (?:it|the design) "
                    r"(?:stronger|sturdier|safer)|improve (?:it|the design) for me|fix (?:the )?design", text):
        return _apply_fixes(assistant, data)
    if re.fullmatch(r"(?:how (?:do|should|would) i wire (?:it|this|this up|it up|the project|everything)|show (?:me )?the wiring(?: plan)?|"
                    r"wiring plan|(?:make|give me) (?:a |the )?wiring (?:plan|diagram)|how do i connect (?:it|everything))", text):
        result = _review(assistant, data, speak=False)
        wiring = result.get("wiring") or {}
        if wiring.get("steps"):
            _say(assistant, f"Here's the wiring plan: {wiring['summary']}. The steps, checks and test code are on the Review page.")
        else:
            _say(assistant, "This project has no electrical parts yet. Add a motor, battery or LED to the parts or the brief and I'll plan the wiring.")
        return True
    folder_new = re.match(r"(?:make|create|add|new)(?: a| me a)?(?: new)? folder(?: called| named| for)?\s+(.+?)(?:\s+(?:in|inside) (?:the )?(.+?) folder)?$", text)
    if folder_new and folder_new.group(1).strip() not in ("", "folder"):
        inside = store.find_folder(data["slug"], folder_new.group(2)) if folder_new.group(2) else ""
        path = store.make_folder(data["slug"], folder_new.group(1), inside)
        if path is None:
            _say(assistant, "I couldn't use that as a folder name.")
            return True
        rel = path.relative_to(store.folder(data["slug"])).as_posix()
        store.change(data["slug"], lambda d: store.note(d, f"New folder: {rel}"))
        screen_link.send("folder", slug=data["slug"], path=rel)
        _say(assistant, f"Made a folder called {path.name} in {data['name']}.")
        return True
    folder_open = re.fullmatch(r"(?:open|show|go to|show me|what'?s in) (?:the |my )?(.+?) folder", text)
    if folder_open and folder_open.group(1) not in ("project", "projects", "silva"):
        rel = store.find_folder(data["slug"], folder_open.group(1))
        if not rel:
            return False
        folders, files = store.list_folder(data["slug"], rel)
        screen_link.send("folder", slug=data["slug"], path=rel)
        _say(assistant, f"The {rel.split('/')[-1]} folder has {len(folders)} folder{'s' if len(folders) != 1 else ''} and "
                        f"{len(files)} file{'s' if len(files) != 1 else ''}.")
        return True

    colours = "|".join(sorted(cad.COLOURS, key=len, reverse=True))
    paint = re.fullmatch(rf"(?:paint|colou?r|make|turn|change)\s+(?:the\s+|all\s+(?:the\s+)?|every\s+)?(.+?)\s+(?:to\s+|in\s+)?"
                         rf"(?:the\s+colou?r\s+)?(?:a\s+)?({colours}|#?[0-9a-f]{{6}})(?:\s+colou?r(?:ed)?)?", text)
    if paint and (data.get("parts") or []):
        target, colour = paint.group(1).strip(), cad._colour(paint.group(2))
        parts_now = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
        if target in ("everything", "it all", "all", "all of it", "the whole thing", "whole thing", "parts", "all parts", "the design", "design"):
            chosen = [p["id"] for p in parts_now]
        elif target in ("it", "that", "that part", "this part"):
            chosen = [parts_now[-1]["id"]]
        else:
            words = target.rstrip("s")
            chosen = [p["id"] for p in parts_now if re.search(rf"\b{re.escape(words)}", p["name"].lower())]
            if not chosen:
                one = cad.find_part(parts_now, target)
                chosen = [one["id"]] if one else []
        if chosen:
            store.change(data["slug"], lambda d: [p.__setitem__("color", colour) for p in d.get("parts") or [] if p.get("id") in chosen])
            screen_link.show_project(data["slug"], "design")
            _say(assistant, f"Painted {len(chosen)} part{'s' if len(chosen) != 1 else ''} {paint.group(2)}.")
            return True

    revise = re.match(r"(?:revise|change|update|edit) (?:the )?design[:,]?\s+(.+)", text)
    design_words = re.search(r"\b(wider|narrower|thinner|thicker|taller|shorter|longer|deeper|bigger|smaller|larger|clearance|"
                             r"wide|tall|thick|long|deep|high)\b", text)
    parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
    removing = re.match(r"(?:remove|delete|take out|get rid of) (?:the |that )?", text) and parts and cad.find_part(parts, text) and (
        "part" in text or screen_link.screen_running())
    adding = re.match(r"(?:make|create|draw|build) (?:me )?(?:a|an|another|one more|two|three|four) ", text)
    if revise or removing or (not adding and design_words and text.startswith(("make ", "set ", "change ")) and parts and cad.find_part(parts, text)):
        wish = revise.group(1) if revise else text
        if re.match(r"(?:add|put)\b", wish) and re.search(r"\b(part|piece|rod|axle|pin|cup|block|plate)\b", wish):
            return _add_part(assistant, data, wish)
        changed, what = cad.revise(parts, wish)
        if not changed:
            _say(assistant, what or 'I couldn\'t work out that change. Try "make the base 20 mm wider" or "make the lever 90 mm long".')
            return True

        def apply(d):
            store.keep_version(d)
            d["parts"] = parts
            d["version"] = int(d.get("version", 0)) + 1
            store.note(d, f"Version {d['version']}: {what}")

        store.change(data["slug"], apply)
        rows = cad.fit_checks(parts)
        screen_link.show_project(data["slug"], "design")
        tail = " Geometry checks passed." if cad.checks_passed(rows) else " " + next(t for ok, t in rows if not ok) + "."
        _say(assistant, what + "." + tail)
        return True

    builder = re.match(r"(?:can you |could you |please |now )?(?:(?:add|put|place|draw|stick|attach|mount)\s+(?:me\s+)?"
                       r"(?:a|an|another|one more|some|two|three|four|five|six|\d+)?\b|(?:make|build|create|give it)\s+(?:me\s+)?"
                       r"(?:a|an|another|one more|two|three|four|five|six|\d+)\b)", text)
    shape_word = any(re.search(pattern, text) for _, pattern in cad._SHAPE_WORDS) or re.search(r"\b(part|piece|shape)\b", text)
    if builder and shape_word and (re.search(r"\d", text) or "called" in text or "named" in text or cad._relation(parts, text)[0]
                                   or screen_link.screen_running() or text.startswith(("add", "draw", "put"))):
        return _add_part(assistant, data, text)
    if parts and re.match(r"(?:connect|join|link) (?:the )?.+? (?:to|and|with) (?:the )?.+", text):
        return _add_part(assistant, data, "line " + text)

    idea = re.match(r"(?:add|save|note|write down) (?:an |this |my |the )?idea[:,]?\s+(?:that\s+)?(.+)", text)
    if idea:
        value = str(raw).strip()
        cut = re.search(r"idea[:,]?\s+(?:that\s+)?", value, re.I)
        value = value[cut.end():].strip() if cut else idea.group(1)
        store.change(data["slug"], lambda d: d["ideas"].append(value[:200]))
        screen_link.reload_projects()
        _say(assistant, "Added to your ideas.")
        return True

    step = re.match(r"add (?:a |another )?step[:,]?\s+(.+)|add (.+?) to (?:the|my) plan", text)
    if step:
        value = (step.group(1) or step.group(2)).strip()
        store.change(data["slug"], lambda d: d["plan"].append({"text": value[:1].upper() + value[1:], "done": False}))
        screen_link.reload_projects()
        _say(assistant, "Added to the plan.")
        return True

    if re.search(r"\b(?:mark|check off|tick off|tick)\b.+\b(?:done|finished|complete)\b|^(?:step \d+|.{3,40}) (?:is|are) (?:done|finished|complete)$", text):
        found = _match_task(data, text)
        if not found:
            return False
        where, i, j = found

        def tick(d):
            item = d["plan"][i] if where == "plan" else d["phases"][i]["tasks"][j]
            item["done"] = True

        fresh = store.change(data["slug"], tick)
        screen_link.reload_projects()
        item = fresh["plan"][i] if where == "plan" else fresh["phases"][i]["tasks"][j]
        _say(assistant, f"Ticked off: {item['text']}.")
        return True

    if re.fullmatch(r"(?:what'?s|what is) (?:the |my )?next (?:step|thing to do)(?: (?:for|on|in) (?:the |my |this )?project)?", text):
        todo = [s["text"] for s in data.get("plan") or [] if not s.get("done")]
        _say(assistant, f"Next for {data['name']}: {todo[0]}." if todo else f"Every step of {data['name']} is ticked off.")
        return True

    return False


_OUTPUT_ASK: dict = {"slug": "", "t": 0.0}
_PROJECT_WORDS = re.compile(r"\b(?:design|project|build|model|structure|frame|circuit|wiring|parts|drawing|diagram|schematic|"
                            r"prototype|layout|setup)\b")


def _show_output(assistant, data: dict, output: str) -> None:
    """Open it the way you chose: the render (her shaded Design page), the model (hologram), or both."""
    if output in ("render", "both"):
        screen_link.start(assistant)
        screen_link.show_project(data["slug"], "design")
    if output in ("model", "both"):
        try:
            from silva.vision import holo

            holo.show({"project": data["slug"], "name": data.get("name", "")}, assistant)
        except Exception as exc:
            log_error("Hologram open failed", exc=exc)


def _project_questions(assistant, data: dict, text: str) -> bool:
    import time as _time

    from silva.knowledge import review
    from silva.projects import ask_phrases

    choosing = _OUTPUT_ASK.get("slug") == data["slug"] and _time.time() - float(_OUTPUT_ASK.get("t", 0)) < 900
    kind = ask_phrases.intent(text, choosing=choosing)
    if kind in ("render", "model", "both"):
        _OUTPUT_ASK.update(slug="", t=0.0)
        store.change(data["slug"], lambda d: (d.__setitem__("output", kind),
                                               store.note(d, f"You chose to see it as {'a 3D render and a 3D model' if kind == 'both' else 'a 3D ' + kind}")))
        what = {"render": "a 3D render (a solid, lit picture)", "model": "a 3D model you can grab and take apart (the hologram)",
                "both": "both: the 3D render and the 3D model"}[kind]
        if data.get("parts"):
            _show_output(assistant, data, kind)
            _say(assistant, f"Okay, {data['name']} as {what}. Here it is.")
        else:
            _say(assistant, f"Got it, I marked {data['name']} down for {what}. That's what I'll show you once it's designed.")
        return True
    if kind not in ("review", "info", "improve"):
        return False
    # "tell me about it" in the middle of a chat isn't about the project: only if you name it or worked on it lately
    recent = _time.time() - float(data.get("updated", 0) or 0) < 1800
    if not (_PROJECT_WORDS.search(text) or recent):
        return False
    if kind == "review":
        _review(assistant, data)
        return True
    if kind == "info":
        screen_link.start(assistant)
        screen_link.show_project(data["slug"], "overview")
        _say(assistant, review.summary(data))
        return True
    tips = review.improvements(data)
    screen_link.show_project(data["slug"], "review")
    if not tips:
        _say(assistant, f"{data['name']} checks out. To go further: lighter parts where there's extra strength, "
                        "or a test run (say \"test it\") to see it work.")
    else:
        _say(assistant, f"Here's what would make {data['name']} better, most important first. " + " ".join(
            f"{i}. {t}" for i, t in enumerate(tips, 1)) + " Say \"fix the problems\" and I'll change what I can.")
    return True


def look_over(assistant, slug: str) -> None:
    """She looks at a finished design on her own (you didn't have to ask) and says the one thing that matters most."""
    from silva.knowledge import review

    data = store.load(slug)
    if not data or not data.get("parts"):
        return
    found = review.review(data)["findings"]
    bad = [f for f in found if f["level"] == "fix"]
    warn = [f for f in found if f["level"] == "warn"]
    if not bad and not warn:
        _say(assistant, "I looked it over: it stands, it's strong enough, and the parts fit. Nice.")
        return
    top = (bad or warn)[0]
    _say(assistant, f"I looked it over. {len(bad)} thing{'s' if len(bad) != 1 else ''} to fix and {len(warn)} to watch. "
                    f"Biggest one: {top['title'].lower()}. Ask me what's wrong with it, or how to improve it, for the rest.")


def _review(assistant, data: dict, *, speak: bool = True) -> dict:
    from silva.knowledge import review
    from silva.memory import engineering

    result = review.review(data)
    findings = result["findings"]
    seen = engineering.remember_review(data["name"], findings)
    bad = [f for f in findings if f["level"] == "fix"]
    warn = [f for f in findings if f["level"] == "warn"]
    store.change(data["slug"], lambda d: store.note(d, f"Engineering check: {len(bad)} to fix, {len(warn)} to watch"))
    screen_link.show_project(data["slug"], "review")
    if speak:
        if not findings:
            _say(assistant, "There's nothing to check yet. Say \"design it\" first.")
        elif not bad and not warn:
            _say(assistant, "I checked the structure, mechanics and wiring. It all holds up.")
        else:
            order = {"structure": 0, "electrical": 1, "mechanics": 2, "printing": 3}
            top = sorted(bad or warn, key=lambda f: order.get(f["area"], 9))[0]
            again = f" That came up before in {', '.join(seen[top['title']][:2])}." if top["title"] in seen else ""
            fixable = sum(1 for f in bad + warn if f.get("fix"))
            _say(assistant, f"{len(bad)} thing{'s' if len(bad) != 1 else ''} to fix and {len(warn)} to watch. "
                            f"Biggest one: {top['title']}.{again}" + (" Say \"fix the problems\" and I'll change the design." if fixable else ""))
    return result


def _apply_fixes(assistant, data: dict) -> bool:
    from silva.knowledge import review
    from silva.memory import engineering

    result = review.review(data)
    fixes = [f["fix"] for f in result["findings"] if f.get("fix") and f["level"] in ("fix", "warn")]
    if not fixes:
        _say(assistant, "There's nothing I can change automatically. The Review page explains what to do by hand.")
        return True
    parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
    done = [what for what in (review.apply_fix(parts, fix) for fix in fixes) if what]

    def apply(d):
        store.keep_version(d)
        d["parts"] = parts
        d["version"] = int(d.get("version", 0)) + 1
        for what in done:
            store.note(d, f"Version {d['version']}: {what}")

    fresh = store.change(data["slug"], apply)
    for what in done:
        engineering.log_fix(data["name"], what)
    after = review.review(fresh)
    left = [f for f in after["findings"] if f["level"] == "fix"]
    screen_link.show_project(data["slug"], "review")
    _say(assistant, ("Done: " + "; ".join(done[:3]) + "." if done else "Nothing changed.") +
         (" Everything checks out now." if not left else f" {len(left)} still need a look on the Review page.") +
         " Say \"undo the design change\" if you don't like it.")
    return True


_COUNT = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6}


def _add_part(assistant, data: dict, wish: str) -> bool:
    parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
    many = re.match(r"(?:\w+ )?(?:me )?(two|three|four|five|six|[2-6]) ", wish.split(" ", 1)[1] if " " in wish else wish)
    count = _COUNT.get(many.group(1), 1) if many else 1
    made = [cad.add_part_from_words(parts, wish) for _ in range(count)]
    part = made[-1]
    if count in (2, 4) and re.search(r"\bwheels?\b", wish) and not cad._relation(parts[: len(parts) - count], wish)[0]:
        where = cad.mount_wheels(parts, made)
        if where:
            for wheel in made:
                wheel["desc"] = f"Wheel {cad.size_text(wheel)}, {where}."

    def apply(d):
        store.keep_version(d)
        d["parts"] = parts
        d["version"] = int(d.get("version", 0)) + 1
        store.note(d, f"Version {d['version']}: added {', '.join(p['name'] for p in made)} ({cad.size_text(part)})")

    store.change(data["slug"], apply)
    screen_link.show_project(data["slug"], "design")
    log_info(f"Project part added: {part['name']}")
    where = part.get("desc", "").split(", ", 1)[1].rstrip(".") if ", " in part.get("desc", "") else ""
    _say(assistant, (f"Added {count} x {made[0]['name']}" if count > 1 else f"Added {part['name']}") +
         f", {cad.size_text(part)}" + (f", {where}" if where else "") + ".")
    return True
