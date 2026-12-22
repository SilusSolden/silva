"""Ready-made pieces for the part designer, with real sizes and enough detail to see where things go:
servos, micro servos, cameras, mini cameras, circuit boards (Raspberry Pi, ESP32, a plain board), gears, tires,
tracks, motors, batteries, speakers, screens, and wires (a wiring diagram drawn in 3D: red power, black ground,
yellow signal). Sizes are millimetres; every piece is built from cad.py shapes so it shows in the 3D design view,
the hologram, the step-by-step build and the STL export.

Colours: any of the ~150 web colour names ("hot pink", "navy", "olive drab"), a hex code like #ff8800, or
"your choice" (she picks a palette that goes together).
"""

from __future__ import annotations

import math
import random
import re
from typing import Any

from silva.projects import cad


# ------------------------------------------------------------------ colours (the standard web colour names)
WEB_COLOURS = {
    "aliceblue": "#f0f8ff", "antiquewhite": "#faebd7", "aqua": "#00ffff", "aquamarine": "#7fffd4", "azure": "#f0ffff",
    "beige": "#f5f5dc", "bisque": "#ffe4c4", "black": "#000000", "blanchedalmond": "#ffebcd", "blue": "#0000ff",
    "blueviolet": "#8a2be2", "brown": "#a52a2a", "burlywood": "#deb887", "cadetblue": "#5f9ea0", "chartreuse": "#7fff00",
    "chocolate": "#d2691e", "coral": "#ff7f50", "cornflowerblue": "#6495ed", "cornsilk": "#fff8dc", "crimson": "#dc143c",
    "cyan": "#00ffff", "darkblue": "#00008b", "darkcyan": "#008b8b", "darkgoldenrod": "#b8860b", "darkgray": "#a9a9a9",
    "darkgreen": "#006400", "darkgrey": "#a9a9a9", "darkkhaki": "#bdb76b", "darkmagenta": "#8b008b", "darkolivegreen": "#556b2f",
    "darkorange": "#ff8c00", "darkorchid": "#9932cc", "darkred": "#8b0000", "darksalmon": "#e9967a", "darkseagreen": "#8fbc8f",
    "darkslateblue": "#483d8b", "darkslategray": "#2f4f4f", "darkslategrey": "#2f4f4f", "darkturquoise": "#00ced1",
    "darkviolet": "#9400d3", "deeppink": "#ff1493", "deepskyblue": "#00bfff", "dimgray": "#696969", "dimgrey": "#696969",
    "dodgerblue": "#1e90ff", "firebrick": "#b22222", "floralwhite": "#fffaf0", "forestgreen": "#228b22", "fuchsia": "#ff00ff",
    "gainsboro": "#dcdcdc", "ghostwhite": "#f8f8ff", "gold": "#ffd700", "goldenrod": "#daa520", "gray": "#808080",
    "grey": "#808080", "green": "#008000", "greenyellow": "#adff2f", "honeydew": "#f0fff0", "hotpink": "#ff69b4",
    "indianred": "#cd5c5c", "indigo": "#4b0082", "ivory": "#fffff0", "khaki": "#f0e68c", "lavender": "#e6e6fa",
    "lavenderblush": "#fff0f5", "lawngreen": "#7cfc00", "lemonchiffon": "#fffacd", "lightblue": "#add8e6", "lightcoral": "#f08080",
    "lightcyan": "#e0ffff", "lightgoldenrodyellow": "#fafad2", "lightgray": "#d3d3d3", "lightgreen": "#90ee90",
    "lightgrey": "#d3d3d3", "lightpink": "#ffb6c1", "lightsalmon": "#ffa07a", "lightseagreen": "#20b2aa", "lightskyblue": "#87cefa",
    "lightslategray": "#778899", "lightslategrey": "#778899", "lightsteelblue": "#b0c4de", "lightyellow": "#ffffe0",
    "lime": "#00ff00", "limegreen": "#32cd32", "linen": "#faf0e6", "magenta": "#ff00ff", "maroon": "#800000",
    "mediumaquamarine": "#66cdaa", "mediumblue": "#0000cd", "mediumorchid": "#ba55d3", "mediumpurple": "#9370db",
    "mediumseagreen": "#3cb371", "mediumslateblue": "#7b68ee", "mediumspringgreen": "#00fa9a", "mediumturquoise": "#48d1cc",
    "mediumvioletred": "#c71585", "midnightblue": "#191970", "mintcream": "#f5fffa", "mistyrose": "#ffe4e1", "moccasin": "#ffe4b5",
    "navajowhite": "#ffdead", "navy": "#000080", "oldlace": "#fdf5e6", "olive": "#808000", "olivedrab": "#6b8e23",
    "orange": "#ffa500", "orangered": "#ff4500", "orchid": "#da70d6", "palegoldenrod": "#eee8aa", "palegreen": "#98fb98",
    "paleturquoise": "#afeeee", "palevioletred": "#db7093", "papayawhip": "#ffefd5", "peachpuff": "#ffdab9", "peru": "#cd853f",
    "pink": "#ffc0cb", "plum": "#dda0dd", "powderblue": "#b0e0e6", "purple": "#800080", "rebeccapurple": "#663399",
    "red": "#ff0000", "rosybrown": "#bc8f8f", "royalblue": "#4169e1", "saddlebrown": "#8b4513", "salmon": "#fa8072",
    "sandybrown": "#f4a460", "seagreen": "#2e8b57", "seashell": "#fff5ee", "sienna": "#a0522d", "silver": "#c0c0c0",
    "skyblue": "#87ceeb", "slateblue": "#6a5acd", "slategray": "#708090", "slategrey": "#708090", "snow": "#fffafa",
    "springgreen": "#00ff7f", "steelblue": "#4682b4", "tan": "#d2b48c", "teal": "#008080", "thistle": "#d8bfd8",
    "tomato": "#ff6347", "turquoise": "#40e0d0", "violet": "#ee82ee", "wheat": "#f5deb3", "white": "#ffffff",
    "whitesmoke": "#f5f5f5", "yellow": "#ffff00", "yellowgreen": "#9acd32",
    # a few more people say
    "gunmetal": "#2a3439", "carbon": "#2b2b2b", "matte black": "#1c1c1c", "aluminium": "#c8ccd0", "aluminum": "#c8ccd0",
    "copper": "#b87333", "bronze": "#cd7f32", "brass": "#b5a642", "titanium": "#878681", "neon green": "#39ff14",
    "neon pink": "#ff6ec7", "electric blue": "#7df9ff", "mint": "#98ff98", "rose gold": "#b76e79", "sky": "#87ceeb",
}
PALETTES = [["#2b2d31", "#ef7d32", "#c8ccd0", "#38c6e0"], ["#f2f0ea", "#3d6fe0", "#23356e", "#f2c94c"],
            ["#1c1c1c", "#39ff14", "#7df9ff", "#878681"], ["#8a5a3b", "#efe8d2", "#4caf6a", "#2b2d31"],
            ["#ffffff", "#ff6ec7", "#7d4fd1", "#2b2b2b"]]


