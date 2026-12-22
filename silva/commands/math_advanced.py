"""Bigger math: algebra, calculus, statistics, geometry, trig, logs, number facts and word problems.

Ask the way you'd say it, typed or spoken:
  "solve x squared minus 5x plus 6 equals 0"     "solve x + y = 10 and x - y = 2"
  "derivative of x^3 sin x"                       "integral of x^2 from 0 to 3"
  "limit of sin(x)/x as x approaches 0"          "sum of n^2 from 1 to 10"
  "factor x^2 - 5x + 6"   "expand (x+1)^3"        "simplify (x^2-1)/(x-1)"
  "sine of 30 degrees"    "log base 2 of 64"      "cube root of 27"
  "average of 4, 8, 15, 16, 23, 42"   "median of ..."   "standard deviation of ..."
  "is 97 prime"   "prime factors of 360"   "gcd of 48 and 180"   "10 choose 3"
  "area of a circle with radius 4"   "hypotenuse of 3 and 4"   "volume of a sphere radius 2"
  "what percent is 30 of 120"   "percent change from 50 to 75"   "75 fahrenheit to celsius"
  "determinant of [[1,2],[3,4]]"
  Word problems: "a train goes 60 miles an hour for 2.5 hours, how far does it go"
  (the small local model only turns the words into an equation; the exact math is done here).

Light on the PC: plain math runs in a split second on one CPU core. Anything that runs
longer than 6 seconds is stopped, and huge numbers are refused before they start.
"""

from __future__ import annotations

import math
import re
import statistics
import threading

TIMEOUT_SECONDS = 6.0

_NUM = r"-?\d+(?:\.\d+)?"
_SPOKEN = (
    (r"\bsquared\b", "**2"), (r"\bcubed\b", "**3"),
    (r"\bto the power of\b", "**"), (r"\bto the\s+(\d+)(?:st|nd|rd|th)? power\b", r"**\1"), (r"\braised to\b", "**"),
    (r"\bmultiplied by\b", "*"), (r"\btimes\b", "*"), (r"\bdivided by\b", "/"), (r"\bover\b", "/"),
    (r"\bplus\b", "+"), (r"\bminus\b", "-"), (r"\bequals\b|\bis equal to\b", "="),
    (r"\bopen paren(?:thesis)?\b", "("), (r"\bclose paren(?:thesis)?\b", ")"),
    (r"\bpi\b", "pi"), (r"π", "pi"), (r"×", "*"), (r"÷", "/"), (r"−", "-"),
)
_WORD_NUMS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100,
}


class MathTimeout(Exception):
    pass


def _run_limited(func, *args):
    """Run a calculation, but give up after a few seconds so nothing hogs the PC."""
    box: dict = {}

    def work() -> None:
        try:
            box["value"] = func(*args)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=work, name="silva-math", daemon=True)
    thread.start()
    thread.join(TIMEOUT_SECONDS)
    if thread.is_alive():
        raise MathTimeout()
    if "error" in box:
        raise box["error"]
    return box.get("value")


# ---------------------------------------------------------------- turning words into math

def to_expression(text: str) -> str:
    out = " " + str(text or "").lower().strip().rstrip("?.!") + " "
    for word, value in _WORD_NUMS.items():
        out = re.sub(rf"\b{word}\b", str(value), out)
    for pattern, repl in _SPOKEN:
        out = re.sub(pattern, repl, out)
    out = re.sub(r"\bsquare root of\s*\(?([^()]+?)\)?(?=$|\s(?:and|plus|minus)|[+\-*/])", r"sqrt(\1)", out)
    out = out.replace("^", "**")
    out = re.sub(r"(\d)\s*([a-z(])", r"\1*\2", out)  # 5x -> 5*x, 2(x+1) -> 2*(x+1)
    out = re.sub(r"\)\s*\(", ")*(", out)
    out = out.replace("s*q*r*t", "sqrt")
    return " ".join(out.split())


