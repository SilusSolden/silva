"""Local permission to share log dates and times. Nothing leaves this PC."""

from __future__ import annotations

import json
from pathlib import Path

from silva.config import CONFIG_DIR

GRANTS_FILE = CONFIG_DIR / "log_access.json"


def _load() -> dict:
    if not GRANTS_FILE.exists():
        return {"grants": []}
    try:
        data = json.loads(GRANTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"grants": []}
    if not isinstance(data, dict):
        return {"grants": []}
    data.setdefault("grants", [])
    return data


def _save(data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    GRANTS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def access_allowed(staff_id: str, user_id: str) -> bool:
    staff = str(staff_id or "")
    target = str(user_id or "")
    if not staff or not target:
        return False
    if staff == target:
        return True
    for item in _load().get("grants") or []:
        if str(item.get("staff_id") or "") == staff and str(item.get("user_id") or "") == target:
            return True
    return False


def grant_access(staff_id: str, user_id: str) -> None:
    data = _load()
    grants = data.setdefault("grants", [])
    if not access_allowed(staff_id, user_id):
        grants.append({"staff_id": str(staff_id), "user_id": str(user_id)})
        _save(data)


def recent_log_times(limit: int = 8) -> list[str]:
    path = CONFIG_DIR / "logs" / "silva.log"
    if not path.exists():
        return []
    try:
        raw = path.read_bytes()[-120_000:].decode("utf-8", errors="ignore")
    except OSError:
        return []
    times: list[str] = []
    for line in raw.splitlines():
        if line.startswith("[") and "]" in line[:32]:
            stamp = line[1 : line.find("]")]
            if stamp and stamp not in times:
                times.append(stamp)
    return times[-limit:]


def ask_log_access(staff: dict, target: dict, parent=None) -> bool:
    """Popup on this machine. Yes stores permission for the date and time of the logs."""
    import tkinter as tk
    from tkinter import messagebox

    owns_root = parent is None
    if owns_root:
        parent = tk.Tk()
        parent.withdraw()
    staff_name = str(staff.get("name") or "An admin")
    target_name = str(target.get("name") or "this profile")
    try:
        allowed = messagebox.askyesno(
            "Share log times",
            f"{staff_name} is asking to see the date and time of Silva's logs for {target_name}.\n\nAllow it?",
            parent=parent,
        )
    finally:
        if owns_root:
            parent.destroy()
    if allowed:
        grant_access(str(staff.get("id") or ""), str(target.get("id") or ""))
    return bool(allowed)
