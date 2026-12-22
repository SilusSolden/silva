"""Looking over a design like an engineer: where every cable plugs in, neat cable runs, cooling, and her opinion.

  ports(part)        the connectors on a piece (the Pi's 5 V pin, its camera port, a servo's plug, a battery's XT60...)
  auto_wiring(parts) which connector goes to which (battery -> switch/fuse -> motor driver and 5 V converter -> Pi ...)
  route(parts, wiring)  cables as neat runs along the deck, around things (not through them), bundled side by side
  scan(parts)        cooling, airflow, fans, vents, and where everything plugs in, for every board
  review(parts)      her opinion: what would make it better, why, and a key to build it ("show me what you mean")
  apply(parts, key)  builds one suggestion (you see it in the design first; "undo" puts it back)
  arm(parts) / legs(parts) / traction(parts)   bigger changes you can ask for
  abilities(parts)   what it can do, and what it can't yet

Everything is low voltage (a 3S LiPo is 11.1 V, the boards run on 5 V). Mains wiring is never part of a design.
"""

from __future__ import annotations

import heapq
import math
import re
from silva.projects import cad, components

# connector spots as fractions of a piece's box: (name, fx, fy (1 = top), fz, kind)
PORTS: list[tuple[str, list[tuple[str, float, float, float, str]]]] = [
    (r"raspberry pi", [("5V pin", 0.25, 1, 0.08, "power"), ("GND pin", 0.30, 1, 0.08, "ground"), ("GPIO I2C", 0.35, 1, 0.08, "signal"),
                       ("GPIO PWM", 0.45, 1, 0.08, "signal"), ("camera port", 0.55, 1, 0.5, "data"), ("USB", 0.97, 0.7, 0.35, "data"),
                       ("USB-C power", 0.12, 0.6, 0.97, "power")]),
    (r"esp32", [("5V pin", 0.1, 0.6, 0.0, "power"), ("GND pin", 0.15, 0.6, 0.0, "ground"), ("GPIO 18", 0.5, 0.6, 0.0, "signal"),
                ("GPIO 19", 0.55, 0.6, 0.0, "signal"), ("GPIO 21 SDA", 0.6, 0.6, 1.0, "signal"), ("USB", 0.0, 0.8, 0.5, "data")]),
    (r"pca9685|servo driver", [("V+ power", 0.0, 1, 0.5, "power"), ("GND", 0.0, 1, 0.4, "ground"), ("I2C in", 1.0, 1, 0.5, "signal")]
     + [(f"servo {i}", 0.15 + 0.045 * i, 1, 0.95, "signal") for i in range(16)]),
    (r"motor driver|tb6612|10 a", [("power in", 0.0, 1, 0.3, "power"), ("GND", 0.0, 1, 0.5, "ground"), ("control", 1.0, 1, 0.5, "signal"),
                                   ("motor A", 0.3, 1, 1.0, "motor"), ("motor B", 0.7, 1, 1.0, "motor")]),
    (r"step-down|buck|5 v 5 a", [("in", 0.0, 1, 0.5, "power"), ("out 5V", 1.0, 1, 0.5, "power")]),
    (r"switch \+ inline fuse|fuse", [("in", 0.0, 0.5, 0.5, "power"), ("out", 1.0, 0.5, 0.5, "power")]),
    (r"battery|lipo", [("XT60 plug", 1.0, 0.6, 0.6, "power")]),
    (r"servo", [("plug", 0.5, 0.15, 0.0, "signal")]),
    (r"motor", [("terminals", 0.0, 0.5, 0.5, "motor")]),
    (r"camera", [("ribbon / cable", 0.5, 0.0, 0.0, "data")]),
    (r"microphone|mic\b", [("USB", 0.5, 0.0, 0.0, "data")]),
    (r"amplifier|speaker", [("speaker wires", 0.5, 0.0, 0.5, "signal")]),
    (r"distance sensor|vl53|tof|mpu6050|imu|sensor", [("I2C", 0.5, 1, 0.0, "signal")]),
    (r"display|screen", [("cable", 0.5, 0.0, 0.5, "data")]),
    (r"fan", [("fan plug", 0.0, 0.5, 0.5, "power")]),
]
COLOURS = {"power": "#e0533d", "ground": "#2b2d31", "signal": "#f2c94c", "data": "#3d6fe0", "motor": "#ef7d32"}
HOT = re.compile(r"raspberry pi|10 a|motor driver|step-down|buck|esp32", re.I)


