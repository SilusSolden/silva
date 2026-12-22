"""See a design working: "test it" / "show it working" / "build it step by step".

Silva looks at the parts and picks the test that fits:
  swing  a lever on a pivot (catapult, trebuchet, seesaw, arm): it winds back, fires, and a ball flies on
         a real physics arc (launch speed from the lever ratio, landing distance with and without air)
  drive  wheels (car, cart): the wheels turn and it rolls; speed from a typical hobby motor and wheel size
  build  anything else: the parts drop into place in the order you'd put it together, then each part is
         coloured by how strong it is (green fine, amber watch, red weak) from the engineering check
All of it is plain maths on the processor; nothing heavy.
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable

from silva.knowledge import physics
from silva.projects import cad

PIVOT_WORDS = ("axle", "pin", "shaft", "rod", "hinge", "pivot", "dowel")
ARM_WORDS = ("lever", "arm", "spoon", "paddle", "throw", "beam", "boom", "swing", "seesaw")
LOAD_WORDS = ("cup", "bucket", "basket", "spoon", "bowl", "sling", "holder")
FINGER_SPEED = 1.5  # m/s: a firm flick of the finger on the short end of a lever
G = physics.G


def _centre(part) -> tuple[float, float, float]:
    lo, hi = cad.part_bounds(part)
    return tuple((lo[k] + hi[k]) / 2 for k in range(3))


def _touch(a, b, gap: float = 2.0) -> bool:
    (alo, ahi), (blo, bhi) = cad.part_bounds(a), cad.part_bounds(b)
    return all(min(ahi[k], bhi[k]) - max(alo[k], blo[k]) > -gap for k in range(3))


def rotate(point, pivot, axis, angle: float):
    """Turn a point around a line (pivot + axis direction) by angle radians (right-hand rule)."""
    x, y, z = (point[k] - pivot[k] for k in range(3))
    ux, uy, uz = axis
    c, s = math.cos(angle), math.sin(angle)
    dot = ux * x + uy * y + uz * z
    rx = x * c + (uy * z - uz * y) * s + ux * dot * (1 - c)
    ry = y * c + (uz * x - ux * z) * s + uy * dot * (1 - c)
    rz = z * c + (ux * y - uy * x) * s + uz * dot * (1 - c)
    return (rx + pivot[0], ry + pivot[1], rz + pivot[2])


def plan(parts: list[dict[str, Any]], words: str = "") -> dict:
    """Pick and set up the test. Returns a dict the screen animates with pose(plan, t), t from 0 to 1."""
    if not parts:
        return {"kind": "none", "text": "There's nothing to test yet."}
    swing = _plan_swing(parts)
    if swing:
        return swing
    drive = _plan_drive(parts, words)
    if drive:
        return drive
    return plan_build(parts, words)


def _plan_swing(parts):
    pins = [p for p in parts if any(w in p["name"].lower() for w in PIVOT_WORDS)
            and any(s["type"] in ("cylinder", "tube") and s.get("axis") in ("x", "z") for s in p["shapes"])]
    if not pins:
        return None
    pin = pins[0]
    rod = next(s for s in pin["shapes"] if s["type"] in ("cylinder", "tube") and s.get("axis") in ("x", "z"))
    axis = (1.0, 0.0, 0.0) if rod["axis"] == "x" else (0.0, 0.0, 1.0)
    pivot = _centre(pin)
    arms = [p for p in parts if p is not pin and any(w in p["name"].lower() for w in ARM_WORDS)]
    if not arms:
        arms = [p for p in parts if p is not pin and _touch(p, pin) and cad.part_bounds(p)[0][1] > min(cad.part_bounds(q)[0][1] for q in parts) + 1
                and max(cad.part_size(p)[0], cad.part_size(p)[2]) > 3 * cad.part_size(p)[1]]
    if not arms:
        return None
    arm = arms[0]
    moving = [arm] + [p for p in parts if p not in (arm, pin) and any(w in p["name"].lower() for w in LOAD_WORDS) and _touch(p, arm, 4)]
    # which end throws: the end farthest from the pivot (or where the cup is)
    along = 0 if rod["axis"] == "z" else 2  # the lever lies across the pin
    lo, hi = cad.part_bounds(arm)
    ends = [lo[along], hi[along]]
    load_end = max(ends, key=lambda e: abs(e - pivot[along]))
    cup = next((p for p in moving if p is not arm), None)
    if cup is not None:
        load_end = _centre(cup)[along]
    load_arm = abs(load_end - pivot[along])
    effort_arm = abs((ends[0] if load_end == ends[1] or abs(ends[1] - load_end) < abs(ends[0] - load_end) else ends[1]) - pivot[along])
    tip = list(pivot)
    tip[along] = load_end
    tip[1] = hi[1]
    sign = 1.0 if rotate(tip, pivot, axis, 0.05)[1] > tip[1] else -1.0
    ball_part = next((p for p in parts if re.search(r"\b(ball|marble|projectile|sphere)\b", p["name"].lower())), None)
    if ball_part is not None:
        ball_r = max(s.get("r", 10) for s in ball_part["shapes"])
        ball_rest = _centre(ball_part)
    else:
        ball_r = 20.0  # a ping-pong ball
        if cup is not None:
            clo, chi = cad.part_bounds(cup)
            ball_rest = ((clo[0] + chi[0]) / 2, chi[1] - 4 + ball_r, (clo[2] + chi[2]) / 2)
        else:
            ball_rest = (tip[0], tip[1] + ball_r, tip[2])
    ratio = load_arm / effort_arm if effort_arm > 5 else 3.0
    speed = min(9.0, FINGER_SPEED * ratio) if effort_arm > 5 else 4.0  # no short end: a rubber band or spring does it
    cock, fire = -0.45 * sign, 0.85 * sign
    release = cock + (fire - cock) * 0.82
    # where the ball is and which way it moves when it lets go
    p_rel = rotate(ball_rest, pivot, axis, release)
    radius_vec = [p_rel[k] - pivot[k] for k in range(3)]
    tangent = [axis[1] * radius_vec[2] - axis[2] * radius_vec[1], axis[2] * radius_vec[0] - axis[0] * radius_vec[2],
               axis[0] * radius_vec[1] - axis[1] * radius_vec[0]]
    norm = math.sqrt(sum(v * v for v in tangent)) or 1.0
    direction = [v / norm * sign for v in tangent]
    if direction[1] < 0:
        direction = [-v for v in direction]
    horizontal = math.hypot(direction[0], direction[2]) or 1e-6
    angle = math.degrees(math.atan2(direction[1], horizontal))
    floor = min(cad.part_bounds(p)[0][1] for p in parts)
    height = max(0.0, (p_rel[1] - floor) / 1000.0)
    res = physics.projectile(speed, angle, height)
    path = []
    vx, vy, vz = (direction[0] * speed, direction[1] * speed, direction[2] * speed)
    t = 0.0
    while t < 3.0:
        x = p_rel[0] + vx * t * 1000
        y = p_rel[1] + (vy * t - 0.5 * G * t * t) * 1000
        z = p_rel[2] + vz * t * 1000
        path.append((x, max(floor + ball_r * 0, y), z))
        if y < floor:
            break
        t += 0.02
    text = (f"{arm['name']} swings on {pin['name']}: lever ratio {load_arm:.0f}:{effort_arm:.0f}, so the ball leaves at about "
            f"{speed:.1f} m/s, {angle:.0f} degrees up. It lands about {res['range_m'] * 0.75:.1f} m away "
            f"({res['range_m']:.1f} m without air), peaking {res['peak_m']:.2f} m high.")
    return {"kind": "swing", "pivot": pivot, "axis": axis, "moving": [p["id"] for p in moving], "cock": cock, "fire": fire,
            "release": release, "ball_part": ball_part["id"] if ball_part else "", "ball_rest": ball_rest, "ball_r": ball_r,
            "path": path, "speed": speed, "range_m": res["range_m"], "text": text, "duration": 3.6}


def _plan_drive(parts, words):
    wheels = [p for p in parts if re.search(r"\bwheel", p["name"].lower())]
    if not wheels:
        return None
    dia = max(cad.part_size(w)[1] for w in wheels)
    text_all = (words + " " + " ".join(p["name"] for p in parts)).lower()
    rpm, motor = 150.0, "a TT gear motor (about 150 rpm under load)"
    if "n20" in text_all:
        rpm, motor = 250.0, "an N20 gear motor (about 250 rpm)"
    elif "130" in text_all:
        rpm, motor = 400.0, "a 130 motor through a gearbox (about 400 rpm)"
    speed = rpm / 60.0 * math.pi * dia / 1000.0
    length = max(cad.part_size(p)[0] for p in parts)
    return {"kind": "drive", "wheels": [w["id"] for w in wheels], "rpm": rpm, "speed": speed,
            "travel": min(length * 1.4, speed * 1000 * 3.0), "dia": dia, "duration": 3.0,
            "text": f"{len(wheels)} wheels {dia:.0f} mm across on {motor}: it rolls about {speed:.2f} m/s "
                    f"({speed * 3.6:.1f} km/h), {speed * 60:.0f} metres a minute on a smooth floor."}


def plan_build(parts, words: str = "") -> dict:
    """The order you'd put it together: lowest first, big before small, struts last."""
    order = sorted(parts, key=lambda p: (any(s["type"] == "line" for s in p["shapes"]), round(cad.part_bounds(p)[0][1] / 5),
                                         -cad.volume_cm3(p)))
    colours: dict[str, str] = {}
    try:
        from silva.knowledge import review

        for f in review.review({"name": "", "brief": words, "parts": parts})["findings"]:
            for p in parts:
                if p["name"] in f["title"] and f["area"] in ("structure", "mechanics"):
                    level = {"fix": "red", "warn": "amber", "good": "green"}[f["level"]]
                    if colours.get(p["id"]) != "red":
                        colours[p["id"]] = level if colours.get(p["id"]) != "amber" or level == "red" else "amber"
    except Exception:
        pass
    weak = [p["name"] for p in parts if colours.get(p["id"]) == "red"]
    return {"kind": "build", "order": [p["id"] for p in order], "colours": colours, "duration": 0.45 * len(order) + 2.0,
            "text": f"Built in {len(order)} steps: " + ", ".join(p["name"] for p in order[:6]) + ("…" if len(order) > 6 else "") +
                    (f". Weak spots in red: {', '.join(weak)}." if weak else ". Green parts are strong enough.")}


