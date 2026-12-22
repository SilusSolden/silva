"""The home hub's brain: find new devices, connect them, switch them, report on them.

Light on the PC: finding devices only runs when you ask ("find new devices"), all drivers at
once for about 5 seconds, then stops. Nothing here runs in the background on its own.
"""

from __future__ import annotations

import threading
import time

from silva.home import registry
from silva.home.drivers import DRIVERS, driver_for

FIND_SECONDS = 5.0


def sync_built_in() -> list[dict]:
    """Your Monster strips and PC gear are always in the hub (no searching needed)."""
    added = []
    for name in ("monster", "pc"):
        try:
            for found in DRIVERS[name].find(1.0):
                added.append(registry.add_or_update({**found, "built_in": True}))
        except Exception:
            continue
    return added


def find_new(budget: float = FIND_SECONDS) -> list[dict]:
    """Search the network with every driver at once. Returns devices not connected yet."""
    results: list[dict] = []
    lock = threading.Lock()

    def run(driver) -> None:
        try:
            rows = driver.find(budget)
        except Exception:
            rows = []
        with lock:
            results.extend(rows)

    threads = [threading.Thread(target=run, args=(d,), daemon=True)
               for name, d in DRIVERS.items() if name not in {"monster", "pc", "homeassistant"}]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(budget + 3)
    have = {row.get("id") for row in registry.devices()}
    # one entry per address: a specific driver (WiZ, Kasa, Hue...) beats the generic "network" one
    best: dict[str, dict] = {}
    for row in results:
        key = row.get("address") or row.get("id")
        if key in best and best[key].get("driver") != "network" and row.get("driver") == "network":
            continue
        best[key] = row
    fresh = [row for row in best.values() if row.get("id") not in have]
    registry.save_found(fresh)
    return fresh


def connect(found: dict, **extra) -> list[dict]:
    """Learn everything the device will say about itself and add it (plus anything behind it:
    a Hue bridge's lights, a Home Assistant server's devices). Returns what was added."""
    driver = DRIVERS.get(str(found.get("driver") or ""), None) or driver_for(found)
    device = driver.connect(found, **extra)
    children = device.pop("lights", None) or device.pop("entities", None) or []
    added = [registry.add_or_update(device)]
    for child in children:
        added.append(registry.add_or_update({**child, "parent": device.get("id")}))
    registry.save_found([row for row in registry.found_list() if row.get("id") != found.get("id")])
    return added


def connect_home_assistant(url: str, token: str) -> list[dict]:
    url = url.strip().rstrip("/")
    if not url.startswith("http"):
        url = "http://" + url
    if ":" not in url.split("//", 1)[1]:
        url += ":8123"
    return connect({"id": f"ha-{url}", "driver": "homeassistant", "address": url}, url=url, token=token)


def connect_address(address: str) -> list[dict]:
    """You typed an address: ask every driver what's there and keep the best answer."""
    address = address.strip()
    for name in ("wiz", "kasa", "govee"):
        driver = DRIVERS[name]
        try:
            for row in driver.find(1.5):
                if row.get("address") == address:
                    return connect(row)
        except Exception:
            continue
    try:
        return connect({"id": f"net-{address}", "name": f"Device at {address}", "kind": "device", "driver": "network",
                        "address": address, "can": [], "info": {}})
    except Exception:
        return []


def act(device: dict, what: str, value=None) -> str:
    if what in {"on", "off"} and "power" not in device.get("can", []):
        return f"{device.get('name')} doesn't have an on/off I can use."
    if what == "brightness" and "brightness" not in device.get("can", []):
        return f"{device.get('name')} can't be dimmed."
    if what == "color" and "color" not in device.get("can", []):
        return f"{device.get('name')} can't change color."
    return driver_for(device).act(device, what, value)


def status(device: dict) -> dict:
    try:
        return driver_for(device).status(device)
    except Exception:
        return {"online": False, "on": None, "brightness": None}


def all_status(rows: list[dict] | None = None, budget: float = 4.0) -> dict[str, dict]:
    """Status of every device at once (each with a short time limit)."""
    rows = registry.devices() if rows is None else rows
    out: dict[str, dict] = {}
    lock = threading.Lock()

    def one(row: dict) -> None:
        state = status(row)
        with lock:
            out[row["id"]] = state

    threads = [threading.Thread(target=one, args=(row,), daemon=True) for row in rows]
    for thread in threads:
        thread.start()
    end = time.time() + budget
    for thread in threads:
        thread.join(max(0.0, end - time.time()))
    return out


def summary() -> str:
    rows = registry.devices()
    if not rows:
        return "Nothing is connected to the home hub yet."
    kinds: dict[str, int] = {}
    for row in rows:
        kinds[row.get("kind", "device")] = kinds.get(row.get("kind", "device"), 0) + 1
    words = {"light": ("light", "lights"), "plug": ("plug or switch", "plugs and switches"), "camera": ("camera", "cameras"),
             "sensor": ("sensor", "sensors"), "hub": ("hub", "hubs"), "pc": ("piece of PC gear", "pieces of PC gear"),
             "device": ("other device", "other devices")}
    parts = [f"{n} {words.get(k, (k, k + 's'))[0 if n == 1 else 1]}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])]
    return f"The home hub has {len(rows)} things: " + ", ".join(parts) + "."
