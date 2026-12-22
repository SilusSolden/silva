"""Find a spot in a picture or video and blur it."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v"}

_PARTS: dict[str, tuple[float, float, float, float]] = {
    "face": (0.22, 0.0, 0.56, 0.24),
    "head": (0.22, 0.0, 0.56, 0.24),
    "eyes": (0.28, 0.05, 0.44, 0.08),
    "eye": (0.28, 0.05, 0.44, 0.08),
    "mouth": (0.32, 0.13, 0.36, 0.08),
    "lips": (0.32, 0.13, 0.36, 0.08),
    "shirt": (0.18, 0.24, 0.64, 0.32),
    "torso": (0.18, 0.24, 0.64, 0.32),
    "chest": (0.18, 0.24, 0.64, 0.32),
    "stomach": (0.22, 0.40, 0.56, 0.18),
    "hands": (0.0, 0.28, 1.0, 0.22),
    "hand": (0.0, 0.28, 1.0, 0.22),
    "arms": (0.0, 0.22, 1.0, 0.28),
    "arm": (0.0, 0.22, 1.0, 0.28),
    "legs": (0.18, 0.56, 0.64, 0.40),
    "leg": (0.18, 0.56, 0.64, 0.40),
    "feet": (0.18, 0.82, 0.64, 0.18),
    "foot": (0.18, 0.82, 0.64, 0.18),
    "person": (0.0, 0.0, 1.0, 1.0),
    "body": (0.0, 0.0, 1.0, 1.0),
    "private": (0.30, 0.48, 0.40, 0.16),
}

_PLACES: dict[str, tuple[float, float, float, float]] = {
    "left": (0.0, 0.15, 0.38, 0.70),
    "right": (0.62, 0.15, 0.38, 0.70),
    "top": (0.15, 0.0, 0.70, 0.32),
    "bottom": (0.15, 0.68, 0.70, 0.32),
    "center": (0.28, 0.28, 0.44, 0.44),
    "middle": (0.28, 0.28, 0.44, 0.44),
    "top left": (0.0, 0.0, 0.40, 0.40),
    "top right": (0.60, 0.0, 0.40, 0.40),
    "bottom left": (0.0, 0.60, 0.40, 0.40),
    "bottom right": (0.60, 0.60, 0.40, 0.40),
    "plate": (0.30, 0.62, 0.40, 0.16),
    "license plate": (0.30, 0.62, 0.40, 0.16),
}


@dataclass(frozen=True)
class BlurBox:
    x: int
    y: int
    w: int
    h: int
    label: str = ""
    follow: str = ""

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


def media_kind(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    return ""


def clamp_box(box: BlurBox, width: int, height: int) -> BlurBox:
    width = max(1, int(width))
    height = max(1, int(height))
    w = max(8, min(int(box.w), width))
    h = max(8, min(int(box.h), height))
    x = max(0, min(int(box.x), width - w))
    y = max(0, min(int(box.y), height - h))
    return replace(box, x=x, y=y, w=w, h=h)


def _fraction_box(
    anchor: tuple[int, int, int, int],
    fractions: tuple[float, float, float, float],
    *,
    label: str,
    follow: str = "",
) -> BlurBox:
    ax, ay, aw, ah = anchor
    rx, ry, rw, rh = fractions
    return BlurBox(
        x=int(ax + aw * rx),
        y=int(ay + ah * ry),
        w=max(8, int(aw * rw)),
        h=max(8, int(ah * rh)),
        label=label,
        follow=follow,
    )


def _side_of(text: str) -> str:
    lowered = " ".join(str(text or "").lower().split())
    if "top left" in lowered or "upper left" in lowered:
        return "top left"
    if "top right" in lowered or "upper right" in lowered:
        return "top right"
    if "bottom left" in lowered or "lower left" in lowered:
        return "bottom left"
    if "bottom right" in lowered or "lower right" in lowered:
        return "bottom right"
    if "left" in lowered:
        return "left"
    if "right" in lowered:
        return "right"
    if "top" in lowered or "upper" in lowered:
        return "top"
    if "bottom" in lowered or "lower" in lowered:
        return "bottom"
    if "center" in lowered or "middle" in lowered:
        return "center"
    return ""


def _part_name(text: str) -> str:
    lowered = " ".join(str(text or "").lower().split())
    if "license plate" in lowered or "number plate" in lowered or lowered.strip() == "plate":
        return "license plate"
    if any(phrase in lowered for phrase in ("private part", "private parts", "privates", "private area", "groin", "crotch")):
        return "private"
    for name in (
        "eyes",
        "eye",
        "mouth",
        "lips",
        "shirt",
        "torso",
        "chest",
        "stomach",
        "hands",
        "hand",
        "arms",
        "arm",
        "legs",
        "leg",
        "feet",
        "foot",
        "face",
        "head",
        "person",
        "body",
    ):
        if name in lowered:
            return name
    return ""


def _who(text: str) -> str:
    """Who the blur is for. A side counts. Empty until they say who."""
    lowered = " ".join(str(text or "").lower().split())
    if "on the left" in lowered or "left person" in lowered or "person on the left" in lowered:
        return "left"
    if "on the right" in lowered or "right person" in lowered or "person on the right" in lowered:
        return "right"
    if any(
        word in lowered.split()
        for word in ("his", "her", "their", "him", "hers", "them", "my", "person", "man", "woman", "guy")
    ):
        return "named"
    return ""


_ASK_WHO = "Say who to blur, and which body part or private part."
_ASK_PART = "Say which body part or private part to blur."
_ASK_WHICH = "Say which person, the one on the left or the right."


def scans_for(text: str) -> tuple[bool, bool]:
    """Whether a stated request should look for a face or a person. Both false until they say who and the part."""
    request = " ".join(str(text or "").lower().split())
    part = _part_name(request)
    if part == "license plate":
        return False, False
    who = _who(request) or (_side_of(request) if _side_of(request) in {"left", "right"} else "")
    if not part or not who:
        return False, False
    if _face_parts(part):
        return True, False
    return True, True


def _face_parts(part: str) -> bool:
    return part in {"face", "head", "eyes", "eye", "mouth", "lips"}


def _bodies_from_faces(faces: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    bodies = []
    for x, y, w, h in faces:
        body_h = max(h, int(h / 0.24))
        body_w = max(w, int(w / 0.56))
        body_x = int(x + w / 2 - body_w / 2)
        bodies.append((body_x, y, body_w, body_h))
    return bodies


def _on_side(box: tuple[int, int, int, int], side: str, width: int) -> bool:
    x, _y, w, _h = box
    center = x + w / 2
    if side == "left":
        return center <= width * 0.5
    if side == "right":
        return center >= width * 0.5
    return True


def region_for_request(
    width: int,
    height: int,
    text: str,
    *,
    people: list[tuple[int, int, int, int]] | None = None,
    faces: list[tuple[int, int, int, int]] | None = None,
) -> tuple[list[BlurBox], str]:
    """Place blur boxes for a spoken or typed request. The second value says if it was a guess."""
    width = max(1, int(width))
    height = max(1, int(height))
    people = list(people or [])
    faces = list(faces or [])
    request = " ".join(str(text or "").lower().split())
    part = _part_name(request)
    side = _side_of(request)
    who = _who(request)
    if side in {"left", "right"} and not who:
        who = side

    if "license plate" in request or request.strip() in {"plate", "the plate"}:
        box = _fraction_box((0, 0, width, height), _PLACES["license plate"], label="license plate")
        return [clamp_box(box, width, height)], "I placed a box for the plate. Move it if that is not the spot."

    if not part and not who:
        return [], _ASK_WHO
    if not part:
        return [], _ASK_PART
    if not who:
        return [], _ASK_WHO

    if _face_parts(part):
        chosen = [box for box in faces if _on_side(box, side, width)]
        if who == "named" and not side and len(chosen) > 1:
            return [], _ASK_WHICH
        if not chosen and faces and (who == "named" or side):
            chosen = faces if len(faces) == 1 or not side else []
        if not chosen:
            return [], f"I did not see that {part}. Say who again, or a different part."
        boxes = []
        for face in chosen:
            if part in {"face", "head"}:
                boxes.append(BlurBox(*face, label=part, follow="face"))
            else:
                boxes.append(_fraction_box(face, _PARTS[part], label=part))
        return [clamp_box(box, width, height) for box in boxes], f"I found the {part}."

    bodies = list(people)
    if not bodies and faces:
        matching = [box for box in faces if _on_side(box, side, width)]
        if who == "named" and not side and len(matching) > 1:
            return [], _ASK_WHICH
        bodies = _bodies_from_faces(matching or (faces if len(faces) == 1 else []))
    if who == "named" and not side and len(bodies) > 1:
        return [], _ASK_WHICH
    chosen = [box for box in bodies if _on_side(box, side, width)]
    if not chosen:
        anchor = (0, 0, width, height)
        box = _fraction_box(anchor, _PARTS[part], label=part)
        return [clamp_box(box, width, height)], f"I did not see that person, so I placed the {part} where you can move it."
    boxes = [_fraction_box(person, _PARTS[part], label=part) for person in chosen]
    return [clamp_box(box, width, height) for box in boxes], f"I found the {part}."


def move_box(box: BlurBox, width: int, height: int, direction: str, amount: float = 0.08) -> BlurBox:
    step_x = max(1, int(width * amount))
    step_y = max(1, int(height * amount))
    dx, dy = 0, 0
    direction = " ".join(str(direction or "").lower().split())
    if direction == "left":
        dx = -step_x
    elif direction == "right":
        dx = step_x
    elif direction == "up":
        dy = -step_y
    elif direction == "down":
        dy = step_y
    return clamp_box(replace(box, x=box.x + dx, y=box.y + dy, follow=""), width, height)


def scale_box(box: BlurBox, width: int, height: int, factor: float) -> BlurBox:
    factor = max(0.4, min(2.5, float(factor)))
    cx = box.x + box.w / 2
    cy = box.y + box.h / 2
    w = max(8, int(box.w * factor))
    h = max(8, int(box.h * factor))
    return clamp_box(replace(box, x=int(cx - w / 2), y=int(cy - h / 2), w=w, h=h, follow=""), width, height)


def gpu_ready() -> bool:
    """The blur itself runs on the CUDA GPU."""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def apply_blur(image, boxes: list[BlurBox], strength: int = 41):
    """Return a copy of a BGR image with each box blurred on the GPU."""
    import torch
    import torch.nn.functional as F

    if not torch.cuda.is_available():
        raise RuntimeError("Blur needs the GPU. CUDA is not available.")
    output = image.copy()
    height, width = output.shape[:2]
    kernel = max(3, int(strength) | 1)
    device = torch.device("cuda")
    for box in boxes:
        placed = clamp_box(box, width, height)
        view = output[placed.y : placed.y + placed.h, placed.x : placed.x + placed.w]
        if view.size == 0:
            continue
        limit = min(int(view.shape[0]), int(view.shape[1]))
        local = min(kernel, limit if limit % 2 else max(3, limit - 1))
        local = max(3, local)
        if local >= limit:
            local = max(3, limit - 1 if limit % 2 == 0 else limit - 2)
        local_radius = local // 2
        local_sigma = max(0.1, local / 6.0)
        local_coords = torch.arange(local, device=device, dtype=torch.float32) - local_radius
        local_gauss = torch.exp(-(local_coords * local_coords) / (2 * local_sigma * local_sigma))
        local_gauss = local_gauss / local_gauss.sum()
        tensor = torch.from_numpy(view).to(device=device, dtype=torch.float32)
        tensor = tensor.permute(2, 0, 1).unsqueeze(0)
        channels = tensor.shape[1]
        horizontal = local_gauss.view(1, 1, 1, local).repeat(channels, 1, 1, 1)
        vertical = local_gauss.view(1, 1, local, 1).repeat(channels, 1, 1, 1)
        passes = 1 + min(8, int(strength) // 30)
        for _pass in range(passes):
            tensor = F.pad(tensor, (local_radius, local_radius, 0, 0), mode="reflect")
            tensor = F.conv2d(tensor, horizontal, groups=channels)
            tensor = F.pad(tensor, (0, 0, local_radius, local_radius), mode="reflect")
            tensor = F.conv2d(tensor, vertical, groups=channels)
        blurred = tensor.squeeze(0).permute(1, 2, 0).clamp(0, 255).to(torch.uint8).cpu().numpy()
        output[placed.y : placed.y + placed.h, placed.x : placed.x + placed.w] = blurred
    return output


def clamp_sensitivity(level: int) -> int:
    return max(1, min(20, int(level)))


def adjust_sensitivity(level: int, direction: str) -> int:
    step = 1 if str(direction) == "up" else -1
    return clamp_sensitivity(int(level) + step)


def blur_strength(level: int) -> int:
    """Higher sensitivity is a much stronger GPU blur. 20 is the top."""
    return (21 + clamp_sensitivity(level) * 14) | 1


def merge_blur_spots(existing: list[BlurBox], extra: list[BlurBox]) -> list[BlurBox]:
    """Keep every spot. A repeat of the same box is not added twice."""
    kept = list(existing)
    for box in extra:
        if any(old.as_tuple() == box.as_tuple() and old.label == box.label for old in kept):
            continue
        kept.append(box)
    return kept


def detect_faces(frame, sensitivity: int = 5) -> list[tuple[int, int, int, int]]:
    import cv2

    level = clamp_sensitivity(sensitivity)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    if cascade.empty():
        return []
    found = cascade.detectMultiScale(
        gray,
        scaleFactor=max(1.03, 1.22 - level * 0.015),
        minNeighbors=max(1, 12 - level),
        minSize=(max(8, 50 - level * 2), max(8, 50 - level * 2)),
    )
    return [tuple(int(value) for value in box) for box in found]


def detect_people(frame, sensitivity: int = 5) -> list[tuple[int, int, int, int]]:
    import cv2

    level = clamp_sensitivity(sensitivity)
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    hit = max(-0.8, 0.55 - (level - 1) * 0.07)
    try:
        boxes, _weights = hog.detectMultiScale(
            frame,
            hitThreshold=hit,
            winStride=(8, 8),
            padding=(8, 8),
            scale=1.05,
        )
    except cv2.error:
        return []
    return [tuple(int(value) for value in box) for box in boxes]


def read_preview(path: str | Path):
    """First frame of a video, or the image itself. Video decode uses the GPU."""
    import cv2

    kind = media_kind(path)
    if kind == "image":
        return cv2.imread(str(path))
    if kind != "video":
        return None
    from silva.media.video_editor_gpu import grab_gpu_frame

    dest = Path(path).with_name(f".{Path(path).stem}-blur-preview.jpg")
    try:
        if grab_gpu_frame(str(path), 0.0, dest):
            frame = cv2.imread(str(dest))
            if frame is not None:
                return frame
    finally:
        dest.unlink(missing_ok=True)
    return None


def output_path(source: str | Path) -> Path:
    path = Path(source)
    candidate = path.with_name(f"{path.stem}-blurred{path.suffix}")
    number = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}-blurred-{number}{path.suffix}")
        number += 1
    return candidate


def render_image(
    source: str | Path,
    boxes: list[BlurBox],
    dest: str | Path | None = None,
    strength: int = 41,
) -> Path:
    import cv2

    frame = cv2.imread(str(source))
    if frame is None:
        raise FileNotFoundError(str(source))
    blurred = apply_blur(frame, boxes, strength)
    target = Path(dest) if dest else output_path(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(target), blurred):
        raise OSError(f"Could not write {target}")
    return target


def _boxes_for_frame(frame, boxes: list[BlurBox]) -> list[BlurBox]:
    height, width = frame.shape[:2]
    fixed = [box for box in boxes if box.follow != "face"]
    if any(box.follow == "face" for box in boxes):
        found = detect_faces(frame)
        if found:
            fixed.extend(BlurBox(*face, label="face", follow="face") for face in found)
        else:
            fixed.extend(box for box in boxes if box.follow == "face")
    return [clamp_box(box, width, height) for box in fixed]


def even_blur_box(box: BlurBox, width: int, height: int) -> tuple[int, int, int, int]:
    """YUV420 crops need even edges. The box stays inside the frame."""
    placed = clamp_box(box, width, height)
    x = placed.x - (placed.x % 2)
    y = placed.y - (placed.y % 2)
    w = max(2, placed.w - (placed.w % 2))
    h = max(2, placed.h - (placed.h % 2))
    if x + w > width:
        w = width - x
        w -= w % 2
    if y + h > height:
        h = height - y
        h -= h % 2
    return x, y, max(2, w), max(2, h)


def cuda_blur_graph(boxes: list[BlurBox], width: int, height: int, strength: int) -> tuple[str, str]:
    """One ffmpeg graph. The blur filter is bilateral_cuda, not a CPU blur."""
    if not boxes:
        return "[0:v]format=yuv420p[out]", "[out]"
    sigma_s = min(80.0, 8.0 + float(strength) / 3.0)
    sigma_r = min(1.5, 0.2 + float(strength) / 180.0)
    splits = "".join(f"[c{index}]" for index in range(len(boxes)))
    lines = [f"[0:v]format=yuv420p,split={len(boxes) + 1}[base]{splits}"]
    current = "base"
    for index, box in enumerate(boxes):
        x, y, w, h = even_blur_box(box, width, height)
        lines.append(
            f"[c{index}]crop={w}:{h}:{x}:{y},hwupload_cuda,"
            f"bilateral_cuda=sigmaS={sigma_s:.2f}:sigmaR={sigma_r:.3f},"
            f"hwdownload,format=yuv420p[b{index}]"
        )
        nxt = "out" if index == len(boxes) - 1 else f"o{index}"
        lines.append(f"[{current}][b{index}]overlay={x}:{y}[{nxt}]")
        current = nxt
    return ";".join(lines), "[out]"


def render_video(
    source: str | Path,
    boxes: list[BlurBox],
    dest: str | Path | None = None,
    strength: int = 41,
) -> Path:
    """Blur the saved spots with ffmpeg's CUDA filter. Frames are not blurred in Python."""
    if not gpu_ready():
        raise RuntimeError("Blur needs the GPU. CUDA is not available.")
    import cv2

    from silva.media.video_editor_gpu import _subprocess_kwargs, find_ffmpeg, pick_encoder

    program = find_ffmpeg()
    encoder = pick_encoder(program)
    if not program or not encoder.get("gpu"):
        raise RuntimeError("Blur render needs a GPU encoder.")
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise FileNotFoundError(str(source))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    capture.release()
    if width < 2 or height < 2:
        raise FileNotFoundError(str(source))
    graph, label = cuda_blur_graph(boxes, width, height, strength)
    target = Path(dest) if dest else output_path(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    command = [
        program,
        "-y",
        "-hwaccel",
        "cuda",
        "-i",
        str(source),
        "-filter_complex",
        graph,
        "-map",
        label,
        "-map",
        "0:a:0?",
        "-c:v",
        encoder["codec"],
        *encoder["args"],
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(target),
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        check=False,
        **_subprocess_kwargs(),
    )
    if completed.returncode != 0 or not target.is_file():
        detail = (completed.stderr or b"").decode("utf-8", errors="replace")[-400:]
        raise OSError(f"GPU blur did not finish. {detail}")
    return target
