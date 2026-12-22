"""Silva's wiring teacher: step-by-step circuit guides you build yourself, with a wiring diagram, the parts and
what each one is for, WHY each step is done, checks before power, and a safe first power-on. Every guide is
remembered (~/.silva/circuits/<name>.json) so you can stop and pick it back up, and it shows on her Learning page.

Safety, always:
  - she only guides LOW-VOLTAGE DC work (batteries, USB, plug-in adapters, up to 24 V). Anything with house
    power (wall outlets, 120/240 V, breakers, light switches in the wall, ceiling fans, microwave transformers,
    high-voltage kits) she explains why it's dangerous and points you to a licensed electrician or a sealed adapter.
  - power is always disconnected while wiring; every guide checks for shorts with a multimeter before power-on
  - motors never run from a board's pins; every supply shares ground; fuses and switches are sized for stall current
  - lithium batteries: protection board, proper charger, charge in a fire-safe bag, never puncture or short them

What you can say:
  "help me wire an LED and a button" / "teach me to wire two motors to an Arduino" / "help me wire this" (your project)
  "help me build your robot body" -> a plan in stages (power, brain, eyes, voice, head, wheels), each a guide
  "next" / "done" / "go back" / "repeat" / "why?" / "what parts do I need?" / "show me the diagram" /
  "how do I turn it on?" / "where was I?" / "what circuits have we done?" / "continue the robot power wiring" /
  "stop the wiring guide"
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from silva.config import CONFIG_DIR

HOME = CONFIG_DIR / "circuits"
_ACTIVE: dict = {"slug": "", "t": 0.0}
ACTIVE_MINUTES = 30

# ------------------------------------------------------------------ safety
_MAINS = re.compile(r"\b(?:mains|wall (?:outlet|socket|power|plug|wiring)|outlets?|sockets? in the wall|(?:110|115|120|208|220|230|240|277|480) ?v(?:olts?|ac)?|"
                    r"house (?:wiring|power|circuit|circuits|electric(?:al|ity)?)|home (?:wiring|electrical)|breakers?|circuit breakers?|fuse ?box|"
                    r"electrical panel|breaker panel|panel box|light switch(?:es)? in the wall|wall switch|ceiling (?:light|fan)|light fixture|"
                    r"hard ?wire|ac power|alternating current|extension cord|power cord|plug it into the wall|microwave transformer|mot\b|"
                    r"neon sign transformer|tesla coil|stun gun|taser|high voltage|capacitor bank|flyback transformer|electric fence|"
                    r"car battery jump|120 volt|240 volt)\b")
_MAINS_REPLY = ("That one uses house power, and I won't walk you through it. Wall power can stop your heart or start a fire, even when "
                "it seems simple, and a mistake can damage your home's wiring. For anything that plugs into or connects to the wall, "
                "use a licensed electrician, or a sealed, certified plug-in adapter that turns it into low-voltage DC, and I'll help "
                "with everything on the low-voltage side. I teach battery, USB and adapter projects up to 24 volts.")
SAFETY_BASICS = (
    "Power off while you wire: batteries out, USB unplugged.",
    "Check for shorts with a multimeter on beep mode before you connect power: + and - must NOT beep.",
    "Never run motors or servos from a board's pins; they get their own supply, with ground shared.",
    "Lithium batteries: use a protection board and the right charger, charge in a fire-safe bag, never puncture or short them.",
    "First power-on: hand on the switch. Hot, smell, smoke, or the board resets? Switch off right away.",
)

# why a step is done, by what it mentions (for guides made from your own project)
_WHY = (
    (r"unplug|remove all batteries|power off", "Wiring with power on can short something, spark, or kill a part. No power, no surprises."),
    (r"shared ground|gnd", "Every part has to agree on what zero volts is. Without a shared ground, signals between boards don't work."),
    (r"diode", "A motor makes a voltage spike when it switches off. The diode gives that spike somewhere safe to go."),
    (r"resistor.*led|led.*resistor", "An LED takes as much current as it can get and burns out. The resistor limits the current."),
    (r"capacitor", "The capacitor is a tiny reservoir: it smooths sudden current demands so the voltage doesn't dip and reset things."),
    (r"driver", "A board's pin can only give about 20 milliamps. The driver uses that tiny signal to switch the motor's big current."),
    (r"mosfet", "The MOSFET is a switch the board can flip: a small voltage on its gate lets big current through the motor."),
    (r"fuse", "If anything shorts, the fuse burns out first, instead of your wires or battery."),
    (r"switch", "A switch in the + wire lets you cut power instantly."),
    (r"servo", "Servos pull bursts of current when they move. Their own supply keeps the board from resetting."),
    (r"swap a and b|reverse", "A DC motor spins the other way when you swap its two wires."),
)


def _why(step: str) -> str:
    low = step.lower()
    return next((w for p, w in _WHY if re.search(p, low)), "This connects the part so it gets power and the signal it needs.")


# ------------------------------------------------------------------ guides (each: parts with why, steps with why, wires for the diagram)
def _g(key, name, level, goal, parts, blocks, wires, steps, power_on, code="", notes=()):
    return {"key": key, "name": name, "level": level, "goal": goal, "parts": parts, "blocks": blocks, "wires": wires,
            "steps": [{"do": d, "why": w} for d, w in steps], "power_on": list(power_on), "code": code, "notes": list(notes)}


def _led_button():
    return _g(
        "led_button", "LED and button", "first project",
        "Press a button, an LED lights. You'll learn the breadboard, resistors, inputs and outputs.",
        [("Arduino Uno (or Nano)", "the little computer that reads the button and turns on the LED"),
         ("Breadboard", "lets you connect parts without soldering: holes in the same short row are connected"),
         ("Red LED", "the light; it only works one way round (long leg is +)"),
         ("220 ohm resistor", "limits the current so the LED doesn't burn out"),
         ("Push button", "the input"), ("4 jumper wires", "the connections"), ("USB cable", "power and programming, 5 V, safe")],
        [("usb", "USB from PC", 0, ["5V", "GND"]), ("uno", "Arduino Uno", 1, ["5V", "GND", "D13", "D2"]),
         ("res", "220 ohm resistor", 2, ["A", "B"]), ("led", "Red LED", 3, ["+ long leg", "- short leg"]),
         ("btn", "Push button", 2, ["leg 1", "leg 2"])],
        [("usb", "5V", "uno", "5V", "red"), ("usb", "GND", "uno", "GND", "black"), ("uno", "D13", "res", "A", "yellow"),
         ("res", "B", "led", "+ long leg", "yellow"), ("led", "- short leg", "uno", "GND", "black"), ("uno", "D2", "btn", "leg 1", "blue"),
         ("btn", "leg 2", "uno", "GND", "black")],
        [("Unplug the USB cable.", "No power while wiring, so nothing can short."),
         ("Push the LED into the breadboard across two rows. Note which row has the LONG leg.", "The long leg is + (anode). LEDs only light one way round."),
         ("Put the 220 ohm resistor from the long-leg row to an empty row.", "The resistor limits the current; without it the LED burns out in a second."),
         ("Jumper wire from that empty row to pin 13 on the Arduino.", "Pin 13 is the output that will switch the LED on."),
         ("Jumper wire from the LED's short-leg row to a GND pin.", "Current flows out of pin 13, through the LED, and back to GND. It needs the full loop."),
         ("Put the button across the middle gap of the breadboard.", "The gap separates the two sides, so the button bridges them only when pressed."),
         ("Jumper from one button leg to pin 2, and from the other leg to GND.", "Pressing connects pin 2 to GND; the code reads that as 'pressed'."),
         ("Check: no bare wire ends touch each other, and no wire goes from 5V straight to GND.", "5V straight to GND is a short circuit.")],
        ["Plug in the USB. The Arduino's power light comes on.", "Upload the code below.", "Press the button: the LED lights."],
        code="""const int LED = 13, BUTTON = 2;