def _box(part) -> tuple[tuple, tuple]:
    return cad.part_bounds(cad.clean_part(part))


def on_robot(part) -> bool:
    return _box(part)[0][1] > -300 and not str(part.get("name", "")).startswith("Cable")


def ports(part) -> list[dict]:
    name = str(part.get("name", "")).lower()
    low, high = _box(part)
    for pattern, rows in PORTS:
        if re.search(pattern, name):
            return [{"part": part["name"], "port": n, "kind": kind,
                     "at": [low[0] + fx * (high[0] - low[0]), low[1] + fy * (high[1] - low[1]), low[2] + fz * (high[2] - low[2])]}
                    for n, fx, fy, fz, kind in rows]
    return []


def all_ports(parts) -> list[dict]:
    return [p for part in parts if on_robot(part) for p in ports(part)]


def _first(parts, pattern):
    return next((p for p in parts if on_robot(p) and re.search(pattern, p["name"], re.I)), None)


def auto_wiring(parts) -> list[dict]:
    """Which plug goes where, the usual way for a small robot."""
    rows: list[dict] = []

    def link(a, ap, b, bp, kind):
        if a is not None and b is not None:
            rows.append({"from": a["name"], "from_port": ap, "to": b["name"], "to_port": bp, "kind": kind})

    battery = _first(parts, r"battery|lipo")
    fuse = _first(parts, r"fuse")
    buck = _first(parts, r"step-down|buck|5 v 5 a")
    driver = _first(parts, r"motor driver|tb6612|10 a")
    pi = _first(parts, r"raspberry pi")
    esp = _first(parts, r"esp32 board|esp32 \(|^esp32")
    sdrv = _first(parts, r"pca9685|servo driver")
    brain = esp or pi
    src = fuse or battery
    link(battery, "XT60 plug", fuse, "in", "power")
    link(src, "out" if fuse else "XT60 plug", driver, "power in", "power")
    link(src, "out" if fuse else "XT60 plug", buck, "in", "power")
    link(buck, "out 5V", pi, "USB-C power", "power")
    link(buck, "out 5V", sdrv, "V+ power", "power")
    link(brain, "GPIO 18" if esp else "GPIO PWM", driver, "control", "signal")
    link(pi, "GPIO I2C", sdrv, "I2C in", "signal")
    if esp and pi:
        link(pi, "USB", esp, "USB", "data")
    n = 0
    for part in parts:
        if not on_robot(part):
            continue
        name = part["name"].lower()
        if re.search(r"servo", name) and not re.search(r"driver|mount|bracket", name) and sdrv is not None:
            link(part, "plug", sdrv, f"servo {n % 16}", "signal")
            n += 1
        elif re.search(r"motor", name) and not re.search(r"driver|mount", name) and driver is not None:
            link(part, "terminals", driver, "motor A" if len([r for r in rows if r["to"] == driver["name"] and r["kind"] == "motor"]) % 2 == 0
                 else "motor B", "motor")
        elif re.search(r"camera", name) and pi is not None:
            link(part, "ribbon / cable", pi, "camera port", "data")
        elif re.search(r"microphone|mic\b", name) and pi is not None:
            link(part, "USB", pi, "USB", "data")
        elif re.search(r"sensor|vl53|tof|mpu", name) and brain is not None:
            link(part, "I2C", brain, "GPIO 21 SDA" if esp else "GPIO I2C", "signal")
        elif re.search(r"fan", name) and pi is not None:
            link(part, "fan plug", pi, "5V pin", "power")
    return rows


