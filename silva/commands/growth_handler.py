"""Voice and typed commands for Silva growing: self-healing, skills, and her way of speaking.

Self-healing   "check yourself" / "run a self check" / "debug yourself"   look for errors and fix what she can
               "what went wrong?" / "any fixes?"                          what she found
               yes / no (when she asks about a fix), "apply the fix", "undo the last fix"
Skills         "make a skill for guitar chords" / "learn about solar panels" / "I want you to learn welding"
               "add to my guitar chords skill: a G chord uses three fingers"
               "how are your skills?" / "how good are you at math?"
               "practice now" / "stop practising" / "start practising" / "what did you get wrong in practice?"
Speaking       "don't say 'certainly'" / "say 'yep' instead of 'yes'" / "keep your answers short" / "talk normally"
Nothing she learns or changes goes in without your yes.
"""

from __future__ import annotations

import re
import threading
import time

from silva.logger import log_error

_SKIP_WORDS = {"that", "it", "this", "anything", "so much", "stuff", "things", "that again"}


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=False)
    except TypeError:
        assistant.say(line)


def _later(assistant, work) -> None:
    def run() -> None:
        try:
            line = work()
            if line:
                _say(assistant, line)
        except Exception as exc:
            log_error("Growth command failed", exc=exc)

    threading.Thread(target=run, name="silva-growth", daemon=True).start()


def _show_learning(assistant) -> None:
    try:
        from silva import screen_link

        screen_link.start(assistant)
        screen_link.send("learning")
    except Exception:
        pass


_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|please do|yes please|put it in|apply it|sounds good)(?: silva)?")
_NO = re.compile(r"(?:no|nope|nah|don'?t|no thanks|leave it|not now|skip it)(?: silva)?")


_ABOUT_MY_SKILLS = re.compile(r"\bskills?\b.{0,80}\b(?:of your own|on your own|your own (?:self|skill)|yourself|your self|"
                              r"apply (?:them|it|those)|i approve|your skill list|by yourself)\b|"
                              r"\b(?:put|add|apply|make) (?:new )?skills (?:on|to|for) (?:your|you)")