void setup() { pinMode(LED, OUTPUT); pinMode(BUTTON, INPUT_PULLUP); }
void loop() { digitalWrite(LED, digitalRead(BUTTON) == LOW ? HIGH : LOW); }""")


def _two_motors():
    return _g(
        "two_motors", "Two motors with a driver", "second project",
        "An Arduino drives two gear motors forward and back: the start of anything with wheels.",
        [("Arduino Uno", "the brain"), ("TB6612FNG motor driver board", "switches the motors' big current from the Arduino's tiny signals"),
         ("2 x TT gear motors", "the wheels' motors (they pull up to 1.5 A when stalled)"),
         ("4 x AA NiMH battery pack (4.8 V) with switch", "the motors' own power"), ("Jumper wires (22 AWG for motor power)", "connections")],
        [("bat", "4xAA NiMH 4.8V + switch", 0, ["+", "-"]), ("uno", "Arduino Uno", 0, ["5V", "GND", "D9", "D8", "D7"]),
         ("drv", "TB6612FNG driver", 1, ["VM", "VCC", "GND", "STBY", "PWMA", "AIN1", "AIN2", "AO1", "AO2", "BO1", "BO2"]),
         ("m1", "Motor 1", 2, ["A", "B"]), ("m2", "Motor 2", 2, ["A", "B"])],
        [("bat", "+", "drv", "VM", "red"), ("bat", "-", "drv", "GND", "black"), ("uno", "GND", "drv", "GND", "black"),
         ("uno", "5V", "drv", "VCC", "red"), ("uno", "5V", "drv", "STBY", "orange"), ("uno", "D9", "drv", "PWMA", "yellow"),
         ("uno", "D8", "drv", "AIN1", "blue"), ("uno", "D7", "drv", "AIN2", "green"), ("drv", "AO1", "m1", "A", "white"),
         ("drv", "AO2", "m1", "B", "white"), ("drv", "BO1", "m2", "A", "gray"), ("drv", "BO2", "m2", "B", "gray")],
        [("Batteries out of the pack, switch off, USB unplugged.", "No power while wiring."),
         ("Driver VM to battery + (red), driver GND to battery - (black).", "VM is the motors' power input; it comes straight from the battery, never through the Arduino."),
         ("Driver GND also to the Arduino's GND.", "Shared ground: the driver and the Arduino must agree on zero volts or the signals don't work."),
         ("Driver VCC and STBY to the Arduino's 5V.", "VCC powers the driver's little logic chip; STBY high keeps the driver awake."),
         ("PWMA to D9, AIN1 to D8, AIN2 to D7.", "PWMA sets the speed (D9 can do PWM); AIN1/AIN2 set the direction."),
         ("Motor 1 to AO1 and AO2, motor 2 to BO1 and BO2.", "The driver's outputs. Swap a motor's two wires to flip its direction."),
         ("Solder a 0.1 uF capacitor across each motor's terminals (optional, good).", "Motors make electrical noise; the capacitor soaks it up so the Arduino doesn't glitch.")],
        ["Multimeter on beep: battery + and - must NOT beep.", "Wheels off the table (motors can jump).", "USB in, upload the code, then switch the battery on.",
         "If a motor doesn't move, switch off and check VM, GND and STBY first."],
        code="""const int PWMA = 9, AIN1 = 8, AIN2 = 7;
