"""Recipe command handling - wires recipe phrases to store/lookup/GUI."""

from __future__ import annotations

import re

from silva.commands.recipe_store import (
    Recipe,
    Ingredient,
    compute_recipe_nutrition,
    delete_recipe,
    format_ingredient_line,
    format_nutrition,
    get_recipe,
    get_recipe_by_name,
    save_recipe,
)


def handle_recipe_speech(assistant, text: str, speech) -> bool:
    """Dispatch a matched recipe command."""
    if getattr(speech, "heard", ""):
        assistant._recipe_guess = speech.heard
    else:
        assistant._recipe_guess = None
    if speech.action == "open_organizer":
        return _open_organizer(assistant)
    if speech.action == "add_recipe":
        return _add_recipe_flow(assistant, speech.query)
    if speech.action == "view_item":
        return _view_item(assistant)
    if speech.action == "lookup_recipe":
        return _lookup_recipe(assistant, speech.query)
    if speech.action == "save_pending":
        return save_pending_recipe(assistant)
    if speech.action == "delete_recipe":
        return _delete_recipe(assistant, speech.query)
    if speech.action == "recipe_details":
        return _recipe_details(assistant, speech.query)
    if speech.action == "recipe_nutrition":
        return _recipe_nutrition(assistant, speech.query)
    return False


def _speak(assistant, text: str) -> None:
    say = getattr(assistant, "say", None)
    if callable(say):
        say(text, interruptible=True)


def _open_organizer(assistant, select_id: str = "", *, announce: bool = True) -> bool:
    """Open the recipe organizer without blocking the listen loop."""
    try:
        module = _popup_module()
        opener = getattr(module, "open_recipe_popup", None)
        if not callable(opener):
            raise RuntimeError("Recipe organizer is missing")
        try:
            opener(select_id=select_id)
        except TypeError:
            opener()
        if announce:
            _speak(assistant, "Recipe organizer is open.")
        return True
    except Exception as exc:
        from silva.logger import log_error
        log_error("Recipe organizer failed to open", exc=exc)
        _speak(assistant, "I could not open the recipe organizer right now.")
        return False


def _popup_module():
    try:
        from silva.dev.live_update import load_gui_module_from_disk

        fresh = load_gui_module_from_disk("silva.gui.recipe_popup")
        if fresh is not None and hasattr(fresh, "open_recipe_popup"):
            return fresh
    except Exception:
        pass
    from silva.gui import recipe_popup

    return recipe_popup


def _view_item(assistant) -> bool:
    """Look at the monitor once, read the item, and store it."""
    from silva.commands.recipe_queue import quiet

    if not quiet(assistant):
        _speak(assistant, "Looking at the item on your screen.")

    def work() -> None:
        try:
            from silva.commands.recipe_scan import capture_view_image

            path = capture_view_image()
        except Exception as exc:
            from silva.logger import log_error

            log_error("Recipe screen look failed", exc=exc)
            path = ""
        if not path:
            _speak(assistant, "I could not see the screen just now.")
            return
        from silva.commands.recipe_queue import hold, quiet

        recipe = _store_from_images(assistant, [path], name="")
        if recipe is None or _unnamed(recipe):
            if not quiet(assistant):
                _speak(assistant, "I stored the screen picture, but I could not tell what the item is.")
            if recipe is not None and quiet(assistant):
                hold(recipe.name, recipe.id)
            if recipe is not None and not quiet(assistant):
                _open_organizer(assistant, recipe.id, announce=False)
            return
        if quiet(assistant):
            hold(recipe.name, recipe.id)
            return
        _speak(assistant, _spoken_card(recipe))
        _open_organizer(assistant, recipe.id, announce=False)

    import threading

    threading.Thread(target=work, name="silva-recipe-view", daemon=True).start()
    return True


def _add_recipe_flow(assistant, name: str) -> bool:
    """Prompt for recipe details and save."""
    if not name:
        _speak(assistant, "What is the name of the recipe?")
        return True
    existing = get_recipe_by_name(name)
    if existing:
        _speak(assistant, f"A recipe called {name} already exists. I can update it instead.")
    _speak(assistant, f"I'm ready to save {name}. Tell me the ingredients and instructions, or open the recipe organizer to add them by hand.")
    return True


