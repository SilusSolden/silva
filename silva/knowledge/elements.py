"""The periodic table: all 118 known elements (public data), and a picture of it for her visual / glass window.

  "show the periodic table", "bring up the elements on the glass", "close the periodic table"
  "tell me about palladium", "what is Pd", "show me palladium and magnesium"  -> the card(s) light up, she says the facts

Masses are the standard atomic weights (rounded); a number in brackets is the mass number of the longest-lived
isotope, for elements with no stable form.
"""

from __future__ import annotations

import re

# (number, symbol, name, atomic mass)
_RAW = """1 H Hydrogen 1.008|2 He Helium 4.0026|3 Li Lithium 6.94|4 Be Beryllium 9.0122|5 B Boron 10.81|6 C Carbon 12.011|
7 N Nitrogen 14.007|8 O Oxygen 15.999|9 F Fluorine 18.998|10 Ne Neon 20.180|11 Na Sodium 22.990|12 Mg Magnesium 24.305|
13 Al Aluminium 26.982|14 Si Silicon 28.085|15 P Phosphorus 30.974|16 S Sulfur 32.06|17 Cl Chlorine 35.45|18 Ar Argon 39.948|
19 K Potassium 39.098|20 Ca Calcium 40.078|21 Sc Scandium 44.956|22 Ti Titanium 47.867|23 V Vanadium 50.942|
24 Cr Chromium 51.996|25 Mn Manganese 54.938|26 Fe Iron 55.845|27 Co Cobalt 58.933|28 Ni Nickel 58.693|29 Cu Copper 63.546|
30 Zn Zinc 65.38|31 Ga Gallium 69.723|32 Ge Germanium 72.630|33 As Arsenic 74.922|34 Se Selenium 78.971|35 Br Bromine 79.904|
36 Kr Krypton 83.798|37 Rb Rubidium 85.468|38 Sr Strontium 87.62|39 Y Yttrium 88.906|40 Zr Zirconium 91.224|
41 Nb Niobium 92.906|42 Mo Molybdenum 95.95|43 Tc Technetium [98]|44 Ru Ruthenium 101.07|45 Rh Rhodium 102.91|
46 Pd Palladium 106.42|47 Ag Silver 107.87|48 Cd Cadmium 112.41|49 In Indium 114.82|50 Sn Tin 118.71|51 Sb Antimony 121.76|
52 Te Tellurium 127.60|53 I Iodine 126.90|54 Xe Xenon 131.29|55 Cs Caesium 132.91|56 Ba Barium 137.33|57 La Lanthanum 138.91|
58 Ce Cerium 140.12|59 Pr Praseodymium 140.91|60 Nd Neodymium 144.24|61 Pm Promethium [145]|62 Sm Samarium 150.36|
63 Eu Europium 151.96|64 Gd Gadolinium 157.25|65 Tb Terbium 158.93|66 Dy Dysprosium 162.50|67 Ho Holmium 164.93|
68 Er Erbium 167.26|69 Tm Thulium 168.93|70 Yb Ytterbium 173.05|71 Lu Lutetium 174.97|72 Hf Hafnium 178.49|
73 Ta Tantalum 180.95|74 W Tungsten 183.84|75 Re Rhenium 186.21|76 Os Osmium 190.23|77 Ir Iridium 192.22|
78 Pt Platinum 195.08|79 Au Gold 196.97|80 Hg Mercury 200.59|81 Tl Thallium 204.38|82 Pb Lead 207.2|83 Bi Bismuth 208.98|
84 Po Polonium [209]|85 At Astatine [210]|86 Rn Radon [222]|87 Fr Francium [223]|88 Ra Radium [226]|89 Ac Actinium [227]|
90 Th Thorium 232.04|91 Pa Protactinium 231.04|92 U Uranium 238.03|93 Np Neptunium [237]|94 Pu Plutonium [244]|
95 Am Americium [243]|96 Cm Curium [247]|97 Bk Berkelium [247]|98 Cf Californium [251]|99 Es Einsteinium [252]|
100 Fm Fermium [257]|101 Md Mendelevium [258]|102 No Nobelium [259]|103 Lr Lawrencium [266]|104 Rf Rutherfordium [267]|
105 Db Dubnium [268]|106 Sg Seaborgium [269]|107 Bh Bohrium [270]|108 Hs Hassium [269]|109 Mt Meitnerium [278]|
110 Ds Darmstadtium [281]|111 Rg Roentgenium [282]|112 Cn Copernicium [285]|113 Nh Nihonium [286]|114 Fl Flerovium [289]|
115 Mc Moscovium [290]|116 Lv Livermorium [293]|117 Ts Tennessine [294]|118 Og Oganesson [294]"""

