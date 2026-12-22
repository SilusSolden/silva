"""The program guide: for every program Silva has built (and every one she builds later, since it reads
my_programs each time), all the ways to bring it up, how to start it, its own controls, and every phrase that
controls it, in categories, in a window like the command list.

Ask: "list all the ways I can bring my programs up", "how do I control my programs", "show the program guide",
"list all the ways to open the rep counter", "what are the commands for my rep counter program".
"""

from __future__ import annotations

import ast
import re
import time

_ALL = re.compile(
    r"^(?:(?:ok|okay|so|hey|silva|now|can you|could you|please)[, ]+)*(?:(?:list|show|tell|give|read)(?: me)?(?: out)?|what are) "
    r"(?:all )?(?:of )?(?:the |my )?(?:ways|commands|phrases|prompts|controls|options)(?: (?:that )?i can (?:say|use))?"
    r"(?: (?:to|i can|for|that))? ?(?:(?:bring|pull|open|start|run|launch|control|use) )?(?:up )?(?:and (?:start|control|use|run) )?"
    r"(?:all )?(?:of )?(?:the |my |your )?(?P<name>.*?)(?: programs?| apps?| tools?)(?: up)?(?: (?:and|with) (?:how|what).*)?$|"
    r"^(?:(?:ok|okay|so|silva|please)[, ]+)*(?:show|open|bring up|pull up)(?: me)? (?:the |my |your )?program (?:guide|list|commands|controls)$|"
    r"^(?:(?:ok|okay|so|silva)[, ]+)*how (?:do|can) i (?:open|start|bring up|control|use|run) (?:all )?(?:my|the|your) programs$|"
    r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:list|show me|what are) (?:all )?(?:my|the|your) programs(?: (?:and|with) .+)?$")
_ONE = re.compile(
    r"^(?:(?:ok|okay|so|hey|silva|now|can you|could you|please)[, ]+)*(?:(?:list|show|tell|give)(?: me)? |what are )"
    r"(?:all )?(?:the )?(?:ways|commands|phrases|prompts|controls)(?: (?:to|for|i can use (?:for|with)|of))? (?:bring up |open |start |control |use |run )?"
    r"(?:the |my )?(?P<name>.+?)(?: program| app| tool)?(?: up)?$|"
    r"^(?:(?:ok|okay|so|silva|please)[, ]+)*(?:show|open|give)(?: me)? (?:the )?guide (?:for|to|on) (?:the |my )?(?P<name2>.+?)(?: program| app| tool)?$")


def _sample_opens(name: str) -> list[str]:
    return [f"open {name}", f"run {name}", f"start the {name} program", f"launch my {name}", f"bring up {name}",
            f"show me {name}", f"pull up {name} on the mirror", f"can you fire up {name} for me", f"let me use {name}",
            f"open {name} again", "open the program you just made (if it's the newest)", f"try out {name}"]


def _how_to_use(slug: str) -> list[str]:
    """The program's own instructions (the description at the top of its main.py), one line each."""
    from silva.memory import tasks

    main = tasks.KEEP_DIR / slug / "main.py"
    try:
        doc = ast.get_docstring(ast.parse(main.read_text(encoding="utf-8", errors="ignore"))) or ""
    except Exception:
        doc = ""
    lines = [re.sub(r"^\s*[-*•]\s*", "", ln).strip() for ln in doc.splitlines()]
    lines = [ln for ln in lines if ln and not re.fullmatch(r"how to use(?: it)?:?", ln, re.I)]
    return lines[:30]


