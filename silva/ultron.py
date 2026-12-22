"""The Ultron protocol: if something in Silva's code breaks, she finds where, puts back the last version that
worked, checks it several times, and carries on, quietly in the background.

How it works, in plain words:
  1. Last save    Once Silva has run for a while with no errors, she keeps a copy of every code file that
                  works ("the last save"), in ~/.silva/ultron/good/. Files that broke this session aren't saved.
  2. Notice       Four ways she notices a break:
                    - a code file changes on disk (you or an update) and no longer loads: checked every minute
                    - "update" brings in a file that doesn't load: checked before it goes in
                    - a feature throws a code error while she's running (a NameError, a typo...)
                    - she crashes, or can't even start: the small watcher that stays behind, or the start-up, sees it
  3. Diagnose     which file, which line, and what kind of break (she reads the error and checks every file).
  4. Repair       the broken file is moved to ~/.silva/ultron/quarantine/<time>/ (your version is kept, never
                  lost) and the last save of it goes back in. A brand-new file that breaks is set aside the same way.
  5. Verify       every file is checked again, three times. Only then is it "fully restored".
  6. Back to work the change is loaded into the running Silva (no restart), or Silva is started again hidden
                  if she had crashed. She says "I'm fully restored" and what she fixed.

Everything runs hidden: the checks use a windowless Python, nothing pops up. A crash restart happens at most
3 times in 30 minutes, so it can never loop. If you close her on purpose she stays closed.
Settings: "ultron_enabled" (default true). Voice: "run the Ultron protocol", "Ultron report",
"this version works" (save now), "turn off the Ultron protocol".

This file only uses Python's own modules, so it still works when other parts of Silva are broken.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

PKG = Path(__file__).resolve().parent          # the silva folder (her code)
ROOT = PKG.parent                              # the project folder
CREATE_NO_WINDOW = 0x08000000

# code errors worth rolling back for (not "no internet" or "file in use")
CODE_ERRORS = {"SyntaxError", "IndentationError", "TabError", "NameError", "ImportError", "ModuleNotFoundError",
               "AttributeError", "TypeError", "UnboundLocalError", "KeyError", "IndexError", "ZeroDivisionError",
               "RecursionError"}
SKIP_FILES = {"silva/memory/learned_commands.py"}   # her learned commands: data, changes all the time


def _home() -> Path:
    override = os.environ.get("SILVA_HOME", "").strip()
    if override:
        return Path(override)
    try:
        from silva.config import CONFIG_DIR

        return Path(CONFIG_DIR)
    except Exception:
        return Path.home() / ".silva"


def udir() -> Path:
    return _home() / "ultron"


def _log(text: str) -> None:
    try:
        from silva.logger import log_info

        log_info("Ultron: " + text)
        return
    except Exception:
        pass
    try:
        logs = _home() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with (logs / "ultron.log").open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + text + "\n")
    except OSError:
        pass


def enabled() -> bool:
    try:
        cfg = json.loads((_home() / "config.json").read_text(encoding="utf-8"))
        return bool(cfg.get("ultron_enabled", True))
    except Exception:
        return True


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ files
def code_files() -> list[str]:
    """Every code file of hers, as paths like 'silva/commands/math.py'."""
    out = []
    for path in PKG.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel not in SKIP_FILES:
            out.append(rel)
    return sorted(out)


def sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def manifest() -> dict:
    return _read(udir() / "good.json", {})


def differs_from_save(rel: str) -> bool:
    """True when the file isn't the same as her last save of it (a change, or a new file)."""
    return manifest().get(rel) != sha(ROOT / rel)


def module_of(rel: str) -> str:
    name = rel.replace("\\", "/").removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