def _port_at(parts, name, port):
    part = next((p for p in parts if p["name"] == name), None)
    if part is None:
        return None
    for p in ports(part):
        if p["port"] == port:
            return p["at"]
    low, high = _box(part)
    return [(low[0] + high[0]) / 2, high[1], (low[2] + high[2]) / 2]


def deck(parts):
    """The big flat plate everything sits on."""
    plates = [p for p in parts if on_robot(p) and any(s.get("type") == "plate" and s.get("plane") == "xz" for s in p.get("shapes") or [])]
    return max(plates, key=lambda p: (_box(p)[1][0] - _box(p)[0][0]) * (_box(p)[1][2] - _box(p)[0][2]), default=None)


def route(parts, wiring) -> list[dict]:
    """Cables as neat runs: down from the plug to the deck, along the deck around everything (a grid search),
    then up to the other plug. Each cable gets its own lane, so they lie side by side instead of through things."""
    base = deck(parts)
    cables: dict[str, list] = {}
    if base is None:
        return []
    low, high = _box(base)
    top = high[1]
    step = 5.0
    nx, nz = int((high[0] - low[0]) / step) + 1, int((high[2] - low[2]) / step) + 1
    blocked: dict = {}   # grid cell -> how high the part on it is (a cable that must cross goes over the top, never through)
    for p in parts:
        if p is base or not on_robot(p) or str(p.get("name", "")).startswith("Cable"):
            continue
        for shape in cad.clean_part(p)["shapes"]:  # each shape on its own (four wheels in one part aren't one big block)
            pl, ph = cad.shape_bounds(shape)
            if pl[1] > top + 8 or ph[1] < top - 1:  # not sitting on the deck
                continue
            for i in range(max(0, math.floor((pl[0] - 3 - low[0]) / step)), min(nx, math.ceil((ph[0] + 3 - low[0]) / step) + 1)):
                for k in range(max(0, math.floor((pl[2] - 3 - low[2]) / step)), min(nz, math.ceil((ph[2] + 3 - low[2]) / step) + 1)):
                    blocked[(i, k)] = max(blocked.get((i, k), 0.0), _box(p)[1][1])

    def cell(pt):
        return (max(0, min(nx - 1, int(round((pt[0] - low[0]) / step)))), max(0, min(nz - 1, int(round((pt[2] - low[2]) / step)))))

    def free_near(c):
        if c not in blocked:
            return c
        best = None
        for r in range(1, 30):
            for di in range(-r, r + 1):
                for dk in (-r, r):
                    for q in ((c[0] + di, c[1] + dk), (c[0] + dk, c[1] + di)):
                        if 0 <= q[0] < nx and 0 <= q[1] < nz and q not in blocked:
                            best = q
                            break
                    if best:
                        return best
        return c

    def astar(a, b):
        openq = [(0, a)]
        came = {a: None}
        cost = {a: 0}
        while openq:
            _, c = heapq.heappop(openq)
            if c == b:
                break
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q = (c[0] + d[0], c[1] + d[1])
                if not (0 <= q[0] < nx and 0 <= q[1] < nz):
                    continue
                turn = 0 if came[c] is None or (c[0] - came[c][0], c[1] - came[c][1]) == d else 2  # straight runs are neater
                through = 60 if (q in blocked and q != b) else 0   # under a part only if there's truly no way round
                g = cost[c] + 1 + turn + through
                if g < cost.get(q, 1e9):
                    cost[q] = g
                    came[q] = c
                    heapq.heappush(openq, (g + abs(q[0] - b[0]) + abs(q[1] - b[1]), q))
        if b not in came:
            return [a, b]
        path, c = [], b
        while c is not None:
            path.append(c)
            c = came[c]
        path.reverse()
        return path

    for lane, w in enumerate(wiring):
        a = _port_at(parts, w["from"], w["from_port"])
        b = _port_at(parts, w["to"], w["to_port"])
        if a is None or b is None:
            continue
        y = top + 1.2 + (lane % 6) * 1.6   # each cable in its own lane, stacked neatly
        ca, cb = free_near(cell(a)), free_near(cell(b))
        fa = [low[0] + ca[0] * step, low[2] + ca[1] * step]
        fb = [low[0] + cb[0] * step, low[2] + cb[1] * step]
        def part_top(name):
            part = next((q for q in parts if q["name"] == name), None)
            return _box(part)[1][1] if part is not None else 0.0
        # up off the plug to just above its own part (so it never cuts through it), then across
        ua = max(a[1], y, part_top(w["from"]) if a[1] < part_top(w["from"]) - 1 and abs(a[0] - fa[0]) + abs(a[2] - fa[1]) > 1 else 0) + 4
        ub = max(b[1], y, part_top(w["to"]) if b[1] < part_top(w["to"]) - 1 and abs(b[0] - fb[0]) + abs(b[2] - fb[1]) > 1 else 0) + 4
        # up off the plug, over to a clear spot beside the part, down to the deck, along it, and back up the same way
        pts = [a, [a[0], ua, a[2]], [fa[0], ua, fa[1]], [fa[0], y, fa[1]]]
        run = []
        for c in astar(ca, cb)[1:-1]:
            h = y if c not in blocked else blocked[c] + 3.0   # over the top of a part, if it truly must cross one
            run.append([low[0] + c[0] * step, h, low[2] + c[1] * step])
        for q in run:  # keep only corners and height changes (and go straight up/down when the height changes)
            prev = pts[-1]
            if abs(q[1] - prev[1]) > 0.01:
                pts.append([prev[0], q[1], prev[2]])
            if len(pts) >= 2 and abs(pts[-1][1] - q[1]) < 0.01 and abs(pts[-2][1] - q[1]) < 0.01 and (
                    (abs(pts[-2][0] - pts[-1][0]) < 0.01 and abs(pts[-1][0] - q[0]) < 0.01) or
                    (abs(pts[-2][2] - pts[-1][2]) < 0.01 and abs(pts[-1][2] - q[2]) < 0.01)):
                pts[-1] = q   # still going the same way: extend the run
            else:
                pts.append(q)
        if abs(pts[-1][1] - y) > 0.01:
            pts.append([pts[-1][0], y, pts[-1][2]])
        pts += [[fb[0], y, fb[1]], [fb[0], ub, fb[1]], [b[0], ub, b[2]], b]
        segs = []
        for p, q in zip(pts, pts[1:]):
            if math.dist(p, q) >= 1.0:
                segs.append({"type": "line", "from": list(p), "to": list(q), "r": 0.8, "pos": list(p)})
        cables.setdefault(w["kind"], []).extend(segs)
    names = {"power": "power (red)", "ground": "ground (black)", "signal": "signal (yellow)", "data": "data (blue)", "motor": "motor (orange)"}
    return [{"name": f"Cable {names[k]}", "kind": "buy", "qty": 1, "material": "silicone wire", "color": COLOURS[k],
             "desc": "Low voltage only. Runs along the deck, around the parts, bundled in lanes.", "search": "22AWG silicone wire",
             "shapes": segs} for k, segs in cables.items() if segs]


