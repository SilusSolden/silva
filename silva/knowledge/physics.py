"""Physics with real formulas. Units: mm, N, kg, s, MPa (= N/mm2). Every function says what it assumes.

Rules of thumb used throughout:
  - a safety factor of 2 or more is wanted for printed parts (prints have hidden weak spots)
  - beams: stress = bending moment / section modulus; thickness in the bending direction matters
    most (doubling it makes a beam 4x stronger and 8x stiffer)
"""

from __future__ import annotations

import math

from silva.knowledge import materials

G = materials.GRAVITY
SAFETY = 2.0


def newtons(mass_kg: float) -> float:
    return mass_kg * G


def cantilever(load_n: float, length_mm: float, width_mm: float, height_mm: float, material: str = "pla",
               *, across_layers: bool = False) -> dict:
    """A beam held at one end with the load at the other (a lever arm, a shelf bracket, a hook).
    height_mm = thickness in the direction the load bends it."""
    mat = materials.get(material)
    inertia = width_mm * height_mm ** 3 / 12.0
    stress = 6.0 * load_n * length_mm / (width_mm * height_mm ** 2)
    strength = mat["strength"] * (mat["layer_factor"] if across_layers else 1.0)
    deflection = load_n * length_mm ** 3 / (3.0 * mat["stiffness"] * 1000.0 * inertia)
    factor = strength / stress if stress > 0 else float("inf")
    needed_h = math.sqrt(6.0 * load_n * length_mm * SAFETY / (width_mm * strength)) if load_n > 0 else height_mm
    max_load = strength / SAFETY * width_mm * height_mm ** 2 / (6.0 * length_mm) if length_mm > 0 else 0.0
    return {"stress": stress, "strength": strength, "safety": factor, "deflection": deflection,
            "needed_height": needed_h, "max_safe_load_n": max_load, "material": mat["name"]}


def simply_supported(load_n: float, span_mm: float, width_mm: float, height_mm: float, material: str = "pla") -> dict:
    """A beam resting on two supports with the load in the middle (a bridge, a shelf on two brackets)."""
    mat = materials.get(material)
    inertia = width_mm * height_mm ** 3 / 12.0
    stress = 1.5 * load_n * span_mm / (width_mm * height_mm ** 2)
    deflection = load_n * span_mm ** 3 / (48.0 * mat["stiffness"] * 1000.0 * inertia)
    return {"stress": stress, "safety": mat["strength"] / stress if stress else float("inf"), "deflection": deflection}


def pin_shear(load_n: float, diameter_mm: float, material: str = "pla", *, double: bool = True) -> dict:
    """A pin or axle cut by sideways force. double = held on both sides (like a hinge between two uprights)."""
    mat = materials.get(material)
    area = math.pi * diameter_mm ** 2 / 4.0 * (2 if double else 1)
    stress = load_n / area
    allow = 0.6 * mat["strength"]
    return {"stress": stress, "safety": allow / stress if stress else float("inf"),
            "needed_diameter": math.sqrt(4.0 * load_n * SAFETY / (math.pi * allow * (2 if double else 1)))}


def lever(effort_arm_mm: float, load_arm_mm: float) -> dict:
    """Pivot in between. Mechanical advantage = effort arm / load arm; the load end moves faster by the inverse."""
    if load_arm_mm <= 0 or effort_arm_mm <= 0:
        return {"advantage": 0.0, "speed_ratio": 0.0}
    return {"advantage": effort_arm_mm / load_arm_mm, "speed_ratio": load_arm_mm / effort_arm_mm}


def torque_needed(mass_kg: float, arm_mm: float) -> float:
    """N*m to hold a mass at the end of an arm (straight out)."""
    return newtons(mass_kg) * arm_mm / 1000.0


def projectile(speed_mps: float, angle_deg: float = 45.0, height_m: float = 0.0) -> dict:
    """Ignores air drag (a ping-pong ball will land shorter than this, roughly 70-80%)."""
    a = math.radians(angle_deg)
    vx, vy = speed_mps * math.cos(a), speed_mps * math.sin(a)
    t = (vy + math.sqrt(vy * vy + 2 * G * height_m)) / G
    return {"range_m": vx * t, "peak_m": height_m + vy * vy / (2 * G), "air_time_s": t}


def spring_energy(stiffness_n_per_mm: float, stretch_mm: float) -> float:
    """Joules stored: 1/2 k x^2."""
    return 0.5 * stiffness_n_per_mm * 1000.0 * (stretch_mm / 1000.0) ** 2


def launch_speed(energy_j: float, mass_kg: float, efficiency: float = 0.5) -> float:
    """m/s from stored energy (half is lost to the arm moving and friction by default)."""
    return math.sqrt(2 * energy_j * efficiency / mass_kg) if mass_kg > 0 else 0.0


def tipping_margin(com_xz: tuple[float, float], footprint: tuple[float, float, float, float]) -> float:
    """How far (mm) the centre of mass is inside the base footprint (x0, z0, x1, z1). Negative = it tips over."""
    x, z = com_xz
    x0, z0, x1, z1 = footprint
    return min(x - x0, x1 - x, z - z0, z1 - z)


def tip_angle(com_height_mm: float, margin_mm: float) -> float:
    """How far it can be tilted (degrees) before falling over."""
    if com_height_mm <= 0:
        return 90.0
    return math.degrees(math.atan2(max(0.0, margin_mm), com_height_mm))