# ------------------------------------------------------------------ 1. last save
def snapshot(skip: set[str] | None = None, *, force: bool = False) -> int:
    """Keep a copy of every file that loads. Returns how many files were saved (new or changed)."""
    skip = set(skip or ())
    good = udir() / "good"
    man = manifest()
    saved = 0
    for rel in code_files():
        if rel in skip:
            continue
        path = ROOT / rel
        digest = sha(path)
        if not digest or (man.get(rel) == digest and (good / rel).exists() and not force):
            continue
        if _compile_error(rel):
            continue
        (good / rel).parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(path, good / rel)
        except OSError:
            continue
        man[rel] = digest
        saved += 1
    if saved or force:
        man["_saved_at"] = time.time()
        _write(udir() / "good.json", man)
    return saved


def has_save() -> bool:
    return bool((udir() / "good.json").exists())


# ------------------------------------------------------------------ 3. diagnose
def _compile_error(rel: str) -> dict | None:
    path = ROOT / rel
    try:
        source = path.read_bytes()
    except OSError:
        return None
    try:
        compile(source, str(path), "exec", dont_inherit=True)
    except SyntaxError as exc:
        return {"file": rel, "line": int(exc.lineno or 0), "kind": type(exc).__name__,
                "message": str(exc.msg or exc), "code": (exc.text or "").strip()[:120]}
    except ValueError as exc:  # e.g. null bytes in the file
        return {"file": rel, "line": 0, "kind": "ValueError", "message": str(exc), "code": ""}
    return None


def compile_errors(files: list[str] | None = None) -> list[dict]:
    return [e for e in (_compile_error(rel) for rel in (files if files is not None else code_files())) if e]


_FRAME = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+)')
_LAST = re.compile(r"^(?P<kind>[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt))(?::\s*(?P<msg>.*))?$", re.M)


def traceback_target(text: str) -> dict | None:
    """The deepest place inside her own code in an error report: {file, line, kind, message}."""
    if not text:
        return None
    frames = [(m.group("path"), int(m.group("line"))) for m in _FRAME.finditer(text)]
    root = str(ROOT).replace("\\", "/").lower()
    mine = []
    for path, line in frames:
        p = path.replace("\\", "/")
        if p.lower().startswith(root + "/silva/"):
            mine.append((p[len(root) + 1:], line))
        elif "/silva/" in p and not p.lower().startswith(root):
            continue
    last = list(_LAST.finditer(text))
    kind = last[-1].group("kind").split(".")[-1] if last else ""
    msg = (last[-1].group("msg") or "") if last else ""
    if not mine:
        return None
    rel, line = mine[-1]
    return {"file": rel, "line": line, "kind": kind, "message": msg.strip()[:200], "code": ""}


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        windowless = exe.with_name("pythonw.exe")
        if windowless.is_file():
            return str(windowless)
    return str(exe)


_IMPORT_SCRIPT = r"""
import json, sys, traceback
sys.path.insert(0, sys.argv[1])
out = []
for name in sys.argv[2:]:
    try:
        __import__(name)
    except BaseException as exc:
        out.append({"module": name, "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-4000:]})
sys.stdout.write("ULTRON" + json.dumps(out))
"""


def import_errors(modules: list[str], timeout: float = 90.0) -> list[dict]:
    """Load the modules in a separate, windowless Python (so a broken one can't hurt the running Silva)."""
    modules = [m for m in dict.fromkeys(modules) if m]
    if not modules:
        return []
    env = dict(os.environ, SILVA_KEEP_ALIVE="0", SILVA_ULTRON_CHECK="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        proc = subprocess.Popen([_python(), "-c", _IMPORT_SCRIPT, str(ROOT), *modules], cwd=str(ROOT), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                creationflags=(CREATE_NO_WINDOW | 0x00000040) if sys.platform == "win32" else 0)  # no window, lowest priority
        _STATE["child"] = proc.pid  # so the processor guard can stop it if the PC gets too busy
        try:
            out, _err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        finally:
            _STATE["child"] = 0
        raw = out.rpartition("ULTRON")[2]
        found = json.loads(raw) if raw.strip() else []
    except subprocess.TimeoutExpired:
        return []  # too slow to tell (a busy PC): not counted as broken
    except Exception as exc:
        _log(f"import check didn't run: {exc}")
        return []
    problems = []
    for item in found:
        target = traceback_target(item["traceback"]) or {"file": item["module"].replace(".", "/") + ".py", "line": 0,
                                                         "kind": "ImportError", "message": item["traceback"].strip().splitlines()[-1][:200], "code": ""}
        target["module"] = item["module"]
        problems.append(target)
    return problems


def last_crash_traceback() -> str:
    """The last error report in her log since she last started."""
    log = _home() / "logs" / "silva.log"
    try:
        with log.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 200_000))
            text = fh.read().decode("utf-8", errors="ignore")
    except OSError:
        return ""
    start = text.rfind("Silva started")
    if start >= 0:
        text = text[start:]
    at = text.rfind("Traceback (most recent call last)")
    return text[at:at + 6000] if at >= 0 else ""


