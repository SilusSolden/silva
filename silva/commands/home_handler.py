"""Voice and typed commands for the home hub (silva/home, window: silva/gui/home_hub.py).

  "open the home hub", "show my devices"
  "find new devices", "scan my network for devices"
  "connect the desk lamp", "connect to the camera at 192.168.1.50", "add the Hue bridge to the home hub"
  "turn on the desk lamp", "switch off the printer plug", "set the desk lamp to 40 percent",
  "make the desk lamp blue", "is the garage camera online", "tell me about the desk lamp"
  "what's connected to the home hub", "forget the desk lamp"
Your Monster strips keep working with the light commands you already use.
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
from pathlib import Path

from silva.home import hub, registry
from silva.logger import log_info

_COLORS = {"red": "#ff0000", "green": "#00ff00", "blue": "#0000ff", "white": "#ffffff", "warm white": "#ffd8a8",
           "yellow": "#ffff00", "orange": "#ff8800", "purple": "#8800ff", "pink": "#ff66cc", "cyan": "#00ffff",
           "teal": "#008080", "magenta": "#ff00ff"}
_HUB = r"(?:home\s+hub|smart\s+home|home\s+devices|device\s+hub)"
_PROC: dict = {"p": None}


def open_window() -> None:
    proc = _PROC.get("p")
    if proc is not None and proc.poll() is None:
        return
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    exe = str(windowless if windowless.is_file() else python)
    try:
        _PROC["p"] = subprocess.Popen([exe, "-m", "silva.gui.home_hub"], cwd=str(Path(__file__).resolve().parents[2]),
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        log_info(f"Home hub window did not open: {exc}")


def _later(work, done) -> None:
    def run() -> None:
        try:
            done(work())
        except Exception as exc:
            done(exc)

    threading.Thread(target=run, name="silva-home-hub", daemon=True).start()


def _clean(name: str) -> str:
    name = re.sub(r"\s+(?:on|in|to|from)\s+(?:the\s+|my\s+)?" + _HUB + r"$", "", name.strip(), flags=re.I)
    return re.sub(r"^(?:the|my|a|an)\s+", "", name.strip(), flags=re.I).strip(" .?!")


def _hub_device(name: str, *, control: bool = False) -> dict | None:
    """A hub device by name. For switching, the Monster strips are left to the light commands."""
    device = registry.find(name)
    if device is None:
        return None
    if control and device.get("driver") == "monster":
        return None
    return device


def handle_home_speech(assistant, text: str) -> bool:
    line = " ".join(str(text or "").strip().split()).rstrip(".!?")
    low = line.lower()
    if not low:
        return False
    say = lambda words: assistant.say(words, interruptible=True)  # noqa: E731

    if re.match(r"^(?:open|show|bring up|pull up|launch)\s+(?:me\s+)?(?:the\s+|my\s+)?" + _HUB + r"$", low) \
            or re.match(r"^(?:show|open)\s+(?:me\s+)?(?:all\s+)?my\s+(?:smart\s+)?devices$", low):
        open_window()
        say("Here's your home hub.")
        return True

    if re.match(r"^(?:find|scan for|search for|look for|discover)\s+(?:any\s+)?(?:new\s+)?(?:smart\s+)?devices(?:\s+on\s+(?:my|the)\s+network)?$", low) \
            or re.match(r"^(?:scan|search)\s+(?:my|the)\s+network(?:\s+for\s+(?:new\s+)?devices)?$", low):
        say("Looking around your network. This takes about five seconds.")

        def done(result) -> None:
            if isinstance(result, Exception):
                say("The search didn't finish. Check the log.")
                return
            if not result:
                say("I didn't find anything new. If it's brand new, finish its own app setup first, then ask again.")
                return
            names = ", ".join(r.get("name", "device") for r in result[:5])
            more = f" and {len(result) - 5} more" if len(result) > 5 else ""
            say(f"I found {len(result)}: {names}{more}. Say connect and the name, or use Connect in the home hub.")

        _later(hub.find_new, done)
        return True

    m = re.match(r"^(?:connect|pair|link|hook up|set up)\s+(?:to\s+)?(.+?)$", low) or \
        re.match(r"^add\s+(.+?)\s+to\s+(?:the\s+|my\s+)?" + _HUB + r"$", low)
    if m:
        wanted = _clean(line[m.start(1): m.end(1)])
        address = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", wanted)
        found = registry.found_list()
        match = registry.find(wanted, found) if found and not address else None
        if not address and match is None and not re.search(_HUB, low):
            return False  # "connect to the wifi"... not a hub device: other commands get it
        if address:
            say(f"Asking {address.group(1)} what it is.")
            _later(lambda: hub.connect_address(address.group(1)),
                   lambda added: say(f"Connected {added[0]['name']}. It's in the home hub." if isinstance(added, list) and added
                                     else "Nothing answered at that address."))
            return True
        if match is None:
            if found:
                say(f"I don't see {wanted} in what I found. I found: " + ", ".join(r.get("name", "device") for r in found[:5]) + ".")
            else:
                say("Say find new devices first, so I can see what's on your network.")
            return True
        if match.get("needs"):
            say(match["needs"])
        say(f"Connecting {match.get('name')} and learning what it can do.")

        def connected(added) -> None:
            if isinstance(added, Exception):
                say(f"It didn't connect: {added}")
                return
            main = added[0]
            can = ", ".join(main.get("can") or []) or "status"
            extra = f" Plus {len(added) - 1} things behind it." if len(added) > 1 else ""
            say(f"{main.get('name')} is connected. I can use its {can}.{extra}")

        _later(lambda: hub.connect(match), connected)
        return True

    m = re.match(r"^(?:turn|switch|power)\s+(on|off)\s+(.+)$", low) or re.match(r"^(?:turn|switch|power)\s+(.+?)\s+(on|off)$", low)
    if m:
        on_off, name = (m.group(1), m.group(2)) if m.group(1) in {"on", "off"} else (m.group(2), m.group(1))
        device = _hub_device(_clean(name), control=True)
        if device is None:
            return False  # not a hub device: other commands (lights, apps...) get it
        _later(lambda: hub.act(device, on_off), lambda problem: say(
            (problem if isinstance(problem, str) and problem else f"{device['name']} is {on_off}.") if not isinstance(problem, Exception) else f"That didn't work: {problem}"))
        return True

    m = re.match(r"^(?:set|dim|turn|make|put)\s+(.+?)\s+(?:to|at)\s+(\d{1,3})\s*(?:percent|%)?(?:\s+brightness)?$", low) or \
        re.match(r"^(?:set\s+)?(?:the\s+)?brightness\s+(?:of\s+)?(.+?)\s+(?:to|at)\s+(\d{1,3})\s*(?:percent|%)?$", low)
    if m:
        device = _hub_device(_clean(m.group(1)), control=True)
        if device is None:
            return False
        level = int(m.group(2))
        _later(lambda: hub.act(device, "brightness", level), lambda problem: say(
            problem if isinstance(problem, str) and problem else f"{device['name']} is at {level} percent."))
        return True

    m = re.match(r"^(?:make|turn|set|change)\s+(.+?)\s+(?:to\s+)?(" + "|".join(sorted(_COLORS, key=len, reverse=True)) + r")$", low)
    if m:
        device = _hub_device(_clean(m.group(1)), control=True)
        if device is None:
            return False
        color = _COLORS[m.group(2)]
        _later(lambda: hub.act(device, "color", color), lambda problem: say(
            problem if isinstance(problem, str) and problem else f"{device['name']} is {m.group(2)}."))
        return True

    m = re.match(r"^is\s+(.+?)\s+(on|off|online|offline|working|connected)$", low)
    if m:
        device = _hub_device(_clean(m.group(1)))
        if device is None:
            return False

        def tell(state) -> None:
            if isinstance(state, Exception) or not isinstance(state, dict):
                say(f"I couldn't reach {device['name']}.")
                return
            online = "online" if state.get("online") else ("offline" if state.get("online") is False else "not reporting")
            power = "" if state.get("on") is None else f", and it's {'on' if state['on'] else 'off'}"
            reading = f", reading {state['reading']}" if state.get("reading") else ""
            say(f"{device['name']} is {online}{power}{reading}.")

        _later(lambda: hub.status(device), tell)
        return True

    if re.match(r"^(?:what(?:'s| is| are)|which)\s+(?:things\s+|devices\s+)?(?:are\s+)?(?:connected|on)\s+(?:to\s+)?(?:the\s+|my\s+)?" + _HUB + r"$", low) \
            or re.match(r"^what\s+(?:smart\s+)?devices\s+do\s+i\s+have$", low):
        hub.sync_built_in()
        say(hub.summary())
        return True

    m = re.match(r"^(?:tell me about|what is|what's|info on|information on)\s+(.+?)(?:\s+(?:in|on)\s+(?:the\s+)?" + _HUB + r")?$", low)
    if m:
        device = _hub_device(_clean(m.group(1)))
        if device is None:
            return False
        info = device.get("info") or {}
        bits = [str(info.get(k)) for k in ("manufacturer", "modelName", "model", "moduleName", "sku", "device") if info.get(k)]
        can = ", ".join(device.get("can") or []) or "status only"
        say(f"{device['name']}: " + (", ".join(bits) + ". " if bits else "") + f"Address {device.get('address') or 'built in'}. I can use its {can}.")
        return True

    m = re.match(r"^(?:forget|remove|disconnect|delete)\s+(.+?)\s+(?:from\s+)?(?:the\s+|my\s+)?" + _HUB + r"$", low) or \
        re.match(r"^(?:forget|disconnect)\s+(.+)$", low)
    if m:
        device = _hub_device(_clean(m.group(1)))
        if device is None:
            return False
        if device.get("built_in"):
            say(f"{device['name']} is part of your PC setup, so it stays in the hub.")
            return True
        registry.remove(device["id"])
        say(f"I forgot {device['name']}. Find new devices brings it back.")
        return True
    return False
