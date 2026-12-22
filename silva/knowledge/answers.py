"""Engineering questions answered any time (not only in projects), from Silva's built-in knowledge.

  "what resistor do I need for a blue LED on 5 volts"
  "how much current does a 220 ohm resistor draw at 5 volts" / "what's ohm's law"
  "how long will a 2000 mah battery last at 500 milliamps"
  "what wire gauge for 10 amps"
  "how do I wire a motor to an arduino" / "how do I wire a servo to an esp32" / "how do I wire an led"
  "what filament is best for outdoors" / "is pla strong enough for a hook" / "tell me about petg"
  "how much weight can a pla beam 100 mm long 10 mm wide 5 mm thick hold"
  "how much torque to lift 2 kg with a 10 cm arm"
  "how far will a ball go at 5 meters per second at 45 degrees"
  "what hole size for a 5 mm axle"
Returns a short spoken answer, or "" when the question isn't one of these.
"""

from __future__ import annotations

import re

from silva.knowledge import electrical, materials, mechanical, physics

_N = r"(\d+(?:\.\d+)?)"


def _num(text: str, unit: str) -> float | None:
    found = re.search(rf"{_N}\s*(?:{unit})\b", text)
    return float(found.group(1)) if found else None


def _mm(text: str, word: str) -> float | None:
    found = re.search(rf"{_N}\s*(mm|millimet\w*|cm|centimet\w*|inch(?:es)?|in)?\s*{word}|{word}\s*(?:of\s*)?{_N}\s*(mm|millimet\w*|cm|centimet\w*|inch(?:es)?)?", text)
    if not found:
        return None
    value = float(found.group(1) or found.group(3))
    unit = found.group(2) or found.group(4) or "mm"
    return value * (10 if unit.startswith(("cm", "centi")) else 25.4 if unit.startswith("in") else 1)