def _ease(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def pose(sim: dict, t: float) -> dict:
    """What the scene looks like at time t (0..1):
    {"transform": {part_id: fn(point) -> point}, "hidden": set(ids), "ball": (centre, r) or None,
     "trail": [points], "colours": {id: colour}, "label": str}"""
    out: dict = {"transform": {}, "hidden": set(), "ball": None, "trail": [], "colours": {}, "label": ""}
    kind = sim.get("kind")
    if kind == "swing":
        pivot, axis = sim["pivot"], sim["axis"]
        if t < 0.25:
            angle, phase = sim["cock"] * _ease(t / 0.25), "Winding back"
        elif t < 0.38:
            angle, phase = sim["cock"], "Ready"
        elif t < 0.48:
            k = (t - 0.38) / 0.10
            angle, phase = sim["cock"] + (sim["fire"] - sim["cock"]) * k * k, "Fire!"
        else:
            angle, phase = sim["fire"], "In the air"
        rot: Callable = lambda p, a=angle: rotate(p, pivot, axis, a)  # noqa: E731
        for pid in sim["moving"]:
            out["transform"][pid] = rot
        if sim["ball_part"]:
            out["hidden"].add(sim["ball_part"])
        released = t >= 0.38 + 0.10 * math.sqrt(0.82)
        if not released:
            out["ball"] = (rotate(sim["ball_rest"], pivot, axis, angle), sim["ball_r"])
        else:
            path = sim["path"]
            k = min(len(path) - 1, int((t - 0.46) / 0.54 * len(path) * 1.0)) if path else 0
            if path:
                out["ball"] = (path[max(0, k)], sim["ball_r"])
                out["trail"] = path[: max(1, k)]
            phase = "Landed" if path and k >= len(path) - 1 else phase
        out["label"] = f"{phase}  ·  {sim['speed']:.1f} m/s  ·  lands ~{sim['range_m'] * 0.75:.1f} m away"
    elif kind == "drive":
        shift = sim["travel"] * _ease(t)
        spin = shift / (sim["dia"] / 2) if sim["dia"] else 0.0
        out["transform"]["*"] = lambda p, s=shift: (p[0] + s, p[1], p[2])
        out["spin"] = {"wheels": sim["wheels"], "angle": -spin}
        out["label"] = f"Driving  ·  {sim['speed']:.2f} m/s  ·  {sim['rpm']:.0f} rpm"
    elif kind == "build":
        order = sim["order"]
        steps = len(order)
        build_part = 0.45 * steps / sim["duration"] if sim["duration"] else 1.0
        progress = t / build_part if build_part else 1.0
        for i, pid in enumerate(order):
            local = progress * steps - i
            if local < 0:
                out["hidden"].add(pid)
            elif local < 1:
                drop = (1 - _ease(local)) * 80.0
                out["transform"][pid] = lambda p, d=drop: (p[0], p[1] + d, p[2])
        done = min(steps, int(progress * steps))
        if t >= build_part:
            out["colours"] = sim["colours"]
            out["label"] = "Strength check  ·  green fine · amber watch · red weak"
        else:
            out["label"] = f"Building  ·  step {min(steps, done + 1)} of {steps}"
    return out
