"""The processor guard: in LOW POWER MODE ("turn on low power mode"), Silva keeps the whole PC under 60% processor
so nothing freezes. With low power mode off it only watches (so "how busy is the processor" still works) and never
ends anything.

Every 2 seconds she reads how busy the processor is, and how much of that is hers:
  her main program (hearing, voice, thinking), her eyes, her windows, a program she's running for you,
  the local AI model while she's using it, and the Ultron protocol's quick checks.
If the processor stays over the limit (60%, setting "cpu_limit_pct") for 6 seconds:
  - she pauses her background learning for 10 minutes, and
  - if one of HER tasks is using a real share of it, she ends that task (the heaviest one):
      the AI model job          -> its worker is stopped (Ollama starts a fresh one next time)
      her eyes                  -> turned off
      a program she's running   -> stopped
      an Ultron check           -> stopped
  - and tells you, once, what she stopped and why.
Your own programs and games are never touched. Her main program can't end itself, so when it's the heavy
one she pauses everything extra instead. After acting she waits 30 seconds before acting again.
Voice: "how busy is the processor", "what's your processor limit".
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_STATE: dict = {"thread": None, "assistant": None, "strikes": 0, "last_act": 0.0, "sys": 0.0, "shares": {},
                "times": {}, "sys_times": None, "ended": []}


def active() -> bool:
    """The 60% limit only applies in low power mode."""
    try:
        from silva import low_power

        return bool(low_power.on())
    except Exception:
        return False


def limit() -> float:
    try:
        from silva.config import load_config

        return max(30.0, min(95.0, float(load_config().get("cpu_limit_pct", 60))))
    except Exception:
        return 60.0


# ------------------------------------------------------------------ reading the processor
def _system_times():
    if os.name != "nt":
        try:
            with open("/proc/stat", encoding="utf-8") as fh:
                vals = [int(x) for x in fh.readline().split()[1:]]
            idle = vals[3] + vals[4]
            return idle, sum(vals)
        except Exception:
            return None
    import ctypes

    class FT(ctypes.Structure):
        _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]

    idle, kernel, user = FT(), FT(), FT()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return None
    v = [(t.hi << 32) | t.lo for t in (idle, kernel, user)]
    return v[0], v[1] + v[2]  # kernel time includes idle time on Windows


def system_busy() -> float:
    """Percent busy since the last reading."""
    now = _system_times()
    before = _STATE.get("sys_times")
    _STATE["sys_times"] = now
    if not now or not before:
        return _STATE.get("sys", 0.0)
    d_idle, d_total = now[0] - before[0], now[1] - before[1]
    value = 100.0 * (1 - d_idle / d_total) if d_total > 0 else 0.0
    _STATE["sys"] = max(0.0, min(100.0, value))
    return _STATE["sys"]


def _proc_seconds(pid: int) -> float | None:
    """Processor time a program has used so far (seconds), or None if it's gone."""
    try:
        import psutil

        t = psutil.Process(pid).cpu_times()
        return float(t.user + t.system)
    except ImportError:
        pass
    except Exception:
        return None
    if os.name != "nt":
        return None
    import ctypes

    class FT(ctypes.Structure):
        _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]

    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        c, e, kt, ut = FT(), FT(), FT(), FT()
        if not k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        return (((kt.hi << 32) | kt.lo) + ((ut.hi << 32) | ut.lo)) / 1e7
    finally:
        k32.CloseHandle(handle)


def share(pid: int, now: float) -> float:
    """Percent of the WHOLE processor (all threads) this program used since the last reading."""
    secs = _proc_seconds(pid)
    before = _STATE["times"].get(pid)
    if secs is None:
        _STATE["times"].pop(pid, None)
        return 0.0
    _STATE["times"][pid] = (secs, now)
    if not before or now <= before[1]:
        return 0.0
    return max(0.0, 100.0 * (secs - before[0]) / ((now - before[1]) * (os.cpu_count() or 1)))


# ------------------------------------------------------------------ what's hers
def _ollama_busy() -> bool:
    try:
        from silva.commands import ollama_limits

        return int(getattr(ollama_limits, "ACTIVE", {}).get("n", 0)) > 0
    except Exception:
        return False


def her_tasks() -> dict[str, list[int]]:
    """Her programs right now: name -> process ids. Her main program is "silva"."""
    tasks: dict[str, list[int]] = {"silva": [os.getpid()]}
    try:
        from silva.vision import eyes

        for name, path in (("eyes", eyes.PID_FILE), ("vision window", eyes.HUD_PID), ("mirror window", eyes.GLASS_PID)):
            pid = eyes._pid_from(path)
            if pid:
                tasks[name] = [pid]
    except Exception:
        pass
    try:
        from silva.memory import tasks as programs

        proc = programs._LIVE.get("proc")
        if proc is not None and proc.poll() is None:
            tasks["your program"] = [proc.pid]
    except Exception:
        pass
    try:
        from silva import ultron

        child = ultron._STATE.get("child")
        if child:
            tasks["Ultron check"] = [child]
    except Exception:
        pass
    if _ollama_busy():  # only while she's using the AI model: then its busy worker is hers
        try:
            from silva.commands.ollama_limits import _ollama_pids

            pids = [p for p in _ollama_pids() if p]
            if pids:
                tasks["AI model job"] = pids
        except Exception:
            pass
    return tasks


# ------------------------------------------------------------------ deciding
def decide(system: float, shares: dict[str, float], strikes: int, cap: float) -> tuple[int, str]:
    """(new strikes, task to end or "" or "pause"). Pure, so it can be tested."""
    strikes = strikes + 1 if system > cap else 0
    if strikes < 3:
        return strikes, ""
    endable = {k: v for k, v in shares.items() if k != "silva" and v >= 5.0}
    if endable:
        return 0, max(endable, key=endable.get)
    return 0, "pause"


