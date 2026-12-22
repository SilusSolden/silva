"""Read a product screenshot into a graph item: what it is, the price, and how many.

Uses the Windows text reader that's built into Windows (the same one the recipe scanner
uses): fully offline, no AI model, a second or two of work per picture and nothing after.

Works with screenshots of store pages (Home Depot, Lowe's, Amazon, Walmart...), receipts,
or a picture of a price tag. It looks for:
  - the price: the first real price on the page, skipping "save $5", "$4.99 shipping",
    "was $12.99", "$20 off" and monthly payment offers
  - the name: the longest title-like line near the top (not menus, ratings, buttons)
  - how many: "Qty 3" / "Quantity: 3" (otherwise 1)
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

_PRICE = re.compile(r"(?<![\w.])(?:US\s?)?\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d{1,6}(?:\.\d{2})?)(?!\d)")
_SKIP_NEAR = re.compile(
    r"\b(?:ship(?:ping)?|deliver(?:y|ed)?|save|saving|off|was|list|reg(?:ular)?\.?|coupon|rebate|/\s?mo|per month|monthly|"
    r"credit|gift card|subtotal|tax|fee|deposit|core charge|or\s+\$|minimum|orders? (?:over|of)|reward|cashback|cash back)\b",
    re.I,
)
_LIKE_NEAR = re.compile(r"\b(?:price|now|sale|each|/\s?ea|per|buy|our price|today|total)\b", re.I)
_NOT_TITLE = re.compile(
    r"\b(?:add to cart|buy now|sign in|account|search|departments?|out of 5|stars?|reviews?|ratings?|questions?|"
    r"in stock|pickup|delivery|shipping|free|model\s*#|internet\s*#|sku|store sku|item\s*#|qty|quantity|compare|"
    r"share|print|home|cart|menu|see more|details|specifications|sold by|ships from|returns?|warranty|"
    r"https?:|www\.|\.com)\b",
    re.I,
)
_QTY = re.compile(r"\b(?:qty|quantity)\s*[:=]?\s*(\d{1,4})\b", re.I)


def _fix_cents(text: str) -> str:
    """Store pages print cents small and raised: '$6 48' or '$648' can mean $6.48."""
    return re.sub(r"\$\s?(\d{1,4})\s(\d{2})\b", r"$\1.\2", text)


def find_price(text: str) -> float | None:
    text = _fix_cents(text)
    best: tuple[float, int, float] | None = None
    for order, match in enumerate(_PRICE.finditer(text)):
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        line_end = len(text) if line_end < 0 else line_end
        around = text[max(line_start, match.start() - 28): min(line_end, match.end() + 28)]
        if _SKIP_NEAR.search(around):
            continue
        try:
            value = float(match.group(1).replace(",", ""))
        except ValueError:
            continue
        if value <= 0:
            continue
        score = -order + (5 if _LIKE_NEAR.search(around) else 0)
        if best is None or score > best[1]:
            best = (value, score, value)
    return best[0] if best else None


def find_name(text: str) -> str:
    from silva.commands.cost_board_store import _CLUTTER

    candidates: list[str] = []
    for raw in re.split(r"[\r\n\t\v\f\u2028\u2029]+", text):
        line = " ".join(_CLUTTER.sub(" ", raw).split()).strip(" -|•·:")
        if len(line) < 10 or len(line) > 160 or _PRICE.search(line) or _NOT_TITLE.search(line):
            continue
        letters = sum(ch.isalpha() for ch in line)
        if letters < len(line) * 0.55 or len(line.split()) < 2:
            continue
        candidates.append(line)
        if len(candidates) >= 8:
            break
    if not candidates:
        return ""
    name = max(candidates, key=len)
    name = " ".join(name.split())
    if len(name) > 60:
        name = name[:60].rsplit(" ", 1)[0]
    return name.strip(" ,-")


def find_qty(text: str) -> int:
    m = _QTY.search(text)
    try:
        return max(1, min(9999, int(m.group(1)))) if m else 1
    except ValueError:
        return 1


def read_product_text(text: str) -> dict:
    return {"name": find_name(text), "each": find_price(text), "qty": find_qty(text)}


def read_product(image_path: str) -> dict:
    """{"name", "each", "qty", "text"} from a picture. Empty values when it can't tell."""
    try:
        from silva.commands.recipe_scan import read_image_text

        text = read_image_text(str(image_path), name_band=True)
    except Exception:
        text = ""
    found = read_product_text(text or "")
    found["text"] = text or ""
    return found