def _lookup_recipe(assistant, query: str) -> bool:
    """Find how to make the named food, or say a result already stored."""
    from silva.commands.recipe_phrases import food_name
    from silva.commands.recipe_queue import drop_held, enqueue, held_id, hold, quiet

    name = food_name(query)
    if name and name.lower() in {"how to", "how to make", "open the", "open the open the"}:
        name = ""
    if not name:
        current = get_recipe(str(getattr(assistant, "_last_recipe_id", "") or ""))
        if current is not None and current.name:
            name = food_name(current.name)
        else:
            return _view_item(assistant)
    ready = _ready_recipe(name)
    if ready is not None:
        drop_held(name)
        if quiet(assistant):
            hold(name, ready.id)
            return True
        _speak(assistant, _spoken_card(ready))
        _open_organizer(assistant, ready.id, announce=False)
        return True
    if not quiet(assistant):
        _speak(assistant, f"Looking up how to make {name}.")

    def work() -> None:
        recipe = _store_from_lookup(assistant, name, image_paths=[])
        if recipe is None:
            if not quiet(assistant):
                _speak(assistant, f"I could not find how to make {name}.")
            return
        if quiet(assistant):
            hold(name, recipe.id)
            return
        drop_held(name)
        _speak(assistant, _spoken_card(recipe))
        _open_organizer(assistant, recipe.id, announce=False)

    if not enqueue(name, work) and held_id(name):
        return True
    return True


def _store_from_images(assistant, paths: list[str], name: str, *, lookup: bool = True) -> Recipe | None:
    from silva.commands.recipe_panels import split_pictures
    from silva.commands.recipe_scan import parse_food_label, read_image_text

    expanded: list[str] = []
    roles: list[str] = []
    for path in paths:
        parts = split_pictures(path)
        if not parts:
            expanded.append(path)
            roles.append("front")
            continue
        for saved, role in parts:
            expanded.append(saved)
            roles.append(role)
    paths = expanded or list(paths)
    if not roles:
        roles = ["front"] * len(paths)
    texts = []
    parsed = {"name": "", "label_health": {}, "label_text": ""}
    order = [index for index, role in enumerate(roles) if role in {"front", "label"}]
    order += [index for index, role in enumerate(roles) if role not in {"front", "label"}]
    for index in order[:8]:
        path = paths[index]
        role = roles[index]
        try:
            if role in {"front", "label"}:
                from silva.commands.recipe_scan import zoom_text

                texts.append(zoom_text(path))
            else:
                texts.append(read_image_text(path))
        except Exception:
            texts.append("")
        parsed = parse_food_label("\n".join(part for part in texts if part))
        health = parsed.get("label_health") or {}
        if parsed.get("name") and (health.get("calories") or health.get("protein")) and re.search(
            r"\b(sauce|glaze|fully cooked|ready to heat)\b", str(parsed.get("label_text") or ""), re.I
        ):
            break
    found_name = name or str(parsed.get("name") or "")
    if not lookup:
        recipe = _recipe_from_parts(
            name=found_name or "Untitled item",
            result={},
            image_paths=paths,
            label_text=str(parsed.get("label_text") or ""),
            label_health=dict(parsed.get("label_health") or {}),
            health_source="label" if parsed.get("label_health") else "",
        )
        from silva.commands.recipe_store import upsert_recipe

        saved = upsert_recipe(recipe)
        assistant._pending_recipe = None
        assistant._last_recipe_id = saved.id
        return _finish_item(assistant, saved, roles)
    saved = _store_from_lookup(
        assistant,
        found_name,
        image_paths=paths,
        label_text=str(parsed.get("label_text") or ""),
        label_health=dict(parsed.get("label_health") or {}),
        health_source="label" if parsed.get("label_health") else "",
    )
    return _finish_item(assistant, saved, roles) if saved is not None else None


