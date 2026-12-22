"""Recipe organizer: store, look up, and calculate recipes with nutritional values.

Recipes are stored per-user under CONFIG_DIR/recipes/ as individual JSON files
plus an index. Each recipe has a name, ingredients (with amounts and units),
instructions, optional source URL, optional image path, optional category, and
per-ingredient nutrition that rolls up to recipe-level totals.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from silva.config import CONFIG_DIR
from silva.logger import log_error, log_info

RECIPE_DIR = CONFIG_DIR / "recipes"
INDEX_FILE = CONFIG_DIR / "recipe_index.json"
IMAGE_DIR = CONFIG_DIR / "recipes" / "images"

# Standard USDA-style baseline nutrition per 100g for common staples.
# Keys are lowercase ingredient names. Values: calories, protein_g, fat_g,
# carbs_g, fiber_g, sugar_g, sodium_mg per 100g.
STAPLE_NUTRITION: dict[str, dict[str, float]] = {
    "rice": {"calories": 130, "protein": 2.7, "fat": 0.3, "carbs": 28.0, "fiber": 0.4, "sugar": 0.1, "sodium": 1.0},
    "white rice": {"calories": 130, "protein": 2.7, "fat": 0.3, "carbs": 28.0, "fiber": 0.4, "sugar": 0.1, "sodium": 1.0},
    "brown rice": {"calories": 111, "protein": 2.6, "fat": 0.9, "carbs": 23.0, "fiber": 1.8, "sugar": 0.4, "sodium": 5.0},
    "pasta": {"calories": 131, "protein": 5.0, "fat": 1.0, "carbs": 25.0, "fiber": 1.8, "sugar": 0.6, "sodium": 5.0},
    "flour": {"calories": 364, "protein": 10.0, "fat": 1.0, "carbs": 76.0, "fiber": 2.7, "sugar": 0.3, "sodium": 2.0},
    "wheat flour": {"calories": 364, "protein": 10.0, "fat": 1.0, "carbs": 76.0, "fiber": 2.7, "sugar": 0.3, "sodium": 2.0},
    "sugar": {"calories": 387, "protein": 0.0, "fat": 0.0, "carbs": 100.0, "fiber": 0.0, "sugar": 100.0, "sodium": 1.0},
    "salt": {"calories": 0, "protein": 0.0, "fat": 0.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 38758.0},
    "butter": {"calories": 717, "protein": 0.9, "fat": 81.0, "carbs": 0.1, "fiber": 0.0, "sugar": 0.1, "sodium": 643.0},
    "olive oil": {"calories": 884, "protein": 0.0, "fat": 100.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 2.0},
    "vegetable oil": {"calories": 884, "protein": 0.0, "fat": 100.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 0.0},
    "egg": {"calories": 155, "protein": 13.0, "fat": 11.0, "carbs": 1.1, "fiber": 0.0, "sugar": 1.1, "sodium": 124.0},
    "eggs": {"calories": 155, "protein": 13.0, "fat": 11.0, "carbs": 1.1, "fiber": 0.0, "sugar": 1.1, "sodium": 124.0},
    "chicken breast": {"calories": 165, "protein": 31.0, "fat": 3.6, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 74.0},
    "chicken": {"calories": 165, "protein": 31.0, "fat": 3.6, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 74.0},
    "beef": {"calories": 250, "protein": 26.0, "fat": 15.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 72.0},
    "ground beef": {"calories": 250, "protein": 26.0, "fat": 15.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 72.0},
    "pork": {"calories": 242, "protein": 27.0, "fat": 14.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 62.0},
    "milk": {"calories": 42, "protein": 3.4, "fat": 1.0, "carbs": 5.0, "fiber": 0.0, "sugar": 5.0, "sodium": 44.0},
    "cheese": {"calories": 402, "protein": 25.0, "fat": 33.0, "carbs": 1.3, "fiber": 0.0, "sugar": 0.5, "sodium": 621.0},
    "onion": {"calories": 40, "protein": 1.1, "fat": 0.1, "carbs": 9.3, "fiber": 1.7, "sugar": 4.2, "sodium": 4.0},
    "garlic": {"calories": 149, "protein": 6.4, "fat": 0.5, "carbs": 33.0, "fiber": 2.1, "sugar": 1.0, "sodium": 17.0},
    "tomato": {"calories": 18, "protein": 0.9, "fat": 0.2, "carbs": 3.9, "fiber": 1.2, "sugar": 2.6, "sodium": 5.0},
    "potato": {"calories": 77, "protein": 2.0, "fat": 0.1, "carbs": 17.0, "fiber": 2.2, "sugar": 0.8, "sodium": 6.0},
    "carrot": {"calories": 41, "protein": 0.9, "fat": 0.2, "carbs": 9.6, "fiber": 2.8, "sugar": 4.7, "sodium": 69.0},
    "celery": {"calories": 14, "protein": 0.7, "fat": 0.2, "carbs": 3.0, "fiber": 1.6, "sugar": 1.3, "sodium": 80.0},
    "bread": {"calories": 265, "protein": 9.0, "fat": 3.2, "carbs": 49.0, "fiber": 2.7, "sugar": 5.0, "sodium": 490.0},
    "water": {"calories": 0, "protein": 0.0, "fat": 0.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 6.0},
    "coffee": {"calories": 1, "protein": 0.1, "fat": 0.0, "carbs": 0.0, "fiber": 0.0, "sugar": 0.0, "sodium": 4.0},
    "tea": {"calories": 1, "protein": 0.0, "fat": 0.0, "carbs": 0.2, "fiber": 0.0, "sugar": 0.0, "sodium": 2.0},
}

# Volume -> milliliters
VOLUME_TO_ML: dict[str, float] = {
    "ml": 1.0,
    "milliliter": 1.0,
    "milliliters": 1.0,
    "l": 1000.0,
    "liter": 1000.0,
    "liters": 1000.0,
    "fl oz": 29.5735,
    "fluid ounce": 29.5735,
    "fluid ounces": 29.5735,
    "cup": 236.588,
    "cups": 236.588,
    "pint": 473.176,
    "pints": 473.176,
    "quart": 946.353,
    "quarts": 946.353,
    "gallon": 3785.41,
    "gallons": 3785.41,
    "tsp": 4.92892,
    "teaspoon": 4.92892,
    "teaspoons": 4.92892,
    "tbsp": 14.7868,
    "tablespoon": 14.7868,
    "tablespoons": 14.7868,
}

# Weight -> grams
WEIGHT_TO_G: dict[str, float] = {
    "g": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "kg": 1000.0,
    "kilogram": 1000.0,
    "kilograms": 1000.0,
    "oz": 28.3495,
    "ounce": 28.3495,
    "ounces": 28.3495,
    "lb": 453.592,
    "pound": 453.592,
    "pounds": 453.592,
}

# Approximate density g/ml for volume->weight conversion when ingredient density unknown
DEFAULT_DENSITY_G_PER_ML = 1.0


def _slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower())
    return text.strip("-")[:72] or "recipe"


def _normalize_unit(unit: str) -> str:
    return str(unit or "").strip().lower()


@dataclass
class Ingredient:
    name: str
    amount: float
    unit: str  # raw unit string as entered
    prepared: str = ""  # e.g. "chopped", "diced", "minced"
    nutrition: dict[str, float] = field(default_factory=dict)
    image: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Ingredient":
        return Ingredient(
            name=str(d.get("name", "")),
            amount=float(d.get("amount", 0)),
            unit=str(d.get("unit", "")),
            prepared=str(d.get("prepared", "")),
            nutrition=dict(d.get("nutrition", {})),
            image=str(d.get("image", "")),
        )


@dataclass
class Recipe:
    id: str
    name: str
    ingredients: list[Ingredient] = field(default_factory=list)
    instructions: str = ""
    category: str = ""
    source_url: str = ""
    image_path: str = ""
    image_paths: list[str] = field(default_factory=list)
    servings: int = 1
    total_nutrition: dict[str, float] = field(default_factory=dict)
    per_serving_nutrition: dict[str, float] = field(default_factory=dict)
    what_it_is: str = ""
    label_text: str = ""
    label_health: dict[str, str] = field(default_factory=dict)
    health_source: str = ""
    from_scratch: str = ""
    reference_image: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    meal_kind: str = ""
    picture_roles: list[str] = field(default_factory=list)
    season: str = ""

    def to_dict(self) -> dict[str, Any]:
        pictures = [path for path in self.image_paths if path]
        if self.image_path and self.image_path not in pictures:
            pictures.insert(0, self.image_path)
        return {
            "id": self.id,
            "name": self.name,
            "ingredients": [i.to_dict() for i in self.ingredients],
            "instructions": self.instructions,
            "category": self.category,
            "source_url": self.source_url,
            "image_path": pictures[0] if pictures else self.image_path,
            "image_paths": pictures,
            "servings": self.servings,
            "total_nutrition": self.total_nutrition,
            "per_serving_nutrition": self.per_serving_nutrition,
            "what_it_is": self.what_it_is,
            "label_text": self.label_text,
            "label_health": self.label_health,
            "health_source": self.health_source,
            "from_scratch": self.from_scratch,
            "reference_image": self.reference_image,
            "sources": list(self.sources),
            "meal_kind": self.meal_kind,
            "picture_roles": list(self.picture_roles),
            "season": self.season,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Recipe":
        pictures = [str(path) for path in d.get("image_paths", []) if path]
        image_path = str(d.get("image_path", ""))
        if image_path and image_path not in pictures:
            pictures.insert(0, image_path)
        sources = []
        for item in d.get("sources", []) or []:
            if isinstance(item, dict) and item.get("url"):
                sources.append(
                    {
                        "label": str(item.get("label") or item.get("url")),
                        "url": str(item.get("url")),
                        "kind": str(item.get("kind") or "recipe"),
                    }
                )
        return Recipe(
            id=str(d.get("id", "")),
            name=str(d.get("name", "")),
            ingredients=[Ingredient.from_dict(i) for i in d.get("ingredients", [])],
            instructions=str(d.get("instructions", "")),
            category=str(d.get("category", "")),
            source_url=str(d.get("source_url", "")),
            image_path=pictures[0] if pictures else image_path,
            image_paths=pictures,
            servings=int(d.get("servings", 1) or 1),
            total_nutrition=dict(d.get("total_nutrition", {})),
            per_serving_nutrition=dict(d.get("per_serving_nutrition", {})),
            what_it_is=str(d.get("what_it_is", "")),
            label_text=str(d.get("label_text", "")),
            label_health={str(k): str(v) for k, v in dict(d.get("label_health", {})).items() if v},
            health_source=str(d.get("health_source", "")),
            from_scratch=str(d.get("from_scratch", "")),
            reference_image=str(d.get("reference_image", "")),
            sources=sources,
            meal_kind=str(d.get("meal_kind", "")),
            picture_roles=[str(role) for role in d.get("picture_roles", []) if role],
            season=str(d.get("season", "")),
        )


def recipe_dir() -> Path:
    RECIPE_DIR.mkdir(parents=True, exist_ok=True)
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    return RECIPE_DIR


def _load_index() -> dict:
    if not INDEX_FILE.exists():
        return {"recipes": []}
    try:
        data = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("recipes", [])
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"recipes": []}


def _save_index(data: dict) -> None:
    INDEX_FILE.parent.mkdir(parents=True, exist_ok=True)
    INDEX_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_recipe(recipe: Recipe) -> str:
    recipe_dir()
    path = recipe_dir() / f"{_slug(recipe.name)}-{recipe.id[:8]}.json"
    path.write_text(json.dumps(recipe.to_dict(), indent=2), encoding="utf-8")
    _index_recipe(recipe)
    log_info(f"Recipe saved: {recipe.name} ({recipe.id})")
    return str(path)


def _index_recipe(recipe: Recipe) -> None:
    data = _load_index()
    items = [r for r in data.get("recipes", []) if r.get("id") != recipe.id]
    items.append(
        {
            "id": recipe.id,
            "name": recipe.name,
            "category": recipe.category,
            "servings": recipe.servings,
            "source_url": recipe.source_url,
            "image_path": recipe.image_path,
            "what_it_is": recipe.what_it_is,
            "meal_kind": recipe.meal_kind,
            "season": recipe.season,
            "ingredients": [i.name for i in recipe.ingredients],
        }
    )
    data["recipes"] = items[-500:]
    try:
        _save_index(data)
    except OSError as exc:
        log_error("Recipe index save failed", exc=exc)


def list_recipes(*, query: str = "") -> list[dict]:
    needle = (query or "").strip().lower()
    data = _load_index()
    rows: list[dict] = []
    for item in data.get("recipes", []):
        blob = f"{item.get('name','')} {item.get('category','')} {item.get('season','')} {item.get('meal_kind','')} {' '.join(item.get('ingredients',[]))}".lower()
        if needle and needle not in blob:
            continue
        rows.append(item)
    return rows


def get_recipe(recipe_id: str) -> Recipe | None:
    recipe_dir()
    for path in recipe_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if str(data.get("id", "")) == recipe_id:
            return Recipe.from_dict(data)
    return None


def get_recipe_by_name(name: str) -> Recipe | None:
    needle = name.strip().lower()
    recipe_dir()
    for path in recipe_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if str(data.get("name", "")).strip().lower() == needle:
            return Recipe.from_dict(data)
    return None


def delete_recipe(recipe_id: str) -> bool:
    recipe_dir()
    removed = False
    for path in recipe_dir().glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if str(data.get("id", "")) == recipe_id:
            try:
                path.unlink()
                removed = True
            except OSError:
                pass
            break
    if removed:
        data = _load_index()
        data["recipes"] = [r for r in data.get("recipes", []) if r.get("id") != recipe_id]
        try:
            _save_index(data)
        except OSError:
            pass
    return removed


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


def store_image(image_source_path: str, recipe_id: str) -> str:
    """Copy one uploaded image into the recipe images folder and return its path."""
    saved = store_images([image_source_path], recipe_id)
    if not saved:
        raise FileNotFoundError(f"Image not found: {image_source_path}")
    return saved[0]


def store_images(source_paths: list[str], recipe_id: str) -> list[str]:
    """Copy one or more pictures in and return the stored paths."""
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for source in source_paths:
        src = Path(str(source))
        if not src.is_file():
            continue
        ext = src.suffix.lower() if src.suffix.lower() in _IMAGE_EXTS else ".png"
        dest = IMAGE_DIR / f"{recipe_id}-{uuid.uuid4().hex[:8]}{ext}"
        dest.write_bytes(src.read_bytes())
        saved.append(str(dest))
        log_info(f"Recipe image stored: {dest}")
    return saved


def upsert_recipe(recipe: Recipe) -> Recipe:
    """Save the recipe, updating an older card that already uses this name."""
    existing = get_recipe_by_name(recipe.name) if recipe.name else None
    if existing is not None and existing.id != recipe.id:
        recipe.id = existing.id
        for path in existing.image_paths:
            if path and path not in recipe.image_paths:
                recipe.image_paths.append(path)
        if not recipe.image_path and recipe.image_paths:
            recipe.image_path = recipe.image_paths[0]
        if not recipe.label_text:
            recipe.label_text = existing.label_text
        if not recipe.label_health:
            recipe.label_health = dict(existing.label_health)
            recipe.health_source = existing.health_source
        if not recipe.from_scratch:
            recipe.from_scratch = existing.from_scratch
        if not recipe.reference_image:
            recipe.reference_image = existing.reference_image
        if not recipe.meal_kind:
            recipe.meal_kind = existing.meal_kind
        if not recipe.category:
            recipe.category = existing.category
        if not recipe.season:
            recipe.season = existing.season
        if not recipe.picture_roles:
            recipe.picture_roles = list(existing.picture_roles)
        seen = {item.get("url") for item in recipe.sources}
        for item in existing.sources:
            if item.get("url") and item.get("url") not in seen:
                recipe.sources.append(item)
    if recipe.image_paths and not recipe.image_path:
        recipe.image_path = recipe.image_paths[0]
    if len(recipe.picture_roles) < len(recipe.image_paths):
        recipe.picture_roles.extend(["picture"] * (len(recipe.image_paths) - len(recipe.picture_roles)))
    save_recipe(recipe)
    return recipe


# ---------------------------------------------------------------------------
# Unit conversion
# ---------------------------------------------------------------------------


def to_ml(amount: float, unit: str) -> float:
    return amount * VOLUME_TO_ML.get(_normalize_unit(unit), 0.0)


def to_grams(amount: float, unit: str) -> float:
    return amount * WEIGHT_TO_G.get(_normalize_unit(unit), 0.0)


def volume_to_weight_grams(amount: float, unit: str, density_g_per_ml: float = DEFAULT_DENSITY_G_PER_ML) -> float:
    ml = to_ml(amount, unit)
    return ml * density_g_per_ml


def convert_amount(amount: float, from_unit: str, to_unit: str) -> float | None:
    """Convert between any two known units via ml (volume) or grams (weight)."""
    from_u = _normalize_unit(from_unit)
    to_u = _normalize_unit(to_unit)
    if from_u in VOLUME_TO_ML and to_u in VOLUME_TO_ML:
        ml = to_ml(amount, from_u)
        return ml / VOLUME_TO_ML[to_u]
    if from_u in WEIGHT_TO_G and to_u in WEIGHT_TO_G:
        g = to_grams(amount, from_u)
        return g / WEIGHT_TO_G[to_u]
    return None


# ---------------------------------------------------------------------------
# Nutrition
# ---------------------------------------------------------------------------


def _lookup_staple(name: str) -> dict[str, float] | None:
    key = name.strip().lower()
    if key in STAPLE_NUTRITION:
        return STAPLE_NUTRITION[key]
    for staple, nut in STAPLE_NUTRITION.items():
        if staple in key or key in staple:
            return nut
    return None


def ingredient_nutrition(ingredient: Ingredient, amount_grams: float) -> dict[str, float]:
    """Return nutrition for a given ingredient at amount_grams."""
    staple = _lookup_staple(ingredient.name)
    if not staple:
        return {
            "calories": 0.0,
            "protein": 0.0,
            "fat": 0.0,
            "carbs": 0.0,
            "fiber": 0.0,
            "sugar": 0.0,
            "sodium": 0.0,
        }
    factor = amount_grams / 100.0
    return {
        "calories": round(staple["calories"] * factor, 2),
        "protein": round(staple["protein"] * factor, 2),
        "fat": round(staple["fat"] * factor, 2),
        "carbs": round(staple["carbs"] * factor, 2),
        "fiber": round(staple["fiber"] * factor, 2),
        "sugar": round(staple["sugar"] * factor, 2),
        "sodium": round(staple["sodium"] * factor, 2),
    }


def compute_recipe_nutrition(recipe: Recipe) -> tuple[dict[str, float], dict[str, float]]:
    """Compute total and per-serving nutrition for a recipe."""
    totals = {
        "calories": 0.0,
        "protein": 0.0,
        "fat": 0.0,
        "carbs": 0.0,
        "fiber": 0.0,
        "sugar": 0.0,
        "sodium": 0.0,
    }
    for ing in recipe.ingredients:
        amount_grams = 0.0
        unit = _normalize_unit(ing.unit)
        if unit in WEIGHT_TO_G:
            amount_grams = to_grams(ing.amount, ing.unit)
        elif unit in VOLUME_TO_ML:
            amount_grams = volume_to_weight_grams(ing.amount, ing.unit)
        else:
            amount_grams = ing.amount  # assume grams
        nut = ingredient_nutrition(ing, amount_grams)
        for key in totals:
            totals[key] += nut.get(key, 0.0)
    totals = {k: round(v, 2) for k, v in totals.items()}
    servings = max(1, recipe.servings)
    per_serving = {k: round(v / servings, 2) for k, v in totals.items()}
    return totals, per_serving


def format_nutrition(nut: dict[str, float]) -> str:
    return (
        f"Calories: {nut.get('calories', 0)} | "
        f"Protein: {nut.get('protein', 0)}g | "
        f"Fat: {nut.get('fat', 0)}g | "
        f"Carbs: {nut.get('carbs', 0)}g | "
        f"Fiber: {nut.get('fiber', 0)}g | "
        f"Sugar: {nut.get('sugar', 0)}g | "
        f"Sodium: {nut.get('sodium', 0)}mg"
    )


def format_ingredient_line(ing: Ingredient) -> str:
    prep = f" ({ing.prepared})" if ing.prepared else ""
    return f"{ing.amount} {ing.unit} {ing.name}{prep}"