def answer(question: str) -> str:
    text = " " + re.sub(r"[^a-z0-9.%' ]", " ", str(question or "").lower()) + " "
    text = re.sub(r"\s+", " ", text)
    volts = _num(text, r"v|volts?")
    amps = _num(text, r"a|amps?|amperes?")
    milliamps = _num(text, r"ma|milliamps?|milli amps?")
    ohms = _num(text, r"ohms?|Ω")
    kohm = _num(text, r"k|kilo ?ohms?|k ohms?")
    if kohm and not ohms:
        ohms = kohm * 1000

    # LED resistor
    if re.search(r"\bresistor\b", text) and re.search(r"\bleds?\b", text):
        color = next((c for c in sorted(electrical.LED_VF, key=len, reverse=True) if f" {c} " in text), "red")
        return electrical.led_resistor(volts or 5.0, color)["text"] + ("" if volts else " (I assumed 5 volts.)")
    # Ohm's law
    if "ohm's law" in text or "ohms law" in text:
        if not (volts or amps or milliamps or ohms):
            return "Ohm's law: volts = amps times ohms. So amps = volts divided by ohms, and power in watts = volts times amps."
    if (volts is not None) + ((amps or milliamps) is not None) + (ohms is not None) >= 2 and re.search(
            r"\b(current|amps?|draw|voltage|volts|resistance|ohms?|power|watts|resistor)\b", text):
        current = amps if amps is not None else (milliamps / 1000 if milliamps is not None else None)
        res = electrical.ohms_law(volts, current, ohms)
        if res:
            current_text = f"{res['amps'] * 1000:.0f} milliamps" if res["amps"] < 1 else f"{res['amps']:g} amps"
            line = f"{res['volts']:g} volts, {current_text}, {res['ohms']:g} ohms: that's {res['watts']:.2f} watts"
            if "resistor" in text or ohms is not None:
                line += ", so a 1/4 watt resistor is fine." if res["watts"] < 0.125 else ", so use a resistor rated at least double that."
            else:
                line += "."
            return line
    # battery runtime
    if re.search(r"\b(how long|run ?time|last)\b", text) and re.search(r"\b(mah|battery|batteries)\b", text):
        capacity = _num(text, r"mah|milliamp hours?")
        load = milliamps if milliamps is not None else (amps * 1000 if amps is not None else None)
        if capacity is None:
            key, spec = electrical.find(electrical.BATTERIES, text)
            capacity = spec["mah"] if spec else None
        if capacity and load:
            hours = electrical.runtime_hours(capacity, load)
            return f"About {hours:.1f} hours ({hours * 60:.0f} minutes), using 80% of the {capacity:.0f} mAh as usable."
        if capacity or load:
            return "Tell me the battery size in mAh and the current, like '2000 mAh at 500 milliamps'."
    # wire gauge
    if re.search(r"\b(wire|gauge|awg)\b", text) and (amps or milliamps):
        current = amps if amps is not None else milliamps / 1000
        gauge = electrical.wire_gauge(current)
        return f"For {current:g} amps use {gauge} AWG or thicker copper wire (thicker means a smaller AWG number). Keep power wires short."
    # how to wire something
    if re.search(r"\bhow (?:do|would|should|can) i (?:wire|connect|hook up)\b|\bwiring (?:for|of)\b|\bwire up\b", text):
        plan = electrical.plan(text)
        if not plan["steps"]:
            return ""  # "how do I wire it" is about the open project; the project commands answer that
        steps = " ".join(plan["steps"][1:6])
        bad = [t for ok, t in plan["checks"] if not ok]
        return f"You'll need: {'; '.join(plan['parts'][:4])}. {steps}" + (f" Watch out: {bad[0]}" if bad else "") + \
            " The full plan with test steps and code is on the Review page if this is in a project."
    # hole sizes
    if re.search(r"\bhole\b", text) and re.search(r"\b(axle|pin|rod|shaft|bolt|screw|dowel)\b", text):
        dia = _num(text, r"mm|millimet\w*")
        if dia:
            return (f"For a {dia:g} mm {('pin' if 'pin' in text else 'axle')}: print the hole {mechanical.hole_for(dia, 'spin')} mm to spin freely, "
                    f"{mechanical.hole_for(dia, 'snug')} mm for a snug fit, {mechanical.hole_for(dia, 'press')} mm to press it in.")
    # torque
    if re.search(r"\btorque\b", text):
        kg = _num(text, r"kg|kilos?|kilograms?") or ((_num(text, r"g|grams?") or 0) / 1000) or None
        arm = _mm(text, r"arm") or _mm(text, r"radius")
        if kg and arm:
            nm = physics.torque_needed(kg, arm)
            return (f"Holding {kg:g} kg at {arm:g} mm takes {nm:.2f} newton metres ({nm * 10.2:.1f} kg-cm). "
                    f"Pick a motor or servo with at least double that: {nm * 20.4:.0f} kg-cm.")
    # projectile
    if re.search(r"\bhow far\b", text) and re.search(r"\b(m/s|meters? per second|metres? per second|mps)\b", text):
        speed = _num(text, r"m/s|meters? per second|metres? per second|mps")
        angle = _num(text, r"degrees?|deg") or 45.0
        if speed:
            res = physics.projectile(speed, angle)
            return (f"About {res['range_m']:.1f} metres without air drag (a light ball lands shorter, around {res['range_m'] * 0.75:.1f} m), "
                    f"peaking {res['peak_m']:.1f} m high. 45 degrees goes furthest.")
    # beam strength
    if re.search(r"\b(how much (?:weight|load)|how strong|hold|carry)\b", text) and re.search(r"\b(beam|arm|bracket|shelf|bar|hook)\b", text):
        length, width, thick = _mm(text, r"long"), _mm(text, r"wide"), _mm(text, r"(?:thick|tall|high)")
        if length and width and thick:
            mat = next((k for k in materials.MATERIALS if f" {k} " in text), "pla")
            res = physics.cantilever(1.0, length, width, thick, mat)
            kg = res["max_safe_load_n"] / physics.G
            return (f"A {materials.get(mat)['name']} arm {length:g} mm long, {width:g} wide and {thick:g} thick, held at one end, "
                    f"safely holds about {kg:.2f} kg on its tip (with a 2x margin). Doubling the thickness makes it 4 times stronger.")
    # materials
    if (re.search(r"\bfilament\b", text) or (re.search(r"\b(material|plastic)\b", text) and re.search(r"\b(3d|print\w*)\b", text))) \
            and re.search(r"\b(best|which|what|should)\b", text):
        best = materials.best_for(text)
        first = materials.get(best[0])
        return f"I'd use {best[0]}" + (f" (or {best[1]})" if len(best) > 1 else "") + f". {first['notes']}"
    mat_key = next((k for k in sorted(materials.MATERIALS, key=len, reverse=True) if f" {k} " in text), None)
    if mat_key not in (None, "pla", "petg", "tpu", "pla-cf", "asa") and not re.search(r"\b(filament|print\w*|material|plastic)\b", text):
        mat_key = None  # "abs", "steel", "pine" mean other things too: only with printing words
    if mat_key and re.search(r"\b(strong|about|tell me|good|heat|temperature|outdoor)\b", text):
        m = materials.MATERIALS[mat_key]
        return (f"{m['name']}: about {m['strength']:.0f} MPa strong along the layers ({m['strength'] * m['layer_factor']:.0f} across them), "
                f"softens around {m['heat']} C. {m['notes']}")
    return ""
