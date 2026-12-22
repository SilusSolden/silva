"""Turn "a tiny propeller motor" into a plan, phases, parts and a first 3D design.

Uses the small local coding model Silva already has (qwen2.5-coder:3b through Ollama), inside
the same limits as coding help: about 2 processor threads, low priority, short memory, and it
unloads itself after a couple of minutes. No new AI model is installed.
If the model isn't running, Silva fills in a sensible starter plan instead, so nothing breaks.
"""

from __future__ import annotations

import json
import re
from typing import Any

from silva.logger import log_info
from silva.projects import cad
from silva.projects.store import DEFAULT_PHASES

_PLAN_PROMPT = """You help a beginner plan a small hands-on build (3D printing, simple electronics).
Project: {name}
What they said: {brief}

Reply with JSON only, in this exact shape:
{{"brief": "two short sentences: what it is and what it does",
 "plan": ["6 to 9 short steps in order"],
 "phases": [{{"name": "Phase 1", "tasks": ["Research", "Sketch", "Parts list"]}},
            {{"name": "Phase 2", "tasks": ["3 short tasks"]}},
            {{"name": "Phase 3", "tasks": ["3 short tasks"]}}],
 "parts": [{{"name": "part name", "kind": "print or buy", "qty": 1}}],
 "ideas": ["3 short ideas or choices to think about"],
 "next": ["the 2 next things to do"],
 "search": "3 or 4 words to find reference photos"}}"""

_DESIGN_PROMPT = """Design simple 3D-printable parts for: {name}. {brief}
Parts to include: {parts}
Use millimetres. Axes: x = width, y = up, z = depth. Keep every printed part under 200 mm.
Shapes allowed:
  box: {{"type":"box","size":[w,h,d],"pos":[x,y,z]}}  pos = centre of the bottom face
  cylinder: {{"type":"cylinder","r":radius,"h":length,"axis":"x" or "y" or "z","pos":[x,y,z]}}  pos = one end
  cup: {{"type":"cup","r":radius,"h":height,"wall":2,"pos":[x,y,z]}}
  sphere: {{"type":"sphere","r":radius,"pos":[x,y,z]}}  pos = bottom point
  cone: {{"type":"cone","r":base radius,"r2":top radius (0 = point),"h":height,"pos":[x,y,z]}}
  wedge (ramp rising to +x): {{"type":"wedge","size":[w,h,d],"pos":[x,y,z]}}
  tube (hollow): {{"type":"tube","r":radius,"wall":2,"h":length,"axis":"x" or "y" or "z","pos":[x,y,z]}}
  line (a straight strut between two points): {{"type":"line","from":[x,y,z],"to":[x,y,z],"r":radius}}
A part can use several shapes.
Place the parts where they go when assembled, touching but not inside each other.
Reply with JSON only:
{{"parts":[{{"name":"Base","kind":"print","qty":1,"material":"PLA","desc":"one sentence",
  "shapes":[{{"type":"box","size":[120,8,80],"pos":[0,0,0]}}]}}]}}"""


def _gpu_off(options: dict) -> dict:
    from silva.gpu_policy import ollama_options

    return ollama_options(options)


def _ask(prompt: str, *, predict: int = 900) -> dict[str, Any] | None:
    try:
        import requests

        from silva.commands.coding_tutor import _settings
        from silva.commands.ollama_limits import OllamaGuard, performance
    except Exception as exc:
        log_info(f"Project planner: local model not available ({exc})")
        return None
    perf = dict(performance())
    # Projects always use the strictest limits, whatever the coding settings say:
    # 2 processor threads, lowest priority, small model, unloads itself after 2 minutes.
    perf.update(threads=2, priority="idle", keep_alive="2m", name="light")
    options = {"num_ctx": min(4096, int(perf.get("ctx") or 4096)), "temperature": 0.3, "num_predict": predict}
    if perf.get("threads", 0) > 0:
        options["num_thread"] = perf["threads"]
    try:
        with OllamaGuard(perf):
            reply = requests.post(
                f"{_settings()['url']}/api/generate",
                json={"model": perf["model"], "prompt": prompt, "format": "json", "stream": False,
                      "options": _gpu_off(options), "keep_alive": perf.get("keep_alive", "2m")},
                timeout=(5, 240),
            )
            reply.raise_for_status()
            text = str(reply.json().get("response") or "")
    except Exception as exc:
        log_info(f"Project planner: local model did not answer ({exc})")
        return None
    try:
        data = json.loads(text)
    except ValueError:
        found = re.search(r"\{.*\}", text, re.S)
        try:
            data = json.loads(found.group(0)) if found else None
        except ValueError:
            data = None
    return data if isinstance(data, dict) else None


