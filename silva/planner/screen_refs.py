"""Silently store furniture pictures from the screens, and note bugs it can see."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from silva.config import CONFIG_DIR
from silva.logger import log_error, log_info

FIND_DIR = CONFIG_DIR / "planner" / "screen_finds"
STATE_FILE = FIND_DIR / "state.json"


def _stable_stop() -> threading.Event:
    """One stop flag that survives a live reload, so the running watcher can still be stopped."""
    box = getattr(threading, "_silva_screen_watch_box", None)
    event = box.get("stop") if isinstance(box, dict) else None
    if not isinstance(event, threading.Event):
        event = threading.Event()
        setattr(threading, "_silva_screen_watch_box", {"stop": event})
    return event


_LOCK = threading.Lock()
_stop = _stable_stop()
_thread: threading.Thread | None = None
_mode = ""
_seen: dict[str, str] = {}
_log_pos = 0


def _load_state() -> dict:
    if not STATE_FILE.is_file():
        return {"stored": 0, "session": 0, "watching": False, "mode": ""}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"stored": 0, "session": 0, "watching": False, "mode": ""}
    return data if isinstance(data, dict) else {"stored": 0, "session": 0, "watching": False, "mode": ""}


def _save_state(state: dict) -> None:
    FIND_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def picture_counts() -> dict[str, int | bool | str]:
    state = _load_state()
    with _LOCK:
        mode = _mode
    alive = (_thread is not None and _thread.is_alive()) or bool(_live_watch_threads())
    return {
        "stored": int(state.get("stored") or 0),
        "session": int(state.get("session") or 0),
        "watching": alive,
        "mode": mode or str(state.get("mode") or ""),
    }


_topic = False


def note_screen_topic() -> None:
    """Remember that the last thing they meant was screen monitoring."""
    global _topic
    _topic = True


def clear_screen_topic() -> None:
    global _topic
    _topic = False


def screen_topic() -> bool:
    """True while the watch is on, or after they have been talking about it."""
    return _topic or watching()


def watching() -> bool:
    with _LOCK:
        if _thread is not None and _thread.is_alive():
            return True
    return bool(_live_watch_threads())


def picture_count_sentence() -> str:
    counts = picture_counts()
    stored = int(counts["stored"])
    session = int(counts["session"])
    purpose = str(counts["mode"] or "help")
    if counts["watching"]:
        return (
            f"Screen watching is on for {purpose}. "
            f"I have added {session} pictures this time, and {stored} are saved. "
            "You can keep talking, or say what is on the screen."
        )
    if stored:
        return f"Screen watching is off. I have {stored} saved pictures from the screen."
    return "Screen watching is off. I have not saved any screen pictures yet."


def _live_watch_threads() -> list[threading.Thread]:
    return [
        item
        for item in threading.enumerate()
        if item.name == "silva-screen-finds" and item.is_alive()
    ]


def start_screen_watch(mode: str = "furniture") -> str:
    global _thread, _mode
    note_screen_topic()
    chosen = mode if mode in {"furniture", "bugs", "video", "help"} else "help"
    with _LOCK:
        _mode = chosen
        alive = _live_watch_threads()
        if alive:
            _thread = alive[0]
            _stop.clear()
            state = _load_state()
            state["watching"] = True
            state["mode"] = chosen
            _save_state(state)
            return _watch_reply(chosen, already=True)
        _stop.clear()
        state = _load_state()
        state["session"] = 0
        state["watching"] = True
        state["mode"] = chosen
        _save_state(state)
        _thread = threading.Thread(target=_loop, name="silva-screen-finds", daemon=True)
        _thread.start()
    return _watch_reply(chosen, already=False)


def _watch_reply(mode: str, *, already: bool) -> str:
    lead = "I'm still watching" if already else "I'm watching"
    if mode == "bugs":
        return f"{lead} the screen for problems. You can keep talking to me."
    if mode == "video":
        from silva.media.screen_record import start_player_recording

        return f"{lead} the video player. {start_player_recording()}"
    if mode == "help":
        return f"{lead} the screen in the background. Talk normally, or say what something is to save it."
    return f"{lead} the main screen for furniture. Say these are king beds, or whatever is on the screen, and I'll save that picture."


def stop_screen_watch(*, quiet: bool = False) -> str:
    global _mode
    _stop.set()
    with _LOCK:
        _mode = ""
        state = _load_state()
        state["watching"] = False
        state["mode"] = ""
        _save_state(state)
        session = int(state.get("session") or 0)
    video_note = ""
    try:
        from silva.media.screen_record import stop_player_recording

        video_note = stop_player_recording()
    except Exception as exc:
        log_error("Player recording stop failed", exc=exc)
    if quiet:
        log_info("Screen watch stopped.")
        return ""
    spoken = f"I stopped watching the screen. I saved {session} pictures this time."
    if video_note:
        spoken = f"{spoken} {video_note}"
    return spoken


def reveal_screen_pictures() -> str:
    """Open the folder of screen pictures so the user can see them."""
    import os

    FIND_DIR.mkdir(parents=True, exist_ok=True)
    count = len(list(FIND_DIR.glob("*.png")))
    log_info(f"Screen pictures folder: {FIND_DIR} ({count} pictures)")
    try:
        os.startfile(FIND_DIR)  # type: ignore[attr-defined]
    except Exception as exc:
        log_error("Could not open the screen picture folder", exc=exc)
        return f"The screen pictures are saved in {FIND_DIR}."
    if count:
        return f"I opened the folder. {count} screen pictures are saved there."
    return "I opened the folder. No screen pictures are saved there yet."


def recent_screenshot_saved(seconds: float = 180) -> bool:
    """True when a screen picture was stored in the last few minutes."""
    folders = [FIND_DIR]
    try:
        from silva.media.screenshot import SCREENSHOT_DIR

        folders.append(SCREENSHOT_DIR)
    except Exception:
        pass
    newest = 0.0
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.glob("*.png"):
            try:
                newest = max(newest, path.stat().st_mtime)
            except OSError:
                continue
    return bool(newest) and time.time() - newest <= seconds


def save_plain_screenshot(label: str = "") -> None:
    """Save the current screen in the background. No how-to steps and no spoken delay."""
    spoken = " ".join(str(label or "").split())

    def work() -> None:
        try:
            path = _grab_primary()
            if spoken and path is not None:
                global _subject
                _subject = spoken
                _file_tiles(path, spoken)
                from silva.planner.meshes import refresh_open_planner

                refresh_open_planner()
            if path is not None:
                log_info(f"Plain screenshot saved: {path.name}")
        except Exception as exc:
            log_error("Plain screenshot failed", exc=exc)

    threading.Thread(target=work, name="silva-plain-shot", daemon=True).start()


_subject = ""
_filed: set[str] = set()


def note_screen_subject(label: str) -> str:
    """Start a silent capture. The voice thread is free to keep taking commands."""
    global _subject
    spoken = " ".join(str(label or "").split())
    if not spoken:
        return ""
    _subject = spoken

    def work() -> None:
        try:
            path = _grab_primary()
            if path is not None:
                _file_tiles(path, spoken)
                from silva.planner.meshes import refresh_open_planner

                refresh_open_planner()
        except Exception as exc:
            log_error("Screen furniture capture failed", exc=exc)

    threading.Thread(target=work, name="silva-screen-tiles", daemon=True).start()
    return ""


def photo_tiles(image) -> list:
    """Cut a search-results screenshot into the individual pictures on it."""
    width, height = image.size
    if width < 80 or height < 80:
        return []
    top = min(140, height // 6)
    body = image.crop((0, top, width, height))
    cell = 170 if body.width >= 500 else 120
    tiles = []
    y = 0
    while y + 70 < body.height:
        x = 0
        while x + 70 < body.width:
            tile = body.crop((x, y, min(x + cell, body.width), min(y + cell, body.height)))
            if _looks_like_photo(tile):
                tiles.append(tile)
            x += cell
        y += cell
    return tiles


def _looks_like_photo(tile) -> bool:
    from PIL import ImageStat

    gray = tile.convert("L")
    stat = ImageStat.Stat(gray)
    if not stat.stddev or stat.stddev[0] < 16:
        return False
    return stat.mean[0] < 248


def _mean_color(tile) -> tuple[int, int, int]:
    pixel = tile.convert("RGB").resize((1, 1)).getpixel((0, 0))
    return int(pixel[0]), int(pixel[1]), int(pixel[2])


def _file_tiles(path: Path, label: str) -> None:
    from PIL import Image

    from silva.commands.planner_phrases import catalog_for_label

    if path.name in _filed:
        return
    _filed.add(path.name)
    spoken = " ".join(label.split())
    if spoken == "this":
        spoken = "screen"
    catalog_id = "" if spoken == "screen" else catalog_for_label(spoken)
    with Image.open(path) as image:
        tiles = photo_tiles(image.convert("RGB"))
        if not tiles:
            tiles = [image.convert("RGB")]
    first = tiles[0]
    reference = _write_tile(first, f"{catalog_id or 'screen'}_ref")
    if catalog_id:
        _store_as_object(catalog_id, reference)
        log_info(f"Screen watch used the first picture as {catalog_id.replace('_', ' ')}.")
    else:
        _add_new_object(spoken or "Screen object", reference)
    base = _mean_color(first)
    for index, tile in enumerate(tiles[1:], start=2):
        saved = _write_tile(tile, f"{catalog_id or 'extra'}_{index}")
        if sum(abs(base[channel] - _mean_color(tile)[channel]) for channel in range(3)) > 180:
            _add_new_object(f"{spoken} {index}", saved)
        elif catalog_id and index == 2:
            _store_as_object(f"{catalog_id}__side", saved)
        elif catalog_id and index == 3:
            _store_as_object(f"{catalog_id}__back", saved)
    log_info(f"Screen watch saved {len(tiles)} pictures from {path.name} for {spoken}.")


def _write_tile(tile, name: str) -> Path:
    folder = FIND_DIR / "tiles"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{name}_{time.strftime('%H%M%S')}.png"
    tile.save(dest)
    return dest


def _add_new_object(name: str, image: Path) -> None:
    from silva.planner.catalog import add_custom_item

    item = add_custom_item(name=name or "Custom object", image_path=str(image))
    log_info(f"Screen watch added {item.get('name')} to the planner.")


def _loop() -> None:
    global _log_pos
    while not _stop.is_set():
        try:
            with _LOCK:
                mode = _mode
            if mode == "bugs":
                _save_bug_screen()
                pause = 4.0
            elif mode == "video":
                from silva.media.screen_record import player_recording

                if not player_recording():
                    _save_furniture_screens()
                pause = 2.0
            else:
                _save_furniture_screens()
                pause = 4.0
        except Exception as exc:
            log_error("Screen picture watch failed", exc=exc)
            pause = 4.0
        _stop.wait(pause)


def _monitors() -> tuple[object | None, list]:
    try:
        from silva.gui.monitors import list_monitors
    except Exception:
        return None, []
    monitors = list(list_monitors() or [])
    if not monitors:
        return None, []
    primary = next((item for item in monitors if getattr(item, "is_primary", False)), monitors[0])
    others = [item for item in monitors if item is not primary]
    return primary, others


def _grab_primary() -> Path | None:
    primary, _others = _monitors()
    if primary is None:
        return None
    before = set(FIND_DIR.glob("main_*.png")) if FIND_DIR.is_dir() else set()
    _save_monitor(primary, main=True)
    after = set(FIND_DIR.glob("main_*.png")) if FIND_DIR.is_dir() else set()
    fresh = sorted(after - before, key=lambda item: item.stat().st_mtime)
    if fresh:
        return fresh[-1]
    existing = sorted(FIND_DIR.glob("main_*.png"), key=lambda item: item.stat().st_mtime)
    return existing[-1] if existing else None


def _store_as_object(catalog_id: str, source: Path) -> None:
    from silva.planner.catalog import mesh_photo_file, remember_mesh_photo
    from silva.planner.meshes import PHOTO_STYLE

    folder = mesh_photo_file().parent / "mesh_photos"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{catalog_id}.png"
    dest.write_bytes(source.read_bytes())
    remember_mesh_photo(catalog_id, str(dest), style=PHOTO_STYLE)


def _save_furniture_screens() -> None:
    primary, others = _monitors()
    if primary is not None:
        _save_monitor(primary, main=True)
    for monitor in others[:1]:
        _save_monitor(monitor, main=False)


def _save_monitor(monitor, *, main: bool) -> None:
    try:
        from PIL import ImageGrab
    except ImportError:
        return
    bbox = (int(monitor.left), int(monitor.top), int(monitor.right), int(monitor.bottom))
    image = ImageGrab.grab(bbox=bbox, all_screens=True)
    digest = hashlib.md5(image.resize((48, 27)).tobytes()).hexdigest()
    key = "main" if main else "other"
    if _seen.get(key) == digest:
        return
    _seen[key] = digest
    FIND_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = FIND_DIR / f"{'main' if main else 'other'}_{stamp}.png"
    image.thumbnail((1280, 720))
    image.save(path)
    state = _load_state()
    state["stored"] = int(state.get("stored") or 0) + 1
    state["session"] = int(state.get("session") or 0) + 1
    _save_state(state)
    log_info(f"Planner screen picture saved: {path.name}")
    if main and _subject:
        _file_tiles(path, _subject)


def _save_bug_screen() -> None:
    global _log_pos
    from silva.logger import log_path

    path = log_path()
    if not path.is_file():
        return
    size = path.stat().st_size
    if size < _log_pos:
        _log_pos = 0
    if size == _log_pos:
        return
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        handle.seek(_log_pos)
        fresh = handle.read()
        _log_pos = handle.tell()
    interesting = [line for line in fresh.splitlines() if "ERROR" in line or "Traceback" in line or "BUG REPORT" in line]
    if not interesting:
        return
    primary, _others = _monitors()
    shot = ""
    if primary is not None:
        try:
            from PIL import ImageGrab

            bbox = (int(primary.left), int(primary.top), int(primary.right), int(primary.bottom))
            image = ImageGrab.grab(bbox=bbox, all_screens=True)
            folder = CONFIG_DIR / "bug_reports"
            folder.mkdir(parents=True, exist_ok=True)
            picture = folder / f"screen_{time.strftime('%Y%m%d_%H%M%S')}.png"
            image.thumbnail((1280, 720))
            image.save(picture)
            shot = str(picture)
        except Exception as exc:
            log_error("Bug screen capture failed", exc=exc)
    note = "Screen watch saw a problem:\n" + "\n".join(interesting[-8:])
    if shot:
        note += f"\nScreenshot: {shot}"
    from silva.users.bug_reports import save_personal_bug

    save_personal_bug(note, source="screen")
