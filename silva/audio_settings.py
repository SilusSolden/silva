"""Your chosen mic, speakers, mic gain and voice volume (set in the audio panel, by voice or
typing). Saved in config.json and used at every startup until you change them:

  "audio_input_device":  ""     exact device name; empty = Silva picks automatically
  "audio_input_gain":    100    percent, 0-200: boosts what Silva hears before anything else
  "audio_output_device": ""     exact device name; empty = Silva picks automatically
  "audio_output_volume": 40     percent, 0-100: how loud Silva's voice is

Live levels for the panel's meters go over a tiny local message (this PC only, never the
network), and only while the panel is open.
"""

from __future__ import annotations

import socket
import sys
import time

from silva.config import CONFIG_DIR, load_config, save_config

PANEL_FLAG = CONFIG_DIR / "audio_panel.open"
LEVEL_PORT = 47811
_CACHE: dict = {"at": 0.0, "config": {}}
_PANEL: dict = {"checked": 0.0, "open": False, "sock": None}


def _config() -> dict:
    now = time.time()
    if now - _CACHE["at"] > 1.0:  # read the settings at most once a second (cheap in the sound loops)
        try:
            _CACHE["config"] = load_config()
        except Exception:
            pass
        _CACHE["at"] = now
    return _CACHE["config"]


def input_device() -> str:
    return str(_config().get("audio_input_device") or "")


def output_device() -> str:
    return str(_config().get("audio_output_device") or "")


def input_gain() -> float:
    try:
        return max(0.0, min(2.0, float(_config().get("audio_input_gain", 100)) / 100.0))
    except (TypeError, ValueError):
        return 1.0


def output_volume() -> float:
    try:
        return max(0.0, min(1.0, float(_config().get("audio_output_volume", 40)) / 100.0))
    except (TypeError, ValueError):
        return 0.4


def output_boost_db() -> float:
    """Extra loudness for Silva's voice in dB (audio panel "Boost", 0-12 dB, default 0)."""
    try:
        return max(0.0, min(12.0, float(_config().get("audio_output_boost_db", 0))))
    except (TypeError, ValueError):
        return 0.0


def save(**values) -> None:
    """Save any of: audio_input_device, audio_input_gain, audio_output_device, audio_output_volume."""
    config = load_config()
    changed = False
    for key, value in values.items():
        if (key.startswith("audio_") or key.startswith("stt_")) and config.get(key) != value:
            config[key] = value
            changed = True
    if changed:
        save_config(config)
    _CACHE["at"] = 0.0


def apply_gain(raw: bytes, width: int = 2) -> bytes:
    """Boost (or lower) 16-bit mic audio by the chosen gain. Untouched at 100%."""
    gain = input_gain()
    if abs(gain - 1.0) < 0.01 or width != 2 or not raw:
        return raw
    import numpy as np

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) * gain
    return np.clip(samples, -32768, 32767).astype(np.int16).tobytes()


def _panel_flag() -> bool:
    """The audio panel window is open."""
    now = time.time()
    if now - _PANEL["checked"] > 1.0:
        _PANEL["checked"] = now
        _PANEL["open"] = PANEL_FLAG.exists()
    return _PANEL["open"]


def _panel_open() -> bool:
    """Something shows the sound level right now (the audio panel, or the sphere on Silva's screen),
    so the mic and voice code should measure it."""
    return meter_wanted()


def meter_wanted() -> bool:
    """Something shows the sound level right now: the audio panel or Silva's screen (the sphere)."""
    if _panel_flag():
        return True
    link = sys.modules.get("silva.screen_link")
    return bool(link is not None and link._S.get("started"))


def send_level(kind: str, level: float) -> None:
    """Tell the open audio panel (and Silva's screen) how loud the mic ("in") or Silva's voice ("out") is (0..1)."""
    link = sys.modules.get("silva.screen_link")
    if link is not None:
        try:
            link.level(kind, level)
        except Exception:
            pass
    if not _panel_flag():
        return
    try:
        if _PANEL["sock"] is None:
            _PANEL["sock"] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        _PANEL["sock"].sendto(f"{kind}:{level:.4f}".encode(), ("127.0.0.1", LEVEL_PORT))
    except OSError:
        pass
