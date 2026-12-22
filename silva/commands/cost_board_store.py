"""Cost boards: the saved data behind the ring chart window (silva/gui/cost_board.py).

Each board is one small file in ~/.silva/boards/<name>.json (other people's profiles get
their own folder, ~/.silva/boards/users/<name>/), so you can keep as many as you like (a patio, a PC build, a grocery run, system levels...). Nothing here uses the
graphics card; it's just numbers in a text file.

Voice or typing, for example:
  "open the cost board"                     "new cost board called patio"
  "add concrete 378 to the board"           "add labor and finishing $960"
  "change concrete to 400"                  "remove labor from the board"
  "open the patio board"                    "list my boards"
  "rename the board to backyard"            "make the board see-through" / "make the board solid"
  "what's the total on the board"           "close the cost board"
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from silva.config import CONFIG_DIR

BOARDS_DIR = CONFIG_DIR / "boards"
ACTIVE_FILE = BOARDS_DIR / "_active.json"
_OWNER_DIR = CONFIG_DIR / "boards"


def use_user(user_id: str = "", *, owner: bool = True) -> None:
    """Each person gets their own boards. The owner's live in ~/.silva/boards,
    everyone else's in ~/.silva/boards/users/<their name>, so family members
    never see or change each other's boards."""
    global BOARDS_DIR, ACTIVE_FILE
    if owner or not str(user_id or "").strip():
        BOARDS_DIR = _OWNER_DIR
    else:
        BOARDS_DIR = _OWNER_DIR / "users" / slug(user_id)
    ACTIVE_FILE = BOARDS_DIR / "_active.json"

# Easy-to-tell-apart colors on a dark background (the first two match your picture).
PALETTE = (
    "#a8d8ff", "#ff6a1a", "#7ee081", "#c792ea", "#ffd166", "#4dd0e1", "#ff8fab", "#b0bec5",
    "#f4a261", "#90be6d", "#9fa8ff", "#e76f51", "#43aa8b", "#f9c74f", "#ef476f", "#06d6a0",
)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(name or "board").lower()).strip("-")[:48] or "board"


def board_path(name: str) -> Path:
    return BOARDS_DIR / f"{slug(name)}.json"


def new_board(name: str = "Cost board") -> dict:
    return {
        "name": str(name or "Cost board").strip()[:60],
        "label": "Total cost",
        "unit": "$",
        "items": [],
        "transparent": False,
        "updated": time.time(),
    }


def clean_item_name(name: str) -> str:
    """One line, no doubled spaces, no store clutter ("10K+ bought last week")."""
    text = " ".join(str(name or "").split())
    text = _CLUTTER.sub(" ", text)
    return " ".join(text.split()).strip(" -|,:")[:60] or "Item"


_CLUTTER = re.compile(
    r"\b\d+(?:\.\d+)?[kKmM]?\+?\s+bought\s+in\s+(?:the\s+)?past\s+(?:week|month|year)\b|"
    r"\b\d+(?:\.\d+)?[kKmM]?\+?\s+bought\s+(?:last|this)\s+(?:week|month)\b|"
    r"\bbought\s+(?:last|this|in the past)\s+(?:week|month)\b|\b\d+(?:\.\d+)?[kKmM]\+(?=\s|$)|"
    r"\b(?:best\s*seller|amazon'?s\s+choice|overall\s+pick|limited\s+time\s+deal|sponsored|climate\s+pledge\s+friendly)\b",
    re.I,
)


def load_board(name: str) -> dict:
    try:
        data = json.loads(board_path(name).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            for item in data["items"]:  # names saved before this cleanup (could hold line breaks)
                if isinstance(item, dict) and "name" in item:
                    item["name"] = clean_item_name(item["name"])
            return data
    except (OSError, ValueError):
        pass
    return new_board(name)


def save_board(board: dict) -> Path:
    BOARDS_DIR.mkdir(parents=True, exist_ok=True)
    board["updated"] = time.time()
    path = board_path(board.get("name") or "board")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(board, indent=2), encoding="utf-8")
    tmp.replace(path)  # never leaves a half-written file
    return path


