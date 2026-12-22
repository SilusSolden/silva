"""Electrical knowledge: Ohm's law, LEDs, batteries, wire sizes, motors, servos, drivers and boards,
and complete wiring plans (parts, every connection, checks, first power-on and example code).

Safety rules Silva always applies:
  - never run a motor, servo or anything over ~20 mA straight from a microcontroller pin
  - motors need a flyback diode when switched by a transistor/MOSFET
  - every supply that talks to the board shares ground (GND) with the board
  - switches, fuses and drivers are sized for the STALL current, not just the running current
  - lithium cells need a protection board and a proper charger
"""

from __future__ import annotations

import math
import re

E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]

LED_VF = {"red": 2.0, "orange": 2.0, "yellow": 2.1, "green": 2.2, "bright green": 3.0, "blue": 3.2, "white": 3.2,
          "pink": 3.2, "purple": 3.2, "uv": 3.3, "infrared": 1.3, "ir": 1.3}

# conservative continuous current for copper hookup wire (amps), by AWG
WIRE_AMPS = [(30, 0.5), (28, 0.8), (26, 1.3), (24, 2.0), (22, 3.0), (20, 5.0), (18, 7.0), (16, 10.0), (14, 15.0),
             (12, 20.0), (10, 30.0)]

BATTERIES = {
    "aa": {"name": "AA alkaline", "volts": 1.5, "mah": 2000, "max_a": 1.0},
    "aaa": {"name": "AAA alkaline", "volts": 1.5, "mah": 1000, "max_a": 0.5},
    "aa nimh": {"name": "AA NiMH rechargeable", "volts": 1.2, "mah": 2000, "max_a": 4.0},
    "9v": {"name": "9V battery", "volts": 9.0, "mah": 500, "max_a": 0.3},
    "18650": {"name": "18650 lithium cell", "volts": 3.7, "mah": 2500, "max_a": 10.0, "lithium": True},
    "lipo": {"name": "1S LiPo", "volts": 3.7, "mah": 1000, "max_a": 10.0, "lithium": True},
    "usb": {"name": "USB 5V", "volts": 5.0, "mah": 0, "max_a": 0.5},
    "power bank": {"name": "USB power bank", "volts": 5.0, "mah": 10000 * 3.7 / 5 * 0.85, "max_a": 2.0},
}

# running / stall current (A), voltage range
MOTORS = {
    "tt motor": {"name": "TT gear motor", "volts": (3, 6), "run": 0.2, "stall": 1.5},
    "130 motor": {"name": "130 hobby motor", "volts": (1.5, 6), "run": 0.4, "stall": 2.5},
    "n20": {"name": "N20 gear motor", "volts": (3, 12), "run": 0.1, "stall": 1.0},
    "dc motor": {"name": "small DC motor", "volts": (3, 6), "run": 0.4, "stall": 2.5},
    "sg90": {"name": "SG90 micro servo", "volts": (4.8, 6), "run": 0.25, "stall": 0.7, "servo": True},
    "mg996r": {"name": "MG996R servo", "volts": (4.8, 7.2), "run": 0.5, "stall": 2.5, "servo": True},
    "servo": {"name": "hobby servo", "volts": (4.8, 6), "run": 0.3, "stall": 1.0, "servo": True},
    "28byj": {"name": "28BYJ-48 stepper (with ULN2003 board)", "volts": (5, 5), "run": 0.24, "stall": 0.3, "stepper": True},
    "nema17": {"name": "NEMA 17 stepper", "volts": (12, 24), "run": 1.2, "stall": 1.5, "stepper": True},
    "fan": {"name": "small fan", "volts": (5, 12), "run": 0.15, "stall": 0.3},
}

