"""Keep the coding model from taking over the whole PC.

Ollama is a separate program, so Silva limits it from the outside while it
answers:
  - it may only use a few processor threads (2 of your 12 in "light" mode,
    about 17% of the processor; 4 in "balanced", about 33%)
  - it runs at low priority, so games and other apps always go first
  - Silva also asks for a smaller model, a shorter memory and a shorter
    answer in light mode, so the graphics card works in short bursts and
    frees its memory soon after

Setting in ~/.silva/config.json:
  "coding_performance": "light"     (default) about 10-20% of the processor
                        "balanced"  about a third, faster answers
                        "full"      no limits (the old behaviour)
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

from silva.config import load_config
from silva.logger import log_info

PROFILES = {
    # threads: processor threads the model may use; ctx: how much text it keeps in mind;
    # predict: longest answer; files/chars: how much of your code it reads per question.
    "light": {
        "threads": 2, "ctx": 8192, "predict": 900, "files": 2, "chars": 4000, "map_lines": 120,
        "keep_alive": "2m", "model_key": "coding_model_light", "model_default": "qwen2.5-coder:3b",
        "priority": "idle",
    },
    "balanced": {
        "threads": 4, "ctx": 12288, "predict": 1400, "files": 3, "chars": 6000, "map_lines": 250,
        "keep_alive": "10m", "model_key": "coding_model", "model_default": "qwen2.5-coder:7b",
        "priority": "below_normal",
    },
    "full": {
        "threads": 0, "ctx": 16384, "predict": -1, "files": 3, "chars": 6000, "map_lines": 450,
        "keep_alive": "15m", "model_key": "coding_model", "model_default": "qwen2.5-coder:7b",
        "priority": "normal",
    },
}

_PRIORITY = {"idle": 0x00000040, "below_normal": 0x00004000, "normal": 0x00000020}
_NAMES = ("ollama", "llama")


SAFE_MODEL = "qwen2.5-coder:3b"  # the smallest coding model; never switched to a bigger one
_SMALL_MODEL_RE = r"(?:^|[:\-_])(?:0\.5b|1\.5b|1b|3b)\b"


def performance() -> dict:
    """ALWAYS the light setting, to keep the PC safe.

    "coding_performance" in config.json and voice requests for balanced or full
    power are ignored on purpose. The model is always the small 3b one; a bigger
    model in "coding_model_light" is ignored too. If the small model isn't
    downloaded, Silva says how to get it instead of using a bigger one.
    """
    import re

    config = load_config()
    profile = dict(PROFILES["light"])
    profile["name"] = "light"
    chosen = str(config.get("coding_model_light") or "").strip()
    profile["model"] = chosen if chosen and re.search(_SMALL_MODEL_RE, chosen.lower()) else SAFE_MODEL
    profile["fallback_model"] = profile["model"]  # no switching up to a bigger model
    threads = int(config.get("coding_max_threads", 0) or 0)
    if 0 < threads < profile["threads"]:
        profile["threads"] = threads  # you can go lower, never higher
    return profile


def _ollama_pids() -> list[int]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids: list[int] = []
    for row in out.splitlines():
        parts = [p.strip('"') for p in row.split('","')]
        if len(parts) >= 2 and any(n in parts[0].lower() for n in _NAMES):
            try:
                pids.append(int(parts[1].strip('"')))
            except ValueError:
                continue
    return pids


def _core_mask(threads: int) -> int:
    """Use the LAST few processor threads, leaving the first ones for Windows and games."""
    total = os.cpu_count() or 1
    count = max(1, min(threads, total))
    mask = 0
    for index in range(total - count, total):
        mask |= 1 << index
    return mask


def limit_ollama(threads: int, priority: str) -> int:
    """Apply the limits to every Ollama process. Returns how many were limited."""
    if sys.platform != "win32" or (threads <= 0 and priority == "normal"):
        return 0
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    access = 0x0200 | 0x0400  # PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION
    done = 0
    for pid in _ollama_pids():
        handle = kernel32.OpenProcess(access, False, pid)
        if not handle:
            continue
        try:
            if priority in _PRIORITY:
                kernel32.SetPriorityClass(handle, _PRIORITY[priority])
            if threads > 0:
                kernel32.SetProcessAffinityMask(handle, _core_mask(threads))
            done += 1
        finally:
            kernel32.CloseHandle(handle)
    return done


ACTIVE: dict = {"n": 0}  # how many of her AI model jobs are running right now


class OllamaGuard:
    """Re-applies the limits while a question is being answered.

    Ollama starts a new helper process when it loads a model, so the limits
    are applied again every second until the answer is done.
    """

    def __init__(self, profile: dict):
        self.profile = profile
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._logged = False

    def _loop(self) -> None:
        while not self._stop.is_set():
            count = limit_ollama(int(self.profile["threads"]), str(self.profile["priority"]))
            if count and not self._logged:
                self._logged = True
                log_info(
                    f"Coding model limited ({self.profile['name']}): "
                    f"{self.profile['threads'] or 'all'} processor threads, {self.profile['priority']} priority."
                )
            self._stop.wait(1.0)

    def __enter__(self) -> "OllamaGuard":
        ACTIVE["n"] = ACTIVE.get("n", 0) + 1  # the processor guard knows the AI model is working for her
        if sys.platform == "win32" and self.profile["name"] != "full":
            self._thread = threading.Thread(target=self._loop, name="silva-ollama-guard", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        ACTIVE["n"] = max(0, ACTIVE.get("n", 0) - 1)
        self._stop.set()
        try:  # small graphics card share: let go of the card a minute after the job
            from silva.gpu_policy import release_soon

            release_soon()
        except Exception:
            pass
