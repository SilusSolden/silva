"""How much Silva may use the graphics card (one setting for all of Silva).

Setting "gpu_use" in config:
  "off" (default)  nothing of Silva's runs on the graphics card. The local AI model (coding help,
                   harder math, video learning, live vision, project plans) runs on the processor
                   with a few threads instead, and any model already sitting in graphics memory is
                   let go. Hearing (Whisper) and her voice (Kokoro) stay on the processor.
                   The picture generator, which needs the graphics card, asks you to allow it first.
  "small"          a tiny share: only when the processor is 60% busy or more, part of the local AI model's
                   job moves to the graphics card, at most about 1.2 GB of its 12 GB (10%). Never when the card
                   is already over 85% busy, over 80 degrees, or short on free memory. The model lets go of the
                   card a minute after the job. Hearing, her voice and the picture generator stay off the card.
  "on"             the local AI model may use the graphics card for short jobs, but never while a
                   game or anything else is full screen (it falls back to the processor then).
Say "stop using the graphics card" / "use a little of the graphics card" / "you can use the graphics card",
or "what's using the graphics card".
"""

from __future__ import annotations

import json
import os
import sys
import threading

from silva.config import CONFIG_DIR, load_config
from silva.logger import log_info

SCREEN_FILE = CONFIG_DIR / "silva_screen.json"


def mode() -> str:
    value = str(load_config().get("gpu_use", "off") or "off").strip().lower()
    if value in ("on", "yes", "true", "allowed", "full", "light"):
        return "on"
    return "small" if value in ("small", "little", "tiny", "share") else "off"


def set_mode(value: str) -> None:
    from silva.config import save_config

    config = load_config()
    config["gpu_use"] = value if value in ("on", "small") else "off"
    save_config(config)
    if config["gpu_use"] != "on":
        release_gpu_models()


def _silva_pids() -> set[int]:
    pids = {os.getpid()}
    try:
        pids.add(int(json.loads(SCREEN_FILE.read_text(encoding="utf-8")).get("pid") or 0))
    except (OSError, ValueError, TypeError):
        pass
    return pids


def fullscreen_app_running() -> bool:
    """A game (or a full-screen video) is in front, and it isn't Silva's own window."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        from silva.gui.background_mode import _foreground_root, window_is_fullscreen

        hwnd = _foreground_root()
        if not hwnd:
            return False
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if int(pid.value) in _silva_pids():
            return False
        return bool(window_is_fullscreen(hwnd))
    except Exception:
        return False


def _looks_like_a_game(hwnd: int) -> bool:
    """A real fullscreen game/video, not just a maximised window you clicked (on a monitor with no
    taskbar a maximised browser covers the whole screen too). Games have no title bar and aren't
    "maximised" in the Windows sense."""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if user32.IsZoomed(wintypes.HWND(hwnd)):
            return False  # a normal window that's maximised
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -16)  # GWL_STYLE
        return not (style & 0x00C00000)  # WS_CAPTION: has a title bar, so it isn't a game
    except Exception:
        return True


def game_in_front() -> bool:
    """For Silva's screen and eyes: hold still only for a real fullscreen game or video."""
    if not fullscreen_app_running():
        return False
    try:
        from silva.gui.background_mode import _foreground_root

        return _looks_like_a_game(_foreground_root())
    except Exception:
        return False


def gpu_allowed() -> bool:
    return mode() == "on" and not fullscreen_app_running()


_CACHE: dict = {"cpu": (0.0, 0.0), "gpu": (0.0, {}), "layers": {}, "said": 0.0}
_LOCAL = threading.local()


class background:
    """with gpu_policy.background(): ... -> her own background work (learning, studying pictures, reading her
    code). Its AI model part goes to the small graphics card share whenever the card is fine, so the
    processor stays free; otherwise it runs on 2 processor threads."""

    def __enter__(self):
        self._was = getattr(_LOCAL, "background", False)
        _LOCAL.background = True
        return self

    def __exit__(self, *exc) -> None:
        _LOCAL.background = self._was


def mark_background_thread() -> None:
    """The calling thread only ever does background work."""
    _LOCAL.background = True