def _sympy():
    import sympy  # noqa: F401

    return sympy


def _parse(expr: str):
    sp = _sympy()
    from sympy.parsing.sympy_parser import (
        convert_xor,
        implicit_multiplication_application,
        parse_expr,
        standard_transformations,
    )

    expr = expr.replace("^", "**")
    if re.search(r"\*\*\s*\(?\s*\d{5,}", expr) or re.search(r"\d{5,}\s*!", expr):
        raise ValueError("That number is too big to work out safely.")
    names = {name: sp.Symbol(name) for name in "abcdefghjkmnpqrstuvwxyz" if name not in {"e"}}
    names.update({"e": sp.E, "pi": sp.pi, "ln": sp.log, "sqrt": sp.sqrt, "cbrt": sp.cbrt})
    return parse_expr(
        expr,
        local_dict=names,
        transformations=standard_transformations + (implicit_multiplication_application, convert_xor),
        evaluate=True,
    )


def _say_number(value) -> str:
    sp = _sympy()
    try:
        if value is sp.zoo or value in (sp.oo, -sp.oo):
            return "infinity" if value != -sp.oo else "negative infinity"
        if getattr(value, "is_Integer", False) or (isinstance(value, int)):
            return f"{int(value):,}"
        if getattr(value, "is_Rational", False) and abs(value.q) <= 1000:
            decimal = float(value)
            return f"{value.p}/{value.q}, about {_trim(decimal)}" if value.q != 1 else f"{int(value.p):,}"
        number = complex(value.evalf(15)) if hasattr(value, "evalf") else complex(value)
        if abs(number.imag) > 1e-12:
            return f"{_trim(number.real)} plus {_trim(number.imag)} i"
        exact = str(value)
        approx = _trim(number.real)
        if any(token in exact for token in ("sqrt", "pi", "log", "E")) and len(exact) < 24:
            return f"{_speak_expr(exact)}, about {approx}"
        return approx
    except (TypeError, ValueError):
        return _speak_expr(str(value))


def _trim(x: float) -> str:
    if x != x:
        return "undefined"
    if abs(x) >= 1e15 or (0 < abs(x) < 1e-6):
        return f"{x:.6g}"
    text = f"{x:,.6f}".rstrip("0").rstrip(".")
    return text if text not in ("-0", "") else "0"


def _speak_expr(text: str) -> str:
    """'2*x**3 + sqrt(x)' -> '2 x cubed plus the square root of x' (for speaking)."""
    t = str(text)
    t = re.sub(r"\*\*2\b", " squared", t)
    t = re.sub(r"\*\*3\b", " cubed", t)
    t = re.sub(r"\*\*\(?(-?[\w/]+)\)?", r" to the power of \1", t)
    t = re.sub(r"sqrt\(([^()]+)\)", r"the square root of \1", t)
    t = t.replace("*", " ").replace("/", " over ").replace(" - ", " minus ").replace(" + ", " plus ")
    t = re.sub(r"^-", "negative ", t)
    t = t.replace("pi", "pi").replace("E", "e")
    for fn, word in (("sin", "sine"), ("cos", "cosine"), ("tan", "tangent"), ("log", "log"), ("exp", "e to the")):
        t = re.sub(rf"\b{fn}\(", f"{word} of (", t)
    return " ".join(t.split())


def _speak_region(v, region) -> str:
    sp = _sympy()
    if isinstance(region, sp.Interval):
        lo, hi = region.start, region.end
        if lo == -sp.oo and hi == sp.oo:
            return f"any value of {v}"
        if lo == -sp.oo:
            return f"{v} is {'at most' if not region.right_open else 'less than'} {_say_number(hi)}"
        if hi == sp.oo:
            return f"{v} is {'at least' if not region.left_open else 'greater than'} {_say_number(lo)}"
        return f"{v} is between {_say_number(lo)} and {_say_number(hi)}"
    if region == sp.S.EmptySet:
        return f"no value of {v} works"
    return _speak_expr(str(region))