def _strings(value: Any, limit: int, size: int = 120) -> list[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        text = item.get("text") or item.get("name") if isinstance(item, dict) else item
        text = re.sub(r"\s+", " ", str(text or "")).strip(" -*.")
        if text:
            out.append(text[:size])
    return out[:limit]


def starter_plan(name: str, brief: str) -> dict[str, Any]:
    thing = name.strip() or "the project"
    return {
        "brief": brief or f"Build {thing}.",
        "plan": [f"Decide exactly what {thing} should do", "Look at reference pictures and similar builds",
                 "Sketch the main parts and their sizes", "Make the parts list (printed and bought)",
                 "Design the parts in Silva's design view", "Print or buy the parts", "Put it together and test it",
                 "Tune what doesn't work, then film the result"],
        "phases": [{"name": p, "tasks": list(t)} for p, t in DEFAULT_PHASES],
        "parts": [],
        "ideas": ["What size should it be?", "Which parts can be printed and which are bought?", "How will it be powered?"],
        "next": ["Add the main parts", "Find reference pictures"],
        "search": thing,
    }


def make_plan(name: str, brief: str) -> tuple[dict[str, Any], bool]:
    """(plan pieces, made_by_model)."""
    data = _ask(_PLAN_PROMPT.format(name=name, brief=brief or name))
    base = starter_plan(name, brief)
    if not data:
        return base, False
    phases = []
    for index, phase in enumerate(data.get("phases") or []):
        if isinstance(phase, dict):
            tasks = _strings(phase.get("tasks"), 5, 40)
            if tasks:
                phases.append({"name": str(phase.get("name") or f"Phase {index + 1}")[:30], "tasks": tasks})
    parts = []
    for item in (data.get("parts") or [])[:14]:
        if isinstance(item, dict) and item.get("name"):
            parts.append({"name": str(item["name"])[:50], "kind": str(item.get("kind") or "print"), "qty": item.get("qty", 1)})
        elif isinstance(item, str):
            parts.append({"name": item[:50], "kind": "print", "qty": 1})
    return {
        "brief": str(data.get("brief") or base["brief"])[:400],
        "plan": _strings(data.get("plan"), 10) or base["plan"],
        "phases": phases[:3] if len(phases) >= 2 else base["phases"],
        "parts": parts,
        "ideas": _strings(data.get("ideas"), 6) or base["ideas"],
        "next": _strings(data.get("next"), 3) or base["next"],
        "search": str(data.get("search") or name)[:60],
    }, True


def _spread_if_piled(parts: list[dict[str, Any]]) -> None:
    """If the model stacked everything in one spot, lay the parts out side by side instead."""
    if len(parts) < 2:
        return
    bounds = [cad.part_bounds(p) for p in parts]
    piled = sum(1 for i in range(1, len(bounds)) if all(
        min(bounds[0][1][k], bounds[i][1][k]) - max(bounds[0][0][k], bounds[i][0][k]) > 2 for k in range(3)))
    if piled < len(parts) / 2:
        return
    x = 0.0
    for part, (low, high) in zip(parts, bounds):
        width = high[0] - low[0]
        dx, dy, dz = x - low[0], -low[1], -(low[2] + high[2]) / 2
        for shape in part["shapes"]:
            shape["pos"] = [shape["pos"][0] + dx, shape["pos"][1] + dy, shape["pos"][2] + dz]
        x += width + 12
    shift = x / 2
    for part in parts:
        for shape in part["shapes"]:
            shape["pos"][0] -= shift


def make_design(name: str, brief: str, part_names: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    wanted = ", ".join(f"{p.get('qty', 1)} x {p['name']} ({p.get('kind', 'print')})" for p in part_names) or "choose them"
    data = _ask(_DESIGN_PROMPT.format(name=name, brief=brief, parts=wanted), predict=1600)
    parts = []
    if data:
        raw = data.get("parts") if isinstance(data.get("parts"), list) else []
        parts = [cad.clean_part(p, i) for i, p in enumerate(raw[:16]) if isinstance(p, dict)]
    if not parts:
        parts = [cad.clean_part({"name": "Base", "kind": "print", "desc": "A flat base to build on.",
                                 "shapes": [{"type": "box", "size": [120, 6, 80], "pos": [0, 0, 0]}]})]
        for index, item in enumerate(part_names[:10], 1):
            if item["name"].lower() == "base":
                continue
            parts.append(cad.clean_part({"name": item["name"], "kind": item.get("kind", "print"), "qty": item.get("qty", 1),
                                         "desc": "Placeholder size. Tell me how big it should be.",
                                         "shapes": [{"type": "box", "size": [30, 20, 30], "pos": [0, 0, 0]}]}, index))
        _spread_if_piled(parts)
        return parts, False
    seen = set()
    for index, part in enumerate(parts):  # unique ids
        if part["id"] in seen:
            part["id"] = f"{part['id']}-{index}"
        seen.add(part["id"])
    _spread_if_piled(parts)
    return parts, True