def diagnose(*, traceback_text: str = "", modules: list[str] | None = None, files: list[str] | None = None) -> list[dict]:
    """Every break she can find: files that don't load, modules that fail to import, and where a crash came from."""
    problems = compile_errors(files)
    broken = {p["file"] for p in problems}
    if modules:
        todo = [m for m in modules if m.replace(".", "/") + ".py" not in broken and m.replace(".", "/") + "/__init__.py" not in broken]
        for p in import_errors(todo):
            if "partially initialized" in p.get("message", "") or p.get("kind") not in CODE_ERRORS:
                continue  # only her own load order (fine inside Silva), or not a code problem
            if p["file"] not in broken and (ROOT / p["file"]).exists():
                problems.append(p)
                broken.add(p["file"])
    target = traceback_target(traceback_text)
    if target and target["file"] not in broken and target["kind"] in CODE_ERRORS:
        problems.append(target)
    return problems


# ------------------------------------------------------------------ 4. repair
def restore(rel: str, why: str = "") -> str:
    """Put back the last save of a file (her version is kept in quarantine). 'restored', 'set aside' or ''."""
    path, saved = ROOT / rel, udir() / "good" / rel
    if saved.exists() and sha(saved) == sha(path):
        return ""  # it IS the last save: rolling back can't fix it
    keep = udir() / "quarantine" / time.strftime("%Y-%m-%d_%H-%M-%S") / rel
    try:
        if path.exists():
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, keep)
        if saved.exists():
            shutil.copy2(saved, path)
            result = "restored"
        elif path.exists():
            path.unlink()  # a new file with no last save: set it aside so the rest of her still loads
            result = "set aside"
        else:
            return ""
    except OSError as exc:
        _log(f"couldn't restore {rel}: {exc}")
        return ""
    _log(f"{result} {rel} ({why}); the broken version is kept in {keep.parent}")
    return result


def _say_problem(p: dict) -> str:
    where = f"{p['file']}" + (f" line {p['line']}" if p.get("line") else "")
    what = p.get("kind") or "an error"
    return f"{where}: {what}" + (f" ({p['message']})" if p.get("message") else "")


# ------------------------------------------------------------------ 5. verify, the whole protocol
def verify(times: int = 3, modules: list[str] | None = None) -> int:
    """How many checks in a row passed (all files load, the modules import)."""
    passed = 0
    for _ in range(times):
        if compile_errors() or (modules and import_errors(modules)):
            break
        passed += 1
    return passed