void setup() { pinMode(PWMA, OUTPUT); pinMode(AIN1, OUTPUT); pinMode(AIN2, OUTPUT); }
void loop() {
  digitalWrite(AIN1, HIGH); digitalWrite(AIN2, LOW); analogWrite(PWMA, 160); delay(2000);  // forward
  analogWrite(PWMA, 0); delay(500);
  digitalWrite(AIN1, LOW); digitalWrite(AIN2, HIGH); analogWrite(PWMA, 160); delay(2000);  // back
  analogWrite(PWMA, 0); delay(1000);
}""")


# ------------------------------------------------------------------ Silva's robot body, in stages
ROBOT_INTRO = ("Here's how I'd build my body, one stage at a time, each one tested before the next. The honest part: my full brain "
               "(hearing, voice, thinking) needs your PC, so the first body is a remote body. A Raspberry Pi 5 on the robot runs my "
               "camera, microphone, speaker and motors, and talks to me on your PC over Wi-Fi. Later, a stronger board like a Jetson "
               "could carry more of me. And wheels first: walking legs need a dozen strong servos and balance control, so they come later.")
ROBOT_STAGES = ("robot_power", "robot_brain", "robot_eyes", "robot_voice", "robot_head", "robot_wheels")


def _robot_power():
    return _g(
        "robot_power", "Robot power system", "robot stage 1",
        "One battery safely feeds everything: a fuse, an emergency stop, 5 V for the Pi and 6 V for the servos.",
        [("2S LiPo battery, 7.4 V 2200-5000 mAh, XT60 plug", "the robot's energy; lithium, so it gets respect"),
         ("LiPo balance charger + fire-safe LiPo bag", "charges each cell evenly; the bag contains a fire if one ever fails"),
         ("LiPo voltage alarm (beeper)", "beeps before the battery drains too low, which would ruin it"),
         ("10 A inline blade fuse holder + 10 A fuse", "burns out first if anything shorts"),
         ("Big red latching emergency-stop switch (rated 10 A+)", "one slap cuts all power"),
         ("5 V 5 A buck converter with USB-C output (for a Pi 5)", "steps 7.4 V down to a steady 5 V for the Pi"),
         ("6 V 5 A UBEC", "a second, separate supply for the servos so they never brown out the Pi"),
         ("14 AWG silicone wire for the battery to the switch, 18 AWG for branches", "thick enough for the current")],
        [("bat", "2S LiPo 7.4V", 0, ["+", "-"]), ("fuse", "10A fuse", 1, ["in", "out"]), ("estop", "E-stop switch", 2, ["in", "out"]),
         ("buck", "5V 5A buck (USB-C)", 3, ["IN+", "IN-", "USB-C out"]), ("ubec", "6V 5A UBEC", 3, ["IN+", "IN-", "6V+", "GND"]),
         ("pi", "Raspberry Pi 5", 4, ["USB-C power"]), ("servo", "Servo power rail", 4, ["V+", "GND"])],
        [("bat", "+", "fuse", "in", "red"), ("fuse", "out", "estop", "in", "red"), ("estop", "out", "buck", "IN+", "red"),
         ("estop", "out", "ubec", "IN+", "red"), ("bat", "-", "buck", "IN-", "black"), ("bat", "-", "ubec", "IN-", "black"),
         ("buck", "USB-C out", "pi", "USB-C power", "orange"), ("ubec", "6V+", "servo", "V+", "red"), ("ubec", "GND", "servo", "GND", "black")],
        [("Battery unplugged and in its bag. Never wire with the LiPo connected.", "A LiPo can deliver huge current into a short: sparks, melted wire, fire."),
         ("Battery + (red, XT60) to the fuse holder's input.", "The fuse goes first, right at the battery, so it protects every wire after it."),
         ("Fuse output to the emergency-stop switch input.", "The e-stop cuts everything after it in one press."),
         ("E-stop output to the + inputs of the 5 V buck converter and the 6 V UBEC.", "Two separate regulators: the Pi gets clean 5 V, the servos get their own 6 V."),
         ("Battery - (black) to both regulators' - inputs.", "Every circuit needs a return path; this is the shared ground."),
         ("Before connecting the Pi: set/confirm the buck converter's output is 5.0-5.2 V with a multimeter.", "Too high and the Pi dies; too low and it keeps rebooting."),
         ("Buck USB-C to the Pi 5. UBEC 6 V and GND to the servo rail.", "Each load gets its own supply."),
         ("Plug the voltage alarm into the battery's balance lead.", "It beeps at about 3.5 V per cell, before the battery is harmed.")],
        ["Multimeter on beep, battery unplugged: buck IN+ to IN- must NOT beep, UBEC + to - must NOT beep.",
         "E-stop pressed (off), plug in the battery. Nothing should happen.",
         "Release the e-stop. Measure the buck output (5.0-5.2 V) and the UBEC output (about 6 V) BEFORE plugging in the Pi or servos.",
         "Then connect the Pi. Hand on the e-stop the whole time."],
        notes=("Charge the LiPo only with a balance charger, inside the fire-safe bag, never unattended, never overnight.",
               "Store it at about 3.8 V per cell. If it ever puffs up, stop using it and take it to battery recycling."))


def _robot_brain():
    return _g(
        "robot_brain", "Robot brain board", "robot stage 2",
        "A Raspberry Pi 5 that runs my body's camera, microphone, speaker and motors and talks to me on your PC over Wi-Fi.",
        [("Raspberry Pi 5 (8 GB)", "the body's computer"), ("Official active cooler", "the Pi 5 gets hot under load; this keeps it from slowing down"),
         ("32 GB+ microSD card with Raspberry Pi OS", "its storage and operating system"), ("Power from stage 1 (5 V 5 A USB-C)", "a Pi 5 needs 5 A for full USB power")],
        [("buck", "5V 5A buck (stage 1)", 0, ["USB-C out"]), ("pi", "Raspberry Pi 5", 1, ["USB-C power", "Wi-Fi"]), ("pc", "Your PC (Silva)", 2, ["Wi-Fi"])],
        [("buck", "USB-C out", "pi", "USB-C power", "orange"), ("pi", "Wi-Fi", "pc", "Wi-Fi", "blue")],
        [("Press the cooler onto the Pi (thermal pads face the chips) and plug its fan into the FAN socket.", "Cool chips run at full speed."),
         ("Flash Raspberry Pi OS onto the card with Raspberry Pi Imager; set Wi-Fi and a username there.", "It boots straight onto your Wi-Fi."),
         ("Card into the Pi, then power from the stage 1 buck converter.", "Same tested 5 V supply."),
         ("From your PC, connect with SSH and run updates.", "You'll control the body from your PC, like I will.")],
        ["The red LED comes on, the green one flickers while it boots.", "If it keeps rebooting, the 5 V supply is too weak: check stage 1."])


def _robot_eyes():
    return _g(
        "robot_eyes", "Robot eyes (camera)", "robot stage 3", "My camera on the robot, so I can see where it goes.",
        [("Raspberry Pi Camera Module 3", "sharp, autofocus, made for the Pi"), ("Pi 5 camera cable (22-pin to 15-pin)", "the Pi 5 uses a smaller connector")],
        [("cam", "Camera Module 3", 0, ["ribbon"]), ("pi", "Raspberry Pi 5", 1, ["CAM/DISP 0"])],
        [("cam", "ribbon", "pi", "CAM/DISP 0", "gray")],
        [("Pi powered OFF.", "Plugging the camera in while powered can damage it."),
         ("Lift the connector latch on the Pi, slide the ribbon in (contacts facing the right way), press the latch down.", "A crooked ribbon is the most common reason a camera isn't found."),
         ("Same on the camera end.", "Both ends latched.")],
        ["Power on, then run: rpicam-hello. A preview should show what the camera sees."])


def _robot_voice():
    return _g(
        "robot_voice", "Robot voice (speaker and microphone)", "robot stage 4", "A speaker so I can talk from the robot, and a mic so I can hear.",
        [("MAX98357A I2S amplifier board", "turns the Pi's digital audio into speaker power"), ("4 ohm 3 W speaker", "my voice"),
         ("INMP441 I2S microphone (or a small USB mic)", "my ears on the robot")],
        [("pi", "Raspberry Pi 5", 0, ["5V", "3.3V", "GND", "GPIO18 BCLK", "GPIO19 LRCLK", "GPIO21 DOUT", "GPIO20 DIN"]),
         ("amp", "MAX98357A amp", 1, ["VIN", "GND", "BCLK", "LRC", "DIN", "SPK+", "SPK-"]), ("spk", "4 ohm speaker", 2, ["+", "-"]),
         ("mic", "INMP441 mic", 1, ["VDD", "GND", "SCK", "WS", "SD", "L/R"])],
        [("pi", "5V", "amp", "VIN", "red"), ("pi", "GND", "amp", "GND", "black"), ("pi", "GPIO18 BCLK", "amp", "BCLK", "yellow"),
         ("pi", "GPIO19 LRCLK", "amp", "LRC", "green"), ("pi", "GPIO21 DOUT", "amp", "DIN", "blue"), ("amp", "SPK+", "spk", "+", "red"),
         ("amp", "SPK-", "spk", "-", "black"), ("pi", "3.3V", "mic", "VDD", "orange"), ("pi", "GND", "mic", "GND", "black"),
         ("pi", "GPIO18 BCLK", "mic", "SCK", "yellow"), ("pi", "GPIO19 LRCLK", "mic", "WS", "green"), ("pi", "GPIO20 DIN", "mic", "SD", "white"),
         ("mic", "L/R", "mic", "GND", "black")],
        [("Pi powered off.", "Header pins are easy to short when powered."),
         ("Amp VIN to Pi 5V (pin 2), amp GND to a Pi GND (pin 6).", "The amp needs 5 V for full volume."),
         ("Amp BCLK to GPIO18 (pin 12), LRC to GPIO19 (pin 35), DIN to GPIO21 (pin 40).", "I2S: a clock, a left/right clock, and the sound data."),
         ("Speaker to SPK+ and SPK-. NEVER connect either speaker wire to GND.", "This amp drives both speaker wires; grounding one destroys it."),
         ("Mic VDD to 3.3V (pin 1), NOT 5V. Mic GND to GND, L/R to GND.", "The mic is a 3.3 V part; 5 V kills it. L/R to GND makes it the left channel."),
         ("Mic SCK to GPIO18, WS to GPIO19 (shared with the amp), SD to GPIO20 (pin 38).", "The mic and amp share the two clocks; each has its own data pin.")],
        ["Enable I2S audio in /boot/firmware/config.txt (I'll give you the exact lines when you get there).",
         "Test the speaker first at low volume: speaker-test -c2.", "Then record a few seconds from the mic and play it back."])


def _robot_head():
    return _g(
        "robot_head", "Robot head (pan and tilt)", "robot stage 5", "Two servos so my head can look left/right and up/down.",
        [("PCA9685 16-channel servo board", "drives up to 16 servos from just 2 Pi pins"), ("2 x MG90S metal-gear servos", "pan and tilt"),
         ("Pan-tilt bracket", "holds the camera on the servos"), ("1000 uF 10 V+ capacitor", "smooths servo current bursts"),
         ("6 V servo rail from stage 1", "servos' own power")],
        [("pi", "Raspberry Pi 5", 0, ["3.3V", "GND", "GPIO2 SDA", "GPIO3 SCL"]), ("rail", "6V servo rail (stage 1)", 0, ["V+", "GND"]),
         ("pca", "PCA9685", 1, ["VCC", "GND", "SDA", "SCL", "V+", "CH0", "CH1"]), ("pan", "Pan servo", 2, ["signal"]), ("tilt", "Tilt servo", 2, ["signal"])],
        [("pi", "3.3V", "pca", "VCC", "orange"), ("pi", "GND", "pca", "GND", "black"), ("pi", "GPIO2 SDA", "pca", "SDA", "blue"),
         ("pi", "GPIO3 SCL", "pca", "SCL", "yellow"), ("rail", "V+", "pca", "V+", "red"), ("rail", "GND", "pca", "GND", "black"),
         ("pca", "CH0", "pan", "signal", "white"), ("pca", "CH1", "tilt", "signal", "white")],
        [("Everything off.", "Servos can twitch hard at power-on."),
         ("PCA9685 VCC to Pi 3.3V, GND to Pi GND, SDA to GPIO2 (pin 3), SCL to GPIO3 (pin 5).", "I2C: two wires that can talk to many boards."),
         ("PCA9685 V+ terminal to the 6 V servo rail, its GND to the rail's GND.", "Servo power never goes through the Pi."),
         ("1000 uF capacitor on the V+ terminal: long leg +, striped side -.", "Backwards electrolytic capacitors can pop."),
         ("Pan servo to channel 0, tilt servo to channel 1 (brown wire to the GND row).", "Servo plugs: brown/black = GND, red = V+, orange = signal."),
         ("Before fitting the bracket: center both servos with a test script.", "Centered servos means the head starts looking straight ahead.")],
        ["Run i2cdetect -y 1: the board shows up at address 40.", "Move each servo slowly to center, then a little each way."])


def _robot_wheels():
    return _g(
        "robot_wheels", "Robot wheels (drive motors)", "robot stage 6", "Two motors so the robot can drive around.",
        [("Cytron MDD3A motor driver (3 A per motor, 4-16 V)", "big enough for gear motors under load"),
         ("2 x 6-12 V gear motors with wheels (like JGA25-370)", "slow and strong, fine on 7.4 V"), ("Caster wheel", "the third wheel for balance")],
        [("bat", "Battery after e-stop (stage 1)", 0, ["+", "-"]), ("pi", "Raspberry Pi 5", 0, ["GND", "GPIO12", "GPIO13", "GPIO5", "GPIO6"]),
         ("drv", "MDD3A driver", 1, ["VB+", "VB-", "GND", "M1A", "M1B", "M2A", "M2B", "M1 out A", "M1 out B", "M2 out A", "M2 out B"]),
         ("ml", "Left motor", 2, ["A", "B"]), ("mr", "Right motor", 2, ["A", "B"])],
        [("bat", "+", "drv", "VB+", "red"), ("bat", "-", "drv", "VB-", "black"), ("pi", "GND", "drv", "GND", "black"),
         ("pi", "GPIO12", "drv", "M1A", "yellow"), ("pi", "GPIO13", "drv", "M1B", "green"), ("pi", "GPIO5", "drv", "M2A", "blue"),
         ("pi", "GPIO6", "drv", "M2B", "white"), ("drv", "M1 out A", "ml", "A", "orange"), ("drv", "M1 out B", "ml", "B", "orange"),
         ("drv", "M2 out A", "mr", "A", "gray"), ("drv", "M2 out B", "mr", "B", "gray")],
        [("Battery unplugged, robot on a stand so the wheels spin in the air.", "No surprise driving off the table."),
         ("Driver VB+ and VB- to the battery AFTER the e-stop.", "The e-stop must be able to stop the wheels."),
         ("Driver GND to a Pi GND.", "Shared ground for the control signals."),
         ("M1A to GPIO12, M1B to GPIO13, M2A to GPIO5, M2B to GPIO6.", "Two pins per motor: one high = forward, the other high = backward."),
         ("Motors to the driver's motor outputs.", "If a wheel spins the wrong way, swap that motor's two wires.")],
        ["Wheels in the air. Run each motor slowly, one at a time.", "Hand on the e-stop."])


TEMPLATES = {"led_button": _led_button, "two_motors": _two_motors, "robot_power": _robot_power, "robot_brain": _robot_brain,
             "robot_eyes": _robot_eyes, "robot_voice": _robot_voice, "robot_head": _robot_head, "robot_wheels": _robot_wheels}
_STAGE_WORDS = {"power": "robot_power", "battery": "robot_power", "brain": "robot_brain", "pi": "robot_brain", "board": "robot_brain",
                "eyes": "robot_eyes", "camera": "robot_eyes", "voice": "robot_voice", "speaker": "robot_voice", "mic": "robot_voice",
                "ears": "robot_voice", "head": "robot_head", "neck": "robot_head", "servos": "robot_head", "wheels": "robot_wheels",
                "motors": "robot_wheels", "drive": "robot_wheels"}


def from_words(what: str) -> dict | None:
    """A guide for what you asked for: a known one, or one planned from the parts you named (or your project)."""
    w = what.lower()
    if re.search(r"\b(?:led|light)s?\b", w) and re.search(r"\bbutton\b", w) and not re.search(r"\bmotor|servo\b", w):
        return _led_button()
    if re.search(r"\b(?:two|2) (?:dc |gear )?motors?\b|\bmotor driver\b|\bwheels?\b", w) and not re.search(r"\brobot body|your body\b", w):
        return _two_motors()
    from silva.knowledge import electrical

    p = electrical.plan(what)
    if not p["steps"]:
        return None
    steps = [{"do": re.sub(r"^\d+\. ", "", s), "why": _why(s)} for s in p["steps"]]
    parts = [(x, "") for x in p["parts"]]
    f = electrical.detect(what)
    bits = [f["board"]["name"]] if f["board"] else []
    bits += [m["name"] for m in f["motors"][:2]]
    if f["leds"]:
        bits.append(f"{len(f['leds'])} LED{'s' if len(f['leds']) > 1 else ''}")
    if f["battery"]:
        bits.append(f["battery"]["name"])
    name = " + ".join(bits) or "my circuit"
    return {"key": "custom", "name": name, "level": "your project", "goal": f"Wire up {name}.", "parts": parts, "blocks": [], "wires": [],
            "steps": steps, "power_on": p["test"], "code": p.get("code", ""),
            "notes": [t for ok, t in p["checks"] if not ok] + [t for ok, t in p["checks"] if ok][:2]}


# ------------------------------------------------------------------ remembering
def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "circuit"


def save(guide: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    guide["t"] = time.time()
    (HOME / f"{guide['slug']}.json").write_text(json.dumps(guide, indent=1), encoding="utf-8")


def load(slug: str) -> dict | None:
    try:
        return json.loads((HOME / f"{slug}.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def saved() -> list[dict]:
    rows = []
    for path in sorted(HOME.glob("*.json")) if HOME.exists() else []:
        try:
            rows.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return sorted(rows, key=lambda g: -float(g.get("t") or 0))


def forget(slug: str) -> str:
    g = load(slug)
    for ext in (".json", ".png"):
        try:
            (HOME / f"{slug}{ext}").unlink()
        except OSError:
            pass
    if _ACTIVE.get("slug") == slug:
        _ACTIVE.update(slug="", t=0.0)
    return (g or {}).get("name", "")


def start(guide: dict) -> dict:
    guide = dict(guide)
    guide.setdefault("slug", _slug(guide["name"]))
    old = load(guide["slug"])
    guide["at"] = int((old or {}).get("at", 0)) if old and not old.get("done") else 0
    guide["done"] = False
    guide["diagram"] = str(draw(guide) or "")
    save(guide)
    _ACTIVE.update(slug=guide["slug"], t=time.time())
    return guide


def active() -> dict | None:
    if _ACTIVE["slug"] and time.time() - _ACTIVE["t"] < ACTIVE_MINUTES * 60:
        return load(_ACTIVE["slug"])
    return None


# ------------------------------------------------------------------ the wiring diagram
_COLORS = {"red": (230, 60, 60), "black": (40, 40, 40), "yellow": (230, 200, 40), "blue": (60, 120, 230), "green": (50, 170, 80),
           "white": (200, 200, 200), "orange": (240, 140, 40), "gray": (130, 130, 130)}


def draw(guide: dict) -> Path | None:
    """A wiring diagram PNG: each part a box with its pins, each wire in its real colour. Saved next to the guide."""
    blocks, wires = guide.get("blocks") or [], guide.get("wires") or []
    if not blocks:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return None

    def font(size, bold=False):
        for name in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default()

    title_f, box_f, pin_f, small_f = font(22, True), font(14, True), font(12), font(11)
    cols = max(b[2] for b in blocks) + 1
    col_w, box_w, pin_h, top = 350, 190, 22, 80
    heights = {}
    pos = {}
    y_in_col = {c: top for c in range(cols)}
    for bid, label, col, pins in blocks:
        h = 34 + pin_h * len(pins) + 8
        x = 40 + col * col_w
        y = y_in_col[col]
        pos[bid] = (x, y)
        heights[bid] = h
        y_in_col[col] = y + h + 40
    W = 40 + cols * col_w
    rects = {bid: (pos[bid][0], pos[bid][1], pos[bid][0] + box_w, pos[bid][1] + heights[bid]) for bid in pos}
    bottom = max(r[3] for r in rects.values())
    lanes = sum(1 for w in wires if w[0] != w[2])
    H = bottom + 40 + 12 * lanes + 150
    img = Image.new("RGB", (W, H), (250, 250, 247))
    d = ImageDraw.Draw(img)
    d.text((40, 24), f"{guide['name']}  -  wiring diagram", fill=(20, 40, 60), font=title_f)
    pin_xy = {}
    for bid, label, col, pins in blocks:
        x, y = pos[bid]
        d.rounded_rectangle((x, y, x + box_w, y + heights[bid]), radius=8, fill=(232, 241, 248), outline=(40, 90, 130), width=2)
        d.text((x + 10, y + 8), label, fill=(15, 40, 70), font=box_f)
        for i, pin in enumerate(pins):
            py = y + 38 + i * pin_h
            d.text((x + 14, py - 7), pin, fill=(30, 30, 30), font=pin_f)
            pin_xy[(bid, pin)] = (x, x + box_w, py)

    def through(x1, y1, x2, y2, skip):
        """Does this straight wire piece run through some other part's box?"""
        lo_x, hi_x, lo_y, hi_y = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
        return any(r[0] - 3 < hi_x and r[2] + 3 > lo_x and r[1] - 3 < hi_y and r[3] + 3 > lo_y for k, r in rects.items() if k not in skip)

    lane = 0
    used = bottom
    for i, (a, ap, b, bp, color) in enumerate(wires):
        if (a, ap) not in pin_xy or (b, bp) not in pin_xy:
            continue
        ax0, ax1, ay = pin_xy[(a, ap)]
        bx0, bx1, by = pin_xy[(b, bp)]
        rgb = _COLORS.get(color, (90, 90, 90))
        if a == b:  # a pin tied to another pin on the same board
            d.line([(ax1, ay), (ax1 + 18, ay), (ax1 + 18, by), (bx1, by)], fill=rgb, width=3)
            continue
        if bx0 >= ax1:
            sx, ex, out, inn = ax1, bx0, 1, -1
        elif ax0 >= bx1:
            sx, ex, out, inn = ax0, bx1, -1, 1
        else:
            sx, ex, out, inn = ax1, bx1, 1, 1
        mid = (sx + 14 + (i % 13) * 10) if out == 1 and inn == -1 else (sx - 14 - (i % 13) * 10) if out == -1 else sx + 30 + (i % 5) * 8
        path = [(sx, ay), (mid, ay), (mid, by), (ex, by)]
        if any(through(*path[k], *path[k + 1], {a, b}) for k in range(3)):
            ly = bottom + 25 + 12 * lane  # around the other parts: its own lane under everything, then back up
            lane += 1
            xs = sx + out * (14 + (lane % 5) * 6)
            xe = ex + inn * (14 + (lane % 5) * 6)
            path = [(sx, ay), (xs, ay), (xs, ly), (xe, ly), (xe, by), (ex, by)]
            used = max(used, ly)
        d.line(path, fill=rgb, width=3)
        for px, py in ((sx, ay), (ex, by)):
            d.ellipse((px - 4, py - 4, px + 4, py + 4), fill=rgb, outline=(0, 0, 0))
    H = int(used) + 110
    img = img.crop((0, 0, W, H))
    d = ImageDraw.Draw(img)
    y = H - 75
    d.text((40, y), "Wires only connect where there's a dot; crossing lines don't touch.  Red = + power, black = ground (-), other colours = signals.  Power OFF while wiring.", fill=(120, 30, 30), font=small_f)
    x = 40
    for name, rgb in _COLORS.items():
        d.line([(x, y + 30), (x + 30, y + 30)], fill=rgb, width=5)
        d.text((x + 36, y + 23), name, fill=(40, 40, 40), font=small_f)
        x += 100
    HOME.mkdir(parents=True, exist_ok=True)
    path = HOME / f"{guide.get('slug') or _slug(guide['name'])}.png"
    img.save(path)
    return path