# ---------------------------------------------------------------- where pictures come from

def _picture_folder() -> Path:
    from silva.commands import cost_board_store as store

    folder = store.BOARDS_DIR / "pictures"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def keep_copy(image_path: str) -> str:
    """A small copy beside the boards, so the item still has its picture later."""
    try:
        from PIL import Image

        dest = _picture_folder() / f"{int(time.time() * 1000)}.jpg"
        with Image.open(image_path) as image:
            image = image.convert("RGB")
            image.thumbnail((900, 900))
            image.save(dest, "JPEG", quality=85)
        return str(dest)
    except Exception:
        try:
            dest = _picture_folder() / Path(image_path).name
            shutil.copyfile(image_path, dest)
            return str(dest)
        except OSError:
            return ""


def clipboard_picture() -> str:
    """A screenshot you just took (Win+Shift+S puts it on the clipboard), saved to a file."""
    try:
        from PIL import Image, ImageGrab

        grabbed = ImageGrab.grabclipboard()
    except Exception:
        return ""
    if isinstance(grabbed, list):  # copied picture files
        for path in grabbed:
            if str(path).lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif")):
                return str(path)
        return ""
    if grabbed is None:
        return ""
    try:
        dest = _picture_folder() / f"clip-{int(time.time() * 1000)}.png"
        grabbed.save(dest, "PNG")
        return str(dest)
    except Exception:
        return ""


def latest_screenshot(max_age_minutes: float = 15) -> str:
    """The newest file in Pictures\\Screenshots, if it's recent."""
    home = Path.home()
    folders = [home / "Pictures" / "Screenshots", home / "OneDrive" / "Pictures" / "Screenshots",
               home / "Videos" / "Captures"]
    newest: tuple[float, Path] | None = None
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                continue
            try:
                stamp = path.stat().st_mtime
            except OSError:
                continue
            if newest is None or stamp > newest[0]:
                newest = (stamp, path)
    if newest and time.time() - newest[0] <= max_age_minutes * 60:
        return str(newest[1])
    return ""


def add_picture_to_board(board: dict, image_path: str, found: dict | None = None) -> tuple[dict | None, str]:
    """Read the picture (or use what was already read) and add or top up the item.
    Returns (item, what to tell you)."""
    from silva.commands import cost_board_store as store

    found = found if found is not None else read_product(image_path)
    name, each, qty = found["name"], found["each"], found["qty"]
    if not found["text"].strip():
        return None, "I couldn't read any words in that picture."
    if each is None and not name:
        return None, "I read the picture but couldn't find an item name or a price in it."
    name = name or "Item from picture"
    unit = board.get("unit", "$")
    existing = store.find_item(board, name)
    if existing is not None and str(existing.get("name", "")).lower() == name.lower():
        store.set_qty(existing, store.item_qty(existing) + qty)
        if each is not None:
            store.set_each(existing, each)
        item = existing
        board["last"] = item["name"]
        said = f"You already had {item['name']}. Now {store.item_qty(item)} of them"
    else:
        item = store.add_item(board, name, (each or 0) * qty, "from a picture")
        item["each"] = round(each or 0, 4)
        item["qty"] = qty
        said = f"Added {item['name']}"
    copy = keep_copy(image_path)
    if copy:
        item["picture"] = copy
    price_part = (f", {qty} at {store.money(each, unit)} each" if qty > 1 else f", {store.money(each, unit)}") if each is not None \
        else ", but I couldn't find a price: type it in the sheet"
    return item, f"{said}{price_part}. The total is now {store.money(store.total(board), unit)}."
