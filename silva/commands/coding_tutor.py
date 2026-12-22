"""Coding tutor: ask Silva coding questions out loud, answered by a local model.

Everything runs on your PC through Ollama (https://ollama.com), so it works
without internet once the model is downloaded. Silva reads your project
folders (read-only) so answers point at your real files, and it teaches
instead of just writing everything for you.

Say things like:
  "coding question, how do I add a new voice command?"
  "teach me how loops work in python"
  "explain this code in stt.py"
  "start coding mode"   -> everything you say goes to the tutor
  "stop coding mode"    -> back to normal Silva

When an answer changes code, Silva walks you through it step by step
(see code_steps.py): which file, which line to find, paste above/below/over it.
Each step's code is copied for you; say "next", "repeat" or "go back".

Settings in ~/.silva/config.json (all optional):
  The code helper is LOCKED to the small qwen2.5-coder:3b model at the lowest
  setting (see ollama_limits.py). It never switches to the 7b model.
  "ollama_url": "http://localhost:11434"
  "coding_project_folders": ["C:\\\\Users\\\\you\\\\Projects\\\\my-game"]
  "coding_teach_mode": true              false = give full solutions
  "coding_open_answers": true            open the full answer in Notepad
  "coding_spoken_sentences": 4           how much Silva says out loud
"""

from __future__ import annotations

import os
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_error, log_info

SILVA_ROOT = Path(__file__).resolve().parents[2]
ANSWER_DIR = CONFIG_DIR / "code_tutor"

CODE_SUFFIXES = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".md", ".txt",
    ".lua", ".cs", ".cpp", ".c", ".h", ".java", ".go", ".rs", ".bat", ".ps1", ".toml", ".yaml", ".yml",
}
SKIP_DIRS = {
    ".git", ".git-backup", ".kilo", ".cursor", ".cptr", ".vscode", ".idea", "__pycache__",
    "node_modules", "venv", ".venv", "env", "dist", "build", "fix_backups", ".pytest_cache",
}
MAX_FILE_BYTES = 400_000
CONTEXT_CHARS_PER_FILE = 6000

# ---- Ways to turn coding mode on and off -------------------------------------
START_MODE = (
    "start coding mode", "coding mode on", "turn on coding mode", "enter coding mode",
    "go into coding mode", "switch to coding mode", "code mode", "coding mode",
    "programming mode", "start programming mode", "let's code", "lets code", "let's do some coding",
    "lets do some coding", "let's program", "lets program", "time to code", "coding time",
    "i want to code", "i wanna code", "i want to learn to code", "i want to learn coding",
    "i want to learn how to code", "let's work on code", "lets work on code", "let's work on my code",
    "lets work on my code", "let's work on my project", "lets work on my project", "start coding",
    "teach me to code", "teach me how to code", "teach me coding", "teach me programming",
)
STOP_MODE = (
    "stop coding mode", "coding mode off", "turn off coding mode", "exit coding mode",
    "leave coding mode", "end coding mode", "quit coding mode", "stop programming mode",
    "exit code mode", "stop code mode", "i'm done coding", "im done coding", "done coding",
    "stop coding", "that's enough coding", "thats enough coding", "no more coding",
    "back to normal", "normal mode", "let's stop coding", "lets stop coding",
)

# ---- Saying it outright: "coding question, ..." --------------------------------
QUESTION_PREFIXES = (
    "coding question", "code question", "programming question", "python question",
    "javascript question", "quick coding question", "quick code question", "i have a coding question",
    "i got a coding question", "i've got a coding question", "question about code",
    "question about my code", "question about coding", "teach me", "explain this code",
    "explain the code", "explain my code", "ask the coder", "ask the tutor", "coding help",
    "code help", "programming help", "help me learn to code", "help me learn coding", "tutor",
)

# ---- Words that mean the topic is programming ----------------------------------
# Strong: these almost always mean code.
STRONG_TERMS = (
    "python", "javascript", "typescript", "java", "html", "css", "json", "sql", "lua", "c++",
    "c#", "rust", "golang", "kotlin", "swift", "bash", "powershell", "code", "coding", "coder",
    "program", "programming", "programmer", "script", "scripts", "scripting", "function",
    "functions", "variable", "variables", "loop", "loops", "for loop", "while loop", "syntax",
    "traceback", "exception", "compile", "compiler", "debug", "debugging", "debugger", "api",
    "regex", "boolean", "integer", "float", "array", "arrays", "dictionary", "dict", "tuple",
    "method", "methods", "module", "modules", "import", "library", "libraries", "pip",
    "npm", "git", "github", "repository", "repo", "commit", "command line",
    "vs code", "visual studio", "ide", "framework", "react", "flask", "django", "node",
    "pygame", "tkinter", "numpy", "algorithm", "recursion", "object oriented", "oop",
    "indentation", "parameter", "parameters", "argument", "arguments", "return value",
    "data type", "data types", "async", "await", "thread", "threads", "threading", "stack trace",
    "stack overflow", "unity", "godot", "unreal engine", "game engine", "class", "classes",
    "def", "lambda", "callback", "constructor", "inheritance", "if statement", "else statement",
    "elif", "boolean", "null", "none type", "nonetype", "attributeerror", "typeerror",
    "syntaxerror", "indentationerror", "keyerror", "valueerror", "importerror",
    "modulenotfounderror", "nameerror", "indexerror", ".py", "py file", "source code",
    "backend", "frontend", "front end", "back end", "database", "sqlite", "localhost",
    "endpoint", "http request", "web server", "cli", "pseudocode", "refactor", "unit test",
    "pytest", "virtual environment", "venv", "pip install", "ollama", "llm", "machine learning",
    "type error", "attribute error", "key error", "index error", "value error", "name error",
    "import error", "indentation error", "runtime error", "syntax error", "f string", "f-string",
    "discord bot", "chat bot", "chatbot", "make an app", "build an app", "an app that", "make a website",
    "build a website", "make a game", "build a game", "make a program", "write a program",
    "programming language", "coding language", "what language should", "which language should",
    "language should i learn", "return statement", "return", "learn to code", "learning to code", "self taught", "beginner project",
)
# Weak: these only count when there are two of them, or with a strong word.
WEAK_TERMS = (
    "error", "errors", "bug", "bugs", "list", "lists", "string", "strings", "app", "apps",
    "website", "web page", "webpage", "file", "files", "folder", "crash", "crashes", "crashing",
    "button", "window", "feature", "features", "game", "mod", "server", "data", "project",
    "build", "run", "running", "install", "output", "input", "value", "number", "text box",
    "menu", "click", "logic", "test", "tests", "object", "objects", "type", "print", "bot",
    "tracks", "tracker", "save", "load", "screen", "keyboard", "mouse", "loop through", "terminal",
)
# Question and request shapes, in many ways of saying them.
QUESTION_CUES = (
    "how do i", "how do you", "how do", "how are", "how can i", "how would i", "how should i", "how to", "how does",
    "how come", "what is", "what's", "whats", "what are", "what does", "what do", "why does",
    "why is", "why do", "why am i", "why won't", "why wont", "why doesn't", "why doesnt",
    "why can't", "why cant", "why isn't", "why isnt", "can you explain", "could you explain",
    "explain", "show me", "help me", "write", "make me", "create", "build", "fix", "debug",
    "i'm getting", "im getting", "i got", "i keep getting", "it says", "it keeps saying",
    "is there a way", "difference between", "what's the difference", "whats the difference",
    "when should i", "should i use", "which is better", "give me an example", "example of",
    "walk me through", "break down", "i want to learn", "i'm learning", "im learning",
    "learn", "practice", "quiz me", "test me", "where do i", "where should i", "is it possible",
    "can i", "can you", "could you", "would you", "do you know", "tell me about", "tell me how",
    "what happens if", "what would happen", "meaning of", "mean in", "stands for",
    "i need", "i'm trying to", "im trying to", "i am trying to", "trying to", "i want to make",
    "i want to build", "i want to add", "doesn't work", "doesnt work", "not working", "broken",
)
# After a tutor answer, these continue the same conversation (no keyword needed).
FOLLOW_UPS = (
    "explain more", "explain that", "explain it", "explain it again", "say that again",
    "repeat that", "i don't understand", "i dont understand", "i don't get it", "i dont get it",
    "what does that mean", "what do you mean", "can you simplify", "simpler", "make it simpler",
    "in simple words", "dumb it down", "give me an example", "another example", "show me an example",
    "show me", "what's next", "whats next", "next step", "what now", "then what", "and then",
    "why", "how come", "how so", "keep going", "go on", "continue", "tell me more", "more detail",
    "break that down", "break it down", "what about", "okay and", "ok and", "so what", "is that right",
    "did i do it right", "is this right", "quiz me", "test me", "give me a challenge",
    "give me homework", "what should i try", "what should i do next", "can you check",
    "can you check my code", "how do i run it", "where does that go", "where do i put that",
    "what file", "which file", "slower", "again", "one more time", "huh", "wait what",
)
FOLLOW_UP_SECONDS = 180  # how long after an answer a follow-up still goes to the tutor