# ------------------------------------------------------------------ scan: cooling, airflow, plugs
def scan(parts, wiring=None) -> dict:
    wiring = wiring or auto_wiring(parts)
    rob = [p for p in parts if on_robot(p)]
    hot = [p for p in rob if HOT.search(p["name"])]
    fans = [p for p in rob if re.search(r"\bfan\b", p["name"], re.I)]
    covers = [p for p in rob if re.search(r"cover|shell|case|enclosure|box", p["name"], re.I)]
    notes = []
    for h in hot:
        hl, hh = _box(h)
        above = [p for p in rob if p is not h and _box(p)[0][1] >= hh[1] - 1 and _box(p)[0][1] - hh[1] < 15
                 and min(_box(p)[1][0], hh[0]) > max(_box(p)[0][0], hl[0]) and min(_box(p)[1][2], hh[2]) > max(_box(p)[0][2], hl[2])]
        near_fan = any(math.dist([(hl[i] + hh[i]) / 2 for i in range(3)], [(_box(f)[0][i] + _box(f)[1][i]) / 2 for i in range(3)]) < 80
                       for f in fans)
        if above:
            notes.append(f"{h['name']} has {above[0]['name']} right on top of it (under 15 mm): heat gets trapped. Leave a gap or move one.")
        if re.search(r"raspberry pi", h["name"], re.I) and not near_fan:
            notes.append(f"{h['name']} gets hot when she's thinking: mount a 30-40 mm fan above it (or keep its active cooler on).")
        if re.search(r"10 a|motor driver", h["name"], re.I):
            notes.append(f"{h['name']} warms up when the motors work hard: keep it in open air, near the front so air moves over it.")
    if covers:
        notes.append("There's a cover: cut vent slots low at the front and high at the back so air flows through, and put the fan "
                     "blowing out at the back.")
    elif hot:
        notes.append("It's an open frame, so air flows on its own; a fan above the hottest board is enough for now.")
    plugs = [f"{w['from']} ({w['from_port']}) -> {w['to']} ({w['to_port']}), {w['kind']}" for w in wiring]
    boards = [p["name"] for p in rob if re.search(r"raspberry pi|esp32|pca9685|driver|circuit board", p["name"], re.I)]
    if len(boards) > 1:
        notes.append(f"{len(boards)} boards ({', '.join(boards)}): they must share one ground (black) wire, and get power from the "
                     "5 V converter, never straight from the battery.")
    return {"notes": notes, "plugs": plugs, "hot": [h["name"] for h in hot], "fans": [f["name"] for f in fans]}


