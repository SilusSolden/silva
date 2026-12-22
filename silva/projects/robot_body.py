"""Silva's robot body: what kinds of robot she could be, what each one needs, and what fits your budget.

"Design a robot body for 500 dollars" (or "design something you can move around on"):
  1. she goes through the kinds of robot bodies below, cheapest to most capable, and adds up what each needs
  2. she picks the most capable one that fits the budget (and says what the others would cost)
  3. she designs the parts you make (chassis plate, brackets, mounts) in your style, and places every part you
     buy (boards, motors, servos, camera, battery...) in one 3D model, as a project
  4. she looks up each bought part's real price online, one by one, on the project's cost board, and tells you
     if the real prices go over the budget (the prices below are only her starting guesses, in US dollars)
  5. it stays in the project (design view, hologram, sketches, STL and DXF files) until you're ready to build it.
     "Help me wire your robot body" walks you through the wiring, low voltage only.

Her mind stays on this PC (her "brain"); the body carries a small computer that talks to it over Wi-Fi.
"""

from __future__ import annotations

import re
import threading
from typing import Any

# name, what it is (searched online for the real price), starting guess $, box size mm (w, h, d), colour
PARTS: dict[str, tuple[str, str, float, tuple[float, float, float], str]] = {
    "pi5": ("Raspberry Pi 5 4GB", "Raspberry Pi 5 4GB board", 60.0, (85, 20, 56), "green"),
    "pi_kit": ("Pi 5 cooler + 64GB card + USB-C power", "Raspberry Pi 5 active cooler", 22.0, (40, 10, 40), "black"),
    "esp32": ("ESP32 board (motor and sensor helper)", "ESP32 DevKitC board", 10.0, (55, 12, 28), "black"),
    "camera": ("Camera Module 3 (her eyes)", "Raspberry Pi Camera Module 3", 25.0, (25, 24, 12), "green"),
    "mic": ("USB microphone (her ears)", "mini USB microphone", 9.0, (18, 10, 18), "black"),
    "speaker": ("3 W speaker + I2S amplifier (her voice)", "MAX98357A I2S amplifier speaker", 10.0, (40, 20, 40), "black"),
    "servo_big": ("MG996R metal-gear servo", "MG996R servo", 6.0, (40, 37, 20), "black"),
    "servo_small": ("MG90S micro servo", "MG90S micro servo", 3.5, (23, 22, 12), "blue"),
    "servo_driver": ("PCA9685 16-channel servo driver", "PCA9685 servo driver board", 9.0, (62, 10, 25), "blue"),
    "tt_motors": ("4 x TT gear motors with wheels", "TT gear motor with wheel 4 pack", 15.0, (70, 22, 37), "yellow"),
    "enc_motor": ("12 V geared motor with encoder", "25GA370 12V encoder gear motor", 15.0, (25, 25, 75), "steel"),
    "wheel_big": ("85 mm rubber wheel with hub", "85mm robot wheel 6mm hub", 7.0, (85, 85, 38), "black"),
    "caster": ("Ball caster", "robot ball caster wheel", 4.0, (30, 20, 30), "silver"),
    "track_kit": ("Aluminium tank chassis with tracks and motors", "aluminum tank robot chassis with motors", 85.0, (260, 90, 200), "silver"),
    "motor_driver": ("TB6612FNG dual motor driver", "TB6612FNG motor driver", 8.0, (20, 5, 20), "red"),
    "big_driver": ("Dual 10 A motor driver", "dual DC motor driver 10A", 18.0, (60, 15, 55), "red"),
    "battery": ("3S 2200 mAh LiPo battery (11.1 V)", "3S 2200mAh LiPo battery", 25.0, (105, 25, 35), "orange"),
    "battery_big": ("3S 5000 mAh LiPo battery (11.1 V)", "3S 5000mAh LiPo battery", 45.0, (140, 27, 47), "orange"),
    "charger": ("Balance charger for LiPo batteries", "LiPo balance charger", 28.0, (110, 35, 80), "black"),
    "lipo_bag": ("Fireproof LiPo charging bag", "LiPo safe bag", 9.0, (120, 10, 80), "red"),
    "buck": ("5 V 5 A step-down converter (powers the Pi)", "5V 5A buck converter", 10.0, (45, 15, 25), "blue"),
    "fuse_switch": ("Main switch + inline fuse", "inline blade fuse holder with switch", 8.0, (30, 20, 20), "red"),
    "tof": ("VL53L1X distance sensor", "VL53L1X time of flight sensor", 10.0, (20, 5, 15), "blue"),
    "imu": ("MPU6050 tilt / motion sensor", "MPU6050 IMU module", 5.0, (20, 3, 16), "blue"),
    "screen": ('3.5" round display (her face)', "3.5 inch round LCD display", 32.0, (90, 12, 90), "black"),
    "hardware": ("M3 screws, nuts and standoffs kit", "M3 standoff screw kit", 14.0, (60, 20, 40), "steel"),
    "wires": ("Silicone wire, connectors and heat-shrink", "robot wiring kit XT60 JST connectors", 18.0, (50, 20, 50), "red"),
    "material": ("Material for the parts you make (PETG filament, or laser-cut aluminium)", "PETG filament 1kg", 22.0,
                 (80, 80, 60), "white"),
}

