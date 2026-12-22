"""Check a project's design the way an engineer would, with numbers, and say how to improve it.

Findings: {"area": "structure"|"mechanics"|"electrical"|"printing", "level": "good"|"warn"|"fix",
           "title": short, "detail": the numbers and why, "fix": {...} or None}
A "fix" can be applied with apply_fix(parts, fix) (widen the base, thicken a part, a thicker pin).
Loads: if the brief mentions a weight ("2 kg", "500 g") that is used; otherwise a firm hand press of
about 10 N (1 kg) is assumed for hand-worked parts, and said so.
"""

from __future__ import annotations

import math
import re

from silva.knowledge import electrical, materials, mechanical, physics
from silva.projects import cad

ARM_WORDS = ("lever", "arm", "beam", "bracket", "hook", "shelf", "handle", "boom", "paddle", "spoon", "crank")
POST_WORDS = ("upright", "support", "post", "pillar", "leg", "tower", "stand", "column", "frame")
BASE_WORDS = ("base", "plate", "platform", "floor", "bed", "foot", "feet", "chassis", "board")
PIN_WORDS = ("axle", "pin", "shaft", "rod", "dowel", "peg", "hinge")


def _load_from(text: str) -> tuple[float, str]:
    found = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kilo\w*|g|grams?|lbs?|pounds?)\b", text.lower())
    if found:
        value, unit = float(found.group(1)), found.group(2)
        kg = value if unit.startswith("k") else value / 1000 if unit.startswith("g") else value * 0.4536
        return max(0.5, kg * physics.G), f"{value:g} {unit} from the brief"
    return 10.0, "a firm hand press (about 1 kg)"


def _words(data: dict) -> str:
    parts = " ".join(p.get("name", "") + " " + p.get("desc", "") for p in data.get("parts") or [])
    return " ".join([data.get("name", ""), data.get("brief", ""), " ".join(data.get("ideas") or []), parts])