# ------------------------------------------------------------------ her opinion
def review(parts) -> list[dict]:
    rob = [p for p in parts if on_robot(p)]
    base = deck(parts)
    out: list[dict] = []
    if base is None:
        return [{"key": "chassis", "title": "Add a base plate", "why": "Everything needs something to sit on."}]
    bl, bh = _box(base)
    mid = [(bl[0] + bh[0]) / 2, (bl[2] + bh[2]) / 2]
    battery = _first(parts, r"battery|lipo")
    if battery is not None:
        al, ah = _box(battery)
        c = [(al[0] + ah[0]) / 2, (al[2] + ah[2]) / 2]
        if math.dist(c, mid) > 0.18 * (bh[0] - bl[0]):
            out.append({"key": "battery_middle", "title": "Move the battery to the middle",
                        "why": "It's the heaviest part. In the middle and low, she won't tip when she turns or climbs."})
    if not any(re.search(r"distance sensor|vl53|tof", p["name"], re.I) for p in rob):
        out.append({"key": "add_sensor", "title": "Add a distance sensor at the front",
                    "why": "So she stops before she bumps into things, even in the dark."})
    if any(HOT.search(p["name"]) for p in rob) and not any(re.search(r"\bfan\b", p["name"], re.I) for p in rob):
        out.append({"key": "add_fan", "title": "Add a cooling fan over the Pi",
                    "why": "The Pi 5 slows itself down when it gets hot; a small fan keeps her thinking fast."})
    if any(p["name"].startswith(("Wires (", "Cable")) for p in parts) or len([p for p in rob if ports(p)]) >= 3:
        out.append({"key": "route", "title": "Tidy the cables",
                    "why": "Neat runs along the deck, each plug to the right connector: easier to build, nothing gets caught in the tracks."})
    if not any(re.search(r"gripper|arm", p["name"], re.I) for p in rob):
        out.append({"key": "arm", "title": "Add a robotic arm with a gripper",
                    "why": "So she can pick things up and push buttons, not just look and talk."})
    if any(re.search(r"\btrack\b", p["name"], re.I) for p in rob) and not any(p.get("design", {}).get("traction") for p in rob):
        out.append({"key": "traction", "title": "Add traction to the tracks",
                    "why": "Rubber lugs on the tracks grip carpet and ramps, so she doesn't slip."})
    thin = [p for p in rob if p.get("kind") == "print" and any(s.get("type") == "plate" and s.get("t", 4) < 3 for s in p["shapes"])]
    if thin:
        out.append({"key": "thicker", "title": f"Make {thin[0]['name']} thicker", "why": "Under 3 mm it can bend under load."})
    if not any(re.search(r"bumper", p["name"], re.I) for p in rob):
        out.append({"key": "bumper", "title": "Add a front bumper",
                    "why": "It takes the knocks instead of the camera and the sensor."})
    return out