# what each kind of body needs (part key, how many), from simplest to most capable
KINDS: list[dict[str, Any]] = [
    {"key": "desk", "name": "Desk companion", "moves": "turns and nods her head (camera and screen) on your desk",
     "parts": [("pi5", 1), ("pi_kit", 1), ("camera", 1), ("mic", 1), ("speaker", 1), ("screen", 1), ("servo_small", 2),
               ("servo_driver", 1), ("buck", 1), ("hardware", 1), ("wires", 1), ("material", 1)],
     "designed": ["chassis", "pan bracket", "tilt bracket"], "power": "a 5 V 5 A wall adapter (no battery)"},
    {"key": "rover2", "name": "Two-wheel rover", "moves": "drives around the floor on two wheels and a caster",
     "parts": [("pi5", 1), ("pi_kit", 1), ("esp32", 1), ("camera", 1), ("mic", 1), ("speaker", 1), ("tt_motors", 1),
               ("caster", 1), ("motor_driver", 1), ("tof", 1), ("battery", 1), ("charger", 1), ("lipo_bag", 1), ("buck", 1),
               ("fuse_switch", 1), ("hardware", 1), ("wires", 1), ("material", 1)],
     "designed": ["chassis", "motor mount", "motor mount", "camera bracket"]},
    {"key": "rover4", "name": "Four-wheel rover with a moving head", "moves": "drives on four big wheels; her head turns and tilts",
     "parts": [("pi5", 1), ("pi_kit", 1), ("esp32", 1), ("camera", 1), ("mic", 1), ("speaker", 1), ("enc_motor", 4),
               ("wheel_big", 4), ("big_driver", 1), ("servo_big", 2), ("servo_driver", 1), ("tof", 2), ("imu", 1),
               ("battery_big", 1), ("charger", 1), ("lipo_bag", 1), ("buck", 1), ("fuse_switch", 1), ("hardware", 1),
               ("wires", 1), ("material", 2)],
     "designed": ["chassis", "motor mount", "motor mount", "motor mount", "motor mount", "pan bracket", "tilt bracket"]},
    {"key": "tank", "name": "Tracked rover with a head and a small arm",
     "moves": "drives on tracks over rugs and bumps; head turns and tilts; a 3-joint arm can push and point",
     "parts": [("pi5", 1), ("pi_kit", 1), ("esp32", 1), ("camera", 1), ("mic", 1), ("speaker", 1), ("screen", 1),
               ("track_kit", 1), ("big_driver", 1), ("servo_big", 5), ("servo_driver", 1), ("tof", 2), ("imu", 1),
               ("battery_big", 1), ("charger", 1), ("lipo_bag", 1), ("buck", 1), ("fuse_switch", 1), ("hardware", 2),
               ("wires", 1), ("material", 2)],
     "designed": ["chassis", "pan bracket", "tilt bracket", "arm bracket", "arm bracket", "servo mount"]},
    {"key": "hexapod", "name": "Six-legged walker", "moves": "walks on six legs (18 servos), can step over things",
     "parts": [("pi5", 1), ("pi_kit", 1), ("camera", 1), ("mic", 1), ("speaker", 1), ("servo_big", 18), ("servo_driver", 2),
               ("imu", 1), ("battery_big", 2), ("charger", 1), ("lipo_bag", 1), ("buck", 2), ("fuse_switch", 1),
               ("hardware", 2), ("wires", 2), ("material", 3)],
     "designed": ["chassis"] + ["leg bracket"] * 6},
]


