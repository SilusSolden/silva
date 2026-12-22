"""The Silva side of her eyes: starts and stops the background eyes program (vision.py) and the
mirror HUD (hud.py), and answers questions from what they see by reading state.json.

  "turn on your eyes" / "turn off your eyes"        (she remembers: on again at the next start)
  "show the HUD" / "hide the HUD"                    (the mirror with the tracking brackets)
  "what am I holding?"  "what's in my hand?"
  "who is here?"  "who do you see?"  "can you see me?"  "how many people are here?"
  "am I moving?"  "what gesture am I making?"  "how many fingers am I holding up?"
  "what's behind me?"  "what's in the background?"  "is it dark in here?"
  "remember my face"  "remember this face as Mom"  "forget Mom's face"
  "how are your eyes?"  (what's loaded and how hard they're working)

When you ask a question while her eyes are off, she opens them, looks, and answers.
Other camera features (photos, measuring, live vision) borrow the camera and give it back.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR, load_config, save_config  # noqa: F401
from silva.logger import log_info

VDIR = CONFIG_DIR / "vision"
STATE = VDIR / "state.json"
PAUSE = VDIR / "pause.json"
STOP = VDIR / "stop.flag"
COMMAND = VDIR / "command.json"
RESULT = VDIR / "command_result.json"
PID_FILE = VDIR / "vision.pid"
WATCH = VDIR / "watch.json"
LIBRARY = VDIR / "library"
ZOOM = VDIR / "zoom.json"
CAMERA_INFO = VDIR / "camera.json"
HUD_PID = VDIR / "hud.pid"
HUD_STOP = VDIR / "hud_stop.flag"
GLASS_PID = VDIR / "glass.pid"           # the glass window (see-through mirror), separate from the visual
GLASS_STOP = VDIR / "glass_stop.flag"
ROOT = Path(__file__).resolve().parents[2]
_S: dict = {"proc": None, "hud": None, "setup": None, "setup_note": ""}


# ------------------------------------------------------------------ processes
def _pid_alive(pid: int) -> bool:
    try:
        from silva.instance import _process_alive

        return _process_alive(int(pid))
    except Exception:
        return False


def _pid_from(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def _python(windowless: bool = True) -> str:
    exe = Path(sys.executable)
    if windowless:
        quiet = exe.with_name("pythonw.exe")
        if quiet.is_file():
            return str(quiet)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _spawn(module: str, *args: str) -> subprocess.Popen | None:
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x00004000  # below-normal priority
    try:
        return subprocess.Popen([_python(), "-m", module, *args], cwd=str(ROOT), creationflags=flags)
    except OSError as exc:
        log_info(f"Could not start {module}: {exc}")
        return None


def running() -> bool:
    pid = _pid_from(PID_FILE)
    return bool(pid) and _pid_alive(pid)


def hud_running(mode: str = "visual") -> bool:
    pid = _pid_from(GLASS_PID if mode == "glass" else HUD_PID)
    return bool(pid) and _pid_alive(pid)


def tied() -> bool:
    """The visual and the glass window open and close together (only when you've said to tie them)."""
    return bool(load_config().get("glass_tied", False))


def set_tied(on: bool) -> None:
    cfg = load_config()
    cfg["glass_tied"] = bool(on)
    save_config(cfg)


def _end(pid: int) -> None:
    try:
        from silva.screen_link import _end_pid

        _end_pid(pid)
    except Exception:
        pass


# ------------------------------------------------------------------ one-time setup
def hands_installed() -> bool:
    return importlib.util.find_spec("mediapipe") is not None


def _install_hands() -> None:
    """MediaPipe for hand tracking, installed once. --no-deps keeps it from adding a second copy of
    OpenCV next to yours (that can break the camera code); the few small parts it needs come after."""
    python = _python(windowless=False)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    steps = (
        [python, "-m", "pip", "install", "--no-deps", "--disable-pip-version-check", "mediapipe", "absl-py", "flatbuffers", "certifi"],
        [python, "-m", "pip", "install", "--disable-pip-version-check", "matplotlib"],
    )
    for step in steps:
        try:
            result = subprocess.run(step, capture_output=True, text=True, timeout=900, creationflags=flags)
            if result.returncode != 0:
                _S["setup_note"] = (result.stderr or result.stdout or "")[-300:]
                log_info(f"Hand tracking install step failed: {_S['setup_note']}")
                return
        except Exception as exc:
            _S["setup_note"] = str(exc)
            log_info(f"Hand tracking install failed: {exc}")
            return
    importlib.invalidate_caches()
    log_info("Hand tracking (MediaPipe) installed.")


def _setup_then_start() -> None:
    if not hands_installed():
        _install_hands()
    _launch_eyes()
    _S["setup"] = None


# ------------------------------------------------------------------ start / stop
def _launch_eyes() -> bool:
    if running():
        return True
    VDIR.mkdir(parents=True, exist_ok=True)
    for flag in (STOP, PAUSE):
        try:
            flag.unlink()
        except OSError:
            pass
    _S["proc"] = _spawn("silva.vision.vision")
    return _S["proc"] is not None


def start(*, remember: bool = True) -> str:
    """Open her eyes. Returns "on", "setting_up" (installing hand tracking first) or "failed"."""
    if remember:  # you turned her eyes on: she watches for you coming back again too
        cfg = load_config()
        if not cfg.get("vision_autostart") or not cfg.get("presence_watch", True):
            cfg["vision_autostart"] = True
            cfg["presence_watch"] = True
            save_config(cfg)
    if running():
        return "on"
    if not hands_installed() and load_config().get("vision_install_hands", True):
        if _S.get("setup") is None or not _S["setup"].is_alive():
            _S["setup"] = threading.Thread(target=_setup_then_start, name="silva-eyes-setup", daemon=True)
            _S["setup"].start()
        return "setting_up"
    return "on" if _launch_eyes() else "failed"


def stop(*, remember: bool = True) -> None:
    if remember:  # you turned her eyes off: that also stops her watching for you, so the webcam stays free
        cfg = load_config()
        if cfg.get("vision_autostart") or cfg.get("presence_watch", True):
            cfg["vision_autostart"] = False
            cfg["presence_watch"] = False
            save_config(cfg)
    _hide_one("visual")
    _hide_one("glass")
    if not running():
        return
    try:
        STOP.write_text("stop", encoding="utf-8")
    except OSError:
        pass
    pid = _pid_from(PID_FILE)
    for _ in range(30):
        if not _pid_alive(pid):
            return
        time.sleep(0.1)
    _end(pid)


def _show_one(mode: str) -> bool:
    if hud_running(mode):
        return True
    reset_zoom()
    try:
        (GLASS_STOP if mode == "glass" else HUD_STOP).unlink()
    except OSError:
        pass
    _S[mode] = _spawn("silva.vision.hud", "--mode", mode)
    return _S[mode] is not None


def _hide_one(mode: str) -> None:
    if not hud_running(mode):
        return
    try:
        (GLASS_STOP if mode == "glass" else HUD_STOP).write_text("stop", encoding="utf-8")
    except OSError:
        pass
    pid = _pid_from(GLASS_PID if mode == "glass" else HUD_PID)
    for _ in range(20):
        if not _pid_alive(pid):
            return
        time.sleep(0.1)
    _end(pid)


def show_hud(mode: str = "visual") -> bool:
    """Open the visual (camera view) or the glass window (see-through). Both, if you tied them together."""
    ok = _show_one(mode)
    if tied():
        _show_one("glass" if mode == "visual" else "visual")
    return ok


def hide_hud(mode: str = "visual") -> None:
    _hide_one(mode)
    if tied():
        _hide_one("glass" if mode == "visual" else "visual")


def autostart() -> None:
    """At Silva's start: open her eyes again if you left them on."""
    try:
        if load_config().get("vision_autostart") and not running():
            start(remember=False)
    except Exception as exc:
        log_info(f"Eyes autostart skipped: {exc}")


# ------------------------------------------------------------------ sharing the camera
def pause_for_camera(seconds: float = 60.0) -> bool:
    """Another Silva feature wants the webcam: the eyes let go of it (and take it back later).
    True when the eyes were using it."""
    if not running():
        return False
    keep_camera(seconds)
    for _ in range(25):  # give it up to 2.5 seconds to let go
        state = read_state(max_age=5.0)
        if state and state.get("paused"):
            time.sleep(0.2)
            return True
        time.sleep(0.1)
    return True


def keep_camera(seconds: float = 60.0, by: str = "") -> None:
    try:
        PAUSE.write_text(json.dumps({"until": time.time() + seconds, "by": by}), encoding="utf-8")
    except OSError:
        pass


def resume_camera() -> None:
    try:
        PAUSE.unlink()
    except OSError:
        pass


# ------------------------------------------------------------------ reading what she sees
def read_state(max_age: float = 3.0) -> dict | None:
    """The brain's simple json.load(): what the eyes last wrote, if it's fresh."""
    try:
        with STATE.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
    except Exception:
        return None
    if time.time() - float(state.get("time", 0)) > max_age:
        return None
    return state


def wait_for_sight(timeout: float = 12.0) -> dict | None:
    """Wait until the eyes have had a proper look (faces, hands and objects all checked once)."""
    end = time.time() + timeout
    first_seq = None
    while time.time() < end:
        state = read_state(max_age=2.0)
        if state and state.get("ok") and not state.get("paused"):
            if first_seq is None:
                first_seq = state.get("seq", 0)
            elif state.get("seq", 0) - first_seq >= 4:
                return state
        time.sleep(0.15)
    return read_state(max_age=2.0)


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _a(label: str) -> str:
    return ("an " if label[:1] in "aeiou" else "a ") + label


def _owner_name() -> str:
    try:
        from silva.users.manager import load_store

        data = load_store()
        owner = data.get("owner_id")
        return str((data.get("users") or {}).get(owner, {}).get("name") or "")
    except Exception:
        return ""


def answer_holding(state: dict) -> str:
    held = state.get("held") or []
    hands = state.get("hands") or []
    if held:
        parts = []
        for h in held:
            name = h.get("item") or h["label"]
            name = name.replace("my ", "your ", 1) if name.startswith("my ") else _a(name)
            where = f" in your {str(h.get('hand', '')).lower()} hand".replace(" in your  hand", "")
            sure = f" ({h['pct']}% sure)" if h.get("pct") else ""
            parts.append(name + where + sure)
        return f"You're holding {_join(parts)}."
    guesses = state.get("hand_guess") or []
    taught = [g for g in guesses if g.get("taught")]
    if taught:
        g = taught[0]
        return (f"That's {g['taught'].replace('my ', 'your ', 1)} {g['where']}, {g['pct']}% sure"
                + (". Tell me again if it's something else." if g["pct"] < 80 else "."))
    maybe = [g for g in guesses if g.get("guess") and g.get("guess_pct", 0) >= 15]
    if maybe:
        g = max(maybe, key=lambda x: x["guess_pct"])
        close = f" It looks a bit like your {g['maybe']} ({g['pct']}%)." if g.get("maybe") and g.get("pct", 0) >= 30 else ""
        return (f"I can see something {g['where']}. My best guess is {_a(g['guess'])}, {g['guess_pct']}% sure.{close} "
                "Tell me what it is, like \"this is my multimeter\", and I'll remember it.")
    if not hands:
        if state.get("missing", {}).get("hands"):
            return "My hand tracking isn't working yet, so I can't tell what's in your hands."
        return "I can't see your hands right now. Hold it up a little, anywhere in the camera's view."
    return ("I can see your " + _join([f"{h['side'].lower()} hand" for h in hands]) +
            ", but nothing in it that I recognise. I know about eighty kinds of everyday things so far.")


def answer_who(state: dict, question: str = "") -> str:
    people = state.get("people") or []
    known = [p for p in people if p.get("known")]
    strangers = len(people) - len(known)
    me = _owner_name()
    mine = [p for p in known if p.get("owner") or (me and p["name"] == me)]
    others = [p["name"] for p in known if p not in mine]
    if strangers:
        others.append("someone I don't recognise" if strangers == 1 else f"{strangers} people I don't recognise")
    if not people:
        bodies = int(state.get("bodies") or 0)
        if bodies:
            return f"I can see {'someone' if bodies == 1 else str(bodies) + ' people'}, but not a face clearly enough to know who."
        return "No, I can't see you right now." if re.search(r"see me|recogni[sz]e me", question) else "I don't see anyone right now."
    count = ""
    if re.search(r"how many", question):
        count = ("Just one. " if len(people) == 1 else f"{len(people)} people. ")
    if mine and not others:
        if re.search(r"see me|recogni[sz]e", question):
            return f"Yes, I can see you, {mine[0]['name']}."
        return f"Just you, {mine[0]['name']}."
    if mine:
        text = count + f"I can see you, {mine[0]['name']}, and " + _join(others) + "."
    else:
        text = count + "I can see " + _join(others) + "."
        if re.search(r"see me|recogni[sz]e me", question):
            text = "I can't tell if one of them is you. " + text
    if strangers:
        text += " If you want me to know them, say: remember this face as, and their name."
    return text


def answer_motion(state: dict) -> str:
    motion = state.get("motion") or {}
    hands = state.get("hands") or []
    moving_people = [p for p in state.get("people") or [] if p.get("moving")]
    things = state.get("moving_objects") or []
    mc = state.get("motion_capture") or {}
    doing = mc.get("taught") or mc.get("label")
    if motion.get("moving") or moving_people or things:
        where = motion.get("where")
        text = "Yes" + (f", you're {doing}" if doing else ", I can see movement" + (f" on the {where} side" if where and where != "middle" else ""))
        if things:
            text += ". " + _join([f"the {t['label']} is moving {t['dir']}" for t in things[:3]]).capitalize()
        return text + "."
    gestures = [h for h in hands if h.get("gesture")]
    if gestures:
        return "You're pretty still. " + answer_gesture(state)
    return "Nope, everything's pretty still."


def answer_gesture(state: dict) -> str:
    hands = [h for h in state.get("hands") or [] if h.get("gesture")]
    if not hands:
        return "I can't make out your hands well enough for that."
    parts = []
    for h in hands:
        g, side = h["gesture"], h["side"].lower()
        if g == "pointing":
            parts.append(f"you're pointing with your {side} hand")
        elif g.endswith("fingers"):
            parts.append(f"you've got {g} up on your {side} hand")
        elif g == "open hand":
            parts.append(f"your {side} hand is open")
        elif g == "fist":
            parts.append(f"your {side} hand is in a fist")
        elif g.startswith("thumbs"):
            parts.append(f"you're giving a {g} with your {side} hand")
        else:
            parts.append(f"you're making {_a(g)} with your {side} hand")
    text = _join(parts) + "."
    return text[0].upper() + text[1:]


def answer_fingers(state: dict) -> str:
    hands = [h for h in state.get("hands") or [] if int(h.get("fingers", -1)) >= 0]
    if not hands:
        return "I can't see your fingers clearly enough to count them."
    total = sum(int(h["fingers"]) for h in hands)
    if len(hands) == 1:
        return f"{total} finger{'s' if total != 1 else ''}."
    return f"{total} in total: " + _join([f"{h['fingers']} on your {h['side'].lower()} hand" for h in hands]) + "."


def answer_background(state: dict) -> str:
    bg = state.get("background") or {}
    things = [t for t in bg.get("things") or []]
    light = bg.get("light") or ""
    text = ("Behind and around you I can see " + _join([_a(t) for t in things]) + ".") if things else \
        "I don't see anything I recognise in the background."
    if light:
        text += f" The room looks {light}."
    return text


def answer_appearance(state: dict) -> str:
    people = state.get("people") or []
    me = next((p for p in people if p.get("owner")), people[0] if len(people) == 1 else None)
    if me is None:
        return "I can't see you clearly right now."
    name = me.get("name") or ""
    text = (f"I see you, {name}. " if me.get("owner") and name else "")
    if me.get("shirt"):
        text += f"You're wearing something {me['shirt']}."
    else:
        text += "I can't see what you're wearing from here."
    held = [h for h in state.get("held") or []]
    if held:
        text += " " + answer_holding(state)
    light = (state.get("background") or {}).get("light")
    if light == "dark":
        text += " It's dark, so the colour might be off."
    return text


def _cm_text(size: list) -> str:
    w, h = sorted(size, reverse=True)
    return f"about {w:g} by {h:g} centimetres ({w / 2.54:.1f} by {h / 2.54:.1f} inches)"


def answer_size(state: dict) -> str:
    held = state.get("held") or []
    if held:
        item = held[0]
        if not item.get("size_cm"):
            return f"I can see the {item['label']}, but I need your hand or face in view to measure it."
        how = "against your hand" if item.get("measured_with") == "hand" else "against your face, so it's rough"
        name = f"Your {item['item']}" if item.get("item") else f"The {item['label']}"
        return f"{name} is {_cm_text(item['size_cm'])}, measured {how}."
    things = [o for o in state.get("objects") or [] if o.get("size_cm")]
    if things:
        big = max(things, key=lambda o: o["size_cm"][0] * o["size_cm"][1])
        return f"The {big['label']} looks {_cm_text(big['size_cm'])}, but that's rough. Hold it up in your hand for a better measurement."
    return "Hold it up in your hand in front of the camera and I'll measure it."


def answer_item(state: dict) -> str:
    held = state.get("held") or []
    thing = held[0] if held else None
    if thing is None:
        return "Hold it up to the camera and I'll tell you what it is."
    if thing.get("item"):
        info = {}
        try:
            for path in LIBRARY.glob(f"*/{thing.get('item_id', '')}.info.json"):
                info = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
        about = info.get("about") or ""
        return f"That's your {thing['item']}." + (f" {about}" if about else "")
    return (f"It's a {thing['label']}. I don't know its exact make and model yet. I saved a picture of it, and I'll work "
            "that out on my own while you're away.")


def answer_expression(state: dict) -> str:
    people = state.get("people") or []
    me = next((p for p in people if p.get("owner")), people[0] if people else None)
    face = (me or {}).get("expression") or {}
    if not face:
        return "I can't see your face clearly enough."
    if face.get("happy", 0) > 0.5:
        return "You look happy. Nice smile."
    if face.get("unhappy", 0) > 0.45:
        return "You look a bit unhappy. Everything okay?"
    if face.get("surprised", 0) > 0.45:
        return "You look surprised."
    return "You look pretty calm and neutral."


def watch_reaction(seconds: float = 6.0) -> dict:
    """Watch your face while you look at something she's showing you. Returns how much you smiled or
    frowned compared with your normal face, and her read of it ("likes", "dislikes", "unsure")."""
    if not running():
        return {"verdict": "unsure", "seen": 0}
    try:
        WATCH.write_text(json.dumps({"until": time.time() + seconds + 1}), encoding="utf-8")
    except OSError:
        pass
    samples, last_seq, end = [], None, time.time() + seconds
    while time.time() < end:
        state = read_state(max_age=2.0) or {}
        if state.get("seq") != last_seq:
            last_seq = state.get("seq")
            people = state.get("people") or []
            me = next((p for p in people if p.get("owner")), people[0] if people else None)
            face = (me or {}).get("expression") or {}
            if face:
                samples.append(face)
        time.sleep(0.2)
    if not samples:
        return {"verdict": "unsure", "seen": 0}
    happy = sum(f.get("happy", 0) for f in samples) / len(samples)
    unhappy = sum(f.get("unhappy", 0) for f in samples) / len(samples)
    peak = max(f.get("happy", 0) for f in samples)
    verdict = "likes" if (happy > 0.3 or peak > 0.7) and happy > unhappy else "dislikes" if unhappy > 0.35 else "unsure"
    return {"verdict": verdict, "happy": round(happy, 2), "unhappy": round(unhappy, 2), "seen": len(samples)}


def _picture_model() -> str:
    try:
        from silva.commands.video_learn import _vision_model

        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        return str(load_config().get("vision_id_model") or "") or _vision_model(url)
    except Exception:
        return ""


def _zoom(assistant, t: str, m) -> bool:
    """Digital zoom (and real pan/tilt if the camera has it). Tracking keeps seeing the whole picture."""
    try:
        zoom = json.loads(ZOOM.read_text(encoding="utf-8"))
    except Exception:
        zoom = {"factor": 1.0, "target": "", "pan": [0.0, 0.0]}
    direction = m.group(3)
    if direction:
        moved = None
        if running() and "camera" in t:
            result = send_command("turn", timeout=4.0, pan={"left": -5, "right": 5}.get(direction, 0),
                                  tilt={"up": 5, "down": -5}.get(direction, 0))
            moved = (result or {}).get("ok")
        if not moved:  # a camera that can't turn: move the zoomed view instead
            if zoom.get("factor", 1.0) <= 1.01:
                zoom["factor"] = 1.6
            dx = {"left": 0.08, "right": -0.08}.get(direction, 0.0)  # mirrored: your left is the picture's right
            dy = {"up": -0.08, "down": 0.08}.get(direction, 0.0)
            zoom["pan"] = [float(zoom.get("pan", [0, 0])[0]) + dx, float(zoom.get("pan", [0, 0])[1]) + dy]
            _say(assistant, "My camera can't turn by itself, so I moved the view." if "camera" in t else "Moved.")
        else:
            _say(assistant, "Turned.")
    elif m.group(1) == "in":
        zoom["factor"] = min(8.0, float(zoom.get("factor", 1.0)) * (1.6 if "more" in t or zoom.get("factor", 1) > 1 else 2.0))
        what = m.group(2) or ""
        zoom["target"] = "face" if what in ("face", "me") else "hand" if what.startswith("hand") else \
            "held" if what in ("what i'm holding", "what im holding", "it", "this") else zoom.get("target", "")
        zoom["pan"] = [0.0, 0.0]
        _say(assistant, f"Zoomed in {zoom['factor']:.1f} times" + (f" on your {zoom['target'].replace('held', 'thing')}" if zoom["target"] else "") + ".")
    elif m.group(1) == "out" and "all the way" not in t and float(zoom.get("factor", 1.0)) > 1.6:
        zoom["factor"] = max(1.0, float(zoom.get("factor", 1.0)) / 1.6)
        _say(assistant, "Zoomed out a bit.")
    else:
        zoom = {"factor": 1.0, "target": "", "pan": [0.0, 0.0]}
        _say(assistant, "Back to the full view.")
    # the mirror (glass window) by default; the visual only when you say visual or vision
    window = "visual" if re.search(r"\b(?:visual|vision)\b", t) else "glass"
    zoom["window"] = window
    if not hud_running(window):
        start(remember=False) if not running() else None
        _show_one(window)  # only that window: zooming the mirror never opens the visual too
    VDIR.mkdir(parents=True, exist_ok=True)
    ZOOM.write_text(json.dumps(zoom), encoding="utf-8")   # (after opening it: a window that opens starts unzoomed)
    return True


def reset_zoom() -> None:
    """A window that opens starts at the full view (not still zoomed in from last time)."""
    try:
        VDIR.mkdir(parents=True, exist_ok=True)
        ZOOM.write_text(json.dumps({"factor": 1.0, "target": "", "pan": [0.0, 0.0], "window": "glass"}), encoding="utf-8")
    except OSError:
        pass


def camera_name() -> str:
    """The camera's own name from Windows (like "Elgato Facecam MK.2")."""
    try:
        from silva.media.camera import list_camera_names

        names = [n for n in list_camera_names(force=True) if "virtual" not in n.lower()]
        info = json.loads(CAMERA_INFO.read_text(encoding="utf-8")) if CAMERA_INFO.exists() else {}
        index = int(info.get("index", -1))
        preferred = [n for n in names if any(k in n.lower() for k in ("elgato", "facecam", "mk.2", "mk2"))]
        if preferred:
            return preferred[0]
        return names[index] if 0 <= index < len(names) else (names[0] if names else "")
    except Exception:
        return ""


def camera_summary() -> str:
    name = camera_name() or "a webcam"
    try:
        info = json.loads(CAMERA_INFO.read_text(encoding="utf-8"))
    except Exception:
        info = {}
    parts = [f"I'm using {name}."]
    if info:
        parts.append(f"Right now it gives me {info.get('width')} by {info.get('height')} pictures.")
        moves = info.get("can_move") or {}
        turn = [k for k in ("pan", "tilt") if moves.get(k)]
        parts.append("It can turn (" + " and ".join(turn) + ") when I ask." if turn else
                     "It can't turn by itself, so I zoom and move the view digitally instead.")
    parts.append("I'm looking up everything it can do; the skill will be on my Learning page for your OK.")
    return " ".join(parts)


def learn_my_camera(force: bool = False) -> dict | None:
    """Make a skill about her own camera: what the camera itself reports, plus what she finds online."""
    name = camera_name()
    if not name:
        return None
    try:
        from silva.memory import skill_forge

        done = skill_forge._study().get("camera_learned", "")
        if done == name and not force:
            return None
        info = json.loads(CAMERA_INFO.read_text(encoding="utf-8")) if CAMERA_INFO.exists() else {}
        local = []
        if info:
            local.append({"text": f"My camera {name} gives {info.get('width')} by {info.get('height')} pictures to my eyes.",
                          "source": "my camera itself"})
            settings = ", ".join(f"{k} {v:g}" for k, v in (info.get("settings") or {}).items())
            if settings:
                local.append({"text": f"Settings my camera reports: {settings}.", "source": "my camera itself"})
            moves = info.get("can_move") or {}
            local.append({"text": f"My camera {'can' if moves.get('pan') or moves.get('tilt') else 'cannot'} pan or tilt by itself; "
                                  f"zoom control is {'available' if moves.get('zoom') else 'not available'} to me, so I zoom digitally.",
                          "source": "my camera itself"})
        online = skill_forge.research(name, limit=20) + skill_forge.research(f"{name} features", limit=10) + \
            skill_forge.research(f"{name} specifications", limit=10)
        item = skill_forge.queue_skill(f"my camera {name}", local + online, by="me", why="it's my own camera")
        data = skill_forge._study()
        data["camera_learned"] = name
        skill_forge.learning._save(skill_forge.STUDY_FILE, data)
        return item
    except Exception as exc:
        log_info(f"Eyes: couldn't learn about the camera: {exc}")
        return None


_PULL = {"at": 0.0, "busy": False}


def _get_picture_model() -> None:
    """You said yes to the small picture model: Silva asks Ollama to download it (once, in the background)."""
    wanted = str(load_config().get("vision_pull_model", "moondream") or "")
    if not wanted or _PULL["busy"] or time.time() - _PULL["at"] < 6 * 3600:
        return
    _PULL.update(at=time.time(), busy=True)

    def pull() -> None:
        try:
            import requests

            url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
            log_info(f"Eyes: downloading the picture model {wanted} through Ollama (one time).")
            response = requests.post(f"{url}/api/pull", json={"name": wanted, "stream": False}, timeout=(5, 3600))
            response.raise_for_status()
            log_info(f"Eyes: picture model {wanted} is ready.")
        except Exception as exc:
            log_info(f"Eyes: couldn't download {wanted} yet (is Ollama running?): {exc}")
        finally:
            _PULL["busy"] = False

    threading.Thread(target=pull, name="silva-pull-picture-model", daemon=True).start()


_STUDY = {"at": 0.0, "noted": False}


def study_library() -> dict | None:
    """One saved picture: work out exactly what it is (make, model) with a small local picture model,
    then look it up. Runs a few minutes apart, while you're away or asleep; nothing leaves your PC except the
    look-up of the name it found."""
    import base64

    from silva import low_power

    if low_power.on():
        return None  # it runs the picture model on the processor: not in low power mode
    try:
        from silva.memory import skill_forge

        if skill_forge.only_when_asked():
            return None  # she only studies when you ask
    except Exception:
        pass
    if time.time() - _STUDY["at"] < float(load_config().get("vision_study_seconds", 300)):
        return None
    failed = _STUDY.setdefault("failed", {})
    waiting = sorted((m for m in LIBRARY.glob("*/*.meta.json") if not m.with_name(m.name.replace(".meta.json", ".info.json")).exists()
                      and failed.get(m.name, 0) < 2), key=lambda m: m.stat().st_mtime)  # two tries per picture, then leave it
    if not waiting:
        return None
    _STUDY["at"] = time.time()
    model = _picture_model()
    if not model:
        _get_picture_model()
        if not _STUDY["noted"]:
            _STUDY["noted"] = True
            log_info("Eyes: pictures are waiting to be identified, but no local picture model is installed "
                     "(say: ollama pull moondream).")
        return None
    meta_path = waiting[0]
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    picture = meta_path.with_name(meta["id"] + ".jpg")
    if not picture.exists():
        meta_path.unlink()
        return None
    prompt = (f"This is a photo of a {meta['label']}. What exactly is it? Reply only with JSON like "
              '{"name": "short name", "make": "brand or unknown", "model": "model or unknown", "about": "one useful fact"}.')
    try:
        import requests

        from silva.commands.ollama_limits import OllamaGuard, performance
        from silva.gpu_policy import ollama_options

        perf = performance()
        url = str(load_config().get("ollama_url") or "http://localhost:11434").rstrip("/")
        with OllamaGuard(perf):
            response = requests.post(f"{url}/api/generate", json={
                "model": model, "prompt": prompt, "stream": False, "format": "json", "keep_alive": "1m",
                "images": [base64.b64encode(picture.read_bytes()).decode("ascii")],
                "options": ollama_options({"num_predict": 300, "temperature": 0.1}, model)}, timeout=(5, 300))
        response.raise_for_status()
        info = json.loads(response.json().get("response") or "{}")
    except Exception as exc:
        failed[meta_path.name] = failed.get(meta_path.name, 0) + 1
        log_info(f"Eyes: couldn't identify {picture.name}: {exc}")
        return None
    make, mdl = str(info.get("make") or "").strip(), str(info.get("model") or "").strip()
    name = " ".join(x for x in (make if make.lower() != "unknown" else "", mdl if mdl.lower() != "unknown" else "") if x)
    name = (name + " " + meta["label"]).strip() if name else str(info.get("name") or meta["label"]).strip()
    info = {"name": name[:80], "make": make, "model": mdl, "about": str(info.get("about") or "")[:240], "by": model,
            "t": time.time()}
    meta_path.with_name(meta["id"] + ".info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    try:  # what she knows about the things around you becomes a skill she can answer from
        from silva.memory import learning, skill_forge

        skill_forge.queue_skill("things around me", [{"text": f"The {meta['label']} I've seen is a {name}. {info['about']}".strip(),
                                                    "source": f"my eyes ({model})"}], by="me", why="what I've seen around you")
        learning.record("vision", ok=True, alone=True)
    except Exception:
        pass
    return info


def answer_light(state: dict) -> str:
    light = (state.get("background") or {}).get("light") or "fine"
    return {"dark": "Yeah, it's pretty dark. I can barely see you.", "dim": "It's a bit dim, but I can see okay.",
            "bright": "No, it's nice and bright."}.get(light, f"The light looks {light}.")


def answer_overview(state: dict) -> str:
    parts = [answer_who(state)]
    held = state.get("held") or []
    if held:
        parts.append(answer_holding(state))
    things = (state.get("background") or {}).get("things") or []
    if things:
        parts.append("Around you: " + _join([_a(t) for t in things[:6]]) + ".")
    return " ".join(parts)


def holding_now() -> tuple[str, bool]:
    """What you're holding, looking closely first (a quick zoom on it) if she isn't already sure."""
    state = read_state()
    if not (state and state.get("ok") and not state.get("paused")):
        if start(remember=False) != "on":
            return "", False
        state = wait_for_sight()
        if not state or not state.get("ok"):
            return "", False
    if not state.get("held") and not any(g.get("taught") for g in state.get("hand_guess") or []):
        result = send_command("look", timeout=8.0, where="held")  # a close look by your hands, or beside your face
        found = (result or {}).get("found") or []
        if found:
            _TRAIN.update(look=result, until=time.time() + 120, confirm=None)
            best = max(found, key=lambda f: (f.get("pct", 0), f["guesses"][0][1] if f["guesses"] else 0))
            if best.get("taught"):
                return (f"That's {best['taught'].replace('my ', 'your ', 1)} {best['where']}, {best['pct']}% sure.", True)
            if best["guesses"]:
                g, pr = best["guesses"][0]
                _TRAIN["guess"] = {"name": g, "file": best["file"], "until": time.time() + 30}
                close = f" It looks a bit like your {best['maybe']} ({best['pct']}%)." if best.get("maybe") and best.get("pct", 0) >= 30 else ""
                return (f"Something {best['where']}: my best guess is {_a(g)}, {int(pr * 100)}% sure.{close} "
                        "Tell me what it is and I'll remember it.", True)
        state = read_state() or state
    return answer_holding(state), True


def describe_now(question: str = "") -> tuple[str, bool]:
    """What she sees right now, from her vision program (the live tracking), not a one-off camera snapshot.
    Opens her eyes first if they're closed. Returns (answer, ok); ok=False means the eyes couldn't look."""
    state = read_state()
    if not (state and state.get("ok") and not state.get("paused")):
        if start(remember=False) != "on":
            return "", False
        state = wait_for_sight()
        if not state or not state.get("ok") or state.get("paused"):
            return "", False
    q = str(question or "").lower()
    if _HOLDING.search(q):
        return holding_now()
    parts = [answer_overview(state)]
    people = state.get("people") or []
    if people and any((p.get("expression") or {}) for p in people):
        mood = answer_expression(state)
        if not mood.startswith("I can't"):
            parts.append(mood)
    mc = state.get("motion_capture") or {}
    if mc.get("taught") or mc.get("label"):
        parts.append(answer_doing(state))
    moving = state.get("moving_objects") or []
    if moving:
        parts.append("Moving: " + _join([_a(str(m.get("label", "something"))) for m in moving[:3]]) + ".")
    if re.search(r"\b(?:hold|holding|hand)\b", q) and not state.get("held"):
        parts.append("Your hands look empty to me.")
    hands = len(state.get("hands") or [])
    if hands and not state.get("held"):
        parts.append(f"I can see {hands} hand{'s' if hands != 1 else ''}.")
    return " ".join(x for x in parts if x).strip(), True


def status_line() -> str:
    if _S.get("setup") is not None and _S["setup"].is_alive():
        return "I'm still setting up hand tracking. It's a one-time download."
    if not running():
        return "My eyes are off. Say turn on your eyes."
    state = read_state(max_age=5.0)
    if not state:
        return "My eyes are starting up."
    if state.get("paused"):
        return "Another camera feature is using the webcam right now; my eyes will look again when it's done."
    if not state.get("ok"):
        return state.get("error") or "My eyes can't see anything right now."
    missing = state.get("missing") or {}
    have = [name for name in ("faces", "hands", "objects") if name not in missing]
    text = f"My eyes are on. I'm tracking {_join(have) or 'movement only'}"
    slow = float(state.get("slow", 1) or 1)
    reason = state.get("slow_reason") or ""
    if reason == "game":
        text += ", slowed right down because a game is fullscreen"
    elif slow > 1.5:
        text += ", slowed down a little to stay light on your PC"
    text += "."
    if missing:
        text += " Not working: " + _join([f"{k} ({v[:60]})" for k, v in missing.items()]) + "."
    return text


# ------------------------------------------------------------------ teaching faces
def send_command(cmd: str, timeout: float = 9.0, **data) -> dict | None:
    job_id = f"{time.time():.3f}"
    try:
        RESULT.unlink()
    except OSError:
        pass
    COMMAND.write_text(json.dumps({"id": job_id, "cmd": cmd, **data}), encoding="utf-8")
    end = time.time() + timeout
    while time.time() < end:
        try:
            result = json.loads(RESULT.read_text(encoding="utf-8"))
            if result.get("id") == job_id:
                return result
        except Exception:
            pass
        time.sleep(0.2)
    return None


# ------------------------------------------------------------------ voice
_EYES = r"(?:your )?(?:eyes|vision|webcam tracking|tracking camera)"
_ON = re.compile(rf"(?:turn on|switch on|open|start|enable|wake up) {_EYES}|start (?:watching|looking)(?: the room)?|"
                 rf"{_EYES} on|can you open your eyes|use your eyes")
_OFF = re.compile(rf"(?:turn off|switch off|close|stop|disable|shut) {_EYES}|stop (?:watching|looking)(?: at me)?|{_EYES} off")
_HUD_ON = re.compile(r"(?:show|open|bring up|pull up|turn on|start)(?: me)? (?:the |your |my )?(?:hud|heads up display|"
                     r"tracking (?:display|screen|brackets|overlay))")
_HUD_OFF = re.compile(r"(?:hide|close|turn off|stop|get rid of) (?:the |your |my )?(?:hud|heads up display|"
                      r"tracking (?:display|screen|brackets|overlay))")
_HOLDING = re.compile(r"(?:what(?:'s| is| am i| do i have| have i got)|can you see what i'?m|do you see what i'?m|tell me what i'?m)\s*"
                      r"(?:holding|in my hands?|got in my hands?|carrying|have in my hands?)|what(?:'s| is) this in my hand|"
                      r"what am i holding up")
_WHO = re.compile(r"who(?:'s| is| are)? (?:here|there|in (?:the|this) room|with me|in front of (?:you|the camera)|on (?:the )?camera)|"
                  r"who do you see|who can you see|is (?:anyone|anybody|someone) (?:here|there|in the room|with me|behind me)|"
                  r"how many (?:people|persons|faces) (?:are|do you see|can you see|are there)|can you see me|do you see me|"
                  r"do you recogni[sz]e (?:me|my face|them|him|her|this person)|who(?:'s| is) (?:this|that) (?:person|guy|girl)")
_MOVING = re.compile(r"am i moving|(?:is|are) (?:anything|anyone|something|someone) moving|do you see (?:any )?movement|"
                     r"is there (?:any )?movement")
_GESTURE = re.compile(r"what (?:gesture|sign|hand sign)(?: am i (?:making|doing|showing|holding up))?|"
                      r"what am i doing with my hands?|what(?:'s| is) my hand doing")
_FINGERS = re.compile(r"how many fingers(?: am i holding up| do i have up| am i showing| are up)?")
_BACKGROUND = re.compile(r"what(?:'s| is) (?:behind me|in the background|around me)|what do you see (?:behind me|in the background|around me)|"
                         r"what(?:'s| is) in the room|describe (?:the room|my room|what(?:'s| is) behind me)")
_LIGHT = re.compile(r"is it (?:too )?(?:dark|bright|dim)(?: in here| in (?:the|my) room)?|how(?:'s| is) the (?:lighting|light)")
_OVERVIEW = re.compile(r"(?:what do you see|what can you see|describe what you see|what are you (?:looking at|seeing)|"
                       r"what do you see (?:in front of you|through (?:the|your) (?:camera|webcam|eyes))|"
                       r"what do you see (?:on|in) (?:the |my )?(?:camera|webcam|live vision)|look at me|"
                       r"can you see anything|do you see anything|what(?:'s| is) in front of (?:you|the camera)|what are you watching|"
                       r"what(?:'s| is) on (?:the |your )?(?:camera|visual|visuals|vision)|tell me what you see|what you see)"
                       r"(?: right now| now| at the moment)?(?: (?:in|on|through) (?:the |your )?(?:visuals?|vision|hud|camera|webcam|eyes|feed))?"
                       r"(?: right now| now)?")
_APPEARANCE = re.compile(r"what do i look like|how do i look|what am i wearing|what colou?r (?:is my|am i wearing|shirt)|"
                         r"describe (?:me|how i look|my appearance)")
# Silva's first camera feature ("live vision") now opens these eyes instead
_OLD_START = re.compile(r"\b(?:start|begin|turn on|enable)\b.{0,24}\b(?:live vision|person tracking|body tracking|webcam tracking|"
                        r"track people|watch the room|track the room)\b")
_OLD_STOP = re.compile(r"\b(?:stop|end|turn off|disable)\b.{0,24}\b(?:live vision|person tracking|body tracking|webcam tracking|"
                       r"track people|watch the room|track the room)\b")
_OLD_STATUS = re.compile(r"what(?:'s| is) live vision (?:seeing|tracking)|live vision status|"
                         r"who do you see (?:on|in) (?:the |my )?(?:live vision|webcam|camera)")
_STATUS = re.compile(r"(?:are|is) (?:your )?(?:eyes|vision) (?:on|open|working|off|closed)|how(?:'s| are| is) your (?:eyes|vision)(?: doing| working)?|"
                     r"(?:your )?(?:eyes|vision) status|can you see right now")
_REMEMBER_ME = re.compile(r"(?:remember|learn|save|memori[sz]e) my face")
_REMEMBER = re.compile(r"(?:remember|learn|save|memori[sz]e) (?:this|that|their|his|her|the) (?:face|person) as (.+)|"
                       r"(?:remember|learn) (.+?)'?s face")
_THIS_IS_ME = re.compile(r"^(?:this|that|it)(?: one)? (?:is|'s) me$|^(?:it'?s|its|that'?s|thats|this is) me(?: right here| here| silva)?$|"
                         r"^(?:i'?m|i am) (?:the one|right here|over here)(?: on the (?:left|right))?$")
_THIS_IS = re.compile(r"^(?:and )?(?:this|that|he|she|the (?:person|guy|girl|man|woman|kid|one)"
                      r"(?: (?:next to|beside|behind|with) me| on the (?:left|right))?)(?: one)?(?: is|'s|s) "
                      r"(?:my (?P<rel>[a-z]+(?: [a-z]+)?) )?(?P<name>[a-z][a-z' -]{1,30})$")
_NOT_A_NAME = {"it", "me", "cool", "weird", "great", "good", "bad", "fine", "nice", "right", "wrong", "true", "false", "funny", "crazy",
               "awesome", "it", "that", "this", "what", "not", "so", "too", "how", "why", "okay", "ok", "enough", "done", "all",
               "really", "pretty", "a", "an", "the", "just", "kind", "sort", "amazing", "perfect", "wild", "interesting"}
_ZOOM = re.compile(r"zoom (in|out)(?: (?:more|a bit|a little|some))?(?: on (?:my |the |your )?(face|hand|hands|me|what i'?m holding|it|this))?|"
                   r"(?:reset|normal|full) (?:the )?(?:zoom|view)|zoom (?:all the way )?(?:back )?out(?: all the way)?|"
                   r"(?:pan|move|look|turn)(?: the camera| your camera| the view)? (left|right|up|down)")
_CAMERA_Q = re.compile(r"what (?:camera|webcam) (?:do you have|are you using|is (?:that|this|yours))|what can (?:your|the|my) (?:camera|webcam) do|"
                       r"(?:learn|find out|look up|tell me) (?:about |everything about )?(?:your|the|my) (?:camera|webcam)|"
                       r"what are (?:your|the) camera(?:'s)? features")
_FORGET = re.compile(r"forget (.+?)'?s face|forget (?:the )?face (?:of|for|called) (.+)")
_NOT_EYES = re.compile(r"\b(screen|monitor|desktop|window|picture|photo|image|room|wall|door|distance)\b")
_SIZE = re.compile(r"\b(?:measure|how (?:big|long|tall|wide|large|small)|what size|dimensions|size of)\b.*\b(?:this|that|it|holding|hand|thing|object)\b|"
                   r"^(?:measure (?:this|that|it)|how big is (?:this|that|it))$")
_WHAT_ITEM = re.compile(r"what (?:make|model|brand|kind|type) (?:is|of) (?:this|that|it)|what exactly is (?:this|that)|"
                        r"what is this exactly|which (?:model|brand) is (?:this|that)")
_FACE_LOOK = re.compile(r"(?:am i|do i look) (?:smiling|happy|sad|angry|upset|mad|tired|surprised)|what(?:'s| is) my (?:face|expression|mood)|"
                        r"how(?:'s| is) my (?:face|expression)|can you (?:read|see) my (?:face|expression)")


def _say(assistant, line: str) -> None:
    try:
        assistant.say(line, interruptible=False)
    except TypeError:
        assistant.say(line)


def _looked(assistant) -> dict | None:
    """Fresh sight, opening her eyes for a moment first if they're closed."""
    state = read_state()
    if state and state.get("ok") and not state.get("paused"):
        return state
    result = start(remember=False)
    if result == "setting_up":
        _say(assistant, "I'm setting up my eyes for the first time. That's a one-time download, give me about a minute and ask again.")
        return None
    if result == "failed":
        _say(assistant, "My eyes wouldn't start. I've written what went wrong to my log.")
        return None
    _say(assistant, "Let me look.")
    state = wait_for_sight()
    if not state or not state.get("ok"):
        _say(assistant, (state or {}).get("error") or "I couldn't get a picture from the webcam.")
        return None
    if state.get("paused"):
        _say(assistant, "Another camera feature is using the webcam right now.")
        return None
    return state


# ------------------------------------------------------------------ vision training (you tell her what she sees)
TRAINING = VDIR / "training"
_TRAIN: dict = {"look": None, "until": 0.0, "confirm": None}
_SHOW_VIEW = re.compile(
    r"(?:show|let|can i|could i|i want to|i wanna|open|pull up|bring up|put up|display|give me)\b.{0,20}?"
    r"(?:what you(?:'re| are)? (?:see|seeing|looking at|can see)|what your (?:eyes|camera) (?:see|sees|are seeing)|"
    r"your (?:view|vision|eyes|eye view|camera view|point of view|pov)|the (?:camera|vision|eye|eyes) view|"
    r"through your eyes|what the camera (?:sees|is seeing)|your camera|the camera feed|your feed|the vision)")
_LOOK_AT = re.compile(r"what(?:'s| is) (?:that|this) (?:thing )?(?:behind me|in my hand|i'?m holding|i'?m pointing at)|"
                      r"what am i pointing at|what(?:'s| is) (?:this|that)(?: thing)?$|what(?:'s| is) (?:on|over) (?:there|the wall)|"
                      r"what(?:'s| is) behind me|what do you see behind me|what(?:'s| is) in the background")
_DOING = re.compile(r"what am i doing$|what am i doing (?:right )?now|what move (?:is this|am i doing|was that)|what (?:was|is) that move|"
                    r"what motion (?:is this|am i doing)|what (?:do you|did you) see me do(?:ing)?|what(?:'s| is) my move")
_NAMING = re.compile(r"^(?:(?:no|nope|actually|wrong|note|okay|ok|so|well|and|alright|yeah|yes|um|uh)[,.]? )*(?:that'?s|thats|that is|it'?s|its|it is|those are|this is|they'?re|"
                     r"(?:the )?(?:thing|one|stuff) (?:on|in|at|behind)(?: the| my)? [a-z ]{2,20} is)"
                     r"(?: called| a picture of| a photo of)? (?P<what>.+?)(?: on (?:my|the) (?P<side>left|right))?$")
_DOING_NAME = re.compile(r"^(?:no,? |actually,? )?(?:i'?m|i am) (?:doing |just )?(?P<what>[a-z][a-z' -]{2,40})$|"
                         r"^(?:no,? )?(?:that'?s|thats|that is|it'?s|its|it is)(?: called| a| an| the)? (?P<what2>[a-z][a-z' -]{2,40})$")
_YES_RE = re.compile(r"(?:yes|yeah|yep|yup|correct|right|that'?s right|exactly|you got it|sure)(?: silva)?")
_NO_RE = re.compile(r"(?:no|nope|nah|wrong|not quite)(?: silva)?")


_TAIL = re.compile(r",?\s+(?:so|which|that|who|because|cause|cuz|but|where|when|i use|i'?m|you|right now|"
                   r"and (?:i|it|it'?s|that|that'?s|you|so|then|we|this|they|my|now|also|what)\b)\b.*$")
_COLOR_TAIL = re.compile(r",?\s+(?:that'?s|that is|which is|it'?s|its)\s+(?P<c>[a-z]+(?: and [a-z]+)?)\s*$")


def clean_name(raw: str) -> tuple[str, str]:
    """"golf ball that's orange" -> ("golf ball", "orange"); "the microphone that I'm talking to you with" ->
    ("the microphone", ""); "the back of the computer, so that's your brain" -> ("the back of the computer", "")."""
    raw = raw.strip(" .,")
    extra = ""
    m = _COLOR_TAIL.search(raw)
    if m:
        extra, raw = m.group("c"), raw[:m.start()]
    raw = _TAIL.sub("", raw).strip(" .,")
    raw = re.sub(r"(?:,| and| so| but)+$", "", raw).strip(" .,")
    return raw, extra


def _spot(t: str) -> str:
    """"on the bottom right" -> "spot:bottom-right" (as you see it on the visual), "" if no spot is named."""
    m = re.search(r"\b(?:on|in|at|to|over)? ?(?:the )?(?:(?P<v>top|upper|bottom|lower|middle|center|centre)[ -]?)?"
                  r"(?P<h>left|right|middle|center|centre)?(?: (?:side|corner|part|bit|area|edge))?$", t)
    if not m or not (m.group("v") or m.group("h")):
        m = re.search(r"\b(?P<v>top|upper|bottom|lower)(?: (?P<h>left|right))?\b|\b(?:on|to) the (?P<h2>left|right)\b", t)
        if not m:
            return ""
        h = m.groupdict().get("h") or m.groupdict().get("h2") or ""
        v = m.groupdict().get("v") or ""
    else:
        v, h = m.group("v") or "", m.group("h") or ""
    v = {"upper": "top", "lower": "bottom", "center": "middle", "centre": "middle"}.get(v, v)
    h = {"center": "middle", "centre": "middle"}.get(h, h)
    return f"spot:{v}-{h}" if (v or h) else ""


def _pictures_of(name: str) -> int:
    folder = TRAINING / "things" / re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
    return len(list(folder.glob("*.jpg"))) if folder.exists() else 0


def _name_for(raw: str) -> tuple[str, str]:
    """"my guitar" -> ("my guitar", "your guitar"); "a poster" -> ("poster", "a poster")."""
    raw = raw.strip(" .")
    if raw.startswith("my "):
        return raw, "your " + raw[3:]
    bare = re.sub(r"^(?:a|an|the|some)\s+", "", raw)
    return bare, _a(bare) if not bare.endswith("s") else bare


def _look(assistant, where: str) -> bool:
    if not running():
        start(remember=False)
        wait_for_sight(10)
    result = send_command("look", timeout=10.0, where=where)
    if not result or not result.get("found"):
        _say(assistant, (result or {}).get("message") or "I couldn't get a good look.")
        return True
    found = result["found"]
    _TRAIN.update(look=result, until=time.time() + 120, confirm=None, where=where, guess=None)
    taught = [f for f in found if f.get("taught")]
    sure = [f for f in found if f["guesses"] and f["guesses"][0][1] >= 0.3]
    if taught:
        f = taught[0]
        _say(assistant, f"{f['where'].capitalize()} is {f['taught'].replace('my ', 'your ', 1)}.")
        try:
            from silva.memory import learning

            learning.record("vision", ok=True)
        except Exception:
            pass
        return True
    if sure:
        best = max(sure, key=lambda f: f["guesses"][0][1])
        guess = best["guesses"][0][0]
        _say(assistant, f"{best['where'].capitalize()}, I think there's {_a(guess)}. Is that right? If not, tell me what it is.")
        _TRAIN["guess"] = {"name": guess, "file": best["file"], "until": time.time() + 30}
        return True
    _say(assistant, "I'm not sure what that is. Tell me what it is and I'll remember it.")
    return True


def _save_thing(name: str, file: str, extra: str = "") -> bool:
    import shutil

    src = TRAINING / "pending" / file
    if not src.with_suffix(".jpg").exists():
        return False
    folder = TRAINING / "things" / re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = str(int(time.time() * 1000))
    for ext in (".jpg", ".npy"):
        shutil.copy2(src.with_suffix(ext), folder / f"{stamp}{ext}")
    (folder / f"{stamp}.json").write_text(json.dumps({"name": name, "time": time.time(), "from": file, "note": extra}), encoding="utf-8")
    try:
        from silva.memory import learning

        learning.record("vision", ok=True)
    except Exception:
        pass
    return True


def _pick_region(side: str) -> dict | None:
    look = _TRAIN.get("look") or {}
    found = look.get("found") or []
    if side:
        for f in found:
            if side in f["where"]:
                return f
    return max(found, key=lambda f: f["guesses"][0][1] if f["guesses"] else 0, default=None)


def _training(assistant, t: str) -> bool:
    """You telling her what she's looking at (or what move you're doing), and her checking she got it."""
    pending = _TRAIN.get("confirm")
    if pending and time.time() < _TRAIN["until"]:
        if _YES_RE.fullmatch(t):
            _TRAIN["confirm"] = None
            if pending["kind"] == "thing":
                ok = _save_thing(pending["name"], pending["file"])
            else:
                from silva.vision import motion

                frames = (json.loads((TRAINING / "pending_motion.json").read_text(encoding="utf-8")) or {}).get("frames") or []
                ok = motion.teach(CONFIG_DIR, pending["name"], frames)
            _say(assistant, f"Got it: {pending['say']}. I'll remember it." if ok else
                 "I couldn't keep that one, I didn't get a clear enough look. Try again.")
            return True
        if _NO_RE.fullmatch(t):
            _TRAIN["confirm"] = None
            _say(assistant, "Okay, what is it then?")
            return True
    if time.time() < _TRAIN["until"] and _TRAIN.get("look") and _TRAIN["look"].get("motion"):
        m = _DOING_NAME.match(t)
        if m:
            name = (m.group("what") or m.group("what2")).strip()
            _TRAIN["confirm"] = {"kind": "motion", "name": name, "say": f"that move is {name}", "file": ""}
            _say(assistant, f"So that move is {name}? Yes or no.")
            return True
    if time.time() < _TRAIN["until"] and _TRAIN.get("look") and not _TRAIN["look"].get("motion"):
        if _YES_RE.fullmatch(t) and _TRAIN.get("guess") and time.time() < _TRAIN["guess"]["until"]:  # her guess was right
            guess = _TRAIN.pop("guess")
            _save_thing(guess["name"], guess["file"])
            _say(assistant, f"Great, I'll remember that's {_a(guess['name'])}.")
            return True
        m = _NAMING.match(t)
        if m and time.time() < _TRAIN["until"] - 30:  # within a minute and a half of her look
            what, extra = clean_name(m.group("what"))
            core = re.sub(r"^(?:the|a|an|some|this|that) ", "", what)
            if what and core and core.split()[0] not in _NOT_A_NAME and len(what.split()) <= 7:
                guess = _TRAIN.get("guess") if _TRAIN.get("guess") and time.time() < _TRAIN["guess"]["until"] + 60 else None
                region = _pick_region(m.group("side") or "")
                if guess and not m.group("side"):  # you're correcting her guess: it's that spot she means
                    region = next((f for f in (_TRAIN["look"].get("found") or []) if f["file"] == guess["file"]), region)
                if region is not None:
                    from silva.knowledge import items

                    parsed = items.parse(what)
                    name, say = _name_for(parsed["name"] if parsed["name"] and not what.startswith("my ") else what)
                    if what.startswith("my ") and parsed["name"]:
                        name, say = parsed["name"], "your " + parsed["name"][3:]
                    ok = _save_thing(name, region["file"], extra)
                    if ok:
                        try:
                            from silva.vision import teach

                            folder = TRAINING / "things" / re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
                            newest = max(folder.glob("*.jpg"), key=lambda p: p.stat().st_mtime, default=None)
                            if newest is not None:
                                teach.remember_save(name, f"{folder.name}/{newest.stem}", region["where"])
                        except Exception:
                            pass
                    _TRAIN.update(guess=None, until=time.time() + 120)
                    brain = bool(re.search(r"\byour brain\b", t))
                    if brain:
                        try:
                            from silva.memory import my_brain

                            my_brain.note("identity", f"{name} (seen {region['where']}) is my brain")
                        except Exception:
                            pass
                    count = _pictures_of(name)
                    _say(assistant, (f"Got it, {region['where']} is {say}" + (f" ({extra})" if extra else "")
                                     + (", my brain" if brain else "") + ". Saved: I'll know it by its shape"
                                     + (" and colour" if not extra else f" and that {extra} colour")
                                     + (f". That's {count} pictures of it now." if count > 1 else ". If that's wrong, just say no."))
                         if ok else "I couldn't keep that one, I didn't get a clear enough look. Ask me again.")
                    return True
    return False


_HOLD_NAME = re.compile(
    r"^(?:(?:no|nope|actually|okay|ok|so|well|note|alright|um|uh|yeah|yes|hey|look)[,.]? )*"
    r"(?:this is|this'?s|that'?s|thats|that is|it'?s|its|it is|i'?m holding|i am holding|i'?m holding up|i have|i got|"
    r"i'?ve got|here'?s|this one is|this thing is|that thing is|"
    r"(?:save|remember|store|learn) (?:this|it|that) as|call (?:this|it|that)|"
    r"(?:what|the thing|the object|the item|the stuff|this thing|that thing)(?: that)? (?:i'?m|i am) (?:holding|holding up|showing you|"
    r"carrying|holding right now|showing)(?: right now| now)?(?: in (?:my )?(?P<hand1>left |right )?hands?)?(?: right now| now)? is|"
    r"(?:the thing|the object|the item|what'?s|what is|the stuff)(?: that'?s| that is)? in my (?P<hand2>left |right )?hands?"
    r"(?: right now| now)? is|in my (?P<hand3>left |right )?hands? (?:is|i have|i'?ve got|i'?m holding))"
    r"(?: called| a| an| the)? (?P<what>[a-z0-9][a-z0-9' ,&-]{1,70})$")
_NOT_HELD = {"headache", "cold", "fever", "cough", "cramp", "plan", "date", "job", "meeting", "appointment", "class", "test",
             "game", "party", "shift", "dog", "cat", "car", "house", "friend", "girlfriend", "boyfriend", "wife", "husband", "kid",
             "pain", "rash", "bruise", "cut", "scratch", "hangover", "minute", "second", "moment", "lot", "bit", "feeling", "point"}
_HAND_TAIL = re.compile(r",? (?:in|with) my (?P<side>left|right)? ?hand$")
_PEOPLE_WORDS = {"brother", "sister", "mom", "mother", "dad", "father", "son", "daughter", "wife", "husband", "friend", "girlfriend",
                 "boyfriend", "cousin", "uncle", "aunt", "grandma", "grandpa", "kid", "baby", "boss", "roommate", "neighbor", "me"}


def _holding_context() -> bool:
    """Your hands (or something in them) are in view, or you just asked what you're holding."""
    state = read_state() if running() else None
    if not state or not state.get("ok"):
        return False
    return bool(state.get("held") or state.get("hand_guess") or state.get("hands")) or (
        bool(_TRAIN.get("look")) and time.time() < float(_TRAIN.get("until", 0)))


def _name_held(assistant, t: str) -> bool:
    """"this is my multimeter" while you hold it: she saves a picture to her trainer and her library right away,
    then says what she saved, so you can say "no, that's not it" if she got it wrong."""
    m = _HOLD_NAME.match(t)
    if not m:
        return False
    raw = m.group("what")
    side = (m.group("hand1") or m.group("hand2") or m.group("hand3") or "").strip()
    tail = _HAND_TAIL.search(raw)
    if tail:
        side, raw = side or (tail.group("side") or ""), raw[:tail.start()]
    what, extra = clean_name(raw)
    if not what:
        return False
    words = what.split()
    if _TRAIN.get("look") and _TRAIN.get("where", "held") not in ("held", "this") and time.time() < float(_TRAIN.get("until", 0)) - 30:
        return False  # you're naming the spot she just looked at, not something in your hand
    core = re.sub(r"^(?:the|a|an|some|this|that) ", "", what).split() or [""]
    if core[0] in _NOT_A_NAME or len(words) > 7 or (words[0] == "my" and len(words) > 1 and words[1] in _PEOPLE_WORDS) \
            or words[0] in _PEOPLE_WORDS:
        return False
    from silva.knowledge import items

    parsed = items.parse(what)
    loose = re.match(r"^(?:(?:no|okay|ok|so|well|yeah|yes)[,.]? )*(?:i have|i got|i'?ve got|here'?s)\b", t)
    if loose and (not parsed["known"] or parsed["kind"] in _NOT_HELD):
        return False  # "I have a question", "I've got a headache": not something in your hand
    about_hand = bool(side or re.search(r"\b(?:holding|in my (?:left |right )?hands?)\b", t))
    if not _holding_context():
        if about_hand and running():  # eyes on, just no hand in view this second: try anyway (she zooms in on your hand)
            pass
        elif about_hand:
            _say(assistant, "My eyes are off, so I can't see it. Say turn on your eyes, hold it up, and tell me again.")
            return True
        else:
            return False
    if extra and extra not in parsed["colours"]:
        parsed["colours"].append(extra)
        parsed["name"] = parsed["name"] if parsed["name"].startswith("my ") else f"{extra} {parsed['name']}"
    name = parsed["name"] or what
    say = ("your " + name[3:]) if name.startswith("my ") else _a(name)
    result = send_command("save_thing", timeout=8.0, name=name, where=f"{side} hand" if side else "")
    if not result or not result.get("ok"):
        _say(assistant, (result or {}).get("message") or "I couldn't get a good look at it. Hold it a bit closer and say it again.")
        return True
    _TRAIN.update(look=None, confirm=None, guess=None)
    try:
        from silva.vision import teach

        teach.remember_save(name, str(result.get("file") or ""), str(result.get("where") or ""))
    except Exception:
        pass
    count = int(result.get("samples") or 1)
    fixed = parsed.get("fixed")
    _say(assistant, (f"I heard \"{fixed[0]}\", but I think you mean {fixed[1]}. " if fixed else "")
         + f"Got it, saved: that's {say}" + (f" {str(result.get('where') or '')}" if side else "")
         + ". I'll know it by its name, shape and colour. "
         + (f"I have {count} pictures of it now, so I'm {result.get('pct', 0)}% sure of it."
            if count > 1 else "If I got that wrong, just say no, or say look it up to check a picture of it."))
    try:
        from silva import screen_link
        from silva.memory import learning

        learning.record("vision", ok=True)
        screen_link.send("vision_training")
    except Exception:
        pass
    return True


# ------------------------------------------------------------------ panels: the periodic table, the face overlay, pausing
PANELS = VDIR / "panels.json"
_TABLE_ON = re.compile(r"^(?:(?:can you|could you|please|silva|hey silva|ok|okay|now|go ahead and|i want to|let me)[\s,]+)*"
                       r"(?:show|open|bring up|pull up|display|put up|give me|let me see|see|load|throw up|pop up)(?: me)?(?: the| a| your)? "
                       r"(?:periodic table(?: of (?:the )?elements)?|table of (?:the )?elements|elements(?: table| chart)?|element (?:chart|table)|"
                       r"chemistry table|chart of (?:the )?elements)(?P<where> (?:on|in) (?:the |your )?(?:glass(?: window)?|mirror|visual|vision|both))?"
                       r"(?: please| for me| now)?$")
_TABLE_OFF = re.compile(r"^(?:close|hide|put away|get rid of|turn off|remove|take down|dismiss)(?: the| your)? (?:periodic table|"
                        r"table of (?:the )?elements|elements(?: table| chart)?|element (?:chart|table)|chemistry table)(?: please| now)?$")
_ELEMENT_Q = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:tell me about|what(?:'s| is)|show me|look up|highlight|find|"
                        r"info on|information on|facts about|give me|explain|what do you know about|pull up)(?: the)?(?: element| elements)? "
                        r"(?P<what>[a-z][a-z ,+]{0,60}?)(?: on the (?:periodic )?table| element)?$")
_FACE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?P<verb>hide|turn off|remove|stop showing|don'?t show|get rid of|"
                   r"take off|show|turn on|bring back|put back|start showing|show me)(?: my| the| your)? face(?: tracking| box| boxes| "
                   r"brackets| mesh| outline| overlay| lines| points| dots)?(?: again)?(?P<where> (?:on|in|from) (?:the |your )?"
                   r"(?:glass(?: window)?|mirror|visual|vision|both))?(?: again| please| for now)?$")
_PAUSE = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:pause|pose|paws|freeze|hold)(?: the| your)? (?:vision|visual|eyes|"
                    r"camera|tracking|feed)(?: for (?:a |now)?(?:second|sec|minute|bit|now|moment))?(?: please)?$")