def _finish_item(assistant, recipe: Recipe, roles: list[str]) -> Recipe:
    from silva.commands.recipe_panels import meal_kind_from_text
    from silva.commands.recipe_store import upsert_recipe

    if roles:
        recipe.picture_roles = list(roles)
    if not recipe.meal_kind:
        recipe.meal_kind = meal_kind_from_text(
            " ".join(
                part
                for part in (recipe.label_text, recipe.from_scratch, recipe.instructions, recipe.name)
                if part
            )
        )
    saved = upsert_recipe(recipe)
    assistant._last_recipe_id = saved.id
    _remember_item(saved)
    return saved


def _remember_item(recipe: Recipe) -> None:
    try:
        from silva.commands.knowledge_library import file_item

        file_item(recipe)
    except Exception as exc:
        from silva.logger import log_error

        log_error("Knowledge library file failed", exc=exc)


def _store_from_lookup(
    assistant,
    name: str,
    *,
    image_paths: list[str],
    label_text: str = "",
    label_health: dict | None = None,
    health_source: str = "",
    quiet: bool = False,
) -> Recipe | None:
    result = None
    if name:
        try:
            from silva.commands.recipe_lookup import lookup_recipe_web

            result = lookup_recipe_web(name, label_text=label_text)
        except Exception as exc:
            from silva.logger import log_error

            log_error("Recipe web lookup failed", exc=exc, console=not quiet)
            result = None
    if result is None and not image_paths and not label_text:
        return None
    merged_health = dict(label_health or {})
    for key, value in dict((result or {}).get("label_health") or {}).items():
        merged_health.setdefault(key, value)
    label_health = merged_health
    recipe = _recipe_from_parts(
        name=name or (result or {}).get("name") or "Untitled item",
        result=result or {},
        image_paths=image_paths,
        label_text=label_text,
        label_health=label_health or {},
        health_source=health_source,
    )
    from silva.commands.recipe_store import upsert_recipe

    saved = upsert_recipe(recipe)
    assistant._pending_recipe = result
    assistant._last_recipe_id = saved.id
    return saved


def _recipe_from_parts(
    *,
    name: str,
    result: dict,
    image_paths: list[str],
    label_text: str,
    label_health: dict,
    health_source: str,
) -> Recipe:
    import uuid

    from silva.commands.recipe_lookup import download_reference_image
    from silva.commands.recipe_store import IMAGE_DIR, store_images

    recipe_id = uuid.uuid4().hex
    stored = store_images(image_paths, recipe_id) if image_paths else []
    reference = ""
    image_url = str(result.get("image_url") or "")
    if not image_url:
        try:
            from silva.commands.recipe_lookup import finished_picture

            image_url = finished_picture(str(result.get("name") or name or ""))
        except Exception:
            image_url = ""
    if image_url:
        try:
            reference = download_reference_image(image_url, IMAGE_DIR, f"{recipe_id}-dish")
        except Exception:
            reference = ""
    if reference and reference not in stored:
        stored.append(reference)
    ingredients = [
        Ingredient(
            name=str(item.get("name", "")),
            amount=float(item.get("amount", 0) or 0),
            unit=str(item.get("unit", "")),
            prepared=str(item.get("prepared", "")),
        )
        for item in result.get("ingredients", [])
        if str(item.get("name", "")).strip()
    ]
    pictures = {str(item.get("name") or "").strip().lower(): str(item.get("url") or "") for item in result.get("ingredient_pictures") or []}
    for index, ingredient in enumerate(ingredients):
        picture = pictures.get(ingredient.name.strip().lower(), "")
        if not picture:
            continue
        try:
            saved_picture = download_reference_image(picture, IMAGE_DIR, f"{recipe_id}-buy-{index}")
        except Exception:
            saved_picture = ""
        if saved_picture:
            ingredient.image = saved_picture
            stored.append(saved_picture)
    from silva.commands.recipe_panels import classify_food

    food_name = str(result.get("name") or name or "Untitled item")
    category, season = classify_food(
        food_name,
        " ".join(
            part
            for part in (
                str(result.get("from_scratch") or ""),
                str(result.get("instructions") or ""),
                label_text,
            )
            if part
        ),
    )
    if str(result.get("category") or "").strip():
        category = str(result.get("category") or "").strip()
    if str(result.get("season") or "").strip():
        season = str(result.get("season") or "").strip()
    roles = ["finished" if path == reference else "picture" for path in stored]
    recipe = Recipe(
        id=recipe_id,
        name=food_name,
        what_it_is=str(result.get("name") or name or ""),
        ingredients=ingredients,
        instructions=str(result.get("instructions") or ""),
        from_scratch=str(result.get("from_scratch") or result.get("instructions") or ""),
        category=category,
        source_url=str(result.get("source_url") or ""),
        sources=list(result.get("sources") or []),
        image_path=stored[0] if stored else "",
        image_paths=stored,
        reference_image=reference,
        servings=int(result.get("servings") or 1),
        label_text=label_text,
        label_health={str(key): str(value) for key, value in label_health.items() if value},
        health_source=health_source,
        season=season,
        picture_roles=roles,
    )
    totals, per_serving = compute_recipe_nutrition(recipe)
    recipe.total_nutrition = totals
    recipe.per_serving_nutrition = per_serving
    return recipe