def guide(slug: str) -> dict:
    """{"title", "slug", "categories": [(heading, [lines])]} for one program."""
    from silva.memory import tasks

    meta = tasks._program_meta(slug)
    title = tasks._title(slug)
    name = slug.replace("_", " ")
    folder = tasks.KEEP_DIR / slug
    main = folder / "main.py"
    try:
        uses_eyes = bool(meta.get("vision")) or "silva_view" in main.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        uses_eyes = False
    made = time.strftime("%B %d, %Y", time.localtime(float(meta.get("t") or (main.stat().st_mtime if main.exists() else time.time()))))
    cats: list[tuple[str, list[str]]] = []
    cats.append(("What it is", [f"{title}, version {meta.get('version', 1)}, made {made}.",
                                f"What it does: {meta.get('goal') or 'see How to use it below'}.",
                                "It uses my eyes: when it opens, my eyes and the mirror (glass window) open too." if uses_eyes else
                                "It runs on its own window (no camera)."]))
    cats.append(("Bring it up by voice", [f'"{p}"' for p in _sample_opens(name)] +
                 [f"Any mix works: a start (can you, please, hey Silva, let me...) + a word like open, run, start, launch, "
                  f"play, bring up, pull up, show me, fire up, load + {name} + an end (please, now, for me, again, on the mirror). "
                  f"That's {tasks.open_ways():,} ways."]))
    cats.append(("Start it without talking", [f'Double-click "Open {title}.bat" in the my_programs folder, inside {slug}.',
                                             "The README.txt in that folder says the same, for anyone you share it with."]))
    how = _how_to_use(slug)
    cats.append(("How to use it (its own controls)", how or ["Its main.py doesn't describe its controls. Say "
                                                             f'"expand {name} so it explains its controls" and I\'ll add them.']))
    cats.append(("Control it by voice while it runs", [
        '"stop the program" or "close the program": closes it',
        f'"how do I use {name}": I read its instructions out loud',
        f'"list all the ways to open {name}": this guide, for just this program',
        "If it uses my eyes: \"close the mirror\" hides the window, \"turn your eyes off\" frees the camera."]))
    cats.append(("Change or grow it", [
        f'"expand {name} so it ..." / "improve {name} so it ...": I build the next version from your main.py (your own edits stay)',
        '"add more to it" / "give me ideas for it": I suggest add-ons, then "add number 2", "no to number 3", "change number 1 so ..."',
        '"let me watch" (while I\'m building it): the workshop window shows me writing and testing it',
        '"how long will it take" / "how far along is it": progress while I build',
        "Every new version goes to test mode first: try it from the workshop window's Try button, then say \"keep it\" "
        "(or \"yes\"), \"drop it\" (or \"no\"), or tell me what to change, like \"make it bigger\". Nothing replaces it without your yes."]))
    cats.append(("How much of the PC it uses", [
        f'"how much power does {name} use": the share it gets (programs stay small so games stay smooth)',
        f'"give {name} 20%": I note it as a suggestion; power limits only change when you say "turn on program power limits"',
        "My processor guard ends it if the PC goes over 60% for a few seconds."]))
    cats.append(("Its files", [f"Folder: my_programs\\{slug}", "main.py: the code (yours to edit)",
                               "older versions are kept in the same folder, so nothing is lost"]))
    return {"title": title, "slug": slug, "categories": cats}


def all_guides() -> list[dict]:
    from silva.memory import tasks

    guides = [guide(row["slug"]) for row in sorted(tasks.programs(), key=lambda r: -float(r["t"]))]
    for path in tasks.kept_programs():  # older single-file programs
        name = path.stem.replace("_", " ")
        guides.append({"title": name.title(), "slug": path.stem, "categories": [
            ("Bring it up by voice", [f'"run my {name} program"', f'"start the {name} program on the mirror"']),
            ("Control it by voice", ['"stop the program"']),
            ("Its file", [f"my_programs\\{path.name}"])]})
    return guides


def as_text(guides: list[dict]) -> str:
    """The same guide as plain text (for the window when it can't draw headings, and for tests)."""
    out = []
    for g in guides:
        out.append(g["title"].upper())
        for heading, lines in g["categories"]:
            out.append(f"  {heading}")
            out += [f"    - {ln}" for ln in lines]
        out.append("")
    return "\n".join(out)


def _find(name: str) -> str:
    from silva.memory import tasks

    return tasks._find_program(name, strict=False) if name.strip() else ""


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower().replace("’", "'")).strip(" .!?")
    if not t or not re.search(r"\b(?:programs?|apps?|tools?|guide|ways|commands|phrases|prompts|controls)\b", t):
        return False
    m_one = _ONE.match(t)
    m_all = _ALL.match(t)
    slug = ""
    if m_one:
        name = (m_one.group("name") or m_one.group("name2") or "").strip()
        if not re.fullmatch(r"(?:all |my |the |your )*(?:programs?|apps?)?", name):
            slug = _find(name)
            if not slug and not m_all:
                return False  # "list the ways to bring up the weather": not one of her programs
    if not slug and not m_all:
        return False
    guides = [guide(slug)] if slug else all_guides()
    if not guides:
        assistant.say("I haven't built any programs yet. Say make me a program that, and what it should do. "
                      "Once it's kept, ask me this again and you'll get its full guide.")
        return True
    show(guides)
    if slug:
        g = guides[0]
        how = next((lines for h, lines in g["categories"] if h.startswith("How to use")), [])
        control = next((ln for ln in how if re.search(r"\b(?:press|click|say|key|button|hold|drag|type)\b", ln, re.I)), "")
        assistant.say(f"Here's everything for {g['title']}: say open {slug.replace('_', ' ')} to bring it up, stop the program to close it"
                      + (f". One of its controls: {control.rstrip('.')}" if control else "") + ". The full list, by category, is on your screen.")
    else:
        names = ", ".join(g["title"] for g in guides[:5]) + (f", and {len(guides) - 5} more" if len(guides) > 5 else "")
        assistant.say(f"You have {len(guides)} program{'s' if len(guides) != 1 else ''}: {names}. For each one, every way to bring it up, "
                      "how to start it, its controls and the phrases that control it are on your screen, by category. "
                      "The quick version: say open and its name, and stop the program to close it.")
    return True


def show(guides: list[dict]) -> bool:
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        popup = load_gui_module_from_disk("silva.gui.program_guide_popup")
        if popup is not None:
            return bool(popup.show_program_guide(guides))
    except Exception:
        pass
    try:
        from silva.gui.program_guide_popup import show_program_guide

        return bool(show_program_guide(guides))
    except Exception:
        return False
