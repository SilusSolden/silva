"""Material properties (typical values; real prints vary with settings).

strength: tensile strength in MPa for printed parts pulled along the layers (XY).
layer_factor: how much of that strength is left pulling ACROSS layers (Z); layers are the weak spot.
stiffness: Young's modulus in GPa. heat: softens above this temperature in C.
"""

from __future__ import annotations

MATERIALS: dict[str, dict] = {
    "pla": {"name": "PLA", "density": 1.24, "strength": 50.0, "layer_factor": 0.5, "stiffness": 3.5, "heat": 55,
            "printed": True, "notes": "Easy to print and stiff, but brittle and softens in a hot car or sun (about 55 C)."},
    "petg": {"name": "PETG", "density": 1.27, "strength": 48.0, "layer_factor": 0.6, "stiffness": 2.1, "heat": 75,
             "printed": True, "notes": "Tougher than PLA, bends before it breaks, fine outdoors. Strings a bit."},
    "abs": {"name": "ABS", "density": 1.04, "strength": 40.0, "layer_factor": 0.5, "stiffness": 2.2, "heat": 95,
            "printed": True, "notes": "Handles heat; needs an enclosure (warps, fumes)."},
    "asa": {"name": "ASA", "density": 1.07, "strength": 45.0, "layer_factor": 0.5, "stiffness": 2.0, "heat": 95,
            "printed": True, "notes": "Like ABS but sun-proof. Best for outdoor parts. Needs an enclosure."},
    "tpu": {"name": "TPU (95A)", "density": 1.21, "strength": 30.0, "layer_factor": 0.7, "stiffness": 0.03, "heat": 80,
            "printed": True, "notes": "Rubbery: grips, bumpers, tyres, gaskets. Print slowly."},
    "nylon": {"name": "Nylon (PA)", "density": 1.08, "strength": 55.0, "layer_factor": 0.6, "stiffness": 1.6, "heat": 80,
              "printed": True, "notes": "Very tough and slippery (good for gears and hinges). Must be dried; hard to print."},
    "pla-cf": {"name": "PLA carbon fibre", "density": 1.29, "strength": 45.0, "layer_factor": 0.45, "stiffness": 5.5, "heat": 55,
               "printed": True, "notes": "Stiffer than PLA, not stronger. Needs a hardened nozzle."},
    "pine": {"name": "Pine wood", "density": 0.5, "strength": 40.0, "layer_factor": 0.1, "stiffness": 9.0, "heat": 150,
             "printed": False, "notes": "Strong along the grain, weak across it."},
    "plywood": {"name": "Plywood", "density": 0.6, "strength": 35.0, "layer_factor": 0.8, "stiffness": 7.0, "heat": 150,
                "printed": False, "notes": "Strong both ways in the sheet; good for bases."},
    "aluminium": {"name": "Aluminium 6061", "density": 2.7, "strength": 270.0, "layer_factor": 1.0, "stiffness": 69.0, "heat": 300,
                  "printed": False, "notes": "Light and strong; good for axles and frames."},
    "steel": {"name": "Mild steel", "density": 7.85, "strength": 250.0, "layer_factor": 1.0, "stiffness": 200.0, "heat": 500,
              "printed": False, "notes": "Use steel rods, bolts or nails as axles: far stronger than printed pins."},
}

ALIASES = {"aluminum": "aluminium", "alu": "aluminium", "wood": "pine", "carbon fiber": "pla-cf", "carbon fibre": "pla-cf",
           "pa": "nylon", "pa12": "nylon", "flex": "tpu", "rubber": "tpu"}

GRAVITY = 9.81


def get(name: str | None) -> dict:
    key = str(name or "pla").strip().lower()
    key = ALIASES.get(key, key)
    for k, value in MATERIALS.items():
        if key == k or key == value["name"].lower():
            return value
    for k, value in MATERIALS.items():
        if k in key:
            return value
    return MATERIALS["pla"]


def best_for(need: str) -> list[str]:
    need = need.lower()
    if any(w in need for w in ("outdoor", "outside", "sun", "uv", "weather")):
        return ["ASA", "PETG"]
    if any(w in need for w in ("hot", "heat", "car", "engine", "motor mount")):
        return ["ASA", "ABS", "PETG"]
    if any(w in need for w in ("flex", "rubber", "grip", "tyre", "tire", "bumper", "soft")):
        return ["TPU"]
    if any(w in need for w in ("gear", "hinge", "wear", "slide", "tough", "impact")):
        return ["Nylon", "PETG"]
    if any(w in need for w in ("stiff", "rigid", "precise", "easy", "first", "beginner")):
        return ["PLA", "PLA carbon fibre"]
    return ["PLA", "PETG"]