def handle(assistant, text: str, raw: str = "") -> bool:
    from silva.memory import learning, self_heal, skill_forge

    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not t:
        return False
    try:
        self_heal.attach(assistant)
        skill_forge.start(assistant)
    except Exception:
        pass

    # ---------------------------------------------------------- self-healing
    fix = self_heal.asking()
    if fix and _YES.fullmatch(t):
        _say(assistant, "Putting the fix in, with a backup first.")
        _later(assistant, lambda: self_heal.apply(fix["id"])[1])
        return True
    if fix and _NO.fullmatch(t):
        self_heal.reject(fix["id"])
        _say(assistant, "Okay, I'll leave my code as it is.")
        return True
    if re.fullmatch(r"(?:run a |do a |start a )?(?:self[- ]?check|self[- ]?heal(?:ing)?(?: check)?|self[- ]?debug(?:ging)?)|"
                    r"(?:check|heal|debug|fix|diagnose|scan|test) yourself(?: for (?:errors|problems|bugs|crashes))?|"
                    r"(?:check|look) (?:for|at) (?:your )?(?:errors|crashes|bugs)|are you (?:healthy|broken|working right)", t):
        _say(assistant, "Checking myself. I'll look at my recent errors and crash reports.")

        def check() -> str:
            self_heal.scan_crash_reports(days=7, limit=10)
            waiting = self_heal.ready()
            line = self_heal.summary()
            if waiting:
                self_heal.ask(waiting[-1]["id"])
                _show_learning(assistant)
                return line + " " + self_heal.say_fix(waiting[-1])
            return line

        _later(assistant, check)
        return True
    if re.fullmatch(r"(?:any|what) (?:errors|fixes|problems|bugs)(?: (?:waiting|today|lately|have you had|did you find))?|"
                    r"what went wrong|what(?:'s| is) wrong with you|show (?:me )?(?:your )?(?:fixes|errors|self[- ]?healing)", t):
        _show_learning(assistant)
        waiting = self_heal.ready()
        line = self_heal.summary()
        if waiting:
            self_heal.ask(waiting[-1]["id"])
            line += " " + self_heal.say_fix(waiting[-1])
        _say(assistant, line)
        return True
    m = re.fullmatch(r"(?:apply|put in|install|use) (?:the |that |your )?(?:last |tested )?fix(?: (f\d+))?", t)
    if m:
        fix_id = (m.group(1) or "").upper()
        _later(assistant, lambda: self_heal.apply(fix_id)[1])
        return True
    if re.fullmatch(r"(?:undo|take back|revert|remove) (?:the |that |your )?(?:last )?fix", t):
        _later(assistant, lambda: self_heal.undo()[1])
        return True
    m = re.fullmatch(r"turn (on|off) (?:your )?self[- ]?healing|(enable|disable) self[- ]?healing", t)
    if m:
        from silva.config import load_config, save_config

        on = (m.group(1) or m.group(2)) in ("on", "enable")
        cfg = load_config()
        cfg["self_heal"] = on
        save_config(cfg)
        _say(assistant, "Self-healing is on. I'll still ask before changing anything." if on else "Self-healing is off.")
        return True

    # ---------------------------------------------------------- skills
    # ---------------------------------------------------------- the approval line on the Learning page
    m = re.fullmatch(r"(approve|accept|add|reject|skip|decline) (?:all|everything)(?: (?:the )?(?:skills|waiting|in line))?|"
                     r"(approve|accept|add|reject|skip|decline) (?:the )?(?:next|first)(?: one| skill)?|what(?:'s| is) (?:waiting|in line)(?: for me)?", t)
    if m:
        verb = m.group(1) or m.group(2)
        waiting = [p for p in learning.pending()]
        _show_learning(assistant)
        if not waiting:
            _say(assistant, "Nothing is waiting for your OK.")
            return True
        if verb is None:
            _say(assistant, f"{len(waiting)} waiting. First: {waiting[0]['title']}. {waiting[0]['improves'][:160]}")
            return True
        yes = verb in ("approve", "accept", "add")
        picked = waiting if m.group(1) else waiting[:1]
        for item in picked:
            (learning.approve if yes else learning.reject)(item["id"])
        rest = len(waiting) - len(picked)
        _say(assistant, f"{'Added' if yes else 'Skipped'} {len(picked) if len(picked) > 1 else picked[0]['title']}."
             + (f" {rest} still waiting. Next: {waiting[len(picked)]['title']}." if rest else ""))
        return True

    # ---------------------------------------------------------- tasks ("make me a program that ...")
    from silva.memory import tasks

    if tasks.handle_run(assistant, t):  # "run my rep counter program", "stop the program"
        return True
    if tasks.answer(assistant, t):
        return True
    goal = tasks.match(t)
    try:  # "make a program where I can draw / play strings / outline": those are built in (eyes), not a new program
        from silva.vision import eyes

        if goal and any(p.match(t) for p in (eyes._DRAW_ON, eyes._STRINGS_ON, eyes._OUTLINE_ON)):
            goal = ""
    except Exception:
        pass
    if goal:
        if tasks._STATE["busy"]:
            _say(assistant, "I'm still working on the last one. I'll show you when it works.")
            return True
        _say(assistant, "On it. I'll keep trying until it works, then show you a test.")
        tasks.start(assistant, goal)
        return True

    from silva.memory import skill_phrases

    if _ABOUT_MY_SKILLS.search(t) and re.match(r"(?:\w+\s+){0,4}(?:learn|make|create|build|add|get|figure out)\b", t):
        # about her own skill system, not a subject to look up online (that found a TV show last time)
        waiting = len(learning.pending())
        _say(assistant, ("For now I only learn when you ask, so I stay idle and light. Tell me what to learn, like learn welding, "
                         "and each skill waits on my Learning page until you say yes. Then I use it right away."
                         if skill_forge.only_when_asked() else
                         "I already do that: I make skills on my own while you're busy, from what you ask and my study list, "
                         "and each one waits on my Learning page until you say yes. Then I use it right away.")
             + (f" {waiting} {'are' if waiting != 1 else 'is'} waiting now. Say approve all, or approve the next one." if waiting else ""))
        return True
    topic = skill_phrases.match(t)  # over a million ways to ask ("hey silva, could you get good at welding tonight")
    if topic:
        _say(assistant, f"On it: learning {topic}. I'll write down every step, and put the skill in line for your OK.")

        from silva.memory import task_journal

        jid = task_journal.begin("skill", f"learning {topic}", asked=text, resume={"kind": "skill", "topic": topic}, say=False)

        def make() -> str:
            from silva.memory import work_gate

            work_gate.wait_turn(jid)  # waits while she builds a program, learns something else, or you're talking
            try:
                got = skill_forge.figure_out(topic, by="you", why="you asked", journal=jid)
            finally:
                work_gate.done(jid)
            _show_learning(assistant)
            if not got:
                try:  # a task error: the red ERROR banner flashes before she says it
                    from silva.gui import error_banner

                    if error_banner.show("Task stopped: learning " + topic[:30]):
                        time.sleep(2.2)
                except Exception:
                    pass
                if not skill_forge._online():
                    task_journal.stuck(jid, "the internet was down", why="internet")
                    return (f"I couldn't look up {topic}: the internet's down. When it's back I'll ask you whether to continue "
                            "where I left off.")
                task_journal.stuck(jid, f"I couldn't find anything about {topic}")
                return f"I couldn't find anything about {topic}. Tell me more about it, or say continue to try again."
            task_journal.finish(jid, f"The {got['data']['name']} skill has {len(got['data']['facts'])} facts and waits on my Learning page for your OK.",
                                say=False, show=True)
            learning._ask(got)
            return (f"My {got['data']['name']} skill is ready with {len(got['data']['facts'])} facts. {got['improves']} "
                    f"{got['how'].split('Makes me better? ')[-1]} It's on my Learning page. Should I add it? Yes or no. "
                    "Every step I took is on your screen; say walk me through it any time.")

        _later(assistant, make)
        return True
    m = re.fullmatch(r"add (?:this )?to (?:my |your |the )?(.+?) skill[:,]? (.+)|(?:for|in) (?:my |your |the )?(.+?) skill,? (?:remember|learn|add) (?:that )?(.+)", t)
    if m:
        name, fact = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        if raw:  # keep your capitals ("TIG", "G major") in the fact itself
            cut = re.search(re.escape(fact[:12]), raw, re.I)
            if cut:
                fact = raw[cut.start():].strip(" .")
        added = skill_forge.add_fact_now(name, fact)
        _say(assistant, f"Added to my {added} skill." if added else f"I don't have a skill called {name} yet. "
             f"Say figure out {name}, and I'll make one.")
        return True
    m = re.fullmatch(r"(?:forget|remove|delete|drop) (?:the |your |my )?(.+?) skill", t)
    if m:
        gone = skill_forge.forget_skill(m.group(1))
        _say(assistant, f"Forgot my {gone} skill." if gone else f"I don't have a {m.group(1)} skill.")
        return True
    if re.fullmatch(r"(?:no,? )?(?:that'?s|that is|thats) (?:wrong|not right|not true|incorrect)|(?:no,? )?you'?re wrong(?: about that)?", t):
        dropped = skill_forge.drop_last_answer()
        if dropped:
            _say(assistant, f"Thanks. I took that out of my {dropped} skill.")
            return True
    m = re.fullmatch(r"(stop|start|turn off|turn on) (?:learning|studying) (?:on your own|by yourself|yourself|things yourself)", t)
    if m:
        from silva.config import load_config, save_config

        cfg = load_config()
        cfg["skill_auto"] = m.group(1) in ("start", "turn on")
        save_config(cfg)
        _say(assistant, "I'll study a little on my own when you're not using me, and tell you what I learned."
             if cfg["skill_auto"] else "Okay, I'll only learn new skills when you ask.")
        return True
    if re.fullmatch(r"what (?:have|did) you (?:learn(?:ed)?|learnt|teach yourself|study|studied) (?:on your own|by yourself|yourself)(?: lately| today)?", t):
        _say(assistant, skill_forge.what_i_taught_myself())
        return True
    m = re.fullmatch(r"(?:how are|show me|what are|show) (?:your|my) skills(?: doing| going)?|(?:your )?skill (?:progress|levels)|"
                     r"how (?:good|far along) are you (?:at|with) (.+)", t)
    if m:
        rows = {r["key"]: r for r in learning.skills()}
        _show_learning(assistant)
        if m.group(1):
            want = m.group(1).strip()
            row = rows.get(want) or rows.get(want.rstrip("s")) or next((r for k, r in rows.items() if want in k or k in want), None)
            if row is None:
                found = skill_forge.find_skill(want)
                row = rows.get(found[0]) if found else None
            if row is None:
                _say(assistant, f"I don't have a {want} skill yet.")
                return True
            _say(assistant, f"{row['key'].replace('-', ' ').title()}: {row['solves']:,} solved, working toward {row['goal']:,}. "
                            f"{row['with_you']:,} with you and {row['alone']:,} practising on my own."
                            + (f" That's {row['tier']} goal{'s' if row['tier'] != 1 else ''} reached." if row.get("tier") else ""))
            return True
        top = sorted(rows.values(), key=lambda r: -r["solves"])[:4]
        _say(assistant, "Here are my skills. Furthest along: " + ", ".join(f"{r['key'].replace('-', ' ')} at {r['solves']:,} of {r['goal']:,}" for r in top) + ".")
        return True
    if re.fullmatch(r"(?:go |start )?practi[cs]e(?: now| a bit| your skills)?|practi[cs]e (?:your )?(?:math|skills)", t):
        def practise() -> str:
            done = [skill_forge.practice_once() for _ in range(5)]
            done = [d for d in done if d]
            right = sum(1 for d in done if d["ok"])
            return f"I practised {len(done)} questions and got {right} right." + ("" if right == len(done) else
                   " I've written down what I missed on my Learning page.")

        _later(assistant, practise)
        return True
    m = re.fullmatch(r"(stop|start|turn off|turn on) practi[cs]ing(?: on your own| by yourself)?", t)
    if m:
        from silva.config import load_config, save_config

        cfg = load_config()
        cfg["skill_practice"] = m.group(1) in ("start", "turn on")
        save_config(cfg)
        _say(assistant, "I'll practise a little on my own when the PC isn't busy." if cfg["skill_practice"] else
             "Okay, no practising on my own. I'll only learn while working with you.")
        return True
    if re.fullmatch(r"what did you (?:get wrong|miss)(?: in practice| practising)?", t):
        misses = skill_forge.practice_log(only_misses=True)[-3:]
        if not misses:
            _say(assistant, "Nothing. Everything I practised came out right.")
        else:
            _say(assistant, "I missed: " + "; ".join(f"{m['q']}, I said {m['got'][:60]} but it's {m['expected']}" for m in misses))
        return True

    # ---------------------------------------------------------- her way of speaking
    m = re.fullmatch(r"(?:please )?(?:don'?t|do not|stop|never|quit) (?:say|saying) (.+?)(?: anymore| any more| again| so much| all the time)?", t)
    if m:
        said = m.group(1).strip(" \"'")
        if said in _SKIP_WORDS or len(said) < 2:
            _say(assistant, "Which words should I stop saying?")
            return True
        item = learning._ask(learning.propose_speech_swap(said, ""))
        _say(assistant, learning.say_proposal(item) if item else "I already have that one.")
        return True
    m = re.fullmatch(r"(?:say|use) (.+?) instead of (?:saying )?(.+)|instead of (?:saying )?(.+?),? (?:say|use) (.+)", t)
    if m:
        new, old = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        item = learning._ask(learning.propose_speech_swap(old.strip(" \"'"), new.strip(" \"'")))
        _say(assistant, learning.say_proposal(item) if item else "I already have that one.")
        return True
    if re.fullmatch(r"(?:talk|speak|answer|reply)(?: a (?:bit|little))? (?:shorter|less)|keep (?:it|your answers|answers|things) short(?:er)?|"
                    r"you talk too much|shorter answers(?: please)?", t):
        item = learning._ask(learning.propose_speech_setting("max_sentences", 2, "You'd like shorter answers."))
        _say(assistant, learning.say_proposal(item) if item else "I'm already keeping them short.")
        return True
    if re.fullmatch(r"(?:talk|speak|answer) (?:normally|like normal|longer)|normal(?:-| )length answers|you can talk more", t):
        gone = [p for p in learning.proposals() if p["status"] == "approved" and p["kind"] == "speech_setting"]
        for p in gone:
            learning.forget(p["id"])
        _say(assistant, "Okay, back to my normal length." if gone else "I'm already talking normally.")
        return True

    # ---------------------------------------------------------- a question one of your skills knows
    if re.match(r"(?:what|how|why|who|when|where|which|tell me|do you know|explain)\b", t):
        found = skill_forge.answer(t)
        if found:
            _say(assistant, found)
            return True
    return False