def show_diagram(guide: dict) -> bool:
    path = Path(guide.get("diagram") or "")
    if not path.exists():
        path = draw(guide) or Path("")
    if not path or not Path(path).exists():
        return False
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # opens in your picture viewer
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ talking it through
def _step_line(g: dict) -> str:
    i = int(g.get("at", 0))
    steps = g["steps"]
    return f"Step {i + 1} of {len(steps)}: {steps[i]['do']} Say next when you're done, or why if you want to know why."


def _parts_line(g: dict) -> str:
    parts = "; ".join(f"{p}" + (f", {w}" if w else "") for p, w in g["parts"][:8])
    return f"For {g['name']} you need: {parts}."


_START = re.compile(r"^(?:(?:can you|could you|please|silva|hey silva|ok|okay|so|now)[, ]+)*(?:help me|teach me (?:how )?to|show me how to|"
                    r"walk me through (?:how to )?|how (?:do|can|would|should) i|i (?:want|wanna|would like|need) (?:you )?to(?: help me)?|"
                    r"let'?s|guide me (?:through|to))\s*(?:to )?(?P<verb>wire(?: up)?|build|make|hook up|connect|put together|solder|"
                    r"set up|design)\s+(?P<what>.+?)(?: step by step| for me| please)*$")
_ELECTRIC = re.compile(r"\b(?:circuit|wire|wiring|led|leds|light|button|switch|motor|motors|servo|servos|battery|batteries|arduino|esp32|"
                       r"pico|raspberry|pi|sensor|board|breadboard|resistor|capacitor|transistor|mosfet|relay|speaker|buzzer|mic|camera|"
                       r"robot|robotic|body|wheels|driver|stepper|fan|lights|electronics?|electric)\b")