def estimate(kind: dict) -> float:
    return round(sum(PARTS[k][2] * n for k, n in kind["parts"]), 2)


def options(budget: float) -> tuple[dict | None, list[tuple[dict, float]]]:
    """(the most capable body that fits the budget, every body with its estimate)."""
    rows = [(k, estimate(k)) for k in KINDS]
    fits = [k for k, cost in rows if cost <= budget]
    return (fits[-1] if fits else None), rows


def budget_from(text: str, default: float = 500.0) -> float:
    m = re.search(r"\$\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:dollars|bucks|usd|\$)", text.lower())
    if not m:
        m = re.search(r"\bbudget (?:of |is )?(\d[\d,]*)", text.lower())
        if not m:
            return default
        return float(m.group(1).replace(",", ""))
    return float((m.group(1) or m.group(2)).replace(",", ""))


def _box(size, pos) -> dict:
    return {"type": "box", "size": list(size), "pos": list(pos)}


def assemble(kind: dict, style: dict | None = None) -> list[dict[str, Any]]:
    """Every part, placed: the designed plates and brackets in your style, and the bought parts as simple blocks."""
    from silva.projects import cad, designer

    style = dict(designer.STYLES[designer.DEFAULT_STYLE], **(style or {}))
    plate_style = dict(style, twin=False)
    parts: list[dict[str, Any]] = []
    L, W = (180.0, 140.0) if kind["key"] == "desk" else (260.0, 180.0) if kind["key"] in ("rover4", "tank") else \
        (220.0, 220.0) if kind["key"] == "hexapod" else (200.0, 150.0)
    deck_y = 60.0 if kind["key"] != "desk" else 0.0
    t = float(style["thickness"])
    chassis = designer.build_part("chassis", {"length": L, "width": W}, plate_style, "Chassis plate")[0]
    for s in chassis["shapes"]:
        s["pos"] = [-L / 2, deck_y, -W / 2]
    parts.append(chassis)
    top = deck_y + t
    # bought parts, laid out on the deck (electronics in the middle, battery low at the back, sensors at the front)
    x = -L / 2 + 15
    row_z = -W / 2 + 15
    for key, qty in kind["parts"]:
        name, search, price, size, colour = PARTS[key]
        if key in ("charger", "lipo_bag", "material", "hardware", "wires"):  # not on the robot itself
            parts.append({"name": name, "kind": "buy", "qty": qty, "material": "", "price": price, "search": search,
                          "desc": "Kept on the bench, not on the robot.", "shapes": [_box((1, 1, 1), (0, -400, 0))], "color": colour})
            continue
        w, h, d = size
        if key in ("tt_motors", "enc_motor", "wheel_big", "caster", "track_kit"):
            continue  # placed below with the wheels
        if x + w > L / 2 - 10:
            x = -L / 2 + 15
            row_z += 60
        pos = (x + w / 2, top, row_z + d / 2)
        head_y = top + (90 if "tilt bracket" in kind["designed"] else 36 if "camera bracket" in kind["designed"] else 0)
        if key in ("camera", "tof"):  # her eyes sit on top of the head brackets
            pos = (L / 2 - 60, head_y, 10) if key == "camera" else (L / 2 - 8, top, 0)
        elif key == "screen":  # her face, just behind the camera on the head
            pos = (L / 2 - 75, head_y, -35)
            size = (12, 90, 90)
        elif key.startswith("battery"):
            pos = (-L / 4, deck_y - size[1] - 2, 0)
        else:
            x += w + 10
        parts.append({"name": name, "kind": "buy", "qty": qty, "material": "", "price": price, "search": search,
                      "desc": "", "shapes": [_box(size, pos)], "color": colour})
    # driving parts
    if kind["key"] in ("rover2", "rover4"):
        big = kind["key"] == "rover4"
        r = 42.5 if big else 33.0
        spots = [(-L / 2 + 50, -1), (-L / 2 + 50, 1), (L / 2 - 50, -1), (L / 2 - 50, 1)] if big else [(-L / 4, -1), (-L / 4, 1)]
        wheels = []
        for xw, side in spots:
            wheels.append(cad.clean_shape({"type": "cylinder", "r": r, "h": 30, "axis": "z",
                                           "pos": [xw, deck_y - r * 2 + 25, side * (W / 2 + 4) + (0 if side > 0 else -30)]}))
        key = "wheel_big" if big else "tt_motors"
        parts.append({"name": PARTS[key][0], "kind": "buy", "qty": dict(kind["parts"]).get(key, 1), "price": PARTS[key][2],
                      "search": PARTS[key][1], "material": "", "desc": "", "shapes": wheels, "color": "black"})
        motor_key = "enc_motor" if big else None
        if motor_key:
            parts.append({"name": PARTS[motor_key][0], "kind": "buy", "qty": 4, "price": PARTS[motor_key][2], "search": PARTS[motor_key][1],
                          "material": "", "desc": "", "color": "steel",
                          "shapes": [_box((75, 25, 25), (xw, deck_y - 30, side * (W / 2 - 45))) for xw, side in spots]})
        else:
            parts.append({"name": PARTS["caster"][0], "kind": "buy", "qty": 1, "price": PARTS["caster"][2], "search": PARTS["caster"][1],
                          "material": "", "desc": "", "color": "silver", "shapes": [_box((30, 30, 30), (L / 2 - 30, deck_y - 32, 0))]})
    if kind["key"] == "tank":
        parts.append({"name": PARTS["track_kit"][0], "kind": "buy", "qty": 1, "price": PARTS["track_kit"][2], "search": PARTS["track_kit"][1],
                      "material": "", "desc": "", "color": "silver",
                      "shapes": [_box((L + 20, 60, 40), (0, 0, side * (W / 2 + 22))) for side in (-1, 1)]})
    # the parts you make: brackets for the head (and arm / legs), in your style
    names_done: dict[str, int] = {}
    for i, what in enumerate(kind["designed"]):
        if what == "chassis":
            continue
        names_done[what] = names_done.get(what, 0) + 1
        n = names_done[what]
        label = what.title() + (f" {n}" if kind["designed"].count(what) > 1 else "")
        if what in ("pan bracket", "tilt bracket", "camera bracket", "arm bracket", "leg bracket"):
            size = {"pan bracket": (90, 45), "tilt bracket": (80, 40), "camera bracket": (70, 35), "arm bracket": (140, 60),
                    "leg bracket": (160, 70)}[what]
            built = designer.build_part("truss bracket", {"length": size[0], "height": size[1]}, style, label)
        elif what == "motor mount":
            built = designer.build_part("motor mount", {}, plate_style, label)
        else:
            built = designer.build_part("servo mount", {}, plate_style, label)
        place = _place_designed(what, n, L, W, top, kind["key"])
        for part in built:
            for s in part["shapes"]:
                s["pos"] = [s["pos"][0] + place[0], s["pos"][1] + place[1], s["pos"][2] + place[2]]
            parts.append(part)
    return [cad.clean_part(p, i) for i, p in enumerate(parts)]


