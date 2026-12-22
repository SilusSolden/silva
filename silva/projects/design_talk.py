"""Talking to the part designer (silva/projects/designer.py) and the robot body planner (robot_body.py).

  "design a bracket like the reference" / "design a servo mount" / "sketch a base plate 200 by 140"
  "make it 6 mm thick" / "make it 40 mm longer" / "more pockets" / "no pockets" / "rounder corners" / "one plate"
  "use the truss style" / "make everything solid" / "use slots"       (every new part follows the project's style)
  "show me the sketch" / "show the parts" / "put it in the hologram"
  "design a robot body for 500 dollars" / "design something you can move around on"
  "what robot bodies could you have?" / "check the prices"
Everything lands in a project (the current one, or "Silva parts" if there isn't one), so it stays in the 3D design
view and the hologram until you build it.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable

_LAST: dict[str, Any] = {}   # the part you're working on: {"slug", "name", "t"}

_PART_WORDS = r"(?:truss )?(?:bracket|brackets|arm|plate|base plate|mount|servo mount|motor mount|l bracket|chassis|frame plate|leg|part|piece|panel)"
_DESIGN = re.compile(r"^(?:(?:can you|could you|please|silva|ok|okay|now|so|i want you to|i want to|let'?s|help me)[\s,]+)*"
                     r"(?:design|sketch|draw up|model|cad|make me|create|draft)(?: me)? (?:a |an |the |some |my |another |two |2 )?"
                     r"(?P<what>[a-z0-9 -]{0,40}?" + _PART_WORDS + r")(?P<rest>.*)$")
_STYLE = re.compile(r"\b(?:use|switch to|go with|make everything|everything in|all parts in|match)\b.*\b(?P<style>truss|solid|slots?|reference|"
                    r"this style|that style|the picture|this picture)\b")
_SHOW = re.compile(r"^(?:(?:can you|please|silva|ok|okay|now)[\s,]+)*(?:show|open|bring up|let me see|pull up)(?: me)? (?:the |my |your )?"
                   r"(?:sketch(?:es)?|drawing|drawings|blueprint|design window|parts? list|parts|part designer|3d picture|model picture)"
                   r"(?: again)?$")
_HOLO = re.compile(r"\b(?:put|show|throw|bring) (?:it|that|the (?:design|robot|part|bracket|body|model)) (?:up )?(?:in|on|as) (?:the |a )?"
                   r"(?:hologram|holo|3d)\b")
_KINDS_Q = re.compile(r"\b(?:what|which) (?:kinds? of |types? of )?(?:robot )?bod(?:y|ies) (?:could|can|would) (?:you|silva) (?:have|be|use)|"
                      r"(?:list|show) (?:all )?(?:the )?(?:types|kinds) of robot(?: bodies|s)?|look up (?:all )?(?:the )?(?:types|kinds) of robots")
_PRICES = re.compile(r"\b(?:check|look up|find|get) (?:the |all the |real )?(?:prices|costs)\b|\bhow much (?:is|will) (?:it|the robot|the body|"
                     r"your body) cost\b")
_CHEAPER = re.compile(r"\bmake it cheaper\b|\b(?:smaller|lower) budget\b|\bbudget (?:is|of) \$?\d+")
_DIMS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet\w*)?\s*(?:by|x)\s*(\d+(?:\.\d+)?)")


def _say(say: Callable[[str], None], text: str) -> None:
    try:
        say(text)
    except Exception:
        pass


def _project():
    from silva.projects import store

    project = store.current()
    if project is None:
        project = store.create("Silva parts", "Parts designed with Silva's part designer.")
        store.set_current(project["slug"])
    return project


def _style_of(project: dict) -> dict:
    from silva.projects import designer

    return dict(designer.STYLES[designer.DEFAULT_STYLE], **(project.get("style") or {}))


def _show(slug: str, page: str = "") -> None:
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        mod = load_gui_module_from_disk("silva.gui.design_viewer")
        if mod is not None and mod.show_design(slug, page):
            return
    except Exception:
        pass
    try:
        from silva.gui.design_viewer import show_design

        show_design(slug, page)
    except Exception:
        pass


def _undoable(edit):
    """Every change keeps the design from before it, so "undo" can put it back."""
    from silva.projects import store

    def run(data):
        store.keep_version(data)
        return edit(data)
    return run


def _redraw(project: dict, parts: list[dict]) -> None:
    from silva.projects import designer

    try:
        designer.files_for(project, parts)
    except Exception as exc:
        from silva.logger import log_info

        log_info(f"Part designer drawings: {exc}")


def _unique(names: set[str], name: str) -> str:
    if name not in names:
        return name
    n = 2
    while f"{name} {n}" in names:
        n += 1
    return f"{name} {n}"


def design_part(say, spoken: str, what: str, rest: str) -> bool:
    from silva.projects import designer, store

    project = _project()
    template = designer.template_for(what)
    params: dict[str, Any] = {}
    dims = _DIMS.search(rest or spoken)
    if dims:
        a, b = float(dims.group(1)), float(dims.group(2))
        params.update(length=a, height=b, width=b)
    thick = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet\w*)\s*thick", spoken)
    if thick:
        params["thickness"] = float(thick.group(1))
    names = {p["name"].split(" (")[0] for p in project.get("parts") or []}
    clean = re.sub(r"\b(?:like|in|the|a|an|this|that|reference|picture|style|one)\b", " ", what).strip()
    title = _unique(names, (clean or template).strip().title())
    style = _style_of(project)
    parts = designer.build_part(template, params, style, title)

    def edit(data):
        data.setdefault("parts", []).extend(parts)
        data["style"] = style
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, f"Designed {title} ({template}, {style['name']} style).")

    project = store.change(project["slug"], _undoable(edit)) or project
    _LAST.update(slug=project["slug"], name=title, t=time.time())
    plate = parts[0]["shapes"][0]
    xs = [p[0] for p in plate["outline"]]
    ys = [p[1] for p in plate["outline"]]
    _say(say, f"Sketching {title}: {max(xs) - min(xs):.0f} by {max(ys) - min(ys):.0f} millimetres, {plate['t']:g} mm thick, "
              f"{len(plate['cuts'])} pocket{'s' if len(plate['cuts']) != 1 else ''} and {len(plate['holes'])} holes"
              + (", as two plates with spacers like the reference" if len(parts) > 1 else "")
              + ". It's in the project's 3D model now. Say make it thicker, longer, more pockets, or put it in the hologram.")
    threading.Thread(target=lambda: (_redraw(project, parts), _show(project["slug"])), name="silva-part-drawings", daemon=True).start()
    return True


def change_part(say, spoken: str) -> bool:
    from silva.projects import designer, store

    if not _LAST.get("slug") or time.time() - float(_LAST.get("t", 0)) > 3600:
        return False
    project = store.load(_LAST["slug"])
    if not project:
        return False
    title = _LAST["name"]
    for p in sorted(project.get("parts") or [], key=lambda q: -len(q.get("name", ""))):  # "make the pan bracket thicker"
        base = re.sub(r"\s*\((?:front|back) plate\)$", "", str(p.get("name", "")))
        words = [w for w in base.lower().split() if len(w) > 3 and w not in ("plate", "bracket", "mount", "spacers")]
        if (p.get("design") or {}).get("template") and len(base) > 3 and (base.lower() in spoken or (words and words[0] in spoken.split())):
            title = base
            break
    mine = [p for p in project.get("parts") or [] if p.get("name") in (title, f"{title} spacers")
            or str(p.get("name", "")).startswith(title + " (")]
    first = next((p for p in mine if (p.get("design") or {}).get("template")), None)
    if first is None:
        return False
    recipe, said = designer.change_recipe(first["design"], spoken)
    if not said and re.search(r"\bmore like (?:the |your |my )?(?:reference|picture|truss|first one)|in the (?:truss|reference) style", spoken):
        recipe = dict(first["design"], style=dict(designer.STYLES["truss"]))
        said = "in the reference's truss style"
    if not said:
        return False
    old_pos = first["shapes"][0]["pos"] if first.get("shapes") else [0, 0, 0]
    parts = designer.build_part(recipe["template"], recipe["params"], recipe["style"], title)
    for part in parts:
        for s in part["shapes"]:
            s["pos"] = [s["pos"][0] + old_pos[0], s["pos"][1] + old_pos[1], s["pos"][2] + old_pos[2]]

    def edit(data):
        keep = [p for p in data.get("parts") or [] if p not in mine]
        data["parts"] = keep + parts
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, f"{title}: {said}.")

    project = store.change(project["slug"], _undoable(edit)) or project
    _LAST["t"] = time.time()
    plate = parts[0]["shapes"][0]
    _say(say, f"Done: {title} is {said} now ({len(plate['cuts'])} pockets).")
    threading.Thread(target=lambda: (_redraw(project, parts), _show(project["slug"])), name="silva-part-drawings", daemon=True).start()
    return True


def robot(say, spoken: str) -> bool:
    from silva.projects import robot_body, refs, store

    result = robot_body.plan(spoken)
    if result["kind"] is None:
        _say(say, f"${result['budget']:.0f} is under even the simplest body. A desk companion that turns its head is about "
                  f"${result['estimate']:.0f}. Say a bigger budget, or I can design it to buy in steps.")
        return True
    project, kind = result["project"], result["kind"]
    _LAST.update(slug=project["slug"], name="Chassis plate", t=time.time())
    _say(say, robot_body.summary(kind, result["budget"], result["rows"]) + " I've designed it as a project: the chassis and "
              "brackets in your style, and every part to buy placed in the 3D model. Now I'm looking up the real prices, "
              "one by one, on the cost board.")

    def work() -> None:
        _redraw(project, project.get("parts") or [])
        _show(project["slug"])
        robot_body.check_prices(project, lambda line: _say(say, line))
        saved = []
        for words in ("wheeled robot", "tracked robot", "hexapod robot", "robot head pan tilt camera"):
            saved += refs.fetch(project["slug"], words, count=2)
        if saved:
            store.change(project["slug"], lambda d: d.setdefault("refs", []).extend(saved))
    threading.Thread(target=work, name="silva-robot-body", daemon=True).start()
    return True


# ------------------------------------------------------------------ adding, removing and colouring pieces
_ADD = re.compile(r"^(?:(?:can you|could you|please|silva|ok|okay|now|and|also|then)[\s,]+)*(?:add|put|place|stick|mount|attach|give it|"
                  r"throw on|include)(?: on| in)? (?:a |an |the |some |another |(?P<count>\d+|two|three|four|five|six) )?(?P<what>.+?)"
                  r"(?: (?:to|on|onto|on top of|under|beside|next to|at the front of|at the back of|in) (?:the |my )?(?P<target>[a-z0-9 ]+?))?"
                  r"(?: please)?$")
_REMOVE = re.compile(r"^(?:(?:can you|could you|please|silva|ok|okay|now|no)[\s,]+)*(?:remove|delete|take off|take out|get rid of|drop)"
                     r" (?:the |a |an |that |all the |all of the )?(?P<what>.+?)(?: please)?$")
_SWAP = re.compile(r"\b(?:use|give it|switch to|change (?:it )?to|put on|swap (?:the \w+ )?for)\b.*\b(?P<to>tracks?|treads|tank tracks|gear tracks|"
                   r"tires?|tyres?|wheels?|normal tires|regular wheels)\b")
_COLOR = re.compile(r"^(?:(?:can you|could you|please|silva|ok|okay|now)[\s,]+)*(?:colou?r|paint|make|turn|change)(?: the)? (?P<what>.+?)"
                    r"(?: to| into)? (?P<colour>(?:a |an )?[a-z #0-9]+?)(?: colou?r(?:ed)?)?(?: please)?$")
_CHOOSE_COLOURS = re.compile(r"\b(?:colou?r|paint) (?:it|them|everything|the whole thing)(?: (?:however|how|the way|any way) you "
                             r"(?:want|like|think)| your (?:own )?(?:way|choice))|\b(?:pick|choose) (?:the |some )?colou?rs\b")
_WIRE = re.compile(r"\b(?:wire it(?: up)?|add (?:the )?wires|show (?:me )?(?:the )?(?:wires|wiring)(?: diagram)?|(?:draw|make) (?:a |the )?"
                   r"wiring diagram)\b")
_COUNT = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def _part_box(part):
    from silva.projects import cad

    return cad.part_bounds(cad.clean_part(part))


def _place(project: dict, piece: dict, target_words: str, index: int = 0) -> str:
    """Put a new piece on top of the part you named (or the base), beside anything already there."""
    from silva.projects import cad, components

    parts = [p for p in project.get("parts") or [] if _part_box(p)[0][1] > -300]
    target = cad.find_part([cad.clean_part(p, i) for i, p in enumerate(parts)], target_words) if target_words else None
    if target is None and parts:
        target = max(parts, key=lambda p: (p.get("kind") != "buy",
                                           (_part_box(p)[1][0] - _part_box(p)[0][0]) * (_part_box(p)[1][2] - _part_box(p)[0][2])))
    low, high = _part_box(piece)
    w = high[0] - low[0]
    if target is None:
        components.move(piece, -(low[0] + high[0]) / 2 + index * (w + 10), -low[1], -(low[2] + high[2]) / 2)
        return ""
    tl, th = _part_box(target)
    others = [_part_box(p) for p in parts if p is not target and abs(_part_box(p)[0][1] - th[1]) < 3]
    d = high[2] - low[2]
    spot = ((tl[0] + th[0]) / 2, (tl[2] + th[2]) / 2)
    free = None
    zs = [spot[1]] + [z for k in range(1, 6) for z in (spot[1] - k * (d + 6), spot[1] + k * (d + 6))]
    for z in zs:  # a free spot on top of it, still on it (rows across, then along)
        if z - d / 2 < tl[2] - 2 or z + d / 2 > th[2] + 2:
            continue
        x = tl[0] + w / 2 + 6
        while x + w / 2 <= th[0] - 2:
            box = (x - w / 2, x + w / 2)
            if not any(min(box[1], o[1][0]) > max(box[0], o[0][0]) and min(z + d / 2, o[1][2]) > max(z - d / 2, o[0][2]) for o in others):
                free = (x, z)
                break
            x += 10
        if free:
            break
    x, z = free or spot
    components.move(piece, x - (low[0] + high[0]) / 2, th[1] - low[1], z - (low[2] + high[2]) / 2)
    return target["name"]


def add_piece(say, t: str) -> bool:
    from silva.projects import components, store

    m = _ADD.match(t)
    if not m:
        return False
    what = m.group("what")
    key = components.piece_for(what)
    if not key:
        return False
    project = _project()
    count = m.group("count")
    n = int(count) if count and count.isdigit() else _COUNT.get(count or "", 1)
    if re.search(r"\b(?:tires|tyres|wheels|servos|motors|gears|cameras)\b", what) and not count:
        n = 4 if key == "tire" else 2
    opt = {}
    teeth = re.search(r"(\d+)\s*teeth", t)
    if teeth:
        opt["teeth"] = int(teeth.group(1))
    size = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm|millimet\w*)(?: (?:across|wide|big|diameter))?", t)
    if size and key == "tire":
        opt["r"] = float(size.group(1)) / 2
    if size and key == "gear" and not teeth:
        opt["teeth"] = max(8, int(float(size.group(1)) / 2))
    col = components.colour(what)
    names = {p["name"] for p in project.get("parts") or []}
    new = []
    on = ""
    for i in range(n):
        piece = components.make(key, **opt)
        piece["name"] = _unique(names, piece["name"])
        names.add(piece["name"])
        if col:
            piece["color"] = col
        if key in ("tire", "tracks") and project.get("parts"):
            _drive_place(project, piece, key, i, n)
        else:
            on = _place(dict(project, parts=(project.get("parts") or []) + new), piece, m.group("target") or "", i)
        new.append(piece)

    def edit(data):
        data.setdefault("parts", []).extend(new)
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, f"Added {n} x {key}.")

    project = store.change(project["slug"], _undoable(edit)) or project
    _LAST.update(slug=project["slug"], name=new[-1]["name"], t=time.time())
    info = components.PIECES[key]
    _say(say, f"Added {'a ' if n == 1 else str(n) + ' x '}{new[0]['name'].split(' (')[0].lower()}" + (f" on the {on}" if on else "")
         + f". {info['desc']} Say move it, color it, or remove it.")
    threading.Thread(target=lambda: (_redraw(project, project.get("parts") or []), _show(project["slug"])),
                     name="silva-part-drawings", daemon=True).start()
    return True


def _drive_place(project: dict, piece: dict, key: str, i: int, n: int) -> None:
    """Tires go at the corners of the base, tracks along both sides."""
    from silva.projects import components

    base = max(project["parts"], key=lambda p: (p.get("kind") != "buy", (_part_box(p)[1][0] - _part_box(p)[0][0])))
    low, high = _part_box(base)
    plow, phigh = _part_box(piece)
    pw, ph, pd = phigh[0] - plow[0], phigh[1] - plow[1], phigh[2] - plow[2]
    side = -1 if i % 2 == 0 else 1
    if key == "tracks":
        x = (low[0] + high[0]) / 2
    else:
        row = i // 2
        rows = max(1, (n + 1) // 2)
        x = low[0] + pw / 2 + (high[0] - low[0] - pw) * (row / max(1, rows - 1) if rows > 1 else 0.5)
    z = (high[2] + pd / 2 + 4) if side > 0 else (low[2] - pd / 2 - 4)
    y = low[1] - ph * 0.45
    components.move(piece, x - (plow[0] + phigh[0]) / 2, y - plow[1], z - (plow[2] + phigh[2]) / 2)


def remove_piece(say, t: str) -> bool:
    from silva.projects import cad, store

    m = _REMOVE.match(t)
    project = store.current()
    if not m or not project or not project.get("parts"):
        return False
    words = m.group("what")
    if re.fullmatch(r"(?:last|that) (?:part|piece|one)|it|that", words):
        gone = [p for p in project["parts"] if p.get("name") == _LAST.get("name")] or project["parts"][-1:]
    else:
        from silva.projects import components

        key = components.piece_for(words)
        want = re.sub(r"s\b", "", words)
        gone = [p for p in project["parts"] if want and want in p["name"].lower()
                or key and (components.PIECES[key]["name"].split(" (")[0].lower() in p["name"].lower())]
        if not gone:
            found = cad.find_part([cad.clean_part(p, i) for i, p in enumerate(project["parts"])], words)
            gone = [p for p in project["parts"] if found and p.get("name") == found["name"]]
        if not re.search(r"\b(?:all|every)\b|s$", words.strip()):
            gone = gone[-1:]
    if not gone:
        return False
    names = [p["name"] for p in gone]

    def edit(data):
        data["parts"] = [p for p in data.get("parts") or [] if p.get("name") not in names]
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, f"Removed {', '.join(names)}.")

    project = store.change(project["slug"], _undoable(edit)) or project
    _say(say, f"Removed {names[0] if len(names) == 1 else str(len(names)) + ' pieces'}. Say undo if that was a mistake.")
    threading.Thread(target=lambda: (_redraw(project, project.get("parts") or []), _show(project["slug"])),
                     name="silva-part-drawings", daemon=True).start()
    return True


def swap_drive(say, t: str) -> bool:
    from silva.projects import store

    m = _SWAP.search(re.split(r"\b(?:instead of|rather than|not)\b", t)[0]) or _SWAP.search(t)
    project = store.current()
    if not m or not project or not project.get("parts"):
        return False
    to = "tracks" if re.match(r"track|tread|tank|gear", m.group("to")) else "tire"
    drive = re.compile(r"\b(?:tire|tyre|wheel|track|caster|treads?)\b", re.I)

    def edit(data):
        data["parts"] = [p for p in data.get("parts") or [] if not drive.search(p.get("name", ""))]

    project = store.change(project["slug"], _undoable(edit)) or project
    return add_piece(say, "add two tracks" if to == "tracks" else "add four tires")


def colour_parts(say, t: str) -> bool:
    from silva.projects import components, store

    project = store.current()
    if not project or not project.get("parts"):
        return False
    if _CHOOSE_COLOURS.search(t):
        pal = components.palette()
        made = sorted((p for p in project["parts"] if p.get("kind") != "buy"), key=lambda p: -len(p.get("shapes") or []))

        def edit(data):
            for i, p in enumerate(data["parts"]):
                if p.get("kind") != "buy" or not p.get("color"):
                    p["color"] = pal[i % len(pal)]
            data["version"] = int(data.get("version", 0)) + 1

        store.change(project["slug"], _undoable(edit))
        _say(say, f"I picked a palette that goes together and painted {len(made)} parts. Say color the chassis red, or any color, to change one.")
        _show(project["slug"])
        return True
    m = _COLOR.match(t)
    if not m:
        return False
    hexcol = components.colour(m.group("colour"))
    if not hexcol:
        return False
    what = m.group("what").strip()
    recent = time.time() - float(_LAST.get("t", 0)) < 1800
    if what in ("it", "that", "this"):
        if not recent:
            return False  # "make it blue" long after designing anything: not about a part
        targets = [p for p in project["parts"] if p.get("name") == _LAST.get("name")] or project["parts"][-1:]
    elif re.fullmatch(r"(?:everything|all of it|the whole thing|all the parts|it all)", what):
        if not recent:
            return False
        targets = list(project["parts"])
    else:  # only a part that's really there by that name ("turn the lights red" is for the lights)
        want = re.sub(r"s\b", "", what.lower())
        targets = [p for p in project["parts"] if len(want) > 2 and want in p.get("name", "").lower()]
    if not targets:
        return False
    names = {p["name"] for p in targets}

    def edit(data):
        for p in data["parts"]:
            if p.get("name") in names:
                p["color"] = hexcol
        data["version"] = int(data.get("version", 0)) + 1

    store.change(project["slug"], _undoable(edit))
    _say(say, f"Painted {len(names)} part{'s' if len(names) != 1 else ''} {m.group('colour').strip()}.")
    _show(project["slug"])
    return True


def add_wires(say, t: str) -> bool:
    from silva.projects import components, store

    if not _WIRE.search(t):
        return False
    project = store.current()
    if not project or not project.get("parts"):
        return False
    rows = components.wires([p for p in project["parts"] if not p.get("name", "").startswith("Wires (")])
    if not rows:
        _say(say, "Add a battery or a board first (say add a battery, add a raspberry pi), then I can draw the wires.")
        return True

    def edit(data):
        data["parts"] = [p for p in data["parts"] if not p.get("name", "").startswith("Wires (")] + rows
        data["version"] = int(data.get("version", 0)) + 1

    project = store.change(project["slug"], _undoable(edit)) or project
    _say(say, "Wired up: red is power and black is ground from the battery, yellow is signal from the board, to every motor, "
              "servo, camera and board. It's a picture of the wiring; say help me wire your robot body for the safe step-by-step guide.")
    _show(project["slug"])
    return True


# ------------------------------------------------------------------ looking it over: opinion, cooling scan, plugs, bigger changes
_REVIEW = re.compile(r"\b(?:what (?:would|could|should|can|is|'?s) (?:be )?(?:a )?(?:good|best|nice|smart)? ?(?:thing )?(?:to )?(?:make it |we |i |you )?"
                     r"(?:improve|better|change|add|upgrade)|how (?:can|could|would) "
                     r"(?:we|i|you) (?:make it |improve (?:it)?|make this )?better|what do you think (?:of|about) (?:it|the design|the robot|this)|"
                     r"(?:your|give me your|what'?s your) (?:honest )?opinion|any (?:ideas|suggestions) (?:for|to improve) (?:it|the design|the robot)|"
                     r"what would you change|review (?:the|my|this) design)")
_SCAN = re.compile(r"\b(?:scan|check|look over|inspect)\b.*\b(?:it|the design|the robot|the body|cooling|airflow|air flow|ventilation|vents|"
                   r"heat|fans?|wiring)\b|\bdoes it need (?:vents|ventilation|a fan|fans|cooling)\b|\bwhere (?:do|does|should) (?:i |it |"
                   r"everything |all of it |the \w+ )?(?:plug|connect|wire|go)(?: in| into| to)?\b")
_YES_BUILD = re.compile(r"^(?:(?:yes|yeah|yep|sure|ok|okay|please)[, ]*)*(?:yes|do it|show me|show me what you mean|build it|go ahead|implement it|"
                        r"try it|let'?s see|build (?:number |#)?(?P<n>\d|one|two|three|four|five|the first one|the second one|the third one))"
                        r"(?: please)?$")
_ARM = re.compile(r"\badd (?:a |an )?(?:robotic |robot )?arm\b|\b(?:give (?:it|her|you) |add )(?:an? )?(?:arm|gripper|claw|hand)\b")
_LEGS = re.compile(r"\b(?:legs?|walk(?:ing)?)\b.*\b(?:instead|change|swap|switch|make|give|turn|replace|use)\b|\b(?:change|swap|switch|turn|replace|"
                   r"make)\b.*\b(?:tracks?|wheels?|tires?)\b.*\b(?:into|to|for|with) (?:\w+ )?legs?\b|\bgive (?:it|her|you) (?:\w+ )?legs\b|"
                   r"\bmake (?:it|her|you) walk\b")
_TRACTION = re.compile(r"\b(?:traction|grip(?:pier)?|more grip|lugs|cleats|grousers)\b")
_CONNECT = re.compile(r"\b(?:connect|plug|wire|hook up|attach)\b (?:the |my )?(?P<a>[a-z0-9 ]+?) (?:in ?to|to|into|onto|on) (?:the |my )?"
                      r"(?P<b>[a-z0-9 ]+?)(?:'?s (?P<port>[a-z0-9 ]+?)(?: port| pin)?)?$")
_ABLE = re.compile(r"\bwhat (?:can|can'?t|cannot|could|couldn'?t) (?:it|she|you|the robot|your body) (?:do|not do)\b|"
                   r"\bwhat (?:is it|are you) (?:able|not able) to do\b")
_UNDO_DESIGN = re.compile(r"^(?:(?:no|nah|ok|okay)[, ]+)*(?:undo(?: that| it)?|put it back(?: how it was)?|go back|i don'?t like (?:it|that)|"
                          r"take that back|change it back)$")
_STILL = re.compile(r"\b(?:keep it still|hold it still|stop (?:it )?(?:spinning|turning|moving)|lay (?:out )?(?:all )?(?:the )?(?:parts|pieces)"
                    r"(?: out)?|show me (?:each|every|all the) (?:piece|part)s?|parts sheet|each piece on (?:a|the) (?:sheet|paper|page))\b")
_N2 = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "the first one": 1, "the second one": 2, "the third one": 3}


def _current_design(require_recent: bool = True):
    from silva.projects import store

    project = store.load(_LAST["slug"]) if _LAST.get("slug") else store.current()
    if project is None or not project.get("parts"):
        return None
    if require_recent and time.time() - float(_LAST.get("t", 0)) > 3600 and not project.get("robot_kind"):
        return None
    return project


def _set_parts(project: dict, parts: list[dict], note: str) -> dict:
    from silva.projects import store

    def edit(data):
        data["parts"] = parts
        data["version"] = int(data.get("version", 0)) + 1
        store.note(data, note)
    out = store.change(project["slug"], _undoable(edit)) or project
    _LAST.update(slug=out["slug"], t=time.time())
    threading.Thread(target=lambda: (_redraw(out, out.get("parts") or []), _show(out["slug"])), name="silva-part-drawings",
                     daemon=True).start()
    return out


def review_talk(say, t: str) -> bool:
    from silva.projects import design_review as R

    project = _current_design(require_recent=False)
    if project is None:
        return False
    if _REVIEW.search(t):
        ideas = R.review(project["parts"])
        _LAST["suggest"] = ideas
        if not ideas:
            _say(say, "Honestly, it looks solid to me. Ask me to scan it for cooling, or tell me what you'd like it to do next.")
            return True
        top = ideas[:4]
        _say(say, "Here's what I'd do. " + " ".join(f"{i}: {r['title']}. {r['why']}" for i, r in enumerate(top, 1))
             + " Would you like me to build number 1 to show you what I mean? Or say build number 2, and so on.")
        return True
    m = _YES_BUILD.match(t)
    if m and _LAST.get("suggest"):
        raw = m.group("n")
        n = int(raw) if raw and raw.isdigit() else _N2.get(raw or "", 1)
        ideas = _LAST["suggest"]
        if not 1 <= n <= len(ideas):
            return False
        idea = ideas[n - 1]
        parts, what = R.apply(project["parts"], idea["key"])
        if not what:
            return False
        _set_parts(project, parts, f"Silva's idea: {idea['title']}.")
        _LAST["suggest"] = ideas[:n - 1] + ideas[n:]
        _say(say, f"{what} That's what I mean: {idea['why']} Look at it in the designer. Say keep it, or undo to put it back.")
        return True
    if _SCAN.search(t) and (project.get("robot_kind") or time.time() - float(_LAST.get("t", 0)) < 3600):
        wiring = project.get("wiring") or R.auto_wiring(project["parts"])
        result = R.scan(project["parts"], wiring)
        from silva.projects import store

        store.change(project["slug"], lambda d: d.update(scan=result, wiring=wiring))
        notes = result["notes"] or ["Nothing gets trapped hot; it looks fine for airflow."]
        _say(say, "I looked it over. " + " ".join(notes[:4]) + f" Plugs: {len(result['plugs'])} connections; the list is in the designer"
             + ", and say wire it up to see the cables. Want me to add the fan? Say yes." if not result["fans"] and result["hot"] else
             "I looked it over. " + " ".join(notes[:4]) + f" Plugs: {len(result['plugs'])} connections, listed in the designer.")
        if not result["fans"] and result["hot"]:
            _LAST["suggest"] = [{"key": "add_fan", "title": "Add a cooling fan", "why": "It keeps the hot boards cool."}]
        _show(project["slug"])
        return True
    if _ABLE.search(t) and project.get("parts"):
        can, cant = R.abilities(project["parts"])
        _say(say, ("It can " + ", ".join(can) + ". " if can else "") + ("It can't yet " + ", ".join(cant[:5]) + "." if cant else "")
             + " Tell me what to add and I'll design it in.")
        return True
    if _ARM.search(t):
        _set_parts(project, R.arm(project["parts"]), "Added a robotic arm.")
        _say(say, "Added a robotic arm at the front: a turning base, shoulder and elbow joints with truss links in your style, a wrist, "
                  "and a two-finger gripper. Five servos. Say undo if you don't like it.")
        return True
    if _LEGS.search(t):
        count = 6 if re.search(r"\b(?:six|6)\b", t) else 4
        _set_parts(project, R.legs(project["parts"], count), f"Swapped the drive for {count} legs.")
        _say(say, f"Swapped the wheels and tracks for {count} walking legs: a hip servo, a thigh, a knee servo and a shin on each, "
                  f"{count * 2} leg servos on one servo driver. Walking is slower than driving but it can step over things. Say undo to go back.")
        return True
    if _TRACTION.search(t) and re.search(r"\btracks?\b|\bit\b", t):
        parts = R.traction(project["parts"])
        if parts == project["parts"] or not any(p.get("design", {}).get("traction") for p in parts):
            return False
        _set_parts(project, parts, "Added traction lugs to the tracks.")
        _say(say, "Added rubber lugs all round both tracks, every 14 mm, so it grips carpet, ramps and small bumps.")
        return True
    return False


def wiring_talk(say, t: str) -> bool:
    from silva.projects import design_review as R

    project = _current_design(require_recent=False)
    if project is None:
        return False
    if _WIRE.search(t):
        clean = [p for p in project["parts"] if not p["name"].startswith(("Wires (", "Cable"))]
        wiring = project.get("wiring") or R.auto_wiring(clean)
        cables = R.route(clean, wiring)
        if not wiring:
            _say(say, "Add a battery or a board first (say add a battery, add a raspberry pi), then I can wire it.")
            return True
        out = _set_parts(project, clean + cables, "Wired it up neatly.")
        from silva.projects import store

        store.change(out["slug"], lambda d: d.update(wiring=wiring))
        _say(say, f"Wired up: {len(wiring)} connections, each plug to its connector, running along the deck around the parts in "
                  "lanes. Red power, black ground, yellow signal, blue data, orange motor. The list of plugs is in the designer. "
                  "Say connect the camera to the ESP32, or plug a servo into the servo driver, to change one.")
        return True
    m = _CONNECT.search(t)
    if m:
        parts = [p for p in project["parts"] if R.on_robot(p)]

        def find(words):
            words = words.strip()
            return next((p for p in parts if words and words in p["name"].lower()), None) or \
                next((p for p in parts if components.piece_for(words) and components.PIECES[components.piece_for(words)]["name"].split(" (")[0].lower()
                      in p["name"].lower()), None)
        from silva.projects import components

        a, b = find(m.group("a")), find(m.group("b"))
        if not a or not b:
            return False
        pa, pb = R.ports(a), R.ports(b)
        if not pa or not pb:
            _say(say, f"I don't know the connectors on {b['name'] if not pb else a['name']} yet.")
            return True
        want = (m.group("port") or "").strip()
        src = pa[0]
        dst = next((p for p in pb if want and want in p["port"].lower()), None) or next((p for p in pb if p["kind"] == src["kind"]), pb[0])
        wiring = [w for w in (project.get("wiring") or R.auto_wiring(project["parts"])) if not (w["from"] == a["name"] and w["from_port"] == src["port"])]
        wiring.append({"from": a["name"], "from_port": src["port"], "to": b["name"], "to_port": dst["port"], "kind": src["kind"]})
        clean = [p for p in project["parts"] if not p["name"].startswith(("Wires (", "Cable"))]
        out = _set_parts(project, clean + R.route(clean, wiring), f"Connected {a['name']} to {b['name']}.")
        from silva.projects import store

        store.change(out["slug"], lambda d: d.update(wiring=wiring))
        _say(say, f"Connected: {a['name']} ({src['port']}) to {b['name']} ({dst['port']}), and re-ran the cable neatly.")
        return True
    return False


def _piece_word(words: str) -> bool:
    from silva.projects import components

    return bool(components.piece_for(words))


def handle(assistant, spoken: str, say=None) -> bool:
    say = say or (lambda line: assistant.say(line, interruptible=True))
    t = re.sub(r"\s+", " ", str(spoken or "").lower()).strip(" .!?")
    if not t:
        return False
    from silva.projects import robot_body, store

    if robot_body.wanted(t):
        return robot(say, t)
    if _KINDS_Q.search(t):
        _, rows = robot_body.options(1e9)
        _say(say, "Bodies I could have, from simplest: " + "; ".join(f"{k['name'].lower()}, {k['moves']}, about ${c:.0f}" for k, c in rows)
             + ". Tell me a budget and I'll design the best one that fits.")
        return True
    project = store.current()
    if _CHEAPER.search(t) and project and project.get("robot_kind"):
        return robot(say, t if re.search(r"\d", t) else f"budget {max(100, float(project.get('budget') or 500) * 0.75):.0f}")
    if _PRICES.search(t) and project and project.get("robot_kind"):
        _say(say, "Looking up the real prices for every part, one by one, on the cost board.")
        robot_body.check_prices(project, lambda line: _say(say, line))
        return True
    m = _STYLE.search(t)
    if m and project is not None and re.search(r"\b(?:style|parts?|everything|design|match)\b", t):
        from silva.projects import designer

        name = m.group("style").rstrip("s") if m.group("style").startswith("slot") else m.group("style")
        key = "slots" if name.startswith("slot") else name if name in designer.STYLES else "truss"
        store.change(project["slug"], lambda d: d.update(style=dict(designer.STYLES[key])))
        _say(say, f"Every new part in {project['name']} will be in the {key} style"
             + (": rounded twin plates, triangle pockets, spacers, like your reference." if key == "truss" else "."))
        return True
    if _SHOW.match(t) and (project or _LAST.get("slug")):
        slug = _LAST.get("slug") or project["slug"]
        _redraw(store.load(slug) or project, (store.load(slug) or project).get("parts") or [])
        _show(slug)
        _say(say, "Here's the designer: the 3D picture and each sketch, piece by piece. Use Next to step through them.")
        return True
    if _HOLO.search(t) and (_LAST.get("slug") or project):
        from silva.vision import holo

        slug = _LAST.get("slug") or project["slug"]
        data = store.load(slug) or {}
        _say(say, holo.show({"project": slug, "name": data.get("name", "")}))
        return True
    if _UNDO_DESIGN.match(t) and time.time() - float(_LAST.get("t", 0)) < 3600 and _LAST.get("slug"):
        project = store.load(_LAST["slug"])
        if project and store.change(project["slug"], store.undo):
            _say(say, "Put it back the way it was.")
            _show(project["slug"])
            return True
    if _STILL.search(t) and (_LAST.get("slug") or (project and project.get("parts"))):
        slug = _LAST.get("slug") or project["slug"]
        data = store.load(slug) or {}
        try:
            from silva.vision import holo

            if holo.active():
                holo.write_request(do="still")
        except Exception:
            pass
        from silva.projects import designer

        def sheet() -> None:
            designer.parts_sheet(data.get("parts") or [], store.folder(slug) / "sketches" / "parts_sheet.png", data.get("name", ""))
            _show(slug, page="parts_sheet")
        threading.Thread(target=sheet, name="silva-parts-sheet", daemon=True).start()
        _say(say, "Holding it still. Here's every piece on its own, drawn on a white sheet with its name, size and how many you need.")
        return True
    if review_talk(say, t) or wiring_talk(say, t):
        return True
    if (_CHOOSE_COLOURS.search(t) or _COLOR.match(t)) and colour_parts(say, t):
        return True
    if _SWAP.search(t) and swap_drive(say, t):
        return True
    if _ADD.match(t) and add_piece(say, t):
        return True
    rm = _REMOVE.match(t)
    if rm and (time.time() - float(_LAST.get("t", 0)) < 1800 or _piece_word(rm.group("what"))) and remove_piece(say, t):
        return True
    m = _DESIGN.match(t)
    if m and not re.search(r"\b(?:program|app|script|website|logo|poster)\b", t):
        return design_part(say, t, m.group("what"), m.group("rest") or "")
    about = re.search(r"\b(?:it|that|the (?:bracket|plate|part|mount|arm|chassis))\b", t)
    recent = time.time() - float(_LAST.get("t", 0)) < 600
    holo_up = False
    try:
        from silva.vision import holo

        holo_up = holo.active() and re.search(r"\b(?:bigger|smaller)\b", t)
    except Exception:
        pass
    if (about or recent) and not holo_up and change_part(say, t):  # "more pockets" right after designing works too
        return True
    return False


def is_design_command(text: str) -> bool:
    """For coding mode: these go to the part designer, not the coding tutor."""
    from silva.projects import robot_body

    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    return bool(robot_body.wanted(t) or _KINDS_Q.search(t) or _SHOW.match(t) or _HOLO.search(t)
                or (_DESIGN.match(t) and not re.search(r"\b(?:program|app|script|code|function)\b", t)))
