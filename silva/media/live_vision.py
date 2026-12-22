"""Live webcam person tracking with non-blocking status and local vision summaries."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import requests

from silva.config import CONFIG_DIR, load_config, save_config
from silva.logger import log_error, log_info

VISION_DIR = CONFIG_DIR / "live_vision"
STATE_FILE = VISION_DIR / "state.json"
YOLO_MODEL_DIR = CONFIG_DIR / "models"
SYSTEM_PROMPT = (
    "Describe the live scene in one concise, objective sentence. "
    "Name the subjects and their activity. Do not guess hidden details."
)


@dataclass
class PersonObservation:
    bbox: tuple[int, int, int, int]
    confidence: float
    keypoints: dict[str, dict[str, float]]

    def as_dict(self) -> dict:
        return {
            "bbox": list(self.bbox),
            "confidence": round(self.confidence, 3),
            "keypoints": self.keypoints,
        }


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _deduplicate(boxes: list[tuple[int, int, int, int]], scores: list[float]) -> list[tuple[tuple[int, int, int, int], float]]:
    rows = sorted(zip(boxes, scores), key=lambda row: row[1], reverse=True)
    kept: list[tuple[tuple[int, int, int, int], float]] = []
    for box, score in rows:
        x, y, w, h = box
        duplicate = False
        for seen, _seen_score in kept:
            sx, sy, sw, sh = seen
            overlap_x = max(0, min(x + w, sx + sw) - max(x, sx))
            overlap_y = max(0, min(y + h, sy + sh) - max(y, sy))
            overlap = overlap_x * overlap_y
            union = w * h + sw * sh - overlap
            if union > 0 and overlap / union > 0.45:
                duplicate = True
                break
        if not duplicate:
            kept.append((box, score))
    return kept


def _person_boxes(frame) -> list[tuple[tuple[int, int, int, int], float]]:
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    try:
        boxes, weights = hog.detectMultiScale(
            frame,
            winStride=(8, 8),
            padding=(8, 8),
            scale=1.05,
            hitThreshold=0.0,
        )
    except cv2.error:
        boxes, weights = hog.detectMultiScale(
            frame,
            winStride=(8, 8),
            padding=(8, 8),
            scale=1.05,
        )
    found = []
    for box, weight in zip(boxes, weights):
        x, y, w, h = map(int, box)
        confidence = _clip(float(weight) / 2.0)
        found.append(((x, y, w, h), confidence))
    return _deduplicate([row[0] for row in found], [row[1] for row in found])


def _pose_model():
    config = load_config()
    if bool(config.get("live_vision_mediapipe_enabled", True)):
        try:
            import mediapipe as mp
        except ImportError:
            mp = None
        if mp is not None:
            try:
                pose = mp.solutions.pose.Pose(
                    static_image_mode=True,
                    model_complexity=1,
                    smooth_landmarks=False,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
                return "mediapipe", pose
            except Exception as exc:
                log_error("MediaPipe Pose could not start", exc=exc)
    try:
        from ultralytics import YOLO
        from ultralytics.utils.downloads import attempt_download_asset

        YOLO_MODEL_DIR.mkdir(parents=True, exist_ok=True)
        model_path = attempt_download_asset(YOLO_MODEL_DIR / "yolo11n-pose.pt")
        model = YOLO(model_path)
        model.to("cuda")
        model.conf = 0.35
        model.iou = 0.45
        return "yolo", model
    except ImportError:
        log_info("MediaPipe and YOLO Pose are unavailable; live vision uses OpenCV person boxes.")
        return None
    except Exception as exc:
        log_error("YOLO Pose could not start", exc=exc)
        return None


def _mediapipe_keypoints(pose, crop, *, offset_x: int, offset_y: int) -> dict[str, dict[str, float]]:
    try:
        import mediapipe as mp

        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        result = pose.process(rgb)
        landmarks = getattr(result.pose_landmarks, "landmark", None)
        if not landmarks:
            return {}
        height, width = crop.shape[:2]
        names = {
            "left_shoulder": mp.solutions.pose.PoseLandmark.LEFT_SHOULDER,
            "right_shoulder": mp.solutions.pose.PoseLandmark.RIGHT_SHOULDER,
            "left_elbow": mp.solutions.pose.PoseLandmark.LEFT_ELBOW,
            "right_elbow": mp.solutions.pose.PoseLandmark.RIGHT_ELBOW,
            "left_hand": mp.solutions.pose.PoseLandmark.LEFT_WRIST,
            "right_hand": mp.solutions.pose.PoseLandmark.RIGHT_WRIST,
            "left_hip": mp.solutions.pose.PoseLandmark.LEFT_HIP,
            "right_hip": mp.solutions.pose.PoseLandmark.RIGHT_HIP,
            "left_knee": mp.solutions.pose.PoseLandmark.LEFT_KNEE,
            "right_knee": mp.solutions.pose.PoseLandmark.RIGHT_KNEE,
            "left_ankle": mp.solutions.pose.PoseLandmark.LEFT_ANKLE,
            "right_ankle": mp.solutions.pose.PoseLandmark.RIGHT_ANKLE,
        }
        keypoints = {}
        for name, index in names.items():
            point = landmarks[index]
            keypoints[name] = {
                "x": round(offset_x + float(point.x) * width, 1),
                "y": round(offset_y + float(point.y) * height, 1),
                "confidence": round(_clip(point.visibility), 3),
            }
        shoulders = [keypoints["left_shoulder"], keypoints["right_shoulder"]]
        hips = [keypoints["left_hip"], keypoints["right_hip"]]
        shoulder_x = (shoulders[0]["x"] + shoulders[1]["x"]) / 2
        shoulder_y = (shoulders[0]["y"] + shoulders[1]["y"]) / 2
        hip_x = (hips[0]["x"] + hips[1]["x"]) / 2
        hip_y = (hips[0]["y"] + hips[1]["y"]) / 2
        keypoints["torso"] = {
            "x": round((shoulder_x + hip_x) / 2, 1),
            "y": round((shoulder_y + hip_y) / 2, 1),
            "confidence": round(
                _clip(
                    sum(
                        point["confidence"]
                        for point in shoulders + hips
                    )
                    / 4
                ),
                3,
            ),
        }
        return keypoints
    except Exception as exc:
        log_error("MediaPipe Pose frame failed", exc=exc)
        return {}


def _yolo_keypoints(model, crop, *, offset_x: int, offset_y: int) -> dict[str, dict[str, float]]:
    try:
        result = model.predict(crop, classes=[0], verbose=False)
        if not result:
            return {}
        return _yolo_keypoints_from_result(
            result[0],
            offset_x=offset_x,
            offset_y=offset_y,
        )
    except Exception as exc:
        log_error("YOLO Pose frame failed", exc=exc)
        return {}


def _yolo_keypoints_from_result(
    result,
    *,
    offset_x: int,
    offset_y: int,
    person_index: int = 0,
) -> dict[str, dict[str, float]]:
    keypoints = getattr(result, "keypoints", None)
    if keypoints is None or keypoints.xy is None or keypoints.conf is None:
        return {}
    if len(keypoints.xy) <= person_index or len(keypoints.conf) <= person_index:
        return {}
    xy = keypoints.xy[person_index].cpu().numpy()
    conf = keypoints.conf[person_index].cpu().numpy()
    names = {
        "left_shoulder": 5,
        "right_shoulder": 6,
        "left_elbow": 7,
        "right_elbow": 8,
        "left_hand": 9,
        "right_hand": 10,
        "left_hip": 11,
        "right_hip": 12,
        "left_knee": 13,
        "right_knee": 14,
        "left_ankle": 15,
        "right_ankle": 16,
    }
    found = {}
    for name, index in names.items():
        found[name] = {
            "x": round(offset_x + float(xy[index][0]), 1),
            "y": round(offset_y + float(xy[index][1]), 1),
            "confidence": round(_clip(float(conf[index])), 3),
        }
    shoulders = [found["left_shoulder"], found["right_shoulder"]]
    hips = [found["left_hip"], found["right_hip"]]
    found["torso"] = {
        "x": round((shoulders[0]["x"] + shoulders[1]["x"] + hips[0]["x"] + hips[1]["x"]) / 4, 1),
        "y": round((shoulders[0]["y"] + shoulders[1]["y"] + hips[0]["y"] + hips[1]["y"]) / 4, 1),
        "confidence": round(
            sum(point["confidence"] for point in shoulders + hips) / 4,
            3,
        ),
    }
    return found


def _yolo_observations(frame, model) -> list[PersonObservation]:
    try:
        result = model.predict(
            frame,
            classes=[0],
            verbose=False,
            device="cuda",
            imgsz=640,
            max_det=8,
        )
        if not result:
            return []
        first = result[0]
        boxes = getattr(first, "boxes", None)
        if boxes is None or boxes.xyxy is None or boxes.conf is None:
            return []
        if len(boxes.xyxy) < 1:
            return []
        rows = []
        for index, box in enumerate(boxes.xyxy):
            x1, y1, x2, y2 = [int(value) for value in box.cpu().numpy()]
            confidence = _clip(float(boxes.conf[index].cpu().numpy()))
            keypoints = _yolo_keypoints_from_result(
                first,
                offset_x=0,
                offset_y=0,
                person_index=index,
            )
            torso_conf = float(keypoints.get("torso", {}).get("confidence", 0.0))
            if confidence < 0.35 or torso_conf < 0.5:
                continue
            if keypoints:
                keypoints = {
                    name: {
                        "x": point["x"],
                        "y": point["y"],
                        "confidence": point["confidence"],
                    }
                    for name, point in keypoints.items()
                }
            rows.append(
                PersonObservation(
                    (x1, y1, max(1, x2 - x1), max(1, y2 - y1)),
                    confidence,
                    keypoints,
                )
            )
        return rows
    except Exception as exc:
        log_error("YOLO Pose person detection failed", exc=exc)
        return []


def _pose_keypoints(pose_backend, crop, *, offset_x: int, offset_y: int) -> dict[str, dict[str, float]]:
    if pose_backend is None:
        return {}
    backend, model = pose_backend
    if backend == "mediapipe":
        return _mediapipe_keypoints(model, crop, offset_x=offset_x, offset_y=offset_y)
    if backend == "yolo":
        return _yolo_keypoints(model, crop, offset_x=offset_x, offset_y=offset_y)
    return {}


def _fallback_keypoints(box: tuple[int, int, int, int]) -> dict[str, dict[str, float]]:
    x, y, w, h = box
    return {
        "left_shoulder": {"x": round(x + w * 0.32, 1), "y": round(y + h * 0.24, 1), "confidence": 0.35},
        "right_shoulder": {"x": round(x + w * 0.68, 1), "y": round(y + h * 0.24, 1), "confidence": 0.35},
        "left_elbow": {"x": round(x + w * 0.24, 1), "y": round(y + h * 0.43, 1), "confidence": 0.25},
        "right_elbow": {"x": round(x + w * 0.76, 1), "y": round(y + h * 0.43, 1), "confidence": 0.25},
        "left_hand": {"x": round(x + w * 0.14, 1), "y": round(y + h * 0.58, 1), "confidence": 0.25},
        "right_hand": {"x": round(x + w * 0.86, 1), "y": round(y + h * 0.58, 1), "confidence": 0.25},
        "torso": {"x": round(x + w * 0.5, 1), "y": round(y + h * 0.48, 1), "confidence": 0.35},
        "left_knee": {"x": round(x + w * 0.38, 1), "y": round(y + h * 0.72, 1), "confidence": 0.25},
        "right_knee": {"x": round(x + w * 0.62, 1), "y": round(y + h * 0.72, 1), "confidence": 0.25},
        "left_ankle": {"x": round(x + w * 0.36, 1), "y": round(y + h * 0.92, 1), "confidence": 0.25},
        "right_ankle": {"x": round(x + w * 0.64, 1), "y": round(y + h * 0.92, 1), "confidence": 0.25},
    }


def detect_people(frame, pose=None) -> list[PersonObservation]:
    if frame is None or getattr(frame, "size", 0) == 0:
        return []
    if pose is not None and pose[0] == "yolo":
        return _yolo_observations(frame, pose[1])
    observations = []
    for box, confidence in _person_boxes(frame):
        x, y, w, h = box
        crop = frame[max(0, y) : y + h, max(0, x) : x + w]
        keypoints = _pose_keypoints(pose, crop, offset_x=x, offset_y=y)
        if not keypoints:
            keypoints = _fallback_keypoints(box)
        observations.append(PersonObservation(box, confidence, keypoints))
    return observations




def _keypoint_group(keypoints: dict[str, dict[str, float]], names: tuple[str, ...]) -> bool:
    return all(float(keypoints.get(name, {}).get("confidence", 0.0)) >= 0.5 for name in names)


def detection_state(observations: list[PersonObservation]) -> str:
    count = len(observations)
    groups = []
    for person in observations:
        seen = []
        if _keypoint_group(person.keypoints, ("left_shoulder", "right_shoulder")):
            seen.append("shoulders")
        if _keypoint_group(person.keypoints, ("left_hand", "right_hand")):
            seen.append("hands")
        if _keypoint_group(person.keypoints, ("torso",)):
            seen.append("torso")
        if _keypoint_group(person.keypoints, ("left_knee", "right_knee", "left_ankle", "right_ankle")):
            seen.append("lower_body")
        groups.append("+".join(seen) or "body")
    return f"{count}:{','.join(groups)}"


def status_for(observations: list[PersonObservation]) -> str:
    count = len(observations)
    if count == 0:
        return "No people are visible."
    subject = "one person" if count == 1 else f"{count} people"
    visible = []
    if all(_keypoint_group(row.keypoints, ("left_shoulder", "right_shoulder")) for row in observations):
        visible.append("shoulders")
    if all(_keypoint_group(row.keypoints, ("left_hand", "right_hand")) for row in observations):
        visible.append("hands")
    if all(_keypoint_group(row.keypoints, ("torso",)) for row in observations):
        visible.append("torso")
    if all(
        _keypoint_group(row.keypoints, ("left_knee", "right_knee", "left_ankle", "right_ankle"))
        for row in observations
    ):
        visible.append("lower body")
    if visible:
        return f"I see {subject}. The {', '.join(visible)} are visible."
    return f"I see {subject}, but the body landmarks are not clear."


def _one_sentence(text: str) -> str:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    match = re.match(r"(.+?[.!?])(?:\s|$)", cleaned)
    return match.group(1) if match else cleaned


def _show_camera_app(*, managed_by_live_vision: bool = True) -> bool:
    try:
        from silva.gui.camera_app import show_camera_app

        return show_camera_app(managed_by_live_vision=managed_by_live_vision)
    except Exception as exc:
        log_error("Could not open Silva Camera window", exc=exc)
        return False


def _yield_camera_app() -> None:
    try:
        from silva.gui.camera_app import yield_camera_for_live_vision

        yield_camera_for_live_vision()
    except Exception:
        pass


def _release_camera_app() -> None:
    try:
        from silva.gui.camera_app import release_camera_from_live_vision

        release_camera_from_live_vision()
    except Exception:
        pass


def _push_camera_app_frame(frame, detections: list[dict]) -> None:
    try:
        from silva.gui.camera_app import push_live_vision_frame

        push_live_vision_frame(frame, detections)
    except Exception:
        pass


def summarize_frame(frame, *, model: str, ollama_url: str) -> str:
    if frame is None or getattr(frame, "size", 0) == 0:
        return ""
    ok, encoded = cv2.imencode(".jpg", frame)
    if not ok:
        return ""
    image = base64.b64encode(encoded.tobytes()).decode("ascii")
    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Summarize the subjects and activity in this live frame.",
                "images": [image],
            },
        ],
    }
    from silva.gpu_policy import ollama_payload

    payload = ollama_payload(payload)  # off the graphics card unless you've allowed it
    response = requests.post(
        f"{ollama_url.rstrip('/')}/api/chat",
        json=payload,
        timeout=12,
    )
    response.raise_for_status()
    data = response.json()
    content = data.get("message", {}).get("content", "")
    return _one_sentence(content)


class _StatusSpeaker:
    def __init__(self, callback: Callable[[str], None] | None = None):
        self._callback = callback
        self._queue: list[str] = []
        self._queue_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="silva-live-vision-speech", daemon=True)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def say(self, text: str) -> None:
        if not text:
            return
        with self._queue_lock:
            self._queue.append(text)
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _loop(self) -> None:
        engine = None
        if self._callback is None:
            try:
                import pyttsx3

                engine = pyttsx3.init()
                engine.setProperty("rate", 170)
                engine.setProperty("volume", 0.65)
            except Exception as exc:
                log_error("Live vision pyttsx3 speaker failed", exc=exc)
        while not self._stop.is_set():
            self._wake.wait(0.2)
            self._wake.clear()
            with self._queue_lock:
                if not self._queue:
                    continue
                text = self._queue.pop(0)
            try:
                if self._callback is not None:
                    self._callback(text)
                elif engine is not None:
                    engine.say(text)
                    engine.runAndWait()
            except Exception as exc:
                log_error("Live vision status speech failed", exc=exc)
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass


class LiveVisionController:
    def __init__(self, *, on_status: Callable[[str], None] | None = None, on_summary: Callable[[str], None] | None = None):
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._speaker = _StatusSpeaker(on_status)
        self._on_summary = on_summary
        self._pose = None
        self._ollama_error_logged = False
        self._lock = threading.Lock()
        self._snapshot = {
            "running": False,
            "person_count": 0,
            "detections": [],
            "state": "0:",
            "summary": "",
            "updated_at": "",
        }

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        if bool(load_config().get("live_vision_tts_enabled", True)):
            self._speaker.start()
        self._thread = threading.Thread(target=self._loop, name="silva-live-vision", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._speaker.stop()
        with self._lock:
            self._snapshot["running"] = False

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._snapshot))

    def _set_snapshot(self, **changes) -> None:
        with self._lock:
            self._snapshot.update(changes)
            self._snapshot["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            snapshot = json.loads(json.dumps(self._snapshot))
        try:
            VISION_DIR.mkdir(parents=True, exist_ok=True)
            temp = STATE_FILE.with_suffix(".json.tmp")
            temp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
            temp.replace(STATE_FILE)
        except OSError:
            pass

    def _ollama_worker(self, frame, *, model: str, url: str) -> None:
        try:
            summary = summarize_frame(frame, model=model, ollama_url=url)
            if summary:
                self._set_snapshot(summary=summary)
                if self._on_summary is not None:
                    self._on_summary(summary)
                log_info(f"Live vision summary: {summary}")
        except requests.RequestException as exc:
            if not self._ollama_error_logged:
                self._ollama_error_logged = True
                log_error("Ollama live vision request failed", exc=exc)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            if not self._ollama_error_logged:
                self._ollama_error_logged = True
                log_error("Ollama live vision response failed", exc=exc)

    def _loop(self) -> None:
        config = load_config()
        camera = None
        camera_app = bool(config.get("live_vision_camera_app_enabled", True))
        source = "silva_camera" if camera_app else "opencv"
        _yield_camera_app()
        from silva.media.camera import open_camera

        index = config.get("live_vision_camera_index")
        try:
            camera, first = open_camera(index=index, wait_for_plugin=True)
        except Exception as exc:
            log_error("Live vision webcam could not open", exc=exc)
            _release_camera_app()
            self._set_snapshot(running=False)
            return
        if camera_app:
            _show_camera_app(managed_by_live_vision=True)
            _push_camera_app_frame(first, [])
        self._pose = _pose_model()
        self._set_snapshot(running=True, source=source)
        candidate = ""
        candidate_at = 0.0
        spoken = ""
        last_ollama = 0.0
        interval = max(5.0, float(config.get("live_vision_summary_interval_seconds", 5)))
        stable_for = max(2.0, float(config.get("live_vision_status_delay_seconds", 2)))
        model = str(config.get("live_vision_model", "llava"))
        url = str(config.get("live_vision_ollama_url", "http://localhost:11434"))
        max_fps = max(4.0, min(12.0, float(config.get("live_vision_max_fps", 8))))
        frame_interval = 1.0 / max_fps
        last_frame = 0.0
        try:
            while not self._stop.is_set():
                now = time.time()
                if now - last_frame < frame_interval:
                    time.sleep(max(0.005, frame_interval - (now - last_frame)))
                    continue
                last_frame = now
                ok, frame = camera.read()
                if not ok:
                    frame = None
                if frame is None:
                    time.sleep(0.1)
                    continue
                try:
                    observations = detect_people(frame, self._pose)
                except Exception as exc:
                    log_error("Live vision frame detection failed", exc=exc)
                    time.sleep(0.2)
                    continue
                detections = [row.as_dict() for row in observations]
                _push_camera_app_frame(frame, detections)
                state = detection_state(observations)
                now = time.time()
                if state != candidate:
                    candidate = state
                    candidate_at = now
                if candidate and now - candidate_at >= stable_for and candidate != spoken:
                    spoken = candidate
                    if bool(load_config().get("live_vision_tts_enabled", True)):
                        self._speaker.say(status_for(observations))
                self._set_snapshot(
                    person_count=len(observations),
                    detections=detections,
                    state=state,
                )
                if now - last_ollama >= interval:
                    last_ollama = now
                    threading.Thread(
                        target=self._ollama_worker,
                        args=(frame.copy(),),
                        kwargs={"model": model, "url": url},
                        name="silva-live-vision-ollama",
                        daemon=True,
                    ).start()
        finally:
            if camera is not None:
                camera.release()
            if self._pose is not None and self._pose[0] == "mediapipe":
                try:
                    self._pose[1].close()
                except Exception:
                    pass
            _release_camera_app()
            self._set_snapshot(running=False)


_controller: LiveVisionController | None = None
_controller_lock = threading.Lock()


def _remember_live_vision_settings() -> None:
    config = load_config()
    config["live_vision_camera_app_enabled"] = bool(
        config.get("live_vision_camera_app_enabled", True)
    )
    config["live_vision_max_fps"] = max(
        4.0,
        min(12.0, float(config.get("live_vision_max_fps", 8))),
    )
    config["live_vision_mediapipe_enabled"] = bool(
        config.get("live_vision_mediapipe_enabled", True)
    )
    config["live_vision_tts_enabled"] = bool(
        config.get("live_vision_tts_enabled", True)
    )
    if config.get("live_vision_camera_index") is None:
        config["live_vision_camera_index"] = config.get("camera_index")
    save_config(config)


def start_live_vision(*, on_status: Callable[[str], None] | None = None, on_summary: Callable[[str], None] | None = None) -> dict:
    """Silva's first webcam tracker is retired: this opens her new eyes (silva/vision) instead."""
    from silva.vision import eyes

    result = eyes.start(remember=False)
    return live_vision_status() | {"started": result in ("on", "setting_up")}


def stop_live_vision() -> dict:
    from silva.vision import eyes

    eyes.stop(remember=False)
    return live_vision_status()


def live_vision_status() -> dict:
    """What the new eyes see, in the shape the old callers expect."""
    from silva.vision import eyes

    state = eyes.read_state() or {}
    people = state.get("people") or []
    summary = eyes.answer_who(state) if state.get("ok") else ""
    return {
        "running": eyes.running(),
        "source": "silva eyes",
        "person_count": max(len(people), int(state.get("bodies") or 0)),
        "detections": people,
        "state": f"{len(people)}:",
        "summary": summary,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(state.get("time", 0)))) if state else "",
    }