def _pretty(value) -> str:
    """Exact form for the console."""
    return str(value).replace("**", "^")


# ---------------------------------------------------------------- the solvers

def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(_NUM, text.replace(",", " "))]


def _stats(t: str) -> str | None:
    m = re.search(r"\b(average|mean|median|mode|range|standard deviation|std dev|variance|sum|total|min(?:imum)?|max(?:imum)?)\s+of\s+(.+)$", t)
    if not m or re.search(r"\bfrom\b.+\bto\b", m.group(2)):
        return None
    nums = _numbers(m.group(2))
    if len(nums) < 2:
        return None
    kind = m.group(1)
    if kind in ("average", "mean"):
        return f"The average is {_trim(statistics.fmean(nums))}."
    if kind == "median":
        return f"The median is {_trim(statistics.median(nums))}."
    if kind == "mode":
        modes = statistics.multimode(nums)
        return "Every number shows up the same amount, so there's no single mode." if len(modes) == len(set(nums)) else f"The mode is {', '.join(_trim(m) for m in modes)}."
    if kind == "range":
        return f"The range is {_trim(max(nums) - min(nums))}, from {_trim(min(nums))} to {_trim(max(nums))}."
    if kind in ("standard deviation", "std dev"):
        return f"The standard deviation is {_trim(statistics.stdev(nums))} for a sample, or {_trim(statistics.pstdev(nums))} for the whole population."
    if kind == "variance":
        return f"The variance is {_trim(statistics.variance(nums))} for a sample, or {_trim(statistics.pvariance(nums))} for the whole population."
    if kind in ("sum", "total"):
        return f"The total is {_trim(sum(nums))}."
    if kind.startswith("min"):
        return f"The smallest is {_trim(min(nums))}."
    return f"The largest is {_trim(max(nums))}."


def _number_facts(t: str) -> str | None:
    sp = _sympy()
    m = re.search(r"\bis\s+(\d+)\s+(?:a\s+)?prime\b", t)
    if m:
        n = int(m.group(1))
        if sp.isprime(n):
            return f"Yes, {n:,} is prime."
        factors = sp.factorint(n)
        return f"No, {n:,} isn't prime. It's {' times '.join(f'{p}' if e == 1 else f'{p} to the {e}' for p, e in factors.items())}." if n > 1 else f"No, {n} isn't prime."
    m = re.search(r"\bprime factori[sz]ation of\s+(\d+)|\bprime factors of\s+(\d+)", t)
    if m:
        n = int(m.group(1) or m.group(2))
        factors = sp.factorint(n)
        return f"{n:,} = " + " × ".join(f"{p}" if e == 1 else f"{p}^{e}" for p, e in factors.items()) + "."
    m = re.search(r"\b(?:factors|divisors) of\s+(\d+)", t)
    if m:
        n = int(m.group(1))
        return f"The factors of {n:,} are {', '.join(str(d) for d in sp.divisors(n))}."
    m = re.search(r"\b(gcd|gcf|greatest common (?:divisor|factor)|lcm|least common multiple)\s+of\s+(.+)$", t)
    if m:
        nums = [int(x) for x in _numbers(m.group(2))]
        if len(nums) >= 2:
            if m.group(1) in ("lcm", "least common multiple"):
                return f"The least common multiple is {math.lcm(*nums):,}."
            return f"The greatest common factor is {math.gcd(*nums):,}."
    m = re.search(r"\b(\d+)\s+(?:choose|c)\s+(\d+)\b|\bcombinations? of\s+(\d+)\s+(?:things\s+)?(?:taken\s+)?(\d+)\s+at a time", t)
    if m:
        n, k = int(m.group(1) or m.group(3)), int(m.group(2) or m.group(4))
        return f"{n} choose {k} is {math.comb(n, k):,}."
    m = re.search(r"\bpermutations? of\s+(\d+)\s+(?:things\s+)?(?:taken\s+)?(\d+)|\b(\d+)\s+p\s+(\d+)\b", t)
    if m:
        n, k = int(m.group(1) or m.group(3)), int(m.group(2) or m.group(4))
        return f"There are {math.perm(n, k):,} arrangements."
    m = re.search(r"\b(\d+)\s*!|\bfactorial of\s+(\d+)|\b(\d+)\s+factorial\b", t)
    if m:
        n = int(m.group(1) or m.group(2) or m.group(3))
        if n > 3000:
            raise ValueError("That factorial is too big to say out loud.")
        value = math.factorial(n)
        return f"{n} factorial is {value:,}." if value < 10**15 else f"{n} factorial is about {float(value):.6g} ({len(str(value))} digits)."
    return None