# ------------------------------------------------------------------ building suggestions and bigger changes
def _add(parts, piece, at) -> None:
    low, high = _box(piece)
    components.move(piece, at[0] - (low[0] + high[0]) / 2, at[1] - low[1], at[2] - (low[2] + high[2]) / 2)
    parts.append(cad.clean_part(piece, len(parts)))


def _unique(parts, name) -> str:
    names = {p["name"] for p in parts}
    if name not in names:
        return name
    n = 2
    while f"{name} {n}" in names:
        n += 1
    return f"{name} {n}"


def arm(parts) -> list[dict]:
    """A 4-joint arm with a gripper at the front of the deck: base turn, shoulder, elbow, wrist, and two fingers."""
    from silva.projects import designer

    base = deck(parts)
    bl, bh = _box(base) if base else ((-100, 0, -80), (100, 6, 80))
    x0, y0, z0 = bh[0] - 45, bh[1], (bl[2] + bh[2]) / 2
    new: list[dict] = []
    turn = components.make("servo", name=_unique(parts, "Arm base servo"))
    _add(new, turn, (x0, y0, z0))
    y = y0 + 45
    for label, length, height in (("Arm upper link", 120, 40), ("Arm forearm link", 100, 34)):
        for piece in designer.build_part("truss bracket", {"length": length, "height": height}, None, _unique(parts + new, label)):
            components.move(piece, x0 - 15, y, z0 - 12)
            new.append(cad.clean_part(piece, len(new)))
        joint = components.make("servo", name=_unique(parts + new, label.replace("link", "joint servo")))
        _add(new, joint, (x0 - 10, y + height * 0.5, z0 + 25))
        y += height + 10
        x0 += length * 0.75
    wrist = components.make("micro servo", name=_unique(parts + new, "Arm wrist servo"))
    _add(new, wrist, (x0, y, z0))
    for side in (-1, 1):
        finger = {"name": _unique(parts + new, "Gripper finger"), "kind": "print", "qty": 1, "material": "PETG", "color": "",
                  "desc": "One of two gripper fingers; a micro servo opens and closes them.",
                  "shapes": [{"type": "plate", "outline": cad.round_corners([[0, 0], [45, 0], [55, 12], [45, 18], [0, 14]], 2),
                              "holes": [[6, 7, 1.6]], "cuts": [], "t": 4, "plane": "xy", "pos": [x0 + 10, y + 5, z0 + side * 10]}]}
        new.append(cad.clean_part(finger, len(new)))
    grip = components.make("micro servo", name=_unique(parts + new, "Gripper servo"))
    _add(new, grip, (x0 + 5, y + 2, z0 - 22))
    return parts + new