BOARDS = {
    "arduino": {"name": "Arduino Uno/Nano", "logic": 5.0, "pin_ma": 20, "total_ma": 200, "five_volt_ma": 400,
                "pwm": "3, 5, 6, 9, 10, 11", "pins": "D2-D13, A0-A5"},
    "esp32": {"name": "ESP32", "logic": 3.3, "pin_ma": 12, "total_ma": 120, "five_volt_ma": 500,
              "pwm": "almost any output pin", "pins": "GPIO 13, 14, 16-19, 21-23, 25-27, 32, 33 (34-39 are input only)"},
    "pico": {"name": "Raspberry Pi Pico", "logic": 3.3, "pin_ma": 12, "total_ma": 50, "five_volt_ma": 300,
             "pwm": "any GPIO", "pins": "GP0-GP22"},
}


def standard_resistor(ohms: float, *, round_up: bool = True) -> float:
    if ohms <= 0:
        return 0.0
    decade = 10 ** math.floor(math.log10(ohms))
    for base in E12 + [10.0]:
        value = base * decade
        if (round_up and value >= ohms * 0.999) or (not round_up and value >= ohms):
            return round(value, 2)
    return round(10 * decade, 2)


def led_resistor(supply_v: float, color: str = "red", current_ma: float = 15.0) -> dict:
    vf = LED_VF.get(color.lower().strip(), 2.0)
    if supply_v <= vf:
        return {"ok": False, "text": f"{supply_v:g} V isn't enough for a {color} LED (it needs about {vf:g} V)."}
    exact = (supply_v - vf) / (current_ma / 1000.0)
    ohms = standard_resistor(exact)
    real_ma = (supply_v - vf) / ohms * 1000.0
    watts = (real_ma / 1000.0) ** 2 * ohms
    rating = "a normal 1/4 watt resistor is fine" if watts < 0.125 else ("use a 1/2 watt resistor" if watts < 0.25 else "use a 1 watt resistor")
    return {"ok": True, "ohms": ohms, "current_ma": real_ma, "watts": watts, "vf": vf,
            "text": f"Use a {_ohm_text(ohms)} resistor for a {color} LED on {supply_v:g} V: about {real_ma:.0f} mA, {rating}."}


def _ohm_text(ohms: float) -> str:
    if ohms >= 1_000_000:
        return f"{ohms / 1e6:g} megohm"
    if ohms >= 1000:
        return f"{ohms / 1000:g}k ohm"
    return f"{ohms:g} ohm"


def ohms_law(volts: float | None = None, amps: float | None = None, ohms: float | None = None) -> dict:
    """Give any two; returns all of V, I, R and P."""
    if volts is None and amps is not None and ohms is not None:
        volts = amps * ohms
    elif amps is None and volts is not None and ohms:
        amps = volts / ohms
    elif ohms is None and volts is not None and amps:
        ohms = volts / amps
    if volts is None or amps is None or ohms is None:
        return {}
    return {"volts": volts, "amps": amps, "ohms": ohms, "watts": volts * amps}


def wire_gauge(amps: float) -> int:
    for awg, limit in WIRE_AMPS:
        if limit >= amps:
            return awg
    return 8


def runtime_hours(capacity_mah: float, load_ma: float, usable: float = 0.8) -> float:
    return capacity_mah * usable / load_ma if load_ma > 0 else 0.0


def find(table: dict, text: str):
    text = text.lower()
    for key in sorted(table, key=len, reverse=True):
        if key in text:
            return key, table[key]
    return None, None


# ---------------------------------------------------------------- wiring plans