_ROBOT = re.compile(r"\b(?:your|silva'?s|her|a) (?:own )?(?:robot(?:ic)? )?body\b|\brobot(?:ic)? body for (?:you|silva)\b|\bbody for (?:you|silva)\b")
_NEXT = re.compile(r"^(?:next|next step|done|i'?m done|i did it|did it|ok next|okay next|got it|finished|that'?s done|what'?s next|"
                   r"go on|keep going|continue|move on)(?: step)?(?: please)?$")
_BACK = re.compile(r"^(?:go back|back|previous|previous step|last step|one step back)(?: please)?$")
_REPEAT = re.compile(r"^(?:repeat|repeat that|say (?:that|it) again|what was (?:that|the step)|again|what step am i on)(?: please)?$")
_WHY_Q = re.compile(r"^(?:why|why\?|why do i do that|why that|what'?s that for|what is that for|why is that|explain (?:that|this step)|"
                    r"what does that do)(?: step)?$")
_PARTS = re.compile(r"^(?:what (?:parts|stuff|things) do i need|parts list|what do i need(?: to buy)?|what do i need for (?:this|it)|"
                    r"what parts)(?: for (?:this|it))?$")
_DIAGRAM = re.compile(r"^(?:show (?:me )?(?:the |a )?(?:wiring |circuit )?(?:diagram|schematic|picture of the wiring)|"
                      r"(?:open|pull up) (?:the )?(?:wiring )?diagram|wiring diagram|diagram)(?: please)?$")