def legs(parts, count: int = 4) -> list[dict]:
    """Swap wheels or tracks for walking legs: each leg is a hip servo, a thigh and a shin (truss brackets) and a knee servo."""
    from silva.projects import designer

    drive = re.compile(r"\b(?:tire|tyre|wheel|track|caster|motor mount|gear motor|geared motor|motor with encoder|tt gear)\b", re.I)
    kept = [p for p in parts if not drive.search(p.get("name", ""))]
    base = deck(kept)
    bl, bh = _box(base) if base else ((-100, 60, -80), (100, 66, 80))
    new: list[dict] = []
    spots = [(bl[0] + 30, -1), (bl[0] + 30, 1), (bh[0] - 30, -1), (bh[0] - 30, 1)]
    if count >= 6:
        spots += [((bl[0] + bh[0]) / 2, -1), ((bl[0] + bh[0]) / 2, 1)]
    for i, (x, side) in enumerate(spots[:count], 1):
        z = bh[2] + 14 if side > 0 else bl[2] - 14
        y = bl[1]                                  # under the deck edge: hip, thigh, knee, shin, one under the other
        hip = components.make("servo", name=f"Leg {i} hip servo")
        _add(new, hip, (x, y - 40, z))
        y -= 40
        for label, length in (("thigh", 90), ("shin", 110)):
            for piece in designer.build_part("truss bracket", {"length": length, "height": 32}, {"twin": False}, f"Leg {i} {label}"):
                _stand_up(piece)
                pl, ph = _box(piece)
                components.move(piece, x - (pl[0] + ph[0]) / 2, y - ph[1], z - (pl[2] + ph[2]) / 2 + side * 13)
                new.append(cad.clean_part(piece, len(new)))
                y -= ph[1] - pl[1]
            if label == "thigh":
                knee = components.make("servo", name=f"Leg {i} knee servo")
                _add(new, knee, (x, y - 37, z))
                y -= 37
    note = {"name": "Servo driver (PCA9685) for the legs", "kind": "buy", "qty": 1, "price": 9.0, "search": "PCA9685 servo driver",
            "material": "", "desc": f"{count * 2} leg servos need one 16-channel driver.", "color": "#3d6fe0",
            "shapes": [{"type": "box", "size": [62, 10, 25], "pos": [(bl[0] + bh[0]) / 2 - 40, bh[1], bl[2] + 20]}]}
    if not any(re.search(r"pca9685|servo driver", p["name"], re.I) for p in kept):
        new.append(cad.clean_part(note, len(new)))
    return kept + new


def _stand_up(part) -> None:
    """Turn a lying-along bracket to hang straight down (a quarter turn of its sketch), like a leg."""
    for sh in part.get("shapes") or []:
        if sh.get("type") != "plate":
            continue
        sh["outline"] = [[v, -u] for u, v in sh["outline"]]
        sh["holes"] = [[v, -u, r] for u, v, r in sh["holes"]]
        sh["cuts"] = [[[v, -u] for u, v in c] for c in sh["cuts"]]