def _percent(t: str) -> str | None:
    m = re.search(rf"\bwhat percent(?:age)? (?:is|of)\s+({_NUM})\s+(?:of|out of)\s+({_NUM})", t)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return f"{_trim(a)} is {_trim(a / b * 100)}% of {_trim(b)}." if b else None
    m = re.search(rf"\bpercent(?:age)? (?:change|increase|decrease|difference) from\s+({_NUM})\s+to\s+({_NUM})", t)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        if not a:
            return None
        change = (b - a) / a * 100
        return f"That's a {_trim(abs(change))}% {'increase' if change >= 0 else 'decrease'}."
    m = re.search(rf"({_NUM})\s+is\s+({_NUM})\s*(?:%|percent)\s+of what", t)
    if m:
        a, p = float(m.group(1)), float(m.group(2))
        return f"{_trim(a)} is {_trim(p)}% of {_trim(a / p * 100)}." if p else None
    return None


def _temperature(t: str) -> str | None:
    m = re.search(rf"({_NUM})\s*(?:degrees?\s*)?(fahrenheit|f|celsius|c|kelvin|k)\b\s+(?:to|in|into)\s+(fahrenheit|f|celsius|c|kelvin|k)\b", t)
    if not m:
        return None
    v = float(m.group(1))
    src, dst = m.group(2)[0], m.group(3)[0]
    c = (v - 32) * 5 / 9 if src == "f" else v - 273.15 if src == "k" else v
    out = c * 9 / 5 + 32 if dst == "f" else c + 273.15 if dst == "k" else c
    names = {"f": "Fahrenheit", "c": "Celsius", "k": "Kelvin"}
    return f"{_trim(v)} {names[src]} is {_trim(out)} {names[dst]}."


def _geometry(t: str) -> str | None:
    nums = _numbers(t)
    if not nums:
        return None
    pi = math.pi

    def has(*words: str) -> bool:
        return all(re.search(rf"\b{w}\b", t) for w in words)

    r = nums[0]
    if "diameter" in t and ("circle" in t or "sphere" in t or "cylinder" in t):
        r = nums[0] / 2
    if has("area") and has("circle"):
        return f"The area is {_trim(pi * r * r)} square units (pi r squared)."
    if has("circumference") or (has("perimeter") and has("circle")):
        return f"The circumference is {_trim(2 * pi * r)} units."
    if has("area") and has("triangle") and len(nums) >= 2:
        return f"The area is {_trim(0.5 * nums[0] * nums[1])} square units (half of base times height)."
    if has("area") and (has("rectangle") or has("square")):
        w = nums[0]
        h = nums[1] if len(nums) > 1 else nums[0]
        return f"The area is {_trim(w * h)} square units."
    if has("perimeter") and (has("rectangle") or has("square")):
        w = nums[0]
        h = nums[1] if len(nums) > 1 else nums[0]
        return f"The perimeter is {_trim(2 * (w + h))} units."
    if has("volume") and has("sphere"):
        return f"The volume is {_trim(4 / 3 * pi * r ** 3)} cubic units."
    if has("volume") and has("cylinder") and len(nums) >= 2:
        return f"The volume is {_trim(pi * r * r * nums[1])} cubic units."
    if has("volume") and has("cone") and len(nums) >= 2:
        return f"The volume is {_trim(pi * r * r * nums[1] / 3)} cubic units."
    if has("volume") and (has("cube") or has("box") or has("rectangular")):
        dims = nums[:3] if len(nums) >= 3 else [nums[0]] * 3
        return f"The volume is {_trim(dims[0] * dims[1] * dims[2])} cubic units."
    if has("surface area") and has("sphere"):
        return f"The surface area is {_trim(4 * pi * r * r)} square units."
    if has("hypotenuse") and len(nums) >= 2:
        return f"The hypotenuse is {_trim(math.hypot(nums[0], nums[1]))}."
    if re.search(r"\bdistance between\b", t) and len(nums) >= 4:
        return f"The distance is {_trim(math.dist(nums[0:2], nums[2:4]))}."
    return None


