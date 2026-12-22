"""Units a board (graph) can measure in, grouped by what they measure.

Switching between units of the same kind converts the numbers (32 fl oz -> 946.35 mL).
Switching to a different kind (dollars -> fluid ounces) just relabels them, because a
price can't become a volume. Temperatures are relabelled too (a pie of degrees is fine,
but converting a share of degrees makes no sense).
"""

from __future__ import annotations

import re

# symbol: (kind, how many of the kind's base unit one of these is, spoken names)
UNITS: dict[str, tuple[str, float, tuple[str, ...]]] = {
    # money (no conversion between currencies: rates change)
    "$": ("money", 0, ("dollars", "dollar", "usd", "price", "prices", "money", "cost", "costs")),
    "€": ("money", 0, ("euros", "euro")),
    "£": ("money", 0, ("pounds sterling", "british pounds", "gbp")),
    "¥": ("money", 0, ("yen",)),
    "%": ("percent", 1, ("percent", "percentage", "percentages")),
    # volume (base: millilitre)
    "fl oz": ("volume", 29.5735, ("fluid ounces", "fluid ounce", "fl oz", "floz")),
    "cup": ("volume", 236.588, ("cups", "cup")),
    "pt": ("volume", 473.176, ("pints", "pint")),
    "qt": ("volume", 946.353, ("quarts", "quart")),
    "gal": ("volume", 3785.41, ("gallons", "gallon")),
    "tsp": ("volume", 4.92892, ("teaspoons", "teaspoon")),
    "tbsp": ("volume", 14.7868, ("tablespoons", "tablespoon")),
    "mL": ("volume", 1.0, ("milliliters", "millilitres", "milliliter", "ml")),
    "L": ("volume", 1000.0, ("liters", "litres", "liter", "litre")),
    "cu ft": ("volume", 28316.8, ("cubic feet", "cubic foot")),
    "cu yd": ("volume", 764555.0, ("cubic yards", "cubic yard", "yards of concrete")),
    "m³": ("volume", 1_000_000.0, ("cubic meters", "cubic metres", "cubic meter")),
    # weight (base: gram)
    "oz": ("weight", 28.3495, ("ounces", "ounce", "oz")),
    "lb": ("weight", 453.592, ("pounds", "pound", "lbs", "lb")),
    "ton": ("weight", 907185.0, ("tons", "ton", "short tons")),
    "mg": ("weight", 0.001, ("milligrams", "milligram")),
    "g": ("weight", 1.0, ("grams", "gram")),
    "kg": ("weight", 1000.0, ("kilograms", "kilogram", "kilos", "kilo")),
    "t": ("weight", 1_000_000.0, ("metric tons", "tonnes", "tonne")),
    # length (base: metre)
    "in": ("length", 0.0254, ("inches", "inch")),
    "ft": ("length", 0.3048, ("feet", "foot")),
    "yd": ("length", 0.9144, ("yards", "yard")),
    "mi": ("length", 1609.34, ("miles", "mile")),
    "mm": ("length", 0.001, ("millimeters", "millimetres", "millimeter")),
    "cm": ("length", 0.01, ("centimeters", "centimetres", "centimeter")),
    "m": ("length", 1.0, ("meters", "metres", "meter", "metre")),
    "km": ("length", 1000.0, ("kilometers", "kilometres", "kilometer")),
    # area (base: square metre)
    "sq in": ("area", 0.00064516, ("square inches", "square inch")),
    "sq ft": ("area", 0.092903, ("square feet", "square foot", "sqft")),
    "sq yd": ("area", 0.836127, ("square yards", "square yard")),
    "acre": ("area", 4046.86, ("acres", "acre")),
    "m²": ("area", 1.0, ("square meters", "square metres", "square meter")),
    # time (base: second)
    "sec": ("time", 1.0, ("seconds", "second", "secs")),
    "min": ("time", 60.0, ("minutes", "minute", "mins")),
    "hr": ("time", 3600.0, ("hours", "hour", "hrs")),
    "day": ("time", 86400.0, ("days", "day")),
    "wk": ("time", 604800.0, ("weeks", "week")),
    # data (base: byte)
    "KB": ("data", 1e3, ("kilobytes", "kilobyte", "kb")),
    "MB": ("data", 1e6, ("megabytes", "megabyte", "mb")),
    "GB": ("data", 1e9, ("gigabytes", "gigabyte", "gigs", "gb")),
    "TB": ("data", 1e12, ("terabytes", "terabyte", "tb")),
    # power / energy
    "W": ("power", 1.0, ("watts", "watt")),
    "kW": ("power", 1000.0, ("kilowatts", "kilowatt")),
    "Wh": ("energy", 1.0, ("watt hours", "watt hour")),
    "kWh": ("energy", 1000.0, ("kilowatt hours", "kilowatt hour", "kwh")),
    "cal": ("food energy", 1.0, ("calories", "calorie", "kcal", "kilocalories")),
    # speed (base: metre per second)
    "mph": ("speed", 0.44704, ("miles per hour", "mph")),
    "km/h": ("speed", 0.277778, ("kilometers per hour", "kilometres per hour", "kph")),
    # temperature (relabel only)
    "°F": ("temperature", 0, ("fahrenheit", "degrees fahrenheit", "degrees")),
    "°C": ("temperature", 0, ("celsius", "degrees celsius", "centigrade")),
    # counts and scores
    "items": ("count", 1.0, ("items", "count", "things", "pieces", "units")),
    "pts": ("count", 1.0, ("points", "pts", "score")),
    "votes": ("count", 1.0, ("votes",)),
    "people": ("count", 1.0, ("people", "persons")),
    "hrs worked": ("time worked", 1.0, ("hours worked",)),
}

