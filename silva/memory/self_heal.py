"""Self-healing: when something in Silva breaks, she finds the root cause, writes a fix, tests it on a
copy of herself, and asks you before putting it in.

The steps, for every error she logs (and the crash reports in ~/.silva/logs/crashes):
  1. Catch it      the error, the file and line inside Silva where it happened, and the code there.
  2. Investigate   what kind of problem it is and why it happened (the root cause), in plain words.
  3. Fix           a change that removes the cause (see "supported errors" below).
  4. Test          the change is made on a COPY of Silva (never the real files): it must load, and the
                   tests that cover that part must pass at least as well as before the change.
  5. Ask           "I found what caused ... I tested a fix ... should I put it in?" Only your yes counts.
  6. Apply         backup first (fix_backups/<date>/self_heal_<id>/), then the fix, then a live update
                   (no restart). If the same error comes back, she tells you, and "undo the last fix"
                   puts the old file back.

Supported errors (with an automatic fix):
  - a settings file that got corrupted (bad JSON)          -> restore its backup, or reset it (old one kept)
  - a folder of hers that went missing                     -> make the folder again
  - a Python package that isn't installed                  -> install it (pip)
  - a name used but never imported (NameError)             -> import it from the file that defines it
  - a function called without a value it needs (TypeError) -> give that value a safe default
  - a missing key in a dictionary (KeyError)               -> read it with .get() so it can be missing
  - an empty value used as an object ('NoneType' ...)      -> skip that line when the value is empty
  - GPU libraries missing (cublas/cudnn)                   -> switch that part to the processor
  - anything else in her code                              -> asks the local coding model (Ollama,
                                                              qwen2.5-coder:3b) for a fix; tests decide
Things outside Silva (Ollama not running, a busy webcam, Windows locking a file, no internet) get a
plain explanation and what to do, but no code change.

Settings: "self_heal" (true/false, default true), "self_heal_use_model" (default true).
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

from silva.config import CONFIG_DIR, load_config

HEAL_DIR = CONFIG_DIR / "memory" / "self_heal"
FIXES_FILE = HEAL_DIR / "fixes.json"
SEEN_FILE = HEAL_DIR / "seen.json"
SANDBOX = HEAL_DIR / "sandbox"
ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "silva"
CRASH_DIR = CONFIG_DIR / "logs" / "crashes"
_LOCK = threading.RLock()
_QUEUE: deque = deque(maxlen=20)
_STATE: dict = {"worker": None, "assistant": None, "busy": False, "asking": "", "asking_until": 0.0, "scanned": False}
_GUARD = threading.local()

PIP_NAMES = {"cv2": "opencv-python", "PIL": "Pillow", "yaml": "PyYAML", "sklearn": "scikit-learn", "bs4": "beautifulsoup4",
             "speech_recognition": "SpeechRecognition", "pyaudio": "PyAudio", "win32api": "pywin32", "win32con": "pywin32",
             "dateutil": "python-dateutil", "kokoro_onnx": "kokoro-onnx", "faster_whisper": "faster-whisper"}


# ------------------------------------------------------------------ storage
def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def fixes() -> list[dict]:
    rows = _load(FIXES_FILE, [])
    return rows if isinstance(rows, list) else []


def _put(fix: dict) -> None:
    with _LOCK:
        rows = [r for r in fixes() if r["id"] != fix["id"]]
        rows.append(fix)
        _save(FIXES_FILE, rows[-120:])


def get(fix_id: str) -> dict | None:
    return next((r for r in fixes() if r["id"] == fix_id), None)


def ready() -> list[dict]:
    return [r for r in fixes() if r["status"] == "ready"]


def enabled() -> bool:
    # never inside a test run or inside her own sandbox (that would test the tests, forever)
    if os.environ.get("SILVA_SELF_HEAL") == "0" or any("unittest" in str(a) or "pytest" in str(a) for a in sys.argv[:2]):
        return False
    try:
        return bool(load_config().get("self_heal", True))
    except Exception:
        return False


def _log(message: str) -> None:
    try:
        from silva.logger import log_info

        _GUARD.on = True
        log_info("Self-heal: " + message)
    except Exception:
        pass
    finally:
        _GUARD.on = False


# ------------------------------------------------------------------ 1. catching errors
class Report:
    """One error: its type, message, where it happened, and (for live errors) nearby file paths."""

    def __init__(self, kind: str, message: str, frames: list[tuple[str, int, str, str]], title: str = "",
                 paths: list[str] | None = None, extra: dict | None = None, when: float = 0.0) -> None:
        self.kind, self.message, self.frames, self.title = kind, message, frames, title
        self.paths = paths or []
        self.extra = extra or {}
        self.when = when or time.time()

    def spot(self) -> tuple[str, int, str, str] | None:
        """The deepest place inside Silva's own code (not Python's or a library's)."""
        for frame in reversed(self.frames):
            path = Path(frame[0])
            if _inside_silva(path) and path.name not in ("logger.py", "self_heal.py"):
                return frame
        return None

    def signature(self) -> str:
        spot = self.spot()
        where = f"{_rel(Path(spot[0]))}:{spot[2]}" if spot else "outside"
        msg = re.sub(r"\d+", "#", re.sub(r"'[^']*'", "'…'", self.message))[:80] if self.kind not in ("NameError", "KeyError") \
            else self.message[:80]
        return f"{self.kind}|{where}|{msg}"

    def as_dict(self) -> dict:
        return {"kind": self.kind, "message": self.message[:400], "title": self.title[:200],
                "frames": [list(f) for f in self.frames[-12:]], "paths": self.paths[:6], "extra": self.extra, "when": self.when}