def in_background() -> bool:
    return bool(getattr(_LOCAL, "background", False))


def cpu_busy() -> float:
    """How busy the processor is (percent), checked at most every 5 seconds."""
    import time

    at, value = _CACHE["cpu"]
    if time.time() - at < 5:
        return value
    value = 0.0
    try:
        import psutil

        value = float(psutil.cpu_percent(interval=0.3))
    except Exception:
        try:
            from silva.memory.brain_check import _cpu_busy

            value = float(_cpu_busy(0.3))
        except Exception:
            value = 0.0
    _CACHE["cpu"] = (time.time(), value)
    return value


def gpu_state() -> dict:
    """The card right now: busy %, temperature, free memory (GB). {} if it can't be read. Every 10 seconds at most."""
    import time

    at, value = _CACHE["gpu"]
    if time.time() - at < 10:
        return value
    value = {}
    try:
        import shutil
        import subprocess

        exe = shutil.which("nvidia-smi")
        if exe:
            out = subprocess.run([exe, "--query-gpu=utilization.gpu,temperature.gpu,memory.used,memory.total",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                                 creationflags=0x08000000 if os.name == "nt" else 0).stdout.strip().splitlines()
            if out:
                busy, temp, used, total = [float(x) for x in out[0].split(",")[:4]]
                value = {"busy": busy, "temp": temp, "free_gb": (total - used) / 1024, "total_gb": total / 1024}
    except Exception:
        value = {}
    _CACHE["gpu"] = (time.time(), value)
    return value


def small_budget_gb() -> float:
    """At most 10% of the card's memory (about 1.2 GB on a 12 GB card)."""
    try:
        return max(0.3, float(load_config().get("gpu_small_vram_gb", 1.2)))
    except (TypeError, ValueError):
        return 1.2


def small_share_ok(background_job: bool = False) -> tuple[bool, str]:
    """Small mode: may part of a job go to the card right now? Background work may use it any time the card
    is fine (but never during a fullscreen game); jobs you ask for only when the processor is 60%+ busy."""
    cpu = cpu_busy()
    trigger = float(load_config().get("gpu_small_cpu_trigger", 60) or 60)
    if background_job:
        if game_in_front():
            return False, "a game is in front"
    elif cpu < trigger:
        return False, f"the processor is only {cpu:.0f}% busy"
    g = gpu_state()
    if not g:
        return False, "I can't read the graphics card"
    if g["busy"] >= 85:
        return False, f"the card is already {g['busy']:.0f}% busy"
    if g["temp"] >= 80:
        return False, f"the card is {g['temp']:.0f} degrees"
    if g["free_gb"] < small_budget_gb() + 1.0:
        return False, f"the card only has {g['free_gb']:.1f} GB free"
    return True, ("it's background work, so the processor stays free" if background_job else f"the processor is {cpu:.0f}% busy")


def layers_for(model: str = "") -> int:
    """How many of the model's layers fit in the small budget (the rest stays on the processor)."""
    budget = small_budget_gb()
    if not model:
        return 8  # unknown model: 8 layers is about 1 GB or less for models up to 8B
    cached = _CACHE["layers"].get(model)
    if cached is not None:
        return cached
    layers = 8
    try:
        import requests

        tags = requests.get(f"{_ollama_url()}/api/tags", timeout=3).json().get("models") or []
        size = next((float(t.get("size") or 0) for t in tags if t.get("name") == model or t.get("model") == model
                     or str(t.get("name", "")).split(":")[0] == model.split(":")[0]), 0.0) / 1e9
        info = requests.post(f"{_ollama_url()}/api/show", json={"model": model}, timeout=5).json().get("model_info") or {}
        blocks = int(next((v for k, v in info.items() if k.endswith(".block_count")), 0) or 0)
        if size > 0 and blocks > 0:
            layers = max(0, min(blocks, int(blocks * budget / (size * 1.15))))  # 15% extra for the working memory
    except Exception:
        layers = 8
    _CACHE["layers"][model] = layers
    return layers


def ollama_options(options: dict | None = None, model: str = "") -> dict:
    """Add to any local-model request's "options": keeps the model off the graphics card unless allowed
    (or, in small mode, puts a small part of it there while the processor is busy)."""
    options = dict(options or {})
    current = mode()
    bg = in_background()
    if current == "small":
        ok, why = small_share_ok(bg)
        if ok:
            options["num_gpu"] = layers_for(model)
            if not options.get("num_thread"):
                options["num_thread"] = 2 if bg else 3
            _note_share(model, options["num_gpu"], why)
            return options
    if not gpu_allowed():
        options["num_gpu"] = 0  # 0 layers on the graphics card = processor only
        if bg:
            options["num_thread"] = min(int(options.get("num_thread") or 2), 2)  # background work: 2 threads at most
        elif not options.get("num_thread"):
            options["num_thread"] = 3  # half of your 6 cores at most, the rest stays free
    return options


def _note_share(model: str, layers: int, why: str) -> None:
    import time

    if time.time() - _CACHE["said"] > 60:
        _CACHE["said"] = time.time()
        log_info(f"Graphics card (small share): {layers} layer(s) of {model or 'the local model'} on the card, about "
                 f"{small_budget_gb():.1f} GB at most, because {why}.")
    _CACHE["used_at"] = time.time()


def release_soon(delay: float = 60.0) -> None:
    """Small mode: a minute after a job, the model lets go of the card."""
    if mode() != "small":
        return
    import time

    def later() -> None:
        time.sleep(delay)
        if time.time() - _CACHE.get("used_at", 0.0) >= delay - 1:
            release_gpu_models()

    threading.Thread(target=later, name="silva-gpu-release-soon", daemon=True).start()


def ollama_payload(payload: dict) -> dict:
    payload = dict(payload)
    payload["options"] = ollama_options(payload.get("options"), str(payload.get("model") or ""))
    return payload


def _ollama_url() -> str:
    return str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")


def gpu_models() -> list[tuple[str, int]]:
    """Models Ollama is holding in graphics memory right now: (name, bytes)."""
    try:
        import requests

        reply = requests.get(f"{_ollama_url()}/api/ps", timeout=2)
        reply.raise_for_status()
        rows = reply.json().get("models") or []
    except Exception:
        return []
    return [(str(r.get("name") or r.get("model")), int(r.get("size_vram") or 0)) for r in rows if int(r.get("size_vram") or 0) > 0]


def release_gpu_models() -> list[str]:
    """Ask Ollama to let go of any model sitting in graphics memory (it reloads on the processor when next used)."""
    freed = []
    try:
        import requests
    except Exception:
        return freed
    for name, _size in gpu_models():
        try:
            requests.post(f"{_ollama_url()}/api/generate", json={"model": name, "keep_alive": 0}, timeout=5)
            freed.append(name)
        except Exception:
            pass
    if freed:
        log_info("Let go of graphics memory held by: " + ", ".join(freed))
    return freed


def release_in_background() -> None:
    if mode() == "off":
        threading.Thread(target=release_gpu_models, name="silva-gpu-release", daemon=True).start()


def report() -> str:
    """Plain words for "what's using the graphics card"."""
    held = gpu_models()
    words = {"on": "allowed for short jobs, never during games.",
             "small": f"a small share: only when the processor is {load_config().get('gpu_small_cpu_trigger', 60)}% busy or more, "
                      f"and at most about {small_budget_gb():.1f} GB of the card. Hearing, my voice and pictures stay off it.",
             "off": "off: everything of mine runs on the processor."}
    parts = ["Graphics card use is " + words[mode()]]
    if held:
        parts.append("Right now the local model holds " + ", ".join(f"{n} ({s / 1e9:.1f} GB)" for n, s in held) + " in graphics memory.")
    else:
        parts.append("Nothing of mine is in graphics memory right now.")
    try:
        whisper = str(load_config().get("stt_offline_device", "cpu") or "cpu").lower()
        if whisper in ("cuda", "auto") and mode() != "on":
            parts.append("Hearing is kept on the processor too.")
    except Exception:
        pass
    return " ".join(parts)