KIND_LABELS = {
    "money": "Total cost", "percent": "Total", "volume": "Total volume", "weight": "Total weight",
    "length": "Total length", "area": "Total area", "time": "Total time", "data": "Total data",
    "power": "Total power", "energy": "Total energy", "food energy": "Total calories", "speed": "Speeds",
    "temperature": "Temperatures", "count": "Total", "time worked": "Hours worked",
}

# order for the menu at the top of the board window
MENU = [
    ("Money", ["$", "€", "£", "¥"]),
    ("Percent", ["%"]),
    ("Volume", ["fl oz", "cup", "pt", "qt", "gal", "tsp", "tbsp", "mL", "L", "cu ft", "cu yd", "m³"]),
    ("Weight", ["oz", "lb", "ton", "mg", "g", "kg", "t"]),
    ("Length", ["in", "ft", "yd", "mi", "mm", "cm", "m", "km"]),
    ("Area", ["sq in", "sq ft", "sq yd", "acre", "m²"]),
    ("Time", ["sec", "min", "hr", "day", "wk"]),
    ("Data", ["KB", "MB", "GB", "TB"]),
    ("Power & energy", ["W", "kW", "Wh", "kWh", "cal"]),
    ("Speed", ["mph", "km/h"]),
    ("Temperature", ["°F", "°C"]),
    ("Counts", ["items", "pts", "votes", "people"]),
]


def kind(unit: str) -> str:
    found = UNITS.get(str(unit or "").strip())
    return found[0] if found else "custom"


def _spoken_index() -> list[tuple[str, str]]:
    pairs = []
    for symbol, (_kind, _factor, names) in UNITS.items():
        pairs.append((symbol.lower(), symbol))
        pairs.extend((name, symbol) for name in names)
    return sorted(pairs, key=lambda p: -len(p[0]))  # longest first: "fluid ounces" before "ounces"


_INDEX = _spoken_index()


def find_unit(text: str) -> str | None:
    """'fluid ounces' -> 'fl oz', 'liters' -> 'L', '$' -> '$'."""
    said = " ".join(str(text or "").lower().replace("-", " ").split()).strip(" .")
    for name, symbol in _INDEX:
        if said == name:
            return symbol
    for name, symbol in _INDEX:
        if len(name) > 2 and re.search(rf"\b{re.escape(name)}\b", said):
            return symbol
    return None


def convert(value: float, from_unit: str, to_unit: str) -> float | None:
    """The value in the new unit, or None when the units measure different things."""
    a, b = UNITS.get(from_unit), UNITS.get(to_unit)
    if not a or not b or a[0] != b[0] or not a[1] or not b[1]:
        return None
    return float(value) * a[1] / b[1]


def switch_board_unit(board: dict, new_unit: str) -> str:
    """Change a board's unit. Same kind: numbers convert. Other kind: relabel.
    Returns 'converted', 'relabelled' or 'same'."""
    old = str(board.get("unit") or "$")
    if old == new_unit:
        return "same"
    changed = "relabelled"
    if convert(1.0, old, new_unit) is not None:
        for item in board.get("items", []):
            item["value"] = round(convert(float(item.get("value") or 0), old, new_unit), 4)
        changed = "converted"
    # a default label follows the new kind ("Total cost" -> "Total volume"); your own label stays
    if board.get("label") in set(KIND_LABELS.values()) | {"", None, "Total cost"}:
        board["label"] = KIND_LABELS.get(kind(new_unit), "Total")
    board["unit"] = new_unit
    return changed