def list_boards() -> list[str]:
    names = []
    for path in sorted(BOARDS_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        try:
            names.append(str(json.loads(path.read_text(encoding="utf-8")).get("name") or path.stem))
        except (OSError, ValueError):
            continue
    return names


def active_name() -> str:
    try:
        return str(json.loads(ACTIVE_FILE.read_text(encoding="utf-8")).get("name") or "Cost board")
    except (OSError, ValueError):
        return "Cost board"


def set_active(name: str, command: str = "") -> None:
    BOARDS_DIR.mkdir(parents=True, exist_ok=True)
    info = {"name": name, "at": time.time()}
    if command:
        info["command"] = command  # "sheet": an open window jumps to its typing box
    ACTIVE_FILE.write_text(json.dumps(info), encoding="utf-8")


def next_color(board: dict) -> str:
    used = {str(i.get("color")) for i in board.get("items", [])}
    for color in PALETTE:
        if color not in used:
            return color
    return PALETTE[len(board.get("items", [])) % len(PALETTE)]


def find_item(board: dict, name: str) -> dict | None:
    want = " ".join(str(name or "").lower().split())
    items = board.get("items", [])
    for item in items:
        if str(item.get("name", "")).lower() == want:
            return item
    for item in items:  # "labor" finds "Labor & finishing"
        if want and (want in str(item.get("name", "")).lower() or str(item.get("name", "")).lower() in want):
            return item
    return None


def add_item(board: dict, name: str, value: float, details: str = "") -> dict:
    found = find_item(board, name)
    if found is not None and str(found.get("name", "")).lower() == " ".join(name.lower().split()):
        found["value"] = float(value)
        if details:
            found["details"] = details
        board["last"] = found["name"]
        return found
    item = {"name": clean_item_name(name), "value": float(value), "color": next_color(board), "details": " ".join(str(details or "").split())[:300]}
    board.setdefault("items", []).append(item)
    board["last"] = item["name"]  # so "edit that" / "change it to 80" knows which one
    return item


_THAT = {"that", "it", "this", "that one", "this one", "the last one", "last one", "the last item", "last item",
         "the one i just added", "what i just added", "the last thing", "that item", "this item"}


def is_that(name: str) -> bool:
    return " ".join(str(name or "").lower().split()) in _THAT


def last_item(board: dict) -> dict | None:
    """The item added or changed most recently."""
    name = board.get("last")
    found = find_item(board, name) if name else None
    if found is None and board.get("items"):
        found = board["items"][-1]
    return found


def rename_item(board: dict, item: dict, new_name: str) -> str:
    """Give an item a new name (keeps its color, amount and details). Returns the old name."""
    old = str(item.get("name", ""))
    item["name"] = clean_item_name(new_name) if str(new_name or "").strip() else old
    board["last"] = item["name"]
    return old


# ---------------------------------------------------------------- how many of an item

def item_qty(item: dict) -> int:
    try:
        return max(1, int(item.get("qty") or 1))
    except (TypeError, ValueError):
        return 1


def item_each(item: dict) -> float:
    """Price (or amount) of one. Items made before quantities existed: their whole amount."""
    if item.get("each") is not None:
        try:
            return float(item["each"])
        except (TypeError, ValueError):
            pass
    return float(item.get("value") or 0) / item_qty(item)


def set_qty(item: dict, count: int) -> int:
    """How many of this item; the amount becomes price each x count. Never below 1
    (delete the item to take it off)."""
    each = item_each(item)
    count = max(1, min(9999, int(count)))
    item["each"] = round(each, 4)
    item["qty"] = count
    item["value"] = round(each * count, 2)
    return count


def set_each(item: dict, each: float) -> None:
    item["each"] = round(float(each), 4)
    item["value"] = round(float(each) * item_qty(item), 2)


def remove_item(board: dict, name: str) -> dict | None:
    found = find_item(board, name)
    if found is not None:
        board["items"].remove(found)
        if board.get("last") == found.get("name"):
            board.pop("last", None)
    return found


def total(board: dict) -> float:
    return sum(max(0.0, float(i.get("value") or 0)) for i in board.get("items", []))


def money(value: float, unit: str = "$") -> str:
    if unit == "%":
        return f"{value:,.0f}%" if float(value).is_integer() else f"{value:,.1f}%"
    if unit in ("$", "€", "£", "¥"):
        return f"{unit}{value:,.0f}" if float(value).is_integer() else f"{unit}{value:,.2f}"
    return f"{value:,.0f} {unit}".strip() if float(value).is_integer() else f"{value:,.2f} {unit}".strip()


# ---------------------------------------------------------------- understanding what you say

_BOARD = r"(?:cost |price |budget |pie |ring |donut )?(?:board|chart|graph|sheet|tracker)"
_NUM = r"\$?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:dollars|bucks|usd|percent|%)?"
_WORDS_TO_DROP = re.compile(r"\b(?:to|on|in|into|onto)\s+(?:the|my)\s+" + _BOARD + r"\b", re.I)


def _clean_name(text: str) -> str:
    text = _WORDS_TO_DROP.sub("", text)
    text = re.sub(r"\b(?:for|at|costs?|is|was|priced at|that costs|of)\s*$", "", text.strip(), flags=re.I)
    text = re.sub(r"^(?:(?:onto|into|to|on)\s+(?:the|my|this)\s+(?:list\s+|board\s+|graph\s+|chart\s+)?)", "", text.strip(), flags=re.I)
    text = re.sub(r"^(?:a|an|the|some|only|just)\s+", "", text.strip(), flags=re.I)
    text = re.sub(r"\s+(?:instead|please|then|now)$", "", text.strip(), flags=re.I)
    return " ".join(text.strip(" .,:;-").split())


def _exact_unit(text: str) -> str | None:
    from silva.commands.board_units import _INDEX

    said = " ".join(str(text or "").lower().replace("-", " ").split()).strip(" .")
    said = re.sub(r"^(?:the\s+|use\s+|using\s+)", "", said)
    for name, symbol in _INDEX:
        if said == name:
            return symbol
    return None


def _parse_unit_change(low: str, *, mentions: bool, board_open: bool) -> dict | None:
    """ "change the graph to fluid ounces", "show it in liters", "measure in pounds",
    "set the units to kilograms", "use gallons on the board" """
    patterns = (
        r"^(?:change|switch|set|convert|turn|make)\s+(?:the\s+|this\s+|my\s+)?(?:(?:board|graph|chart|sheet)\s*(?:'s\s+)?)?(?:units?|measurement)?\s*(?:to|into|over to)\s+(.+)$",
        r"^(?:change|switch|set|convert|turn|make)\s+(?:it|everything)\s+(?:to|into|over to)\s+(.+)$",
        r"^(?:show|measure|put|display)\s+(?:it|this|everything|the (?:board|graph|chart|sheet))?\s*(?:in|as)\s+(.+)$",
        r"^(?:use|measure in)\s+(.+?)(?:\s+(?:on|for)\s+(?:the|this|my)\s+(?:board|graph|chart|sheet))?$",
    )
    for pattern in patterns:
        m = re.match(pattern, low)
        if not m:
            continue
        symbol = _exact_unit(m.group(1))
        if symbol and (mentions or board_open or "unit" in low):
            return {"action": "unit", "unit": symbol}
    return None


_COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a dozen": 12, "dozen": 12,
                "a couple": 2, "couple": 2, "a few": 3, "twenty": 20, "fifteen": 15}
