"""Watch a saved video frame by frame and keep the main items on screen."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

_MARGIN = 6.0
_FRAME_LIMIT = 36
_VIDEO_LIMIT = 12_000_000
_LABELS: tuple[tuple[str, str], ...] = (
    ("copper wire", "spools of copper wire"),
    ("magnets", "small round magnets"),
    ("3d printed parts", "white 3d printed plastic parts"),
    ("wire coil", "a coil of copper wire"),
    ("plastic housing", "a plastic housing"),
    ("bearing", "a ball bearing"),
    ("screws", "metal screws"),
    ("bolts", "metal bolts"),
    ("nuts", "metal nuts"),
    ("battery", "a battery cell"),
    ("circuit board", "a green circuit board"),
    ("pliers", "a pair of pliers"),
    ("calipers", "a pair of metal calipers"),
    ("screwdriver", "a screwdriver"),
    ("drill", "a power drill"),
    ("hammer", "a hammer"),
    ("glue", "a bottle of glue"),
    ("pipe", "a plastic pipe"),
    ("plywood", "a sheet of plywood"),
    ("nails", "metal nails"),
    ("switch", "an electrical switch"),
    ("cable", "an electrical cable"),
    ("wrench", "a wrench"),
    ("saw", "a hand saw"),
    ("sandpaper", "a sheet of sandpaper"),
    ("multimeter", "a digital multimeter"),
    ("led", "an led light"),
    ("zip ties", "plastic zip ties"),
    ("heat shrink", "heat shrink tubing"),
    ("terminals", "electrical wire terminals"),
    ("resistor", "an electronic resistor"),
    ("capacitor", "an electronic capacitor"),
    ("diode", "an electronic diode"),
    ("fuse", "an electrical fuse"),
    ("transformer", "an electrical transformer"),
    ("shaft", "a metal shaft"),
    ("spring", "a metal spring"),
    ("gear", "a metal gear"),
    ("hose", "a rubber hose"),
    ("wood", "a wooden board"),
    ("hinge", "a door hinge"),
    ("connector", "an electrical connector"),
)
_BACKGROUND = "a plain empty background"
_CLIP = None


_ABOUT = {
    "copper wire": "Spools of copper wire. This is the wire a coil is wound from.",
    "wire coil": "A coil of copper wire, already wound.",
    "magnets": "Small round magnets. These face the coil in the build.",
    "3d printed parts": "White 3d printed plastic parts. These form the housing.",
    "plastic housing": "A plastic housing. This is the case the other parts fit into.",
    "bearing": "A ball bearing. This is the round metal part a shaft turns in.",
    "calipers": "A pair of metal calipers. These measure a part before it is fitted.",
    "screws": "Metal screws for fastening the parts.",
    "bolts": "Metal bolts for fastening the parts.",
    "nuts": "Metal nuts that go on the bolts.",
    "pliers": "A pair of pliers for holding or bending a part.",
    "screwdriver": "A screwdriver for the fasteners.",
    "glue": "Glue for holding a part in place.",
    "shaft": "A metal shaft. The bearing lets this turn.",
    "cable": "An electrical cable.",
    "connector": "An electrical connector.",
    "terminals": "Electrical wire terminals.",
}


def note_for_item(name: str) -> str:
    """What the item is, from the part she already recognized."""
    key = " ".join(str(name or "").lower().split())
    if key in _ABOUT:
        return _ABOUT[key]
    for label, phrase in _LABELS:
        if label == key:
            return phrase[0].upper() + phrase[1:] + ". Shown in the video."
    return "Shown in the video."


def labels_above_background(scores: dict[str, float], background: float, *, margin: float = _MARGIN) -> list[str]:
    """Item names whose picture score clears the empty-background score."""
    found = [
        name
        for name, score in scores.items()
        if name != _BACKGROUND and score >= background + margin
    ]
    found.sort(key=lambda name: (-scores[name], name))
    return found


def _listed(names: list[str]) -> str:
    parts = [f"the {name}" for name in names if name]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return ", ".join(parts[:-1]) + f", and {parts[-1]}"


def scenes_from_frames(frames, see) -> list[str]:
    """Order the main items appear on screen. One-off guesses are left out."""
    order: list[str] = []
    counts: dict[str, int] = {}
    usable = [frame for frame in frames or [] if frame is not None]
    for frame in usable:
        try:
            names = [str(name).strip() for name in (see(frame) or []) if str(name).strip()]
        except Exception:
            names = []
        if not names:
            continue
        top = names[0]
        counts[top] = counts.get(top, 0) + 1
        if top not in order:
            order.append(top)
    if not order:
        return []
    need = 1 if len(usable) < 4 else 2
    kept = [name for name in order if counts[name] >= need]
    lines: list[str] = []
    for index, name in enumerate(kept[:8]):
        lead = "First" if index == 0 else "Then"
        lines.append(f"{lead} the video shows {_listed([name])}.")
    return lines


def items_from_frames(frames, see) -> list[str]:
    """Main items, the ones that stay on screen across the sampled frames."""
    counts: dict[str, int] = {}
    usable = [frame for frame in frames or [] if frame is not None]
    for frame in usable:
        try:
            names = list(see(frame) or [])
        except Exception:
            names = []
        for name in dict.fromkeys(str(name).strip() for name in names if str(name).strip()):
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return []
    need = 1 if len(usable) < 4 else 2
    ranked = sorted(counts, key=lambda name: (-counts[name], name))
    return [name for name in ranked if counts[name] >= need][:16]


def _as_image(frame):
    from PIL import Image

    if isinstance(frame, Image.Image):
        return frame.convert("RGB")
    array = frame[:, :, ::-1] if getattr(frame, "ndim", 0) == 3 and frame.shape[2] == 3 else frame
    return Image.fromarray(array).convert("RGB")


def _quiet_vision() -> None:
    """Keep the picture model from writing sign-in notes into the console."""
    import logging
    import os
    import warnings

    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_VERBOSITY"] = "error"
    os.environ["TRANSFORMERS_VERBOSITY"] = "error"
    os.environ["TRANSFORMERS_NO_ADVISORY_WARNINGS"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    warnings.filterwarnings("ignore", message=".*unauthenticated requests.*")
    warnings.filterwarnings("ignore", message=".*Redirects are currently not supported.*")
    for name in ("torch", "torch.distributed", "transformers", "huggingface_hub"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _clip():
    global _CLIP
    if _CLIP is not None:
        return _CLIP
    _quiet_vision()
    import torch
    from transformers import CLIPModel, CLIPProcessor
    from transformers.utils import logging as _transformer_log

    _transformer_log.set_verbosity_error()
    _transformer_log.disable_progress_bar()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").to(device)
    except Exception:
        device = "cpu"
        model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").to(device)
    model.eval()
    processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
    _CLIP = (model, processor, device)
    return _CLIP


def see_frame(frame) -> list[str]:
    """Names of the main items in one frame. Weak guesses are left out."""
    import torch

    model, processor, device = _clip()
    image = _as_image(frame)
    prompts = [f"a close-up photo of {_BACKGROUND}"] + [
        f"a close-up photo of {phrase}" for _name, phrase in _LABELS
    ]
    inputs = processor(text=prompts, images=image, return_tensors="pt", padding=True)
    inputs = {key: value.to(device) for key, value in inputs.items()}
    with torch.no_grad():
        logits = model(**inputs).logits_per_image[0].detach().float().cpu()
    scores = {_BACKGROUND: float(logits[0])}
    for index, (name, _phrase) in enumerate(_LABELS, start=1):
        scores[name] = float(logits[index])
    background = scores[_BACKGROUND]
    ranked = labels_above_background(scores, background)
    if not ranked:
        return []
    best = scores[ranked[0]]
    return [name for name in ranked if scores[name] >= best - 5.0][:4]


def _player(video_id: str) -> dict:
    payload = {
        "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38", "hl": "en"}},
        "videoId": video_id,
    }
    request = Request(
        "https://www.youtube.com/youtubei/v1/player",
        data=json.dumps(payload).encode("utf-8"),
        headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8", errors="replace"))


def _smallest_mp4(data: dict) -> str:
    streaming = data.get("streamingData") or {}
    rows = list(streaming.get("formats") or []) + list(streaming.get("adaptiveFormats") or [])
    best = ""
    best_size = _VIDEO_LIMIT + 1
    for row in rows:
        if not str(row.get("mimeType") or "").startswith("video/mp4"):
            continue
        url = str(row.get("url") or "")
        if not url:
            continue
        try:
            size = int(row.get("contentLength") or 0)
        except (TypeError, ValueError):
            size = 0
        if size <= 0 or size > _VIDEO_LIMIT or size >= best_size:
            continue
        best = url
        best_size = size
    return best


def _download(url: str, dest: Path) -> bool:
    """Save a small preview. The full request is blocked, so this reads it in ranges."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    chunks: list[bytes] = []
    start = 0
    step = 500_000
    while start < _VIDEO_LIMIT:
        end = start + step - 1
        joiner = "&" if "?" in url else "?"
        request = Request(
            f"{url}{joiner}range={start}-{end}",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            with urlopen(request, timeout=30) as response:
                raw = response.read(step + 64)
        except (OSError, URLError, TimeoutError):
            if chunks:
                break
            return False
        if not raw or raw[:1] == b"<":
            break
        chunks.append(raw)
        start += len(raw)
        if len(raw) < step:
            break
    data = b"".join(chunks)
    if len(data) < 50_000 or len(data) > _VIDEO_LIMIT:
        return False
    dest.write_bytes(data)
    return True


def _sample_file(path: Path, limit: int = _FRAME_LIMIT):
    try:
        import cv2
    except Exception:
        return []
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return []
    frames = []
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        size = path.stat().st_size if path.is_file() else 0
        truncated = size < 2_000_000
        if truncated or count < 2:
            step = 8
            index = 0
            while len(frames) < limit and index < 4000:
                ok, frame = capture.read()
                if not ok or frame is None:
                    break
                if index % step == 0:
                    frames.append(frame)
                index += 1
        else:
            slots = min(limit, count)
            indexes = [int(i * (count - 1) / (slots - 1)) for i in range(slots)]
            for index in indexes:
                capture.set(cv2.CAP_PROP_POS_FRAMES, index)
                ok, frame = capture.read()
                if ok and frame is not None:
                    frames.append(frame)
    finally:
        capture.release()
    return frames


def _diagram_images(record: dict):
    from PIL import Image

    folder = Path(str(record.get("diy") or "")) / "diagrams"
    if not folder.is_dir():
        return []
    images = []
    for name in ("maxresdefault.jpg", "sddefault.jpg", "hqdefault.jpg"):
        path = folder / name
        if not path.is_file():
            continue
        try:
            images.append(Image.open(path).convert("RGB"))
        except OSError:
            continue
        if len(images) >= 2:
            break
    return images


def sample_saved_frames(record: dict):
    """Frames spread through the saved video, plus the preview pictures."""
    frames = []
    video = Path(str(record.get("video_file") or ""))
    if video.is_file():
        frames.extend(_sample_file(video))
    if not frames:
        try:
            from silva.commands.link_box import _youtube_id

            video_id = _youtube_id(str(record.get("url") or ""))
            data = _player(video_id) if video_id else {}
            url = _smallest_mp4(data)
        except Exception:
            url = ""
        if url:
            folder = Path(str(record.get("diy") or ""))
            if folder.is_dir():
                dest = folder / "preview.mp4"
            else:
                import tempfile

                dest = Path(tempfile.gettempdir()) / "silva-preview.mp4"
            if not (dest.is_file() and dest.stat().st_size > 50_000):
                _download(url, dest)
            if dest.is_file():
                frames.extend(_sample_file(dest))
    return frames


def watch_items(record: dict, see=None) -> list[str]:
    """Items from the moving frames, plus the parts shown on the saved poster."""
    see = see or see_frame
    video = sample_saved_frames(record)
    stills = _diagram_images(record)[:1]
    counts: dict[str, int] = {}
    for frame in video:
        try:
            names = list(see(frame) or [])[:2]
        except Exception:
            names = []
        for name in dict.fromkeys(str(name).strip() for name in names if str(name).strip()):
            counts[name] = counts.get(name, 0) + 1
    found = [
        name
        for name, _count in sorted(counts.items(), key=lambda row: (-row[1], row[0]))
        if counts[name] >= 3
    ]
    for frame in stills:
        try:
            names = list(see(frame) or [])[:4]
        except Exception:
            names = []
        for name in names:
            if name and name not in found:
                found.append(name)
    return found[:16]


def watch_scenes(record: dict, see=None) -> list[str]:
    """The order the parts show up, then what the parts picture shows together."""
    see = see or see_frame
    lines = scenes_from_frames(sample_saved_frames(record), see)
    for frame in _diagram_images(record)[:1]:
        try:
            names = [str(name).strip() for name in (see(frame) or []) if str(name).strip()][:4]
        except Exception:
            names = []
        if len(names) >= 2:
            lines.append(f"The parts picture shows {_listed(names)}.")
    return lines[:8]