# Common speech-to-text mishears of coding words.
SPOKEN_FIXES = (
    (r"\bpie? ?thon\b", "python"), (r"\bjava script\b", "javascript"),
    (r"\btype script\b", "typescript"), (r"\b(?:see|c) sharp\b", "c#"),
    (r"\b(?:see|c) plus plus\b", "c++"), (r"\bget ?hub\b", "github"),
    (r"\bpie? ?game\b", "pygame"), (r"\bj ?son\b", "json"), (r"\bh t m l\b", "html"),
    (r"\bc s s\b", "css"), (r"\bv s code\b", "vs code"), (r"\bvisual studio code\b", "vs code"),
    (r"\bt kinter\b|\bt k inter\b|\btea kinter\b", "tkinter"), (r"\bnum pie\b", "numpy"),
    (r"\bdef function\b", "def function"), (r"\bsequel light\b", "sqlite"),
    (r"\bo lama\b|\bo llama\b|\bollama's\b", "ollama"),
)

# In coding mode these still go to normal Silva instead of the tutor.
PASS_THROUGH = {"stop", "cancel", "never mind", "nevermind", "be quiet", "shut up", "quiet", "thanks", "thank you"}
PASS_THROUGH_STARTS = ("go to sleep", "goodbye", "good night", "stop talking", "close silva", "exit silva")
STOP_WORDS = {
    "how", "do", "i", "make", "add", "this", "the", "a", "an", "to", "my", "can", "you", "give",
    "me", "in", "of", "for", "and", "is", "it", "what", "does", "with", "on", "that", "be",
    "coding", "code", "question", "teach", "explain", "help", "please", "silva", "python",
}

_busy = threading.Lock()
_file_cache: dict[str, tuple[float, list[Path]]] = {}


# ---------------------------------------------------------------- settings

def _settings() -> dict:
    config = load_config()
    folders = config.get("coding_project_folders") or []
    if isinstance(folders, str):
        folders = [folders]
    roots = [Path(f) for f in folders if str(f).strip()] or [SILVA_ROOT]
    return {
        "model": str(config.get("coding_model") or "qwen2.5-coder:7b"),
        "url": str(config.get("ollama_url") or "http://localhost:11434").rstrip("/"),
        "roots": roots,
        "teach": bool(config.get("coding_teach_mode", True)),
        "open": bool(config.get("coding_open_answers", True)),
        "spoken": max(1, int(config.get("coding_spoken_sentences", 4) or 4)),
    }


# ---------------------------------------------------------------- phrases

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'.]", " ", str(text or "").lower())).strip()


def fix_spoken_code_words(text: str) -> str:
    """Repair common mishears like 'pie thon' -> 'python' before matching or asking."""
    fixed = str(text or "")
    for pattern, replacement in SPOKEN_FIXES:
        fixed = re.sub(pattern, replacement, fixed, flags=re.I)
    return fixed


def _has(said: str, phrase: str) -> bool:
    if not phrase[0].isalnum() or not phrase[-1].isalnum():
        return phrase in said
    return re.search(r"(?<![\w])" + re.escape(phrase) + r"(?![\w])", said) is not None


def coding_score(text: str) -> tuple[int, int, bool]:
    """(strong words, weak words, sounds like a question or request)."""
    said = _clean(fix_spoken_code_words(text))
    strong = sum(1 for term in STRONG_TERMS if _has(said, term))
    weak = sum(1 for term in WEAK_TERMS if _has(said, term))
    asks = any(said.startswith(cue) or _has(said, cue) for cue in QUESTION_CUES) or str(text).strip().endswith("?")
    return strong, weak, asks


def looks_like_coding_question(text: str) -> bool:
    """True for things like "why am I getting a TypeError" or "how do I make a list in python"."""
    said = _clean(fix_spoken_code_words(text))
    if len(said.split()) < 3:
        return False
    strong, weak, asks = coding_score(text)
    if asks and (strong >= 1 or weak >= 3):
        return True
    return strong >= 2


def _is_follow_up(said: str) -> bool:
    if said in FOLLOW_UPS:
        return True
    return any(said.startswith(phrase + " ") or said == phrase for phrase in FOLLOW_UPS if len(phrase) > 3)


GENERIC_TERMS = {
    "code", "coding", "coder", "program", "programming", "programmer", "script", "scripts",
    "scripting", "module", "modules", "function", "functions", "method", "methods", "import",
    "class", "classes", "api", "database", "backend", "frontend", "front end", "back end",
    "thread", "threads", "threading", "library", "libraries", "source code", "framework",
}


def _silva_feature_question(text: str) -> bool:
    """Leave questions about Silva's own features to Silva's help system.

    "what does the update script do" goes to Silva's help. But a question that
    names a real language, library or error ("make a game in pygame") stays here.
    """
    said = _clean(fix_spoken_code_words(text))
    if any(_has(said, term) for term in STRONG_TERMS if term not in GENERIC_TERMS):
        return False
    try:
        from silva.commands.help_phrases import is_command_list_ask, is_help_request, match_feature_id

        return bool(match_feature_id(text) or is_command_list_ask(text) or is_help_request(text))
    except Exception:
        return False


_SILVA_CONTROL_RE = re.compile(
    r"^(?:silva |hey silva |please |okay |ok )*(?:(?:do (?:an? |the )?)?(?:live |terminal |silent )?"
    r"(?:update|updates|upgrade)(?: silva| yourself| now| it| please)*|check for updates?|apply (?:the )?updates?|"
    r"scan(?: for updates?| for changes)?|revert(?: the update)?|undo the update|reload(?: silva| yourself)?|"
    r"restart(?: silva| yourself)?|what'?s new|open the dev panel|dev panel|system panel|"
    r"go to sleep|wake up|goodbye|good night|stop talking|be quiet|mute|unmute)$"
)
_BUILDING_RE = re.compile(
    r"\b(?:add|adding|make|making|change|changing|feature|features|ways?|how do i|how can i|how would i|"
    r"code|coding|program|phrase|phrases|build|create|edit|improve|more)\b"
)


_BUILD_RE = re.compile(
    r"\b(?:i want|i wanna|i'd like|i would like|i need|can you|could you|help me|how (?:do|can|would|should) i|"
    r"let's|lets|is there a way|is it possible)\b.{0,60}?\b(?:to be able to|you to be able to|her to be able to|"
    r"silva to be able to|you to|her to|add|make|build|create|implement|replicate|copy|have)\b",
    re.I,
)
_BUILD_TOPIC_RE = re.compile(
    r"\b(?:feature|features|codebase|code base|your code|my code|the code|in (?:the )?code|replicate|implement|"
    r"be able to|of my own|my own version|add (?:it|this|that) to (?:you|silva|her)|to (?:you|silva|her) so)\b",
    re.I,
)


def is_build_request(text: str) -> bool:
    """'I want to be able to paste a link ... so I can replicate it in your codebase' is a
    request to BUILD a feature: check the code, never run the feature it sounds like."""
    said = " ".join(str(text or "").split())
    if len(said.split()) < 6:
        return False
    return bool(_BUILD_RE.search(said) and _BUILD_TOPIC_RE.search(said))


def _named_files(question: str, roots) -> list:
    """Files the request names outright, like 'run.bat' or 'talking_head.py'."""
    from silva.commands.code_finder import Spot, _walk, fix_py_words

    names = {n.lower() for n in re.findall(r"\b[\w-]+\.(?:py|bat|json|txt|cmd|ps1)\b", fix_py_words(str(question or "")), re.I)}
    found = []
    for root in roots:
        files, _folders = _walk(root)
        for path in files:
            if path.name.lower() in names and all(f.path != path for f in found):
                found.append(Spot(path, root))
    return found[:3]