_COUNT = r"(\d{1,4}|a dozen|a couple|a few|an|a|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|dozen|couple)"


def _count(word: str) -> int:
    word = str(word or "").strip().lower()
    return int(word) if word.isdigit() else _COUNT_WORDS.get(word, 1)


def _parse_quantity(said: str, low: str, *, mentions: bool, board_open: bool) -> dict | None:
    """ "add 2 more concrete", "increase concrete by 3", "decrease lumber by one",
    "set the quantity of concrete to 5", "make it 4 of those", "take one concrete off" """
    if not (mentions or board_open):
        return None

    def piece(m, group) -> str:
        return _clean_name(said[m.start(group): m.end(group)])

    m = re.match(r"^(?:add|put|get|buy|need)\s+" + _COUNT + r"\s+more\s+(?:of\s+)?(?:the\s+)?(?:bags?\s+of\s+|boxes\s+of\s+|pieces\s+of\s+)?(.+?)(?:\s+(?:to|on)\s+(?:the|my)\s+" + _BOARD + r")?$", low)
    if m:
        return {"action": "qty", "item": piece(m, 2), "change": _count(m.group(1))}
    m = re.match(r"^(?:increase|raise|bump up|bump|up)\s+(?:the\s+)?(?:quantity\s+of\s+|count\s+of\s+)?(.+?)\s+by\s+" + _COUNT + r"$", low)
    if m:
        return {"action": "qty", "item": piece(m, 1), "change": _count(m.group(2))}
    m = re.match(r"^(?:decrease|lower|reduce|drop|cut)\s+(?:the\s+)?(?:quantity\s+of\s+|count\s+of\s+)?(.+?)\s+by\s+" + _COUNT + r"$", low)
    if m:
        return {"action": "qty", "item": piece(m, 1), "change": -_count(m.group(2))}
    m = re.match(r"^(?:take|remove)\s+" + _COUNT + r"\s+(?:of\s+)?(?:the\s+)?(.+?)\s+(?:off|away|out)(?:\s+(?:of|from)\s+(?:the|my)\s+" + _BOARD + r")?$", low)
    if m:
        return {"action": "qty", "item": piece(m, 2), "change": -_count(m.group(1))}
    m = re.match(r"^(?:set|change|make|put)\s+(?:the\s+)?(?:quantity|qty|count|number|amount)\s+(?:of\s+)?(.+?)\s+(?:to|at)\s+" + _COUNT + r"$", low) \
        or re.match(r"^(?:set|change|make|put)\s+(.+?)(?:'s)?\s+(?:quantity|qty|count)\s+(?:to|at)\s+" + _COUNT + r"$", low)
    if m:
        return {"action": "qty", "item": piece(m, 1), "count": _count(m.group(2))}
    m = re.match(r"^(?:make\s+(?:it|that)|i (?:need|want))\s+" + _COUNT + r"\s+of\s+(?:those|them|that|these)$", low)
    if m:
        return {"action": "qty", "item": "that", "count": _count(m.group(1))}
    return None


