"""The list of devices connected to the home hub (.silva/home/devices.json).

A device is a small record:
  {"id": "wiz-192.168.1.40", "name": "Desk lamp", "kind": "light", "driver": "wiz",
   "address": "192.168.1.40", "room": "Office", "can": ["power", "brightness", "color"],
   "info": {...everything learned when it was connected...}, "added": 1797800000}
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR

HOME_DIR = CONFIG_DIR / "home"
DEVICES_FILE = HOME_DIR / "devices.json"
FOUND_FILE = HOME_DIR / "found.json"  # last "find new devices" results, for the hub window
_LOCK = threading.RLock()


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    HOME_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def devices() -> list[dict]:
    with _LOCK:
        rows = _read(DEVICES_FILE, [])
    return [row for row in rows if isinstance(row, dict) and row.get("id")]


def save_devices(rows: list[dict]) -> None:
    with _LOCK:
        _write(DEVICES_FILE, rows)


def add_or_update(device: dict) -> dict:
    with _LOCK:
        rows = devices()
        for index, row in enumerate(rows):
            if row.get("id") == device.get("id"):
                keep = {k: row[k] for k in ("name", "room") if row.get(k)}  # your own name and room stay
                rows[index] = {**row, **device, **keep}
                save_devices(rows)
                return rows[index]
        device.setdefault("added", int(time.time()))
        device["name"] = unique_name(device.get("name") or device.get("id"), rows)
        rows.append(device)
        save_devices(rows)
        return device


def remove(device_id: str) -> dict | None:
    with _LOCK:
        rows = devices()
        for row in rows:
            if row.get("id") == device_id:
                rows.remove(row)
                save_devices(rows)
                return row
    return None


def update(device_id: str, **fields) -> dict | None:
    with _LOCK:
        rows = devices()
        for row in rows:
            if row.get("id") == device_id:
                row.update(fields)
                save_devices(rows)
                return row
    return None


def unique_name(name: str, rows: list[dict]) -> str:
    base = " ".join(str(name or "Device").split())[:40] or "Device"
    taken = {str(r.get("name", "")).lower() for r in rows}
    if base.lower() not in taken:
        return base
    number = 2
    while f"{base} {number}".lower() in taken:
        number += 1
    return f"{base} {number}"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower())) - {"the", "my", "a", "light", "lights"}


def find(spoken: str, rows: list[dict] | None = None) -> dict | None:
    """The device you mean: exact name first, then the best word match ("desk" -> "Desk lamp")."""
    rows = devices() if rows is None else rows
    said = " ".join(str(spoken or "").lower().split())
    said = re.sub(r"^(?:the|my)\s+", "", said)
    for row in rows:
        if str(row.get("name", "")).lower() == said:
            return row
    wanted = _words(said)
    if not wanted:
        return None
    best, score = None, 0.0
    for row in rows:
        have = _words(row.get("name", "")) | _words(row.get("room", ""))
        if not have:
            continue
        overlap = len(wanted & have) / len(wanted)
        if overlap > score:
            best, score = row, overlap
    return best if score >= 0.6 else None


def save_found(found: list[dict]) -> None:
    with _LOCK:
        _write(FOUND_FILE, {"at": time.time(), "found": found})


def found_list() -> list[dict]:
    data = _read(FOUND_FILE, {})
    return [row for row in (data.get("found") or []) if isinstance(row, dict)]