def _place_designed(what: str, n: int, L: float, W: float, top: float, kind: str) -> tuple[float, float, float]:
    if what == "pan bracket":
        return (L / 2 - 110, top, -25)
    if what == "tilt bracket":
        return (L / 2 - 100, top + 50, 25)
    if what == "camera bracket":
        return (L / 2 - 80, top, -20)
    if what == "arm bracket":
        return (-L / 2 + 10 + (n - 1) * 120, top + 20 + (n - 1) * 40, W / 2 - 40)
    if what == "leg bracket":
        side = -1 if n % 2 else 1
        row = (n - 1) // 2
        return (-L / 2 + row * (L / 2) - 40, -20, side * (W / 2 + 10) - (0 if side > 0 else 30))
    if what == "motor mount":
        return (-L / 2 + 30 + ((n - 1) % 2) * (L - 110), top - 60, (W / 2 - 60) * (-1 if n <= 2 else 1))
    return (0, top, 0)


def plan(spoken: str, *, project_name: str = "Silva robot body", say=None) -> dict[str, Any]:
    """Make the robot body project. Returns {"project", "kind", "estimate", "budget", "rows"}."""
    from silva.projects import designer, store

    budget = budget_from(spoken)
    kind, rows = options(budget)
    if kind is None:
        return {"project": None, "kind": None, "budget": budget, "rows": rows, "estimate": rows[0][1]}
    project = store.find(project_name) or store.create(project_name, f"A body for Silva: {kind['name'].lower()}, about ${budget:.0f}.")
    style = project.get("style") or designer.STYLES[designer.DEFAULT_STYLE]
    parts = assemble(kind, style)

    def edit(data):
        data["parts"] = parts
        data["budget"] = budget
        data["robot_kind"] = kind["key"]
        data["style"] = style
        data["category"] = "Electronics"
        data["brief"] = (f"A body for Silva: {kind['name'].lower()} that {kind['moves']}. Budget ${budget:.0f}; "
                         f"first estimate ${estimate(kind):.0f}.")
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, f"Designed the {kind['name'].lower()} ({len(parts)} parts) for a ${budget:.0f} budget.")

    project = store.change(project["slug"], edit) or project
    store.set_current(project["slug"])
    return {"project": project, "kind": kind, "budget": budget, "rows": rows, "estimate": estimate(kind)}