def _spoken_card(recipe: Recipe) -> str:
    name = recipe.what_it_is or recipe.name or "that item"
    kind = recipe.meal_kind.strip()
    parts = [f"This is {name}, a {kind}." if kind else f"This is {name}."]
    health = recipe.label_health or {}
    bits = []
    if health.get("calories"):
        bits.append(f"{health['calories']} calories")
    if health.get("fat"):
        bits.append(f"{health['fat']} of fat")
    if health.get("sodium"):
        bits.append(f"{health['sodium']} of sodium")
    if health.get("serving") and bits:
        bits.append(f"per {health['serving']}")
    if bits and recipe.health_source == "label":
        parts.append("The label says " + ", ".join(bits) + ".")
    elif bits:
        parts.append("I stored " + ", ".join(bits) + ".")
    elif recipe.label_text:
        parts.append("I stored the label, but the health numbers were not readable.")
    if recipe.from_scratch:
        if "sauce" in recipe.from_scratch.lower() or "glaze" in recipe.from_scratch.lower():
            parts.append("The recipe card and the site-style steps are in the organizer, including the sauce.")
        else:
            parts.append("The recipe card and the site-style steps are in the organizer.")
    if any(item.image for item in recipe.ingredients):
        parts.append("Pictures of what to buy are in the organizer.")
    buy = [item for item in recipe.sources if item.get("kind") == "buy" and item.get("url")]
    if buy:
        parts.append("The places to get it are links you can click in the organizer.")
    return " ".join(parts)


def _ready_recipe(name: str) -> Recipe | None:
    """A stored recipe, including one finished while she was asleep."""
    from silva.commands.recipe_queue import held_id

    recipe_id = held_id(name)
    if recipe_id:
        found = get_recipe(recipe_id)
        if found is not None:
            return found
    found = get_recipe_by_name(name)
    if found is not None and (found.from_scratch or found.instructions or found.ingredients):
        return found
    return None


def _delete_recipe(assistant, name: str) -> bool:
    if not name:
        _speak(assistant, "Which recipe should I delete?")
        return True
    recipe = get_recipe_by_name(name)
    if not recipe:
        _speak(assistant, f"I don't have a recipe called {name}.")
        return True
    delete_recipe(recipe.id)
    _speak(assistant, f"Deleted {name} from your recipes.")
    return True


def _recipe_details(assistant, name: str) -> bool:
    if not name:
        _speak(assistant, "Which recipe would you like details for?")
        return True
    recipe = get_recipe_by_name(name)
    if not recipe:
        _speak(assistant, f"I don't have a recipe called {name}.")
        return True
    lines = [f"{name} serves {recipe.servings}."]
    if recipe.category:
        lines.append(f"Category: {recipe.category}.")
    if recipe.ingredients:
        lines.append("Ingredients: " + "; ".join(format_ingredient_line(i) for i in recipe.ingredients[:6]))
        if len(recipe.ingredients) > 6:
            lines.append(f"and {len(recipe.ingredients) - 6} more.")
    if recipe.instructions:
        lines.append(f"Instructions: {recipe.instructions[:300]}")
    if recipe.source_url:
        lines.append(f"Source: {recipe.source_url}")
    _speak(assistant, " ".join(lines))
    return True


