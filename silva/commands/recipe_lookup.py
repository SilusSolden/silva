"""Web lookup for recipes. Only runs when the user asks or drops a picture."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from silva.commands.visual_guide_search import search_snippets

_USER_AGENT = "SilvaAssistant/1.0 (local recipe organizer)"


def lookup_recipe_web(query: str, label_text: str = "") -> dict[str, Any] | None:
    """Find how to make a food from scratch, including the sauce, and where to get it."""
    name = " ".join(str(query or "").split()).strip()
    if not name:
        return None
    recipe_hits = _clean_hits(search_snippets(f"homemade {name} from scratch recipe step by step", max_results=5))
    buy_hits = _clean_hits(search_snippets(f"where to buy {name}", max_results=4))
    sauce = sauce_name(name, label_text)
    sauce_hits = _clean_hits(search_snippets(f"homemade {sauce} from scratch recipe", max_results=3)) if sauce else []
    if not recipe_hits and not buy_hits and not sauce_hits:
        skimmed = _card_from_internet(name, sauce, label_text)
        if skimmed is not None:
            return skimmed
        return _known_home_recipe(name, sauce, label_text)

    best = recipe_hits[0] if recipe_hits else (sauce_hits[0] if sauce_hits else buy_hits[0])
    dish = _recipe_body(recipe_hits)
    sauce_body = _recipe_body(sauce_hits) if sauce else {"ingredients": [], "steps": []}
    if not dish["steps"]:
        known = _known_home_recipe(name, sauce, label_text)
        if known is not None:
            dish = {"ingredients": known["ingredients"], "steps": _sentences(known["from_scratch"]) or dish["steps"]}
            if sauce and not sauce_body["steps"]:
                sauce_body = _known_sauce(sauce)
    package = _package_ingredients(label_text)
    classic = classic_card(name, dish, sauce, sauce_body, package)
    site = site_card(name, dish, sauce, sauce_body, package)
    ingredients = list(dish["ingredients"])
    for item in sauce_body["ingredients"]:
        if item not in ingredients:
            ingredients.append(item)
    if not ingredients:
        ingredients = _extract_ingredients(best.get("snippet") or "")
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for hit in recipe_hits:
        _add_source(sources, seen, hit.get("title") or name, hit.get("url") or "", "recipe")
    for hit in buy_hits:
        _add_source(sources, seen, hit.get("title") or f"Where to get {name}", hit.get("url") or "", "buy")
    for hit in sauce_hits:
        _add_source(sources, seen, hit.get("title") or sauce, hit.get("url") or "", "recipe")

    image_url = finished_picture(name)
    if image_url:
        _add_source(sources, seen, f"Picture of {name}", image_url, "image")
    ingredient_pictures = []
    for item in ingredients[:4]:
        label = str(item.get("name") or "").strip()
        if not label:
            continue
        picture = _image_url(label)
        if picture:
            ingredient_pictures.append({"name": label, "url": picture})

    return {
        "name": _tidy_title(best.get("title") or name, name),
        "ingredients": ingredients,
        "instructions": site,
        "from_scratch": classic,
        "source_url": (recipe_hits[0].get("url") if recipe_hits else "") or "",
        "sources": sources,
        "image_url": image_url,
        "ingredient_pictures": ingredient_pictures,
        "category": "",
        "servings": 1,
    }


def download_reference_image(url: str, dest_dir: Path, stem: str) -> str:
    """Save a looked-up picture of the finished food. Empty when the link is not a picture."""
    link = str(url or "").strip()
    if not link.lower().startswith("http"):
        return ""
    try:
        import requests
    except ImportError:
        return ""
    try:
        response = requests.get(link, timeout=12, headers={"User-Agent": _USER_AGENT}, stream=True)
        response.raise_for_status()
    except Exception:
        return ""
    kind = str(response.headers.get("Content-Type") or "").lower()
    if kind and "image" not in kind and not _looks_like_image(link):
        response.close()
        return ""
    ext = ".jpg"
    for candidate in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        if candidate in link.lower() or candidate.replace(".", "") in kind:
            ext = ".jpg" if candidate == ".jpeg" else candidate
            break
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{stem}-reference{ext}"
    size = 0
    try:
        with dest.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                size += len(chunk)
                if size > 4_000_000:
                    dest.unlink(missing_ok=True)
                    return ""
                handle.write(chunk)
    except OSError:
        return ""
    finally:
        response.close()
    return str(dest) if dest.is_file() and size > 0 else ""


def _clean_hits(rows: list[dict]) -> list[dict]:
    cleaned: list[dict] = []
    for row in rows or []:
        url = _unwrap_url(str(row.get("url") or ""))
        title = " ".join(str(row.get("title") or "").split())
        snippet = " ".join(str(row.get("snippet") or "").split())
        if not url and not snippet:
            continue
        cleaned.append({"title": title, "snippet": snippet, "url": url})
    return cleaned


def _unwrap_url(url: str) -> str:
    if "uddg=" not in url:
        return url
    query = parse_qs(urlparse(url).query)
    found = query.get("uddg") or []
    return unquote(found[0]) if found else url


def _add_source(sources: list[dict[str, str]], seen: set[str], label: str, url: str, kind: str) -> None:
    link = str(url or "").strip()
    if not link.lower().startswith("http") or link in seen:
        return
    seen.add(link)
    sources.append({"label": label[:140] or link, "url": link, "kind": kind})


def _tidy_title(title: str, fallback: str) -> str:
    text = re.sub(r"\s+", " ", title).strip()
    text = re.sub(r"\s+[-|].*$", "", text).strip()
    if not text or len(text) > 80:
        return fallback
    return text


def _looks_like_image(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))


def finished_picture(name: str) -> str:
    """One picture of the finished food. A Wikipedia photo is used when search has none."""
    found = _image_url(name)
    if found:
        return found
    return _wiki_picture(name)


def _wiki_picture(name: str) -> str:
    title = " ".join(str(name or "").split()).strip()
    if not title:
        return ""
    try:
        import requests
    except ImportError:
        return ""
    from urllib.parse import quote

    try:
        response = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}",
            timeout=8,
            headers={"User-Agent": _USER_AGENT},
        )
        if response.status_code == 404:
            return ""
        response.raise_for_status()
        data = response.json()
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    original = data.get("originalimage") if isinstance(data.get("originalimage"), dict) else {}
    thumb = data.get("thumbnail") if isinstance(data.get("thumbnail"), dict) else {}
    link = str(original.get("source") or thumb.get("source") or "")
    return link if link.lower().startswith("http") else ""


def _image_url(query: str) -> str:
    """Ask DuckDuckGo for one picture of the finished food."""
    try:
        import requests
    except ImportError:
        return ""
    try:
        page = requests.get(
            "https://duckduckgo.com/",
            params={"q": f"{query} recipe"},
            timeout=12,
            headers={"User-Agent": _USER_AGENT},
        )
        page.raise_for_status()
    except Exception:
        return ""
    token = ""
    match = re.search(r"vqd=([\"']?)([\d-]+)\1", page.text)
    if match:
        token = match.group(2)
    if not token:
        return ""
    try:
        images = requests.get(
            "https://duckduckgo.com/i.js",
            params={"l": "us-en", "o": "json", "q": f"{query} homemade recipe", "vqd": token},
            timeout=12,
            headers={"User-Agent": _USER_AGENT, "Referer": "https://duckduckgo.com/"},
        )
        images.raise_for_status()
        payload = images.json()
    except Exception:
        return ""
    for item in payload.get("results") or []:
        if not isinstance(item, dict):
            continue
        link = str(item.get("image") or item.get("thumbnail") or "")
        if link.lower().startswith("http"):
            return link
    return ""


_SAUCE_RE = re.compile(
    r"\b((?:honey\s+)?(?:bbq|bbo|barbecue|barbeque)|teriyaki|buffalo|garlic parmesan|"
    r"marinara|alfredo|honey mustard|ranch|gravy|pesto|glaze)\b(?:\s+sauce)?",
    re.I,
)


def _card_from_internet(name: str, sauce: str, label_text: str) -> dict[str, Any] | None:
    """Fill the card from a web skim when the picture did not carry every fact."""
    try:
        from silva.commands.knowledge_skim import _wiki_article
    except Exception:
        return None
    blobs: list[str] = []
    queries = [f"{name} recipe", f"{name} nutrition facts"]
    if sauce:
        queries.append(f"{sauce} recipe")
    for query in queries:
        try:
            _title, article = _wiki_article(query)
        except Exception:
            article = ""
        if article:
            blobs.append(article[:1800])
    if not blobs:
        return None
    skim = "\n".join(blobs)
    if not _skim_matches_food(name, skim):
        return None
    from silva.commands.recipe_scan import parse_food_label

    parsed = parse_food_label(skim)
    dish_steps = _numbered_steps(skim)
    ingredients = _extract_ingredients(skim)[:8]
    if not dish_steps and not ingredients:
        return None
    if not dish_steps:
        dish_steps = _sentences(skim)[:4]
    sauce_body = _known_sauce(sauce) if sauce else {"ingredients": [], "steps": []}
    if sauce:
        sauce_steps = _numbered_steps(blobs[-1] if len(blobs) > 2 else "")
        if sauce_steps:
            sauce_body = {"ingredients": list(sauce_body.get("ingredients") or []), "steps": sauce_steps[:4]}
    dish = {"ingredients": ingredients, "steps": dish_steps}
    package = _package_ingredients(label_text)
    food = name
    return {
        "name": food,
        "ingredients": list(dish["ingredients"]) + list(sauce_body.get("ingredients") or []),
        "instructions": site_card(food, dish, sauce, sauce_body, package),
        "from_scratch": classic_card(food, dish, sauce, sauce_body, package),
        "label_health": dict(parsed.get("label_health") or {}),
        "source_url": "",
        "sources": [],
        "image_url": "",
        "ingredient_pictures": [],
        "category": "",
        "servings": 4,
    }


def _skim_matches_food(name: str, skim: str) -> bool:
    """A skim about a different dish, such as dumplings, does not fill this card."""
    words = [word for word in re.findall(r"[a-z]+", name.lower()) if len(word) > 3]
    if not words:
        return False
    blob = skim[:700].lower()
    return all(word in blob for word in words)


def _known_home_recipe(name: str, sauce: str, label_text: str) -> dict[str, Any] | None:
    """A followable home card when the web search has no steps."""
    food = name if "chicken strip" in name.lower() else ""
    if not food and re.search(r"chicken strips", label_text or "", re.I):
        food = "Chicken Strips"
    if not food:
        return None
    sauce = sauce or "honey bbq sauce"
    sauce_body = _known_sauce(sauce)
    dish = {
        "ingredients": [
            {"name": "chicken breast", "amount": 1, "unit": "pound"},
            {"name": "flour", "amount": 1, "unit": "cup"},
            {"name": "egg", "amount": 1, "unit": ""},
            {"name": "breadcrumbs", "amount": 1, "unit": "cup"},
            {"name": "salt", "amount": 1, "unit": "teaspoon"},
            {"name": "black pepper", "amount": 1, "unit": "teaspoon"},
        ],
        "steps": [
            "Cut the chicken into strips.",
            "Season the strips with the salt and pepper.",
            "Dip each strip in flour, then the beaten egg, then the breadcrumbs.",
            "Bake at 400 F until the chicken is cooked through and golden, or pan-fry until crisp.",
            "Toss the cooked strips in the warm sauce.",
        ],
    }
    package = _package_ingredients(label_text)
    return {
        "name": food,
        "ingredients": list(dish["ingredients"]) + list(sauce_body["ingredients"]),
        "instructions": site_card(food, dish, sauce, sauce_body, package),
        "from_scratch": classic_card(food, dish, sauce, sauce_body, package),
        "source_url": "",
        "sources": [],
        "image_url": "",
        "ingredient_pictures": [],
        "category": "",
        "servings": 4,
    }


def _known_sauce(sauce: str) -> dict[str, list]:
    title = sauce or "sauce"
    if "bbq" in title or "barbecue" in title or "honey" in title:
        return {
            "ingredients": [
                {"name": "honey", "amount": 0.25, "unit": "cup"},
                {"name": "barbecue sauce", "amount": 0.5, "unit": "cup"},
            ],
            "steps": [
                "Stir the honey and barbecue sauce together in a small pot.",
                "Warm the sauce until the honey dissolves.",
            ],
        }
    return {"ingredients": [], "steps": [f"Make the {title} and keep it warm."]}


def sauce_name(*texts: str) -> str:
    """The sauce or glaze named on the package, so it can be made at home too."""
    for text in texts:
        head = re.split(r"\bingredients?\b", str(text or ""), maxsplit=1, flags=re.I)[0]
        found = _sauce_from(head)
        if found:
            return found
    return ""


def classic_card(name: str, dish: dict, sauce: str, sauce_body: dict, package: str = "") -> str:
    """Old written card: ingredients, the sauce, then the method."""
    lines = [(name or "Recipe").upper(), "Home recipe card", "", "Ingredients"]
    lines.extend(_bullet_lines(dish.get("ingredients") or []))
    if sauce:
        lines.extend(["", sauce.title()])
        lines.extend(_bullet_lines(sauce_body.get("ingredients") or [], empty="(make this before the food)"))
    lines.extend(["", "Method"])
    if sauce and sauce_body.get("steps"):
        lines.append("Sauce")
        lines.extend(_numbered(sauce_body.get("steps") or []))
        lines.extend(["", "Then the food"])
    lines.extend(_numbered(dish.get("steps") or [], empty="The step-by-step method is on the recipe link."))
    if package:
        lines.extend(["", "On the package", package[:300]])
    return "\n".join(lines).strip()


def site_card(name: str, dish: dict, sauce: str, sauce_body: dict, package: str = "") -> str:
    """Site-style list: ingredients, sauce, then one numbered method."""
    lines = [name or "Recipe", "", "Ingredients"]
    lines.extend(_plain_lines(dish.get("ingredients") or []))
    if sauce:
        lines.extend(["", "Sauce"])
        lines.extend(_plain_lines(sauce_body.get("ingredients") or [], empty=f"Make the {sauce} from scratch first."))
    lines.extend(["", "Instructions"])
    steps: list[str] = []
    if sauce:
        steps.extend(sauce_body.get("steps") or [])
    steps.extend(dish.get("steps") or [])
    lines.extend(_numbered(steps, empty="Follow the recipe link for the full method."))
    if package:
        lines.extend(["", "On the package", package[:300]])
    return "\n".join(lines).strip()


def _sauce_from(text: str) -> str:
    match = _SAUCE_RE.search(text or "")
    if match:
        name = " ".join(match.group(1).split()).lower().replace("bbo", "bbq")
        if name == "bbq":
            name = "barbecue"
        if name == "glaze":
            return "glaze"
        return name if name.endswith(" sauce") else f"{name} sauce"
    flavored = re.search(r"\b([a-z][a-z ]{0,24}?)\s+sauce\b", text or "", re.I)
    if not flavored:
        return ""
    words = flavored.group(1).split()[-3:]
    if not words or words[-1].lower() in {"the", "a", "with", "and", "in"}:
        return ""
    return " ".join(words).lower() + " sauce"


def _recipe_body(hits: list[dict]) -> dict[str, list]:
    ingredients: list[dict[str, Any]] = []
    steps: list[str] = []
    if hits:
        page = _fetch_page_text(str(hits[0].get("url") or ""))
        if page:
            ingredients = _ingredient_lines(page)
            steps = _numbered_steps(page)
    if not steps:
        blob = " ".join(str(hit.get("snippet") or "") for hit in hits[:3])
        steps = _sentences(blob)
        if not ingredients:
            ingredients = [item for item in _extract_ingredients(blob) if len(str(item.get("name") or "")) < 60]
    return {"ingredients": ingredients[:12], "steps": steps[:10]}


def _fetch_page_text(url: str) -> str:
    link = str(url or "").strip()
    if not link.lower().startswith("http"):
        return ""
    try:
        import requests
    except ImportError:
        return ""
    try:
        response = requests.get(link, timeout=8, headers={"User-Agent": _USER_AGENT}, stream=True)
        response.raise_for_status()
    except Exception:
        return ""
    kind = str(response.headers.get("Content-Type") or "").lower()
    if kind and "html" not in kind and "text" not in kind:
        response.close()
        return ""
    chunks: list[bytes] = []
    size = 0
    try:
        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > 300_000:
                break
            chunks.append(chunk)
    except Exception:
        return ""
    finally:
        response.close()
    html = b"".join(chunks).decode("utf-8", errors="ignore")
    html = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?>.*?</style>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(?:p|li|div|h\d|tr)>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    from html import unescape

    text = unescape(text)
    return re.sub(r"[ \t]+", " ", text)


def _numbered_steps(text: str) -> list[str]:
    steps: list[str] = []
    flat = " ".join(str(text or "").split())
    for match in re.finditer(
        r"(?:^|\s)(?:step\s*)?\d{1,2}[.)]\s+(.{12,180}?)(?=(?:\s+\d{1,2}[.)])|$)",
        flat,
        re.I,
    ):
        step = match.group(1).strip(" .")
        if step and step not in steps:
            steps.append(step)
    return steps


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!])\s+", " ".join(str(text or "").split()))
    return [part.strip() for part in parts if len(part.strip()) > 20]


def _ingredient_lines(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line) < 4 or len(line) > 80:
            continue
        if not re.search(r"\b(cup|cups|tbsp|tsp|teaspoon|tablespoon|ounce|pound|clove|cloves)\b", line, re.I):
            continue
        found.extend(_extract_ingredients(line)[:1])
    return found


def _package_ingredients(label_text: str) -> str:
    match = re.search(r"\bingredients?\s*[:\-]\s*(.+)", str(label_text or ""), re.I)
    if not match:
        return ""
    return " ".join(match.group(1).split())[:300]


def _food_line(item: dict) -> str:
    amount = item.get("amount") or ""
    unit = str(item.get("unit") or "").strip()
    name = str(item.get("name") or "").strip()
    if str(amount) in {"", "1", "1.0"} and unit in {"", "serving"}:
        return name
    return " ".join(part for part in (str(amount), unit, name) if part).strip()


def _bullet_lines(items: list[dict], empty: str = "(amounts are on the recipe link)") -> list[str]:
    if not items:
        return [f"- {empty}"]
    return [f"- {_food_line(item)}" for item in items if item.get("name")]


def _plain_lines(items: list[dict], empty: str = "See the recipe link for amounts.") -> list[str]:
    if not items:
        return [empty]
    return [_food_line(item) for item in items if item.get("name")]


def _numbered(steps: list[str], empty: str = "") -> list[str]:
    clean = [step.strip() for step in steps if str(step).strip()]
    if not clean:
        return [empty] if empty else []
    return [f"{index}. {step}" for index, step in enumerate(clean, 1)]


def _extract_ingredients(text: str) -> list[dict[str, Any]]:
    """Very light ingredient extraction from a snippet. Best effort."""
    ingredients: list[dict[str, Any]] = []
    if not text:
        return ingredients
    for line in re.split(r"[.•\n]", text):
        line = line.strip()
        if not line:
            continue
        if re.search(
            r"\b(cup|cups|tbsp|tsp|tablespoon|teaspoon|oz|ounce|pound|lb|gram|g|kg|ml|liter|l)\b",
            line,
            re.I,
        ):
            match = re.match(
                r"([\d./\s]+)?\s*(cup|cups|tbsp|tsp|tablespoon|teaspoon|oz|ounce|pound|lb|gram|grams|g|kg|ml|liter|l)\s*(of\s+)?(.+)$",
                line,
                re.I,
            )
            if match:
                amount_str = match.group(1) or "1"
                unit = match.group(2)
                name = match.group(4)
                try:
                    amount = float(amount_str.strip())
                except ValueError:
                    amount = 1.0
                ingredients.append({"name": name.strip(), "amount": amount, "unit": unit, "prepared": ""})
            else:
                ingredients.append({"name": line, "amount": 1, "unit": "serving", "prepared": ""})
        elif len(ingredients) < 3 and len(line) <= 40 and " is " not in line.lower():
            ingredients.append({"name": line, "amount": 1, "unit": "serving", "prepared": ""})
    if not ingredients and 0 < len(text) <= 40 and " is " not in text.lower():
        ingredients.append({"name": text, "amount": 1, "unit": "serving", "prepared": ""})
    return ingredients[:12]