def review(data: dict) -> dict:
    parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
    printed = [p for p in parts if p["kind"] == "print"]
    load_n, load_note = _load_from(data.get("brief", "") + " " + data.get("name", ""))
    out: list[dict] = []

    def add(area, level, title, detail, fix=None):
        out.append({"area": area, "level": level, "title": title, "detail": detail, "fix": fix})

    # ---- structure: will it stand up?
    if printed:
        low_y = min(cad.part_bounds(p)[0][1] for p in parts)
        feet = [p for p in parts if cad.part_bounds(p)[0][1] <= low_y + 1.0]
        fx0 = min(cad.part_bounds(p)[0][0] for p in feet)
        fx1 = max(cad.part_bounds(p)[1][0] for p in feet)
        fz0 = min(cad.part_bounds(p)[0][2] for p in feet)
        fz1 = max(cad.part_bounds(p)[1][2] for p in feet)
        total, cx, cy, cz = 0.0, 0.0, 0.0, 0.0
        for p in parts:
            mass = max(0.01, cad.volume_cm3(p)) * (materials.get(p.get("material")).get("density", 1.24) if p["kind"] == "print" else 1.0)
            lo, hi = cad.part_bounds(p)
            total += mass
            cx += mass * (lo[0] + hi[0]) / 2
            cy += mass * ((lo[1] + hi[1]) / 2 - low_y)
            cz += mass * (lo[2] + hi[2]) / 2
        cx, cy, cz = cx / total, cy / total, cz / total
        margin = physics.tipping_margin((cx, cz), (fx0, fz0, fx1, fz1))
        angle = physics.tip_angle(cy, margin)
        base = max(feet, key=lambda p: cad.part_size(p)[0] * cad.part_size(p)[2])
        if margin < 0:
            add("structure", "fix", "It would tip over",
                f"The centre of weight is {abs(margin):.0f} mm outside the base, so it falls over by itself.",
                {"kind": "widen", "part": base["id"], "factor": 1.0 + (abs(margin) * 2 + 20) / max(10.0, fx1 - fx0)})
        elif angle < 15:
            add("structure", "warn", "Easy to knock over",
                f"It only tilts {angle:.0f} degrees before falling (centre of weight {cy:.0f} mm up, {margin:.0f} mm from the edge). "
                "15 degrees or more feels solid.",
                {"kind": "widen", "part": base["id"], "factor": 1.3})
        else:
            add("structure", "good", "Stands steady", f"Tilts {angle:.0f} degrees before tipping; centre of weight {margin:.0f} mm inside the base.")

    for p in printed:
        name = p["name"].lower()
        w, h, d = cad.part_size(p)
        mat = p.get("material") or "pla"
        flat_base = any(word in name for word in BASE_WORDS) or cad.part_bounds(p)[0][1] <= low_y + 1.0
        is_pin = any(word in name for word in PIN_WORDS)
        if not is_pin and not flat_base and (any(word in name for word in ARM_WORDS) or (max(w, d) > 40 and max(w, d) > 6 * max(0.1, h))):
            length, width = max(w, d), min(w, d)
            res = physics.cantilever(load_n, length, width, h, mat)
            text = (f"{p['name']}: {length:.0f} mm long, {h:.0f} mm thick. With {load_note} on the end, the stress is "
                    f"{res['stress']:.0f} MPa against {res['strength']:.0f} MPa for {res['material']} (safety {res['safety']:.1f}x), "
                    f"and it bends {res['deflection']:.1f} mm.")
            if res["safety"] < physics.SAFETY:
                new_h = math.ceil(res["needed_height"] * 2) / 2
                add("structure", "fix" if res["safety"] < 1.2 else "warn", f"{p['name']} could snap",
                    text + f" Make it {new_h:g} mm thick for a 2x safety margin.", {"kind": "thicken", "part": p["id"], "axis": 1, "value": new_h})
            elif res["deflection"] > length * 0.05:
                add("structure", "warn", f"{p['name']} is floppy", text + " It's strong enough but bends a lot; a bit thicker makes it feel solid.",
                    {"kind": "thicken", "part": p["id"], "axis": 1, "value": round(h * 1.3, 1)})
            else:
                add("structure", "good", f"{p['name']} is strong enough", text)
        if any(word in name for word in POST_WORDS) and h > 2 * min(w, d):
            thin = min(w, d)
            res = physics.cantilever(load_n / 2, h, max(w, d), thin, mat, across_layers=True)
            text = (f"{p['name']} stands {h:.0f} mm tall and {thin:.0f} mm thin. Printed standing up, a sideways push bends it across "
                    f"its layers (the weak way): safety {res['safety']:.1f}x.")
            if res["safety"] < physics.SAFETY:
                axis = 0 if w < d else 2
                new_t = math.ceil(res["needed_height"] * 2) / 2
                add("structure", "warn", f"{p['name']} could break at a layer line",
                    text + f" Make it {new_t:g} mm thick, or print it lying on its side so the layers run up the post.",
                    {"kind": "thicken", "part": p["id"], "axis": axis, "value": new_t})
            else:
                add("structure", "good", f"{p['name']} is sturdy", text)
        tip = mechanical.orientation_tip(p["name"], (w, h, d))
        if tip:
            add("printing", "warn", f"How to print {p['name']}", tip)
        thin_wall = min(min(s["size"]) for s in p["shapes"] if s["type"] == "box") if any(s["type"] == "box" for s in p["shapes"]) else 9.0
        if thin_wall < mechanical.MIN_WALL:
            add("printing", "fix", f"{p['name']} is too thin to print", f"{thin_wall:.1f} mm is under {mechanical.MIN_WALL} mm (3 nozzle lines).",
                {"kind": "thicken", "part": p["id"], "axis": -1, "value": mechanical.GOOD_WALL})

    # ---- mechanics: pins, holes, levers
    pins = [p for p in parts if any(word in p["name"].lower() for word in PIN_WORDS)]
    for pin in pins:
        rods = [s for s in pin["shapes"] if s["type"] == "cylinder"]
        if not rods:
            continue
        dia = rods[0]["r"] * 2
        res = physics.pin_shear(load_n, dia, pin.get("material") or "pla")
        hole = mechanical.hole_for(dia, "spin")
        text = f"{pin['name']} is {dia:.1f} mm across: shear safety {res['safety']:.1f}x. Print the holes it turns in at {hole} mm."
        if pin["kind"] == "print" and res["safety"] < physics.SAFETY:
            add("mechanics", "warn", f"{pin['name']} may shear", text + f" Use {math.ceil(res['needed_diameter']):g} mm, or a metal rod/nail of {dia:.0f} mm.",
                {"kind": "pin", "part": pin["id"], "value": math.ceil(res["needed_diameter"])})
        else:
            add("mechanics", "good", f"{pin['name']} size is fine", text + (" A metal rod is even better for a pivot." if pin["kind"] == "print" else ""))
    levers = [p for p in parts if "lever" in p["name"].lower() or "arm" in p["name"].lower()]
    if levers and pins:
        lv, pivot = levers[0], pins[0]
        lo, hi = cad.part_bounds(lv)
        axis = 0 if (hi[0] - lo[0]) >= (hi[2] - lo[2]) else 2
        plo, phi = cad.part_bounds(pivot)
        at = (plo[axis] + phi[axis]) / 2
        if lo[axis] < at < hi[axis]:
            short, long_ = sorted((at - lo[axis], hi[axis] - at))
            res = physics.lever(short, long_)
            add("mechanics", "good", "Lever ratio",
                f"The pivot splits {lv['name']} {short:.0f} : {long_:.0f} mm. Pressing the short end moves the long end "
                f"{res['speed_ratio']:.1f}x faster and further (good for throwing), but it takes {1 / max(0.01, res['advantage']):.1f}x the force.")
    if pins and not any(p for p in parts if "clip" in p["name"].lower() or "cap" in p["name"].lower() or "nut" in p["name"].lower()):
        add("mechanics", "warn", "Nothing holds the pivot in", "Add clips, end caps or a bolt and nut so the axle can't slide out.")

    # ---- joints, loose parts, buckling, and does it match what it's meant to be
    for finding in extra_checks(parts, data):
        add(*finding)

    # ---- electrical
    words = _words(data)
    wiring = electrical.plan(words)
    if wiring["steps"]:
        bad = [t for ok, t in wiring["checks"] if not ok]
        for text in bad:
            title = text.split(". ")[0].split(";")[0].rstrip(".")
            add("electrical", "fix", title if len(title) <= 70 else title[:67] + "...", text)
        add("electrical", "good" if not bad else "warn", "Wiring plan ready", wiring["summary"] + ". See the wiring steps below.")
    return {"findings": out, "wiring": wiring, "load_note": load_note}