def _recipe_nutrition(assistant, name: str) -> bool:
    if not name:
        _speak(assistant, "Which recipe's nutrition would you like?")
        return True
    recipe = get_recipe_by_name(name)
    if not recipe:
        _speak(assistant, f"I don't have a recipe called {name}.")
        return True
    totals, per_serving = compute_recipe_nutrition(recipe)
    recipe.total_nutrition = totals
    recipe.per_serving_nutrition = per_serving
    save_recipe(recipe)
    _speak(assistant, f"Per serving of {name}: {format_nutrition(per_serving)}.")
    return True


def lookup_named(name: str) -> Recipe | None:
    """Look up one stored food again and say how it is made."""

    class _Hold:
        _pending_recipe = None
        _last_recipe_id = ""

    recipe = _store_from_lookup(_Hold(), name, image_paths=[])
    _say_live(recipe, missing=f"I could not find how to make {name}.")
    return recipe


def ingest_dropped_images(paths: list[str]) -> Recipe | None:
    """Store a copied or dropped picture quietly, then refresh that same item."""

    class _Hold:
        _pending_recipe = None
        _last_recipe_id = ""

    holder = _Hold()
    recipe = _store_from_images(holder, list(paths), name="", lookup=False)
    if recipe is None or _unnamed(recipe):
        return recipe
    title = (recipe.what_it_is or recipe.name or "").strip().lower()
    if title in {"", "untitled item"}:
        return recipe
    try:
        updated = _store_from_lookup(
            holder,
            recipe.name,
            image_paths=list(recipe.image_paths),
            label_text=recipe.label_text,
            label_health=dict(recipe.label_health),
            health_source=recipe.health_source,
            quiet=True,
        )
    except Exception as exc:
        from silva.logger import log_error

        log_error("Recipe refresh failed", exc=exc, console=False)
        updated = None
    if updated is not None:
        if not updated.meal_kind:
            updated.meal_kind = recipe.meal_kind
        if not updated.picture_roles:
            updated.picture_roles = list(recipe.picture_roles)
        _remember_item(updated)
    return updated or recipe


def _say_live(recipe: Recipe | None, *, missing: str = "") -> None:
    try:
        from silva.conversation.talking_head import _registered_assistant

        live = _registered_assistant()
    except Exception:
        live = None
    if live is None:
        return
    if recipe is None:
        if missing:
            _speak(live, missing)
        return
    if _unnamed(recipe) and missing:
        _speak(live, missing)
        return
    _speak(live, _spoken_card(recipe))
    live._last_recipe_id = recipe.id


def _unnamed(recipe: Recipe) -> bool:
    title = (recipe.what_it_is or recipe.name or "").strip().lower()
    return title in {"", "untitled item"} and not recipe.label_health and not recipe.from_scratch


def save_pending_recipe(assistant) -> bool:
    """Save a recipe that was stashed during lookup."""
    result = getattr(assistant, "_pending_recipe", None)
    if not result:
        _speak(assistant, "I don't have a recipe waiting to be saved.")
        return False
    name = result.get("name", "")
    if not name:
        _speak(assistant, "That recipe has no name to save under.")
        return False
    recipe = _recipe_from_parts(
        name=name,
        result=result,
        image_paths=[],
        label_text="",
        label_health={},
        health_source="",
    )
    from silva.commands.recipe_store import upsert_recipe

    saved = upsert_recipe(recipe)
    assistant._pending_recipe = None
    assistant._last_recipe_id = saved.id
    _speak(assistant, f"Saved {saved.name} to your recipes.")
    _open_organizer(assistant, saved.id, announce=False)
    return True