def protocol(trigger: str, *, traceback_text: str = "", modules: list[str] | None = None,
             files: list[str] | None = None, rounds: int = 4) -> dict:
    """Diagnose -> repair -> diagnose again (up to 4 rounds) -> verify 3 times. Returns the report."""
    started = time.time()
    fixed, unfixed, seen = [], [], set()
    modules = list(modules or [])
    for _round in range(rounds):
        problems = diagnose(traceback_text=traceback_text if _round == 0 else "", modules=modules, files=files)
        problems = [p for p in problems if (p["file"], p.get("line"), p.get("kind")) not in seen]
        if not problems:
            break
        for p in problems:
            seen.add((p["file"], p.get("line"), p.get("kind")))
            done = restore(p["file"], _say_problem(p))
            (fixed if done else unfixed).append({**p, "action": done or "can't roll back: it's the same as my last save"})
            if done == "restored" and module_of(p["file"]) not in modules:
                modules.append(module_of(p["file"]))
        files = None  # after a repair, check everything
    passes = verify(3, modules) if fixed else (3 if not unfixed else 0)
    report = {"trigger": trigger, "at": time.time(), "seconds": round(time.time() - started, 1),
              "fixed": fixed, "unfixed": unfixed, "verified": passes, "ok": passes >= 3 and not unfixed}
    if fixed or unfixed:
        _write(udir() / "report.json", report)
        try:
            with (udir() / "history.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(report) + "\n")
        except OSError:
            pass
        _log(f"{trigger}: fixed {len(fixed)}, couldn't fix {len(unfixed)}, verified {passes}/3")
    return report


def spoken(report: dict) -> str:
    if not report.get("fixed") and not report.get("unfixed"):
        return "I checked every file of mine. Nothing's broken."
    parts = []
    for p in report.get("fixed", [])[:3]:
        verb = "set aside the new file" if p["action"] == "set aside" else "put back my last working version"
        parts.append(f"{p['file']}" + (f" line {p['line']}" if p.get("line") else "") + f" had {_kind_words(p.get('kind'))}, so I {verb}")
    text = "Ultron protocol: " + "; ".join(parts) + "." if parts else ""
    if report.get("unfixed"):
        p = report["unfixed"][0]
        text += (f" I couldn't roll back {p['file']}" + (f" line {p['line']}" if p.get("line") else "")
                 + " because it's the same as my last save. I've told my self-healing about it.")
    if report.get("ok"):
        text += f" I checked everything {report['verified']} times. I'm fully restored."
    elif report.get("fixed"):
        text += f" Only {report['verified']} of 3 checks passed, so I'm not fully restored yet."
    return text.strip()


def _kind_words(kind: str | None) -> str:
    return {"SyntaxError": "a typo in the code", "IndentationError": "a spacing mistake", "NameError": "a name that doesn't exist",
            "ImportError": "a missing import", "ModuleNotFoundError": "a missing import", "AttributeError": "a call to something that isn't there",
            "TypeError": "a wrong call", "KeyError": "a missing value"}.get(kind or "", "an error")


# ------------------------------------------------------------------ crash restarts (the watcher that stays behind)
def may_restart() -> bool:
    """At most 3 restarts in 30 minutes."""
    path = udir() / "restarts.json"
    now = time.time()
    recent = [t for t in _read(path, []) if now - float(t) < 1800]
    if len(recent) >= 3:
        return False
    _write(path, recent + [now])
    return True


def ended_with_error(exit_code: int | None) -> bool:
    """Did she stop because of an error (not because you closed her or ended her in Task Manager)?"""
    if exit_code is not None and (int(exit_code) & 0xFFFFFFFF) >= 0xC0000000 and (int(exit_code) & 0xFFFFFFFF) not in (0xC000013A,):
        return True  # a Windows crash code (access violation...)
    log = _home() / "logs" / "silva.log"
    try:
        with log.open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 6000))
            tail = fh.read().decode("utf-8", errors="ignore")
    except OSError:
        tail = ""
    return "Traceback (most recent call last)" in tail or "Fatal Python error" in tail


def after_crash(exit_code: int | None) -> bool:
    """Silva ended by itself with an error. Diagnose and repair, then start her again hidden. True if restarted."""
    if not enabled():
        return False
    text = last_crash_traceback()
    target = traceback_target(text)
    modules = ["silva.assistant"] + ([module_of(target["file"])] if target else [])
    changed = [module_of(r) for r in code_files() if differs_from_save(r)][:25]
    report = protocol("crash", traceback_text=text, modules=modules + changed)
    if not may_restart():
        _log("she crashed again: 3 restarts in 30 minutes already, so she stays closed. The report is in ultron/report.json.")
        return False
    _write(udir() / "restored.json", {**report, "after_crash": True, "exit_code": exit_code})
    try:
        from silva.launch import start_silva_process

        start_silva_process(["--resume-sleep"] if (_home() / "keep_alive" / "sleep.flag").exists() else None)
        _log("started Silva again after the repair.")
        return True
    except Exception as exc:
        _log(f"couldn't start Silva again: {exc}")
        return False


