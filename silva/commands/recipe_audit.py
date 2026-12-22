"""Silent recipe check. One card per tick, no speech and no console."""

from __future__ import annotations

import threading
import time

_started = False
_lock = threading.Lock()
_cursor = 0
_last_check = 0.0
_INTERVAL = 7.0


def start_recipe_audit() -> None:
    """Start the background checker once. Safe to call from startup."""
    global _started
    with _lock:
        if _started:
            return
        _started = True
    threading.Thread(target=_loop, name="silva-recipe-audit", daemon=True).start()


def note_recipe_audit() -> None:
    """An update finished. Kick one silent pass if the checker is already running."""
    if not _started:
        return
    threading.Thread(target=_safe_once, name="silva-recipe-audit-now", daemon=True).start()


def run_silent_recipe_check() -> None:
    """One recipe pass. Sleep does not skip it, and it never speaks."""
    global _last_check
    now = time.time()
    with _lock:
        if now - _last_check < _INTERVAL:
            return
        _last_check = now
    _safe_once()


def _loop() -> None:
    time.sleep(6)
    while True:
        run_silent_recipe_check()
        time.sleep(1.0)


def _safe_once() -> None:
    try:
        audit_next()
    except Exception as exc:
        from silva.logger import log_error

        log_error("Recipe audit failed", exc=exc, console=False)


def audit_next() -> bool:
    """File the next recipe into its folder and fill a missing card or picture."""
    global _cursor
    from silva.commands.recipe_store import get_recipe, list_recipes, upsert_recipe

    rows = list_recipes()
    if not rows:
        return False
    row = rows[_cursor % len(rows)]
    _cursor += 1
    recipe = get_recipe(str(row.get("id") or ""))
    if recipe is None or not recipe.name.strip():
        return False
    changed = _apply_folder(recipe)
    if _missing_picture(recipe) or not str(recipe.from_scratch or "").strip():
        changed = _fill_gaps(recipe) or changed
    if not changed:
        return False
    upsert_recipe(recipe)
    try:
        from silva.commands.knowledge_library import file_item

        file_item(recipe)
    except Exception as exc:
        from silva.logger import log_error

        log_error("Recipe audit library file failed", exc=exc, console=False)
    from silva.logger import log_info

    log_info(f"Recipe check filed {recipe.name} in {_where(recipe)}")
    _poke_window()
    return True


def _apply_folder(recipe) -> bool:
    from silva.commands.recipe_panels import classify_food

    text = " ".join(
        part
        for part in (
            recipe.label_text,
            recipe.from_scratch,
            recipe.instructions,
            recipe.what_it_is,
            recipe.meal_kind,
        )
        if part
    )
    from silva.commands.recipe_panels import recipe_title

    titled = recipe_title(recipe.name)
    changed = False
    if titled and titled != recipe.name:
        previous = recipe.name
        recipe.name = titled
        if not recipe.what_it_is or recipe.what_it_is.lower() == previous.lower():
            recipe.what_it_is = titled
        changed = True
    category, season = classify_food(recipe.name, text)
    if category and recipe.category != category:
        recipe.category = category
        changed = True
    if season and recipe.season != season:
        recipe.season = season
        changed = True
    return changed


def _missing_picture(recipe) -> bool:
    if str(recipe.reference_image or "").strip():
        return False
    return "finished" not in list(recipe.picture_roles or [])


def _fill_gaps(recipe) -> bool:
    from silva.commands.recipe_lookup import download_reference_image, finished_picture, lookup_recipe_web
    from silva.commands.recipe_store import IMAGE_DIR

    changed = False
    result = None
    try:
        result = lookup_recipe_web(recipe.name, label_text=recipe.label_text)
    except Exception as exc:
        from silva.logger import log_error

        log_error("Recipe audit lookup failed", exc=exc, console=False)
        result = None
    if result and not str(recipe.from_scratch or "").strip() and _same_food(recipe.name, result):
        card = str(result.get("from_scratch") or result.get("instructions") or "").strip()
        if card:
            recipe.from_scratch = card
            if not recipe.instructions:
                recipe.instructions = str(result.get("instructions") or card)
            changed = True
            changed = _apply_folder(recipe) or changed
    if _missing_picture(recipe):
        image_url = str((result or {}).get("image_url") or "")
        if not image_url:
            try:
                image_url = finished_picture(recipe.name)
            except Exception:
                image_url = ""
        if image_url:
            try:
                saved = download_reference_image(image_url, IMAGE_DIR, f"{recipe.id[:8]}-dish")
            except Exception:
                saved = ""
            if saved:
                recipe.reference_image = saved
                if saved not in recipe.image_paths:
                    recipe.image_paths.append(saved)
                    recipe.picture_roles.append("finished")
                changed = True
    return changed


def _same_food(stored: str, result: dict) -> bool:
    words = [word for word in stored.lower().split() if len(word) > 3]
    blob = f"{result.get('name', '')} {str(result.get('from_scratch') or '')[:500]}".lower()
    if not words:
        return True
    return all(word in blob for word in words)


def _where(recipe) -> str:
    season = str(recipe.season or "").strip()
    category = str(recipe.category or "").strip() or "Other"
    if season:
        return f"{season} / {category}"
    return category


def _poke_window() -> None:
    modules = []
    try:
        from silva.dev.live_update import _FRESH_GUI_MODULES

        fresh = _FRESH_GUI_MODULES.get("silva.gui.recipe_popup")
        if fresh is not None:
            modules.append(fresh)
    except Exception:
        pass
    import sys

    live = sys.modules.get("silva.gui.recipe_popup")
    if live is not None and live not in modules:
        modules.append(live)
    for module in modules:
        popup = getattr(module, "_popup", None)
        if popup is None or getattr(popup, "_closed", False):
            continue
        try:
            popup.root.after(0, popup._refresh_list)
        except Exception:
            continue