def _trig_log_root(t: str) -> str | None:
    m = re.search(rf"\b(sine|sin|cosine|cos|tangent|tan)\s+(?:of\s+)?({_NUM})\s*(degrees?|deg|°|radians?|rad)?", t)
    if m:
        fn = {"sine": math.sin, "sin": math.sin, "cosine": math.cos, "cos": math.cos, "tangent": math.tan, "tan": math.tan}[m.group(1)]
        v = float(m.group(2))
        radians = (m.group(3) or "degrees").startswith("rad")
        value = fn(v if radians else math.radians(v))
        unit = "radians" if radians else "degrees"
        return f"The {m.group(1) if len(m.group(1)) > 3 else {'sin': 'sine', 'cos': 'cosine', 'tan': 'tangent'}[m.group(1)]} of {_trim(v)} {unit} is {_trim(round(value, 10))}."
    m = re.search(rf"\b(?:arc ?sin|inverse sine|arc ?cos|inverse cosine|arc ?tan|inverse tangent)\s+(?:of\s+)?({_NUM})", t)
    if m:
        v = float(m.group(1))
        word = m.group(0)
        fn = math.asin if "sin" in word else math.acos if "cos" in word else math.atan
        return f"That's {_trim(math.degrees(fn(v)))} degrees."
    m = re.search(rf"\blog(?:arithm)?\s+base\s+({_NUM})\s+of\s+({_NUM})|\blog\s*_?\s*({_NUM})\s*\(\s*({_NUM})\s*\)", t)
    if m:
        base = float(m.group(1) or m.group(3))
        v = float(m.group(2) or m.group(4))
        return f"Log base {_trim(base)} of {_trim(v)} is {_trim(math.log(v, base))}."
    m = re.search(rf"\b(?:natural log|ln)\s+(?:of\s+)?({_NUM})", t)
    if m:
        return f"The natural log of {m.group(1)} is {_trim(math.log(float(m.group(1))))}."
    m = re.search(rf"\blog(?:arithm)?\s+(?:of\s+)?({_NUM})\b", t)
    if m:
        return f"Log base 10 of {m.group(1)} is {_trim(math.log10(float(m.group(1))))}."
    m = re.search(rf"\b(cube|fourth|fifth|sixth|(\d+)(?:st|nd|rd|th))\s+root\s+of\s+({_NUM})", t)
    if m:
        n = {"cube": 3, "fourth": 4, "fifth": 5, "sixth": 6}.get(m.group(1)) or int(m.group(2))
        v = float(m.group(3))
        root = -((-v) ** (1 / n)) if v < 0 and n % 2 else v ** (1 / n)
        return f"The {m.group(1)} root of {_trim(v)} is {_trim(round(root, 10))}."
    return None