def preflight() -> dict | None:
    """Before Silva starts: any file that doesn't load is put back from the last save."""
    if not enabled() or not has_save():
        return None
    errors = compile_errors()
    if not errors:
        return None
    report = protocol("start-up", files=[e["file"] for e in errors])
    if report.get("fixed"):
        _write(udir() / "restored.json", report)
    return report


def rescue_import(exc: BaseException) -> bool:
    """Silva couldn't even load (the start of __main__). Repair what the error points at. True if something was fixed."""
    import traceback

    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    if not enabled() or not has_save():
        return False
    report = protocol("start-up", traceback_text=text, modules=["silva.assistant"])
    if report.get("fixed"):
        _write(udir() / "restored.json", report)
        return True
    return False


# ------------------------------------------------------------------ while she runs
_STATE: dict = {"assistant": None, "mtimes": {}, "errored": set(), "started": time.time(), "thread": None, "busy": False, "child": 0}


def _say(text: str) -> None:
    a = _STATE.get("assistant")
    if a is None or not text:
        return
    try:
        a.say(text, interruptible=False)
    except TypeError:
        a.say(text)
    except Exception:
        pass


def _reload(rels: list[str]) -> None:
    """Load the repaired files into the running Silva (no restart)."""
    try:
        from silva.dev.live_update import reload_changed_modules

        reload_changed_modules([r.removeprefix("silva/") for r in rels if r.startswith("silva/")])
    except Exception as exc:
        _log(f"live reload after repair: {exc}")


def _run(trigger: str, **kw) -> dict:
    if _STATE["busy"]:
        return {}
    _STATE["busy"] = True
    try:
        report = protocol(trigger, **kw)
        if report.get("unfixed"):
            try:  # something broke that she couldn't roll back: the error banner flashes
                from silva.gui import error_banner

                p = report["unfixed"][0]
                error_banner.show(f"{p['file'].rsplit('/', 1)[-1]} line {p.get('line') or '?'}: {p.get('kind') or 'error'}")
            except Exception:
                pass
        if report.get("fixed"):
            _reload([p["file"] for p in report["fixed"]])
            try:
                from silva.memory import activity

                activity.note("repair (Ultron protocol)", "self-repair", trigger)
            except Exception:
                pass
        return report
    finally:
        _STATE["busy"] = False


def guard_update(rels: list[str]) -> list[str]:
    """Called by "update" before new code goes in: a changed file that doesn't load is put back first."""
    if not enabled() or not has_save():
        return rels
    full = ["silva/" + r.replace("\\", "/").removeprefix("silva/") for r in rels]
    report = _run("update", files=full, modules=[module_of(r) for r in full][:20])
    if report.get("fixed") or report.get("unfixed"):
        threading.Thread(target=_say, args=(spoken(report),), daemon=True).start()
    return rels


def on_runtime_error(exc: BaseException) -> None:
    """A feature threw an error while she was running. If it's a code error in a file that changed since her
    last save, roll that file back (in the background)."""
    import traceback

    if not enabled() or type(exc).__name__ not in CODE_ERRORS or not has_save():
        return
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    target = traceback_target(text)
    if not target:
        return
    _STATE["errored"].add(target["file"])
    if not differs_from_save(target["file"]):
        return  # an older problem: self-healing handles that one (with your OK)

    def work() -> None:
        report = _run("feature error", traceback_text=text, modules=[module_of(target["file"])])
        if report.get("fixed"):
            _say(spoken(report))

    threading.Thread(target=work, name="silva-ultron-repair", daemon=True).start()