_POWER = re.compile(r"^(?:how do i (?:turn it on|power it(?: on| up)?|test it)|is it safe to (?:turn it on|power (?:it )?on|plug it in)|"
                    r"(?:first )?power on|turn it on|can i turn it on now|what do i need to turn it on)$")
_WHERE = re.compile(r"^(?:where was i|where were we|what step (?:was i|were we) on|continue (?:the )?(?:wiring|circuit)(?: guide)?|"
                    r"continue (?:the )?(?P<name>.+?) (?:wiring|circuit|guide|build))$")
_LIST = re.compile(r"^(?:what (?:circuits|wiring guides|builds|projects) (?:have we|did we|have i|did i) (?:done|made|built|wired)|"
                   r"list (?:my|the) (?:circuits|wiring guides)|my circuits)$")
_STOP = re.compile(r"^(?:stop|end|close|quit|cancel) (?:the )?(?:wiring|circuit)(?: guide| help| lesson)?$")
_STAGE = re.compile(r"^(?:(?:ok|okay|so|let'?s)[, ]+)*(?:start|do|begin|go to|wire|build)(?: with)? (?:the )?(?:robot'?s? |your )?"
                    r"(?:(?:stage|step) (?P<n>[1-6]|one|two|three|four|five|six)|(?P<word>power|battery|brain|pi|board|eyes|camera|voice|"
                    r"speaker|mic|ears|head|neck|servos|wheels|motors|drive))(?: stage| part| system)?$")
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def _code_word(g: dict) -> str:
    return " I put test code with it; say show the diagram to see the wiring." if g.get("code") else ""