def _parse_picture(low: str, *, mentions: bool, board_open: bool) -> dict | None:
    """ "add the screenshot to the graph", "read this picture into the board" """
    if re.search(r"\b(?:screenshot|screen shot|picture|photo|image|pic)\b", low) and (mentions or board_open) \
            and re.match(r"^(?:add|read|scan|put|use|grab|take|load|import)\b", low):
        return {"action": "picture"}
    return None


def _parse_live_price(said: str, low: str, *, mentions: bool, board_open: bool) -> dict | None:
    """ "track the price of concrete", "keep concrete at market price", "stop tracking concrete",
    "check the prices now" """
    def piece(m, group) -> str:
        return said[m.start(group): m.end(group)].strip() if m.group(group) else ""

    m = re.match(r"^(?:track|watch|follow|keep (?:an eye on|up with)|live update|auto update)\s+(?:the\s+)?(?:market\s+|live\s+)?prices?\s+(?:of|for|on)\s+(.+?)"
                 r"(?:\s+(?:live|online|from the (?:internet|web)|on the (?:board|graph|chart)))?"
                 r"(?:\s+(?:as|using|by searching(?: for)?|search(?:ing)? for|called)\s+(.+))?$", low)
    if not m:
        m = re.match(r"^keep\s+(.+?)\s+(?:at|on|up to date with|matched to|tied to)\s+(?:the\s+)?(?:market|live|current)\s+prices?()$", low)
    if not m:
        m = re.match(r"^(?:make|set)\s+(.+?)\s+(?:a\s+|to\s+)?(?:live|market)\s+prices?()$", low)
    if m:
        item = _clean_name(piece(m, 1))
        return {"action": "track", "item": item, "query": piece(m, 2)} if item else None
    m = re.match(r"^(?:stop|quit|don't|do not|no longer)\s+(?:tracking|watching|following|live updating|auto updating|updating)\s+(?:the\s+)?(?:market\s+|live\s+)?(?:prices?\s+(?:of|for|on)\s+)?(.+)$", low)
    if m and (mentions or board_open or "price" in low or is_that(m.group(1))):
        item = _clean_name(piece(m, 1))
        return {"action": "untrack", "item": item} if item else None
    if re.match(r"^(?:check|refresh|update|look up)\s+(?:the\s+|my\s+|all\s+(?:the\s+)?)?(?:market\s+|live\s+)?prices(?:\s+(?:now|on the (?:board|graph|chart)|online))?$", low):
        return {"action": "check_prices"}
    if re.match(r"^(?:which|what)\s+(?:items?|things?|prices)\s+(?:are|am i)\s+(?:you\s+)?(?:tracking|watching|live)", low):
        return {"action": "list_tracked"}
    return None


