"""Say "test it" after Silva places a feature: a quick, light check before you update.

It runs in a separate small program, at Windows' lowest priority, on one CPU core,
with no graphics card work, and stops after 90 seconds at most. It uses a throwaway
settings folder, so it can't touch your real Silva data. It:
  1. checks every changed file for typing mistakes
  2. loads (imports) each changed file, the way an update would
  3. sends a test "hello" through the chat system
Nothing is loaded into the running Silva. Say update when you're happy.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from silva.logger import log_info

_SCRIPT = r"""
import importlib, json, py_compile, sys, traceback
results = []
for path, module in json.loads(sys.argv[1]):
    try:
        py_compile.compile(path, doraise=True)
    except py_compile.PyCompileError as exc:
        results.append({"file": path, "ok": False, "stage": "typing", "error": str(exc.msg if hasattr(exc, "msg") else exc)[-400:]})
        continue
    try:
        import ast
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
        names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            results.append({"file": path, "ok": False, "stage": "checking", "error": "defined twice (the second copy replaces the first): " + ", ".join(twice)})
            continue
    except Exception:
        pass
    if module:
        try:
            importlib.import_module(module)
        except BaseException as exc:
            tb = traceback.extract_tb(exc.__traceback__)
            where = f"{tb[-1].filename}, line {tb[-1].lineno}" if tb else ""
            results.append({"file": path, "ok": False, "stage": "loading", "error": f"{type(exc).__name__}: {exc}", "where": where})
            continue
    results.append({"file": path, "ok": True})
try:
    from silva.conversation.context import ConversationContext
    from silva.conversation.engine import try_conversation_with_context
    reply = try_conversation_with_context("hello", ConversationContext())
    results.append({"file": "chat test", "ok": isinstance(reply, tuple), "stage": "chat", "error": "" if isinstance(reply, tuple) else "chat returned nothing"})
except BaseException as exc:
    results.append({"file": "chat test", "ok": False, "stage": "chat", "error": f"{type(exc).__name__}: {exc}"})
print("RESULTS::" + json.dumps(results))
"""


def _modules(files: list[str], root: Path) -> list[tuple[str, str]]:
    pairs = []
    for name in files:
        path = Path(name)
        module = ""
        try:
            rel = path.resolve().relative_to(root.resolve())
            if path.suffix == ".py" and rel.parts and rel.parts[0] == "silva":
                module = ".".join(rel.with_suffix("").parts)
                if module.endswith(".__init__"):
                    module = module[: -len(".__init__")]
        except ValueError:
            pass
        if path.suffix == ".py":
            pairs.append((str(path), module))
    return pairs


def _limit(proc: subprocess.Popen) -> None:
    """One core only (priority is already the lowest)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        handle = int(getattr(proc, "_handle", 0) or 0)
        if handle:
            ctypes.windll.kernel32.SetProcessAffinityMask(handle, 1)
    except Exception:
        pass


def sandbox_check(files: list[str], timeout: float = 90.0) -> tuple[bool, list[dict], str]:
    """Run the light check on these files in a separate, lowest-priority program.
    Returns (finished, results, note). Used by "test it" and silently before every update."""
    root = Path(__file__).resolve().parents[2]
    pairs = _modules(files, root)
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000040 | getattr(subprocess, "CREATE_NO_WINDOW", 0)  # lowest priority, no window
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, SILVA_HOME=home, SILVA_TEST_MODE="1", CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
        try:
            proc = subprocess.Popen(
                [sys.executable.replace("pythonw.exe", "python.exe"), "-c", _SCRIPT, json.dumps(pairs)],
                cwd=str(root), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, creationflags=flags,
            )
            _limit(proc)
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            return False, [], "timeout"
        except OSError as exc:
            return False, [], f"could not start: {exc}"
    line = next((l for l in (out or "").splitlines() if l.startswith("RESULTS::")), "")
    if not line:
        return False, [], (err or "")[-500:]
    return True, json.loads(line[len("RESULTS::"):]), ""


def run_light_test(assistant, say) -> None:
    last = getattr(assistant, "_last_placed", None) or {}
    files = list((last.get("originals") or {}).keys())
    if not files:
        say(assistant, "There's nothing new to test yet. Ask me to place a feature first.")
        return
    root = Path(__file__).resolve().parents[2]
    pairs = _modules(files, root)
    say(assistant, "Testing it now, quietly and lightly. This takes a few seconds.")

    def work() -> None:
        flags = 0
        if sys.platform == "win32":
            flags = 0x00000040 | getattr(subprocess, "CREATE_NO_WINDOW", 0)  # lowest priority, no window
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, SILVA_HOME=home, SILVA_TEST_MODE="1", CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
            try:
                proc = subprocess.Popen(
                    [sys.executable.replace("pythonw.exe", "python.exe"), "-c", _SCRIPT, json.dumps(pairs)],
                    cwd=str(root), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, creationflags=flags,
                )
                _limit(proc)
                out, err = proc.communicate(timeout=90)
            except subprocess.TimeoutExpired:
                proc.kill()
                say(assistant, "The test took too long, so I stopped it. The new code may wait for something forever. Say remove that change if you want it gone.")
                return
            except OSError as exc:
                say(assistant, f"I couldn't start the test: {exc}")
                return
        marker = "RESULTS::"
        line = next((l for l in (out or "").splitlines() if l.startswith(marker)), "")
        if not line:
            log_info(f"Feature test output: {(err or '')[-500:]}")
            say(assistant, "The test didn't finish properly. Say show me any errors to see why.")
            return
        results = json.loads(line[len(marker):])
        bad = [r for r in results if not r.get("ok")]
        print("\n--- Feature test ---", flush=True)
        for r in results:
            print(f"  {'OK  ' if r.get('ok') else 'FAIL'} {Path(r['file']).name}" + ("" if r.get("ok") else f": {r.get('error')} {r.get('where', '')}"), flush=True)
        print("--------------------\n", flush=True)
        if not bad:
            say(assistant, f"The test passed: {len(results) - 1} changed file{'s' if len(results) != 2 else ''} loaded fine and chatting still works. Say update when you want it live.")
        else:
            first = bad[0]
            say(
                assistant,
                f"The test found a problem in {Path(first['file']).name} while {first.get('stage')}: {first.get('error')}. "
                "Say remove that change to undo it, or ask me how to fix it.",
            )

    threading.Thread(target=work, name="silva-feature-test", daemon=True).start()