_RESUME = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:resume|unpause|un pause|continue|unfreeze|restart|start)"
                     r"(?: the| your)? (?:vision|visual|eyes|camera|tracking|feed)(?: again)?(?: please)?$")


def _panels() -> dict:
    try:
        return json.loads(PANELS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _set_panels(**changes) -> dict:
    data = _panels()
    for k, v in changes.items():
        if isinstance(v, dict):
            data.setdefault(k, {}).update(v)
        else:
            data[k] = v
    if "plain" not in changes and (any((changes.get("hands") or {}).values()) or (changes.get("periodic") or {}).get("on")):
        data["plain"] = {}  # you asked for something new on it: the mirror stops being plain
    VDIR.mkdir(parents=True, exist_ok=True)
    tmp = PANELS.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(PANELS)
    return data


def _which_window(text: str) -> str:
    if re.search(r"\bboth\b", text):
        return "both"
    if re.search(r"\b(?:glass|mirror)\b", text):
        return "glass"
    if re.search(r"\b(?:visual|vision)\b", text):
        return "visual"
    return "glass" if hud_running("glass") and not hud_running("visual") else "visual"


# hand modes on the glass window (or the visual if you say so): silva/vision/hand_play.py
_LEAD = r"^(?:(?:can you|could you|please|silva|hey silva|ok|okay|now|so|go ahead and|i want you to)[\s,]+)*"
_WHERE = r"(?P<where>(?: (?:on|in|from) (?:the |your )?(?:glass(?: window)?|mirror|visual|vision|screen|both))?)"
_DRAW_ON = re.compile(_LEAD + r"(?:(?:turn on|start|use|switch to|go to|enter|open) (?:the )?(?:hand |air )?(?:draw|drawing|paint|painting) mode|"
                      r"(?:hand |air )?(?:draw|drawing) mode(?: on)?|let me draw|i (?:want|wanna) to draw|i(?:'m| am) going to draw|"
                      r"(?:make|write|build|code) (?:me )?a (?:program|thing|mode) (?:where|so|that|to let me)(?: i can)? (?:draw|paint)\b.*?|"
                      r"let me (?:draw|paint) (?:lines )?(?:with my (?:hands?|fingers?)|in the air)|draw with my (?:hands?|fingers?))" + _WHERE +
                      r"(?: with my (?:hands?|fingers?))?(?: please)?$")
_STRINGS_ON = re.compile(_LEAD + r"(?:(?:turn on|start|use|switch to|go to|enter|open) (?:the )?(?:guitar|strings?|air guitar|music) mode|"
                         r"(?:guitar|strings?|air guitar) mode(?: on)?|let me play (?:the |some )?(?:guitar|strings|air guitar|music)|"
                         r"(?:play|show me) (?:the )?(?:air guitar|strings|guitar strings)|"
                         r"(?:make|write|build|code) (?:me )?a (?:program|thing|mode) (?:where|so|that)\b.*\b(?:guitar|strings?|sound)\b.*?)"
                         + _WHERE + r"(?: please)?$")
_OUTLINE_ON = re.compile(_LEAD + r"(?:(?:turn on|start|use|switch to|go to|enter|open) (?:the )?(?:outline|outlining|point(?:ing)?|trace) mode|"
                         r"(?:outline|outlining|point(?:ing)?) mode(?: on)?|outline (?:what|whatever|things|stuff) i point at|"
                         r"let me point at (?:things|stuff|something)|(?:make|write|build|code) (?:me )?a (?:program|thing|mode) "
                         r"(?:where|so|that)\b.*\b(?:point|outline)\b.*?)" + _WHERE + r"(?: please)?$")
_HANDS_OFF = re.compile(_LEAD + r"(?:stop (?:drawing|painting|the guitar|the strings|playing|outlining|pointing)|"
                        r"(?:turn off|exit|close|leave|end|stop) (?:the )?(?:draw|drawing|paint|guitar|strings?|outline|outlining|point(?:ing)?|"
                        r"hand|air guitar) mode|(?:close|turn off|get rid of|remove|put away|hide) (?:the |my )?(?:guitar|air guitar|strings|drawing pad|"
                        r"drawing|outline)|normal mode|no more (?:drawing|strings|guitar|outlines?))" + _WHERE + r"(?: please)?$")
_CLEAR = re.compile(_LEAD + r"(?:(?:clear|erase|wipe|delete|remove|get rid of|clean up|rub out|scrub) (?:off |out |away )?(?:the |my |all (?:of )?(?:the |my )?|"
                    r"everything |anything |what )?(?:drawing|drawings|lines|line|screen|board|it all|everything|strings|doodles?|scribbles?|"
                    r"sketch(?:es)?|(?:that |what |everything |anything )?i (?:drew|draw|have drawn|'ve drawn|made)|it)(?: i drew| i made)?"
                    r"(?: off)?|wipe (?:it|the board|the mirror) clean|start (?:the drawing )?(?:over|fresh)|clean slate|blank (?:it|the board))"
                    + _WHERE + r"(?: please)?$")
_VOLUME = re.compile(_LEAD + r"(?:(?:turn|make|put|set) (?:the )?(?P<what>guitar|strings|instrument|harp|bass|music|notes|plucks?|"
                     r"sound of the (?:guitar|strings))(?: sound| volume)? (?:(?:way )?(?P<dir>down|up|quieter|louder|softer|lower|higher|"
                     r"back on)|(?:to |at )?(?P<pct>\d+)(?: ?%| percent)?)|(?P<what2>guitar|strings|instrument)(?: sound)? volume (?:to |at )?"
                     r"(?P<pct2>\d+)(?: ?%| percent)?|(?P<mute>mute|unmute|silence) (?:the )?(?:guitar|strings|instrument)|"
                     r"(?:the )?(?:guitar|strings|instrument) (?:is |are |sounds? )?(?:way |too |a bit |kinda |very )*(?P<loud>loud|quiet|soft|"
                     r"low)(?: please)?)(?: a (?:bit|little|lot))?(?: please)?$")
_UNDO = re.compile(_LEAD + r"(?:undo|remove|delete|erase) (?:that|the last|my last)(?: one| line| stroke| drawing)?(?: please)?$|^undo$")
_HAND_SAY = {"draw": "Drawing mode on the {w}. Pinch your thumb and pointer together to put the pen down, move, and open your hand to stop the line.",
             "strings": "Strings on the {w}. Swipe a fingertip across a string to pluck it. Pinch one, pull it and let go to stretch the note: "
                        "pull further for a higher, louder note. Pinch in empty space and pull to add your own string, or say make my own "
                        "guitar to start from nothing.",
             "outline": "Outline mode on the {w}. Point at something and hold still for a second: I'll close a line in around it and tell you "
                        "what I think it is and how sure I am. If I don't know it, tell me what it is and I'll remember its shape."}


_INSTRUMENTS = r"(?:guitar|air guitar|bass|harp|ukulele|uke|banjo|violin|cello|piano|sitar|lyre|instrument|strings?)"
_INSTR_NEW = re.compile(_LEAD + r"(?:let me |i want to |i wanna |help me |)(?:make|build|draw|create|design) (?:(?:my own|a new|my|a|an|me a|me an|"
                        r"some|new) )?(?:own )?(?P<kind>" + _INSTRUMENTS + r"(?: strings)?)(?: myself| with my hands| with my fingers)?"
                        + _WHERE + r"(?: please)?$")
_INSTR_NAME = re.compile(r"^(?:(?:ok|okay|so|now|and|silva)[, ]+)*(?:this is|these are|that'?s|it'?s|this'?s|call it|name it|save it as|"
                         r"save this as|that is|it is|this is one of)(?: (?:a|an|my|the))? (?P<name>[a-z0-9' -]{2,40}?)(?: strings?)?(?: please)?$")
_INSTR_LOAD = re.compile(_LEAD + r"(?:bring up|open|play|load|get out|show me|pull up) (?:my |the )(?P<name>[a-z0-9' -]{2,40}?)" + _WHERE + r"(?: please)?$")
_INSTR_RESET = re.compile(_LEAD + r"(?:(?:give me|bring back|put back|use|go back to) (?:the )?(?:normal|regular|default|six|6|old) "
                          r"(?:guitar|strings|six strings)(?: back)?)(?: please)?$")
_STRING_UNDO = re.compile(_LEAD + r"(?:undo(?: that)?|remove|delete|take away|get rid of) (?:the )?(?:last|that) string(?: please)?$|^undo$")


def _instrument_commands(assistant, t: str) -> bool:
    """Build your own instrument by drawing its strings, name it, and bring it back later."""
    import time as _t

    modes = _panels().get("hands") or {}
    strings_on = "strings" in modes.values()
    folder = VDIR / "instruments"

    def flag(**kv) -> None:
        flags = dict(_panels().get("hand_flags") or {})
        flags.update(kv)
        _set_panels(hand_flags=flags)

    def strings_mode(where: str = "") -> None:
        window = "visual" if re.search(r"\b(?:visual|vision)\b", where) else "glass"
        _set_panels(hands={window: "strings"})
        if not running():
            start(remember=False)
        if not hud_running(window):
            show_hud(window)

    m = _INSTR_NEW.match(t)
    if m:
        kind = m.group("kind")
        strings_mode(m.group("where") or "")
        flag(custom=_t.time(), kind=kind)
        _say(assistant, "Okay, no strings yet. Pinch your thumb and finger together, pull a line across, and let go: that's a string. "
             "Longer lines sound lower. Swipe across them to play, and when you're done, say this is a guitar, or whatever it is, "
             "and I'll save it.")
        return True
    m = _INSTR_LOAD.match(t)
    if m:
        name = m.group("name").strip()
        slug_ = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
        if (folder / f"{slug_}.json").exists():
            strings_mode(m.group("where") or "")
            flag(loaded=_t.time(), load=name)
            _say(assistant, f"Here's your {name}. Swipe to play it.")
            return True
    if _INSTR_RESET.match(t):
        strings_mode()
        flag(reset=_t.time())
        _say(assistant, "The normal six guitar strings are back.")
        return True
    if not strings_on:
        return False
    if _STRING_UNDO.match(t):
        flags = dict(_panels().get("hand_flags") or {})
        flag(undo=int(flags.get("undo", 0)) + 1)
        _say(assistant, "Took away the last string.")
        return True
    m = _INSTR_NAME.match(t)
    if m and (re.search(_INSTRUMENTS, m.group("name")) or re.match(r"(?:call|name|save)", t)):
        name = re.sub(r"^(?:my|the|a|an) ", "", m.group("name").strip())
        name = re.sub(r"^(?:one of )?(?:the |my |a )?", "", name).strip() or "guitar"
        flag(named=_t.time(), name=name)
        from silva.vision import hand_play

        kind = hand_play.kind_of(name)
        _say(assistant, f"Saved: your {name}." + (f" It sounds like a {kind} now." if kind != "guitar" or "guitar" in name else
                                                   " It plays like a guitar.") + f" Say bring up my {name} next time.")
        return True
    return False


def _volume_commands(assistant, t: str) -> bool:
    """The guitar's (and every instrument's) volume: 0 to 100%, kept for next time."""
    m = _VOLUME.match(t)
    if not m:
        return False
    flags = dict(_panels().get("hand_flags") or {})
    now = int(round(float(flags.get("volume", 40))))
    pct = m.group("pct") or m.group("pct2")
    d = (m.group("dir") or "")
    if pct:
        new = int(pct)
    elif m.group("mute"):
        new = 0 if m.group("mute") in ("mute", "silence") else max(10, int(flags.get("volume_before", 40)))
    elif m.group("loud") == "loud" or d in ("down", "quieter", "softer", "lower"):
        new = max(0, now - 15) if now > 20 else max(0, now - 5)
    elif m.group("loud") in ("quiet", "soft", "low") or d in ("up", "louder", "higher", "back on"):
        new = min(100, now + 15)
    else:
        return False
    new = max(0, min(100, new))
    if new == 0 and now:
        flags["volume_before"] = now
    flags["volume"] = new
    _set_panels(hand_flags=flags)
    _say(assistant, "Guitar muted. Say unmute the guitar to hear it again." if new == 0 else f"Guitar volume {new}%.")
    return True


def _hand_mode_commands(assistant, t: str) -> bool:
    if _volume_commands(assistant, t):
        return True
    if _instrument_commands(assistant, t):
        return True
    for pattern, mode in ((_DRAW_ON, "draw"), (_STRINGS_ON, "strings"), (_OUTLINE_ON, "outline")):
        m = pattern.match(t)
        if m:
            where = m.group("where") or ""
            window = "visual" if re.search(r"\b(?:visual|vision)\b", where) else "both" if "both" in where else "glass"
            modes = dict(_panels().get("hands") or {})
            for win in (("glass", "visual") if window == "both" else (window,)):
                modes[win] = mode
                if not running():
                    start(remember=False)
                if not hud_running(win):
                    show_hud(win)
            _set_panels(hands=modes)
            if mode == "strings":
                import time as _t

                flags = dict(_panels().get("hand_flags") or {})
                flags["reset"] = _t.time()
                _set_panels(hand_flags=flags)
            _say(assistant, _HAND_SAY[mode].format(w="glass window" if window == "glass" else "visual" if window == "visual" else "glass and the visual"))
            return True
    if _HANDS_OFF.match(t):
        _set_panels(hands={"glass": "", "visual": ""})
        _say(assistant, "Hand mode off. Your drawing stays up until you say clear the drawing.")
        return True
    modes_now = (_panels().get("hands") or {}).values()
    vague = not re.search(r"\b(?:draw|drew|drawing|drawings|lines?|doodles?|scribbles?|sketch|board|strings|screen|mirror)\b", t)
    if _CLEAR.match(t) and (("draw" in modes_now or "strings" in modes_now) if vague else (any(modes_now) or "hand_flags" in _panels())):
        flags = dict(_panels().get("hand_flags") or {})
        flags["clear"] = int(flags.get("clear", 0)) + 1
        flags["clear_all"] = int(flags.get("clear_all", 0)) + (0 if "strings" in modes_now else 1)
        _set_panels(hand_flags=flags)
        _say(assistant, "Gone: everything you drew is wiped off." if "strings" not in modes_now else "Cleared.")
        return True
    if _UNDO.match(t) and "draw" in modes_now:
        flags = dict(_panels().get("hand_flags") or {})
        flags["undo"] = int(flags.get("undo", 0)) + 1
        _set_panels(hand_flags=flags)
        _say(assistant, "Took back the last line.")
        return True
    return False


_PLAIN_ON = re.compile(_LEAD + r"(?:(?:make|set|turn|put) (?:the |my |your )?(?P<w1>mirror|glass(?: window)?|visual|screen) (?:back )?(?:to )?"
                       r"(?:basic|plain|clean|empty|blank|simple|normal mirror|just a mirror)|"
                       r"(?:get rid of|remove|hide|take off|take away) (?:all )?(?:of )?(?:the |all the |everything|every thing|"
                       r"the objects|the things|the stuff|the overlays?|the drawings and stuff)(?: (?:on|off|from) (?:the |my |your )?"
                       r"(?P<w2>mirror|glass(?: window)?|visual|screen))?|"
                       r"(?:nothing|i want nothing) on (?:the |my |your )?(?P<w3>mirror|glass(?: window)?|visual|screen)|"
                       r"(?:basic|plain|clean|empty) (?P<w4>mirror|glass window|visual))(?: please)?$")
_PLAIN_OFF = re.compile(_LEAD + r"(?:show|bring back|put back|turn on) (?:everything|all of it|the overlays?|the stuff|the read ?outs?|"
                        r"the tiles)(?: again| back)?(?: on (?:the |my |your )?(?:mirror|glass(?: window)?|visual|screen))?(?: please)?$|"
                        + _LEAD + r"(?:make|set|turn) (?:the |my |your )?(?:mirror|glass(?: window)?|visual) (?:back to )?(?:normal|full|like before)(?: again)?$")


def _plain_commands(assistant, t: str) -> bool:
    m = _PLAIN_ON.match(t)
    if m:
        said = next((g for g in m.groups() if g), "") or ""
        window = "visual" if "visual" in said else "glass"
        if not said:  # "get rid of everything": whichever window is up (the mirror first)
            window = "glass" if hud_running("glass") or not hud_running("visual") else "visual"
        _set_panels(plain={window: True}, hands={window: ""}, periodic={"on": False, "highlight": []})
        try:
            from silva.vision import holo

            if holo.active():
                holo.write_request(active=False)
        except Exception:
            pass
        try:
            (VDIR / "outline.json").unlink()
        except OSError:
            pass
        _say(assistant, ("Done, the mirror's plain now. Just you, nothing on it." if window == "glass" else
                          "Done, the visual's plain now. Nothing drawn on it.") + " Say show everything again to bring it all back.")
        return True
    if _PLAIN_OFF.match(t):
        _set_panels(plain={"glass": False, "visual": False})
        _say(assistant, "Everything's back on.")
        return True
    return False


_SIZE = re.compile(_LEAD + r"(?:make|put|turn|set|go|switch|resize)?(?: the| my| your)? ?(?P<w>mirror|glass(?: window)?|visual|vision|"
                   r"screen|window|it)? ?(?:to |into |in )?(?P<how>bigger|larger|smaller|tiny|small|full ?screen|whole screen|"
                   r"normal(?: size)?|regular size|shrink(?: it)?|grow(?: it)?)(?: please)?$|"
                   + _LEAD + r"(?P<how2>shrink|grow|enlarge|maximi[sz]e|minimi[sz]e) (?:the |my |your )?(?P<w2>mirror|glass(?: window)?|visual)"
                   r"(?: please)?$")


def _size_commands(assistant, t: str) -> bool:
    m = _SIZE.match(t)
    if not m:
        return False
    where = m.group("w") or m.group("w2") or ""
    if where in ("", "it", "window", "screen"):  # "make it bigger" may mean the hologram or a part you're designing
        if not (hud_running("glass") or hud_running("visual")):
            return False
        try:
            from silva.vision import holo

            if holo.active():
                return False
        except Exception:
            pass
        try:
            from silva.projects import design_talk
            import time as _t

            if _t.time() - float(design_talk._LAST.get("t", 0)) < 600:
                return False
        except Exception:
            pass
    how = (m.group("how") or m.group("how2") or "").replace(" ", "")
    how = ("full" if how in ("fullscreen", "wholescreen", "maximise", "maximize") else "normal" if how.startswith(("normal", "regular"))
           else "bigger" if how in ("bigger", "larger", "grow", "growit", "enlarge") else "smaller")
    window = "visual" if re.search(r"\b(?:visual|vision)\b", where) else "glass" if re.search(r"mirror|glass", where) else \
        ("glass" if hud_running("glass") else "visual")
    import time as _t

    _set_panels(size={window: {"how": how, "t": _t.time()}})
    name = "mirror" if window == "glass" else "visual"
    _say(assistant, {"full": f"Full screen {name}. Say normal size to shrink it back.", "normal": f"The {name} is back to its normal size.",
                     "bigger": f"Bigger. You can also drag a corner of the {name}.", "smaller": f"Smaller. You can also drag a corner of the {name}."}[how])
    return True


_CLIP_INSTALL = re.compile(_LEAD + r"(?:install|download|get|add|set up|turn on)(?: me)? (?:your |the |a )?(?:bigger |better |new |"
                           r"neural network |smarter )*(?:vision|seeing|eye|eyes|sight|picture|clip)(?: neural network)? ?(?:brain|model|network)?"
                           r"(?: for (?:your )?(?:eyes|vision|seeing))?(?: please)?$")
_CLIP_STATUS = re.compile(r"\b(?:is|how'?s|how is) (?:your |the )?(?:bigger |new )?(?:vision|seeing|eye|eyes|clip) (?:brain|model|network)"
                          r"(?: (?:ready|working|doing|coming along|on))?\b")


def _clip_commands(assistant, t: str) -> bool:
    """The bigger seeing brain (CLIP): install it, ask how it's doing."""
    if _CLIP_STATUS.search(t):
        from silva.vision import clip

        if not clip.installed():
            _say(assistant, "The bigger vision brain isn't installed yet. Say install your bigger vision brain (about 150 MB, once).")
            return True
        st = clip.status()
        r = send_command("clip_status", timeout=3.0) if running() else None
        if r and r.get("message") == "ready":
            _say(assistant, f"My bigger vision brain is working: I can tell apart about {r.get('names', 0)} kinds of things, plus everything you taught me.")
        elif st.get("state") == "learning names":
            _say(assistant, f"It's installed, and I'm learning the names of things: {st.get('done', 0)} of {st.get('total', 0)} so far. "
                 "I do it slowly so your games stay smooth.")
        else:
            _say(assistant, "It's installed. It starts the next time I need to name something you point at or hold.")
        return True
    if not _CLIP_INSTALL.match(t):
        return False
    from silva.vision import clip

    if clip.installed():
        _say(assistant, "My bigger vision brain is already installed.")
        if running():
            send_command("clip_reload", timeout=3.0)
        return True

    def work() -> None:
        ok = clip.install()
        if ok and running():
            send_command("clip_reload", timeout=3.0)
        _say(assistant, "My bigger vision brain is installed. I'll learn the names of things in the background, slowly, then I can "
             "name what you point at or hold out of thousands of kinds of things." if ok else
             "The download didn't work. Check the internet and say install your bigger vision brain again.")
    import threading

    threading.Thread(target=work, name="silva-clip-install", daemon=True).start()
    _say(assistant, "Downloading my bigger vision brain: a neural network called CLIP, about 150 megabytes, once. It runs on the "
         "processor only when I need to name something, never the graphics card. I'll tell you when it's ready.")
    return True


def _panel_commands(assistant, t: str) -> bool:
    if _clip_commands(assistant, t):
        return True
    if _size_commands(assistant, t):
        return True
    if _plain_commands(assistant, t):
        return True
    if _hand_mode_commands(assistant, t):
        return True
    m = _TABLE_ON.match(t)
    if m:
        window = _which_window(m.group("where") or "")
        _set_panels(periodic={"on": True, "window": window, "highlight": []})
        if not hud_running("glass" if window == "glass" else "visual"):
            show_hud("glass" if window == "glass" else "visual")
        _say(assistant, "Here's the periodic table, all 118 elements. Ask me about any of them, like palladium, or Pd and Mg.")
        return True
    if _TABLE_OFF.match(t):
        _set_panels(periodic={"on": False, "highlight": []})
        _say(assistant, "Periodic table closed.")
        return True
    m = _ELEMENT_Q.match(t)
    if m:
        from silva.knowledge import elements

        found = elements.find_all(m.group("what"))
        table_on = bool((_panels().get("periodic") or {}).get("on"))
        asked_as_element = bool(re.search(r"\belements?\b|\bperiodic\b", t)) or len(found) > 1
        if found and (table_on or asked_as_element or len(m.group("what").split()) <= 2 and m.group("what").strip() in
                      {e["symbol"].lower() for e in found}):
            _set_panels(periodic={"on": True, "window": (_panels().get("periodic") or {}).get("window") or _which_window(t),
                                  "highlight": [e["symbol"] for e in found[:4]]})
            _say(assistant, " ".join(elements.describe(e) for e in found[:2]))
            return True
    m = _FACE.match(t)
    if m:
        on = not re.match(r"hide|turn off|remove|stop|don|get rid|take off", m.group("verb"))
        window = _which_window(m.group("where") or "")
        windows = ("visual", "glass") if window == "both" else (window,)
        _set_panels(face={w: on for w in windows})
        name = {"visual": "the visual", "glass": "the glass window"}
        where = " and ".join(name[w] for w in windows)
        _say(assistant, (f"Face overlay back on in {where}." if on else f"Face overlay off in {where}. I still know who's there; "
                         "I just don't draw it.") + ("" if window == "both" else " The other window stays as it was."))
        return True
    if _PAUSE.match(t) and running():
        keep_camera(3600, by="you")
        _say(assistant, "Paused. The camera is free and I'm not watching. Say resume the vision when you want me back.")
        return True
    if _RESUME.match(t) and running():
        resume_camera()
        _say(assistant, "Back on. Watching again.")
        return True
    return False


def answer_doing(state: dict) -> str:
    mc = state.get("motion_capture") or {}
    if mc.get("taught"):
        return f"You're doing {mc['taught']}."
    if mc.get("label"):
        return f"You're {mc['label']}. If it's something else, tell me what it's called."
    if not state.get("body_points"):
        return "I can't see your body well enough. Step back so I can see more of you."
    return "I don't know that move yet. Do it again and tell me what it's called."


# Ways you said things that went to plain chat in your log, put the way her commands understand them.
_SAY_IT_PLAINLY = (
    # mishears of "close": "pose the vision", "Bose the mirror", "pose a mirror"
    (re.compile(r"^(?:pose|bose|post|toast|closed?) (?:the |a |my |your )?(?P<w>mirror|vision|visual|glass(?: window)?|hud)$"), r"close the \g<w>"),
    (re.compile(r"^close the (?P<w>guitar|strings|drawing|draw mode|instrument) (?:on|in|from) (?:the )?(?:visual|vision|mirror|glass(?: window)?)$"),
     r"close the \g<w>"),
    (re.compile(r"^(?:clear|wipe|clean) (?:the |my )?(?:mirror|stream|screen)$"), "clear the drawing"),
    (re.compile(r"^(?:go|set it|put it) back to (?:the )?basics? (?:of|on|for) (?:the |my )?(?P<w>mirror|visual|glass(?: window)?)$"),
     r"make the \g<w> basic"),
    (re.compile(r"^(?:lower|reduce|drop|decrease) (?:the )?(?P<w>guitar|strings|instrument)(?: sound)?(?: volume)?$"), r"turn the \g<w> down"),
    (re.compile(r"^(?:raise|increase|boost) (?:the )?(?P<w>guitar|strings|instrument)(?: sound)?(?: volume)?$"), r"turn the \g<w> up"),
    # questions with extra words in front: "what about now, how many fingers am I holding up"
    (re.compile(r"^(?:what about now|and now|now|okay|ok|so|alright|right)[, ]+(?P<q>how many fingers.+|what am i holding.+|"
                r"what(?:'s| is) (?:this|that) (?:i'?m|i am) (?:pointing at|holding).*)$"), r"\g<q>"),
    (re.compile(r"^(?:what|which) fingers? (?:am i|is) (?:holding|putting|sticking) up(?: right now| now)?$"), "how many fingers am i holding up"),
    (re.compile(r"^what(?:'s| is| are) (?:the )?(?:objects?|things?|stuff)(?: that)? (?:behind me|in the corner|around me|"
                r"behind me (?:on|in) the corner)(?: that you (?:can )?see)?$"), "what's behind me"),
)


def say_it_plainly(t: str) -> str:
    for pattern, plain in _SAY_IT_PLAINLY:
        m = pattern.match(t)
        if m:
            return m.expand(plain) if "\\" in plain else plain
    try:
        from silva.vision import teach

        return teach.plain_naming(t)
    except Exception:
        return t


def handle(assistant, text: str) -> bool:
    """Eyes and HUD commands, and questions about what she sees. True when handled."""
    t = re.sub(r"\s+", " ", text.lower().strip(" .!?")).replace("silva ", "").strip()
    if not t:
        return False
    t = say_it_plainly(t)
    if _panel_commands(assistant, t):
        return True
    try:  # "no, that's not it", "no, I said an orange golf ball", "that's my right hand", "look it up"
        from silva.vision import teach

        if teach.handle(assistant, t):
            return True
    except Exception:
        pass
    if _name_held(assistant, t):
        return True
    if _training(assistant, t):
        return True
    try:  # hundreds of thousands of ways to open/close her vision and the hologram
        from silva.vision import open_phrases

        what = open_phrases.which(t)
        if what == "vision":
            if not running():
                start(remember=False)
            show_hud("visual")
            _say(assistant, "Here's what I'm seeing." + (" The glass window is open too, since they're tied together." if tied() else ""))
            return True
        if what == "vision_off":
            hide_hud("visual")
            _say(assistant, "Closed my vision screen." + (" And the glass window, since they're tied." if tied() else "")
                 + " My eyes stay on until you say turn off your eyes.")
            return True
        if what == "glass":
            if not running():
                start(remember=False)
            show_hud("glass")
            _say(assistant, "Here's the glass window: what I see, on a pane you can see through."
                 + (" The visual is open too, since they're tied together." if tied() else ""))
            return True
        if what == "glass_off":
            hide_hud("glass")
            _say(assistant, "Glass window closed." + (" The visual too, since they're tied." if tied() else ""))
            return True
        if what == "tie":
            set_tied(True)
            if not running():
                start(remember=False)
            show_hud("visual")
            _say(assistant, "Tied together: the visual and the glass window now open and close as a pair.")
            return True
        if what == "untie":
            set_tied(False)
            _say(assistant, "Separated again: the visual and the glass window open and close on their own.")
            return True
        if what == "render":
            from silva import screen_link
            from silva.projects import store

            project = store.current()
            if not project or not project.get("parts"):
                _say(assistant, "There's no designed project to render yet. Say \"design it\" on a project first.")
                return True
            screen_link.start(assistant)
            screen_link.show_project(project["slug"], "design")
            _say(assistant, f"Here's the 3D render of {project['name']}.")
            return True
        if what in ("hologram", "hologram_off"):
            from silva.vision import holo

            if what == "hologram_off":
                holo.write_request(active=False)
                _say(assistant, "Hologram put away.")
                return True
            choice = holo.pick("")
            if choice is None:
                _say(assistant, "I don't have a design or 3D file to show yet. Make one in the design studio, or put a Blender "
                     "export (.obj or .stl) in the models3d folder in my .silva folder.")
            else:
                _say(assistant, holo.show(choice, assistant))
            return True
    except Exception:
        pass
    try:  # holograms: "show my catapult in 3D", "take it apart", "open it up", "put it away"
        from silva.vision import holo

        if holo.handle(assistant, t, _say):
            return True
    except Exception:
        pass
    if _STATUS.fullmatch(t):
        _say(assistant, status_line())
        return True
    if _SHOW_VIEW.search(t) and "screen" not in t:
        if not running():
            start(remember=False)
        show_hud()
        _say(assistant, "Here's what I'm seeing. Ask me what's behind you or what you're doing, and tell me if I get it wrong.")
        return True
    if re.fullmatch(r"(?:open|show)(?: me)? (?:the |your )?vision training|show (?:me )?what you(?:'ve| have) learned to see", t):
        try:
            from silva import screen_link

            screen_link.start(assistant)
            screen_link.send("vision_training")
        except Exception:
            pass
        _say(assistant, "Here's everything you've taught me to see, and the moves I know.")
        return True
    m_cap = re.fullmatch(r"(start|stop|turn on|turn off) (?:the )?motion capture|(?:start )?record(?:ing)? my (?:moves|movements)", t)
    if m_cap:
        on = not (m_cap.group(1) or "").startswith(("stop", "turn off"))
        cfg = load_config()
        cfg["motion_capture"] = on
        save_config(cfg)
        if running():
            send_command("motion", timeout=4.0, on=on)
        _say(assistant, "Motion capture is on: when you move, I record your body and hand points." if on else "Motion capture is off.")
        return True
    if _DOING.search(t):
        state = _looked(assistant)
        if state:
            result = send_command("grab_motion", timeout=4.0)
            _TRAIN.update(look={"motion": True, "path": (result or {}).get("path")}, until=time.time() + 120, confirm=None)
            _say(assistant, answer_doing(state))
        return True
    spot = _spot(t) if re.match(r"^(?:what(?:'s| is| do you see)|can you see|do you see|tell me what(?:'s| is))", t) else ""
    if spot and (re.search(r"\b(?:behind me|on the|in the|at the|over)\b", t)) and not re.search(r"\bscreen|monitor|desktop\b", t):
        return _look(assistant, spot)  # "what's behind me on the bottom right?", "what's on the top left?"
    if _LOOK_AT.search(t) and (running() or not re.fullmatch(r"what(?:'s| is) (?:this|that)(?: thing)?", t)):
        where = "behind" if re.search(r"behind|background|wall|over there", t) else "pointing" if "point" in t else "held"
        return _look(assistant, where)
    if _HUD_OFF.search(t):
        hide_hud()
        _say(assistant, "HUD closed.")
        return True
    if _HUD_ON.search(t):
        result = start(remember=False) if not running() else "on"
        show_hud("visual" if re.search(r"\b(?:visual|vision)\b", t) else "glass")
        _say(assistant, "Here's the HUD. Drag it where you want it; F11 makes it fullscreen, T makes it see-through."
             + (" My eyes are still setting up, so the brackets will appear in a minute." if result == "setting_up" else ""))
        return True
    if _OLD_STOP.search(t):
        stop(remember=False)
        _say(assistant, "Eyes off. The webcam is free.")
        return True
    if _OLD_START.search(t):
        t = "turn on your eyes"
    if _OLD_STATUS.search(t):
        state = _looked(assistant)
        if state:
            _say(assistant, answer_who(state, t))
        return True
    if _OFF.search(t):
        stop()
        _say(assistant, "Eyes off. The webcam is free.")
        return True
    if _ON.search(t):
        result = start()
        if result == "setting_up":
            _say(assistant, "Opening my eyes. First I need to download hand tracking once, so give me about a minute.")
        elif result == "failed":
            _say(assistant, "My eyes wouldn't start. I've written what went wrong to my log.")
        else:
            _say(assistant, "Eyes on. I'll keep them on until you tell me to close them. Ask me who's here or what you're holding.")
        return True
    m = _FORGET.search(t)
    if m and "face" in t:
        if not running():
            start(remember=False)
            wait_for_sight(8)
        name = (m.group(1) or m.group(2) or "").strip()
        result = send_command("forget", name=name)
        _say(assistant, (result or {}).get("message") or "I couldn't reach my eyes.")
        return True
    if _THIS_IS_ME.search(t):
        t = "remember my face"
    m = _THIS_IS.search(t)
    if m and m.group("name").split()[0] not in _NOT_A_NAME and len(m.group("name").split()) <= 3:
        state = read_state() if running() else None
        strangers = [p for p in (state or {}).get("people") or [] if not p.get("known")]
        if strangers:  # only when someone she doesn't know is actually in view
            name = m.group("name").strip()
            relation = m.group("rel") or ""
            if name.startswith("my "):  # "that's my mom": she's Mom
                relation = name = name[3:]
            name = name.title()
            where = "left" if "left" in t else "right" if "right" in t else ""
            _say(assistant, f"Got it, that's {name}." + (" Hold still a second." if len(strangers) else ""))
            result = send_command("remember", timeout=12.0, name=name, who="", where=where, relation=relation)
            ok = (result or {}).get("ok")
            _say(assistant, (f"I'll know {name}" + (f", your {relation}," if relation and relation.lower() != name.lower() else "") + " from now on. I took a quiet picture "
                             "to keep with the name.") if ok else ((result or {}).get("message") or "I couldn't get a good look."))
            return True
    m = _ZOOM.search(t)
    if m:
        from silva.vision import teach

        if teach._DESCRIBE.match(t) or teach._ZOOM_DESCRIBE.match(t):
            return teach._outline_commands(assistant, t)  # "zoom in on this object and describe it": she zooms on what you hold
        return _zoom(assistant, t, m)
    if _CAMERA_Q.search(t):
        _say(assistant, camera_summary())
        threading.Thread(target=learn_my_camera, args=(True,), daemon=True).start()
        return True
    if _REMEMBER_ME.search(t) or _REMEMBER.search(t):
        mine = bool(_REMEMBER_ME.search(t))
        m = _REMEMBER.search(t)
        name = (_owner_name() or "You") if mine else (m.group(1) or m.group(2) or "").strip().title()
        if not name or name.lower() in ("my", "me"):
            return False
        if not _looked(assistant):
            return True
        _say(assistant, "Look at the camera for a few seconds." if mine else f"Okay, have {name} look at the camera.")
        result = send_command("remember", timeout=12.0, name=name, who="me" if mine else "")
        _say(assistant, ((result or {}).get("message") or "I couldn't get a good look. Try again in better light.")
             + (" I took a quiet picture to keep with your name." if (result or {}).get("ok") else ""))
        return True
    if _NOT_EYES.search(t):
        return False
    if _HOLDING.search(t):
        answer, ok = holding_now()
        asked = re.search(r"\bmy (left|right) hand\b", t)
        if ok and asked:
            other = "left" if asked.group(1) == "right" else "right"
            hands = (read_state() or {}).get("hands") or []
            if f"your {other} hand" in answer and len(hands) == 1:
                answer += (f" I had that as your {other} hand. If it's really your {asked.group(1)}, say \"that's my "
                           f"{asked.group(1)} hand\" and I'll swap my sides.")
        _say(assistant, answer if ok else "My eyes couldn't get a look just now. Say turn on your eyes and ask me again.")
        return True
    for pattern, answer in ((_SIZE, answer_size), (_WHAT_ITEM, answer_item), (_FACE_LOOK, answer_expression),
                            (_FINGERS, answer_fingers), (_GESTURE, answer_gesture),
                            (_WHO, lambda st: answer_who(st, t)), (_MOVING, answer_motion), (_LIGHT, answer_light)):
        if pattern.search(t):
            state = _looked(assistant)
            if state:
                _say(assistant, answer(state))
            return True
    # these used to go to Silva's first camera describer; the eyes answer them now
    if _APPEARANCE.search(t):
        state = _looked(assistant)
        if state:
            _say(assistant, answer_appearance(state))
        return True
    if _BACKGROUND.search(t):
        if re.search(r"behind me|background", t):
            return _look(assistant, "behind")
        state = _looked(assistant)
        if state:
            _say(assistant, answer_background(state))
        return True
    if _OVERVIEW.fullmatch(t):
        answer, ok = describe_now(t)
        _say(assistant, answer if ok else "My eyes couldn't get a look just now. Say turn on your eyes and ask me again.")
        return True
    return False



def is_vision_command(text: str) -> bool:
    """A command for her eyes or windows (the periodic table, the mirror, hand modes...): used so coding mode
    doesn't send "show me the periodic table" to the coding tutor."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    pats = [_TABLE_ON, _TABLE_OFF, _DRAW_ON, _STRINGS_ON, _OUTLINE_ON, _HANDS_OFF, _PLAIN_ON, _PLAIN_OFF, _INSTR_NEW, _INSTR_LOAD,
            _INSTR_RESET, _FACE, _PAUSE, _RESUME, _CLIP_INSTALL, _VOLUME]
    sized = _SIZE.match(t)
    if sized and (sized.group("w") or sized.group("w2") or "") not in ("", "it", "window", "screen"):
        return True
    if any(p.match(t) for p in pats) or _ON.search(t) or _OFF.search(t) or _HUD_ON.search(t) or _HUD_OFF.search(t):
        return True
    try:
        from silva.vision import open_phrases

        return bool(open_phrases.which(t))
    except Exception:
        return False