def _calculus_and_algebra(t: str) -> str | None:
    sp = _sympy()
    x = sp.Symbol("x")

    def var_of(expr, said: str):
        m = re.search(r"\b(?:with respect to|wrt|for)\s+([a-z])\b", said)
        if m:
            return sp.Symbol(m.group(1))
        free = sorted(expr.free_symbols, key=lambda s: (s.name != "x", s.name))
        return free[0] if free else x

    m = re.search(r"\b(?:derivative|differentiate|d/dx)\s+(?:of\s+)?(.+?)(?:\s+with respect to\s+[a-z])?$", t)
    if m:
        expr = _parse(to_expression(m.group(1)))
        v = var_of(expr, t)
        result = sp.simplify(sp.diff(expr, v))
        return f"The derivative is {_speak_expr(result)}.", f"d/d{v} [{_pretty(expr)}] = {_pretty(result)}"
    m = re.search(r"\b(?:integral|integrate|antiderivative)\s+(?:of\s+)?(.+?)(?:\s+from\s+(\S+)\s+to\s+(\S+))?(?:\s+d[a-z])?$", t)
    if m:
        expr = _parse(to_expression(m.group(1)))
        v = var_of(expr, t)
        if m.group(2):
            lo, hi = _parse(to_expression(m.group(2))), _parse(to_expression(m.group(3)))
            result = sp.integrate(expr, (v, lo, hi))
            return f"The integral from {_trim(float(lo))} to {_trim(float(hi))} is {_say_number(result)}.", f"∫ {_pretty(expr)} d{v} from {lo} to {hi} = {_pretty(result)}"
        result = sp.integrate(expr, v)
        return f"The integral is {_speak_expr(result)}, plus a constant.", f"∫ {_pretty(expr)} d{v} = {_pretty(result)} + C"
    m = re.search(r"\blimit\s+(?:of\s+)?(.+?)\s+as\s+([a-z])\s+(?:approaches|goes to|->|tends to)\s+(.+)$", t)
    if m:
        expr = _parse(to_expression(m.group(1)))
        target = m.group(3).strip()
        point = sp.oo if "infinity" in target else -sp.oo if "negative infinity" in target else _parse(to_expression(target))
        result = sp.limit(expr, sp.Symbol(m.group(2)), point)
        return f"The limit is {_say_number(result)}.", f"lim {_pretty(expr)} = {_pretty(result)}"
    m = re.search(r"\b(?:sum|summation)\s+of\s+(.+?)\s+(?:for\s+([a-z])\s+)?from\s+(\S+)\s+to\s+(\S+)$", t)
    if m:
        expr = _parse(to_expression(m.group(1)))
        v = sp.Symbol(m.group(2)) if m.group(2) else var_of(expr, t)
        hi = sp.oo if "infinity" in m.group(4) else _parse(to_expression(m.group(4)))
        result = sp.summation(expr, (v, _parse(to_expression(m.group(3))), hi))
        return f"The sum is {_say_number(result)}.", f"Σ {_pretty(expr)} = {_pretty(result)}"
    m = re.search(r"\b(factor|expand|simplify)\s+(.+)$", t)
    if m and re.search(r"[a-z]", m.group(2).replace("x", "x")):
        expr = _parse(to_expression(m.group(2)))
        result = {"factor": sp.factor, "expand": sp.expand, "simplify": sp.simplify}[m.group(1)](expr)
        return f"{m.group(1).title()}ed, that's {_speak_expr(result)}.".replace("Simplifyed", "Simplified").replace("Factored", "Factored"), f"{_pretty(expr)} → {_pretty(result)}"
    m = re.search(r"\bdeterminant of\s+(\[.+\])", t)
    if m:
        matrix = sp.Matrix(sp.sympify(m.group(1)))
        result = matrix.det()
        return f"The determinant is {_say_number(result)}.", f"det = {result}"
    # equations / systems / inequalities
    body = re.sub(r"^(?:solve|what is|find|calculate|work out)\s+(?:for\s+[a-z]\s+)?(?:in\s+)?", "", t)
    if "=" in to_expression(body) or re.search(r"[<>]|less than|greater than", body):
        parts = re.split(r"\s*(?:,|;|\band\b)\s*", body)
        equations = []
        for part in parts:
            expr_text = to_expression(part).replace("greater than or equal to", ">=").replace("less than or equal to", "<=")
            expr_text = expr_text.replace("greater than", ">").replace("less than", "<")
            for op in (">=", "<=", ">", "<", "="):
                if op in expr_text:
                    left, right = expr_text.split(op, 1)
                    lhs, rhs = _parse(left), _parse(right)
                    rel = {"=": sp.Eq, ">=": sp.Ge, "<=": sp.Le, ">": sp.Gt, "<": sp.Lt}[op]
                    equations.append(rel(lhs, rhs))
                    break
        if not equations:
            return None
        symbols = sorted(set().union(*[e.free_symbols for e in equations]), key=lambda s: (s.name != "x", s.name))
        if not symbols:
            ok = all(bool(e) for e in equations)
            return ("Yes, that's true." if ok else "No, that's not true."), None
        if any(not isinstance(e, sp.Equality) for e in equations):
            v = symbols[0]
            region = sp.Intersection(*[sp.solveset(e, v, sp.S.Reals) for e in equations])
            return f"The answer is {_speak_region(v, region)}.", _pretty(region)
        solutions = sp.solve(equations, symbols, dict=True)
        if not solutions:
            return "There's no solution to that.", None
        spoken = []
        for sol in solutions[:4]:
            spoken.append(", ".join(f"{k} equals {_say_number(v)}" for k, v in sol.items()))
        lead = "The answer is " if len(solutions) == 1 else "The answers are "
        return lead + " or ".join(spoken) + ".", " | ".join(str(s) for s in solutions)
    return None