_FAMILY = {
    "alkali metal": (3, 11, 19, 37, 55, 87),
    "alkaline earth metal": (4, 12, 20, 38, 56, 88),
    "post-transition metal": (13, 31, 49, 50, 81, 82, 83, 84),
    "metalloid": (5, 14, 32, 33, 51, 52),
    "nonmetal": (1, 6, 7, 8, 15, 16, 34),
    "halogen": (9, 17, 35, 53, 85),
    "noble gas": (2, 10, 18, 36, 54, 86),
}
_GAS = {1, 2, 7, 8, 9, 10, 17, 18, 36, 54, 86}
_LIQUID = {35, 80}
_PERIOD_START = (1, 3, 11, 19, 37, 55, 87, 119)
COLORS = {  # BGR, in her HUD's colours
    "alkali metal": (80, 90, 230), "alkaline earth metal": (60, 150, 240), "transition metal": (200, 170, 60),
    "post-transition metal": (170, 200, 110), "metalloid": (150, 200, 210), "nonmetal": (120, 230, 140),
    "halogen": (230, 220, 90), "noble gas": (230, 130, 190), "lanthanide": (210, 120, 120), "actinide": (170, 110, 210),
    "unknown properties": (120, 120, 120),
}


def _family(z: int) -> str:
    for name, members in _FAMILY.items():
        if z in members:
            return name
    if 57 <= z <= 71:
        return "lanthanide"
    if 89 <= z <= 103:
        return "actinide"
    if z >= 109:
        return "unknown properties"
    return "transition metal"


def _place(z: int) -> tuple[int, int]:
    """(group 1-18, or 0 for the lanthanide/actinide rows; period 1-7)."""
    period = next(i for i in range(7) if _PERIOD_START[i] <= z < _PERIOD_START[i + 1]) + 1
    i = z - _PERIOD_START[period - 1]
    if period == 1:
        return (1 if z == 1 else 18), 1
    if period in (2, 3):
        return (i + 1 if i < 2 else i + 11), period
    if period in (4, 5):
        return i + 1, period
    if 57 <= z <= 71 or 89 <= z <= 103:
        return 0, period
    return (i + 1 if i < 2 else i - 13), period


ELEMENTS: list[dict] = []
for chunk in _RAW.replace("\n", "").split("|"):
    num, sym, name, mass = chunk.split()
    z = int(num)
    group, period = _place(z)
    ELEMENTS.append({"z": z, "symbol": sym, "name": name, "mass": mass.strip("[]"), "stable": not mass.startswith("["),
                     "family": _family(z), "group": group, "period": period,
                     "state": "gas" if z in _GAS else "liquid" if z in _LIQUID else ("solid" if z < 100 else "unknown")})
BY_SYMBOL = {e["symbol"].lower(): e for e in ELEMENTS}
BY_NAME = {e["name"].lower(): e for e in ELEMENTS}
BY_NAME.update({"aluminum": BY_NAME["aluminium"], "cesium": BY_NAME["caesium"], "sulphur": BY_NAME["sulfur"]})


def find(word: str) -> dict | None:
    w = str(word or "").strip().lower().strip(".?!,")
    return BY_NAME.get(w) or (BY_SYMBOL.get(w) if len(w) <= 2 else None)


def find_all(text: str) -> list[dict]:
    """Every element named in a sentence ("palladium and magnesium", "Pd plus Mg")."""
    out = []
    for word in re.findall(r"[A-Za-z]+", str(text or "")):
        e = BY_NAME.get(word.lower())
        if e is None and len(word) <= 2 and (word[:1].isupper() or len(text.split()) <= 4):
            e = BY_SYMBOL.get(word.lower())
        if e and e not in out:
            out.append(e)
    return out


def describe(e: dict) -> str:
    mass = f"atomic mass {e['mass']}" if e["stable"] else f"mass number about {e['mass']} for its longest-lived form (it's radioactive)"
    where = f"group {e['group']}, period {e['period']}" if e["group"] else f"period {e['period']}, in the {e['family']} row"
    state = {"gas": "a gas", "liquid": "a liquid", "solid": "a solid"}.get(e["state"], "never made in a big enough amount to see")
    kind = ("a super-heavy element whose properties aren't known yet" if e["family"] == "unknown properties"
            else f"{'an' if e['family'][0] in 'aeiou' else 'a'} {e['family']}")
    return f"{e['name']}, symbol {e['symbol']}, element number {e['z']}: {kind}, {mass}, {where}. At room temperature it's {state}."