def _file_summary(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if path.suffix.lower() == ".py":
        import ast

        try:
            doc = ast.get_docstring(ast.parse(text)) or ""
        except (SyntaxError, ValueError):
            doc = ""
        return re.split(r"(?<=[.!?])\s", " ".join(doc.split()))[0][:160] if doc else ""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if path.suffix.lower() in {".bat", ".cmd"}:
        return "the file you double-click to start Silva in the command window"
    return " ".join(lines[:2])[:150]


def code_check_note(question: str) -> tuple[str, str, str]:
    """Look for the feature in the code first.

    Returns (what to say now, text for the note on screen, facts to give the AI)."""
    from silva.commands.code_finder import feature_exists_words, find_existing_feature, route_words, Spot

    roots = _settings()["roots"]
    matches = find_existing_feature(question, roots)
    verdict, missing = feature_exists_words(matches, question)
    named = _named_files(question, roots)
    if named:
        # They named a file (like run.bat): that's the place to start, whatever else matched.
        from silva.commands.code_finder import FeatureMatch

        extra = [
            FeatureMatch(spot.path, spot.root, 99.0, [spot.path.name], _file_summary(spot.path), [])
            for spot in named if all(m.path != spot.path for m in matches)
        ]
        matches = extra + matches
        if verdict == "no":
            verdict = "partly"
    if verdict == "no":
        say = "I checked your code, and that isn't in it yet, so I'll show you how to add it."
        facts = "CODE CHECK: Silva searched the whole project and found NOTHING that already does this. Explain how to add it as new code."
        note = "CODE CHECK\r\n==========\r\n\r\nI searched your whole project. Nothing does this yet, so the answer shows how to add it.\r\n"
        return say, note, facts
    lines = ["CODE CHECK: what's ALREADY in your code for this", "=" * 60, ""]
    facts_lines = ["CODE CHECK (Silva searched the real files): these files ALREADY do part or all of this:"]
    spoken_parts = []
    for match in matches:
        rel = match.path.relative_to(match.root).as_posix()
        route = route_words(Spot(match.path, match.root))
        lines += [f"* {rel}", f"    What it does: {match.summary or '(no description in the file)'}", f"    How to get there: {route}."]
        for name, line, doc in match.functions:
            lines.append(f"    - line {line}: {name}" + (f"  ({doc[:90]})" if doc else ""))
        lines.append("")
        facts_lines.append(f"- {rel}: {match.summary}" + (" Functions: " + ", ".join(f"{n} (line {l})" for n, l, _d in match.functions) if match.functions else ""))
        spoken_parts.append(f"{match.path.name}: {match.summary.rstrip('.') if match.summary else 'it handles part of it'}")
    if missing:
        lines += ["Not found in your code yet: " + ", ".join(missing), ""]
    lines.append("The answer explains how these parts work and only shows new code for what's missing.")
    facts_lines.append(
        "Tell the user WHERE these are and HOW they work in plain words first. Do not tell them to rebuild what already exists. "
        + ("Then give steps only for what's missing: " + ", ".join(missing) + "." if missing else "Then suggest small improvements if useful.")
    )
    lead = "Good news, you already have this in your code" if verdict == "yes" else "Part of this is already in your code"
    say = f"{lead}: " + "; and ".join(spoken_parts[:2]) + ". Now I'll explain how it works"
    say += " and what's missing." if missing or verdict == "partly" else "."
    return say, "\r\n".join(lines) + "\r\n", "\n".join(facts_lines)


# ---------------------------------------------------------------- "add this feature" ... then type the rest

DETAILS_WAIT_SECONDS = 10 * 60
_VIDEO_REF_RE = re.compile(
    r"\b(?:from|in|like (?:in|on)?|off|based on|out of|of|on)\s+(?:this|that|the|my)\s+(?:last |saved |pasted )?"
    r"(?:video|link|clip|youtube video|url)\b|\b(?:this|that|the) (?:video|link)(?:'s| i (?:pasted|saved|sent))\b",
    re.I,
)
_SHORT_ADD_RE = re.compile(
    r"^(?:(?:hey |okay |ok |so |um |uh )?(?:silva[, ]+)?)?(?:can you |could you |please |i want to |i wanna |i'd like to |"
    r"let's |lets |help me |i want you to |i want )?"
    r"(?:add|build|make|create|code|implement|copy|replicate|recreate|do)\s+"
    r"(?:this|that|a|the|my|something like this|something like that|one of these|this one|this idea|that idea|"
    r"a new|this cool|that cool)?\s*(?:cool |new |same |kind of |similar )?"
    r"(?:feature|features|idea|ideas|thing|one|function|tool|ability)?"
    r"(?:\s+(?:to|for|into|in)\s+(?:you|silva|her|the code|my code|the codebase|your code|your codebase))?"
    r"(?:\s+(?:from|in|like|based on|off|out of|on)\s+(?:this|that|the|my)\s+(?:last |saved |pasted )?(?:video|link|clip|url))?"
    r"(?:\s+(?:please|for me|too|as well))?[.!?]*$",
    re.I,
)
_IDEA_RE = re.compile(
    r"^(?:i have|i got|i've got|here's|heres) (?:a|an|another|one more) (?:feature |cool |new )*(?:idea|feature)"
    r"(?: for (?:you|silva|the code|my code))?[.!?]*$",
    re.I,
)


def wants_video_context(text: str) -> bool:
    return bool(_VIDEO_REF_RE.search(str(text or "")))


def is_short_feature_start(text: str) -> bool:
    """'add this feature', 'add this feature from this video', 'I have a feature idea'...
    Too short to answer, so Silva asks you to type the rest."""
    said = " ".join(str(text or "").strip().split())
    if not said or len(said.split()) > 14:
        return False
    if _IDEA_RE.match(said):
        return True
    match = _SHORT_ADD_RE.match(said)
    if not match:
        return False
    # Needs a hint that it's about a feature or a video, so "add milk", "do that" or "make this" don't count.
    if re.search(r"\b(?:feature|features|idea|ideas|function|tool|ability|video|link|clip|code|codebase)\b", said, re.I):
        return True
    # Plain "add this" / "build this" also counts, but not "do this", "make that" or "copy this".
    return bool(re.search(r"\b(?:add|build|implement|replicate|recreate)\s+(?:this|that|this one|something like this)\b", said, re.I))


def video_context() -> str:
    """What Silva knows about the last link you pasted: title, what it's about, parts and steps."""
    try:
        from silva.commands.link_box import latest_link

        row = latest_link()
        if not row:
            return ""
        record = {}
        try:
            record = json.loads(Path(str(row.get("file") or "")).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            record = {}
        title = str(record.get("title") or row.get("title") or "").strip()
        url = str(record.get("url") or row.get("url") or "").strip()
        about = " ".join(str(record.get("description") or record.get("about") or "").split())
        about = re.sub(r"https?://\S+", "", about)[:1800]
        lines = [f"THE VIDEO/LINK THEY MEAN (the last link pasted into Silva's link box): {title}", f"Link: {url}"]
        if about:
            lines.append(f"What it says it's about: {about}")
        study = " ".join(str(record.get("study") or "").split())[:800]
        if study:
            lines.append(f"Notes Silva made: {study}")
        parts = [str(p) for p in (record.get("parts") or [])][:15]
        if parts:
            lines.append("Parts / features it mentions: " + "; ".join(parts))
        steps = record.get("steps") or []
        step_text = [str(st.get("text") if isinstance(st, dict) else st) for st in steps][:10]
        if step_text:
            lines.append("Steps it shows: " + " | ".join(step_text))
        watched = record.get("watch_notes")
        if isinstance(watched, dict) and watched:
            from silva.commands.video_learn import notes_for_ai

            lines.append(notes_for_ai(watched, limit=5000))
        lines.append(
            "Use this to describe the features in the video, then help them build their OWN version in Silva's code "
            "(and ideas to go further than the video). You can't watch the video itself; only use the details above."
        )
        return "\n".join(lines)
    except Exception:
        return ""


def _video_title() -> str:
    try:
        from silva.commands.link_box import latest_link

        row = latest_link() or {}
        return str(row.get("title") or "").strip()
    except Exception:
        return ""


def start_waiting_for_details(assistant, text: str) -> None:
    video = wants_video_context(text)
    assistant._coding_mode = True
    assistant._coding_active_at = time.time()
    assistant._coding_waiting_details = {"at": time.time(), "video": video, "opener": str(text or "")}
    if video:
        title = _video_title()
        if title:
            _say(assistant, f"Okay, I'll use the video you pasted: {title}. Type what you want from it, and I'll check your code first.")
            try:
                from silva.commands.video_learn import is_learning, latest_notes, learn_video, _latest, _save

                if not latest_notes() and not is_learning():
                    def _quiet_learn() -> None:
                        record, path = _latest()
                        if record.get("url"):
                            record["watch_notes"] = learn_video(record)
                            _save(record, path)

                    import silva.commands.video_learn as _vl

                    worker = threading.Thread(target=_quiet_learn, name="silva-video-learn", daemon=True)
                    with _vl._LOCK:
                        _vl._RUNNING["video"] = worker
                    worker.start()
            except Exception as exc:
                log_error("Quiet video study failed to start", exc=exc)
        else:
            assistant._coding_waiting_details["video"] = False
            _say(
                assistant,
                "I don't have a video link saved yet. Paste it in the link box first, or just type what you want "
                "and describe what the video shows.",
            )
    else:
        _say(assistant, "Okay, type what you want the feature to do, and I'll check your code first.")


def take_waiting_details(assistant, text: str) -> str | None:
    """If Silva is waiting for the rest of a feature request, turn this line into the full request."""
    waiting = getattr(assistant, "_coding_waiting_details", None)
    if not waiting:
        return None
    if time.time() - float(waiting.get("at") or 0) > DETAILS_WAIT_SECONDS:
        assistant._coding_waiting_details = None
        return None
    said = _clean(text)
    if said in _CANCEL_WORDS or said in {"never mind", "nevermind", "cancel", "forget it"}:
        assistant._coding_waiting_details = None
        _say(assistant, "Okay, never mind.")
        return ""
    if _silva_command_in_coding_mode(text) and len(said.split()) <= 4:
        return None  # "go to sleep", "update" still work; keep waiting
    assistant._coding_waiting_details = None
    if re.search(r"\b(?:what i (?:just )?(?:asked|said|wanted)(?: (?:before|earlier|last))?|the (?:last|same) (?:one|thing|request)|"
                 r"my last (?:question|request)|what you just (?:said|showed|explained)|the one before|that one)\b", said):
        before = str(getattr(assistant, "_coding_last_question", "") or "")
        if before:
            text = re.sub(r"^I want to add this feature to Silva's code:\s*", "", before)
    request = f"I want to add this feature to Silva's code: {text}"
    if waiting.get("video") or wants_video_context(text):
        context = video_context()
        if context:
            request += f"\n\n[{context}]"
    return request


def place_from_last_answer(assistant) -> bool:
    """'place it the way you said' after an answer: turn that answer into steps and place them.
    If the answer wasn't written as steps, the small model rewrites it as steps first."""
    from silva.commands.code_steps import parse_steps, parse_steps_loose, place_all, start_walkthrough

    answer = str(getattr(assistant, "_coding_last_answer", "") or "")
    steps = parse_steps(answer) or parse_steps_loose(answer)
    roots = _settings()["roots"]
    if steps:
        start_walkthrough(assistant, steps, _say, roots=roots)
        assistant._code_steps_intro = re.split(r"(?im)^\s*(?:\*\*)?\s*STEP\s*1\b", answer, maxsplit=1)[0].strip()
        place_all(assistant, _say)
        return True
    if not _busy.acquire(blocking=False):
        _say(assistant, "I'm still working on your last coding question. Say stop to cancel it.")
        return True
    _say(assistant, "My last answer wasn't written as steps, so I'll turn it into steps first, then place them.")
    cancel = threading.Event()
    assistant._coding_cancel = cancel

    def work() -> None:
        try:
            redo = ask_model(
                "Rewrite your previous answer as steps in the EXACT format (STEP / FILE / FIND / PLACE and one code "
                "block per step). Use only files from the PROJECT MAP. Do not add anything new.\n\nPrevious answer:\n" + answer[:6000],
                cancel=cancel,
            )
        except CodingCancelled:
            return
        except Exception as exc:
            log_error("Turning the answer into steps failed", exc=exc)
            _say(assistant, "I couldn't turn that answer into steps. Ask me again and I'll answer with steps.")
            return
        finally:
            if _busy.locked():
                _busy.release()
        new_steps = parse_steps(redo) or parse_steps_loose(redo)
        if not new_steps:
            _say(assistant, "The answer still didn't name the exact files, so I didn't place anything. Ask me again more specifically.")
            return
        assistant._coding_last_answer = redo
        start_walkthrough(assistant, new_steps, _say, roots=roots)
        assistant._code_steps_intro = answer.split("```", 1)[0].strip()
        place_all(assistant, _say)

    threading.Thread(target=work, name="silva-place-steps", daemon=True).start()
    return True


def _silva_command_in_coding_mode(text: str) -> bool:
    """In coding mode, "go to sleep", "what's the weather" etc. still go to normal Silva.

    But "I want to add more ways to go to sleep" is about CODE, so it stays with the tutor.
    """
    said = _clean(text)
    try:  # "design a bracket", "design a robot body for $500": the part designer, not code
        from silva.projects.design_talk import is_design_command

        if is_design_command(text):
            return True
    except Exception:
        pass
    try:  # "show me the periodic table", "close the mirror", "turn off your eyes": her eyes and windows, not code
        from silva.vision.eyes import is_vision_command

        if is_vision_command(text) and not re.search(r"\b(?:code|function|file|how do i|how would i)\b", said):
            return True
    except Exception:
        pass
    if _SILVA_CONTROL_RE.search(said) and not re.search(r"\b(?:how|why|what|where|code|function|file)\b", said):
        return True  # "update", "live update", "scan", "revert", "restart"... are Silva's own commands
    if is_build_request(text):
        return False  # "I want to be able to paste a link..." is about building, never a command to run
    try:
        from silva.commands.update_phrases import is_update_speech

        if is_update_speech(text) and not re.search(r"\b(?:how|why|where)\b", said):
            return True
    except Exception:
        pass
    try:
        from silva.commands.cost_board_handler import board_open
        from silva.commands.cost_board_store import parse_board_command

        if parse_board_command(text, board_open=board_open()) and not is_build_request(text):
            return True  # "add concrete 378 to the board" goes to the board, even in coding mode
    except Exception:
        pass
    try:
        from silva.commands.error_report import wants_error_report, wants_open_error_file

        if wants_open_error_file(text) or (wants_error_report(text) and not _BUILDING_RE.search(said)):
            return True  # "show me any errors" is about Silva's own log, even in coding mode
    except Exception:
        pass
    building = bool(_BUILDING_RE.search(said)) or coding_score(text)[0] > 0
    try:
        from silva.wake import is_sleep_command

        if is_sleep_command(text) and not building:
            return True
    except Exception:
        pass
    if building:
        return False
    if re.search(r"\b(?:sleep|asleep|nap|bed|good night|goodnight|shut down|close silva)\b", said) and len(said.split()) <= 6:
        return True
    try:
        from silva.commands.intent import is_action_command

        return bool(is_action_command(text))
    except Exception:
        return False


def parse_tutor_speech(
    text: str, *, coding_mode: bool = False, recent_answer: bool = False
) -> tuple[str, str] | None:
    """Return (action, question) or None. Actions: start, stop, ask.

    Understands, in order:
      1. turning coding mode on or off, said many ways
      2. "coding question ...", "teach me ..." and other clear openers
      3. in coding mode: anything except sleep / stop / thanks
      4. a follow-up like "give me an example" right after a tutor answer
      5. any sentence that sounds like a programming question
    """
    question = fix_spoken_code_words(str(text or "").strip())
    said = _clean(question)
    if not said:
        return None
    from silva.commands.coding_phrases import is_start_coding, is_stop_coding

    # Tens of thousands of ways to say it: see coding_phrases.py.
    if is_stop_coding(said) or any(said == p for p in STOP_MODE):
        return ("stop", "") if coding_mode or "cod" in said or "program" in said else None
    if is_start_coding(said) or any(said == p for p in START_MODE):
        return ("start", "")
    if is_build_request(question):
        return ("ask", question)
    passing = said in PASS_THROUGH or said.startswith(PASS_THROUGH_STARTS) or _silva_command_in_coding_mode(question)
    for prefix in QUESTION_PREFIXES:
        if said.startswith(prefix):
            return ("ask", question)
    if coding_mode and not passing:
        return ("ask", question)
    if recent_answer and not passing and (_is_follow_up(said) or coding_score(question)[0] >= 1):
        return ("ask", question)
    if looks_like_coding_question(question) and not _silva_feature_question(question):
        return ("ask", question)
    return None


# ---------------------------------------------------------------- project reading

def _project_files(root: Path) -> list[Path]:
    key = str(root)
    cached = _file_cache.get(key)
    if cached and time.time() - cached[0] < 120:
        return cached[1]
    found: list[Path] = []
    if root.is_dir():
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for name in files:
                path = Path(folder) / name
                if path.suffix.lower() in CODE_SUFFIXES:
                    found.append(path)
            if len(found) > 5000:
                break
    _file_cache[key] = (time.time(), found)
    return found


def _keywords(question: str) -> list[str]:
    words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", question.lower())
    return [w for w in dict.fromkeys(words) if w not in STOP_WORDS][:12]


_TEXT_CACHE: dict[str, tuple[float, str]] = {}


def _read_cached(path: Path) -> str | None:
    """Read a file once and reuse it until it changes, so each question is cheap."""
    try:
        stat = path.stat()
    except OSError:
        return None
    if stat.st_size > MAX_FILE_BYTES:
        return None
    key = str(path)
    cached = _TEXT_CACHE.get(key)
    if cached and cached[0] == stat.st_mtime:
        return cached[1]
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    _TEXT_CACHE[key] = (stat.st_mtime, text)
    return text


def find_relevant_code(
    question: str, roots: list[Path], limit: int = 3, chars: int = CONTEXT_CHARS_PER_FILE
) -> list[tuple[Path, str]]:
    """Pick the few files that best match the question. Read-only."""
    words = _keywords(question)
    named = re.findall(r"[\w\-/\\]+\.(?:py|js|ts|lua|json|html|css|md)", question.lower())
    scored: list[tuple[float, Path, str]] = []
    for root in roots:
        for path in _project_files(root):
            rel = str(path.relative_to(root)).lower().replace("\\", "/")
            score = 0.0
            if any(rel.endswith(n.replace("\\", "/")) or Path(n).name == path.name.lower() for n in named):
                score += 100
            score += sum(4 for w in words if w in rel)
            if score == 0 and not words:
                continue
            source = _read_cached(path)
            if source is None:
                continue
            lowered = source.lower()
            score += sum(min(lowered.count(w), 5) for w in words)
            if score > 0:
                scored.append((score, path, source))
    scored.sort(key=lambda item: item[0], reverse=True)
    picked: list[tuple[Path, str]] = []
    for _score, path, source in scored[:limit]:
        picked.append((path, _excerpt(source, words, chars)))
    return picked


def _excerpt(source: str, words: list[str], chars: int = CONTEXT_CHARS_PER_FILE) -> str:
    if len(source) <= chars:
        return source
    lowered = source.lower()
    hits = [lowered.find(w) for w in words if lowered.find(w) >= 0]
    start = max(0, min(hits) - chars // 4) if hits else 0
    return source[start:start + chars]


# ---------------------------------------------------------------- model

BEGINNER_GUIDE = (
    "The user is a beginner: they know a tiny bit of Python but not technical words. "
    "Explain any technical word the first time you use it, in a few plain words (for example: "
    "'a function, which is a named set of steps'). Use everyday comparisons. "
    "Python cares about the spaces at the start of lines (indentation): when it matters, say so simply. "
)


def project_map(roots: list[Path], limit: int = 450, focus: set[str] | None = None) -> str:
    """A list of every code file, grouped by folder, so the AI names real files and folders.

    With a small limit (light mode) only the folders that matter to this question
    list their files; the rest show just a file count. That keeps the work small.
    """
    compact = limit < 200
    lines: list[str] = []
    for root in roots:
        by_folder: dict[str, list[str]] = {}
        for path in _project_files(root):
            rel = path.relative_to(root)
            folder = str(rel.parent).replace("\\", "/")
            by_folder.setdefault("." if folder in {"", "."} else folder, []).append(rel.name)
        lines.append(f"Project folder: {root}")
        for folder in sorted(by_folder):
            names = sorted(by_folder[folder])
            if compact and folder not in (focus or set()) and folder != ".":
                lines.append(f"  {folder}/: {len(names)} files")
            else:
                shown = ", ".join(names[:300]) + (f", and {len(names) - 300} more" if len(names) > 300 else "")
                lines.append(f"  {folder}/: {shown}")
            if len(lines) >= limit:
                lines.append("  (more folders not listed)")
                break
    return "\n".join(lines)


# ---------------------------------------------------------------- what you've learned

PROGRESS_FILE = ANSWER_DIR / "progress.json"


def _load_progress() -> dict:
    try:
        import json

        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"topics": []}
    except (OSError, ValueError):
        return {"topics": []}


def remember_topic(question: str) -> None:
    import json

    data = _load_progress()
    topics = data.setdefault("topics", [])
    topics.append({"q": question[:200], "at": datetime.now().strftime("%Y-%m-%d %H:%M")})
    data["topics"] = topics[-200:]
    try:
        ANSWER_DIR.mkdir(parents=True, exist_ok=True)
        PROGRESS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def recent_topics(count: int = 12) -> list[str]:
    return [str(t.get("q") or "") for t in _load_progress().get("topics", [])[-count:]]


_PROGRESS_ASK_RE = re.compile(
    r"\b(?:what (?:have|did) i (?:learn(?:ed)?|ask(?:ed)?(?: you)?) about (?:coding|code|programming|python)|"
    r"what (?:have|did) we (?:work(?:ed)? on|cover(?:ed)?|learn(?:ed)?)(?: in coding| about coding)?|"
    r"my coding progress|show (?:me )?my coding progress|what coding have i learned)\b",
    re.I,
)


def _system_prompt(
    teach: bool, context: list[tuple[Path, str]], roots: list[Path] | None = None, map_lines: int = 450
) -> str:
    style = (
        "You are a patient coding teacher for a beginner who wants to learn to code on their own. "
        "Explain ideas in plain words first, then show a short example. Give hints and small snippets "
        "instead of writing the whole program, and end with one small next step they can try. "
        if teach else
        "You are a helpful coding assistant. Give complete, working code when asked. "
    )
    rules = (
        "Talk like a friendly person in a spoken conversation: the user is speaking to you out loud, "
        "so their wording may be casual, broken up, or misheard by speech recognition. Work out what "
        "they most likely mean; if it is truly unclear, ask one short question back. "
        "If they ask a follow-up like 'give me an example' or 'I don't get it', continue from your last answer. "
        "When you refer to their project, name the exact folder path, file and function from the PROJECT MAP. "
        "Keep the spoken part short: start with a 2 to 3 sentence plain-English answer, "
        "then put any code in fenced code blocks. Never claim you changed their files; you only read them. "
    )
    from silva.commands.code_steps import STEP_FORMAT_RULES

    topics = recent_topics()
    learned = ""
    if topics:
        learned = "\n\nThings they asked about before (build on these, don't repeat basics they already got):\n- " + "\n- ".join(topics)
    mapping = ""
    if roots:
        focus = set()
        for path, _text in context:
            for root in roots:
                try:
                    focus.add(str(path.relative_to(root).parent).replace("\\", "/"))
                except ValueError:
                    continue
        mapping = "\n\nPROJECT MAP (every code file on their PC, by folder):\n" + project_map(roots, map_lines, focus)
    files = "\n\n".join(f"--- FILE: {path} ---\n{text}" for path, text in context)
    if files:
        files = "\n\nRelevant files from their project (read-only, exact contents):\n" + files
    return style + BEGINNER_GUIDE + rules + "\n\n" + STEP_FORMAT_RULES + learned + mapping + files


def _spot_context(spots, chars: int) -> list[tuple[Path, str]]:
    """The code around each real spot, so the AI sees the exact lines."""
    picked: list[tuple[Path, str]] = []
    for spot in spots:
        if any(str(p) == str(spot.path) for p, _ in picked):
            continue
        source = _read_cached(spot.path)
        if source is None:
            continue
        lines = source.splitlines()
        start = max(0, spot.line - 15)
        piece = "\n".join(lines[start:start + 80])[:chars]
        picked.append((spot.path, piece))
    return picked


class CodingCancelled(Exception):
    """You said stop; the answer was thrown away."""


def _gpu_options(options: dict) -> dict:
    """Keeps the model off the graphics card unless you've allowed it (silva/gpu_policy.py)."""
    try:
        from silva.gpu_policy import ollama_options

        return ollama_options(options)
    except Exception:
        return dict(options, num_gpu=0)


def ask_model(question: str, *, history: list[dict] | None = None, cancel: threading.Event | None = None) -> str:
    """Send the question to the local Ollama model and return the full answer.

    Runs inside the performance limits from ollama_limits.py (light by default:
    about 2 processor threads, low priority, smaller model, shorter memory).
    """
    import requests

    from silva.commands.ollama_limits import OllamaGuard, performance

    settings = _settings()
    perf = performance()
    from silva.commands.code_finder import find_code_spot

    spots = find_code_spot(question, settings["roots"], limit=3)
    context = _spot_context(spots, perf["chars"])
    seen = {str(p) for p, _ in context}
    for path, text in find_relevant_code(question, settings["roots"], limit=perf["files"], chars=perf["chars"]):
        if str(path) not in seen and len(context) < perf["files"] + 1:
            context.append((path, text))
    system = _system_prompt(settings["teach"], context, settings["roots"], perf["map_lines"])
    if spots:
        lines = [
            f"- {spot.path.relative_to(spot.root).as_posix()} line {spot.line}: {spot.what}" for spot in spots
        ]
        system += (
            "\n\nREAL LOCATIONS Silva found in their code for this question (use these exact files; "
            "do not invent other file names):\n" + "\n".join(lines)
        )
    messages = [{"role": "system", "content": system}]
    messages.extend((history or [])[-4 if perf["name"] == "light" else -6:])
    messages.append({"role": "user", "content": question})
    options = {"num_ctx": perf["ctx"], "temperature": 0.3, "num_predict": perf["predict"]}
    if perf["threads"] > 0:
        options["num_thread"] = perf["threads"]

    def _post(model: str):
        return requests.post(
            f"{settings['url']}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "stream": True,  # word by word, so "stop coding" can cut it off right away
                "options": _gpu_options(options),
                "keep_alive": perf["keep_alive"],
            },
            timeout=(10, 300),
            stream=True,
        )

    import json as _json

    with OllamaGuard(perf):
        model = perf["model"]
        response = _post(model)
        # Never switches to a bigger model. If the small one is missing, Silva says how to get it.
        if response.status_code == 404:
            response.close()
            raise LookupError(model)
        response.raise_for_status()
        pieces: list[str] = []
        try:
            for raw in response.iter_lines():
                if cancel is not None and cancel.is_set():
                    # Closing the connection makes Ollama stop working on it immediately.
                    raise CodingCancelled()
                if not raw:
                    continue
                try:
                    chunk = _json.loads(raw)
                except ValueError:
                    continue
                pieces.append(str(chunk.get("message", {}).get("content") or ""))
                if chunk.get("done"):
                    break
        finally:
            response.close()
    if cancel is not None and cancel.is_set():
        raise CodingCancelled()
    remember_topic(question)
    return "".join(pieces).strip()


def spoken_summary(answer: str, max_sentences: int = 3) -> str:
    """The part Silva says out loud: prose only, no code blocks, a few sentences."""
    prose = re.sub(r"```.*?```", " ", answer, flags=re.S)
    prose = re.sub(r"`([^`]*)`", r"\1", prose)
    prose = re.sub(r"[#*_>|]+", " ", prose)
    prose = re.sub(r"\s+", " ", prose).strip()
    sentences = re.split(r"(?<=[.!?])\s+", prose)
    return " ".join(s for s in sentences[:max_sentences] if s).strip()


def save_answer(question: str, answer: str) -> Path:
    ANSWER_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    body = f"# Question\n\n{question}\n\n# Answer\n\n{answer}\n"
    path = ANSWER_DIR / f"{stamp}.md"
    path.write_text(body, encoding="utf-8")
    (ANSWER_DIR / "latest.md").write_text(body, encoding="utf-8")
    try:  # keep only the newest 15 answers so they don't pile up on the drive
        for extra in sorted(ANSWER_DIR.glob("20*.md"))[:-15]:
            extra.unlink(missing_ok=True)
    except OSError:
        pass
    return path


# ---------------------------------------------------------------- Silva hook

def _say(assistant, text: str) -> None:
    try:
        assistant.say(text, interruptible=True)
    except TypeError:
        assistant.say(text)


def _check_answer_locations(question: str, answer: str) -> str:
    """If the AI named a file that doesn't exist, say so and light up the real spot."""
    from silva.commands.code_finder import find_code_spot, made_up_files, route_words

    roots = _settings()["roots"]
    fake = made_up_files(answer, roots)
    spots = find_code_spot(question, roots, limit=1)
    note = ""
    if fake:
        names = " and ".join(fake[:2])
        note += f" Heads up: the AI mentioned {names}, but that file doesn't exist in your project."
    if spots and (fake or "```" in answer):
        spot = spots[0]
        note += (
            f" The real spot is {spot.path.name}, line {spot.line}, at {spot.what.replace('_', ' ')}. "
            f"{route_words(spot)}. Say show me the note if you want the full path and the exact spot."
        )
        print(f"\n*** Real spot: {spot.path}  (line {spot.line}, {spot.what}) ***\n", flush=True)
    return note


def handle_where_question(assistant, text: str, *, coding_context: bool = False) -> bool:
    """'where is talking_head.py', 'where are the sleep phrases': answered from the real files."""
    from silva.commands.code_finder import (
        close_names,
        find_code_spot,
        find_named,
        is_where_question,
        route_words,
        wants_again,
    )

    def _tell(line: str, path=None, number: int = 0) -> None:
        assistant._last_where_line = line  # for "show me that again"
        if path is not None:
            print(f"\n*** {path}" + (f"  (line {number})" if number else "") + " ***\n", flush=True)
            try:
                from silva.commands.code_steps import _nearby_lines, show_text_note

                note = ["WHERE IT IS", "=" * 60, "", line, "", "FILE:", f"     {path}", ""]
                if number:
                    note += [f"GO TO THE LINE: open the file, press Ctrl+G, type {number}, press Enter.", ""]
                    note += [l.replace("   >>>>>>>>>>  PASTE YOUR CODE HERE  <<<<<<<<<<", "") for l in _nearby_lines(Path(path), number, "AT", 3, 6)]
                show_text_note("\r\n".join(note) + "\r\n")
            except Exception:
                pass
        _say(assistant, line)

    from silva.commands.code_finder import fix_py_words

    codey = bool(re.search(r"\.py\b|\b(?:folder|function|script|code|module|class|setting)\b", fix_py_words(text).lower()))
    if not (coding_context or codey):
        return False  # "show me my to-do list" stays with normal Silva
    if wants_again(text):
        last = getattr(assistant, "_last_where_line", "")
        _say(assistant, f"Here it is again. {last}" if last else "I haven't found anything yet. Ask me where something is.")
        return True
    if not is_where_question(text):
        return False
    roots = _settings()["roots"]
    named = find_named(text, roots)
    if named:
        spot = named[0]
        if spot.is_folder:
            inside = sorted(p.name for p in spot.path.glob("*.py"))[:4]
            asked_py = ".py" in fix_spoken_code_words(text).lower() or " dot " in text.lower()
            lead = f"There's no file called {spot.path.name}.py. {spot.path.name} is a folder. " if asked_py else ""
            extra = f" It has files like {', '.join(inside)}." if inside else ""
            _tell(f"{lead}{route_words(spot)}.{extra}", spot.path)
            return True
        _tell(f"{route_words(spot)}. Say show me the note if you want the full path and the exact spot.", spot.path)
        return True
    spots = find_code_spot(text, roots, limit=3)
    if spots:
        spot = spots[0]
        others = ""
        if len(spots) > 1:
            others = " Also related: " + ", ".join(f"{s.path.name} line {s.line}" for s in spots[1:]) + "."
        _tell(
            f"That's in {spot.path.name}, line {spot.line}, at {spot.what.replace('_', ' ')}. "
            f"{route_words(spot)}. Say show me the note if you want the full path and the exact spot.{others}",
            spot.path,
            spot.line,
        )
        return True
    close = close_names(text, roots)
    if close:
        names = ", ".join(c.path.name for c in close)
        _say(assistant, f"I couldn't find that exact name. Did you mean {names}? Ask me where one of those is.")
        return True
    _say(assistant, "I couldn't find that in your project. Try saying part of the file name, or what the code does.")
    return True


def _check_and_fix(question: str, answer: str, history: list, cancel: threading.Event):
    """Check the answer's code before telling you. If it's wrong, the model gets ONE try to fix it."""
    if not answer or "```" not in answer:
        return answer, None
    try:
        from silva.commands.code_verify import full_check

        roots = _settings()["roots"]
        report = full_check(answer, roots)
        if report.problems and not cancel.is_set():
            log_info("Code check found problems, asking for a fix: " + " | ".join(report.problems))
            fixed = ask_model(
                question
                + "\n\n[Silva checked your previous answer against the real files and found these problems: "
                + " ".join(report.problems)
                + " Give the corrected answer in the same step format. Add to existing classes instead of rewriting "
                "them, and only use files from the PROJECT MAP.]\n\nPrevious answer:\n" + answer[:5000],
                history=history[-4:],
                cancel=cancel,
            )
            if fixed:
                again = full_check(fixed, roots)
                if again.verified or len(again.problems) < len(report.problems):
                    return fixed, again
        return answer, report
    except CodingCancelled:
        raise
    except Exception as exc:
        log_error("Code check skipped", exc=exc)
        return answer, None


def _answer_in_background(assistant, question: str, cancel: threading.Event) -> None:
    history = getattr(assistant, "_coding_history", None)
    if history is None:
        history = []
        assistant._coding_history = history
    verify = None
    try:
        answer = ask_model(question, history=history[-6:], cancel=cancel)
        answer, verify = _check_and_fix(question, answer, history, cancel)
    except CodingCancelled:
        log_info("Coding tutor: answer cancelled because you said stop.")
        return
    except LookupError as missing:
        _say(assistant, f"I don't have the coding model {missing} yet. In a terminal, run: ollama pull {missing}")
        return
    except Exception as exc:
        log_error("Coding tutor could not reach Ollama", exc=exc)
        _say(
            assistant,
            "I can't reach the coding model. Make sure the Ollama app is running, then ask again.",
        )
        return
    finally:
        if _busy.locked():
            _busy.release()
    if cancel.is_set():
        return  # you stopped coding while it was thinking: say nothing
    if not answer:
        _say(assistant, "The coding model didn't return an answer. Try asking a different way.")
        return
    history.extend([{"role": "user", "content": question}, {"role": "assistant", "content": answer}])
    del history[:-12]
    assistant._coding_last_answer = answer
    assistant._coding_last_question = question.split("\n\n[", 1)[0]
    assistant._coding_last_verify = verify
    checked = ""
    if verify is not None and verify.checked_blocks:
        checked = " I double-checked the code: it's verified." if verify.verified else (
            " Heads up: I double-checked the code and one part may be wrong: " + verify.problems[0]
        )
        print("  Code check: " + ("VERIFIED" if verify.verified else "PROBLEMS: " + " | ".join(verify.problems))
              + ("" if not verify.web_notes else "  (web: " + "; ".join(verify.web_notes) + ")"), flush=True)
    path = save_answer(question, answer)
    print(f"\n--- Coding tutor ---\n{answer}\n--- saved to {path} ---\n", flush=True)
    log_info(f"Coding tutor answered; saved to {path}")
    has_code = "```" in answer
    sentences = int(_settings()["spoken"]) if has_code else int(_settings()["spoken"]) * 2
    assistant._coding_last_answer_at = time.time()
    from silva.commands.code_steps import parse_steps, start_walkthrough

    steps = parse_steps(answer)
    if steps:
        intro = re.split(r"(?im)^\s*(?:\*\*)?\s*STEP\s*1\b", answer, maxsplit=1)[0]
        summary = spoken_summary(intro, max_sentences=2)
        count = "one step" if len(steps) == 1 else f"{len(steps)} steps"
        first = start_walkthrough(assistant, steps, _say, roots=_settings()["roots"])
        assistant._code_steps_intro = intro.strip()
        assistant._code_steps_question = question.split("\n\n[", 1)[0]
        _say(
            assistant,
            f"{summary}{checked} I've got {count} for you. You can go one at a time, or say place them all "
            f"and I'll put every step in and check it, but nothing runs until you say update. {first}".strip(),
        )
        return
    from silva.commands.code_finder import made_up_files

    fake = made_up_files(answer, _settings()["roots"])
    spoken_source = answer
    if fake:
        # Don't read out sentences that point at files that don't exist.
        parts = re.split(r"(?<=[.!?])\s+", answer)
        spoken_source = " ".join(p for p in parts if not any(name in p for name in fake))
    summary = spoken_summary(spoken_source, max_sentences=sentences) or "Here's what I found."
    summary += _check_answer_locations(question, answer)
    summary += checked
    if has_code:
        summary += " I put the code and the full answer in a note for you."
        if _settings()["open"]:
            try:
                os.startfile(str(path))  # type: ignore[attr-defined]  # Windows: opens in your editor
            except (AttributeError, OSError):
                pass
    _say(assistant, summary)


_PERF_TARGET_RE = re.compile(r"\b(?:code helper|coding helper|coding tutor|code tutor|coding mode|coding model|code mode|coder|coding)\b")


def _performance_request(text: str) -> str:
    """"make the code helper use less power" -> light, "full power coding" -> full."""
    said = _clean(text)
    if not _PERF_TARGET_RE.search(said):
        return ""
    if re.search(r"\b(?:less power|lower power|low power|less cpu|less processor|lighter|light mode|eco|"
                 r"go easy|don't use (?:so much|too much)|use less|slow down|cool down|quieter)\b", said):
        return "light"
    if re.search(r"\b(?:balanced|medium|middle|normal speed|a bit faster)\b", said):
        return "balanced"
    if re.search(r"\b(?:full power|full speed|max(?:imum)? power|as fast as possible|no limits?|turbo)\b", said):
        return "full"
    return ""


_CANCEL_WORDS = {
    "stop", "stop it", "stop that", "cancel", "cancel that", "never mind", "nevermind", "forget it",
    "forget that", "nope", "no stop", "stop thinking", "don't answer that", "dont answer that",
    "skip it", "stop the answer", "cancel the answer",
}


def stop_coding(assistant, *, speak: bool = True) -> None:
    """Really stop: turn coding mode off, cancel any answer still being worked on,
    end the walkthrough, and take the green box away."""
    was_on = bool(getattr(assistant, "_coding_mode", False))
    working = _cancel_pending(assistant)
    assistant._coding_mode = False
    assistant._coding_history = []
    assistant._coding_last_answer_at = 0.0
    had_steps = bool(getattr(assistant, "_code_steps", None))
    assistant._code_steps = []
    log_info("Coding mode stopped" + (" (cancelled an answer in progress)" if working else ""))
    if speak:
        if working:
            _say(assistant, "Okay, I stopped. I cancelled that coding answer and coding mode is off.")
        elif was_on or had_steps:
            _say(assistant, "Coding mode is off.")
        else:
            _say(assistant, "Coding mode is already off.")


def _cancel_pending(assistant) -> bool:
    """Cancel an answer that's still being worked on. Returns True if there was one."""
    cancel = getattr(assistant, "_coding_cancel", None)
    working = cancel is not None and not cancel.is_set() and _busy.locked()
    if cancel is not None:
        cancel.set()
    return working


def _expire_coding_mode(assistant) -> None:
    """Coding mode ends by itself when Silva goes to sleep, or after 30 quiet minutes."""
    if not getattr(assistant, "_coding_mode", False):
        return
    active = float(getattr(assistant, "_coding_active_at", 0.0) or 0.0)
    slept = float(getattr(assistant, "_sleep_started_at", 0.0) or 0.0)
    if getattr(assistant, "_asleep", False) or (slept and slept > active) or (active and time.time() - active > 30 * 60):
        stop_coding(assistant, speak=False)


def handle_early_coding_speech(assistant, text: str) -> bool:
    """Runs FIRST for every line, before Silva's other commands.

    So "stop coding" always works (even mid-answer), "stop" cancels an answer
    that's still thinking, and walkthrough words like "next" reach the steps.
    """
    from silva.commands.code_steps import handle_step_speech
    from silva.commands.coding_phrases import is_stop_coding

    _expire_coding_mode(assistant)
    said = _clean(text)
    try:  # programs she builds for you, and "make it a program" from my last answer (even in coding mode)
        from silva.memory import tasks

        if tasks.handle_speech(assistant, text):  # building, watching, changes, progress, "make the program"
            return True
    except Exception as exc:
        log_error("Making a program from the coding answer failed", exc=exc)
    try:  # "list all the ways I told you ... if you mishear me"
        from silva.conversation import hearing_fixes

        if hearing_fixes.handle(assistant, text):
            return True
    except Exception as exc:
        log_error("Hearing fixes list failed", exc=exc)
    if is_stop_coding(said) and (
        getattr(assistant, "_coding_mode", False)
        or _busy.locked()
        or getattr(assistant, "_code_steps", None)
        or "cod" in said
        or "program" in said
    ):
        stop_coding(assistant)
        return True
    if said in _CANCEL_WORDS and _busy.locked():
        _cancel_pending(assistant)
        log_info("Coding tutor: you said stop, so the answer in progress was cancelled.")
        return False  # let Silva's normal "stop" also quiet her voice
    if handle_step_speech(assistant, text, _say):
        return True
    try:
        from silva.commands.video_learn import handle_video_learn_speech

        if handle_video_learn_speech(assistant, text):  # "use this link", "learn from this video"
            return True
    except Exception as exc:
        log_error("Video learn check failed", exc=exc)
    from silva.commands.code_steps import is_place_request, open_note
    from silva.commands.code_verify import is_verify_question

    report = getattr(assistant, "_coding_last_verify", None)
    if report is not None and is_verify_question(text):
        _say(assistant, report.spoken())
        return True

    recent = time.time() - float(getattr(assistant, "_coding_last_answer_at", 0.0) or 0.0) < 45 * 60
    if recent and getattr(assistant, "_coding_last_answer", "") and is_place_request(said) and not getattr(assistant, "_coding_waiting_details", None):
        return place_from_last_answer(assistant)
    if said in {"show me the note", "open the note", "show the note", "open the code note", "how do i add it myself", "how do i do it myself"}:
        if open_note():
            _say(assistant, "I opened the note.")
        else:
            _say(assistant, "There isn't a note yet. Ask me a coding question first.")
        return True
    if re.search(r"^(?:can you |please |ok |okay )?(?:test|try out|check) (?:it|the feature|that|the new feature|the code|the change|what you added)(?: first| now| please)?$", said) and getattr(assistant, "_last_placed", None):
        from silva.commands.feature_test import run_light_test

        run_light_test(assistant, _say)
        return True
    details = take_waiting_details(assistant, text)
    if details == "":
        return True  # cancelled
    if details:
        try:
            from silva.commands.video_learn import is_learning, wait_until_learned

            if "THE VIDEO/LINK THEY MEAN" in details and is_learning():
                _say(assistant, "Got it. I'm still studying the video, so I'll answer as soon as that's done.")

                def _after_study(request: str = text) -> None:
                    wait_until_learned(240)
                    full = f"I want to add this feature to Silva's code: {request}"
                    context = video_context()
                    _start_answer(assistant, full + (f"\n\n[{context}]" if context else ""), feature=True)

                threading.Thread(target=_after_study, name="silva-video-then-code", daemon=True).start()
                return True
        except Exception:
            pass
        return _start_answer(assistant, details, feature=True)
    if is_short_feature_start(text):
        start_waiting_for_details(assistant, text)
        return True
    # A request to build a feature (or anything in coding mode that isn't a Silva command) goes to
    # the code helper right away, so another feature (like the video link reader) can't grab it.
    if is_build_request(text) or (
        getattr(assistant, "_coding_mode", False) and not _silva_command_in_coding_mode(text) and len(said.split()) >= 3
    ):
        return handle_coding_tutor_speech(assistant, text)
    return False


def handle_coding_tutor_speech(assistant, text: str) -> bool:
    """Called from Silva's input routing. Returns True when the tutor handled the line."""
    from silva.commands.code_steps import handle_step_speech

    _expire_coding_mode(assistant)
    if handle_step_speech(assistant, text, _say):  # "next", "repeat", "go back" during a walkthrough
        return True
    perf_choice = _performance_request(text)
    if perf_choice:
        from silva.config import save_config

        config = load_config()
        if config.get("coding_performance") != "light":
            config["coding_performance"] = "light"
            save_config(config)
        if perf_choice == "light":
            _say(assistant, "The code helper is already on the lowest setting: the small model, two processor threads, and the lowest priority.")
        else:
            _say(
                assistant,
                "The code helper is locked to the lowest setting to keep your PC safe, so I won't switch to more power "
                "or a bigger model. Answers take a little longer, but it stays light.",
            )
        return True
    try:
        recent_tutor = time.time() - float(getattr(assistant, "_coding_last_answer_at", 0.0) or 0.0) < 600
        if handle_where_question(
            assistant, text, coding_context=bool(getattr(assistant, "_coding_mode", False)) or recent_tutor
        ):
            return True
    except Exception as exc:
        log_error("Code finder failed", exc=exc)
    if _PROGRESS_ASK_RE.search(str(text or "")):
        topics = recent_topics(8)
        if not topics:
            _say(assistant, "We haven't done any coding questions yet. Ask me one!")
        else:
            _say(assistant, f"You've asked me {len(_load_progress().get('topics', []))} coding questions. The latest ones were: " + "; ".join(topics[-5:]) + ".")
        return True
    coding_mode = bool(getattr(assistant, "_coding_mode", False))
    last = float(getattr(assistant, "_coding_last_answer_at", 0.0) or 0.0)
    recent = last > 0 and time.time() - last < FOLLOW_UP_SECONDS
    parsed = parse_tutor_speech(text, coding_mode=coding_mode, recent_answer=recent)
    if parsed is None:
        return False
    action, question = parsed
    if action == "start":
        assistant._coding_mode = True
        assistant._coding_active_at = time.time()
        _say(assistant, "Coding mode is on. Ask me anything about code. Say stop coding when you're done.")
        return True
    if action == "stop":
        stop_coding(assistant)
        return True
    if wants_video_context(question):
        context = video_context()
        if context:
            question = f"{question}\n\n[{context}]"
    return _start_answer(assistant, question)


def _start_answer(assistant, question: str, *, feature: bool = False) -> bool:
    if not _busy.acquire(blocking=False):
        _say(assistant, "I'm still working on your last coding question. Say stop to cancel it.")
        return True
    assistant._coding_active_at = time.time()
    try:  # so "what percent?" can say how far along this answer is
        from silva.memory import tasks

        tasks._STATE["tutor_since"] = time.time()
    except Exception:
        pass
    cancel = threading.Event()
    assistant._coding_cancel = cancel
    check_text = question.split("\n\n[", 1)[0]
    if feature or is_build_request(check_text) or re.search(r"\b(?:feature|be able to|add (?:a|an|the|some)|implement)\b", check_text, re.I):
        # Look in the code FIRST: is it already there? Say where, then explain or show how to add it.
        try:
            spoken, note, facts = code_check_note(check_text)
            from silva.commands.code_steps import show_text_note

            show_text_note(note)
            said_at = time.time()
            _say(assistant, spoken)
            if float(getattr(assistant, "_last_interruption_at", 0.0) or 0.0) >= said_at:
                # You said stop while she was telling you what she found: don't go on and answer.
                _busy.release()
                log_info("Coding answer cancelled: you said stop during the code check.")
                return True
            question = f"{question}\n\n[{facts}]"
        except Exception as exc:
            log_error("Code check failed", exc=exc)
            _say(assistant, "Let me look at that.")
    else:
        _say(assistant, "Let me look at that.")
    threading.Thread(
        target=_answer_in_background, args=(assistant, question, cancel), name="silva-coding-tutor", daemon=True
    ).start()
    return True