def colour(words: str) -> str:
    """"hot pink" / "navy blue" / "#ff8800" -> a hex colour, or ""."""
    text = str(words or "").strip().lower()
    m = re.search(r"#?([0-9a-f]{6})\b", text)
    if m and ("#" in text or re.fullmatch(r"[0-9a-f]{6}", text)):
        return "#" + m.group(1)
    squashed = re.sub(r"[^a-z]", "", text)
    for name in sorted(WEB_COLOURS, key=len, reverse=True):
        if re.sub(r"[^a-z]", "", name) == squashed:
            return WEB_COLOURS[name]
    hits = []  # "a nice navy blue" -> navy (the longest name; if equal, the one said first)
    for name in WEB_COLOURS:
        m = re.search(rf"\b{re.escape(name)}\b", text)
        if m:
            hits.append((-len(name), m.start(), name))
    if not hits:
        for name in WEB_COLOURS:
            if " " not in name and len(name) > 3 and name in squashed:
                hits.append((-len(name), squashed.index(name), name))
    return WEB_COLOURS[min(hits)[2]] if hits else ""


def palette() -> list[str]:
    return random.choice(PALETTES)


# ------------------------------------------------------------------ pieces (each one is a list of shapes, at 0,0,0)
def _box(w, h, d, x=0.0, y=0.0, z=0.0):
    return {"type": "box", "size": [w, h, d], "pos": [x, y, z]}


