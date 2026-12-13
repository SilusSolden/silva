"""Describe a camera frame and compare it with a picture the user chooses."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import numpy as np

from silva.logger import log_error, log_info

_speaker = None
_REGION_NAMES = (
    ("top left", 0, 0),
    ("top center", 0, 1),
    ("top right", 0, 2),
    ("middle left", 1, 0),
    ("center", 1, 1),
    ("middle right", 1, 2),
    ("bottom left", 2, 0),
    ("bottom center", 2, 1),
    ("bottom right", 2, 2),
)


def set_scene_speaker(speaker) -> None:
    global _speaker
    _speaker = speaker


def speak_scene(text: str) -> None:
    speaker = _speaker
    if not callable(speaker) or not text:
        return
    threading.Thread(target=lambda: speaker(text), name="silva-scene-speak", daemon=True).start()


_last_holding = None


def _monitor_color(blue: int, green: int, red: int) -> str:
    """Name a screen color, including a dark graphic that is not plain black."""
    peak = max(red, green, blue)
    floor = min(red, green, blue)
    if peak < 12:
        return "black"
    if peak - floor < 14:
        if peak > 210:
            return "white"
        if peak > 150:
            return "light gray"
        if peak > 70:
            return "gray"
        if peak > 28:
            return "dark gray"
        return "black"
    import colorsys

    hue, _sat, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    degree = hue * 360
    if degree < 15 or degree >= 345:
        name = "red"
    elif degree < 40:
        name = "orange"
    elif degree < 70:
        name = "yellow"
    elif degree < 165:
        name = "green"
    elif degree < 200:
        name = "teal"
    elif degree < 255:
        name = "blue"
    elif degree < 295:
        name = "purple"
    else:
        name = "pink"
    if value < 0.22:
        return f"dark {name}"
    if value > 0.82:
        return f"light {name}"
    return name


def _patch_color(crop) -> str:
    import numpy as np

    if crop is None or getattr(crop, "size", 0) == 0:
        return "empty"
    pixels = crop.reshape(-1, 3).astype(np.int16)
    if len(pixels) > 800:
        pixels = pixels[:: max(1, len(pixels) // 800)]
    blue, green, red = np.median(pixels, axis=0)
    return _monitor_color(int(blue), int(green), int(red))


def _monitor_shapes(frame) -> list[str]:
    """Shapes in the picture, whatever the graphic is."""
    try:
        import cv2
    except Exception:
        return []
    import math

    height, width = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 30, 90)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_limit = float(height * width)
    found: list[tuple[float, str]] = []
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < area_limit * 0.004 or area > area_limit * 0.55:
            continue
        peri = float(cv2.arcLength(contour, True))
        if peri <= 1:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        crop = frame[y : y + h, x : x + w]
        if crop.size == 0:
            continue
        circular = 4.0 * math.pi * area / (peri * peri)
        if circular >= 0.55:
            shape = "round"
        elif w > h * 1.6:
            shape = "wide"
        elif h > w * 1.6:
            shape = "tall"
        else:
            shape = "compact"
        place = _place_phrase(width, height, (x, y, w, h))
        found.append((area, f"a {shape} {_patch_color(crop)} shape {place}"))
    found.sort(key=lambda item: item[0], reverse=True)
    unique: list[str] = []
    for _area, text in found:
        if text not in unique:
            unique.append(text)
        if len(unique) >= 3:
            break
    return unique


def describe_monitor_frame(frame, *, label: str = "main monitor") -> str:
    """A spoken description of one display. The picture is described as it is."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return f"I could not see the {label}."
    import numpy as np

    small = frame
    if frame.shape[0] > 180 or frame.shape[1] > 320:
        try:
            import cv2

            small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
        except Exception:
            small = frame[:: max(1, frame.shape[0] // 90), :: max(1, frame.shape[1] // 160)]
    gray = small.mean(axis=2)
    level = float(gray.mean())
    if level < 28:
        light = "dark"
    elif level < 90:
        light = "dim"
    elif level < 170:
        light = "moderately lit"
    else:
        light = "bright"
    height, width = small.shape[:2]
    cells: list[tuple[str, str, float]] = []
    names = (
        ("top left", 0, 0),
        ("top center", 0, 1),
        ("top right", 0, 2),
        ("middle left", 1, 0),
        ("center", 1, 1),
        ("middle right", 1, 2),
        ("bottom left", 2, 0),
        ("bottom center", 2, 1),
        ("bottom right", 2, 2),
    )
    for name, row, col in names:
        y0, y1 = int(height * row / 3), int(height * (row + 1) / 3)
        x0, x1 = int(width * col / 3), int(width * (col + 1) / 3)
        crop = small[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        cells.append((name, _patch_color(crop), float(crop.mean())))
    lead = f"On the {label}, the picture is {light}."
    if not cells:
        return lead
    counts: dict[str, int] = {}
    for _name, color, _luma in cells:
        counts[color] = counts.get(color, 0) + 1
    common = max(counts, key=counts.get)
    standouts = [(name, color) for name, color, _luma in cells if color != common]
    bright = max(cells, key=lambda item: item[2])
    parts = [lead, f"Most of it is {common}."]
    if standouts:
        shown = ", ".join(f"the {name} is {color}" for name, color in standouts[:4])
        parts.append(f"{shown[0].upper()}{shown[1:]}.")
    elif bright[2] > level + 35:
        parts.append(f"The brightest part is the {bright[0]}.")
    shapes = _monitor_shapes(frame)
    if shapes:
        parts.append("I see " + ", ".join(shapes) + ".")
    elif float(np.std(gray)) < 8:
        parts.append("It is one even field, with no separate shape standing out.")
    else:
        parts.append("The tones change across the picture, without one clean shape.")
    return " ".join(parts)


def describe_main_monitor() -> str:
    return describe_monitors_for("what do you see on the main monitor")


def describe_monitors_for(text: str) -> str:
    """Describe the monitor he named, or every monitor when he says any."""
    from silva.commands.measurement_phrases import monitor_look_which, note_monitor_subject
    from silva.media.screenshot import monitor_count

    which = monitor_look_which(text) or "main"
    note_monitor_subject(which)
    total = monitor_count()
    if which == "both":
        spoken = [_one_monitor(0, "main monitor")]
        if total > 1:
            spoken.append(_one_monitor(1, "other monitor"))
        return " ".join(spoken)
    if which == "other" and total > 1:
        return _one_monitor(1, "other monitor")
    return _one_monitor(0, "main monitor")


def _one_monitor(index: int, label: str) -> str:
    try:
        from silva.media.screenshot import capture_ordered_monitor

        frame, path = capture_ordered_monitor(index, save=True)
    except Exception:
        return f"I could not see the {label}."
    spoken = describe_monitor_frame(frame, label=label)
    try:
        from silva.media.screen_words import read_screen_words

        words = read_screen_words(path)
    except Exception:
        words = ""
    if words:
        spoken = f"{spoken} I can read {words}."
    return spoken


def describe_scene(frame, *, focus: str = "scene", query: str = "", user_id: str = "") -> str:
    """Describe colors, shapes, a face if one is visible, and the surrounding frame."""
    global _last_holding
    if frame is None or getattr(frame, "size", 0) == 0:
        _last_holding = None
        return "The picture is empty, so I cannot describe it."
    if focus == "holding":
        return _holding_speech(frame, query=query, user_id=user_id)
    if focus == "looking":
        return _looking_speech(frame, user_id=user_id)
    _last_holding = None
    light = _light_phrase(frame)
    appearance = _appearance_phrase(frame)
    room = _room_phrase(frame)
    if focus == "appearance":
        body = f"{appearance} {light}"
    elif focus == "room":
        body = f"{room} {light}"
    else:
        height = frame.shape[0]
        lower = frame[(height * 2) // 3 :]
        body = f"{appearance} The lower part is mostly {_dominant_name(lower)}. {room} {light}"
    return " ".join(body.split())


def save_holding_zoom(image_path: str) -> str:
    """Write the enlarged hand crop beside the camera picture, when the object was small."""
    read = _last_holding
    zoom = getattr(read, "focus_frame", None)
    if zoom is None:
        zoom = getattr(read, "zoom_frame", None)
    if zoom is None or not image_path:
        return ""
    import cv2

    path = Path(image_path)
    target = path.with_name(f"{path.stem}_hand_zoom.png")
    try:
        if not cv2.imwrite(str(target), zoom):
            return ""
    except Exception as exc:
        log_error("Could not save the zoomed hand picture", exc=exc)
        return ""
    return str(target)


_DROP_NOISE = {
    "www",
    "com",
    "net",
    "org",
    "html",
    "jpg",
    "jpeg",
    "png",
    "gif",
    "webp",
    "bmp",
    "mp4",
    "webm",
    "mov",
    "mkv",
    "avi",
    "google",
    "gstatic",
    "img",
    "image",
    "images",
    "upload",
    "thumb",
    "thumbnail",
    "http",
    "https",
}


def topic_from_dropped_name(source: str) -> str:
    """Read a plain name out of a dragged file name or web address."""
    import re
    from urllib.parse import parse_qs, unquote, urlparse

    text = unquote(str(source or "").strip())
    if text.lower().startswith("http"):
        parsed = urlparse(text)
        query = parse_qs(parsed.query)
        for key in ("q", "query", "search"):
            if query.get(key):
                text = query[key][0]
                break
        else:
            text = query.get("imgurl", [parsed.path])[0]
    stem = Path(str(text).split("?")[0]).stem
    stem = re.sub(r"[_\-]+", " ", stem)
    words = []
    for word in re.findall(r"[a-z0-9]+", stem.lower()):
        if word in _DROP_NOISE or word.isdigit() or re.fullmatch(r"[0-9a-f]{8,}", word):
            continue
        words.append(word)
    return " ".join(words[:8])


def identify_dropped_media(
    source: str,
    *,
    kind: str,
    camera_path: str = "",
    added_by: str = "",
    display_name: str = "",
) -> str:
    """Save a dropped picture or video, then look up what that name is."""
    topic = topic_from_dropped_name(display_name or source)
    if not topic:
        return "I have what you dropped, but the file name did not say what it is. Type a name or say name it."
    from silva.commands.knowledge_skim import skim_topic
    from silva.commands.knowledge_store import remember_result

    try:
        found = skim_topic(topic)
    except Exception as exc:
        log_error("Dropped media lookup failed", exc=exc)
        found = None
    title = topic
    spoken = ""
    if found is not None and (found.title or found.spoken):
        title = found.title or topic
        spoken = found.spoken or ""
        remember_result(added_by or "guest", title, found.full or spoken)
    if kind == "video":
        _remember_dropped_video(source, title=title, spoken=spoken)
        lead = f"I asked what this video is. Here is what I found about {title}."
        return f"{lead} {spoken}".strip()
    if camera_path and Path(camera_path).is_file():
        saved = adopt_reference(
            camera_path,
            source,
            label=title,
            query=topic,
            description=spoken[:240],
            added_by=added_by,
        )
        return f"I asked what this picture is. {saved}"
    saved_path = save_chosen_reference(source, label=title, added_by=added_by)
    if saved_path is None:
        return f"I could not save the picture of {title}."
    lead = f"I asked what this picture is. I saved it as {title}."
    return f"{lead} {spoken}".strip()


def _remember_dropped_video(source: str, *, title: str, spoken: str) -> None:
    import json

    from silva.media.reference_images import ensure_store

    folder = ensure_store() / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    record = {
        "title": title,
        "source": str(source),
        "spoken": spoken[:500],
    }
    path = folder / "dropped_videos.json"
    rows: list = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                rows = loaded
        except (OSError, json.JSONDecodeError):
            rows = []
    rows.append(record)
    path.write_text(json.dumps(rows[-40:], indent=2), encoding="utf-8")
    log_info(f"Remembered dropped video {title}.")


def friendly_reference_name(label: str) -> str:
    """Turn a file name into something that can be spoken. Gyazo hashes stay unnamed."""
    import re

    stem = Path(str(label or "")).stem.replace("_", " ").replace("-", " ").strip()
    compact = re.sub(r"\s+", "", stem)
    if re.fullmatch(r"[0-9a-fA-F]{16,}", compact):
        return "Gyazo picture"
    cleaned = re.sub(r"\s+", " ", stem)
    return cleaned[:60] or "reference picture"


def reference_verification_speech(name: str, comparison: str) -> str:
    return (
        f"I am using {name} as the reference and I will remember it. "
        f"I checked it against the camera picture. {comparison}"
    )


def stage_reference_image(path_or_url: str) -> Path | None:
    """Copy a local picture or download a web picture for viewing, without saving it yet."""
    source = str(path_or_url or "").strip()
    local = Path(source)
    if local.is_file():
        return local
    if source.startswith("http://") or source.startswith("https://"):
        return _download_image(source)
    return None


_GENERIC_NAMES = {
    "gyazo picture",
    "gyazo screenshot",
    "reference picture",
    "camera picture",
    "internet picture",
    "object",
    "screenshot",
}
_reference_hooks: dict = {}


def register_reference_hooks(**hooks) -> None:
    _reference_hooks.clear()
    _reference_hooks.update({key: value for key, value in hooks.items() if callable(value)})


def clear_reference_hooks() -> None:
    _reference_hooks.clear()


def apply_reference_name(name: str) -> str:
    setter = _reference_hooks.get("set_name")
    if callable(setter):
        setter(name)
        return f"I set the name to {name} and saved the picture as that."
    latest = _latest_scene_image()
    if latest is None:
        return "Open the camera picture first, then tell me the name."
    return adopt_reference(str(latest), str(latest), label=name)


def apply_reference_description(text: str) -> str:
    setter = _reference_hooks.get("set_description")
    if not callable(setter):
        return "Open the camera picture first, then tell me the description."
    setter(text)
    return "I wrote that description. It stays with the picture when you save it."


def open_reference_description() -> str:
    opener = _reference_hooks.get("open_description")
    if not callable(opener):
        return "Open the camera picture first, then say open the description box."
    opener()
    return "The description box is open in its own window. You can move it or hide it."


def show_reference_image(path: str) -> bool:
    shower = _reference_hooks.get("show_image")
    if not callable(shower):
        return False
    shower(path)
    return True


def adopt_reference(
    camera_path: str,
    source: str,
    *,
    label: str,
    query: str = "",
    description: str = "",
    added_by: str = "",
) -> str:
    """Save the picture the user chose, remember its name, and cross-check the camera."""
    name = friendly_reference_name(label or query)
    if name.lower() in _GENERIC_NAMES:
        return "Type a name or say name it, then I can save this picture as that object."
    saved = save_chosen_reference(source, label=name, added_by=added_by)
    if saved is None:
        return f"I could not save {name} as the reference."
    comparison = compare_to_reference(_read_image(camera_path), _read_image(saved), label=name)
    speech = reference_verification_speech(name, comparison)
    if description.strip():
        speech += f" I saved this description: {description.strip()}"
    _remember_reference(saved, name=name, query=query, comparison=comparison, description=description)
    log_info(f"Remembered camera reference {name} at {saved}.")
    return speech


def _remember_reference(path: Path, *, name: str, query: str, comparison: str, description: str = "") -> None:
    from silva.media.reference_images import load_index, update_reference

    target = str(path)
    record = next((item for item in load_index() if str(item.get("path") or "") == target), None)
    if record is None:
        return
    note = f"Remembered as {name}."
    if description.strip():
        note += f" Description: {description.strip()}"
    if query:
        note += f" Search: {query}."
    note += " " + comparison
    update_reference(str(record.get("id") or ""), label=name, notes=note[:500])


def _read_image(path: str):
    import cv2

    return cv2.imread(str(path or ""))


def compare_to_reference(camera_frame, reference_frame, *, label: str = "that picture") -> str:
    if camera_frame is None or reference_frame is None:
        return f"I could not compare the camera picture with {label}."
    score = _color_similarity(camera_frame, reference_frame)
    shared = _shared_colors(camera_frame, reference_frame)
    if score >= 0.75:
        likeness = "very close in color"
    elif score >= 0.45:
        likeness = "somewhat alike"
    else:
        likeness = "quite different in color"
    percent = max(0, min(100, int(round(score * 100))))
    colors = f" They both show {shared}." if shared else ""
    return (
        f"Using {label} as the reference. "
        f"The camera picture and that image are {likeness}, about {percent} percent of the color pattern matches."
        f"{colors}"
    )


def list_local_images(limit: int = 24) -> list[dict]:
    """Pictures already in the library or sitting in Downloads. Nothing is copied yet."""
    from silva.media.reference_images import DOWNLOADS_DIR, IMAGE_SUFFIXES, find_references, reference_path

    items: list[dict] = []
    seen: set[str] = set()
    for record in find_references(limit=limit):
        path = reference_path(record)
        if path is None:
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        items.append(
            {
                "label": str(record.get("label") or path.stem),
                "path": str(path),
                "source": "library",
            }
        )
    try:
        downloads = [
            path
            for path in DOWNLOADS_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and not path.name.startswith(".")
        ]
    except OSError:
        downloads = []
    downloads.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    for path in downloads:
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        items.append({"label": path.stem.replace("_", " ")[:80], "path": str(path), "source": "downloads"})
        if len(items) >= limit:
            break
    return items


def search_web_images(query: str, limit: int = 6) -> list[dict]:
    text = " ".join(str(query or "").split())
    if not text:
        return []
    found = _wikimedia_images(text, limit)
    if len(found) < limit:
        found.extend(_duckduckgo_images(text, limit - len(found)))
    return found[:limit]


def search_saveable_images(query: str, limit: int = 4) -> list[dict]:
    """Picture skim used by the reference window, with downloadable results first."""
    text = " ".join(str(query or "").split())
    if not text:
        return []
    found = _duckduckgo_images(text, limit)
    if len(found) >= limit:
        return found[:limit]
    for item in search_web_images(text, limit):
        url = str(item.get("url") or "")
        if not url or any(url == str(have.get("url") or "") for have in found):
            continue
        found.append(item)
        if len(found) >= limit:
            break
    return found[:limit]


def save_chosen_reference(path_or_url: str, *, label: str = "", added_by: str = "") -> Path | None:
    from silva.media.reference_images import IMAGE_SUFFIXES, add_reference, update_reference

    source = str(path_or_url or "").strip()
    if not source:
        return None
    local = Path(source)
    if local.is_file():
        if local.suffix.lower() not in IMAGE_SUFFIXES:
            log_error(f"Reference save refused for {local.name}: that file is not an image.")
            return None
        record = add_reference(local, label=label, source="scene-reference", added_by=added_by)
    else:
        downloaded = _download_image(source)
        if downloaded is None:
            log_error(f"Reference save failed for {label or source}: the picture could not be downloaded.")
            return None
        record = add_reference(downloaded, label=label or "Internet reference", source="internet", added_by=added_by)
        try:
            downloaded.unlink(missing_ok=True)
        except OSError:
            pass
    if not record:
        log_error(f"Reference save failed for {label or source}.")
        return None
    if label:
        update_reference(str(record.get("id") or ""), label=label)
    saved = Path(str(record.get("path") or ""))
    if not saved.is_file():
        log_error(f"Reference save failed for {label or source}: the stored file is missing.")
        return None
    return saved


def open_latest_screenshot() -> str:
    from silva.media.screenshot import SCREENSHOT_DIR

    folder = SCREENSHOT_DIR
    try:
        shots = [path for path in folder.glob("screen_*.png") if path.is_file()]
    except OSError:
        shots = []
    if not shots:
        return "I do not have a screenshot to open yet."
    latest = max(shots, key=lambda path: path.stat().st_mtime)
    if not show_reference_image(str(latest)):
        try:
            import os

            os.startfile(latest)  # noqa: S606 - show the screenshot the user just asked to open
        except OSError:
            return f"The screenshot is at {latest}."
    return f"I opened the screenshot from {latest}."


def reveal_saved_image(user_id: str) -> str:
    from silva.history_store import get_recent_measurements

    items = get_recent_measurements(user_id, limit=1)
    raw = str(items[0].get("image_path") or "") if items else ""
    path = Path(raw)
    if not raw or not path.is_file():
        return "I do not have a saved camera picture yet."
    try:
        subprocess.Popen(f'explorer /select,"{path}"')
    except OSError as exc:
        log_error("Could not show the saved camera picture", exc=exc)
        return f"The picture is saved at {path}."
    log_info(f"Opened the folder for saved camera picture {path}.")
    return f"The picture is saved at {path}. I opened that folder and selected the file."


def show_topic_images(topic: str) -> None:
    """Show Google pictures for a topic in the open window, or a new scrolling window."""
    filler = _reference_hooks.get("fill_search")
    if callable(filler):
        filler(topic)
        return
    try:
        from silva.dev.live_update import load_gui_module_from_disk
        from silva.gui.display_host import host_root

        module = load_gui_module_from_disk("silva.gui.scene_reference_popup")
        parent = host_root()
        if module is None or parent is None or not hasattr(module, "show_topic_image_window"):
            import webbrowser
            from urllib.parse import quote

            webbrowser.open_new_tab("https://www.google.com/search?tbm=isch&q=" + quote(topic))
            return
        parent.after(0, lambda: module.show_topic_image_window(parent, topic=topic))
    except Exception as exc:
        log_error("Topic image window failed", exc=exc)


def _camera_reference_windows(parent) -> list:
    found = []
    try:
        children = parent.winfo_children()
    except Exception:
        return found
    for child in children:
        try:
            if str(child.winfo_class()) != "Toplevel":
                continue
            if child.title() != "Camera reference":
                continue
        except Exception:
            continue
        found.append(child)
    return found


def open_reference_picker(
    *,
    image_path: str,
    description: str,
    added_by: str = "",
    zoom_path: str = "",
) -> None:
    try:
        from silva.dev.live_update import load_gui_module_from_disk
        from silva.gui.display_host import host_root

        module = load_gui_module_from_disk("silva.gui.scene_reference_popup")
        parent = host_root()
        if module is None or parent is None or not hasattr(module, "show_scene_reference_popup"):
            return

        def _open() -> None:
            for window in _camera_reference_windows(parent):
                try:
                    window.destroy()
                except Exception:
                    pass
            try:
                module.show_scene_reference_popup(
                    parent,
                    image_path=image_path,
                    description=description,
                    added_by=added_by,
                    zoom_path=zoom_path,
                )
            except TypeError:
                module.show_scene_reference_popup(
                    parent,
                    image_path=image_path,
                    description=description,
                    added_by=added_by,
                )
            except Exception as exc:
                log_error("Scene reference window failed", exc=exc)

        parent.after(0, _open)
    except Exception as exc:
        log_error("Scene reference window failed", exc=exc)


def _download_image(url: str, *, timeout: float = 15, quiet: bool = False) -> Path | None:
    import tempfile

    import requests

    try:
        response = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "SilvaAssistant/1.0 (local camera reference)"},
            stream=True,
        )
        response.raise_for_status()
        kind = str(response.headers.get("Content-Type") or "")
        if kind and "image" not in kind and "octet-stream" not in kind:
            return None
        data = response.content[: 4 * 1024 * 1024]
    except Exception as exc:
        if not quiet:
            log_error("Reference image download failed", exc=exc)
        return None
    if len(data) < 32:
        return None
    suffix = ".png"
    if data.startswith(b"\xff\xd8"):
        suffix = ".jpg"
    elif data.startswith(b"GIF"):
        suffix = ".gif"
    elif data.startswith(b"RIFF"):
        suffix = ".webp"
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    handle.write(data)
    handle.close()
    return Path(handle.name)


def _wikimedia_images(query: str, limit: int) -> list[dict]:
    import requests

    try:
        response = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 6,
                "gsrlimit": max(limit, 1),
                "prop": "imageinfo",
                "iiprop": "url|mime",
                "iiurlwidth": 480,
            },
            timeout=12,
            headers={"User-Agent": "SilvaAssistant/1.0 (local camera reference)"},
        )
        response.raise_for_status()
        pages = (response.json().get("query") or {}).get("pages") or {}
    except Exception:
        return []
    items: list[dict] = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        mime = str(info.get("mime") or "")
        if mime and not mime.startswith("image/"):
            continue
        if "svg" in mime:
            continue
        url = str(info.get("thumburl") or info.get("url") or "")
        if not url:
            continue
        title = str(page.get("title") or query).replace("File:", "").replace("_", " ")
        items.append({"label": title[:80], "url": url})
        if len(items) >= limit:
            break
    return items


