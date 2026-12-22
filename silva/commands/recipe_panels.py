"""Split a sheet of package photos and name what kind of food it is."""

from __future__ import annotations

import re
import tempfile
import uuid
from pathlib import Path


def meal_kind_from_text(text: str) -> str:
    """Frozen meal, home cooked, or DIY. Empty when the words do not say."""
    blob = " ".join(str(text or "").lower().split())
    if not blob:
        return ""
    if re.search(r"\b(do it yourself|diy|make your own|meal kit)\b", blob):
        return "diy"
    if re.search(r"\b(keep frozen|frozen meal|frozen dinner|freezer)\b", blob):
        return "frozen meal"
    if re.search(r"\bfrozen\b", blob) and re.search(r"\b(heat|microwave|oven|air fry)\b", blob):
        return "frozen meal"
    if re.search(r"\bfully cooked\b", blob) and re.search(
        r"\b(heat|microwave|air fry|ready to eat|ready to heat)\b", blob
    ):
        return "frozen meal"
    if re.search(r"\b(home cooked|homemade|from scratch)\b", blob):
        return "home cooked"
    if re.search(r"\b(simmer|bake|roast|stir|chop|saute|sauté)\b", blob):
        return "home cooked"
    return ""


_SEASONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Spring", ("asparagus", "rhubarb", "artichoke", "easter", "spring lamb", "pea shoot")),
    ("Summer", ("watermelon", "peach", "lemonade", "ice cream", "zucchini", "cucumber salad", "corn on the cob", "berry cobbler")),
    ("Fall", ("pumpkin", "butternut", "apple cider", "apple pie", "pecan pie", "cranberry", "sweet potato", "harvest")),
    ("Winter", ("gingerbread", "hot chocolate", "pot roast", "beef stew", "eggnog", "christmas ham", "winter squash")),
)

_FOOD_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Baked", ("bread", "cake", "muffin", "biscuit", "pie", "brownie", "scone", "cookie", "pastry")),
    ("Soup", ("soup", "chowder", "bisque", "stew")),
    ("Salad", ("salad", "slaw")),
    ("Breakfast", ("pancake", "waffle", "oatmeal", "omelette", "french toast")),
    ("Dessert", ("ice cream", "pudding", "custard", "brownie")),
    ("Drink", ("smoothie", "lemonade", "cocoa", "milkshake")),
    ("Main", ("chicken", "beef", "pork", "fish", "pasta", "casserole", "strips", "nuggets", "tenders")),
)


def classify_food(name: str, text: str = "") -> tuple[str, str]:
    """Food category, plus a season when the dish belongs to one."""
    blob = " ".join(f"{name} {text}".lower().split())
    season = ""
    for label, words in _SEASONS:
        if any(re.search(rf"\b{re.escape(word)}\b", blob) for word in words):
            season = label
            break
    if meal_kind_from_text(blob) == "frozen meal" or re.search(
        r"\b(keep frozen|frozen meal|frozen dinner|freezer|frozen food)\b", blob
    ):
        return "Freezer food", season
    category = ""
    for label, words in _FOOD_CATEGORIES:
        if any(re.search(rf"\b{re.escape(word)}\b", blob) for word in words):
            category = label
            break
    if not category and meal_kind_from_text(blob) == "home cooked":
        category = "Home cooked"
    return category, season


_SEASON_ORDER = ("Spring", "Summer", "Fall", "Winter")


_CATEGORY_ALIASES = {
    "frozen meal": "Freezer food",
    "frozen": "Freezer food",
    "freezer": "Freezer food",
    "freezer food": "Freezer food",
    "frozen food": "Freezer food",
    "baked": "Baked",
    "soup": "Soup",
    "salad": "Salad",
    "breakfast": "Breakfast",
    "dessert": "Dessert",
    "drink": "Drink",
    "main": "Main",
    "home cooked": "Home cooked",
    "diy": "DIY",
    "other": "Other",
}


def canonical_category(name: str) -> str:
    """One folder name for a category, including older 'Frozen meal' cards."""
    key = " ".join(str(name or "").lower().split())
    if not key:
        return ""
    if key in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[key]
    return " ".join(word.capitalize() for word in key.split())


def recipe_title(name: str) -> str:
    """A stored lowercase name is shown and filed as a normal title."""
    text = " ".join(str(name or "").split())
    if text.islower():
        return text.title()
    return text


def season_of(row: dict) -> str:
    return str(row.get("season") or "").strip()


def category_of(row: dict) -> str:
    """The folder a recipe lives in when it is not filed under a season."""
    category = canonical_category(str(row.get("category") or ""))
    if category:
        return category
    kind = canonical_category(str(row.get("meal_kind") or ""))
    return kind or "Other"


