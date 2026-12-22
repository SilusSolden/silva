"""Every kind of thing Silva knows by name: about 32,000 kinds of objects, foods, plants, animals and
materials (from WordNet, plus everyday modern things like game controllers, USB cables and multimeters),
and with colours, materials, sizes and finishes over 3 million names.

She uses it when you tell her what you're holding:
  - to pull the name apart: "an orange golf ball" -> a golf ball, colour orange
  - to catch a mishear: she heard "gold ball", and "golf ball" is a real thing, so that's what you meant
Nothing here is downloaded or online; the list ships with Silva (items.txt.gz, about 160 KB).
WordNet 3.0 (c) Princeton University, used under the WordNet licence.
"""

from __future__ import annotations

import difflib
import gzip
import re
from pathlib import Path

DATA = Path(__file__).with_name("items.txt.gz")

COLOURS = ("red", "orange", "yellow", "green", "blue", "purple", "violet", "pink", "brown", "black", "white", "grey", "gray",
           "silver", "gold", "golden", "beige", "tan", "cream", "navy", "teal", "turquoise", "cyan", "magenta", "maroon",
           "lime", "olive", "peach", "coral", "lavender", "mint", "bronze", "copper", "rose", "neon", "dark", "light",
           "bright", "pale", "multicoloured", "multicolored", "rainbow", "camo", "clear", "transparent")
MATERIALS = ("wooden", "wood", "metal", "metallic", "steel", "stainless steel", "aluminium", "aluminum", "iron", "brass",
             "plastic", "glass", "ceramic", "porcelain", "rubber", "leather", "fabric", "cloth", "cotton", "wool", "paper",
             "cardboard", "stone", "marble", "carbon fiber", "carbon fibre", "foam", "silicone", "nylon", "vinyl", "titanium")
SIZES = ("tiny", "small", "little", "mini", "medium", "big", "large", "huge", "giant", "long", "short")
FINISHES = ("shiny", "matte", "glossy", "striped", "spotted", "plain", "checkered", "patterned", "old", "new", "broken",
            "used", "dirty", "clean", "round", "square")
_DESCRIBERS = set(COLOURS) | set(SIZES) | set(FINISHES) | {m for m in MATERIALS if " " not in m}

_KINDS: dict[str, str] = {}
_BY_WORDS: dict[int, list[str]] = {}   # everyday things only: a mishear is only "fixed" to a common thing, never an obscure word


def kinds() -> dict[str, str]:
    """{name: family} for every kind of thing she knows, loaded once."""
    if not _KINDS:
        try:
            with gzip.open(DATA, "rt", encoding="utf-8") as f:
                for line in f:
                    name, family, everyday = (line.rstrip("\n").split("\t") + ["", ""])[:3]
                    if name:
                        _KINDS[name] = family or "thing"
                        if everyday == "1":
                            _BY_WORDS.setdefault(len(name.split()), []).append(name)
        except OSError:
            pass
    return _KINDS


def counts() -> tuple[int, int]:
    """(kinds of things, names with colours/materials/sizes/finishes): about 32 thousand and over 3 million."""
    n = len(kinds())
    return n, n * (1 + len(COLOURS) + len(MATERIALS) + len(SIZES) + len(FINISHES))


def known(name: str) -> bool:
    return _norm(name) in kinds()


def _norm(text: str) -> str:
    text = str(text or "").lower().replace("-", " ")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        return word[:-1]
    return word


def kind_of(core: str) -> str:
    """The known kind at the end of a name: "my old xbox controller" -> "xbox controller"."""
    table = kinds()
    words = core.split()
    for size in (3, 2, 1):
        if len(words) >= size:
            tail = " ".join(words[-size:])
            for option in (tail, " ".join(words[-size:-1] + [_singular(words[-1])])):
                if option in table:
                    return option
    return ""


def close_kind(phrase: str, cutoff: float = 0.84) -> str:
    """A real thing that sounds like what she heard: "gold ball" -> "golf ball", "multi meter" -> "multimeter"."""
    phrase = _norm(phrase)
    if not phrase or phrase in kinds():
        return phrase if phrase in kinds() else ""
    pool = _BY_WORDS.get(len(phrase.split()), []) + _BY_WORDS.get(1, []) if " " in phrase else _BY_WORDS.get(1, [])
    first = phrase[0]
    pool = [p for p in pool if p[0] == first and abs(len(p) - len(phrase)) <= 2]
    best = difflib.get_close_matches(phrase, pool, n=1, cutoff=cutoff)
    return best[0] if best else ""


def parse(raw: str) -> dict:
    """"an orange and gold ball" -> {"name": "orange golf ball", "kind": "golf ball", "colours": ["orange"],
    "fixed": ("gold ball", "golf ball"), ...}. "my multimeter" keeps "my". Unknown things are kept as you said them."""
    text = _norm(raw)
    mine = text.startswith("my ")
    text = re.sub(r"^(?:my|a|an|the|some|this|that|one|another) ", "", text)
    words = text.split()
    colours, material, size, finish = [], "", "", []
    while words:
        two = " ".join(words[:2])
        w = words[0]
        if two in MATERIALS and " " in two:
            material, words = two, words[2:]
        elif w in COLOURS:
            colours.append(w)
            words = words[1:]
            if words and words[0] in ("and", "n", "&") and len(words) > 1 and words[1] in COLOURS:
                words = words[1:]  # "orange and gold": both colours
        elif w in MATERIALS:
            material, words = w, words[1:]
        elif w in SIZES:
            size, words = w, words[1:]
        elif w in FINISHES:
            finish.append(w)
            words = words[1:]
        else:
            break
    core = " ".join(words)
    fixed = None
    if not core and colours:  # "an orange": the colour word was the thing itself
        core = colours.pop()
    if core and " " in core and core.replace(" ", "") in kinds():  # "multi meter" -> "multimeter"
        core = core.replace(" ", "")
    kind = kind_of(core) if core else ""
    if core and colours and kinds():
        # she may have heard a word of the name as a colour: "gold ball" was "golf ball"
        joined = f"{colours[-1]} {core}"
        if joined not in kinds() and len(core.split()) <= 2:
            near = close_kind(joined, 0.86)
            if near and near.endswith(core.split()[-1]) and near != core:
                fixed, core, kind = (joined, near), near, near
                colours.pop()
    if core and kind and kind != core and len(kind.split()) == 1 and len(core.split()) == 2 and kinds():
        # "goat ball": "ball" is known, "goat ball" isn't, and "golf ball" sounds close: she misheard the first word
        near = close_kind(core, 0.74)
        if near and near.endswith(kind) and near != core:
            fixed, core, kind = (core, near), near, near
    if core and not kind and kinds():
        near = close_kind(core)
        if near:
            fixed, core, kind = (core, near), near, near
    parts = (["my"] if mine else []) + [size] * bool(size) + finish + colours + [material] * bool(material) + [core]
    name = " ".join(p for p in parts if p).strip()
    return {"name": name, "kind": kind, "core": core, "colours": colours, "material": material, "size": size,
            "finish": finish, "fixed": fixed, "known": bool(kind), "family": kinds().get(kind, "")}