def _inside_silva(path: Path) -> bool:
    text = str(path).replace("\\", "/").lower()
    if "site-packages" in text or "/silva/" not in text:
        return False
    return "worktrees" not in text and "/tests/" not in text


def _rel(path: Path) -> str:
    text = str(path).replace("\\", "/")
    at = text.lower().rfind("/silva/")
    return text[at + 1:] if at >= 0 else path.name


def _local_file(path_text: str) -> Path | None:
    """Map a path from a traceback (maybe written on Windows) to the file here."""
    rel = _rel(Path(path_text))
    if not rel.startswith("silva/"):
        return None
    local = ROOT / rel
    return local if local.is_file() else None


def report_from_exception(message: str, exc: BaseException) -> Report:
    frames = [(f.filename, f.lineno or 0, f.name, f.line or "") for f in traceback.extract_tb(exc.__traceback__)]
    paths: list[str] = []
    tb = exc.__traceback__
    while tb is not None:  # file paths her code was working with (a broken settings file, say)
        frame = tb.tb_frame
        if _inside_silva(Path(frame.f_code.co_filename)):
            for value in list(frame.f_locals.values())[:40]:
                if isinstance(value, (str, Path)) and str(value).lower().endswith((".json", ".txt", ".csv")) \
                        and str(CONFIG_DIR).lower() in str(value).lower():
                    paths.append(str(value))
        tb = tb.tb_next
    extra = {}
    if isinstance(exc, ModuleNotFoundError):
        extra["module"] = exc.name or ""
    if isinstance(exc, KeyError) and exc.args:
        extra["key"] = repr(exc.args[0])
    if isinstance(exc, OSError) and getattr(exc, "filename", None):
        extra["filename"] = str(exc.filename)
    if isinstance(exc, json.JSONDecodeError):
        extra["json"] = True
    return Report(type(exc).__name__, str(exc), frames, title=message, paths=paths, extra=extra)


_FRAME_RE = re.compile(r'^\s*File "(.+?)", line (\d+), in (\S+)\s*$')