def detect(words: str) -> dict:
    """What electrical things a project mentions (part names + brief)."""
    text = " " + re.sub(r"[^a-z0-9 ]", " ", words.lower()) + " "
    found = {"motors": [], "battery": None, "board": None, "leds": [], "switch": False, "button": False}
    for key, spec in MOTORS.items():
        if f" {key} " in text or (key == "dc motor" and re.search(r"\bmotor\b", text) and not found["motors"]):
            if not any(m["name"] == spec["name"] for m in found["motors"]):
                found["motors"].append(spec)
    if not found["motors"] and re.search(r"\b(servo)\b", text):
        found["motors"].append(MOTORS["servo"])
    key, battery = find(BATTERIES, text)
    if battery:
        count = re.search(r"\b(\d)\s*(?:x\s*)?(?:aa|aaa)\b", text)
        battery = dict(battery)
        if count and battery["volts"] < 2:
            battery["cells"] = int(count.group(1))
        elif battery["volts"] < 2:
            battery["cells"] = 2
        battery["volts"] = battery["volts"] * battery.get("cells", 1)
        found["battery"] = battery
    elif re.search(r"\bbatter(y|ies)\b", text):
        found["battery"] = dict(BATTERIES["aa"], cells=2, volts=3.0, name="2 x AA alkaline")
    _, found["board"] = find(BOARDS, text)
    if re.search(r"\b(uno|nano)\b", text) and not found["board"]:
        found["board"] = BOARDS["arduino"]
    numbers = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
    for color in LED_VF:
        for match in re.finditer(rf"(?:\b(\d|a|an|one|two|three|four|five|six) )?\b{color} leds?\b", text):
            word = match.group(1) or "1"
            count = int(word) if word.isdigit() else numbers.get(word, 1)
            found["leds"].extend([color] * max(1, min(6, count)))
    if not found["leds"]:
        match = re.search(r"(?:\b(\d|two|three|four|five|six) )?\b(?:leds?|lights?)\b", text)
        if match:
            word = match.group(1) or "1"
            found["leds"].extend(["red"] * (int(word) if word.isdigit() else numbers.get(word, 1)))
    found["switch"] = bool(re.search(r"\b(switch|toggle)\b", text))
    found["button"] = bool(re.search(r"\b(button|push button|trigger)\b", text))
    found["any"] = bool(found["motors"] or found["leds"] or found["board"] or found["battery"])
    return found