def apply_fix(parts: list[dict], fix: dict) -> str:
    """Change the parts list in place. Returns what changed in words ("" if nothing)."""
    part = next((p for p in parts if p["id"] == fix.get("part")), None)
    if part is None:
        return ""
    if fix["kind"] == "widen":
        w, h, d = cad.part_size(part)
        factor = min(2.5, max(1.05, float(fix.get("factor", 1.3))))
        cad.set_part(part, size=(w * factor, None, d * factor))
        return f"{part['name']} widened to {w * factor:.0f} x {d * factor:.0f} mm"
    if fix["kind"] == "thicken":
        size = list(cad.part_size(part))
        axis = int(fix.get("axis", 1))
        if axis < 0:
            axis = min(range(3), key=lambda k: size[k])
        size[axis] = float(fix["value"])
        cad.set_part(part, size=tuple(size))
        return f"{part['name']} made {fix['value']:g} mm thick"
    if fix["kind"] == "pin":
        for shape in part["shapes"]:
            if shape["type"] == "cylinder":
                shape["r"] = float(fix["value"]) / 2
        return f"{part['name']} made {fix['value']:g} mm across"
    return ""


# ------------------------------------------------------------------ more checks (basic science)
def _touch(a: dict, b: dict, gap: float = 1.0) -> float:
    """How much two parts touch: the overlap area (mm2) of their boxes where they meet, 0 if they don't."""
    (alo, ahi), (blo, bhi) = cad.part_bounds(a), cad.part_bounds(b)
    over = [min(ahi[k], bhi[k]) - max(alo[k], blo[k]) for k in range(3)]
    if any(o < -gap for o in over):
        return 0.0
    sides = sorted(max(0.0, o) for o in over)
    return max(sides[1] * sides[2], 0.01)