def _plain(t: str) -> str | None:
    """Ordinary calculations with functions: 'sqrt(2) * pi', '2^10 / 7', 'e^3'."""
    expr_text = to_expression(re.sub(r"^(?:what is|whats|calculate|compute|evaluate|work out|how much is)\s+", "", t))
    if not re.search(r"\d", expr_text) or re.search(r"[a-df-hj-oq-z]", re.sub(r"sqrt|pi|cbrt|log|ln|sin|cos|tan|exp", "", expr_text)):
        return None
    value = _parse(expr_text)
    if value.free_symbols:
        return None
    return f"That's {_say_number(sp_n(value))}."


def sp_n(value):
    return value if getattr(value, "is_Integer", False) or getattr(value, "is_Rational", False) else value


_ORDER = (_temperature, _percent, _stats, _number_facts, _geometry, _trig_log_root, _calculus_and_algebra, _plain)

_ADVANCED_RE = re.compile(
    r"\b(derivative|differentiate|integral|integrate|antiderivative|limit|summation|sum of|factor|expand|simplify|"
    r"solve|equation|average|mean|median|mode|standard deviation|std dev|variance|range of|prime|factori[sz]ation|divisors|"
    r"gcd|gcf|lcm|greatest common|least common|choose|permutations?|combinations?|factorial|sine|cosine|tangent|sin|cos|tan|"
    r"arcsin|arccos|arctan|log|logarithm|ln|root of|square root|cube root|area of|circumference|perimeter|volume of|"
    r"surface area|hypotenuse|distance between|percent|percentage|fahrenheit|celsius|kelvin|determinant|matrix|pi)\b"
)


def looks_advanced(text: str) -> bool:
    t = " ".join(str(text or "").lower().split())
    if looks_like_equation(t):
        return True
    if not _ADVANCED_RE.search(t):
        return False
    # needs something to calculate with: a number or a math variable expression
    return bool(re.search(r"\d|\b[xyz]\b|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\b", t))


def looks_like_equation(text: str) -> bool:
    """'x squared minus 5x plus 6 equals 0', '2x + 3 > 7', 'x + y = 10 and x - y = 2'."""
    t = " ".join(str(text or "").lower().split())
    return bool(re.search(r"=|\bequals\b|[<>]|\bless than\b|\bgreater than\b", t) and re.search(r"\b[a-z]\b|\d[a-z]\b", t)
                and not re.search(r"\b(?:remind|weather|minutes|hours)\b", t))