def split_unit_from_name(name: str) -> tuple[str, str | None]:
    """ "water in fluid ounces" -> ("water", "fl oz")."""
    m = re.match(r"^(.*?)\s+(?:in|measured in|using|for)\s+(.+)$", str(name or ""), re.I)
    if m and m.group(1).strip():
        symbol = _exact_unit(m.group(2))
        if symbol:
            return m.group(1).strip(), symbol
    return str(name or ""), None


_EDIT_VERB = r"(?:edit|change|rename|fix|update|correct|switch|make|set)"
_TO = r"(?:to be|to say|to read|to just be|to only be|to|as|into|so (?:it|that it) (?:says|reads|is)|so it's)"


def _parse_edit(said: str, low: str, *, mentions: bool, board_open: bool) -> dict | None:
    """ "edit that to be only concrete", "rename concrete to ground floor concrete",
    "change the name of it to concrete", "call it concrete instead", "change that to 80".
    'that' / 'it' means the item added or changed last. """
    def piece(m, group) -> str:
        return said[m.start(group): m.end(group)].strip()

    target = new = ""
    m = re.match(r"^" + _EDIT_VERB + r"\s+(?:the\s+)?name\s+(?:of\s+)?(.+?)\s+" + _TO + r"\s+(.+)$", low)
    if m:
        target, new = piece(m, 1), piece(m, 2)
    if not m:
        m = re.match(r"^" + _EDIT_VERB + r"\s+(.+?)(?:'s|s)?\s+name\s+" + _TO + r"\s+(.+)$", low)
        if m and is_that(m.group(1)):
            target, new = piece(m, 1), piece(m, 2)
        else:
            m = None
    if not m:
        m = re.match(r"^" + _EDIT_VERB + r"\s+(.+?)\s+" + _TO + r"\s+(.+)$", low)
        if m:
            target, new = piece(m, 1), piece(m, 2)
    if not m:
        m = re.match(r"^(?:make|set|put)\s+(it|that|this(?: one)?|that one|the last one)\s+(?:at\s+)?(" + _NUM + r")$", low)
        if m:
            target, new = piece(m, 1), piece(m, 2)
    if not m:
        m = re.match(r"^(?:call|name)\s+(it|that|this(?: one)?|that one)\s+(.+?)(?:\s+instead)?$", low)
        if m:
            target, new = piece(m, 1), piece(m, 2)
    if not m:
        m = re.match(r"^(?:it|that|this)\s+(?:should be|should say|is supposed to be|was supposed to be|needs to be)\s+(?:called\s+|named\s+)?(.+)$", low)
        if m:
            target, new = "that", piece(m, 1)
    if not m or not new:
        return None
    if re.match(r"^(?:the|my|this)\s+(?:board|chart|graph|sheet)$", target.lower()):
        return None  # "rename the board to ..." is handled elsewhere
    target = _WORDS_TO_DROP.sub("", target).strip()
    target = re.sub(r"^(?:the|my)\s+(?:item\s+)?", "", target, flags=re.I).strip() if not is_that(target) else target
    new = re.sub(r"\s+(?:on|in)\s+(?:the|my)\s+" + _BOARD + r"$", "", new, flags=re.I)
    new = re.sub(r"^(?:called|named|be)\s+", "", new, flags=re.I)
    number = re.fullmatch(_NUM, new.lower().strip())
    pointing = is_that(target)
    if not (mentions or board_open or pointing):
        return None
    if number:
        return {"action": "set", "item": target, "value": float(number.group(1).replace(",", "")), "pointing": pointing}
    name = _clean_name(new)
    if not name:
        return None
    return {"action": "rename_item", "item": target, "name": name, "pointing": pointing}