def _cyl(r, h, axis="y", x=0.0, y=0.0, z=0.0):
    return {"type": "cylinder", "r": r, "h": h, "axis": axis, "pos": [x, y, z]}


def gear_outline(teeth: int, module: float = 2.0) -> list[list[float]]:
    """A spur gear's outline: teeth with sloped sides, around a circle (pitch diameter = teeth x module)."""
    teeth = max(8, min(120, int(teeth)))
    r_pitch = teeth * module / 2
    r_out, r_root = r_pitch + module, r_pitch - 1.25 * module
    pts = []
    step = 2 * math.pi / teeth
    for k in range(teeth):
        a = k * step
        for frac, r in ((0.0, r_root), (0.18, r_root), (0.32, r_out), (0.58, r_out), (0.72, r_root)):
            ang = a + frac * step
            pts.append([r * math.cos(ang), r * math.sin(ang)])
    return pts


PIECES: dict[str, dict[str, Any]] = {
    "servo": {"name": "Servo (MG996R)", "kind": "buy", "color": "#2b2d31", "price": 6.0, "search": "MG996R servo",
              "desc": "Standard servo: 40 x 20 x 37 mm, ears with 4 screw holes, a horn on top that turns 180 degrees."},
    "micro servo": {"name": "Micro servo (MG90S)", "kind": "buy", "color": "#3d6fe0", "price": 3.5, "search": "MG90S micro servo",
                    "desc": "Small servo: 23 x 12 x 22 mm, for light parts like eyelids or a small head."},
    "camera": {"name": "Camera Module 3", "kind": "buy", "color": "#2e8b57", "price": 25.0, "search": "Raspberry Pi Camera Module 3",
               "desc": "25 x 24 mm board with the lens in the middle; a ribbon cable to the Pi."},
    "mini camera": {"name": "Mini camera (8 mm)", "kind": "buy", "color": "#1c1c1c", "price": 12.0, "search": "8mm USB endoscope camera",
                    "desc": "A tiny 8 mm round camera on a cable: fits in an eye or a finger."},
    "esp32 camera": {"name": "ESP32-CAM board", "kind": "buy", "color": "#2b2d31", "price": 10.0, "search": "ESP32-CAM board",
                     "desc": "A camera with its own Wi-Fi board, 40 x 27 mm."},
    "raspberry pi": {"name": "Raspberry Pi 5", "kind": "buy", "color": "#2e8b57", "price": 60.0, "search": "Raspberry Pi 5 4GB",
                     "desc": "Her body's computer: 85 x 56 mm, 4 mounting holes (M2.5), USB and network on one end."},
    "esp32": {"name": "ESP32 board", "kind": "buy", "color": "#2b2d31", "price": 10.0, "search": "ESP32 DevKitC",
              "desc": "Small helper board (55 x 28 mm) for motors and sensors."},
    "circuit board": {"name": "Circuit board", "kind": "buy", "color": "#2e8b57", "price": 5.0, "search": "70x50mm prototype PCB",
                      "desc": "A 70 x 50 mm prototype board for your own circuits, 4 corner holes."},
    "gear": {"name": "Gear", "kind": "print", "color": "", "desc": "A spur gear (module 2)."},
    "tire": {"name": "Tire", "kind": "buy", "color": "#1c1c1c", "price": 7.0, "search": "85mm robot wheel 6mm hub",
             "desc": "An 85 mm rubber tire on a hub."},
    "tracks": {"name": "Track", "kind": "buy", "color": "#2b2b2b", "price": 30.0, "search": "robot tank track set",
               "desc": "A rubber track loop with a drive sprocket and road wheels."},
    "motor": {"name": "Gear motor", "kind": "buy", "color": "#c8ccd0", "price": 15.0, "search": "25GA370 12V gear motor",
              "desc": "A 12 V motor with a gearbox, 25 mm round, shaft on the end."},
    "battery": {"name": "Battery (3S LiPo)", "kind": "buy", "color": "#ef7d32", "price": 25.0, "search": "3S 2200mAh LiPo",
                "desc": "11.1 V battery, 105 x 35 x 25 mm. Low voltage only; charge it in a LiPo bag."},
    "speaker": {"name": "Speaker", "kind": "buy", "color": "#2b2d31", "price": 6.0, "search": "40mm 3W speaker",
                "desc": "A 40 mm round speaker (her voice)."},
    "screen": {"name": "Round screen", "kind": "buy", "color": "#1c1c1c", "price": 32.0, "search": "3.5 inch round LCD",
               "desc": "A round display for her face."},
}
ALIASES = {"servos": "servo", "servo motor": "servo", "big servo": "servo", "small servo": "micro servo", "tiny servo": "micro servo",
           "micro servos": "micro servo", "cam": "camera", "pi camera": "camera", "eye camera": "mini camera",
           "tiny camera": "mini camera", "small camera": "mini camera", "endoscope camera": "mini camera", "esp32 cam": "esp32 camera",
           "esp32-cam": "esp32 camera", "pi": "raspberry pi", "raspberry pi 5": "raspberry pi", "pi 5": "raspberry pi",
           "brain board": "raspberry pi", "board": "circuit board", "pcb": "circuit board", "circuit": "circuit board",
           "gears": "gear", "cog": "gear", "sprocket": "gear", "tires": "tire", "tyre": "tire", "tyres": "tire", "wheel": "tire",
           "wheels": "tire", "track": "tracks", "treads": "tracks", "tank tracks": "tracks", "gear tracks": "tracks",
           "motors": "motor", "dc motor": "motor", "batteries": "battery", "lipo": "battery", "speakers": "speaker",
           "display": "screen", "face screen": "screen"}