def plan(words: str) -> dict:
    """A complete wiring plan for what the project mentions. Returns
    {"parts": [...], "steps": [...], "checks": [(ok, text)], "test": [...], "code": str, "summary": str}."""
    f = detect(words)
    parts, steps, checks, test, code = [], [], [], [], ""
    if not f["any"]:
        return {"parts": [], "steps": [], "checks": [], "test": [], "code": "", "summary": "No electrical parts in this project."}
    board, motors, leds = f["board"], f["motors"], f["leds"]
    servos = [m for m in motors if m.get("servo")]
    dc = [m for m in motors if not m.get("servo") and not m.get("stepper")]
    steppers = [m for m in motors if m.get("stepper")]
    battery = f["battery"]
    if battery is None:
        if servos or dc:
            battery = dict(BATTERIES["aa nimh"], cells=4, volts=4.8, name="4 x AA NiMH pack")
        else:
            battery = dict(BATTERIES["usb"])
    parts.append(f"Power: {battery['name']}" + (f" ({battery.get('cells')} cells, {battery['volts']:g} V)" if battery.get("cells") else f" ({battery['volts']:g} V)"))
    stall = sum(m["stall"] for m in dc + servos + steppers)
    run = sum(m["run"] for m in dc + servos + steppers) + 0.02 * len(leds) + (0.08 if board else 0.0)
    if f["switch"] or not board:
        parts.append(f"On/off switch rated {max(1.0, math.ceil(stall * 1.25)):g} A or more")
    gauge = wire_gauge(max(stall, run))
    parts.append(f"Hookup wire: {gauge} AWG or thicker for the power lines, 26-22 AWG for signals")
    n = 1

    def step(text: str) -> None:
        nonlocal n
        steps.append(f"{n}. {text}")
        n += 1

    step("Unplug or remove all batteries before wiring anything.")
    if board:
        parts.append(board["name"])
        step(f"Power the {board['name']} from USB for now (later from its own supply).")
    if dc and not board:
        m = dc[0]
        step(f"Battery + (red) to one side of the switch.")
        step(f"Other side of the switch to motor terminal A ({m['name']}).")
        step("Motor terminal B to battery - (black). Swap A and B to reverse the direction.")
        step("Optional but good: a 0.1 uF ceramic capacitor soldered across the motor terminals (less electrical noise).")
    elif dc and board:
        small = all(m["stall"] <= 1.2 for m in dc)
        if small and len(dc) <= 2:
            parts.append("Motor driver: TB6612FNG (or DRV8833) board (runs 2 motors up to ~1.2 A, both directions)")
            step("Driver VM to battery +, driver GND to battery - AND to the board's GND (shared ground).")
            step(f"Driver VCC to the board's {'5V' if board['logic'] == 5 else '3.3V'} pin; driver STBY to the same pin (keeps it awake).")
            step("Motor 1 to driver A01 and A02" + ("; motor 2 to B01 and B02." if len(dc) > 1 else "."))
            pin_pwm, pin_a, pin_b = ("9", "8", "7") if board["logic"] == 5 else ("25", "26", "27")
            step(f"Driver PWMA to pin {pin_pwm} (speed), AIN1 to pin {pin_a}, AIN2 to pin {pin_b} (direction).")
            code = _code_driver(board, pin_pwm, pin_a, pin_b)
        else:
            parts.append("Logic-level MOSFET (IRLZ44N) + 1N5819 diode + 220 ohm and 10k ohm resistors (per motor)")
            step("Battery + to motor terminal A. Motor terminal B to the MOSFET drain (middle leg).")
            step("MOSFET source (right leg) to battery - and to the board's GND (shared ground).")
            step("Board output pin to a 220 ohm resistor, then to the MOSFET gate (left leg). A 10k resistor from gate to GND keeps it off at power-up.")
            step("Diode across the motor: striped end to battery +, other end to the drain. It stops the motor's voltage spike killing the MOSFET.")
            code = _code_mosfet(board)
        checks.append((True, "Motor power doesn't come through the board's pins (it would burn them)."))
    if servos:
        s_total = sum(s["stall"] for s in servos)
        parts.append(f"{len(servos)} x {servos[0]['name']} + a 470-1000 uF capacitor across the servo supply")
        step("Servo red wire to a 5-6 V supply that can give "
             f"{max(1.0, math.ceil(s_total)):g} A (4 x AA NiMH or a 5V 2A adapter); never the board's 5V pin for more than one small servo.")
        step("Servo brown/black wire to that supply's - AND to the board's GND (shared ground).")
        step(f"Servo orange/yellow (signal) wire to pin {'9' if not board or board['logic'] == 5 else '18'}.")
        step("Capacitor across the servo supply: long leg (+) to +, striped side to -.")
        if board:
            code = code or _code_servo(board)
    if steppers:
        st = steppers[0]
        if "28BYJ" in st["name"]:
            parts.append("ULN2003 driver board (usually comes with the 28BYJ-48)")
            step("Stepper plug into the ULN2003 board. Board + to 5 V, - to GND (shared with the controller).")
            step("ULN2003 IN1-IN4 to four output pins (8, 9, 10, 11 on an Arduino).")
        else:
            parts.append("A4988 or TMC2209 stepper driver + 100 uF capacitor + 12 V 2 A supply")
            step("Driver VMOT to 12 V +, GND to 12 V - (100 uF capacitor across them, right at the driver).")
            step("Motor coil pairs to 1A/1B and 2A/2B (find pairs with a multimeter: low resistance = same coil).")
            step("STEP and DIR to two output pins; set the driver's current limit before running.")
    for i, color in enumerate(leds[:4]):
        supply = board["logic"] if board else battery["volts"]
        r = led_resistor(supply, color)
        if r["ok"]:
            parts.append(f"{color} LED + {_ohm_text(r['ohms'])} resistor")
            source = f"board pin {13 - i if not board or board['logic'] == 5 else 2 + i}" if board else "battery + (after the switch)"
            step(f"{source} to the {_ohm_text(r['ohms'])} resistor, then to the LED's LONG leg (+). LED short leg (-, flat side) to GND.")
    if f["button"] and board:
        parts.append("Push button")
        step("Push button: one leg to pin 2, the other leg to GND (the code turns on the pin's built-in pull-up).")
    # checks
    if battery.get("lithium"):
        checks.append((False, "Lithium cells need a protection board (BMS) and a proper charger (TP4056 for one cell). Never short them."))
    if dc + servos and battery["volts"] < min(m["volts"][0] for m in dc + servos):
        checks.append((False, f"{battery['volts']:g} V is below what the motor needs; use more cells."))
    if dc + servos and battery["volts"] > max(m["volts"][1] for m in dc + servos) + 0.5:
        checks.append((False, f"{battery['volts']:g} V is more than the motors are made for; they'll overheat. Use fewer cells."))
    if stall > battery.get("max_a", 1) and battery["name"] != "USB 5V":
        checks.append((False, f"At stall the motors can pull {stall:.1f} A; a {battery['name']} can only give about {battery['max_a']:g} A. Use NiMH or lithium."))
    if battery.get("mah"):
        hours = runtime_hours(battery["mah"], run * 1000)
        checks.append((True, f"Runs about {hours:.1f} hours of continuous use at roughly {run * 1000:.0f} mA."))
    if board and battery["name"] == "USB 5V" and (dc or servos):
        checks.append((False, "USB alone can't power motors safely; give the motors their own battery."))
    if board and board["logic"] == 3.3:
        checks.append((True, "ESP32/Pico pins are 3.3 V: never connect a 5 V signal straight into them."))
    checks.append((True, f"Power wires {gauge} AWG or thicker; that's enough for {dict(WIRE_AMPS).get(gauge, 30):g} A."))
    if dc or servos:
        fuse = max(0.5, round(stall * 1.25 * 2) / 2)
        checks.append((True, f"A {fuse:g} A fuse in the battery + wire protects the wires if something shorts."))
    test.extend([
        "Before connecting the battery: check with a multimeter (beep mode) that + and - aren't touching anywhere.",
        "Measure the battery voltage; it should match what's planned.",
        "First power-on: keep a hand near the switch. If anything gets hot, smells, or the board resets, switch off.",
        "Test each part on its own (one LED, one motor) before running everything together.",
    ])
    summary = f"{len(steps) - 1} wiring steps, {len(parts)} parts" + (f", powered by {battery['name']}" if battery else "")
    return {"parts": parts, "steps": steps, "checks": checks, "test": test, "code": code, "summary": summary,
            "stall_a": stall, "run_a": run}