def _pause_learning(minutes: float = 10.0) -> None:
    try:
        from silva.memory import skill_forge

        skill_forge._STATE["pause_until"] = max(float(skill_forge._STATE.get("pause_until", 0)), time.time() + 60 * minutes)
    except Exception:
        pass


def _end(name: str, pids: list[int]) -> bool:
    try:
        if name == "eyes":
            from silva.vision import eyes

            eyes.stop(remember=False)
            return True
        if name in ("vision window", "mirror window"):
            from silva.vision import eyes

            eyes._hide_one("visual" if name == "vision window" else "glass")
            return True
        if name == "your program":
            from silva.memory import tasks as programs

            proc = programs._LIVE.get("proc")
            if proc is not None:
                proc.terminate()
            return True
        if name == "AI model job":
            busiest = max(pids, key=lambda p: _STATE["shares_by_pid"].get(p, 0.0))
            _kill(busiest)
            threading.Thread(target=_restart_ollama_if_down, daemon=True).start()
            return True
        for pid in pids:
            _kill(pid)
        return True
    except Exception:
        return False


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/F"], capture_output=True, timeout=10, creationflags=NO_WINDOW)
    else:
        os.kill(int(pid), 9)


def _restart_ollama_if_down() -> None:
    """If the stopped worker was the whole AI model server, start it again (hidden) so it's ready next time."""
    time.sleep(5)
    try:
        import requests

        from silva.config import load_config

        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        requests.get(url + "/api/version", timeout=3)
        return
    except Exception:
        pass
    try:
        subprocess.Popen(["ollama", "serve"], creationflags=NO_WINDOW | 0x00000008, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except Exception:
        pass


def _tell(text: str) -> None:
    try:
        from silva.logger import log_info

        log_info("Processor guard: " + text)
    except Exception:
        pass
    a = _STATE.get("assistant")
    if a is None or getattr(a, "_asleep", False):
        return
    try:
        a.say(text, interruptible=True)
    except Exception:
        pass


_WORDS = {"AI model job": "my AI model job", "eyes": "my eyes", "vision window": "my vision window", "mirror window": "the mirror",
          "your program": "the program I was running for you", "Ultron check": "an Ultron check"}


def step() -> str:
    """One look (every 2 seconds). Returns what it did, for tests and the log."""
    now = time.time()
    system = system_busy()
    tasks = her_tasks()
    shares, by_pid = {}, {}
    for name, pids in tasks.items():
        total = 0.0
        for pid in pids:
            s = share(pid, now)
            by_pid[pid] = s
            total += s
        shares[name] = total
    _STATE.update(shares=shares, shares_by_pid=by_pid)
    if not active():  # low power mode off: just watching, no limit
        _STATE["strikes"] = 0
        return ""
    if now - _STATE["last_act"] < 30:
        return ""
    cap = limit()
    _STATE["strikes"], action = decide(system, shares, _STATE["strikes"], cap)
    if not action:
        return ""
    _STATE["last_act"] = now
    _pause_learning()
    if action == "pause":
        mine = shares.get("silva", 0.0)
        msg = (f"the processor was at {system:.0f}% for a few seconds" + (f" ({mine:.0f}% of it mine)" if mine >= 5 else ", mostly from your programs")
               + ", so I paused my background learning for 10 minutes.")
        try:
            from silva.logger import log_info

            log_info("Processor guard: " + msg)
        except Exception:
            pass
        return "pause"
    if _end(action, tasks.get(action, [])):
        _STATE["ended"] = (_STATE["ended"] + [{"task": action, "cpu": round(system), "t": now}])[-20:]
        _tell(f"The processor hit {system:.0f}%, so I stopped {_WORDS.get(action, 'my ' + action)} to keep your PC smooth. "
              "I also paused my background learning for 10 minutes.")
    return action


def _loop() -> None:
    system_busy()
    while True:
        time.sleep(2.0)
        try:
            step()
        except Exception:
            pass


def start(assistant=None) -> None:
    if assistant is not None:
        _STATE["assistant"] = assistant
    t = _STATE.get("thread")
    if t is None or not t.is_alive():
        _STATE["thread"] = threading.Thread(target=_loop, name="silva-cpu-guard", daemon=True)
        _STATE["thread"].start()


_ASK = re.compile(r"^(?:(?:ok|okay|so|silva)[, ]+)*(?:how busy is (?:the|my|your) (?:processor|cpu)|what(?:'s| is) (?:the|your) (?:processor|cpu) (?:limit|usage|at)|"
                  r"what(?:'s| is) using (?:the|my) (?:processor|cpu)|what did you (?:stop|end|kill))(?: right now| now)?$")


def handle(assistant, text: str) -> bool:
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not _ASK.match(t):
        return False
    start(assistant)
    shares = _STATE.get("shares") or {}
    mine = sum(shares.values())
    parts = [f"The processor is at {_STATE.get('sys', 0):.0f}%"
             + (f", and I keep it under {limit():.0f}% because low power mode is on." if active() else
                f". Low power mode is off, so I'm not holding it under {limit():.0f}%; say turn on low power mode if you want that.")]
    if shares:
        parts.append(f"About {mine:.0f}% of it is mine" + (": " + ", ".join(f"{k} {v:.0f}%" for k, v in sorted(shares.items(), key=lambda kv: -kv[1]) if v >= 1)
                                                         if mine >= 1 else "") + ".")
    ended = _STATE.get("ended") or []
    if ended:
        e = ended[-1]
        parts.append(f"The last thing I stopped was {_WORDS.get(e['task'], e['task'])}, when the processor hit {e['cpu']}%.")
    assistant.say(" ".join(parts))
    return True