def piece_for(words: str) -> str:
    text = str(words or "").lower()
    for name in sorted(list(PIECES) + list(ALIASES), key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", text):
            return ALIASES.get(name, name)
    return ""


def shapes_for(key: str, **opt) -> list[dict]:
    """The piece's shapes with its bottom-centre at 0,0,0."""
    if key == "servo":
        return [_box(40, 37, 20, 0, 0, 0), _box(54, 2.5, 20, 0, 27, 0), _cyl(6, 4, "y", 10, 37, 0), _cyl(2.5, 6, "y", 10, 41, 0),
                _box(30, 2, 6, 18, 45, 0)]
    if key == "micro servo":
        return [_box(23, 22, 12, 0, 0, 0), _box(32, 2, 12, 0, 15.5, 0), _cyl(3, 4, "y", 6, 22, 0), _box(18, 1.5, 4, 10, 26, 0)]
    if key == "camera":
        return [_box(25, 1.2, 24, 0, 0, 0), _box(8.5, 4.5, 8.5, 0, 1.2, 0), _cyl(3.5, 3, "y", 0, 5.7, 0), _box(16, 1, 6, 0, 0, -14)]
    if key == "mini camera":
        return [_cyl(4.25, 15, "z", 0, 0, 0), _cyl(1.6, 40, "z", 0, 2.65, -40)]
    if key == "esp32 camera":
        return [_box(40, 1.2, 27, 0, 0, 0), _box(8.5, 5, 8.5, 8, 1.2, 0), _cyl(3.5, 3, "y", 8, 6.2, 0), _box(13, 2, 18, -10, 1.2, 0)]
    if key in ("raspberry pi", "esp32", "circuit board"):
        w, d = {"raspberry pi": (85, 56), "esp32": (55, 28), "circuit board": (70, 50)}[key]
        holes = [[3.5, 3.5, 1.35], [w - 3.5, 3.5, 1.35], [3.5, d - 3.5, 1.35], [w - 3.5, d - 3.5, 1.35]] if key != "esp32" else []
        board = {"type": "plate", "outline": cad.round_corners([[0, 0], [w, 0], [w, d], [0, d]], 3), "holes": holes, "cuts": [],
                 "t": 1.6, "plane": "xz", "pos": [-w / 2, 0, -d / 2]}
        shapes = [board]
        if key == "raspberry pi":
            shapes += [_box(15, 2.5, 15, -5, 1.6, 0), _box(17, 16, 13, 35, 1.6, -18), _box(17, 16, 13, 35, 1.6, -2),
                       _box(21, 13.5, 16, 33, 1.6, 17), _box(50, 8.5, 5, -8, 1.6, -25.5)]
        elif key == "esp32":
            shapes += [_box(18, 3, 25.5, 14, 1.6, 0), _box(2.5, 8, 26, -26, 1.6, 0), _box(48, 8.5, 2.5, 0, -8.5, 12.5),
                       _box(48, 8.5, 2.5, 0, -8.5, -12.5)]
        else:
            shapes += [_box(10, 3, 10, -15, 1.6, 0), _box(25, 8.5, 2.5, 12, 1.6, -18)]
        return shapes
    if key == "gear":
        teeth = int(opt.get("teeth") or 20)
        module = float(opt.get("module") or 2.0)
        outline = gear_outline(teeth, module)
        r = teeth * module / 2
        holes = [[0, 0, max(2.5, r * 0.15)]] + ([[r * 0.55 * math.cos(a), r * 0.55 * math.sin(a), max(2.0, r * 0.12)]
                                                for a in (0, 2.09, 4.19)] if r > 20 else [])
        return [{"type": "plate", "outline": outline, "holes": holes, "cuts": [], "t": float(opt.get("t") or 6), "plane": "xy",
                 "pos": [0, r + module, 0]}]
    if key == "tire":
        r = float(opt.get("r") or 42.5)
        return [_cyl(r, 32, "z", 0, 0, -16), _cyl(r * 0.6, 34, "z", 0, r - r * 0.6, -17), _cyl(3, 50, "z", 0, r - 3, -25)]
    if key == "tracks":
        L, R, W = float(opt.get("length") or 220), 32.0, float(opt.get("width") or 40)

        def stadium(rad):
            pts = []
            for k in range(13):
                a = math.pi / 2 + math.pi * k / 12
                pts.append([R + rad * math.cos(a), R + rad * math.sin(a)])
            for k in range(13):
                a = -math.pi / 2 + math.pi * k / 12
                pts.append([L - R + rad * math.cos(a), R + rad * math.sin(a)])
            return pts
        loop = {"type": "plate", "outline": stadium(R), "holes": [], "cuts": [stadium(R - 6)[::-1]], "t": W, "plane": "xy",
                "pos": [-L / 2, 0, -W / 2]}
        wheels = [_cyl(R - 7, W - 6, "z", -L / 2 + R + (L - 2 * R) * k / 3, 7, -W / 2 + 3) for k in range(4)]
        sprocket = {"type": "plate", "outline": gear_outline(14, 3.6), "holes": [[0, 0, 3]], "cuts": [], "t": W - 4, "plane": "xy",
                    "pos": [L / 2 - R, R, -W / 2 + 2]}
        return [loop] + wheels + [sprocket]
    if key == "motor":
        return [_cyl(12.5, 30, "x", 0, 0, 0), _box(22, 25, 25, 41, 0, 0), _cyl(3, 14, "x", 52, 9.5, 0)]
    if key == "battery":
        return [_box(105, 25, 35, 0, 0, 0), _box(10, 8, 8, 57, 8, 8)]
    if key == "speaker":
        return [_cyl(20, 6, "y", 0, 0, 0), _cyl(14, 4, "y", 0, 6, 0)]
    if key == "screen":
        return [_cyl(45, 8, "z", 0, 0, 0), _cyl(40, 1, "z", 0, 5, 8)]
    return [_box(30, 20, 30)]


def make(key: str, name: str = "", **opt) -> dict[str, Any]:
    info = PIECES[key]
    title = name or info["name"]
    if key == "gear":
        title = name or f"Gear ({int(opt.get('teeth') or 20)} teeth)"
    return {"name": title, "kind": info["kind"], "qty": 1, "material": "" if info["kind"] == "buy" else "PETG",
            "desc": info["desc"], "color": info.get("color", ""), "price": info.get("price"), "search": info.get("search", ""),
            "shapes": shapes_for(key, **opt)}


def move(part: dict, dx: float, dy: float, dz: float) -> dict:
    for s in part["shapes"]:
        s["pos"] = [s["pos"][0] + dx, s["pos"][1] + dy, s["pos"][2] + dz]
        if s["type"] == "line":
            s["from"] = [s["from"][0] + dx, s["from"][1] + dy, s["from"][2] + dz]
            s["to"] = [s["to"][0] + dx, s["to"][1] + dy, s["to"][2] + dz]
    return part


# ------------------------------------------------------------------ wires: a wiring diagram in 3D
POWERED = re.compile(r"servo|motor|camera|pi|esp32|board|speaker|screen|sensor|driver", re.I)


def wires(parts: list[dict]) -> list[dict]:
    """Red (power), black (ground) and yellow (signal) wires from the battery and the main board to each piece."""
    def centre(p):
        low, high = cad.part_bounds(cad.clean_part(p))
        return [(low[i] + high[i]) / 2 for i in range(3)], high

    board = next((p for p in parts if re.search(r"raspberry pi|esp32 board|circuit board", p["name"], re.I)), None)
    battery = next((p for p in parts if re.search(r"battery", p["name"], re.I) and cad.part_bounds(cad.clean_part(p))[0][1] > -300), None)
    out = []
    if not board and not battery:
        return out
    for p in parts:
        if p in (board, battery) or not POWERED.search(p["name"]) or p.get("kind") == "wire":
            continue
        c, high = centre(p)
        for colour_name, src, offset in (("red", battery, 0.0), ("black", battery, 4.0), ("yellow", board, 0.0)):
            if src is None:
                continue
            a, _h = centre(src)
            a = [a[0] + offset, a[1], a[2]]
            mid = [(a[0] + c[0]) / 2, max(a[1], c[1]) + 25, (a[2] + c[2]) / 2]   # wires arc up over things
            out.append({"type": "line", "from": a, "to": mid, "r": 0.7, "pos": a, "_c": colour_name})
            out.append({"type": "line", "from": mid, "to": [c[0] + offset, c[1], c[2]], "r": 0.7, "pos": mid, "_c": colour_name})
    groups = {}
    for s in out:
        groups.setdefault(s.pop("_c"), []).append(s)
    return [{"name": f"Wires ({name}: {'power' if name == 'red' else 'ground' if name == 'black' else 'signal'})", "kind": "buy",
             "qty": 1, "material": "silicone wire", "color": {"red": "#e0533d", "black": "#2b2d31", "yellow": "#f2c94c"}[name],
             "desc": "Low voltage only (the battery is 11.1 V; the boards run on 5 V from the step-down converter).",
             "search": "22AWG silicone wire", "shapes": shapes} for name, shapes in groups.items()]