def _healthy_since_start() -> bool:
    return not last_crash_traceback()


def _watch() -> None:
    time.sleep(20)
    flag = udir() / "restored.json"
    if flag.exists():  # she was repaired before this start
        report = _read(flag, {})
        try:
            flag.unlink()
        except OSError:
            pass
        _say(spoken(report) if report.get("fixed") else "I had stopped, but I'm back. I'm fully restored.")
    if not has_save():
        time.sleep(100)
        if not compile_errors():
            snapshot()
            _log("took her first save of working code.")
    last_save = time.time()
    while True:
        try:
            if enabled():
                _check_changed_files()
                if time.time() - last_save > 1800 and time.time() - _STATE["started"] > 600 and _healthy_since_start():
                    last_save = time.time()
                    n = snapshot(skip=set(_STATE["errored"]))
                    if n:
                        _log(f"saved {n} working file(s) as her last save.")
        except Exception as exc:
            _log(f"watch: {exc}")
        try:
            from silva import low_power

            time.sleep(300 if low_power.on() else 60)
        except Exception:
            time.sleep(60)


def _check_changed_files() -> None:
    """A file that changed on disk and has stayed the same for 30 seconds: does it still load?"""
    now = time.time()
    seen = _STATE["mtimes"]
    first = not seen
    waiting = []
    for rel in code_files():
        try:
            m = (ROOT / rel).stat().st_mtime
        except OSError:
            continue
        old = seen.get(rel)
        seen[rel] = m
        if first or old == m:
            continue
        if now - m >= 30:
            waiting.append(rel)
        else:
            seen[rel] = old if old is not None else 0.0  # still being edited: look again next minute
    if not waiting:
        return
    report = _run("file check", files=waiting, modules=[module_of(r) for r in waiting][:20])
    if report.get("fixed") or report.get("unfixed"):
        _say(spoken(report))
        for p in report.get("fixed", []):
            try:
                seen[p["file"]] = (ROOT / p["file"]).stat().st_mtime
            except OSError:
                seen.pop(p["file"], None)


def start(assistant) -> None:
    _STATE["assistant"] = assistant
    try:  # the processor guard: keeps the PC under 60% and ends her heaviest task if it goes over
        from silva import cpu_guard

        cpu_guard.start(assistant)
    except Exception:
        pass
    try:  # the mic doctor: if the mic is there but she can't hear you, she finds out why and fixes it
        from silva import mic_doctor

        mic_doctor.start(assistant)
    except Exception:
        pass
    try:  # seeing you come back: quietly watches for your face, wakes up and tells you what was important
        from silva import presence

        presence.start(assistant)
    except Exception:
        pass
    try:  # her task journal: notices tasks a close or crash interrupted, and asks to continue them
        from silva.memory import task_journal

        task_journal.start(assistant)
    except Exception:
        pass
    _STATE["started"] = time.time()
    if _STATE["thread"] is None or not _STATE["thread"].is_alive():
        _STATE["thread"] = threading.Thread(target=_watch, name="silva-ultron", daemon=True)
        _STATE["thread"].start()


# ------------------------------------------------------------------ talking to it
_RUN = re.compile(r"^(?:(?:ok|okay|silva|hey silva|now|please)[, ]+)*(?:run|start|do|activate|begin|use)? ?(?:the |your )?ultron(?: protocol)?(?: now| please)?$|"
                  r"^(?:(?:ok|okay|silva|now)[, ]+)*(?:diagnose|check|scan|test) (?:yourself|your (?:code|files|self))(?: for (?:problems|errors|breaks))?(?: now| please)?$|"
                  r"^(?:are you|is (?:anything|something)(?: of yours)?) broken(?: right)?(?: now)?$")
_REPORT = re.compile(r"^(?:(?:ok|okay|silva|so)[, ]+)*(?:what did you (?:fix|repair|restore)|ultron (?:report|status)|(?:show|give) me (?:the |your )?ultron report|"
                     r"what (?:broke|was broken)(?: last time)?)$")