# what a kind of build needs: (words in the name/brief, words a part must have, the problem, the advice)
EXPECT = (
    (r"\b(?:car|truck|rover|vehicle|cart|wagon|buggy|go ?kart|skateboard|rc car)\b", r"\bwheels?\b", "No wheels",
     "Something that drives needs wheels (and axles to hold them)."),
    (r"\b(?:car|truck|rover|vehicle|cart|wagon|buggy)\b", r"\b(?:axle|shaft|pin|rod)\b", "No axles",
     "The wheels need axles to turn on; without them they can't attach and spin."),
    (r"\b(?:catapult|trebuchet|launcher)\b", r"\b(?:arm|lever|beam|throwing)\b", "No throwing arm",
     "A catapult needs an arm that swings on a pivot."),
    (r"\b(?:catapult|trebuchet|seesaw|lever|crane|robot arm|door|lid|hinge)\b", r"\b(?:axle|pin|pivot|hinge|shaft|rod)\b", "No pivot",
     "Whatever swings needs a pivot (an axle, pin or hinge) to turn around."),
    (r"\b(?:shelf|shelves|bookshelf|bookcase)\b", r"\b(?:support|bracket|side|upright|leg|post|frame)\b", "Nothing holds the shelves up",
     "Shelves need supports (sides, brackets or uprights), or the boards just fall."),
    (r"\b(?:table|desk|stool|chair|bench)\b", r"\blegs?\b", "No legs", "It needs at least three legs, four for a steady top."),
    (r"\b(?:drone|quadcopter|quad)\b", r"\b(?:propeller|prop|rotor)s?\b", "No propellers", "A drone needs propellers (four on a quadcopter)."),
    (r"\b(?:drone|quadcopter|robot|rc|remote control)\b", r"\b(?:battery|power|lipo)\b", "No power source",
     "It moves on its own, so it needs a battery."),
    (r"\bbridge\b", r"\b(?:deck|road|beam|span)\b", "No deck", "A bridge needs a deck (the part you cross on)."),
    (r"\b(?:box|enclosure|case|chest|container)\b", r"\b(?:lid|cover|top|door)\b", "No lid", "A box usually needs a lid or cover."),
    (r"\b(?:lamp|light|lantern|flashlight)\b", r"\b(?:led|bulb|light|lamp)\b", "No light source", "A lamp needs an LED or bulb."),
    (r"\bboat|ship|raft\b", r"\b(?:hull|float|pontoon)\b", "No hull", "A boat needs a hull (or floats) to stay up."),
    (r"\b(?:stand|holder|mount|dock)\b", r"\b(?:base|foot|feet|plate|bottom)\b", "No base", "A stand needs a base wide enough to sit on."),
)


def extra_checks(parts: list[dict], data: dict) -> list[tuple]:
    out: list[tuple] = []
    words = (data.get("name", "") + " " + data.get("brief", "") + " " + str(data.get("category", ""))).lower()
    names = " ".join(p.get("name", "").lower() + " " + p.get("desc", "").lower() for p in parts)
    if parts:
        for rx, need, title, advice in EXPECT:
            if re.search(rx, words) and not re.search(need, names):
                out.append(("design", "warn", title, f"None of the parts is one, and it's {data.get('name', 'a design')}. {advice}"))
    if len(parts) > 1:
        joints_said: set = set()
        for p in parts:
            touches = [(q, _touch(p, q)) for q in parts if q is not p]
            contact = [(q, a) for q, a in touches if a > 0]
            if not contact:
                out.append(("structure", "fix", f"{p['name']} isn't attached to anything",
                            f"{p['name']} floats on its own: it doesn't touch any other part, so it would fall off. "
                            "Move it until it meets the part it belongs on, or add a bracket between them."))
                continue
            w, h, d = cad.part_size(p)
            big = max(w, h, d)
            best = max(a for _q, a in contact)
            # a big part held on by a tiny patch: that joint is the weak point
            q = max(contact, key=lambda c: c[1])[0]
            if big > 60 and best < 0.04 * big * big and best < 150 and frozenset((p["id"], q["id"])) not in joints_said:
                joints_said.add(frozenset((p["id"], q["id"])))
                out.append(("structure", "warn", f"Weak joint: {p['name']} to {q['name']}",
                            f"{p['name']} is {big:.0f} mm long but only about {best:.0f} mm2 of it meets {q['name']}. "
                            "That small joint is where it would break. Reinforce it: a bigger contact face, a triangle brace "
                            "(gusset) in the corner, or a screw through both."))
    for p in parts:
        if p.get("kind") != "print":
            continue
        w, h, d = cad.part_size(p)
        thin = max(0.1, min(w, d))
        if h > 40 and h / thin > 20:  # tall and skinny: it bends sideways (buckles) before it crushes
            out.append(("structure", "warn", f"{p['name']} could buckle",
                        f"{p['name']} is {h:.0f} mm tall but only {thin:.0f} mm thin ({h / thin:.0f} times taller than thick). "
                        "Under weight, a post that slim bows out sideways and folds. Keep it under about 15x: make it "
                        f"{math.ceil(h / 15):g} mm thick, or brace it halfway up.",
                        {"kind": "thicken", "part": p["id"], "axis": 0 if w < d else 2, "value": float(math.ceil(h / 15))}))
    return out