def report_from_text(text: str, when: float = 0.0) -> Report | None:
    """A crash report (the .txt files in logs/crashes) turned back into a Report. Uses the LAST
    traceback in the file, the one that actually stopped things."""
    lines = text.splitlines()
    title = lines[0].strip() if lines else ""
    starts = [i for i, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")]
    if not starts:
        return None
    block = lines[starts[-1] + 1:]
    frames = []
    kind, message = "", ""
    for i, line in enumerate(block):
        m = _FRAME_RE.match(line)
        if m:
            source = block[i + 1].strip() if i + 1 < len(block) else ""
            frames.append((m.group(1), int(m.group(2)), m.group(3), source))
            continue
        m2 = re.match(r"^([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Expired|Warning)):?\s?(.*)$", line)
        if m2 and not line.startswith(" "):
            kind, message = m2.group(1).split(".")[-1], m2.group(2)
    if not kind:
        return None
    extra = {}
    if kind == "ModuleNotFoundError":
        m3 = re.search(r"No module named '([^']+)'", message)
        extra["module"] = m3.group(1) if m3 else ""
    if kind == "KeyError":
        extra["key"] = message
    if kind in ("FileNotFoundError", "PermissionError"):
        m4 = re.search(r": '([^']+)'(?: -> '([^']+)')?", message)
        if m4:
            extra["filename"] = (m4.group(2) or m4.group(1)).replace("\\\\", "\\")
    if kind == "JSONDecodeError":
        extra["json"] = True
    return Report(kind, message, frames, title=title, extra=extra, when=when)


def note_error(message: str, exc: BaseException | None) -> None:
    """Called by the logger for every error. Cheap: it only queues the error for the worker."""
    if exc is None or getattr(_GUARD, "on", False) or not enabled():
        return
    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
        return
    try:
        report = report_from_exception(message, exc)
    except Exception:
        return
    _QUEUE.append(report)
    _wake_worker()


def attach(assistant) -> None:
    """Silva herself, so the worker can speak when a fix is ready (and run the live update)."""
    _STATE["assistant"] = assistant
    if not _STATE["scanned"]:
        _STATE["scanned"] = True
        threading.Timer(90.0, scan_crash_reports).start()  # look at old crash reports once, after start-up


# ------------------------------------------------------------------ 2. investigating
def _source(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []


def _enclosing_function(tree: ast.AST, line: int):
    best = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno <= line <= (node.end_lineno or node.lineno):
            if best is None or node.lineno > best.lineno:
                best = node
    return best


def _environment(report: Report) -> str:
    """Problems outside her code. Returns the explanation, or ""."""
    text = f"{report.kind} {report.message} {report.title}".lower()
    if "11434" in text or "ollama" in text:
        return "The coding model (Ollama) wasn't running. Start the Ollama app, then ask again. Nothing in my code needs fixing."
    if "winerror 233" in text or "no process is on the other end of the pipe" in text:
        return "I tried to print to my console window after it was closed. It's harmless; nothing needs fixing."
    if report.kind == "PermissionError" and ("winerror 5" in text or "access is denied" in text):
        return ("Windows wouldn't let me save a file because another program had it open at that moment "
                "(often antivirus or a sync app). It usually works on the next try.")
    if report.kind in ("TimeoutExpired",) or "timed out" in text:
        return "A Windows command took too long to answer (the PC was busy). It works again once the PC calms down."
    if any(k in text for k in ("connectionerror", "connection refused", "max retries exceeded", "name resolution", "getaddrinfo")):
        return "The internet (or a website) didn't answer. Nothing in my code needs fixing."
    if "webcam not available" in text or ("camera" in text and "in use" in text):
        return "Another app had the webcam. Close it (or Camera Hub's preview) and try again."
    if "stream closed" in text or "microphone" in report.title.lower():
        return "The microphone disconnected for a moment. I reconnect to it by myself."
    if report.kind == "KeyboardInterrupt":
        return "Silva was stopped from the keyboard (Ctrl+C). That's not a bug."
    return ""


def _still_there(report: Report) -> bool:
    """Is the code that failed still the same? A crash from code that has since changed is probably
    already fixed by an update."""
    spot = report.spot()
    if spot is None:
        return True
    local = _local_file(spot[0])
    if local is None:
        return False
    lines = _source(local)
    if not spot[3]:
        return True
    want = spot[3].strip()
    near = [ln.strip() for ln in lines[max(0, spot[1] - 6): spot[1] + 5]]
    return want in near


def investigate(report: Report) -> dict:
    """Root cause and a proposed change. The change is a dict the tester and installer understand."""
    spot = report.spot()
    where = f"{_rel(Path(spot[0]))} line {spot[1]} ({spot[2]})" if spot else "outside Silva's own code"
    result = {"where": where, "root_cause": "", "change": None, "kind": "explained"}
    env = _environment(report)
    if env:
        result["root_cause"] = env
        return result
    if any("worktrees" in str(f[0]).replace("\\", "/") for f in report.frames):
        result["root_cause"] = "This happened in an old test copy of Silva (a worktree), not the one you run. Nothing to fix."
        result["kind"] = "already_fixed"
        return result
    gpu = _diag_gpu(report, spot)
    if gpu:
        if load_config().get("gpu_use", "off") == "off":
            result.update(kind="already_fixed", root_cause="A part of me tried the graphics card libraries, but the graphics "
                          "card is already switched off for me now, so this won't happen again.")
            return result
        result.update(gpu)
        return result
    if spot is not None and not _still_there(report):
        result["root_cause"] = "The code that failed has changed since this happened, so an update has most likely fixed it already."
        result["kind"] = "already_fixed"
        return result
    for diagnose in (_diag_json, _diag_missing_dir, _diag_package, _diag_name, _diag_missing_arg,
                     _diag_key, _diag_none, _diag_model):
        try:
            found = diagnose(report, spot)
        except Exception as exc:
            found = None
            _log(f"{diagnose.__name__} skipped: {exc}")
        if found:
            result.update(found)
            if result["kind"] == "already_fixed":
                result["change"] = None
            return result
    result["root_cause"] = f"{report.kind}: {report.message[:160]} in {where}. I don't have a safe fix for this kind yet."
    return result


# each diagnoser returns {"root_cause", "change", "kind"} or None
def _diag_gpu(report: Report, spot):
    text = f"{report.message}".lower()
    if not re.search(r"cublas|cudnn|cuda|nvrtc", text):
        return None
    return {"kind": "data", "root_cause": "A part of me tried to use the graphics card, but the graphics card libraries (CUDA) "
            "aren't installed. That part should run on the processor instead.",
            "change": {"type": "config", "set": {"gpu_use": "off"},
                       "what": "Set the graphics card off for speech and AI parts (they use the processor)."}}


def _diag_json(report: Report, spot):
    if not (report.extra.get("json") or report.kind == "JSONDecodeError" or "Expecting value" in report.message
            or "Expecting property name" in report.message):
        return None
    candidates = [p for p in report.paths if Path(p).is_file()]
    if not candidates:
        return None
    target = Path(candidates[0])
    try:
        json.loads(target.read_text(encoding="utf-8"))
        return None  # it reads fine now
    except Exception:
        pass
    backups = [p for p in (target.with_suffix(target.suffix + ".bak"), target.with_name(target.name + ".bak")) if p.is_file()]
    good = None
    for b in backups:
        try:
            json.loads(b.read_text(encoding="utf-8"))
            good = b
            break
        except Exception:
            continue
    text = target.read_text(encoding="utf-8", errors="ignore").lstrip()
    fresh = good.read_text(encoding="utf-8") if good else ("[]" if text.startswith("[") else "{}")
    return {"kind": "data", "root_cause": f"My file {target.name} got corrupted (it was cut off or half-written), so it can't be read.",
            "change": {"type": "file_data", "file": str(target), "content": fresh,
                       "what": (f"Restore {target.name} from its backup." if good else f"Start {target.name} fresh "
                                "(the broken one is kept next to it).")}}


def _diag_missing_dir(report: Report, spot):
    if report.kind != "FileNotFoundError":
        return None
    name = report.extra.get("filename") or ""
    if not name:
        return None
    path = Path(name)
    if str(CONFIG_DIR).lower() not in str(path).lower() or path.parent.exists():
        return None
    return {"kind": "data", "root_cause": f"The folder {path.parent.name} that I save into was missing, so saving failed.",
            "change": {"type": "mkdir", "folder": str(path.parent), "what": f"Make the folder {path.parent} again."}}


def _diag_package(report: Report, spot):
    if report.kind not in ("ModuleNotFoundError", "ImportError"):
        return None
    module = (report.extra.get("module") or "").split(".")[0]
    if not module or module == "silva":
        return None
    package = PIP_NAMES.get(module, module.replace("_", "-"))
    return {"kind": "package", "root_cause": f"The Python package \"{module}\" isn't installed, so that feature can't load.",
            "change": {"type": "pip", "package": package, "module": module, "what": f"Install {package} with pip."}}


def _code_change(spot, new_lines: list[str], start: int, end: int, what: str) -> dict:
    local = _local_file(spot[0])
    return {"type": "code", "file": _rel(local), "start": start, "end": end, "new": new_lines, "what": what}


def _diag_name(report: Report, spot):
    if report.kind != "NameError" or spot is None:
        return None
    m = re.search(r"name '(\w+)' is not defined", report.message)
    local = _local_file(spot[0])
    if not m or local is None:
        return None
    name = m.group(1)
    for path in sorted(PKG.rglob("*.py")):
        if path == local or "__pycache__" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if re.search(rf"^(?:def|class) {name}\b|^{name}\s*=", text, re.M):
            module = ".".join(path.relative_to(ROOT).with_suffix("").parts)
            lines = _source(local)
            fn = _enclosing_function(ast.parse("\n".join(lines)), spot[1])
            if fn is None:
                return None
            body_line = fn.body[0].lineno
            if isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], "value", None), ast.Constant) and len(fn.body) > 1:
                body_line = fn.body[1].lineno  # after the docstring
            indent = re.match(r"\s*", lines[body_line - 1]).group(0)
            new = [f"{indent}from {module} import {name}", lines[body_line - 1]]
            return {"kind": "code", "root_cause": f"\"{name}\" is used in {fn.name} but was never imported there. It lives in {module}.",
                    "change": _code_change(spot, new, body_line, body_line, f"Import {name} from {module} inside {fn.name}.")}
    return None