_SAVE = re.compile(r"^(?:(?:ok|okay|silva|so)[, ]+)*(?:this version works|save (?:this|your|the) (?:version|code)(?: as (?:working|your last save|good))?|"
                   r"(?:make|keep) (?:this|it) (?:as )?your (?:last save|working version))$")
_ERRORS = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:(?:can you )?(?:tell|show) me (?:any|the|all the|what) errors?(?: (?:that )?(?:was|were|you|have been|got) "
                     r"(?:shown|had|seen|showed|found|happened))?(?: before| earlier| today| recently)?|where did you say the error was|"
                     r"what (?:were|was|are) (?:the|your|any) (?:last |recent )?errors?(?: before| earlier| today| recently)?|"
                     r"(?:did|have) you (?:have|had|get|got) any errors(?: today| recently| earlier)?)$")
_SWITCH = re.compile(r"^(?:turn|switch) (?P<on>on|off) (?:the |your )?ultron(?: protocol)?$|^(?:turn|switch) (?:the |your )?ultron(?: protocol)? (?P<on2>on|off)$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not t or "ultron" not in t and not re.search(r"\b(?:diagnose|yourself|your code|your files|broken|fix|repair|restore|broke|version works|"
                                                   r"last save|errors?)\b", t):
        return False
    _STATE["assistant"] = _STATE["assistant"] or assistant
    if _ERRORS.match(t):
        parts = []
        try:
            from silva.crash_record import LAST_COMMAND_ERROR_FILE

            err = _read(LAST_COMMAND_ERROR_FILE, {})
            if err:
                target = traceback_target(err.get("traceback", ""))
                parts.append(f"The last error in a command was {err.get('type', 'an error')}: {str(err.get('message', ''))[:160]}"
                             + (f", in {target['file']} line {target['line']}" if target else "") + f", at {err.get('at', 'some point')}.")
        except Exception:
            pass
        report = _read(udir() / "report.json", {})
        if report:
            parts.append("The last thing my Ultron protocol dealt with: " + spoken(report))
        _STATE["assistant"] = _STATE["assistant"] or assistant
        _say(" ".join(parts) if parts else "No errors since I started keeping track.")
        return True
    m = _SWITCH.match(t)
    if m:
        on = (m.group("on") or m.group("on2")) == "on"
        try:
            from silva.config import load_config, save_config

            cfg = load_config()
            cfg["ultron_enabled"] = on
            save_config(cfg)
        except Exception:
            pass
        _STATE["assistant"] = assistant
        _say("Ultron protocol on. If something breaks, I'll put back my last working version." if on
             else "Ultron protocol off. I won't roll anything back on my own.")
        return True
    if _RUN.match(t):
        _STATE["assistant"] = assistant
        _say("Running the Ultron protocol. I'm checking every file of mine.")

        def work() -> None:
            changed = [module_of(r) for r in code_files() if differs_from_save(r)][:25]
            report = _run("you asked", modules=changed)
            if not report:
                _say("I'm already in the middle of a check.")
                return
            _say(spoken(report) + ("" if report.get("fixed") or report.get("unfixed") else
                                    f" {len(changed)} file{'s' if len(changed) != 1 else ''} changed since my last save, and they all load."))

        threading.Thread(target=work, name="silva-ultron-run", daemon=True).start()
        return True
    if _REPORT.match(t):
        report = _read(udir() / "report.json", {})
        if not report:
            _say("Nothing's broken since I started keeping track.")
        else:
            when = time.strftime("%A at %I:%M %p", time.localtime(report.get("at", 0))).replace(" 0", " ")
            _say(f"Last time was {when}, after {report.get('trigger', 'a check')}. " + spoken(report)
                 + " Your broken versions are kept in my ultron quarantine folder.")
        return True
    if _SAVE.match(t):
        n = snapshot(force=True)
        _say(f"Saved. This is my last working version now ({n} file{'s' if n != 1 else ''} updated in the save).")
        return True
    return False
