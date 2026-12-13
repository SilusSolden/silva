"""Premapped body layout for a front-facing camera such as the Elgato Facecam MK.2.

The map is the usual standing pose: head, torso, and the two hands in front of the body.
A detected face recenters that map. A small object in the hand is cropped and enlarged,
which is the same kind of close-up Camera Hub's zoom does on the Facecam MK.2.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Fractions of the frame: x, y, width, height. Hands sit in front of the torso.
_DEFAULT_HAND = (0.18, 0.40, 0.64, 0.56)
_PORTRAIT_FACE = 0.18
_SMALL_OBJECT = 0.28


@dataclass
class HoldingRead:
    person: bool
    face: tuple[int, int, int, int] | None
    hand_box: tuple[int, int, int, int]
    object_box: tuple[int, int, int, int] | None
    circular: float
    zoom_frame: np.ndarray | None
    focus_frame: np.ndarray | None

    @property
    def found_object(self) -> bool:
        return self.object_box is not None


def analyze_holding(frame, face: tuple[int, int, int, int] | None = None) -> HoldingRead:
    """Use the face only to place the hand, then map the object in that hand."""
    height, width = frame.shape[:2]
    hand = _hand_box(width, height, face)
    found = _object_in_box(frame, hand, face)
    person = bool(face is not None and face[3] >= height * _PORTRAIT_FACE and found is None)
    zoom = None
    focus = None
    circular = 0.0
    box = None
    if found is not None:
        box = found[:4]
        circular = found[4]
        focus = _mapped_crop(frame, box)
        if _is_small(width, height, box):
            zoom = _zoom_crop(frame, box)
            focus = zoom if zoom is not None else focus
    return HoldingRead(
        person=person,
        face=face,
        hand_box=hand,
        object_box=box,
        circular=circular,
        zoom_frame=zoom,
        focus_frame=focus,
    )


def choose_holding_frame(frames, face_finder) -> object:
    """Pick the frame where the hand-held object stays in view."""
    usable = [frame for frame in frames if frame is not None and getattr(frame, "size", 0)]
    if not usable:
        raise ValueError("No camera frames to track.")
    scored: list[tuple[float, object, HoldingRead]] = []
    for frame in usable:
        face = face_finder(frame) if callable(face_finder) else None
        read = analyze_holding(frame, face=face)
        score = 1.0 if read.face is not None else 0.0
        if read.found_object:
            score += 10.0
        scored.append((score, frame, read))
    tracked = [item for item in scored if item[2].found_object] or scored
    if len(tracked) == 1:
        return tracked[0][1]
    centers = [_center(item[2].object_box or item[2].hand_box) for item in tracked]
    mid_x = sorted(point[0] for point in centers)[len(centers) // 2]
    mid_y = sorted(point[1] for point in centers)[len(centers) // 2]
    best = min(
        tracked,
        key=lambda item: abs(_center(item[2].object_box or item[2].hand_box)[0] - mid_x)
        + abs(_center(item[2].object_box or item[2].hand_box)[1] - mid_y),
    )
    return best[1]


def _center(box: tuple[int, int, int, int]) -> tuple[float, float]:
    x, y, w, h = box
    return x + w / 2, y + h / 2


def _hand_box(width: int, height: int, face: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    if face is None:
        return _frac_box(width, height, *_DEFAULT_HAND)
    x, y, w, h = face
    top = min(height - 8, y + int(h * 0.72))
    bottom = height
    left = max(0, int(x - (1.1 * w)))
    right = min(width, int(x + w + (1.1 * w)))
    if bottom - top < 12 or right - left < 12:
        return _frac_box(width, height, *_DEFAULT_HAND)
    return left, top, right - left, bottom - top


def _frac_box(width: int, height: int, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
    left = max(0, int(width * x))
    top = max(0, int(height * y))
    right = min(width, left + max(8, int(width * w)))
    bottom = min(height, top + max(8, int(height * h)))
    return left, top, max(8, right - left), max(8, bottom - top)


def _object_in_box(frame, box: tuple[int, int, int, int], face: tuple[int, int, int, int] | None):
    import math

    import cv2

    x0, y0, bw, bh = box
    band = frame[y0 : y0 + bh, x0 : x0 + bw]
    if band.size == 0:
        return None
    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    if face is not None:
        fx, fy, fw, fh = face
        ix0 = max(0, fx - x0)
        iy0 = max(0, fy - y0)
        ix1 = min(bw, fx + fw - x0)
        iy1 = min(bh, fy + fh - y0)
        if ix1 > ix0 and iy1 > iy0:
            gray[iy0:iy1, ix0:ix1] = 0
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 120)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    band_area = max(1, band.shape[0] * band.shape[1])
    best = None
    best_score = -1.0
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < band_area * 0.004 or area > band_area * 0.45:
            continue
        peri = float(cv2.arcLength(contour, True))
        if peri <= 1:
            continue
        circular = 4.0 * math.pi * area / (peri * peri)
        x, y, w, h = cv2.boundingRect(contour)
        if w > h * 2.8:
            continue
        if face is not None and _overlaps_face((x0 + x, y0 + y, w, h), face):
            continue
        score = circular * 3.0 + min(area / band_area, 0.25)
        if score > best_score:
            best_score = score
            best = (x0 + x, y0 + y, w, h, circular)
    return best


def _overlaps_face(box: tuple[int, int, int, int], face: tuple[int, int, int, int]) -> bool:
    x, y, w, h = box
    fx, fy, fw, fh = face
    ix = max(0, min(x + w, fx + fw) - max(x, fx))
    iy = max(0, min(y + h, fy + fh) - max(y, fy))
    if ix <= 0 or iy <= 0:
        return False
    return (ix * iy) >= (w * h * 0.5)


def _mapped_crop(frame, box: tuple[int, int, int, int]):
    height, width = frame.shape[:2]
    x, y, w, h = box
    pad = max(6, int(max(w, h) * 0.2))
    crop = frame[max(0, y - pad) : min(height, y + h + pad), max(0, x - pad) : min(width, x + w + pad)]
    if crop.size == 0:
        return None
    return crop


def _is_small(width: int, height: int, box: tuple[int, int, int, int]) -> bool:
    _x, _y, w, h = box
    frame_area = max(1, width * height)
    return max(w, h) <= width * _SMALL_OBJECT or (w * h) < frame_area * 0.05


def _zoom_crop(frame, box: tuple[int, int, int, int]):
    import cv2

    height, width = frame.shape[:2]
    x, y, w, h = box
    pad = int(max(w, h) * 0.45) + 4
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(width, x + w + pad)
    y1 = min(height, y + h + pad)
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    long_side = max(crop.shape[0], crop.shape[1])
    if long_side < 280:
        scale = 280 / float(long_side)
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return crop