def check_prices(project: dict, say=None) -> None:
    """In the background: look up every bought part's real price on the project's cost board, then compare."""
    def run() -> None:
        try:
            from silva.projects import kinds as K

            rows = [{"role": "Part", "name": p.get("search") or p["name"], "qty": int(p.get("qty", 1))}
                    for p in project.get("parts") or [] if p.get("kind") == "buy"]
            name, total, found = K.fill_cost_board(project, rows, pause=0.4)
            budget = float(project.get("budget") or 0)
            if say:
                if found == 0:
                    say("I couldn't find live prices right now, so the cost board shows my estimates as zero for now. "
                        "It keeps checking.")
                elif budget and total > budget:
                    say(f"Prices are in: ${total:.0f} for what I found, over your ${budget:.0f} budget by ${total - budget:.0f}. "
                        "Say make it cheaper and I'll drop to a simpler body, or keep it and buy it in steps.")
                else:
                    say(f"Prices are in: ${total:.0f} for the {found} parts I found, inside your ${budget:.0f} budget. "
                        "It's all on the cost board, check them before buying.")
        except Exception as exc:
            from silva.logger import log_info

            log_info(f"Robot body prices: {exc}")
    threading.Thread(target=run, name="silva-robot-prices", daemon=True).start()


def summary(kind: dict, budget: float, rows: list[tuple[dict, float]]) -> str:
    others = "; ".join(f"{k['name'].lower()} about ${c:.0f}" for k, c in rows if k is not kind)
    return (f"For ${budget:.0f}, the best fit is a {kind['name'].lower()}: it {kind['moves']}. My first estimate is "
            f"${estimate(kind):.0f}. The others: {others}.")


def wanted(text: str) -> bool:
    t = text.lower()
    return bool(re.search(r"\b(?:design|build|make|plan|create|sketch)\b.*\b(?:robot body|robot for (?:you|yourself|silva)|body for "
                          r"(?:you|yourself|silva|her)|(?:your|her|silva'?s) (?:own )?(?:robot )?body|something (?:you|silva|she) can move "
                          r"(?:on|in|with|around|by yourself)|robot (?:you|silva|she) can (?:move|drive|walk|ride) (?:on|in|around|with)?)", t))