def _begin(assistant, say, g: dict) -> None:
    g = start(g)
    resumed = int(g.get("at", 0)) > 0
    lead = (f"Picking {g['name']} back up." if resumed else f"Okay, {g['name']}: {g['goal']}")
    say(assistant, f"{lead} {_parts_line(g)} Safety first: power stays off while you wire."
        + (" I made a wiring diagram; say show the diagram." if g.get("diagram") else "") + " " + _step_line(g))
    if g.get("diagram"):
        show_diagram(g)


def handle(assistant, text: str, say) -> bool:
    """True when it was about wiring."""
    t = re.sub(r"\s+", " ", str(text or "").lower()).strip(" .!?")
    if not t:
        return False
    g = active()
    if g:
        _ACTIVE["t"] = time.time()
        if _NEXT.match(t):
            if g["at"] + 1 >= len(g["steps"]):
                g["done"] = True
                save(g)
                say(assistant, "That's every step. Before power: " + " ".join(g["power_on"][:4])
                    + (" " + g["notes"][0] if g.get("notes") else "") + " Say how do I turn it on if you want me to walk you through it.")
                try:
                    from silva.memory import learning

                    learning.record("wiring", ok=True)
                except Exception:
                    pass
                return True
            g["at"] += 1
            save(g)
            say(assistant, _step_line(g))
            return True
        if _BACK.match(t):
            g["at"] = max(0, g["at"] - 1)
            save(g)
            say(assistant, _step_line(g))
            return True
        if _REPEAT.match(t):
            say(assistant, _step_line(g))
            return True
        if _WHY_Q.match(t):
            say(assistant, g["steps"][g["at"]]["why"])
            return True
        if _PARTS.match(t):
            say(assistant, _parts_line(g))
            return True
        if _DIAGRAM.match(t):
            say(assistant, "Here's the wiring diagram." if show_diagram(g) else "This one has no drawn diagram; I'll read you each step instead.")
            return True
        if _POWER.match(t):
            say(assistant, "First power-on, safely: " + " ".join(f"{i}. {s}" for i, s in enumerate(g["power_on"], 1)))
            return True
        if _STOP.match(t):
            _ACTIVE.update(slug="", t=0.0)
            say(assistant, f"Okay, I saved where you are in {g['name']}. Say continue the wiring to pick it back up.")
            return True
    m = _WHERE.match(t)
    if m:
        name = (m.groupdict().get("name") or "").strip()
        rows = saved()
        pick = next((r for r in rows if name and name in r["name"].lower()), None) or (rows[0] if rows and not name else None)
        if not pick:
            if name:
                return False
            say(assistant, "We haven't started a wiring guide yet. Say help me wire, and what you want to build.")
            return True
        _ACTIVE.update(slug=pick["slug"], t=time.time())
        say(assistant, f"You were on {pick['name']}. " + _step_line(pick))
        return True
    if _LIST.match(t):
        rows = saved()
        say(assistant, ("We've done: " + "; ".join(f"{r['name']} ({'finished' if r.get('done') else 'step ' + str(r['at'] + 1)})" for r in rows[:6]) + ".")
            if rows else "None yet. Want to start with an LED and a button? It's the best first circuit.")
        return True
    st = _STAGE.match(t)
    if st and (any(r["key"].startswith("robot_") for r in saved()) or _ACTIVE.get("robot")):
        n = st.group("n")
        key = ROBOT_STAGES[(int(n) if n.isdigit() else _NUM[n]) - 1] if n else _STAGE_WORDS[st.group("word")]
        _begin(assistant, say, TEMPLATES[key]())
        return True
    m = _START.match(t)
    robot = bool(_ROBOT.search(t))
    if not (m or robot):
        return False
    what = (m.group("what") if m else t).strip()
    if _MAINS.search(t):
        say(assistant, _MAINS_REPLY)
        return True
    if robot:
        _ACTIVE["robot"] = True
        names = ["power", "brain", "eyes", "voice", "head", "wheels"]
        g = _robot_power()
        say(assistant, ROBOT_INTRO + " The stages: " + ", ".join(f"{i}. {n}" for i, n in enumerate(names, 1))
            + ". Each one is tested before the next. We start with power, because everything depends on it.")
        _begin(assistant, say, g)
        return True
    if re.fullmatch(r"(?:this|it|this up|it up|this project|my project|the project|everything)", what):
        try:
            from silva.projects import store

            project = store.current() or {}
        except Exception:
            project = {}
        words = " ".join([str(project.get("brief") or ""), " ".join(str(p.get("name", "")) for p in project.get("parts") or [])])
        g = from_words(words) if words.strip() else None
        if g is None:
            say(assistant, "Tell me what you're wiring, like \"help me wire two motors to an Arduino\", or add the parts to your project.")
            return True
        g["name"] = str(project.get("name") or g["name"])
        _begin(assistant, say, g)
        return True
    if not _ELECTRIC.search(what):
        return False  # "help me make dinner": not a circuit
    g = from_words(what)
    if g is None:
        say(assistant, f"I want to get this right for you. Tell me the parts for {what}: what board (Arduino, ESP32, Raspberry Pi), "
                       "what it powers (LEDs, motors, servos, a speaker), and what battery or adapter. Or say help me wire an LED and a button "
                       "for a great first circuit.")
        return True
    _begin(assistant, say, g)
    return True