def _code_mosfet(board: dict) -> str:
    pin = "9" if board["logic"] == 5 else "25"
    return f"""// Motor speed with a MOSFET (pin {pin})
const int MOTOR = {pin};
void setup() {{ pinMode(MOTOR, OUTPUT); }}
void loop() {{
  analogWrite(MOTOR, 180);   // 0 = off, 255 = full speed
  delay(2000);
  analogWrite(MOTOR, 0);
  delay(1000);
}}"""


def _code_driver(board: dict, pwm: str, a: str, b: str) -> str:
    return f"""// One motor on a TB6612FNG driver
const int PWMA = {pwm}, AIN1 = {a}, AIN2 = {b};
void setup() {{ pinMode(PWMA, OUTPUT); pinMode(AIN1, OUTPUT); pinMode(AIN2, OUTPUT); }}
void drive(int speed) {{            // -255 (back) .. 255 (forward)
  digitalWrite(AIN1, speed > 0); digitalWrite(AIN2, speed < 0);
  analogWrite(PWMA, abs(speed));
}}
void loop() {{ drive(200); delay(2000); drive(-200); delay(2000); drive(0); delay(1000); }}"""


def _code_servo(board: dict) -> str:
    pin = "9" if board["logic"] == 5 else "18"
    lib = "#include <Servo.h>" if board["logic"] == 5 else "#include <ESP32Servo.h>"
    return f"""{lib}
Servo arm;
void setup() {{ arm.attach({pin}); }}
void loop() {{
  arm.write(0);   delay(800);   // angle 0..180
  arm.write(90);  delay(800);
}}"""