def summary(data: dict) -> str:
    """Plain words: what it is, how big, how heavy, what each main part does, and its weakest point."""
    parts = [cad.clean_part(p, i) for i, p in enumerate(data.get("parts") or [])]
    if not parts:
        return f"{data.get('name', 'This project')} has a plan but no 3D parts yet. Say \"design it\" and I'll make them."
    lo, hi = cad.design_bounds(parts)
    size = [hi[k] - lo[k] for k in range(3)]
    grams = sum(cad.volume_cm3(p) * (materials.get(p.get("material")).get("density", 1.24) if p["kind"] == "print" else 0)
                for p in parts)
    printed = sum(1 for p in parts if p["kind"] == "print")
    biggest = sorted(parts, key=lambda p: -cad.volume_cm3(p))[:3]
    roles = "; ".join(f"{p['name']}" + (f" ({p['desc'][:60]})" if p.get("desc") else "") for p in biggest)
    found = review(data)["findings"]
    worst = next((f for f in found if f["level"] == "fix"), None) or next((f for f in found if f["level"] == "warn"), None)
    line = (f"{data.get('name', 'It')} is about {size[0]:.0f} by {size[2]:.0f} mm and {size[1]:.0f} mm tall, made of {len(parts)} parts"
            f" ({printed} printed, about {grams:.0f} grams of plastic). The main pieces: {roles}.")
    if worst:
        line += f" Its weakest point right now: {worst['title'].lower()}."
    else:
        line += " I don't see a weak point in it."
    return line


def improvements(data: dict, limit: int = 3) -> list[str]:
    """The best things to change, most important first, each with why."""
    found = review(data)["findings"]
    names = {p.get("id"): p.get("name", "it") for p in (cad.clean_part(q, i) for i, q in enumerate(data.get("parts") or []))}
    order = {"fix": 0, "warn": 1}
    tips = []
    for f in sorted([f for f in found if f["level"] in order], key=lambda f: order[f["level"]]):
        fix = f.get("fix") or {}
        part = names.get(fix.get("part"), "it")
        if fix.get("kind") == "widen" and float(fix.get("factor", 1.3)) > 2.5:
            advice = (f"widening {part} alone won't do it; give it a much wider base right under the heavy parts, "
                      "or move the weight back over what it stands on")
        elif fix.get("kind") == "widen":
            advice = f"make {part} about {max(5, int(round((float(fix.get('factor', 1.3)) - 1) * 100)))}% wider so the weight sits inside it"
        elif fix.get("kind") == "thicken":
            advice = f"make {part} {float(fix['value']):g} mm thick"
        elif fix.get("kind") == "pin":
            advice = f"make {part} {float(fix['value']):g} mm across"
        else:
            advice = f["detail"].split(". ")[-1].strip().rstrip(".")
            advice = advice[:1].lower() + advice[1:]
        tips.append(f"{f['title']}: {advice}.")
        if len(tips) >= limit:
            break
    return tips