def organizer_level(rows: list[dict], path: list[str] | tuple[str, ...] = ()) -> list[dict]:
    """File Explorer levels: seasons and categories, then the recipes inside."""
    trail = [part for part in path if str(part or "").strip()]
    if not trail:
        seasons: list[str] = []
        categories: list[str] = []
        for row in rows:
            season = season_of(row)
            if season:
                if season not in seasons:
                    seasons.append(season)
                continue
            category = category_of(row)
            if category not in categories:
                categories.append(category)
        ordered = [name for name in _SEASON_ORDER if name in seasons]
        ordered.extend(sorted((name for name in seasons if name not in ordered), key=str.lower))
        ordered.extend(sorted(categories, key=str.lower))
        return [{"kind": "folder", "name": name} for name in ordered]

    if len(trail) == 1:
        name = trail[0]
        seasonal = [row for row in rows if season_of(row).lower() == name.lower()]
        if seasonal:
            categories = []
            for row in seasonal:
                category = category_of(row)
                if category not in categories:
                    categories.append(category)
            categories.sort(key=str.lower)
            return [{"kind": "back", "name": "Back"}] + [
                {"kind": "folder", "name": category} for category in categories
            ]
        plain = [
            row
            for row in rows
            if not season_of(row) and category_of(row).lower() == name.lower()
        ]
        return _recipe_rows(plain)

    season, category = trail[0], trail[1]
    matched = [
        row
        for row in rows
        if season_of(row).lower() == season.lower() and category_of(row).lower() == category.lower()
    ]
    return _recipe_rows(matched)


def _recipe_rows(rows: list[dict]) -> list[dict]:
    ordered = sorted(rows, key=lambda row: str(row.get("name") or "").lower())
    items: list[dict] = [{"kind": "back", "name": "Back"}]
    for row in ordered:
        item = dict(row)
        item["kind"] = "recipe"
        items.append(item)
    return items


def split_pictures(path: str) -> list[tuple[str, str]]:
    """Pull separate photos out of one sheet. The package front is first."""
    source = Path(str(path or ""))
    if not source.is_file():
        return []
    try:
        import cv2
        from PIL import Image
    except Exception:
        return [(str(source), "front")]
    image = cv2.imread(str(source))
    if image is None:
        return [(str(source), "front")]
    panels = _content_boxes(image)
    if len(panels) < 2:
        return [(str(source), "front")]
    ordered = _order_panels(image, panels)
    folder = Path(tempfile.gettempdir()) / "silva-recipe-panels"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        rgb = Image.open(source).convert("RGB")
    except Exception:
        return [(str(source), "front")]
    saved: list[tuple[str, str]] = []
    width, height = rgb.size
    try:
        for (x, y, box_w, box_h), role in ordered:
            right = min(width, x + box_w)
            bottom = min(height, y + box_h)
            if right - x < 12 or bottom - y < 12:
                continue
            dest = folder / f"{uuid.uuid4().hex}.png"
            rgb.crop((x, y, right, bottom)).save(dest)
            saved.append((str(dest), role))
    finally:
        rgb.close()
    return saved or [(str(source), "front")]


def _content_boxes(image) -> list[tuple[int, int, int, int]]:
    import cv2
    import numpy as np

    height, width = image.shape[:2]
    white = np.all(image >= 242, axis=2)
    content = (~white).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    closed = cv2.morphologyEx(content, cv2.MORPH_CLOSE, kernel, iterations=2)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    boxes: list[tuple[int, int, int, int]] = []
    for index in range(1, count):
        x, y, box_w, box_h, _area = [int(value) for value in stats[index][:5]]
        if box_w < 28 or box_h < 24:
            continue
        if box_w * box_h < width * height * 0.012:
            continue
        boxes.append((x, y, box_w, box_h))
    return boxes


def _order_panels(image, boxes: list[tuple[int, int, int, int]]) -> list[tuple[tuple[int, int, int, int], str]]:
    height, width = image.shape[:2]
    ranked: list[tuple[float, tuple[int, int, int, int], str]] = []
    for box in boxes:
        role = _panel_role(image, box)
        score = _front_score(image, box) if role != "label" else -1.0
        ranked.append((score, box, role))
    front_box = None
    best = -1.0
    for score, box, role in ranked:
        if role == "label" or score < 0:
            continue
        if score > best:
            best = score
            front_box = box
    reading = sorted(ranked, key=lambda item: (item[1][1], item[1][0]))
    ordered: list[tuple[tuple[int, int, int, int], str]] = []
    if front_box is not None:
        ordered.append((front_box, "front"))
    for _score, box, role in reading:
        if front_box is not None and box == front_box:
            continue
        ordered.append((box, "label" if role == "label" else "picture"))
    if not ordered:
        return []
    if ordered[0][1] != "front":
        ordered[0] = (ordered[0][0], "front")
    return ordered


def _panel_role(image, box: tuple[int, int, int, int]) -> str:
    import cv2
    import numpy as np

    crop = _crop(image, box)
    if crop.size == 0:
        return "picture"
    white = float(np.all(crop >= 230, axis=2).mean())
    sat = float(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 1].mean())
    if white >= 0.28 or sat < 18:
        return "label"
    return "picture"


def _front_score(image, box: tuple[int, int, int, int]) -> float:
    import cv2

    crop = _crop(image, box)
    if crop.size == 0:
        return -1.0
    height, width = image.shape[:2]
    x, y, box_w, box_h = box
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    sat = float(hsv[:, :, 1].mean())
    varied = float(hsv[:, :, 2].std())
    if sat < 40:
        return -1.0
    area = (box_w * box_h) / max(1, width * height)
    return (sat * 0.35) + (varied * 1.4) + (area * 90) - ((y / max(1, height)) * 28) - ((x / max(1, width)) * 8)


def _crop(image, box: tuple[int, int, int, int]):
    x, y, box_w, box_h = box
    return image[y : y + box_h, x : x + box_w]
