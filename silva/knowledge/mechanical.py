"""3D-printing and mechanical design rules (for a typical 0.4 mm nozzle printer)."""

from __future__ import annotations

NOZZLE = 0.4
MIN_WALL = 1.2           # 3 lines; 0.8 works but is fragile
GOOD_WALL = 2.0
LAYER = 0.2

# hole size to print for a pin/axle of diameter d (printed holes come out a little small)
FITS = {
    "spin": 0.4,      # turns freely (hinges, wheels on axles)
    "slide": 0.3,     # slides in and out by hand
    "snug": 0.2,      # pushes in, stays put
    "press": 0.1,     # pressed in hard (may crack PLA; heat-set or glue is kinder)
}

RULES = [
    "Overhangs up to about 45 degrees print fine; steeper ones need supports or a chamfer.",
    "Bridges up to about 20 mm print fine without supports.",
    "Layers are the weak direction: lay long, thin parts flat so the load runs along the layers.",
    "Round inside corners (fillets) spread stress; sharp inside corners crack first.",
    "Use 3 or more walls and 25-40% infill for parts that carry load; walls add more strength than infill.",
    "Holes printed vertically come out slightly small; drill or ream them to size for axles.",
    "Use a metal rod, nail or bolt for any axle that carries real load; printed pins snap.",
    "Leave 0.2-0.4 mm between parts that must move against each other.",
]


def hole_for(pin_diameter_mm: float, fit: str = "spin") -> float:
    return round(pin_diameter_mm + FITS.get(fit, FITS["spin"]), 2)


def orientation_tip(name: str, size_whd: tuple[float, float, float]) -> str:
    w, h, d = size_whd
    if h > 3 * max(1.0, min(w, d)):
        return f"Print {name} lying down: standing up, it would snap along a layer line."
    if any(word in name.lower() for word in ("cup", "bowl", "bucket")):
        return f"Print {name} open side up; no supports needed."
    return ""
