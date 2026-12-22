"""Error reports: Silva tells you what went wrong, why, and how to fix it.

Say things like:
  "show me any errors"           "were there any errors"
  "did anything go wrong today"  "error report"
  "any errors in the last hour"  "show me the errors since you started"
  "open the error file"          (opens the file and line of the top error)

What she does (no AI model, nothing is changed):
  1. reads her log (~/.silva/logs/silva.log) and the matching crash notes
     (~/.silva/logs/crashes/), which hold the full technical details
  2. groups the same error together and counts how often it happened
  3. for each one: what happened, the cause, and how to fix it, in plain words,
     plus the exact file and line when there is one
  4. says the top ones out loud and opens the full report in Notepad
     (~/.silva/logs/error_report.txt)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import LOG_DIR, LOG_FILE, crash_dir

REPORT_FILE = LOG_DIR / "error_report.txt"
_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] ERROR: (.*)$")
_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+), in (\S+)')
_EXC_RE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning)|KeyError|StopIteration)\b:?\s*(.*)$")

# Python module name -> what to type after "pip install"
PIP_NAMES = {
    "cv2": "opencv-python", "speech_recognition": "SpeechRecognition", "faster_whisper": "faster-whisper",
    "PIL": "Pillow", "yaml": "pyyaml", "sklearn": "scikit-learn", "pythonosc": "python-osc",
    "kokoro_onnx": "kokoro-onnx", "edge_tts": "edge-tts", "win32api": "pywin32", "win32gui": "pywin32",
    "comtypes": "comtypes", "pyaudio": "PyAudio", "sounddevice": "sounddevice", "ddgs": "ddgs",
}


@dataclass
class ErrorGroup:
    message: str
    first: datetime
    last: datetime
    count: int = 1
    detail: str = ""  # traceback from the crash note
    exc_type: str = ""
    exc_text: str = ""
    file: str = ""
    line: int = 0
    function: str = ""
    what: str = ""
    cause: str = ""
    fix: str = ""
    severity: int = 1  # 3 = stops a feature, 2 = annoying, 1 = small / temporary
    times: list[datetime] = field(default_factory=list)


# ---------------------------------------------------------------- reading

def _read_log_lines(since: datetime) -> list[tuple[datetime, str]]:
    files = [LOG_FILE.with_name(LOG_FILE.name + ".1"), LOG_FILE]
    found: list[tuple[datetime, str]] = []
    for path in files:
        if not path.exists():
            continue
        try:
            size = path.stat().st_size
            with open(path, "rb") as handle:
                if size > 12 * 1024 * 1024:
                    handle.seek(size - 12 * 1024 * 1024)  # only the newest part of a huge old log
                raw = handle.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            match = _LINE_RE.match(line)
            if not match:
                continue
            try:
                when = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if when >= since:
                found.append((when, match.group(2).strip()))
    return found


def _crash_notes() -> dict[str, list[Path]]:
    """Crash notes by the second they were written (their names start with YYYYMMDD-HHMMSS)."""
    notes: dict[str, list[Path]] = {}
    try:
        for path in crash_dir().glob("*.txt"):
            notes.setdefault(path.name[:15], []).append(path)
    except OSError:
        pass
    return notes


def _note_for(when: datetime, message: str, notes: dict[str, list[Path]]) -> str:
    for delta in (0, -1, 1):
        key = (when + timedelta(seconds=delta)).strftime("%Y%m%d-%H%M%S")
        for path in notes.get(key, []):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if text.split("\n", 1)[0].strip()[:60] == message[:60]:
                return text
    return ""


def _parse_traceback(text: str) -> tuple[str, str, str, int, str]:
    """(exception type, its message, file, line, function) from a crash note."""
    exc_type = exc_text = file = function = ""
    line = 0
    frames = _FRAME_RE.findall(text)
    # Prefer the deepest frame inside Silva's own code.
    for path, number, func in reversed(frames):
        if "silva" in path.replace("\\", "/").lower() and "site-packages" not in path.lower():
            file, line, function = path, int(number), func
            break
    if not file and frames:
        file, line, function = frames[-1][0], int(frames[-1][1]), frames[-1][2]
    for raw in reversed([l.strip() for l in text.splitlines() if l.strip()]):
        match = _EXC_RE.match(raw)
        if match:
            exc_type, exc_text = match.group(1).split(".")[-1], match.group(2)
            break
    return exc_type, exc_text, file, line, function


def _signature(message: str) -> str:
    reload = re.search(r"live (?:command )?reload.*?(silva(?:\.\w+)+)", message, re.I)
    if reload and not re.search(r"line \d+|cannot import", message):
        return "reload:" + reload.group(1)
    sig = re.sub(r"\d+", "#", message.lower())
    sig = re.sub(r"[a-z]:\\[^ ]+|/[^ ]+\.py", "<path>", sig)
    return sig[:120]


# ---------------------------------------------------------------- explaining

def _short_file(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    if "silva" in parts:
        index = len(parts) - 1 - parts[::-1].index("silva")
        return "/".join(parts[index:])
    return parts[-1] if parts else path


def explain(group: ErrorGroup) -> None:
    """Fill in what / cause / fix in plain words."""
    m = group.message
    low = (m + " " + group.exc_type + " " + group.exc_text).lower()
    where = f"{_short_file(group.file)}, line {group.line}" if group.file and group.line else ""

    syntax = re.search(r"(unexpected indent|invalid syntax|expected an indented block|unindent does not match|"
                       r"was never closed|unterminated string|invalid character)[^(]*\(([\w.]+), line (\d+)\)", m)
    missing_mod = re.search(r"no module named '([\w.]+)'", low)
    cant_import = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", low)
    no_attr = re.search(r"'(\w+)' object has no attribute '(\w+)'", m + " " + group.exc_text)
    missing_arg = re.search(r"(\w+)\(\) missing \d+ required positional argument", m + " " + group.exc_text)

    if syntax:
        kind, name, number = syntax.group(1), syntax.group(2), syntax.group(3)
        group.file = group.file or name
        group.line = group.line or int(number)
        group.what = f"Silva couldn't load {name}, so the features in that file stopped working."
        group.cause = {
            "unexpected indent": f"Line {number} of {name} has too many spaces at the start.",
            "expected an indented block": f"The line after a colon in {name} near line {number} needs spaces in front.",
            "unindent does not match": f"The spaces at the start of line {number} in {name} don't line up with the lines above.",
        }.get(kind, f"Line {number} of {name} has a typing mistake ({kind}).")
        group.fix = (
            f"Open {name}, go to line {number} (Ctrl+G), and fix that line. If it just says python or ```, "
            "delete it, because it was copied from a code box. Then say update. "
            "Or say \"open the error file\" and I'll open it at that line."
        )
        group.severity = 3
    elif missing_mod:
        module = missing_mod.group(1).split(".")[0]
        package = PIP_NAMES.get(module, module.replace("_", "-"))
        group.what = f"A feature needs the add-on \"{module}\", and it isn't installed."
        group.cause = "That Python package was never installed on this PC, or was removed."
        group.fix = f"Open a terminal in the silva folder and run:  python -m pip install {package}   then restart Silva."
        group.severity = 3
    elif cant_import:
        name, module = cant_import.group(1), cant_import.group(2)
        group.what = f"Some code asked {module} for {name}, but it isn't there."
        group.cause = f"{name} was renamed or removed from {module.split('.')[-1]}.py, or the files were updated at different times."
        group.fix = "Restart Silva first. If it keeps happening, ask the code helper: where is " + name + "."
        group.severity = 3
    elif "silvaassistant" in low and no_attr:
        group.what = f"Part of Silva expected a setting called {no_attr.group(2)} that wasn't set up yet."
        group.cause = "New code was loaded with a live update while Silva was running, but that setting is only made when she starts."
        group.fix = "Close Silva completely and start her again. That sets it up properly."
        group.severity = 2
    elif no_attr:
        group.what = f"Code tried to use {no_attr.group(2)} on a {no_attr.group(1)}, which doesn't have it."
        group.cause = "Usually a name typed wrong, or two files that were changed at different times."
        group.fix = "Restart Silva. If it keeps happening, open the file and line below and check the spelling of " + no_attr.group(2) + "."
        group.severity = 2
    elif missing_arg:
        group.what = f"{missing_arg.group(1)} was called without all the information it needs."
        group.cause = "Often happens right after a live update, when old and new code mix."
        group.fix = "Restart Silva. If it comes back, the file and line below show where it's called."
        group.severity = 2
    elif "ollama" in low and "vision" in low:
        group.what = "Silva's screen-looking feature couldn't reach its AI."
        group.cause = "The Ollama app wasn't running, or the vision model wasn't downloaded."
        group.fix = "Open Ollama from the Start menu and try again."
        group.severity = 1
    elif "ollama" in low or "localhost:11434" in low or "coding tutor could not reach" in low:
        group.what = "The code helper couldn't talk to its AI."
        group.cause = "The Ollama app wasn't running (or was still starting)."
        group.fix = "Open Ollama from the Start menu, wait a few seconds, and ask again."
        group.severity = 2
    elif "speech failed for response: stopped" in low:
        group.what = "A line was cut off because you said stop."
        group.cause = "That's expected: \"stop\" interrupts her mid-sentence."
        group.fix = "Nothing to fix."
        group.severity = 1
    elif "tts speak failed" in low or "speech failed" in low or "edge-tts" in low:
        group.what = "Silva couldn't say a line out loud."
        group.cause = "The voice service didn't answer in time (internet hiccup), or the headphones changed while she was talking. A line that was cut off with \"stop\" also shows up here."
        group.fix = "Usually nothing to do; the next line works. If it keeps happening, check the internet and that the RIG headset dongle is plugged in."
        group.severity = 1
    elif "microphone" in low or "audio_device" in low or "stream dropped" in low or "portaudio" in low:
        group.what = "The microphone stopped while Silva was listening."
        group.cause = "A microphone or speaker was plugged, unplugged, or switched while she was listening."
        group.fix = "Keep the Fifine plugged in, and avoid switching audio devices while she listens. She reconnects by herself."
        group.severity = 1
    elif re.search(r"yolo|opencv|cv2|detectmultiscale|mediapipe|camera|webcam|pose", low):
        group.what = "Silva's camera or body-tracking feature had a problem."
        group.cause = "The camera was busy in another app (like OBS or Discord), unplugged, or sent a blank picture."
        group.fix = "Close other apps using the camera, check it's plugged in, then say turn the camera back on, or restart Silva."
        group.severity = 1
    elif "cuda" in low or "out of memory" in low or "cublas" in low:
        group.what = "The graphics card ran out of room."
        group.cause = "A game, the image generator, and the AI were all using graphics memory at once."
        group.fix = "Close heavy programs, or say \"make the code helper use less power\"."
        group.severity = 2
    elif "permissionerror" in low or "permission denied" in low or "access is denied" in low:
        group.what = "Silva wasn't allowed to change a file."
        group.cause = "The file was open in another program, or OneDrive was syncing it."
        group.fix = "Close the file in other programs, or pause OneDrive for a minute, then try again."
        group.severity = 2
    elif "jsondecodeerror" in low or "expecting value" in low or "expecting property name" in low:
        group.what = "A Silva settings or memory file couldn't be read."
        group.cause = "The file was half-written, usually from a crash or the PC turning off suddenly."
        group.fix = "Restart Silva; she rebuilds most files. If one keeps failing, tell me its name and I'll repair it from a backup."
        group.severity = 2
    elif "tclerror" in low or "tcl" in low:
        group.what = "A Silva window had a problem."
        group.cause = "Window code was reloaded while Silva was running."
        group.fix = "Restart Silva to load the windows fresh."
        group.severity = 1
    elif re.search(r"wikipedia|recipe|weather|news|forecast|skim|github|connection|timed out|timeout|http", low):
        group.what = "Silva couldn't get information from the internet."
        group.cause = "The website was slow, down, or the internet dropped for a moment."
        group.fix = "Usually fixes itself; she tries again later. If it keeps happening, check your internet."
        group.severity = 1
    elif "terminal update failed" in low:
        group.what = "An update typed in the terminal didn't finish."
        group.cause = "One of the files had a mistake, or a file was open in another program."
        group.fix = "Say update again. If it fails again, the report usually lists the file with the mistake."
        group.severity = 2
    elif "update stopped" in low or "live reload" in low or "reload failures" in low:
        module = re.search(r"(silva(?:\.\w+)+)", m)
        name = (module.group(1).split(".")[-1] + ".py") if module else "one of the changed files"
        group.what = f"A live update couldn't load {name}."
        group.cause = (
            f"{name} had a mistake in it when you said update, or it needed something that wasn't loaded yet. "
            "If there's a typing error for the same file in this report, that's the reason."
        )
        group.fix = f"Fix any mistake listed for {name}, then say update again. If there isn't one, restart Silva."
        group.severity = 2
    elif "sleep wait failed" in low:
        group.what = "Silva's sleep loop kept hitting the same error while she was asleep."
        group.cause = "A setting the sleep loop needs wasn't there (this was fixed on December 19; old entries can still show up)."
        group.fix = "Nothing to do for old entries. If new ones appear after today, restart Silva and send me this report."
        group.severity = 1
    else:
        group.what = "Something unexpected went wrong."
        group.cause = (f"{group.exc_type}: {group.exc_text}" if group.exc_type else "The log doesn't say more than the message below.")
        group.fix = "Restart Silva. If it keeps happening, ask the code helper to explain the error message below."
        group.severity = 1
    if where and where not in group.fix:
        group.fix += f" (It happened in {where}"
        group.fix += f", in {group.function})." if group.function else ")."


# ---------------------------------------------------------------- building the report

_NOISE_RE = re.compile(r"unittest[\\/]mock\.py|[\\/]\.kilo[\\/]|silva-test-home", re.I)
_RESTART_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] INFO: Stay-active: (?:Silva stopped|an error stopped Silva)")
SKIPPED = {"noise": 0}


def _sudden_closes(since: datetime) -> ErrorGroup | None:
    """Times Silva closed by herself (Windows stopped her) and restarted."""
    times: list[datetime] = []
    for path in (LOG_FILE.with_name(LOG_FILE.name + ".1"), LOG_FILE):
        if not path.exists():
            continue
        try:
            size = path.stat().st_size
            with open(path, "rb") as handle:
                if size > 12 * 1024 * 1024:
                    handle.seek(size - 12 * 1024 * 1024)
                raw = handle.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            match = _RESTART_RE.match(line)
            if match:
                when = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
                if when >= since:
                    times.append(when)
    fault_note = crash_dir() / "latest.txt"
    detail = ""
    try:
        fault_time = datetime.fromtimestamp(fault_note.stat().st_mtime)
        if fault_time >= since:
            detail = fault_note.read_text(encoding="utf-8", errors="replace")
            if not any(abs((t - fault_time).total_seconds()) < 120 for t in times):
                times.append(fault_time)
    except OSError:
        pass
    if not times:
        return None
    times.sort()
    group = ErrorGroup(
        message="Silva closed suddenly" + (" (Windows access violation)" if "access violation" in detail else ""),
        first=times[0], last=times[-1], count=len(times), detail=detail, times=times,
    )
    group.what = "Silva closed by herself, and her stay-active helper started her again."
    if "garbage" in detail.lower() or "access violation" in detail.lower():
        group.cause = (
            "Windows stopped her because of a memory problem while Python was cleaning up. It's usually "
            "the Windows sound add-on (pycaw / comtypes) being cleaned up at a bad moment, often after a live update."
        )
        group.fix = (
            "If it's rare, nothing to do; she restarts herself. If it happens a lot: close Silva, open a terminal "
            "in the silva folder and run  python -m pip install --upgrade comtypes pycaw  then start her again."
        )
    else:
        group.cause = "Windows closed her suddenly; the log doesn't say exactly why."
        group.fix = "If it keeps happening, say \"show me any errors\" right after and send me the report."
    group.severity = 3
    return group


def collect(since: datetime) -> list[ErrorGroup]:
    notes = _crash_notes()
    groups: dict[str, ErrorGroup] = {}
    SKIPPED["noise"] = 0
    for when, message in _read_log_lines(since):
        key = _signature(message)
        group = groups.get(key)
        if group is None:
            group = ErrorGroup(message=message, first=when, last=when)
            groups[key] = group
            note = _note_for(when, message, notes)
            if re.search(r"fake_|_test\b|\btests?\.", message) or (note and _NOISE_RE.search(note)):
                # Left over from a test run or another copy of Silva (.kilo), not from you.
                SKIPPED["noise"] += 1
                del groups[key]
                continue
            if note:
                group.detail = note
                group.exc_type, group.exc_text, group.file, group.line, group.function = _parse_traceback(note)
        else:
            group.count += 1
            group.last = max(group.last, when)
        group.times.append(when)
    result = list(groups.values())
    for group in result:
        explain(group)
    closes = _sudden_closes(since)
    if closes is not None:
        result.append(closes)
    result.sort(key=lambda g: (g.severity, g.last), reverse=True)
    return result


def _time(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0")


def write_report(groups: list[ErrorGroup], label: str) -> Path:
    lines = [
        "SILVA ERROR REPORT",
        "==================",
        f"Made: {datetime.now().strftime('%Y-%m-%d %I:%M %p')}   Looking at: {label}",
        "",
    ]
    if not groups:
        lines.append("No errors. Everything ran cleanly.")
    for number, g in enumerate(groups, start=1):
        level = {3: "IMPORTANT", 2: "WORTH FIXING", 1: "SMALL / TEMPORARY"}[g.severity]
        when = _time(g.last) if g.count == 1 else f"{g.count} times, last at {_time(g.last)} (first {_time(g.first)})"
        lines += [
            f"{number}. [{level}]  {g.what}",
            f"   When:     {when}",
            f"   Why:      {g.cause}",
            f"   Fix:      {g.fix}",
        ]
        if g.file:
            lines.append(f"   Where:    {g.file}, line {g.line}" + (f", in {g.function}" if g.function else ""))
        lines.append(f"   Message:  {g.message}")
        if g.exc_type:
            lines.append(f"   Python:   {g.exc_type}: {g.exc_text}")
        lines.append("")
    lines += [
        "Tips",
        "  - Say \"open the error file\" to open the file and line of the top error.",
        "  - Full technical details for each error are in the crashes folder next to this report.",
    ]
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return REPORT_FILE


def spoken_summary(groups: list[ErrorGroup], label: str) -> str:
    if not groups:
        return f"Good news: I didn't find any errors {label}."
    total = sum(g.count for g in groups)
    kinds = "one kind of error" if len(groups) == 1 else f"{len(groups)} kinds of errors"
    text = f"I found {kinds} {label}, {total} in total."
    def first(sentence: str) -> str:
        part = re.split(r"(?<=[.!?])\s+", sentence.strip())[0]
        return part if part.endswith((".", "!", "?")) else part + "."

    for index, g in enumerate([g for g in groups if g.severity > 1][:2] or groups[:1]):
        lead = "The most important one:" if index == 0 else "Next:"
        times = "once" if g.count == 1 else f"{g.count} times"
        text += f" {lead} {g.what} It happened {times}, last at {_time(g.last)}. Why: {first(g.cause)} Fix: {first(g.fix)}"
    spoken = min(2, len([g for g in groups if g.severity > 1]) or 1)
    if len(groups) > spoken:
        text += f" There are {len(groups) - spoken} more in the report, most of them small."
    return text + " I put the full report on your screen."


# ---------------------------------------------------------------- listening for it

_ASK_RE = re.compile(
    r"\b(?:"
    r"(?:show|tell|give|read|list|check)(?: me)?(?: (?:any|all|the|my|your|recent|latest))* (?:errors?|problems?|issues?|error report|error log)|"
    r"(?:were|was|are|is|have there been|has there been|did you (?:have|get|hit)) (?:there )?(?:any )?(?:errors?|problems?)|"
    r"any errors?|error report|errors? log|what (?:errors?|went wrong)|did (?:anything|something) (?:go wrong|break|fail)|"
    r"what (?:broke|failed)|why (?:are|were) there errors?|(?:find|check for|look for|scan for) (?:any )?errors?"
    r")\b",
    re.I,
)
_OPEN_RE = re.compile(r"\b(?:open|show me) (?:the )?(?:error|broken|bad) (?:file|line|spot)\b", re.I)


def wants_open_error_file(text: str) -> bool:
    return bool(_OPEN_RE.search(str(text or "")))


def wants_error_report(text: str) -> bool:
    said = str(text or "").lower()
    if re.search(r"\b(?:bug report|report a bug|i found a bug)\b", said):
        return False
    if re.search(r"\b(?:in|with|of) (?:my|this|the|that) (?:code|script|program|project|function|loop|app)\b", said):
        return False  # "any errors in my code" is a coding question
    if re.search(r"\b(?:that|last|the last) command\b|\bcommands?\b.{0,30}\b(?:fail|work)", said):
        return False  # "why did that command fail" stays with the command report
    if re.search(r"\b(?:python|javascript|java|html|css|c\+\+|rust|code|coding|programming)\b", said) and not re.search(
        r"\b(?:you|your|silva|today|tonight|hour|week|since)\b", said
    ):
        return False  # "what errors can python raise" is a coding question
    if re.search(r"\b(?:crash|crashed)\b", said) and not re.search(r"\berrors?\b", said):
        return False  # "why did you crash" stays with the crash report
    return bool(_ASK_RE.search(said))


def _window(text: str) -> tuple[datetime, str]:
    said = str(text or "").lower()
    now = datetime.now()
    if re.search(r"\b(?:last|past) hour\b", said):
        return now - timedelta(hours=1), "in the last hour"
    match = re.search(r"\b(?:last|past) (\d+) hours?\b", said)
    if match:
        return now - timedelta(hours=int(match.group(1))), f"in the last {match.group(1)} hours"
    if re.search(r"\btoday\b", said):
        return now.replace(hour=0, minute=0, second=0, microsecond=0), "today"
    if re.search(r"\b(?:this week|last week|past week|last 7 days)\b", said):
        return now - timedelta(days=7), "in the last week"
    if re.search(r"\bsince (?:you|silva) (?:started|turned on|woke)|this session\b", said):
        try:
            from silva.crash_record import _read_json, LAST_EXIT_FILE  # type: ignore[attr-defined]

            started = str(_read_json(LAST_EXIT_FILE).get("started") or "")
            return datetime.strptime(started, "%Y-%m-%d %H:%M:%S"), "since I started"
        except Exception:
            return now - timedelta(hours=3), "in the last few hours"
    return now - timedelta(hours=24), "in the last 24 hours"


def handle_error_report_speech(assistant, text: str) -> bool:
    """Called from Silva's routing before the crash report."""
    if wants_open_error_file(text):
        top = getattr(assistant, "_error_report_top", None)
        if not top or not top.file:
            assistant.say("I don't have an error with a file and line right now. Say show me any errors first.", interruptible=False)
            return True
        path = Path(top.file)
        if not path.exists():
            root = Path(__file__).resolve().parents[2]
            candidate = root / top.file
            path = candidate if candidate.exists() else path
        if not path.exists():
            try:
                from silva.commands.code_finder import find_named

                found = find_named(f"where is {Path(top.file).name}", [Path(__file__).resolve().parents[2]])
                if found and not found[0].is_folder:
                    path = found[0].path
            except Exception:
                pass
        try:
            from silva.commands.code_steps import open_in_editor

            how = open_in_editor(path, top.line)
        except Exception:
            how = ""
        if how == "vscode":
            assistant.say(f"I opened {path.name} at line {top.line}.", interruptible=False)
        elif how:
            assistant.say(f"I opened {path.name}. Press Control G and type {top.line} to jump to the line.", interruptible=False)
        else:
            assistant.say(f"I couldn't open it. It's {path}, line {top.line}.", interruptible=False)
        return True
    if not wants_error_report(text):
        return False
    since, label = _window(text)
    groups = collect(since)
    assistant._error_report_top = next((g for g in groups if g.file and g.line), None)
    path = write_report(groups, label)
    assistant.say(spoken_summary(groups, label), interruptible=True)
    if groups:
        try:
            from silva.commands.news_display import open_briefing_txt

            open_briefing_txt(path, auto_close_minutes=0)
        except Exception:
            pass
    return True