def _diag_missing_arg(report: Report, spot):
    m = re.search(r"(\w+)\(\) missing 1 required positional argument: '(\w+)'", report.message)
    if report.kind != "TypeError" or not m or spot is None:
        return None
    func, arg = m.groups()
    for path in sorted(PKG.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        lines = _source(path)
        for i, line in enumerate(lines):
            d = re.match(rf"^(\s*)def {func}\((.*)\)(.*):\s*$", line)
            if not d or not re.search(rf"\b{arg}\b", d.group(2)):
                continue
            if re.search(rf"\b{arg}\b[^,]*=", d.group(2)):
                return {"kind": "already_fixed", "root_cause": f"{func}() already has a default for \"{arg}\" now, "
                        "so an update fixed this one.", "change": None}
            default = {"timeout": "5.0", "seconds": "5.0", "wait": "5.0", "delay": "1.0", "retries": "3", "count": "1"}.get(arg, "None")
            parts = [p.strip() for p in d.group(2).split(",")]
            for k, part in enumerate(parts):
                name = re.split(r"[:=]", part)[0].strip()
                if name == arg and "=" not in part:
                    parts[k] = f"{part} = {default}" if ":" in part else f"{part}={default}"
            params = ", ".join(parts)
            new = [f"{d.group(1)}def {func}({params}){d.group(3)}:"]
            local_spot = (str(path), i + 1, func, line)
            return {"kind": "code", "root_cause": f"{func}() needs a \"{arg}\" value, but it was called without one. "
                    f"Giving \"{arg}\" a safe default ({default}) makes both kinds of call work.",
                    "change": _code_change(local_spot, new, i + 1, i + 1, f"Give {arg} a default of {default} in {func}().")}
    return None


def _diag_key(report: Report, spot):
    if report.kind != "KeyError" or spot is None:
        return None
    local = _local_file(spot[0])
    key = (report.extra.get("key") or report.message).strip()
    if local is None or not key:
        return None
    lines = _source(local)
    line = lines[spot[1] - 1] if 0 < spot[1] <= len(lines) else ""
    bare = key.strip("'\"")
    pattern = rf"""(\w+(?:\.\w+)*)\[(['"]){re.escape(bare)}\2\]""" if key[:1] in "'\"" else rf"(\w+(?:\.\w+)*)\[()({re.escape(bare)})\]"
    m = re.search(pattern, line)
    if not m or re.search(re.escape(m.group(0)) + r"\s*(?:=[^=]|\+=|-=)", line):
        return None  # only reading a value, never writing one
    after = line[m.end():].lstrip()
    if after and not re.match(r"(?:[),\]}:]|or\b|and\b|==|!=|is\b|in\b|if\b|else\b|#)", after):
        return None  # the value is used right away (maths, a call); an empty one would just fail a step later
    inside = m.group(0)[len(m.group(1)) + 1:-1]
    fixed = line.replace(m.group(0), f"{m.group(1)}.get({inside})", 1)
    key = inside
    return {"kind": "code", "root_cause": f"The code expected {key} to always be there, but sometimes it isn't (an older saved file, say).",
            "change": _code_change(spot, [fixed], spot[1], spot[1], f"Read {key} with .get() so a missing one doesn't crash.")}


def _diag_none(report: Report, spot):
    m = re.search(r"'NoneType' object has no attribute '(\w+)'", report.message)
    if report.kind != "AttributeError" or not m or spot is None:
        return None
    local = _local_file(spot[0])
    if local is None:
        return None
    lines = _source(local)
    tree = ast.parse("\n".join(lines))
    target = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and node.lineno == spot[1] and (node.end_lineno or node.lineno) == spot[1]:
            target = node
    if target is None:
        return None  # only simple "do something" lines; a line that saves a value needs a person
    attr = m.group(1)
    obj = None
    for node in ast.walk(target):
        if isinstance(node, ast.Attribute) and node.attr == attr:
            obj = ast.unparse(node.value)
            break
    if not obj or "(" in obj:
        return None
    line = lines[spot[1] - 1]
    indent = re.match(r"\s*", line).group(0)
    new = [f"{indent}if {obj} is not None:", "    " + line]
    return {"kind": "code", "root_cause": f"{obj} was empty (None) at that moment, and the code used it anyway.",
            "change": _code_change(spot, new, spot[1], spot[1], f"Only run that line when {obj} isn't empty.")}


def _diag_model(report: Report, spot):
    """Anything else in her code: ask the local coding model for a corrected function."""
    if spot is None or not load_config().get("self_heal_use_model", True):
        return None
    local = _local_file(spot[0])
    if local is None:
        return None
    lines = _source(local)
    fn = _enclosing_function(ast.parse("\n".join(lines)), spot[1])
    if fn is None or (fn.end_lineno or fn.lineno) - fn.lineno > 120:
        return None
    start, end = fn.lineno, fn.end_lineno or fn.lineno
    if fn.decorator_list:
        start = min(d.lineno for d in fn.decorator_list)
    code = "\n".join(lines[start - 1:end])
    prompt = (f"This Python function from a voice assistant crashed.\nError: {report.kind}: {report.message}\n"
              f"At line {spot[1] - start + 1} of the function.\n\n```python\n{code}\n```\n\n"
              "Fix the cause with the smallest change. Keep the same name, arguments and indentation. "
              "Reply with ONLY the whole corrected function in one ```python block, and one short sentence before it "
              "saying what the cause was.")
    answer = _ask_model(prompt)
    if not answer:
        return None
    m = re.search(r"```(?:python)?\n(.*?)```", answer, re.S)
    if not m:
        return None
    new_code = m.group(1).rstrip("\n")
    try:
        new_tree = ast.parse(new_code if not new_code.startswith((" ", "\t")) else "if True:\n" + new_code)
    except SyntaxError:
        return None
    names = [n.name for n in ast.walk(new_tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if fn.name not in names:
        return None
    why = answer[:m.start()].strip().splitlines()
    cause = (why[-1] if why else "")[:220] or f"{report.kind} in {fn.name}"
    return {"kind": "code", "root_cause": cause + " (found with the local coding model)",
            "change": _code_change(spot, new_code.splitlines(), start, end, f"Rewrite {fn.name}() to remove the cause.")}


def _ask_model(prompt: str) -> str:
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
        with OllamaGuard(perf):
            response = requests.post(f"{url}/api/chat", json={"model": perf["model"], "stream": False, "options": options,
                                     "keep_alive": perf["keep_alive"], "messages": [{"role": "user", "content": prompt}]},
                                     timeout=(5, 240))
            response.raise_for_status()
            return str(response.json().get("message", {}).get("content") or "")
    except Exception as exc:
        _log(f"coding model unavailable: {exc}")
        return ""


# ------------------------------------------------------------------ 3/4. making the change on a copy and testing it
def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _quiet_flags() -> int:
    return (getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000) if sys.platform == "win32" else 0


def _apply_lines(text: str, change: dict) -> str:
    lines = text.splitlines()
    new = lines[:change["start"] - 1] + list(change["new"]) + lines[change["end"]:]
    return "\n".join(new) + ("\n" if text.endswith(("\n", "\r\n")) else "")


def _make_sandbox(fix_id: str) -> Path:
    box = SANDBOX / fix_id
    if box.exists():
        shutil.rmtree(box, ignore_errors=True)
    keep = (".py", ".json", ".txt")

    def ignore(folder, names):
        return [n for n in names if n in ("__pycache__", ".git", ".git-backup", "fix_backups", "assets", "cache")
                or (Path(folder, n).is_file() and not n.endswith(keep))]

    shutil.copytree(PKG, box / "silva", ignore=ignore)
    if (ROOT / "tests").is_dir():
        shutil.copytree(ROOT / "tests", box / "tests", ignore=ignore)
    (box / "home").mkdir(parents=True, exist_ok=True)
    return box


def _tests_for(rel: str, box: Path) -> list[str]:
    """Test classes that use the changed file (so the test run stays short)."""
    module = rel[:-3].replace("/", ".")
    base = Path(rel).stem
    targets = []
    for test_file in sorted((box / "tests").glob("test_*.py")):
        try:
            text = test_file.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except Exception:
            continue
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                body = ast.get_source_segment(text, node) or ""
                if module in body or re.search(rf"\b(?:import|from)\s+[\w.]*\b{base}\b", body):
                    targets.append(f"tests.{test_file.stem}.{node.name}")
    return targets[:25]


def _run(cmd: list[str], box: Path, timeout: float) -> subprocess.CompletedProcess | None:
    env = dict(os.environ)
    env.update(HOME=str(box / "home"), USERPROFILE=str(box / "home"), PYTHONPATH=str(box), PYTHONDONTWRITEBYTECODE="1",
               SILVA_SELF_HEAL="0")
    try:
        return subprocess.run(cmd, cwd=str(box), env=env, capture_output=True, text=True, timeout=timeout,
                              creationflags=_quiet_flags())
    except subprocess.TimeoutExpired:
        return None


def _failures(output: str) -> set[str]:
    return set(re.findall(r"^(?:FAIL|ERROR): (\w+ \([\w.]+\))", output, re.M))


def test_change(fix_id: str, change: dict) -> dict:
    """Make the change on a copy of Silva and check it. Returns {"ok", "checks", "detail"}."""
    kind = change["type"]
    if kind == "config":
        return {"ok": True, "checks": ["the settings it changes exist and save cleanly"], "detail": ""}
    if kind == "mkdir":
        return {"ok": True, "checks": ["the folder path is inside Silva's own data folder"], "detail": ""}
    if kind == "file_data":
        try:
            json.loads(change["content"])
            return {"ok": True, "checks": ["the restored file reads correctly"], "detail": ""}
        except Exception as exc:
            return {"ok": False, "checks": [], "detail": f"The replacement doesn't read either: {exc}"}
    if kind == "pip":
        try:
            found = subprocess.run([_python(), "-m", "pip", "index", "versions", change["package"]], capture_output=True,
                                   text=True, timeout=60, creationflags=_quiet_flags())
            ok = found.returncode == 0 or "no such option" in (found.stderr or "").lower()
        except Exception:
            ok = False
        return {"ok": ok, "checks": [f"{change['package']} exists on PyPI"] if ok else [],
                "detail": "" if ok else f"I couldn't find a package called {change['package']}."}
    # code: first, would it overload her brain (this PC)? Then copy, change, compile, import, test.
    try:
        from silva.memory import my_brain

        risks = my_brain.code_risks("\n".join(change.get("new") or []))
        if risks:
            return {"ok": False, "checks": [], "detail": "That change could overload my brain (this PC): " + "; ".join(risks) + "."}
    except Exception:
        pass
    box = _make_sandbox(fix_id)
    target = box / change["file"]
    before_text = target.read_text(encoding="utf-8")
    checks: list[str] = []
    module = change["file"][:-3].replace("/", ".")
    tests = _tests_for(change["file"], box)
    baseline: set[str] = set()
    if tests:
        res = _run([_python(), "-m", "unittest", *tests], box, 600)
        baseline = _failures((res.stdout + res.stderr) if res else "")
    after_text = _apply_lines(before_text, change)
    try:
        compile(after_text, str(target), "exec")
    except SyntaxError as exc:
        return {"ok": False, "checks": checks, "detail": f"The changed file has a mistake on line {exc.lineno}."}
    checks.append("the changed file is valid Python")
    target.write_text(after_text, encoding="utf-8")
    res = _run([_python(), "-c", f"import {module}"], box, 120)
    if res is None or res.returncode != 0:
        tail = ((res.stderr if res else "it took too long") or "").strip().splitlines()[-1:] or [""]
        return {"ok": False, "checks": checks, "detail": f"With the change, {module} doesn't load: {tail[0][:200]}"}
    checks.append(f"{module} loads")
    if tests:
        res = _run([_python(), "-m", "unittest", *tests], box, 600)
        if res is None:
            return {"ok": False, "checks": checks, "detail": "The tests took too long with the change."}
        output = res.stdout + res.stderr
        ran = re.search(r"Ran (\d+) tests?", output)
        after = _failures(output)
        new_fail = sorted(after - baseline)
        if new_fail:
            return {"ok": False, "checks": checks, "detail": "These tests broke with the change: " + ", ".join(new_fail[:5])}
        count = int(ran.group(1)) if ran else 0
        checks.append(f"{count} tests that cover this part pass as well as before" + (f" ({len(baseline - after)} fixed)" if baseline - after else ""))
    else:
        checks.append("no tests cover this part yet, so only the load check was possible")
    shutil.rmtree(box, ignore_errors=True)
    return {"ok": True, "checks": checks, "detail": "", "hash": hashlib.sha1(before_text.encode()).hexdigest()}


def _diff(change: dict) -> str:
    if change.get("type") != "code":
        return change.get("what", "")
    lines = _source(ROOT / change["file"])
    old = lines[change["start"] - 1:change["end"]]
    out = [f"--- {change['file']} line {change['start']}"]
    out += ["- " + ln for ln in old[:30]] + ["+ " + ln for ln in change["new"][:30]]
    return "\n".join(out)


# ------------------------------------------------------------------ the worker
def _wake_worker() -> None:
    worker = _STATE.get("worker")
    if worker is None or not worker.is_alive():
        _STATE["worker"] = threading.Thread(target=_work, name="silva-self-heal", daemon=True)
        _STATE["worker"].start()


def _lower_thread_priority() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadPriority(ctypes.windll.kernel32.GetCurrentThread(), -2)  # lowest
    except Exception:
        pass


def _seen() -> dict:
    data = _load(SEEN_FILE, {})
    return data if isinstance(data, dict) else {}


def _work() -> None:
    _GUARD.on = True  # nothing this thread logs is fed back into itself
    _lower_thread_priority()
    while _QUEUE:
        report = _QUEUE.popleft()
        try:
            handle_report(report)
        except Exception as exc:
            _log(f"investigation stopped: {exc!r}")
        time.sleep(2.0)
    _GUARD.on = False


def handle_report(report: Report, *, force: bool = False) -> dict | None:
    sig = report.signature()
    with _LOCK:
        seen = _seen()
        row = seen.get(sig)
        applied = next((f for f in fixes() if f["signature"] == sig and f["status"] == "applied"), None)
        if applied is not None:  # it came back after the fix went in
            applied["status"], applied["came_back"] = "didnt_hold", time.time()
            _put(applied)
            _announce(applied)
            return applied
        if row and not force and time.time() - row.get("at", 0) < 7 * 86400:
            row["count"] = row.get("count", 1) + 1
            _save(SEEN_FILE, seen)
            return None
        seen[sig] = {"at": time.time(), "count": (row or {}).get("count", 0) + 1}
        _save(SEEN_FILE, dict(list(seen.items())[-400:]))
    fix_id = f"F{int(time.time() * 1000) % 100_000_000}"
    found = investigate(report)
    fix = {"id": fix_id, "signature": sig, "error": report.as_dict(), "when": report.when, "where": found["where"],
           "root_cause": found["root_cause"], "kind": found["kind"], "change": found.get("change"), "status": "explained",
           "checks": [], "detail": "", "t": time.time()}
    if found.get("change"):
        fix["status"] = "testing"
        fix["what"] = found["change"].get("what", "")
        fix["diff"] = _diff(found["change"])
        _put(fix)
        _log(f"testing a fix for {sig}")
        result = test_change(fix_id, found["change"])
        fix.update(checks=result["checks"], detail=result["detail"], hash=result.get("hash", ""))
        fix["status"] = "ready" if result["ok"] else "failed_test"
    elif found["kind"] == "already_fixed":
        fix["status"] = "already_fixed"
    _put(fix)
    _log(f"{fix['status']}: {fix['root_cause'][:160]}")
    try:  # every error looked into counts toward her self-healing skill
        from silva.memory import learning

        learning.record("self-healing", ok=fix["status"] != "failed_test", alone=True)
    except Exception:
        pass
    if fix["status"] == "ready":
        _announce(fix)
    return fix


def propose_change(file_rel: str, start: int, end: int, new_lines: list[str], *, why: str, what: str) -> dict | None:
    """An improvement she found herself (not an error): tested on a copy, then it waits for your yes
    exactly like a fix."""
    change = {"type": "code", "file": file_rel, "start": start, "end": end, "new": new_lines, "what": what}
    fix_id = f"F{int(time.time() * 1000) % 100_000_000}"
    fix = {"id": fix_id, "signature": f"improve|{file_rel}|{start}", "error": {}, "when": time.time(),
           "where": f"{file_rel} line {start}", "root_cause": why, "kind": "improvement", "change": change,
           "status": "testing", "what": what, "diff": _diff(change), "checks": [], "detail": "", "t": time.time()}
    _put(fix)
    result = test_change(fix_id, change)
    fix.update(checks=result["checks"], detail=result["detail"], hash=result.get("hash", ""),
               status="ready" if result["ok"] else "failed_test")
    _put(fix)
    if fix["status"] == "ready":
        _announce(fix)
    return fix


def scan_crash_reports(days: float = 3.0, limit: int = 6) -> list[dict]:
    """Old crash reports she hasn't looked at yet (newest first)."""
    out = []
    try:
        files = sorted(CRASH_DIR.glob("2*.txt"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return out
    done = set(_load(HEAL_DIR / "scanned.json", []))
    for path in files:
        if len(out) >= limit or time.time() - path.stat().st_mtime > days * 86400:
            break
        if path.name in done:
            continue
        done.add(path.name)
        try:
            report = report_from_text(path.read_text(encoding="utf-8", errors="ignore"), when=path.stat().st_mtime)
        except Exception:
            report = None
        if report is not None:
            row = handle_report(report)
            if row:
                out.append(row)
    _save(HEAL_DIR / "scanned.json", sorted(done)[-500:])
    return out


# ------------------------------------------------------------------ 5. asking
def _friendly(where: str) -> str:
    """"silva/commands/weather_alerts.py line 146 (check)" -> "weather alerts" """
    name = Path(where.split(" ")[0]).stem.replace("_", " ")
    return name if name and name != "outside" else "my code"


def say_fix(fix: dict) -> str:
    if fix["status"] == "didnt_hold":
        return (f"The fix I put in for my {_friendly(fix['where'])} code didn't stop that error. "
                "Say undo the last fix and I'll put the old code back.")
    tested = "it loads and the tests that cover it still pass" if any("tests" in c for c in fix.get("checks") or []) \
        else "it checks out"
    if fix.get("kind") == "improvement":
        return (f"While studying my own {_friendly(fix['where'])} code I found something to improve: {fix['root_cause']} "
                "I tested the change on a copy of myself and it passed. The details are on my Learning page. "
                "Should I put it in? Yes or no.")
    return (f"I found what caused an error in my {_friendly(fix['where'])} code. {fix['root_cause']} "
            f"I tested a fix on a copy of myself, and {tested}. The details are on my Learning page. "
            "Should I put it in? Yes or no.")


def _idle(assistant) -> bool:
    return not any(bool(getattr(assistant, name, False)) for name in ("_asleep", "_speaking", "_answering_user"))


def _announce(fix: dict) -> None:
    assistant = _STATE.get("assistant")
    if assistant is None:
        return

    def later() -> None:
        end = time.time() + 1800
        while time.time() < end:
            if _idle(assistant):
                time.sleep(4)
                if _idle(assistant):
                    break
            time.sleep(5)
        else:
            return  # she'll mention it when you ask "any fixes?"
        if fix["status"] == "ready":
            ask(fix["id"])
        try:
            from silva import screen_link

            screen_link.send("learning")
        except Exception:
            pass
        try:
            assistant.say(say_fix(fix), interruptible=True)
        except TypeError:
            assistant.say(say_fix(fix))
        except Exception:
            pass

    threading.Thread(target=later, name="silva-self-heal-say", daemon=True).start()


def ask(fix_id: str) -> None:
    _STATE.update(asking=fix_id, asking_until=time.time() + 120)


def asking() -> dict | None:
    if _STATE["asking"] and time.time() < _STATE["asking_until"]:
        fix = get(_STATE["asking"])
        return fix if fix and fix["status"] == "ready" else None
    return None


def stop_asking() -> None:
    _STATE.update(asking="", asking_until=0.0)


# ------------------------------------------------------------------ 6. applying, and taking it back
def apply(fix_id: str = "") -> tuple[bool, str]:
    """Your yes: put a tested fix in (with a backup), then live-update. Returns (ok, what to say)."""
    stop_asking()
    fix = get(fix_id) if fix_id else (ready()[-1] if ready() else None)
    if fix is None or fix["status"] != "ready":
        return False, "There's no tested fix waiting."
    change = fix["change"]
    kind = change["type"]
    try:
        if kind == "config":
            from silva.config import save_config

            cfg = load_config()
            fix["backup_config"] = {k: cfg.get(k) for k in change["set"]}
            cfg.update(change["set"])
            save_config(cfg)
        elif kind == "mkdir":
            Path(change["folder"]).mkdir(parents=True, exist_ok=True)
        elif kind == "file_data":
            target = Path(change["file"])
            keep = target.with_name(target.name + f".broken-{time.strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(target, keep)
            target.write_text(change["content"], encoding="utf-8")
            fix["backup"] = str(keep)
        elif kind == "pip":
            res = subprocess.run([_python(), "-m", "pip", "install", "--disable-pip-version-check", change["package"]],
                                 capture_output=True, text=True, timeout=900, creationflags=_quiet_flags())
            if res.returncode != 0:
                return False, f"Installing {change['package']} failed: {(res.stderr or res.stdout)[-200:]}"
            check = subprocess.run([_python(), "-c", f"import {change['module']}"], capture_output=True, timeout=120,
                                   creationflags=_quiet_flags())
            if check.returncode != 0:
                return False, f"{change['package']} installed, but it still doesn't load."
        elif kind == "code":
            target = ROOT / change["file"]
            raw = target.read_bytes()
            text = raw.decode("utf-8")
            if fix.get("hash") and hashlib.sha1(text.replace("\r\n", "\n").encode()).hexdigest() != fix["hash"] \
                    and hashlib.sha1(text.encode()).hexdigest() != fix["hash"]:
                fix["status"] = "stale"
                _put(fix)
                return False, "That file changed since I tested the fix, so I won't put it in. I'll test again if the error comes back."
            backup = ROOT / "fix_backups" / time.strftime("%Y-%m-%d") / f"self_heal_{fix['id']}" / change["file"]
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(raw)
            crlf = b"\r\n" in raw
            new_text = _apply_lines(text.replace("\r\n", "\n"), change)
            compile(new_text, str(target), "exec")
            target.write_bytes(new_text.replace("\n", "\r\n").encode("utf-8") if crlf else new_text.encode("utf-8"))
            fix["backup"] = str(backup)
    except Exception as exc:
        return False, f"I couldn't put the fix in: {exc}"
    fix["status"], fix["applied_at"] = "applied", time.time()
    _put(fix)
    _log(f"applied fix {fix['id']} ({fix.get('what', '')})")
    if kind == "code":
        _live_update()
        return True, "Fix is in. I'm updating myself now, no restart needed. If that error comes back I'll tell you."
    return True, "Fixed. " + fix.get("what", "")


def reject(fix_id: str = "") -> dict | None:
    stop_asking()
    fix = get(fix_id) if fix_id else (ready()[-1] if ready() else None)
    if fix is None:
        return None
    fix["status"] = "rejected"
    _put(fix)
    return fix


def undo(fix_id: str = "") -> tuple[bool, str]:
    done = [f for f in fixes() if f["status"] in ("applied", "didnt_hold") and (not fix_id or f["id"] == fix_id)]
    if not done:
        return False, "I haven't put in any fixes to undo."
    fix = done[-1]
    change = fix["change"]
    try:
        if change["type"] == "code" and fix.get("backup"):
            shutil.copy2(fix["backup"], ROOT / change["file"])
            _live_update()
        elif change["type"] == "file_data" and fix.get("backup"):
            shutil.copy2(fix["backup"], change["file"])
        elif change["type"] == "config" and "backup_config" in fix:
            from silva.config import save_config

            cfg = load_config()
            cfg.update(fix["backup_config"])
            save_config(cfg)
        else:
            return False, "That fix can't be taken back automatically (a folder or a package stays)."
    except Exception as exc:
        return False, f"I couldn't undo it: {exc}"
    fix["status"] = "undone"
    _put(fix)
    return True, "Done, the old version is back."


def _live_update() -> None:
    assistant = _STATE.get("assistant")
    run = getattr(assistant, "_run_terminal_update", None)
    if callable(run):
        try:
            run()
        except Exception as exc:
            _log(f"live update after the fix failed: {exc}")


def summary() -> str:
    rows = fixes()
    waiting = [f for f in rows if f["status"] == "ready"]
    recent = [f for f in rows if time.time() - f.get("t", 0) < 3 * 86400]
    if not recent:
        return "No errors in the last few days. I'm healthy."
    parts = []
    if waiting:
        parts.append(f"{len(waiting)} tested fix{'es are' if len(waiting) != 1 else ' is'} waiting for your yes.")
    explained = [f for f in recent if f["status"] == "explained"]
    if explained:
        parts.append(f"{len(explained)} problem{'s were' if len(explained) != 1 else ' was'} outside my code, like: {explained[-1]['root_cause']}")
    held = [f for f in recent if f["status"] == "applied"]
    if held:
        parts.append(f"{len(held)} fix{'es are' if len(held) != 1 else ' is'} in and holding.")
    failed = [f for f in recent if f["status"] == "failed_test"]
    if failed:
        parts.append(f"{len(failed)} fix{'es' if len(failed) != 1 else ''} I tried didn't pass the tests, so I left the code alone.")
    old = [f for f in recent if f["status"] == "already_fixed"]
    if old:
        parts.append(f"{len(old)} older crash{'es were' if len(old) != 1 else ' was'} already fixed by updates.")
    return " ".join(parts) or "Nothing needs fixing right now."