def solve_advanced(text: str) -> tuple[str, str, str] | None:
    """(what to say, exact form for the console, kind of math) or None if this isn't something it handles."""
    t = " ".join(str(text or "").lower().replace("’", "'").split()).rstrip("?.! ")
    t = re.sub(r"^(?:hey silva|silva|okay|ok|so|um|can you|could you|please|tell me|what's|whats|what is)\s+", "", t)
    for solver in _ORDER:
        try:
            result = _run_limited(solver, t)
        except MathTimeout:
            return "That one is taking too long to work out, so I stopped it to keep the PC fast.", "", "advanced"
        except ValueError as exc:
            if "too big" in str(exc):
                return str(exc), "", "advanced"
            continue
        except Exception:
            continue
        if result:
            spoken, exact = result if isinstance(result, tuple) else (result, "")
            return spoken, exact or "", _category(solver, t)
    return None


def _category(solver, t: str) -> str:
    if solver is _calculus_and_algebra:
        return "calculus" if re.search(r"\b(derivative|differentiate|integral|integrate|antiderivative|limit|sum|summation)\b", t) else "algebra"
    return {
        "_temperature": "unit_conversion", "_percent": "percent", "_stats": "statistics", "_number_facts": "number_theory",
        "_geometry": "geometry", "_trig_log_root": "trig_log", "_plain": "expression",
    }.get(solver.__name__, "advanced")


# ---------------------------------------------------------------- word problems

_WORD_PROBLEM_RE = re.compile(
    r"\b(how (?:many|much|far|long|fast|old)|what(?:'s| is) the (?:total|cost|price|speed|distance|time|difference)|"
    r"if (?:a|an|i|you|he|she|they|we)\b|left over|in total|altogether|each)\b"
)


def is_word_problem(text: str) -> bool:
    t = str(text or "").lower()
    return len(re.findall(r"\d+(?:\.\d+)?", t)) >= 2 and bool(_WORD_PROBLEM_RE.search(t)) and len(t.split()) >= 7


def solve_word_problem(text: str) -> tuple[str, str] | None:
    """The small local coding model turns the words into ONE math expression; SymPy does the math.
    (Language models are bad at arithmetic, so they never do the arithmetic here.)"""
    try:
        import requests

        from silva.commands.coding_tutor import _settings
        from silva.commands.ollama_limits import OllamaGuard, performance

        perf = performance()
        prompt = (
            "Turn this word problem into ONE Python math expression that computes the answer, using only numbers, "
            "+ - * / ** ( ) and the functions sqrt, log, sin, cos, pi. Then on the next line write the unit of the answer. "
            "Reply with exactly two lines and nothing else.\n\nProblem: " + text
        )
        with OllamaGuard(perf):
            response = requests.post(
                f"{_settings()['url']}/api/generate",
                json={"model": perf["model"], "prompt": prompt, "stream": False, "keep_alive": "1m",
                      "options": __import__("silva.gpu_policy", fromlist=["x"]).ollama_options(
                          {"num_thread": perf["threads"], "num_predict": 60, "temperature": 0}, perf["model"])},
                timeout=(5, 60),
            )
        response.raise_for_status()
        lines = [l.strip().strip("`") for l in str(response.json().get("response") or "").splitlines() if l.strip().strip("`")]
        lines = [l for l in lines if not l.lower().startswith("python")]
        if not lines:
            return None
        expression = lines[0].split("=")[-1].strip()
        if not re.fullmatch(r"[\d\s+\-*/().,a-z_]*", expression.lower()) or not re.search(r"\d", expression):
            return None
        value = _run_limited(lambda: _parse(expression).evalf(15))
        unit = lines[1] if len(lines) > 1 and len(lines[1]) < 30 else ""
        return f"The answer is {_trim(float(value))} {unit}".strip() + ".", f"{expression} = {_trim(float(value))}"
    except Exception:
        return None