def parse_board_command(text: str, *, board_open: bool = False) -> dict | None:
    """What you want the board to do, or None if this isn't about a board."""
    said = " ".join(str(text or "").strip().split())
    said = re.sub(r"^(?:(?:hey\s+)?silva[,\s]+|ok(?:ay)?[,\s]+|so[,\s]+)?(?:(?:can|could|would|will) you(?: please)?\s+|please\s+)", "", said, flags=re.I)
    said = said.rstrip(".!?")
    low = said.lower()
    mentions = bool(re.search(r"\b(?:board|chart|graph|sheet|tracker)s?\b", low))
    if re.search(r"\b(?:remind|reminder|alarm|timer|o'?clock|\d\s*(?:am|pm)\b)|\bin\s+(?:a|an|\d+)\s+(?:minutes?|hours?|seconds?)\b", low):
        return None  # "add a reminder for 5pm" is not a price
    if not mentions and not board_open:
        return None

    def cut(match, group: int = 1) -> str:
        return said[match.start(group): match.end(group)].strip() if match and match.group(group) else ""

    # "make me a graph sheet", "add a graph sheet", "open a percentage graph sheet called grades"
    m = re.match(r"^(?:can you\s+|please\s+)?(?:make|create|start|add|open|give|set up|build)\s+(?:me\s+|up\s+)?(?:a|an|another|the|my|new|a new)?\s*"
                 r"(percent(?:age)?\s+)?(?:graph|chart|board)\s+sheet(?:\s+for me)?(?:\s+(?:called|named|for)\s+(.+?))?(?:\s+for me)?$", low)
    if m:
        name = cut(m, 2) or ("Percentage sheet" if m.group(1) else "Graph sheet")
        return {"action": "sheet", "name": name, "show": "percent" if m.group(1) else ""}
    # "open the percentage graph", "make a percent chart", "show me a percentage graph"
    m = re.match(r"^(?:can you\s+|please\s+)?(?:open|show|bring up|pull up|load|make|create|start|give)\s+(?:me\s+|up\s+)?(?:the|my|a|an|new|a new)?\s*"
                 r"percent(?:age)?s?\s+(?:graph|chart|board|ring|pie)(?:\s+(?:called|named|for)\s+(.+))?$", low)
    if m:
        return {"action": "open", "name": cut(m) or "Percentage graph", "show": "percent"}
    if (mentions or board_open) and re.search(r"\b(?:show|switch to|change to|use|in)\s+(?:it\s+(?:in|as)\s+|the\s+)?percent(?:age)?s?\b", low):
        return {"action": "view", "show": "percent"}
    if (mentions or board_open) and re.search(r"\b(?:show|switch to|change (?:it )?to|back to|use)\s+(?:it\s+(?:in|as)\s+|the\s+)?(?:amounts?|numbers|values)\b", low):
        return {"action": "view", "show": "amount"}
    m = re.match(r"^(?:make|create|start|open)?\s*(?:a\s+)?new\s+" + _BOARD + r"(?:\s+(?:called|named|for))?\s*(.*)$", low)
    if m:
        return {"action": "new", "name": cut(m) or "New board"}
    if re.match(r"^(?:list|show|what are)\s+(?:all\s+)?(?:my|the)\s+(?:saved\s+)?(?:cost |price |budget )?(?:boards|charts|graphs|sheets)$", low) or low in {"list my boards", "my boards"}:
        return {"action": "list"}
    m = re.match(r"^rename\s+(?:the|this|my)\s+" + _BOARD + r"\s+(?:to|as)\s+(.+)$", low)
    if m:
        return {"action": "rename", "name": cut(m)}
    if mentions and re.search(r"\b(?:see[- ]?through|transparent|glass)\b", low):
        return {"action": "transparent", "on": not re.search(r"\b(?:not|no longer|stop|turn off)\b", low)}
    if mentions and re.search(r"\b(?:solid|opaque)\b", low):
        return {"action": "transparent", "on": False}
    if re.match(r"^(?:close|hide|exit)\s+(?:all|every|each)\s+(?:of\s+)?(?:the\s+|my\s+)?(?:cost |price |budget )?(?:boards|charts|graphs|sheets)(?: windows?)?$", low) \
            or re.match(r"^(?:close|hide)\s+(?:all|everything)$", low) and board_open:
        return {"action": "close_all"}
    m = re.match(r"^(?:close|hide|exit)\s+(?:the|my|this)?\s*(.*?)\s*" + _BOARD + r"(?:\s+window)?$", low)
    if m:
        target = cut(m)
        return {"action": "close", "name": "" if target.lower() in {"", "cost", "price", "budget"} else target}
    if re.search(r"\b(?:what'?s|what is|tell me)\s+(?:the\s+)?total\b", low):
        return {"action": "total"}
    m = re.match(r"^(?:can you\s+|please\s+)?(?:open|show|bring up|pull up|load)\s+(?:up\s+)?(?:me\s+)?(?:the|my|a)?\s*(.*?)\s*" + _BOARD + r"$", low)
    if m:
        target = cut(m)
        if target.lower() in {"cost", "price", "budget", "the", ""}:
            target = ""
        return {"action": "open", "name": target}
    picture = _parse_picture(low, mentions=mentions, board_open=board_open)
    if picture:
        return picture
    quantity = _parse_quantity(said, low, mentions=mentions, board_open=board_open)
    if quantity:
        return quantity
    live = _parse_live_price(said, low, mentions=mentions, board_open=board_open)
    if live:
        return live
    unit = _parse_unit_change(low, mentions=mentions, board_open=board_open)
    if unit:
        return unit
    edit = _parse_edit(said, low, mentions=mentions, board_open=board_open)
    if edit:
        return edit
    m = re.match(r"^(?:remove|delete|take off|take out|drop)\s+(.+?)(?:\s+(?:from|off)\s+(?:the|my)\s+" + _BOARD + r")?$", low)
    if m and (mentions or board_open):
        return {"action": "remove", "item": _clean_name(said[low.index(m.group(1)): low.index(m.group(1)) + len(m.group(1))])}
    m = re.match(r"^(?:change|set|update|make)\s+(.+?)\s+(?:to|at|=)\s+" + _NUM + r"(?:\s+(?:on|in)\s+(?:the|my)\s+" + _BOARD + r")?$", low)
    if m and (mentions or board_open):
        start = low.index(m.group(1))
        return {"action": "set", "item": _clean_name(said[start:start + len(m.group(1))]), "value": float(m.group(2).replace(",", ""))}
    m = re.match(r"^(?:add|put|log|track|include)\s+(.+?)\s+(?:for|at|costs?|=|of|priced at|is)?\s*" + _NUM + r"(.*)$", low)
    if m and (mentions or board_open):
        start = low.index(m.group(1))
        name = _clean_name(said[start:start + len(m.group(1))])
        rest = said[low.index(m.group(2)) + len(m.group(2)):] if m.group(2) in low else ""
        details = _clean_name(re.sub(r"^\s*(?:dollars|bucks|usd|percent)\b|^\s*%", "", rest, flags=re.I))
        if name:
            return {"action": "add", "item": name, "value": float(m.group(2).replace(",", "")), "details": details}
    return None