# ------------------------------------------------------------------ the picture
def render(width: int = 1100, highlight: list[str] | None = None):
    """The table (18 columns, 7 rows, plus the lanthanide/actinide rows), with cards for highlighted elements."""
    import cv2
    import numpy as np

    marked = {s.lower() for s in (highlight or [])}
    cell = max(20, (width - 40) // 18)
    height = cell * 10 + 60 + (cell * 3 if marked else 0)
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:] = (34, 20, 8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, "PERIODIC TABLE OF THE ELEMENTS", (20, 30), font, 0.6, (240, 220, 120), 1, cv2.LINE_AA)
    x0, y0 = 20, 44
    for e in ELEMENTS:
        if e["group"]:
            col, row = e["group"] - 1, e["period"] - 1
        else:
            col, row = 2 + (e["z"] - (57 if e["period"] == 6 else 89)), (7 if e["period"] == 6 else 8) + 0.3
        x, y = int(x0 + col * cell), int(y0 + row * cell)
        color = COLORS[e["family"]]
        hot = e["symbol"].lower() in marked
        dim = tuple(int(c * (0.75 if hot else 0.32)) for c in color)
        cv2.rectangle(img, (x + 1, y + 1), (x + cell - 2, y + cell - 2), dim, -1)
        cv2.rectangle(img, (x + 1, y + 1), (x + cell - 2, y + cell - 2), (255, 255, 255) if hot else color, 2 if hot else 1)
        scale = cell / 60.0
        cv2.putText(img, str(e["z"]), (x + 4, y + int(13 * scale) + 2), font, 0.3 * scale + 0.05, (230, 230, 230), 1, cv2.LINE_AA)
        (tw, th), _ = cv2.getTextSize(e["symbol"], font, 0.62 * scale + 0.1, 1)
        cv2.putText(img, e["symbol"], (x + (cell - tw) // 2, y + int(cell * 0.68)), font, 0.62 * scale + 0.1,
                    (255, 255, 255), 1 + int(hot), cv2.LINE_AA)
    # the lanthanide / actinide markers in the main table
    for label, row in (("57-71", 5), ("89-103", 6)):
        x, y = int(x0 + 2 * cell), int(y0 + row * cell)
        cv2.rectangle(img, (x + 1, y + 1), (x + cell - 2, y + cell - 2), (90, 70, 70), 1)
        cv2.putText(img, label, (x + 3, y + cell // 2 + 4), font, 0.25 * cell / 40, (200, 180, 180), 1, cv2.LINE_AA)
    # cards for the highlighted ones, like "Pd + Mg"
    cards = [BY_SYMBOL[s.lower()] for s in (highlight or []) if s.lower() in BY_SYMBOL]
    if cards:
        cy = int(y0 + 9.6 * cell)
        x = 20
        for i, e in enumerate(cards[:4]):
            if i:
                cv2.putText(img, "+", (x + 6, cy + cell + 8), font, 1.0, (240, 220, 120), 2, cv2.LINE_AA)
                x += 40
            w2 = int(cell * 2.6)
            color = COLORS[e["family"]]
            cv2.rectangle(img, (x, cy), (x + w2, cy + int(cell * 2.4)), tuple(int(c * 0.35) for c in color), -1)
            cv2.rectangle(img, (x, cy), (x + w2, cy + int(cell * 2.4)), color, 2)
            cv2.putText(img, str(e["z"]), (x + 6, cy + 18), font, 0.45, (230, 230, 230), 1, cv2.LINE_AA)
            cv2.putText(img, e["symbol"], (x + 10, cy + int(cell * 1.45)), font, 1.4 * cell / 50, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(img, e["name"], (x + 6, cy + int(cell * 1.9)), font, 0.42, (240, 240, 240), 1, cv2.LINE_AA)
            cv2.putText(img, e["mass"] + ("" if e["stable"] else " *"), (x + 6, cy + int(cell * 2.25)), font, 0.38, (210, 210, 210), 1,
                        cv2.LINE_AA)
            x += w2 + 10
        info = describe(cards[0])
        words, line, ly = info.split(), "", cy + 18
        for word in words:
            if cv2.getTextSize(line + word, font, 0.45, 1)[0][0] > width - x - 30:
                cv2.putText(img, line, (x + 10, ly), font, 0.45, (230, 230, 230), 1, cv2.LINE_AA)
                line, ly = "", ly + 20
            line += word + " "
        cv2.putText(img, line, (x + 10, ly), font, 0.45, (230, 230, 230), 1, cv2.LINE_AA)
    return img