def traction(parts) -> list[dict]:
    """Rubber lugs (cleats) all the way round each track, so it grips."""
    out = []
    for p in parts:
        if re.search(r"\btrack\b", p.get("name", ""), re.I) and p.get("shapes"):
            loop = next((s for s in p["shapes"] if s.get("type") == "plate"), None)
            if loop is not None and not p.get("design", {}).get("traction"):
                lugs = []
                outline = loop["outline"]
                dist = 0.0
                for a, b in zip(outline, outline[1:] + outline[:1]):
                    seg = math.dist(a, b)
                    for k in range(int((dist % 14 + seg) // 14)):
                        f = (14 * (k + 1) - dist % 14) / max(seg, 1e-6)
                        if 0 <= f <= 1:
                            u, v = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
                            pt = cad._plate_point(loop, u, v, 0.0, loop["pos"])
                            lugs.append({"type": "box", "size": [5, 3.5, loop["t"] + 2], "pos": [pt[0], pt[1] - 1.5, pt[2] + loop["t"] / 2]})
                    dist += seg
                p = dict(p, shapes=p["shapes"] + [cad.clean_shape(s) for s in lugs],
                         design=dict(p.get("design") or {}, traction=True), desc="Rubber track with lugs all round for grip.")
        out.append(p)
    return out


def apply(parts, key: str) -> tuple[list[dict], str]:
    """Build one suggestion. -> (new parts, what changed)."""
    parts = [dict(p) for p in parts]
    base = deck(parts)
    bl, bh = _box(base) if base else ((-100, 0, -80), (100, 6, 80))
    if key == "battery_middle":
        bat = _first(parts, r"battery|lipo")
        if bat is not None:
            al, ah = _box(bat)
            components.move(bat, (bl[0] + bh[0]) / 2 - (al[0] + ah[0]) / 2, 0, (bl[2] + bh[2]) / 2 - (al[2] + ah[2]) / 2)
        return parts, "Moved the battery to the middle, under the deck."
    if key == "add_sensor":
        piece = {"name": _unique(parts, "Distance sensor (VL53L1X)"), "kind": "buy", "qty": 1, "price": 10.0, "search": "VL53L1X sensor",
                 "material": "", "color": "#3d6fe0", "desc": "Measures the distance in front of her up to 4 m.",
                 "shapes": [{"type": "box", "size": [5, 15, 20], "pos": [0, 0, 0]}]}
        _add(parts, piece, (bh[0] - 4, bh[1], (bl[2] + bh[2]) / 2))
        return parts, "Added a distance sensor at the front edge."
    if key == "add_fan":
        pi = _first(parts, r"raspberry pi|esp32") or base
        pl, ph = _box(pi)
        fan = {"name": _unique(parts, "Cooling fan (40 mm)"), "kind": "buy", "qty": 1, "price": 5.0, "search": "40mm 5V fan",
               "material": "", "color": "#2b2d31", "desc": "A 5 V fan 10 mm above the board, blowing down onto it.",
               "shapes": [{"type": "box", "size": [40, 10, 40], "pos": [0, 0, 0]},
                          {"type": "cylinder", "r": 18, "h": 2, "axis": "y", "pos": [0, 10, 0]}]}
        _add(parts, fan, ((pl[0] + ph[0]) / 2, ph[1] + 10, (pl[2] + ph[2]) / 2))
        return parts, "Added a 40 mm fan over the board, with a 10 mm gap for air."
    if key == "route":
        clean = [p for p in parts if not p["name"].startswith(("Wires (", "Cable"))]
        return clean + route(clean, auto_wiring(clean)), "Re-ran every cable neatly along the deck, plug to plug."
    if key == "arm":
        return arm(parts), "Added a robotic arm with a gripper at the front."
    if key == "traction":
        return traction(parts), "Added rubber lugs all round the tracks."
    if key == "thicker":
        for p in parts:
            for s in p.get("shapes") or []:
                if s.get("type") == "plate" and s.get("t", 4) < 3:
                    s["t"] = 4.0
        return parts, "Made the thin plates 4 mm thick."
    if key == "bumper":
        bumper = {"name": _unique(parts, "Front bumper"), "kind": "print", "qty": 1, "material": "TPU (bendy)", "color": "#2b2d31",
                  "desc": "A bendy bumper that takes the knocks.",
                  "shapes": [{"type": "plate", "outline": cad.round_corners([[0, 0], [bh[2] - bl[2], 0], [bh[2] - bl[2], 25], [0, 25]], 6),
                              "holes": [[10, 12, 1.7], [bh[2] - bl[2] - 10, 12, 1.7]], "cuts": [], "t": 6, "plane": "yz",
                              "pos": [bh[0] + 2, bh[1] - 12, bl[2]]}]}
        parts.append(cad.clean_part(bumper, len(parts)))
        return parts, "Added a bendy front bumper."
    return parts, ""


def abilities(parts) -> tuple[list[str], list[str]]:
    """(what it can do, what it can't yet) from the parts in it."""
    names = " ".join(p["name"].lower() for p in parts if on_robot(p))
    can, cant = [], []
    checks = [(r"\btrack", "drive over rugs and bumps on tracks"), (r"\btire|wheel", "drive on wheels"), (r"\bleg \d", "walk on legs"),
              (r"camera", "see"), (r"microphone|\bmic\b", "hear you"), (r"speaker|amplifier", "talk out loud"),
              (r"gripper", "pick things up with its arm"), (r"distance sensor|vl53|tof", "stop before bumping into things"),
              (r"screen|display", "show a face"), (r"tilt bracket|pan bracket", "turn and tilt its head"),
              (r"fan", "stay cool when it thinks hard")]
    for pattern, what in checks:
        (can if re.search(pattern, names) else cant).append(what)
    moves = [c for c in can if c.startswith(("drive", "walk"))]
    if not moves:
        cant.insert(0, "move around (no wheels, tracks or legs)")
    cant = [c for c in cant if not (c.startswith(("drive", "walk")) and moves)]
    return can, cant