# ---------------------------------------------------------------- open windows (one per board)
# Each open board window keeps a tiny file in boards/_windows and touches it every couple of
# seconds, so Silva knows which boards are on screen (no process checks needed).

def _windows_dir() -> Path:
    return BOARDS_DIR / "_windows"


def register_window(token: str, name: str) -> None:
    folder = _windows_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{token}.json").write_text(json.dumps({"name": name, "at": time.time()}), encoding="utf-8")


def touch_window(token: str) -> None:
    try:
        os.utime(_windows_dir() / f"{token}.json")
    except OSError:
        pass


def unregister_window(token: str) -> None:
    try:
        (_windows_dir() / f"{token}.json").unlink()
    except OSError:
        pass


def open_windows(max_age: float = 8.0) -> dict[str, str]:
    """{board name: window token} for windows that are open right now."""
    found: dict[str, str] = {}
    folder = _windows_dir()
    if not folder.is_dir():
        return found
    now = time.time()
    for path in folder.glob("*.json"):
        if path.name.startswith("_"):
            continue  # _places.json: where each window was left
        try:
            if now - path.stat().st_mtime > max_age:
                if now - path.stat().st_mtime > 3600:
                    path.unlink()  # left over from a window that was killed
                continue
            found[str(json.loads(path.read_text(encoding="utf-8")).get("name") or "")] = path.stem
        except (OSError, ValueError):
            continue
    return found


def window_place(name: str) -> str:
    try:
        return str(json.loads((_windows_dir() / "_places.json").read_text(encoding="utf-8")).get(slug(name)) or "")
    except (OSError, ValueError):
        return ""


def save_window_place(name: str, geometry: str) -> None:
    path = _windows_dir() / "_places.json"
    try:
        places = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        places = {}
    places[slug(name)] = geometry
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(places), encoding="utf-8")
    except OSError:
        pass


def send_window_command(name: str, command: str) -> None:
    """Tell the window showing this board to do something: close, front, sheet.
    name "*" means every open window."""
    BOARDS_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(json.dumps({"name": active_name() if name == "*" else name, "command": command,
                                       "target": name, "at": time.time()}), encoding="utf-8")