def _duckduckgo_images(query: str, limit: int) -> list[dict]:
    import re

    import requests

    headers = {"User-Agent": "SilvaAssistant/1.0 (local camera reference)"}
    try:
        page = requests.get("https://duckduckgo.com/", params={"q": query}, timeout=12, headers=headers)
        page.raise_for_status()
        token = re.search(r'vqd="([^"]+)"', page.text) or re.search(r"vqd=([\d-]+)", page.text)
        if token is None:
            return []
        payload = requests.get(
            "https://duckduckgo.com/i.js",
            params={"l": "us-en", "o": "json", "q": query, "vqd": token.group(1), "f": ",,,,", "p": "1"},
            timeout=12,
            headers={**headers, "Referer": "https://duckduckgo.com/"},
        )
        payload.raise_for_status()
        rows = payload.json().get("results") or []
    except Exception:
        return []
    items: list[dict] = []
    for row in rows:
        full = str(row.get("image") or "")
        thumb = str(row.get("thumbnail") or "")
        url = thumb or full
        if not url.startswith("http"):
            continue
        items.append({"label": str(row.get("title") or query)[:80], "url": url, "full": full or url})
        if len(items) >= limit:
            break
    return items


def _dominant_name(image) -> str:
    small = image
    if image.shape[0] > 40 or image.shape[1] > 40:
        import cv2

        small = cv2.resize(image, (32, 32), interpolation=cv2.INTER_AREA)
    pixels = small.reshape(-1, 3).astype(np.int16)
    buckets: dict[tuple[int, int, int], int] = {}
    for blue, green, red in pixels[:: max(1, len(pixels) // 400)]:
        key = (int(blue) // 32, int(green) // 32, int(red) // 32)
        buckets[key] = buckets.get(key, 0) + 1
    if not buckets:
        return "gray"
    blue, green, red = max(buckets, key=buckets.get)
    return _color_name((blue * 32) + 16, (green * 32) + 16, (red * 32) + 16)


def _color_name(blue: int, green: int, red: int) -> str:
    import colorsys

    if max(red, green, blue) < 40:
        return "black"
    if min(red, green, blue) > 215 and max(red, green, blue) - min(red, green, blue) < 28:
        return "white"
    if max(red, green, blue) - min(red, green, blue) < 20:
        if max(red, green, blue) > 170:
            return "light gray"
        if max(red, green, blue) > 90:
            return "gray"
        return "dark gray"
    hue, _sat, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
    degree = hue * 360
    if degree < 15 or degree >= 345:
        name = "red"
    elif degree < 40:
        name = "orange"
    elif degree < 70:
        name = "yellow"
    elif degree < 165:
        name = "green"
    elif degree < 200:
        name = "teal"
    elif degree < 255:
        name = "blue"
    elif degree < 295:
        name = "purple"
    else:
        name = "pink"
    if value < 0.35:
        return f"dark {name}"
    if value > 0.8:
        return f"light {name}"
    return name


def _light_phrase(frame) -> str:
    gray = frame.mean(axis=2)
    level = float(gray.mean())
    if level < 50:
        word = "dim"
    elif level < 140:
        word = "moderately lit"
    else:
        word = "bright"
    return f"The picture is {word}."


def _crop(frame, row: int, col: int):
    height, width = frame.shape[:2]
    y0, y1 = int(height * row / 3), int(height * (row + 1) / 3)
    x0, x1 = int(width * col / 3), int(width * (col + 1) / 3)
    return frame[y0:y1, x0:x1]


def _region_phrase(frame, limit: int = 4) -> str:
    import cv2

    notes: list[tuple[float, str]] = []
    for name, row, col in _REGION_NAMES:
        crop = _crop(frame, row, col)
        if crop.size == 0:
            continue
        edges = cv2.Canny(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 60, 140).mean()
        texture = "with a lot of edges" if edges > 12 else "and fairly plain"
        notes.append((float(edges), f"the {name} is mostly {_dominant_name(crop)} {texture}"))
    notes.sort(key=lambda item: item[0], reverse=True)
    chosen = [text for _score, text in notes[:limit]]
    if not chosen:
        return "I cannot split the room into clear areas."
    return "In the room, " + "; ".join(chosen) + "."


def _room_phrase(frame) -> str:
    return _region_phrase(frame)


def _appearance_phrase(frame) -> str:
    face = _find_face(frame)
    height, width = frame.shape[:2]
    if face is None:
        upper = frame[: height // 3]
        middle = frame[height // 3 : (height * 2) // 3]
        return (
            "I do not see a clear face, so I will not guess eye color, hair, or age. "
            f"The upper part of the picture is mostly {_dominant_name(upper)}, "
            f"and the middle is mostly {_dominant_name(middle)}."
        )
    x, y, w, h = face
    side = "on the left" if x + w / 2 < width * 0.4 else "on the right" if x + w / 2 > width * 0.6 else "near the center"
    share = int(round(100 * h / max(height, 1)))
    above = frame[max(0, y - h // 2) : y, x : x + w]
    below = frame[y + h : min(height, y + h + h), x : x + w]
    above_name = _dominant_name(above) if above.size else "unclear"
    below_name = _dominant_name(below) if below.size else "unclear"
    return (
        f"I see a face {side}, about {share} percent of the picture tall. "
        f"The area just above the face is mostly {above_name}. "
        f"The area just below the face, where clothing usually shows, is mostly {below_name}."
    )


def _latest_scene_image() -> Path | None:
    from silva.commands.measurement import IMAGE_DIR

    try:
        shots = [path for path in IMAGE_DIR.glob("*.png") if path.is_file() and "_hand_zoom" not in path.name]
    except OSError:
        return None
    if not shots:
        return None
    return max(shots, key=lambda path: path.stat().st_mtime)


def _holding_speech(frame, *, query: str = "", user_id: str = "") -> str:
    global _last_holding
    from silva.commands.body_layout import analyze_holding

    face = _find_face(frame)
    read = analyze_holding(frame, face=face)
    _last_holding = read
    if not read.found_object or read.object_box is None:
        return "I can see your hand, but I cannot make out a separate object in it."
    x, y, w, h = read.object_box
    crop = read.focus_frame if read.focus_frame is not None else frame[y : y + h, x : x + w]
    shape = "round" if read.circular >= 0.55 else "compact" if abs(w - h) < max(w, h) * 0.35 else "small"
    sentence = f"In your hand, a {shape} {_dominant_name(crop)} object."
    if read.zoom_frame is not None:
        sentence += " I zoomed in on it."
    named = _short_object_name(crop, query=query, user_id=user_id)
    if named:
        sentence += f" {named}"
    return sentence


def _looking_speech(frame, *, user_id: str = "") -> str:
    """Describe the person, then the actual shapes in the picture."""
    del user_id
    from silva.users.face_id import describe_profile_match

    face = _find_face(frame)
    parts: list[str] = []
    who = describe_profile_match(frame)
    if who:
        parts.append(who)
    if face is None:
        parts.append("I do not see a clear face.")
    elif not who:
        parts.append("I see a face.")
    things = _visible_things(frame, face)
    if things:
        parts.append("I see " + ", ".join(things) + ".")
    else:
        height = frame.shape[0]
        upper = _dominant_name(frame[: height // 3])
        middle = _dominant_name(frame[height // 3 : (height * 2) // 3])
        lower = _dominant_name(frame[(height * 2) // 3 :])
        parts.append(f"The top is mostly {upper}, the middle is mostly {middle}, and the bottom is mostly {lower}.")
    body = _close_body_view(frame, face)
    if body:
        parts.append(body)
    return " ".join(parts)


def _visible_things(frame, face) -> list[str]:
    """Shapes that are actually in the picture, skipping the face itself."""
    import math

    import cv2

    height, width = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 120)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_limit = height * width
    found: list[tuple[float, str]] = []
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < area_limit * 0.01 or area > area_limit * 0.45:
            continue
        peri = float(cv2.arcLength(contour, True))
        if peri <= 1:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if w > h * 3 or h > w * 3:
            continue
        box = (x, y, w, h)
        if face is not None and _box_overlap(box, tuple(int(v) for v in face)) > 0.5:
            continue
        circular = 4.0 * math.pi * area / (peri * peri)
        shape = "round" if circular >= 0.55 else "wide" if w > h * 1.4 else "tall" if h > w * 1.4 else "compact"
        crop = frame[y : y + h, x : x + w]
        if crop.size == 0:
            continue
        label = _named_reference_for(crop)
        place = _place_phrase(width, height, box)
        color = _dominant_name(crop)
        if label:
            text = f"{label} {place}"
        else:
            text = f"a {shape} {color} shape {place}"
        found.append((area, text))
    found.sort(key=lambda item: item[0], reverse=True)
    unique: list[str] = []
    for _area, text in found:
        if text not in unique:
            unique.append(text)
        if len(unique) >= 3:
            break
    return unique


def _place_phrase(width: int, height: int, box: tuple[int, int, int, int]) -> str:
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    horizontal = "on the left" if cx < width * 0.35 else "on the right" if cx > width * 0.65 else "in the center"
    vertical = "at the top" if cy < height * 0.35 else "at the bottom" if cy > height * 0.65 else "in the middle"
    return f"{vertical} {horizontal}"


def _box_overlap(left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> float:
    x, y, w, h = left
    fx, fy, fw, fh = right
    ix = max(0, min(x + w, fx + fw) - max(x, fx))
    iy = max(0, min(y + h, fy + fh) - max(y, fy))
    if ix <= 0 or iy <= 0 or w * h <= 0:
        return 0.0
    return (ix * iy) / float(w * h)


def _close_body_view(frame, face) -> str:
    """Name a body region only when that region is what fills the picture."""
    import cv2

    if face is not None:
        _x, y, _w, h = face
        height = frame.shape[0]
        below = frame[min(height, y + h) : min(height, y + h + h)]
        if below.size:
            return f"Below the face is mostly {_dominant_name(below)}."
        return ""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    lower = cv2.inRange(hsv, (0, 40, 50), (20, 200, 255))
    upper = cv2.inRange(hsv, (160, 40, 50), (180, 200, 255))
    skin = cv2.bitwise_or(lower, upper)
    if float(skin.mean()) / 255 < 0.4:
        return ""
    edges = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 40, 120).mean()
    if float(edges) > 8:
        return "The close view looks like a hand."
    height, width = skin.shape[:2]
    center = skin[int(height * 0.35) :, int(width * 0.25) : int(width * 0.75)]
    if center.size and float(center.mean()) / 255 > 0.55:
        return "The close view is skin at the lower body, around the genitals."
    return "The close view is mostly skin."


def _spoken_object_name(query: str) -> str:
    import re

    text = " ".join(str(query or "").split()).strip(" .")
    text = re.sub(r"^(?:it(?:'s| is|s)|that(?:'s| is|s)|this is)\s+", "", text, flags=re.I)
    text = re.sub(r"^(?:a|an|the)\s+", "", text, flags=re.I).strip(" .")
    if len(text) < 2 or len(text) > 60:
        return ""
    return text


def _short_object_name(crop, *, query: str, user_id: str) -> str:
    spoken = _spoken_object_name(query)
    if spoken:
        return f"You called it {spoken}."
    saved_name = _named_reference_for(crop)
    if saved_name:
        return f"It matches the {saved_name} you saved."
    del user_id
    return ""


def _named_reference_for(crop) -> str:
    from silva.media.reference_images import find_references, reference_path

    best_name = ""
    best_score = 0.45
    for record in find_references(limit=30):
        label = friendly_reference_name(str(record.get("label") or ""))
        if label.lower() in _GENERIC_NAMES:
            continue
        path = reference_path(record)
        if path is None:
            continue
        score = _color_similarity(crop, _read_image(path))
        if score > best_score:
            best_score = score
            best_name = label
    return best_name


def _find_face(frame):
    try:
        import cv2

        path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(path)
        if cascade.empty():
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(48, 48))
    except Exception:
        return None
    if faces is None or len(faces) == 0:
        return None
    return max(faces, key=lambda box: int(box[2]) * int(box[3]))


def _color_similarity(left, right) -> float:
    import cv2

    def hist(image):
        sample = cv2.resize(image, (64, 64), interpolation=cv2.INTER_AREA)
        values = cv2.calcHist([sample], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256])
        cv2.normalize(values, values)
        return values

    try:
        score = float(cv2.compareHist(hist(left), hist(right), cv2.HISTCMP_CORREL))
    except Exception:
        return 0.0
    if score != score:
        return 0.0
    return max(-1.0, min(1.0, score))


def _shared_colors(left, right) -> str:
    names = []
    for image in (left, right):
        names.append(_dominant_name(image))
    if names[0] == names[1]:
        return names[0]
    return ""
