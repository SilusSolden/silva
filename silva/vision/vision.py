"""Silva's eyes: a small background program that reads the webcam on the CPU only and writes what
it sees to ~/.silva/vision/state.json about 8 times a second:

  who is there      faces found with InsightFace's small models (SCRFD-500M + MobileFaceNet),
                    matched against your face photos in ~/.silva/faces and people you taught her
  hands             MediaPipe hand tracking (21 points per hand, left/right, simple gestures)
  held objects      YOLO11n objects that overlap one of your hands ("cup", "phone", ...)
  movement          how much the picture is moving and where
  background        the other things in view and how bright the room is

It is built to stay light: one thread, below-normal priority, no graphics card, each detector
runs only a few times a second, and everything slows down by itself when the PC is busy or a
fullscreen game is in front. It gives the camera back when another Silva feature needs it,
and closes by itself when Silva closes.

Run by Silva ("turn on your eyes"). For testing on a picture or video:
    python -m silva.vision.vision --source clip.mp4 --standalone --frames 60
"""

from __future__ import annotations

import os

for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import argparse
import json
import math
import sys
import threading
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np

try:
    from silva.vision.winload import Load
except ImportError:  # run as a plain script from this folder
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from silva.vision.winload import Load
from silva.vision.motion import MotionCapture

HOME = Path(os.environ.get("SILVA_HOME") or (Path.home() / ".silva"))
VDIR = HOME / "vision"
STATE = VDIR / "state.json"
PAUSE = VDIR / "pause.json"
STOP = VDIR / "stop.flag"
COMMAND = VDIR / "command.json"
RESULT = VDIR / "command_result.json"
PEOPLE = VDIR / "people"
PID_FILE = VDIR / "vision.pid"
LOG_FILE = VDIR / "vision.log"
MODELS = HOME / "models"
FACE_DIR = MODELS / "insightface"
FACE_DET = FACE_DIR / "det_500m.onnx"
FACE_REC = FACE_DIR / "w600k_mbf.onnx"
YOLO_FILE = MODELS / "yolo11n_320.onnx"
POSE_FILE = MODELS / "yolo11n_pose_320.onnx"
HAND_FILE = MODELS / "hand_landmarker.task"
EMO_FILE = MODELS / "emotion-ferplus-8.onnx"
FACE_MESH_FILE = MODELS / "face_landmarker.task"
FACE_MESH_URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
PREVIEW = VDIR / "preview.jpg"         # the camera picture for the HUD (only written while the HUD is open)
ZOOMED = VDIR / "preview_zoom.jpg"     # the zoomed-in picture, for the one window you zoomed
LIBRARY = VDIR / "library"             # pictures of things she has seen, one folder per kind, to learn what they are
HUD_PID = VDIR / "hud.pid"
GLASS_PID = VDIR / "glass.pid"
WATCH = VDIR / "watch.json"            # Silva is watching your reaction to something she's showing you
ZOOM = VDIR / "zoom.json"              # how far she's zoomed in, and on what (digital zoom: tracking still sees everything)
CAMERA_INFO = VDIR / "camera.json"     # what the camera can do (resolutions, zoom, pan/tilt, focus...), for her to learn
PEOPLE_PHOTOS = VDIR / "people_photos" # the quiet picture she takes when you tell her who someone is
CLASSES_FILE = MODELS / "mobilenetv2-12.onnx"   # 1,000 kinds of everyday things, for "what's behind me?"
CLASS_NAMES = MODELS / "imagenet_classes.txt"
TRAINING = VDIR / "training"                    # what you taught her to see (things/<name>/ and motions/<name>/)
LOOKS = TRAINING / "pending"                    # her latest looks, waiting for you to say what they are
OUTLINE = VDIR / "outline.json"                 # the outline she drew around what you pointed at (the windows draw it)
PANELS_FILE = VDIR / "panels.json"              # which hand mode is on (draw / strings / outline) for each window
HAND_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
FACE_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_sc.zip"

COCO = (
    "person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign "
    "parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella "
    "handbag tie suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard "
    "surfboard tennis_racket bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange "
    "broccoli carrot hot_dog pizza donut cake chair couch potted_plant bed dining_table toilet tv laptop "
    "mouse remote keyboard phone microwave oven toaster sink refrigerator book clock vase scissors "
    "teddy_bear hair_drier toothbrush"
).split()
COCO = [name.replace("_", " ") for name in COCO]
# things a hand can hold (big furniture and vehicles never count as "held")
HOLDABLE = {
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "phone", "remote", "mouse", "book", "scissors",
    "toothbrush", "hair drier", "teddy bear", "sports ball", "frisbee", "baseball bat", "baseball glove",
    "tennis racket", "umbrella", "handbag", "backpack", "laptop", "keyboard", "clock", "vase", "kite",
    "skateboard", "cat", "dog", "bird", "tie", "potted plant",
}
ARC_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                    [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


# ------------------------------------------------------------------ small helpers
def log(message: str) -> None:
    try:
        VDIR.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass


def load_config() -> dict:
    try:
        return json.loads((HOME / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(path: Path, data: dict) -> None:
    text = json.dumps(data, separators=(",", ":"), default=lambda v: v.item() if hasattr(v, "item") else str(v))
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return
        except OSError:  # the HUD was reading it at that moment (Windows)
            time.sleep(0.01)
    try:
        tmp.unlink()
    except OSError:
        pass


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == 259
            return kernel32.WaitForSingleObject(handle, 0) == 0x102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def silva_alive() -> bool:
    try:
        return process_alive(int((HOME / "silva.lock").read_text(encoding="utf-8").strip()))
    except Exception:
        return False


def lower_priority() -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal
        else:
            os.nice(10)
    except Exception:
        pass
    try:
        cv2.setNumThreads(1)
    except Exception:
        pass


def download(url: str, target: Path) -> bool:
    import urllib.request

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as handle:
            while True:
                block = response.read(1 << 16)
                if not block:
                    break
                handle.write(block)
        os.replace(tmp, target)
        log(f"Downloaded {target.name}")
        return True
    except Exception as exc:
        log(f"Could not download {url}: {exc}")
        return False


def ensure_face_models() -> bool:
    if FACE_DET.is_file() and FACE_REC.is_file():
        return True
    pack = FACE_DIR / "buffalo_sc.zip"
    if not pack.is_file() and not download(FACE_URL, pack):
        return False
    try:
        with zipfile.ZipFile(pack) as archive:
            for name in archive.namelist():
                base = name.rsplit("/", 1)[-1]
                if base in (FACE_DET.name, FACE_REC.name):
                    (FACE_DIR / base).write_bytes(archive.read(name))
        pack.unlink()
    except Exception as exc:
        log(f"Face model pack could not be opened: {exc}")
    return FACE_DET.is_file() and FACE_REC.is_file()


def onnx_session(path: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def norm_box(box, w: int, h: int) -> list[float]:
    x0, y0, x1, y1 = box
    return [round(min(max(float(x0) / w, 0.0), 1.0), 4), round(min(max(float(y0) / h, 0.0), 1.0), 4),
            round(min(max(float(x1) / w, 0.0), 1.0), 4), round(min(max(float(y1) / h, 0.0), 1.0), 4)]


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def overlap_of_smaller(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / small if small > 0 else 0.0


def nms(boxes: np.ndarray, scores: np.ndarray, thresh: float) -> list[int]:
    if not len(boxes):
        return []
    xywh = [[float(b[0]), float(b[1]), float(b[2] - b[0]), float(b[3] - b[1])] for b in boxes]
    keep = cv2.dnn.NMSBoxes(xywh, [float(s) for s in scores], 0.0, thresh)
    return [int(i) for i in np.array(keep).reshape(-1)]


# ------------------------------------------------------------------ faces (InsightFace models)
class FaceFinder:
    """SCRFD-500M finds faces and their 5 points; MobileFaceNet (ArcFace) turns a face into 512
    numbers that are close together for the same person."""

    def __init__(self) -> None:
        self.det = onnx_session(FACE_DET)
        self.rec = onnx_session(FACE_REC)
        self.det_in = self.det.get_inputs()[0].name
        self.rec_in = self.rec.get_inputs()[0].name
        self.centers: dict = {}

    def detect(self, img, *, width: int = 320, thresh: float = 0.5):
        h, w = img.shape[:2]
        scale = width / float(w)
        rh = max(1, int(round(h * scale)))
        height = int(math.ceil(rh / 32.0) * 32)
        canvas = np.zeros((height, width, 3), dtype=np.uint8)
        canvas[:rh] = cv2.resize(img, (width, rh), interpolation=cv2.INTER_AREA)
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128, (width, height), (127.5, 127.5, 127.5), swapRB=True)
        outs = self.det.run(None, {self.det_in: blob})
        boxes, scores, points = [], [], []
        for i, stride in enumerate((8, 16, 32)):
            score = outs[i].reshape(-1)
            key = (height, width, stride)
            if key not in self.centers:
                grid = np.stack(np.mgrid[: height // stride, : width // stride][::-1], axis=-1).astype(np.float32)
                self.centers[key] = np.repeat(grid.reshape(-1, 2) * stride, 2, axis=0)
            centers = self.centers[key]
            keep = np.where(score >= thresh)[0]
            if not len(keep):
                continue
            dist = outs[i + 3][keep] * stride
            c = centers[keep]
            boxes.append(np.stack([c[:, 0] - dist[:, 0], c[:, 1] - dist[:, 1], c[:, 0] + dist[:, 2], c[:, 1] + dist[:, 3]], axis=-1))
            kps = outs[i + 6][keep].reshape(-1, 5, 2) * stride + c[:, None, :]
            points.append(kps)
            scores.append(score[keep])
        if not boxes:
            return []
        boxes_a = np.concatenate(boxes) / scale
        scores_a = np.concatenate(scores)
        points_a = np.concatenate(points) / scale
        return [(boxes_a[i], float(scores_a[i]), points_a[i]) for i in nms(boxes_a, scores_a, 0.4)]

    def embed(self, img, kps) -> np.ndarray:
        matrix, _ = cv2.estimateAffinePartial2D(np.asarray(kps, dtype=np.float32), ARC_DST, method=cv2.LMEDS)
        crop = cv2.warpAffine(img, matrix, (112, 112), borderValue=0.0)
        blob = cv2.dnn.blobFromImage(crop, 1.0 / 127.5, (112, 112), (127.5, 127.5, 127.5), swapRB=True)
        vec = self.rec.run(None, {self.rec_in: blob})[0].reshape(-1)
        return vec / (np.linalg.norm(vec) + 1e-9)


def shape_signature(contour) -> list[float]:
    """An outline's shape as numbers that don't change when the thing moves or changes size: the distance from
    its middle to its edge all the way round (64 steps, divided by the average), then how wide it is for its
    height and how much of its outline is filled in (a mug's handle leaves a gap; a ball doesn't)."""
    c = np.asarray(contour, dtype=np.float32).reshape(-1, 2)
    if len(c) < 5:
        return []
    closed = np.vstack([c, c[:1]])
    seg = np.r_[0, np.cumsum(np.linalg.norm(np.diff(closed, axis=0), axis=1))]
    walk = np.linspace(0, seg[-1], 64, endpoint=False)
    xs, ys = np.interp(walk, seg, closed[:, 0]), np.interp(walk, seg, closed[:, 1])
    d = np.hypot(xs - xs.mean(), ys - ys.mean())
    d = d / (d.mean() + 1e-6)
    x0, y0, x1, y1 = c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max()
    aspect = float((x1 - x0) / max(1e-6, (y1 - y0)))
    area = float(cv2.contourArea(c))
    hull = float(cv2.contourArea(cv2.convexHull(c))) or 1.0
    return [round(float(v), 4) for v in d] + [round(min(4.0, aspect) / 4.0, 4), round(area / hull, 4)]


def shape_pct(a: list, b: list) -> int:
    """How alike two outlines are, 0-100: the edge profiles lined up at their best turn (and flipped, for
    the mirror), plus width-for-height and how filled-in they are."""
    if not a or not b or len(a) != len(b) or len(a) < 10:
        return 0
    pa, pb = np.asarray(a[:-2]), np.asarray(b[:-2])
    best = min(float(np.sqrt(np.mean((np.roll(q, k) - pa) ** 2))) for q in (pb, pb[::-1]) for k in range(len(pb)))
    extra = abs(a[-2] - b[-2]) * 1.5 + abs(a[-1] - b[-1]) * 2.0
    return int(round(100 * max(0.0, min(1.0, (0.16 - (best + extra)) / 0.10))))


OUTLINE_REQUEST = VDIR / "outline_request.json"  # "outline what's here": from dragging the outline, or "move it to what I'm pointing at"
BRIDGE_INBOX = HOME / "program_bridge" / "inbox"


def say_to_silva(text: str) -> None:
    """Ask Silva (the main program) to say something, through the same little inbox her programs use."""
    try:
        BRIDGE_INBOX.mkdir(parents=True, exist_ok=True)
        name = f"v{int(time.time() * 1000)}"
        tmp = BRIDGE_INBOX / f"{name}.tmp"
        tmp.write_text(json.dumps({"id": name, "kind": "say", "text": text, "time": time.time()}), encoding="utf-8")
        tmp.replace(BRIDGE_INBOX / f"{name}.json")
    except OSError:
        pass


def now_ok(track: dict) -> bool:
    return time.monotonic() - float(track.get("seen", 0)) < 1.0


_BONES = ((0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
          (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (0, 17), (17, 18), (18, 19), (19, 20))


class OutlineTrack:
    """Follows an outlined thing from frame to frame: finds its picture again near where it was (template match on a
    half-size grey picture, about 2 ms), and moves the outline with it. Gives up quietly if it's lost."""

    def __init__(self, frame, poly) -> None:
        self.poly = np.asarray(poly, np.float32)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        x0, y0 = self.poly.min(axis=0).astype(int)
        x1, y1 = self.poly.max(axis=0).astype(int)
        h, w = gray.shape
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        self.box = (x0, y0, x1, y1)
        self.template = cv2.resize(gray[y0:y1, x0:x1], None, fx=0.5, fy=0.5) if x1 - x0 > 8 and y1 - y0 > 8 else None

    def step(self, frame):
        if self.template is None or self.template.size == 0:
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        x0, y0, x1, y1 = self.box
        pad = int(max(30, 0.6 * max(x1 - x0, y1 - y0)))
        sx0, sy0, sx1, sy1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
        area = cv2.resize(gray[sy0:sy1, sx0:sx1], None, fx=0.5, fy=0.5)
        th, tw = self.template.shape
        if area.shape[0] < th or area.shape[1] < tw:
            return None
        res = cv2.matchTemplate(area, self.template, cv2.TM_CCOEFF_NORMED)
        _min, best, _loc, loc = cv2.minMaxLoc(res)
        if best < 0.68:  # not a clear match: stay put (a weak match is how it wandered onto your chair)
            self.misses = getattr(self, "misses", 0) + 1
            if self.misses >= 6:
                self.template = None  # lost it: stop following rather than drift
            return None
        self.misses = 0
        nx0, ny0 = sx0 + loc[0] * 2, sy0 + loc[1] * 2
        dx, dy = nx0 - x0, ny0 - y0
        if abs(dx) < 1 and abs(dy) < 1:
            return None
        self.poly = self.poly + np.array([dx, dy], np.float32)
        self.box = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
        return self.poly


def slug(name: str) -> str:
    return "".join(ch for ch in name.lower().replace(" ", "_") if ch.isalnum() or ch == "_")[:40] or "person"


class People:
    """Who Silva knows: your Silva face photos plus anyone taught with "remember this face as ..."."""

    def __init__(self, faces: FaceFinder) -> None:
        self.faces = faces
        self.known: dict[str, dict] = {}  # slug -> {"name", "embs": array, "owner": bool}
        self.learned_at: dict[str, float] = {}

    def load(self) -> None:
        self.known = {}
        PEOPLE.mkdir(parents=True, exist_ok=True)
        for file in PEOPLE.glob("*.npz"):
            try:
                data = np.load(file, allow_pickle=False)
                self.known[file.stem] = {"name": str(data["name"]), "embs": data["embs"].astype(np.float32),
                                         "owner": bool(data["owner"]) if "owner" in data else False}
            except Exception as exc:
                log(f"Skipped {file.name}: {exc}")
        self._from_silva_photos()
        log("Knows: " + (", ".join(f"{p['name']} ({len(p['embs'])})" for p in self.known.values()) or "nobody yet"))

    def _from_silva_photos(self) -> None:
        """Your Silva face photos (Settings > face). Each photo is only read once; new ones are added."""
        info_all = read_json(HOME / "users.json") or {}
        owner = info_all.get("owner_id")
        for uid, info in (info_all.get("users") or {}).items():
            key = slug(uid)
            used_file = PEOPLE / f"{key}.photos.json"
            used = set((read_json(used_file) or {}).get("used") or [])
            photos = sorted((HOME / "faces" / uid / "photos").glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
            fresh = [p for p in photos[:80] if p.name not in used]
            if not fresh:
                continue
            embs = []
            for photo in fresh:
                used.add(photo.name)
                img = cv2.imread(str(photo))
                if img is None:
                    continue
                h, w = img.shape[:2]
                pad = int(max(h, w) * 0.35)  # the photos are close crops; give the finder some room
                padded = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
                found = self.faces.detect(padded, width=320, thresh=0.45)
                if not found:
                    continue
                _box, _score, kps = max(found, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1]))
                embs.append(self.faces.embed(padded, kps))
                if len(embs) >= 40:
                    break
            write_json(used_file, {"used": sorted(used)})
            if embs:
                name = str(info.get("name") or uid)
                old = self.known.get(key, {}).get("embs")
                stack = np.stack(embs) if old is None or not len(old) else np.concatenate([old, np.stack(embs)])
                self.known[key] = {"name": name, "embs": stack[-120:].astype(np.float32), "owner": uid == owner}
                self.save(key)
                log(f"Learned {name}'s face from {len(embs)} of their Silva photos.")

    def save(self, key: str) -> None:
        person = self.known[key]
        PEOPLE.mkdir(parents=True, exist_ok=True)
        tmp = PEOPLE / f"{key}.tmp.npz"
        np.savez(tmp, name=np.array(person["name"]), embs=person["embs"], owner=np.array(bool(person.get("owner"))))
        os.replace(tmp, PEOPLE / f"{key}.npz")

    def match(self, emb: np.ndarray) -> tuple[str, str, float, bool]:
        best = ("", "", 0.0, False)
        for key, person in self.known.items():
            sims = person["embs"] @ emb
            top = np.sort(sims)[-3:]
            score = float(top.mean())
            if score > best[2]:
                best = (key, person["name"], score, bool(person.get("owner")))
        return best

    def add(self, name: str, embs: list[np.ndarray], *, owner: bool = False) -> str:
        key = slug(name)
        stack = np.stack(embs).astype(np.float32)
        if key in self.known:
            stack = np.concatenate([self.known[key]["embs"], stack])[-120:]
            owner = owner or bool(self.known[key].get("owner"))
        self.known[key] = {"name": name, "embs": stack, "owner": owner}
        self.save(key)
        return key

    def learn_more(self, key: str, emb: np.ndarray, score: float) -> None:
        """Once a minute, keep one more view of a person she's sure about (different light, angle)."""
        now = time.time()
        if key not in self.known or not (0.45 <= score <= 0.75) or now - self.learned_at.get(key, 0) < 60:
            return
        self.learned_at[key] = now
        person = self.known[key]
        person["embs"] = np.concatenate([person["embs"], emb[None, :]])[-120:]
        self.save(key)

    def forget(self, name: str) -> bool:
        key = slug(name)
        for k, person in list(self.known.items()):
            if k == key or person["name"].lower() == name.lower():
                self.known.pop(k)
                try:
                    (PEOPLE / f"{k}.npz").unlink()
                except OSError:
                    pass
                return True
        return False


# ------------------------------------------------------------------ objects (YOLO11n, ONNX)
class Yolo:
    def __init__(self, path: Path, *, pose: bool = False) -> None:
        self.s = onnx_session(path)
        self.inp = self.s.get_inputs()[0].name
        shape = self.s.get_inputs()[0].shape
        self.size = int(shape[2]) if isinstance(shape[2], int) else 320
        self.pose = pose

    def run(self, img, conf: float = 0.35):
        h, w = img.shape[:2]
        r = self.size / float(max(h, w))
        nw, nh = int(round(w * r)), int(round(h * r))
        canvas = np.full((self.size, self.size, 3), 114, dtype=np.uint8)
        top, left = (self.size - nh) // 2, (self.size - nw) // 2
        canvas[top:top + nh, left:left + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 255, (self.size, self.size), swapRB=True)
        out = self.s.run(None, {self.inp: blob})[0][0].T
        if self.pose:
            scores = out[:, 4]
            classes = np.zeros(len(out), dtype=np.int64)
        else:
            classes = out[:, 4:].argmax(axis=1)
            scores = out[np.arange(len(out)), 4 + classes]
        keep = np.where(scores >= conf)[0]
        if not len(keep):
            return []
        cx, cy, bw, bh = (out[keep, i] for i in range(4))
        boxes = np.stack([cx - bw / 2 - left, cy - bh / 2 - top, cx + bw / 2 - left, cy + bh / 2 - top], axis=-1) / r
        results = []
        for cls in set(classes[keep].tolist()):
            idx = np.where(classes[keep] == cls)[0]
            for j in nms(boxes[idx], scores[keep][idx], 0.45):
                k = idx[j]
                item = {"label": "person" if self.pose else COCO[int(cls)], "score": float(scores[keep][k]), "box": boxes[k]}
                if self.pose:
                    kp = out[keep[k], 5:].reshape(17, 3).copy()
                    kp[:, 0] = (kp[:, 0] - left) / r
                    kp[:, 1] = (kp[:, 1] - top) / r
                    item["kps"] = kp
                results.append(item)
        return results


# ------------------------------------------------------------------ hands (MediaPipe)
TIPS, PIPS = (8, 12, 16, 20), (6, 10, 14, 18)


def gesture(pts: np.ndarray) -> tuple[str, int]:
    wrist = pts[0]

    def far(a: int, b: int, ratio: float = 1.1) -> bool:
        return np.linalg.norm(pts[a] - wrist) > np.linalg.norm(pts[b] - wrist) * ratio

    fingers = [far(t, p) for t, p in zip(TIPS, PIPS)]
    thumb = np.linalg.norm(pts[4] - pts[17]) > np.linalg.norm(pts[3] - pts[17]) * 1.08
    count = sum(fingers) + int(thumb)
    if not any(fingers):
        if thumb and pts[4][1] < pts[2][1] - 0.15 * np.linalg.norm(pts[9] - wrist):
            return "thumbs up", count
        if thumb and pts[4][1] > pts[2][1] + 0.15 * np.linalg.norm(pts[9] - wrist):
            return "thumbs down", count
        return "fist", count
    if fingers == [True, False, False, False]:
        return "pointing", count
    if fingers == [True, True, False, False]:
        return "peace sign", count
    if all(fingers):
        return "open hand", count
    return f"{count} fingers", count


class Hands:
    def __init__(self, swap_sides: bool = True) -> None:
        self.kind = ""
        self.model = None
        self.last_ts = 0
        self.swap = swap_sides
        self.problem = ""
        try:
            import mediapipe as mp
        except Exception as exc:
            self.problem = f"MediaPipe isn't installed ({exc.__class__.__name__})"
            return
        self.mp = mp
        try:
            from mediapipe.tasks.python import vision as mpv
            from mediapipe.tasks.python.core.base_options import BaseOptions

            if not HAND_FILE.is_file():
                download(HAND_URL, HAND_FILE)
            if HAND_FILE.is_file():
                options = mpv.HandLandmarkerOptions(
                    base_options=BaseOptions(model_asset_path=str(HAND_FILE)),
                    running_mode=mpv.RunningMode.VIDEO, num_hands=2,
                    min_hand_detection_confidence=0.5, min_hand_presence_confidence=0.5, min_tracking_confidence=0.5)
                self.model = mpv.HandLandmarker.create_from_options(options)
                self.kind = "tasks"
                return
        except Exception as exc:
            self.problem = f"hand tracker: {exc}"
        try:
            self.model = mp.solutions.hands.Hands(static_image_mode=False, max_num_hands=2, model_complexity=0,
                                                  min_detection_confidence=0.5, min_tracking_confidence=0.5)
            self.kind = "solutions"
            self.problem = ""
        except Exception as exc:
            self.problem = self.problem or f"hand tracker: {exc}"

    def detect(self, rgb) -> list[dict]:
        if self.model is None:
            return []
        h, w = rgb.shape[:2]
        found = []
        if self.kind == "tasks":
            ts = max(self.last_ts + 1, int(time.monotonic() * 1000))
            self.last_ts = ts
            result = self.model.detect_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb), ts)
            for marks, sides in zip(result.hand_landmarks, result.handedness):
                found.append((np.array([[p.x * w, p.y * h] for p in marks], dtype=np.float32),
                              sides[0].category_name, float(sides[0].score)))
        else:
            result = self.model.process(rgb)
            for marks, sides in zip(result.multi_hand_landmarks or [], result.multi_handedness or []):
                found.append((np.array([[p.x * w, p.y * h] for p in marks.landmark], dtype=np.float32),
                              sides.classification[0].label, float(sides.classification[0].score)))
        hands = []
        for pts, side, score in found:
            if self.swap:  # MediaPipe expects a mirrored picture; a webcam's raw picture isn't
                side = "Right" if side == "Left" else "Left"
            x0, y0 = pts.min(axis=0)
            x1, y1 = pts.max(axis=0)
            pad = 0.12 * max(x1 - x0, y1 - y0)
            name, count = gesture(pts)
            hands.append({"side": side, "score": score, "box": np.array([x0 - pad, y0 - pad, x1 + pad, y1 + pad]),
                          "pts": pts, "gesture": name, "fingers": count})
        return hands


def hands_from_pose(people: list[dict], mirrored: bool = False) -> list[dict]:
    """No MediaPipe: guess each hand from the wrist and elbow that YOLO-pose found.
    (The body model names sides for a normal camera picture; a mirrored camera swaps them.)"""
    hands = []
    for person in people:
        kp = person.get("kps")
        if kp is None:
            continue
        for side, wrist, elbow in (("Right" if mirrored else "Left", 9, 7), ("Left" if mirrored else "Right", 10, 8)):
            if kp[wrist, 2] < 0.4 or kp[elbow, 2] < 0.3:
                continue
            arm = kp[wrist, :2] - kp[elbow, :2]
            center = kp[wrist, :2] + 0.3 * arm
            half = max(12.0, 0.32 * float(np.linalg.norm(arm)))
            hands.append({"side": side, "score": float(kp[wrist, 2]), "gesture": "", "fingers": -1, "pts": None,
                          "box": np.array([center[0] - half, center[1] - half, center[0] + half, center[1] + half])})
    return hands


# ------------------------------------------------------------------ clothes colour
def color_name(bgr) -> str:
    b, g, r = (int(v) for v in bgr)
    hsv = cv2.cvtColor(np.uint8([[[b, g, r]]]), cv2.COLOR_BGR2HSV)[0, 0]
    hue, sat, val = int(hsv[0]) * 2, int(hsv[1]), int(hsv[2])
    if val < 45:
        return "black"
    if sat < 40:
        return "white" if val > 190 else "light gray" if val > 130 else "gray" if val > 80 else "dark gray"
    names = ((15, "red"), (40, "orange"), (65, "yellow"), (160, "green"), (195, "teal"), (255, "blue"),
             (290, "purple"), (335, "pink"), (361, "red"))
    name = next(n for limit, n in names if hue < limit)
    if name == "orange" and val < 140:
        name = "brown"
    if val < 100 and name not in ("brown",):
        name = "dark " + name
    elif val > 210 and sat < 110:
        name = "light " + name
    return name


def shirt_color(frame, face_box) -> str:
    """The main colour just below someone's face (their top), balanced for the room's light."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = (float(v) for v in face_box)
    fw, fh = x1 - x0, y1 - y0
    ax0, ax1 = int(max(0, x0 - 0.2 * fw)), int(min(w, x1 + 0.2 * fw))
    ay0, ay1 = int(min(h, y1 + 0.35 * fh)), int(min(h, y1 + 1.6 * fh))
    if ax1 - ax0 < 8 or ay1 - ay0 < 8:
        return ""
    patch = frame[ay0:ay1, ax0:ax1].reshape(-1, 3).astype(np.float32)
    # grey-world balance from the whole picture, so pink or orange room light doesn't tint the answer
    scene = frame[::8, ::8].reshape(-1, 3).astype(np.float32).mean(axis=0) + 1.0
    balanced = np.clip(np.median(patch, axis=0) * (scene.mean() / scene), 0, 255)
    return color_name(balanced)


# ------------------------------------------------------------------ camera
def looks_like_a_still_picture(frames: list) -> bool:
    """A virtual camera with nothing behind it (like "Elgato Virtual Camera" when Camera Hub is
    closed) shows the same picture every time; a real camera always has a little noise."""
    if len(frames) < 3:
        return False
    small = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (160, 90)) for f in frames]
    change = max(float(cv2.absdiff(a, b).mean()) for a, b in zip(small, small[1:]))
    return change < 0.02


def open_camera(hint: int | None, *, only_hint: bool = False):
    order = ([hint] if hint is not None else []) + ([] if only_hint else [i for i in range(6) if i != hint])
    backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF] if sys.platform == "win32" else [cv2.CAP_ANY]
    for index in order:
        for backend in backends:
            try:
                cap = cv2.VideoCapture(index, backend)
            except Exception:
                continue
            if not cap.isOpened():
                cap.release()
                continue
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 360)
            cap.set(cv2.CAP_PROP_FPS, 15)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            frames = []
            for _ in range(14):
                ok, frame = cap.read()
                if ok and frame is not None:
                    frames.append(frame)
            frames = frames[4:]
            if not frames:
                cap.release()
                continue
            if looks_like_a_still_picture(frames):
                log(f"Camera {index} only shows a still picture (a virtual camera?), trying the next one.")
                cap.release()
                break
            if max(float(f.mean()) for f in frames) < 6:
                log(f"Camera {index} is black (an IR camera?), trying the next one.")
                cap.release()
                break
            log(f"Using camera {index} ({frames[-1].shape[1]}x{frames[-1].shape[0]}).")
            return cap, index
    return None, None


def probe_camera(cap, index: int) -> dict:
    """What this camera can do, read from the camera itself (written for Silva to learn from)."""
    props = {"zoom": cv2.CAP_PROP_ZOOM, "pan": cv2.CAP_PROP_PAN, "tilt": cv2.CAP_PROP_TILT, "focus": cv2.CAP_PROP_FOCUS,
             "autofocus": cv2.CAP_PROP_AUTOFOCUS, "exposure": cv2.CAP_PROP_EXPOSURE, "gain": cv2.CAP_PROP_GAIN,
             "brightness": cv2.CAP_PROP_BRIGHTNESS, "contrast": cv2.CAP_PROP_CONTRAST, "saturation": cv2.CAP_PROP_SATURATION,
             "white_balance": cv2.CAP_PROP_WB_TEMPERATURE, "fps": cv2.CAP_PROP_FPS}
    found = {}
    for name, prop in props.items():
        try:
            value = cap.get(prop)
            if value not in (-1, None) and not (name not in ("fps",) and value == 0 and name in ("zoom", "pan", "tilt")):
                found[name] = round(float(value), 2)
        except Exception:
            pass
    moves = {}
    for name in ("pan", "tilt", "zoom"):  # does it really move? (try a tiny step and put it back)
        prop = props[name]
        try:
            before = cap.get(prop)
            ok = cap.set(prop, before + (10 if name == "zoom" else 1))
            after = cap.get(prop)
            moves[name] = bool(ok) and after != before
            cap.set(prop, before)
        except Exception:
            moves[name] = False
    info = {"index": index, "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "settings": found, "can_move": moves, "time": time.time()}
    write_json(CAMERA_INFO, info)
    return info


def view_rect(zoom: dict, targets: dict) -> list[float]:
    """The part of the picture to show for a digital zoom: around your face / hand / what you're holding,
    or the middle, moved by any pan."""
    factor = max(1.0, min(8.0, float(zoom.get("factor", 1.0))))
    if factor <= 1.01:
        return [0.0, 0.0, 1.0, 1.0]
    cx, cy = targets.get(zoom.get("target") or "", (0.5, 0.5))
    pan = zoom.get("pan") or [0.0, 0.0]
    cx, cy = cx + float(pan[0]), cy + float(pan[1])
    half = 0.5 / factor
    cx, cy = min(max(cx, half), 1 - half), min(max(cy, half), 1 - half)
    return [round(cx - half, 4), round(cy - half, 4), round(cx + half, 4), round(cy + half, 4)]


class FileSource:
    """For testing: a picture or video file instead of the webcam."""

    def __init__(self, path: str) -> None:
        self.still = None
        if Path(path).suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp"):
            self.still = cv2.imread(path)
        self.cap = None if self.still is not None else cv2.VideoCapture(path)

    def read(self):
        if self.still is not None:
            return True, self.still.copy()
        ok, frame = self.cap.read()
        if not ok:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self.cap.read()
        return ok, frame

    def release(self) -> None:
        if self.cap is not None:
            self.cap.release()


# ------------------------------------------------------------------ expressions, face mesh, the item library
class Expressions:
    """FER+ (an open emotion model, 35 MB, ~2 ms a face): how your face looks right now."""
    NAMES = ("neutral", "happy", "surprised", "sad", "angry", "disgusted", "scared", "contempt")

    def __init__(self) -> None:
        self.s = onnx_session(EMO_FILE)
        self.inp = self.s.get_inputs()[0].name

    def read(self, frame, box) -> dict:
        h, w = frame.shape[:2]
        x0, y0, x1, y1 = (float(v) for v in box)
        side = 1.1 * max(x1 - x0, y1 - y0)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        a, b = int(max(0, cx - side / 2)), int(max(0, cy - side / 2))
        crop = frame[b:int(min(h, cy + side / 2)), a:int(min(w, cx + side / 2))]
        if crop.size == 0:
            return {}
        gray = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (64, 64), interpolation=cv2.INTER_AREA)
        out = self.s.run(None, {self.inp: gray.astype(np.float32)[None, None]})[0].reshape(-1)
        p = np.exp(out - out.max())
        p = p / p.sum()
        return {"label": self.NAMES[int(p.argmax())], "happy": round(float(p[1]), 3), "surprised": round(float(p[2]), 3),
                "unhappy": round(float(p[3] + p[4] + p[5] + p[7]), 3), "neutral": round(float(p[0]), 3)}


class FaceMesh:
    """MediaPipe's face mesh: 478 points over the face (only while the HUD is open)."""

    def __init__(self) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import vision as mpv
        from mediapipe.tasks.python.core.base_options import BaseOptions

        if not FACE_MESH_FILE.is_file():
            download(FACE_MESH_URL, FACE_MESH_FILE)
        options = mpv.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(FACE_MESH_FILE)),
                                            running_mode=mpv.RunningMode.VIDEO, num_faces=1)
        self.mp = mp
        self.model = mpv.FaceLandmarker.create_from_options(options)
        self.last_ts = 0

    def detect(self, rgb) -> list:
        ts = max(self.last_ts + 1, int(time.monotonic() * 1000))
        self.last_ts = ts
        result = self.model.detect_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb), ts)
        if not result.face_landmarks:
            return []
        return [[round(p.x, 3), round(p.y, 3)] for p in result.face_landmarks[0]]

    def close(self) -> None:
        try:
            self.model.close()
        except Exception:
            pass


class Classifier:
    """MobileNetV2 (14 MB): what a part of the picture shows, out of 1,000 everyday kinds of things, plus a
    "fingerprint" of it so the exact things you taught her can be recognised again."""

    def __init__(self) -> None:
        self.s = onnx_session(CLASSES_FILE)
        self.inp = self.s.get_inputs()[0].name
        lines = CLASS_NAMES.read_text(encoding="utf-8").splitlines() if CLASS_NAMES.exists() else []
        self.names = [ln.split(" ", 1)[-1].split(",")[0].strip() for ln in lines] or [str(i) for i in range(1000)]
        self.mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        self.std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    def fingerprint(self, crop) -> np.ndarray:
        return self.run(crop, light=False)[1]

    def run(self, crop, light: bool = True) -> tuple[list[tuple[str, float]], np.ndarray]:
        if light:
            crop = even_light(crop)
        x = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB), (224, 224), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        x = ((x - self.mean) / self.std).transpose(2, 0, 1)[None].astype(np.float32)
        out = self.s.run(None, {self.inp: x})[0].reshape(-1)
        p = np.exp(out - out.max())
        p = p / p.sum()
        top = p.argsort()[::-1][:3]
        emb = out / (np.linalg.norm(out) + 1e-9)
        return [(self.names[i], float(p[i])) for i in top], emb.astype(np.float32)


def even_light(crop):
    """Take the room's lighting out of a picture before comparing it: gray-world colour balance (a warm lamp or a
    blue screen glow stops tinting it) and local contrast evening (CLAHE), so the same thing matches in any light."""
    img = crop.astype(np.float32)
    means = img.reshape(-1, 3).mean(axis=0) + 1e-6
    img = np.clip(img * (means.mean() / means), 0, 255).astype(np.uint8)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def no_color(crop):
    """The same picture with the colour taken away (shape and texture only)."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def match_pct(score: float) -> int:
    """A fingerprint match (cosine) as a percentage you can read: 0.55 or less = 0%, 0.95 = 100%."""
    return int(round(max(0.0, min(1.0, (score - 0.55) / 0.40)) * 100))


class Taught:
    """Everything you taught her to recognise, as two fingerprints per picture (light-evened colour, and no colour),
    worked out from the saved pictures (so older ones get the light fix too). More pictures of a thing = surer matches."""

    def __init__(self) -> None:
        self.items: dict[str, tuple] = {}  # picture path -> (name, colour fp, grey fp, mtime)
        self.checked = 0.0

    def refresh(self, classifier) -> None:
        if time.monotonic() - self.checked < 5.0:
            return
        self.checked = time.monotonic()
        folder = TRAINING / "things"
        seen = set()
        for jpg in folder.glob("*/*.jpg") if folder.exists() else []:
            key = str(jpg)
            seen.add(key)
            mtime = jpg.stat().st_mtime
            if key in self.items and self.items[key][3] == mtime:
                continue
            img = cv2.imread(key)
            if img is None:
                continue
            meta = read_json(jpg.with_suffix(".json")) or {}
            name = str(meta.get("name") or jpg.parent.name.replace("_", " "))
            self.items[key] = (name, classifier.fingerprint(even_light(img)), classifier.fingerprint(no_color(img)), mtime)
        for key in [k for k in self.items if k not in seen]:
            del self.items[key]

    def match(self, classifier, crop, fc=None) -> tuple[str, float, int]:
        """(name, score, how many pictures of it she has) for the best match, or ("", 0, 0).
        fc: the light-evened fingerprint if it was already worked out (saves one run of the model)."""
        self.refresh(classifier)
        if not self.items:
            return "", 0.0, 0
        fc = classifier.fingerprint(even_light(crop)) if fc is None else fc
        fg = classifier.fingerprint(no_color(crop))
        best: dict[str, float] = {}
        count: dict[str, int] = {}
        for name, c, g, _m in self.items.values():
            score = max(float(fc @ c), 0.97 * float(fg @ g))
            best[name] = max(best.get(name, 0.0), score)
            count[name] = count.get(name, 0) + 1
        name = max(best, key=best.get)
        return name, best[name], count[name]


def taught_things() -> list[tuple[str, np.ndarray]]:
    found = []
    for path in (TRAINING / "things").glob("*/*.npy") if (TRAINING / "things").exists() else []:
        try:
            meta = read_json(path.with_suffix(".json")) or {}
            found.append((str(meta.get("name") or path.parent.name), np.load(path)))
        except Exception:
            continue
    return found


def _hist(crop) -> np.ndarray:
    hsv = cv2.cvtColor(cv2.resize(crop, (48, 48), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256]).flatten()
    return hist / (np.linalg.norm(hist) + 1e-9)


class Library:
    """Pictures of the things she sees, one folder per kind (cup, mouse, phone...). Each new-looking thing
    gets one picture; Silva works out what it is (make and model) later, while you're away, and the
    eyes then recognise that exact item again by its colours and shape."""

    def __init__(self) -> None:
        LIBRARY.mkdir(parents=True, exist_ok=True)
        self.items: dict[str, dict] = {}
        self.saved_at: dict[str, float] = {}
        self.loaded = 0.0
        self.reload()

    def reload(self) -> None:
        self.loaded = time.monotonic()
        for meta in LIBRARY.glob("*/*.meta.json"):
            data = read_json(meta)
            if not data:
                continue
            info = read_json(meta.with_name(meta.name.replace(".meta.json", ".info.json"))) or {}
            old = self.items.get(data["id"], {})
            data["hist"] = np.array(data.get("hist") or [], dtype=np.float32)
            data["name"] = info.get("name") or ""
            data["seen"] = max(int(data.get("seen", 1)), int(old.get("seen", 0)))
            self.items[data["id"]] = data

    def look(self, frame, label: str, box) -> dict | None:
        if time.monotonic() - self.loaded > 60:
            self.reload()
        h, w = frame.shape[:2]
        x0, y0, x1, y1 = (int(v) for v in box)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 - x0 < 40 or y1 - y0 < 40:
            return None
        crop = frame[y0:y1, x0:x1]
        hv = _hist(crop)
        aspect = round((x1 - x0) / float(y1 - y0), 2)
        best, score = None, 0.0
        for item in self.items.values():
            if item["label"] != label or not len(item["hist"]):
                continue
            sim = float(item["hist"] @ hv) - 0.15 * abs(float(item.get("aspect", aspect)) - aspect)
            if sim > score:
                best, score = item, sim
        if best is not None and score >= 0.9:
            best["seen"] = int(best.get("seen", 1)) + 1
            best["last"] = time.time()
            if best["seen"] % 20 == 0:
                self._save_meta(best)
            return best
        folder = LIBRARY / label.replace(" ", "_")
        if time.monotonic() - self.saved_at.get(label, -999) < 90:
            return None  # one new picture per kind every 90 seconds at most (so it stays light)
        self.saved_at[label] = time.monotonic()
        folder.mkdir(parents=True, exist_ok=True)
        item_id = f"{label.replace(' ', '_')}-{int(time.time())}"
        scale = 320.0 / max(crop.shape[:2])
        if scale < 1:
            crop = cv2.resize(crop, (int(crop.shape[1] * scale), int(crop.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(folder / f"{item_id}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
        item = {"id": item_id, "label": label, "hist": hv, "aspect": aspect, "seen": 1, "first": time.time(),
                "last": time.time(), "name": ""}
        self.items[item_id] = item
        self._save_meta(item)
        return item

    def _save_meta(self, item: dict) -> None:
        folder = LIBRARY / item["label"].replace(" ", "_")
        data = {k: v for k, v in item.items() if k not in ("hist", "name")}
        data["hist"] = [round(float(x), 4) for x in item["hist"]]
        write_json(folder / f"{item['id']}.meta.json", data)


HAND_LINKS = ((0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
              (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (0, 17), (17, 18), (18, 19), (19, 20))


def _holo_active() -> bool:
    """A hologram is showing in the HUD (holo.json, written by silva.vision.holo)."""
    try:
        return bool(json.loads((VDIR / "holo.json").read_text(encoding="utf-8")).get("active"))
    except Exception:
        return False


# ------------------------------------------------------------------ the watcher
class Eyes:
    def __init__(self, args) -> None:
        self.args = args
        cfg = load_config()
        self.rates = {
            "hands": float(cfg.get("vision_hand_fps", 6)),
            "faces": float(cfg.get("vision_face_fps", 4)),
            "objects": float(cfg.get("vision_object_fps", 2)),
        }
        self.match_at = float(cfg.get("vision_face_match", 0.40))
        self.budget_ms = float(cfg.get("vision_budget_ms", 150))  # work per second, about 1-2% of your CPU
        hint = args.camera if args.camera is not None else cfg.get("vision_camera_index", cfg.get("camera_index"))
        try:  # the camera Silva already uses (your Elgato) first
            self.camera_hint = None if hint is None or str(hint).strip() == "" else int(hint)
        except (TypeError, ValueError):
            self.camera_hint = None
        self.camera_found = False
        self.missing: dict[str, str] = {}
        self.faces = self.people = self.yolo = self.pose = None
        if ensure_face_models():
            try:
                self.faces = FaceFinder()
                self.people = People(self.faces)
                self.people.load()
            except Exception as exc:
                self.missing["faces"] = str(exc)
                log(f"Face finder failed: {exc}")
        else:
            self.missing["faces"] = "face models missing"
        if YOLO_FILE.is_file():
            try:
                self.yolo = Yolo(YOLO_FILE)
            except Exception as exc:
                self.missing["objects"] = str(exc)
                log(f"Object finder failed: {exc}")
        else:
            self.missing["objects"] = "object model missing"
        self.hands = Hands(swap_sides=bool(cfg.get("vision_swap_hands", True)))
        self.mirrored = not bool(cfg.get("vision_swap_hands", True))  # the camera sends a mirrored picture (sides already flipped)
        if self.hands.model is None:
            self.missing["hands"] = self.hands.problem or "no hand tracker"
            if POSE_FILE.is_file():
                try:
                    self.pose = Yolo(POSE_FILE, pose=True)
                    log("Hands come from the body-pose model (MediaPipe isn't available).")
                except Exception as exc:
                    log(f"Pose model failed: {exc}")
        self.expressions = self.mesh = self.body_model = None
        if EMO_FILE.is_file():
            try:
                self.expressions = Expressions()
            except Exception as exc:
                log(f"Expression reader failed: {exc}")
        try:
            self.library = Library()
        except Exception as exc:
            self.library = None
            log(f"Item library failed: {exc}")
        self.detail = False          # face mesh + body points + camera picture: only while the HUD is open
        self.detail_checked = 0.0
        self.mesh_points: list = []
        self.body_points: list = []
        self.mesh_failed = False
        self.preview_fps = float(cfg.get("hud_camera_fps", 20))
        self.turn: dict | None = None
        self.motion_cap = MotionCapture(HOME)
        self.motion_on = bool(cfg.get("motion_capture", True))
        self.classifier = None
        self.clip = None            # the bigger seeing brain (silva/vision/clip.py), once installed
        self.clip_state = "off"     # off / loading / ready / broken
        self.clip_taught: dict = {}  # word fingerprints of the names you taught her
        self.last_frame = None
        self.prev_objects: dict[str, tuple] = {}
        self.moving_objects: list[dict] = []
        self.view = [0.0, 0.0, 1.0, 1.0]
        self.full_frame = None       # the camera picture at full size (crops of small things come from this)
        self.taught = Taught()
        self.hand_guess: list[dict] = []
        self.guess_until = 0.0       # look at what's in your hands more often for a while after you ask
        self.point_since = None      # outline mode: when you started pointing at one spot
        self.focus: dict = {}        # a quick zoom in on something small, then a slow zoom back out
        self.person_box = None       # where the body was last time (the body points look closer there)
        self.zoom_checked = 0.0
        self.zoom: dict = {}
        log("Ready. " + ("Missing: " + "; ".join(f"{k}: {v}" for k, v in self.missing.items()) if self.missing else "All parts loaded."))
        self.load = Load()
        self.slow = 1.0
        self.work_ms = 0.0
        self.work_started = time.monotonic()
        self.next = {"hands": 0.0, "faces": 0.0, "objects": 0.0, "mesh": 0.0, "body": 0.0, "preview": 0.0, "guess": 0.0}
        self.tracks: list[dict] = []   # faces being followed
        self.hand_list: list[dict] = []
        self.objects: list[dict] = []
        self.pose_people: list[dict] = []
        self.seen: dict[str, dict] = {}  # background things seen lately
        self.motion = {"level": 0.0, "moving": False, "where": ""}
        self.prev_small = None
        self.enroll: dict | None = None
        self.seq = 0
        self.last_write = 0.0
        self.track_id = 0

    # -------------------------------------------------------------- the parts
    def step_motion(self, frame) -> None:
        small = cv2.cvtColor(cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        small = cv2.GaussianBlur(small, (3, 3), 0)
        if self.prev_small is not None:
            diff = cv2.absdiff(small, self.prev_small) > 18
            share = float(diff.mean())
            level = 0.7 * self.motion["level"] + 0.3 * share
            where = ""
            if share > 0.01:
                xs = np.where(diff)[1]
                center = float(xs.mean()) / 96.0
                where = "left" if center < 0.38 else "right" if center > 0.62 else "middle"
            self.motion = {"level": round(level, 4), "moving": level > 0.015, "where": where or self.motion["where"]}
        self.prev_small = small

    def step_faces(self, frame, now: float) -> None:
        found = self.faces.detect(frame)
        old = self.tracks
        tracks = []
        def gap(t, box) -> float:  # how far a face moved, in face widths
            size = max(1.0, float(box[2] - box[0]))
            return math.hypot((t["box"][0] + t["box"][2] - box[0] - box[2]) / 2, (t["box"][1] + t["box"][3] - box[1] - box[3]) / 2) / size

        for box, score, kps in found:
            best = min(old, key=lambda t: gap(t, box), default=None)
            if best is not None and gap(best, box) < 1.2:
                old.remove(best)
                track = best
                track["history"].append((now, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
                track["history"] = [h for h in track["history"] if now - h[0] < 1.5]
            else:
                self.track_id += 1
                track = {"id": self.track_id, "name": "", "key": "", "match": 0.0, "owner": False, "next_id": 0.0,
                         "history": [(now, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)]}
            track.update(box=box, score=score, kps=kps, seen=now)
            if self.people is not None and (now >= track["next_id"] or self.enroll):
                emb = self.faces.embed(frame, kps)
                track["emb"] = emb
                key, name, match, owner = self.people.match(emb)
                if match >= self.match_at:
                    track.update(name=name, key=key, match=match, owner=owner)
                    self.people.learn_more(key, emb, match)
                    track["next_id"] = now + 4.0
                else:
                    track.update(name="", key="", match=match, owner=False)
                    track["next_id"] = now + 1.0
            tracks.append(track)
        # keep a face for a moment if it blinks out (but not on top of one that's still there)
        tracks += [t for t in old if now - t["seen"] < 0.6 and all(gap(n, t["box"]) > 1.2 for n in tracks)]
        self.tracks = tracks
        watching = False
        if now - getattr(self, "_watch_checked", 0) > 1.0:
            self._watch_checked = now
            self._watching = float((read_json(WATCH) or {}).get("until", 0)) > time.time()
        watching = getattr(self, "_watching", False)
        # how the main face looks (you, if you're there): twice a second, or every look while Silva is
        # watching your reaction to something she's showing you
        if self.expressions is not None and tracks and (watching or now - getattr(self, "_expr_at", 0) >= 0.5):
            self._expr_at = now
            main = max(tracks, key=lambda t: (t["owner"], t["box"][2] - t["box"][0]))
            try:
                main["expression"] = self.expressions.read(frame, main["box"])
            except Exception as exc:
                log(f"Expression reader stopped: {exc}")
                self.expressions = None
        if self.enroll:
            self.step_enroll(now, frame)

    def step_enroll(self, now: float, frame=None) -> None:
        job = self.enroll
        live = [t for t in self.tracks if "emb" in t and now - t["seen"] < 0.3]
        if live:
            if job.get("who") == "me":
                pick = max(live, key=lambda t: (t["owner"], (t["box"][2] - t["box"][0])))
            else:
                strangers = [t for t in live if not t["owner"] and not t["name"]] or [t for t in live if not t["owner"]] or live
                where = job.get("where", "")
                if where == "left":  # left as you see it in the mirror = the right of the raw camera picture
                    pick = max(strangers, key=lambda t: t["box"][0])
                elif where == "right":
                    pick = min(strangers, key=lambda t: t["box"][0])
                else:
                    pick = max(strangers, key=lambda t: t["box"][2] - t["box"][0])
            job["embs"].append(pick["emb"])
            if frame is not None and not job.get("photo"):  # one quiet picture of them, kept with their name
                job["photo"] = True
                try:
                    folder = PEOPLE_PHOTOS / slug(job["name"])
                    folder.mkdir(parents=True, exist_ok=True)
                    stamp = time.strftime("%Y%m%d-%H%M%S")
                    x0, y0, x1, y1 = (int(v) for v in pick["box"])
                    pad = int(0.35 * (x1 - x0))
                    face = frame[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad]
                    cv2.imwrite(str(folder / f"{stamp}_face.jpg"), face, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    cv2.imwrite(str(folder / f"{stamp}_room.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    write_json(folder / f"{stamp}.json", {"name": job["name"], "relation": job.get("relation", ""),
                                                          "time": time.time(), "me": job.get("who") == "me"})
                except Exception as exc:
                    log(f"Couldn't save the picture of {job['name']}: {exc}")
        if len(job["embs"]) >= 8 or now > job["until"]:
            self.enroll = None
            if len(job["embs"]) >= 3:
                key = self.people.add(job["name"], job["embs"], owner=job.get("who") == "me")
                for t in self.tracks:
                    t["next_id"] = 0.0
                self.reply(job["id"], True, f"Got it. I'll know {job['name']} from now on.", key=key)
            else:
                self.reply(job["id"], False, "I couldn't get a clear look at a face. Look at the camera and try again.")

    def step_objects(self, frame) -> None:
        self.objects = self.yolo.run(frame, conf=0.35)
        h, w = frame.shape[:2]
        now = time.monotonic()
        moving, seen = [], {}
        for obj in self.objects:  # which things moved since the last look, and which way (people: see motion capture)
            if obj["label"] == "person":
                continue
            b = obj["box"]
            cx, cy = (b[0] + b[2]) / 2 / w, (b[1] + b[3]) / 2 / h
            key = obj["label"]
            seen[key] = (cx, cy, now)
            old = self.prev_objects.get(key)
            if old and now - old[2] < 2.0:
                dx, dy = cx - old[0], cy - old[1]
                if math.hypot(dx, dy) > 0.04:
                    # directions as you see them in the mirror view
                    way = ("left" if dx > 0 else "right") if abs(dx) > abs(dy) else ("down" if dy > 0 else "up")
                    moving.append({"label": key, "dir": way, "speed": round(math.hypot(dx, dy), 3)})
        self.prev_objects = seen
        self.moving_objects = moving
        if self.library is not None:
            h, w = frame.shape[:2]
            for obj in self.objects:
                box = obj["box"]
                if obj["label"] == "person" or (box[2] - box[0]) * (box[3] - box[1]) < 0.01 * w * h:
                    continue
                try:
                    found = self.library.look(frame, obj["label"], box)
                except Exception:
                    found = None
                if found:
                    obj["item"], obj["item_id"] = found.get("name") or "", found["id"]
        info = getattr(self, "outline_info", None)
        if info and info.get("name") and time.time() < float(info.get("until", 0)):  # the thing you named beats its guess
            h, w = frame.shape[:2]
            px = np.asarray(info["poly"]) * [w, h]
            ob = (px[:, 0].min(), px[:, 1].min(), px[:, 0].max(), px[:, 1].max())
            for obj in self.objects:
                if obj["label"] != "person" and iou(obj["box"], ob) > 0.3:
                    obj["item"] = info["name"]

    def _steady_sides(self, hands: list[dict]) -> list[dict]:
        """MediaPipe sometimes flips a hand between left and right for a frame or two; a hand in
        the same place keeps its side unless the new answer holds for three looks in a row."""
        for hand in hands:
            prev = max(self.hand_list, key=lambda p: iou(p["box"], hand["box"]), default=None)
            if prev is None or iou(prev["box"], hand["box"]) < 0.2 or prev["side"] == hand["side"]:
                hand["flips"] = 0
                continue
            hand["flips"] = prev.get("flips", 0) + 1
            if hand["flips"] < 3:
                hand["side"] = prev["side"]
            else:
                hand["flips"] = 0
        self._sides_from_body(hands)
        if len(hands) == 2 and hands[0]["side"] == hands[1]["side"]:  # two hands can't be the same side
            left_first = hands[0]["box"][0] < hands[1]["box"][0]
            if getattr(self, "mirrored", False):  # a mirrored picture: the hand on the picture's left is your left
                left_first = not left_first
            hands[0]["side"], hands[1]["side"] = ("Right", "Left") if left_first else ("Left", "Right")
        return hands

    def _sides_from_body(self, hands: list[dict]) -> None:
        """Your arms say which hand is which better than the hand finder does when you turn your hand (side on,
        back of the hand, a fist round something): each hand is matched to the nearer wrist of your body points."""
        body = getattr(self, "body_points", None) or []
        if not body or time.monotonic() - getattr(self, "body_at", 0.0) > 1.5 or not hands:
            return
        frame = self.last_frame
        if frame is None:
            return
        h, w = frame.shape[:2]
        kp = body[0]
        wrists = []
        for idx, side in ((9, "Left"), (10, "Right")):
            x, y, c = kp[idx]
            if c >= 0.45:
                if getattr(self, "mirrored", False):
                    side = "Right" if side == "Left" else "Left"
                wrists.append((side, np.array([x * w, y * h])))
        if not wrists:
            return
        for hand in hands:
            if hand.get("pts") is None:
                continue
            wrist = np.asarray(hand["pts"][0])
            size = max(20.0, float(np.ptp(hand["pts"][:, 0])) + float(np.ptp(hand["pts"][:, 1])))
            dists = sorted((float(np.linalg.norm(wrist - p)), side) for side, p in wrists)
            near, side = dists[0]
            sure = near < 0.9 * size and (len(dists) == 1 or near < 0.5 * dists[1][0])
            if sure and side != hand["side"]:
                hand["side"], hand["flips"] = side, 0

    def step_hands(self, frame) -> None:
        if self.hands.model is not None:
            try:
                self.hand_list = self._steady_sides(self.hands.detect(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            except Exception as exc:
                log(f"Hand tracker error: {exc}")
                self.hands.model = None
                self.missing["hands"] = str(exc)
        elif self.pose is not None:
            self.pose_people = self.pose.run(frame, conf=0.4)
            self.hand_list = hands_from_pose(self.pose_people, getattr(self, "mirrored", False))

    # -------------------------------------------------------------- putting it together
    def _hand_scale(self, hand: dict) -> float | None:
        """Millimetres per pixel from the width of your palm (about 80 mm across the knuckles)."""
        pts = hand.get("pts")
        if pts is None:
            return None
        palm = float(np.linalg.norm(pts[5] - pts[17]))
        return 80.0 / palm if palm > 8 else None

    def _face_scale(self) -> float | None:
        """Millimetres per pixel from the gap between the eyes (about 63 mm)."""
        faces = [t for t in self.tracks if t.get("kps") is not None]
        if not faces:
            return None
        main = max(faces, key=lambda t: (t["owner"], t["box"][2] - t["box"][0]))
        eyes = float(np.linalg.norm(np.asarray(main["kps"][0]) - np.asarray(main["kps"][1])))
        return 63.0 / eyes if eyes > 6 else None

    @staticmethod
    def _size(box, mm_per_px: float | None) -> list | None:
        if not mm_per_px:
            return None
        return [round((float(box[2]) - float(box[0])) * mm_per_px / 10.0, 1), round((float(box[3]) - float(box[1])) * mm_per_px / 10.0, 1)]

    def crop_sharp(self, small_shape, box, *, min_side: int = 160):
        """A crop of box (in the working picture's pixels) taken from the full-size camera picture, so small
        things keep their detail; tiny crops are enlarged a little for a better match."""
        h, w = small_shape[:2]
        src = self.full_frame if self.full_frame is not None else self.last_frame
        if src is None:
            return None
        fh, fw = src.shape[:2]
        sx, sy = fw / float(w), fh / float(h)
        x0, y0, x1, y1 = box
        x0, y0, x1, y1 = int(max(0, x0 * sx)), int(max(0, y0 * sy)), int(min(fw, x1 * sx)), int(min(fh, y1 * sy))
        if x1 - x0 < 24 or y1 - y0 < 24:
            return None
        crop = src[y0:y1, x0:x1]
        side = min(crop.shape[:2])
        if side < min_side:
            k = min_side / float(side)
            crop = cv2.resize(crop, (int(crop.shape[1] * k), int(crop.shape[0] * k)), interpolation=cv2.INTER_CUBIC)
        return crop

    def object_in_hand(self, frame_shape, hand: dict) -> dict | None:
        """Zoom in on your hand (the full-size camera picture) and find the THING in it, not your hand:
        your skin colour is learned from your own fingers, the background from just around your hand, and
        what's left between your fingers is the thing. -> {"box" (working pixels), "poly" (0-1), "crop"} or None."""
        pts = hand.get("pts")
        src = self.full_frame if self.full_frame is not None else self.last_frame
        if pts is None or len(pts) != 21 or src is None:
            return None
        h, w = frame_shape[:2]
        fh, fw = src.shape[:2]
        sx, sy = fw / float(w), fh / float(h)
        pts = np.asarray(pts, np.float32)
        size = float(max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1]), 10.0))
        pad = 0.45 * size
        x0, y0 = max(0, pts[:, 0].min() - pad), max(0, pts[:, 1].min() - pad)
        x1, y1 = min(w, pts[:, 0].max() + pad), min(h, pts[:, 1].max() + pad)
        if x1 - x0 < 16 or y1 - y0 < 16:
            return None
        zoom = src[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx)]  # the zoomed-in look
        if zoom.size == 0:
            return None
        k = min(1.0, 200.0 / max(zoom.shape[:2]))
        small = cv2.resize(zoom, (max(8, int(zoom.shape[1] * k)), max(8, int(zoom.shape[0] * k))), interpolation=cv2.INTER_AREA)
        zh, zw = small.shape[:2]
        kx, ky = zw / float(x1 - x0), zh / float(y1 - y0)
        local = np.stack([(pts[:, 0] - x0) * kx, (pts[:, 1] - y0) * ky], 1).astype(np.int32)
        lab = cv2.cvtColor(cv2.GaussianBlur(small, (3, 3), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
        # the hand's size whatever way it's turned (side-on, the palm edge looks thin, but wrist to knuckles doesn't)
        palm = max(float(np.linalg.norm(local[5] - local[17])), 0.8 * float(np.linalg.norm(local[0] - local[9])),
                   0.6 * float(np.linalg.norm(local[0] - local[12])), 10.0)
        # your skin: sampled along your finger bones (thin lines, so a ball in your palm isn't counted as skin)
        bones = np.zeros((zh, zw), np.uint8)
        for a, b in _BONES:
            cv2.line(bones, tuple(int(v) for v in local[a]), tuple(int(v) for v in local[b]), 255, max(1, int(palm * 0.08)))
        skin_px = lab[bones > 0]
        if len(skin_px) < 20:
            return None
        skin_mu, skin_sd = np.median(skin_px, 0), np.maximum(skin_px.std(0), [6, 3, 3])
        skin = (np.abs(lab - skin_mu) / skin_sd).max(axis=2) < 2.2
        # the area your hand covers, a bit bigger (things stick out of a hand)
        hull = cv2.convexHull(local)
        area = np.zeros((zh, zw), np.uint8)
        cv2.fillConvexPoly(area, hull, 255)
        near = cv2.dilate(area, np.ones((3, 3), np.uint8), iterations=max(1, int(palm * 0.8)))
        ring = cv2.dilate(near, np.ones((3, 3), np.uint8), iterations=max(1, int(palm * 0.2))) & ~near
        back_px = lab[ring > 0]
        mask = np.full((zh, zw), cv2.GC_BGD, np.uint8)
        mask[near > 0] = cv2.GC_PR_BGD
        cand = (near > 0) & ~skin
        if len(back_px) > 20:  # colours of what's behind your hand don't count as the thing (a quick colour table)
            q = np.clip(lab / 10.0, 0, 25.4).astype(np.int32)
            seen = np.zeros((26, 26, 26), np.uint8)
            bq = np.clip(back_px / 10.0, 0, 25.4).astype(np.int32)
            np.add.at(seen, (bq[:, 0], bq[:, 1], bq[:, 2]), 1)
            seen = cv2.dilate((seen >= 2).astype(np.uint8).reshape(26, -1), np.ones((3, 3), np.uint8)).reshape(26, 26, 26)
            seen = np.maximum(seen, np.roll(seen, 1, 0)) | np.roll(seen, -1, 0)
            cand &= seen[q[..., 0], q[..., 1], q[..., 2]] == 0
        cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        if cand.sum() < 0.02 * (area > 0).sum():
            return None  # an empty hand: nothing in it
        mask[cand] = cv2.GC_PR_FGD
        mask[(bones > 0) & skin] = cv2.GC_BGD
        try:
            cv2.grabCut(small, mask, None, np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64), 2, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            pass
        fg = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
        count, labels, stats, _c = cv2.connectedComponentsWithStats(fg)
        if count < 2:
            return None
        best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        blob = (labels == best).astype(np.uint8)
        hand_area = float((area > 0).sum()) or 1.0
        if not (0.04 * hand_area < blob.sum() < 1.6 * hand_area):
            return None
        contours, _ = cv2.findContours(blob, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(contours, key=cv2.contourArea)
        c = cv2.approxPolyDP(c, 1.5, True).reshape(-1, 2).astype(np.float32)
        poly = [[round(float(x0 + px / kx) / w, 4), round(float(y0 + py / ky) / h, 4)] for px, py in c]
        bx, by, bw, bh = cv2.boundingRect(blob)
        m = 0.12
        box = (x0 + (bx - m * bw) / kx, y0 + (by - m * bh) / ky, x0 + (bx + bw * (1 + m)) / kx, y0 + (by + bh * (1 + m)) / ky)
        box = (max(0.0, box[0]), max(0.0, box[1]), min(float(w), box[2]), min(float(h), box[3]))
        return {"box": box, "poly": poly, "crop": self.crop_sharp(frame_shape, box)}

    def hold_regions(self, w: int, h: int) -> list[tuple[str, tuple]]:
        """Where something you're holding would be: around each hand, or (no hand found) beside your face."""
        regions = []
        for hand in self.hand_list[:2]:
            hb = hand["box"]
            cx, cy = (hb[0] + hb[2]) / 2, (hb[1] + hb[3]) / 2
            half = 0.95 * max(hb[2] - hb[0], hb[3] - hb[1])
            regions.append((f"in your {str(hand['side']).lower()} hand", (cx - half, cy - half, cx + half, cy + half)))
        if not regions and self.tracks:
            fb = max(self.tracks, key=lambda t: t["box"][2] - t["box"][0])["box"]
            fw = fb[2] - fb[0]
            # beside your face, both sides (a raw camera picture: picture-left is your right; a mirrored one: your left)
            pic_left, pic_right = ("on your left", "on your right") if getattr(self, "mirrored", False) else ("on your right", "on your left")
            regions.append((f"beside your face, {pic_left}", (fb[0] - 1.6 * fw, fb[1] - 0.3 * fw, fb[0] - 0.05 * fw, fb[3] + 0.8 * fw)))
            regions.append((f"beside your face, {pic_right}", (fb[2] + 0.05 * fw, fb[1] - 0.3 * fw, fb[2] + 1.6 * fw, fb[3] + 0.8 * fw)))
        return [(n, (max(0, b[0]), max(0, b[1]), min(w, b[2]), min(h, b[3]))) for n, b in regions if b[2] - b[0] > 20 and b[3] - b[1] > 20]

    def step_hold_guess(self, frame, now: float) -> None:
        """What's in your hands, even things outside the 80 kinds the object finder knows: the part of the picture
        around each hand is compared with everything you taught her (any light) and with 1,000 everyday kinds."""
        if not CLASSES_FILE.is_file() or not (self.hand_list or now < self.guess_until):
            self.hand_guess = []
            return
        if self.classifier is None:
            self.classifier = Classifier()
        h, w = frame.shape[:2]
        guesses = []
        hands = {f"in your {str(hd['side']).lower()} hand": hd for hd in self.hand_list[:2]}
        # where your face is (remembered 3 seconds, because a hand over it hides it from the face finder)
        if not hasattr(self, "face_seen"):
            self.face_seen = []
        self.face_seen = [(t["box"], now) for t in self.tracks if now - float(t.get("seen", 0)) < 0.5] + \
                         [(b, at) for b, at in self.face_seen if now - at < 3.0]
        self.face_seen = self.face_seen[:6]
        faces = [b for b, _at in self.face_seen]
        for where, box in self.hold_regions(w, h):
            poly = []
            if where in hands:  # zoom in on the hand and look only at the thing in it (an empty hand is nothing)
                thing = self.object_in_hand(frame.shape, hands[where])
                if thing is None or thing["crop"] is None:
                    continue
                box, poly, crop = thing["box"], thing["poly"], thing["crop"]
            else:
                crop = self.crop_sharp(frame.shape, box)
            if crop is None:
                continue
            top, fc = self.classifier.run(crop)  # one run: the 1,000-kinds guess and the light-evened fingerprint
            name, score, samples = self.taught.match(self.classifier, crop, fc)
            seen = self.clip_names(crop) if poly else []   # the bigger brain looks at what's really in your hand
            if seen and seen[0][1] >= 25:
                top = [(seen[0][0], seen[0][1] / 100.0)] + list(top[1:])
            if any(overlap_of_smaller(box, fb) > 0.35 for fb in faces):
                continue  # your hand over your face: that's your face, not an orange golf ball
            guesses.append({"where": where, "box": norm_box(box, w, h), "poly": poly, "taught": name if match_pct(score) >= 72 else "",
                            "pct": match_pct(score), "samples": samples, "maybe": name,
                            "guess": top[0][0] if top else "", "guess_pct": int(round((top[0][1] if top else 0) * 100))})
        self.hand_guess = guesses

    # ---------------------------------------------------------------- outlining what you point at
    def outline_at(self, frame, cx: float, cy: float, reach: float, avoid=None) -> dict | None:
        """Find the edge of the thing around (cx, cy) in pixels: GrabCut on a small patch, then its biggest shape.
        avoid: boxes (pixels) that are NOT the thing: your face and your hands. Their middle is marked as background
        for sure, their edges as probably background, so a microphone in front of your chin still gets found."""
        best = None
        for size in (0.55, 0.85, 1.3):  # small to big: the biggest outline that doesn't run off the patch wins
            found = self._outline_cut(frame, cx, cy, reach * size, avoid)
            if found is None:
                continue
            if not found["touches"]:
                if best is None or best["touches"] or found["area"] > best["area"]:
                    best = found
            elif best is None or (best["touches"] and found["area"] < best["area"]):
                best = found
        return best

    def _outline_cut(self, frame, cx: float, cy: float, reach: float, avoid=None) -> dict | None:
        h, w = frame.shape[:2]
        reach = max(30.0, min(reach, 0.35 * max(w, h)))
        x0, y0 = int(max(0, cx - reach)), int(max(0, cy - reach))
        x1, y1 = int(min(w, cx + reach)), int(min(h, cy + reach))
        if x1 - x0 < 24 or y1 - y0 < 24:
            return None
        patch = frame[y0:y1, x0:x1]
        scale = 180.0 / max(patch.shape[:2])
        small = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else patch.copy()
        sh, sw = small.shape[:2]
        k = scale if scale < 1 else 1.0
        # the edges of the patch: background; around the spot you point at: probably the thing; between: probably not
        mask = np.full((sh, sw), cv2.GC_BGD, np.uint8)
        mask[int(sh * 0.06):int(sh * 0.94), int(sw * 0.06):int(sw * 0.94)] = cv2.GC_PR_BGD
        cv2.ellipse(mask, (int((cx - x0) * (scale if scale < 1 else 1.0)), int((cy - y0) * (scale if scale < 1 else 1.0))),
                    (int(sw * 0.3), int(sh * 0.3)), 0, 0, 360, int(cv2.GC_PR_FGD), -1)
        # the spot you point at, and everything around it that's the same colour: that's the thing for sure
        seed = (int((cx - x0) * k), int((cy - y0) * k))
        if 0 <= seed[0] < sw and 0 <= seed[1] < sh:
            lab = cv2.cvtColor(cv2.GaussianBlur(small, (5, 5), 0), cv2.COLOR_BGR2LAB)
            fill = np.zeros((sh + 2, sw + 2), np.uint8)
            cv2.floodFill(lab, fill, seed, (0, 0, 0), (10, 8, 8), (10, 8, 8), 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8))
            region = fill[1:-1, 1:-1] > 0
            if 0.004 * sw * sh < region.sum() < 0.5 * sw * sh:
                region = cv2.erode(region.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
                mask[region] = cv2.GC_FGD
        boxes = [a for a in avoid or [] if not isinstance(a, dict)]
        for shape in [a for a in avoid or [] if isinstance(a, dict)]:  # your hand, by its 21 points: never the thing
            pts = ((np.asarray(shape["pts"], np.float32) - [x0, y0]) * k).astype(np.int32)
            if len(pts) != 21:
                continue
            width = max(3, int(0.55 * float(np.linalg.norm(pts[5] - pts[9]))))
            for a, b in _BONES:
                cv2.line(mask, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), int(cv2.GC_PR_BGD), width * 2)
            for a, b in _BONES:
                cv2.line(mask, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), int(cv2.GC_BGD), width)
            cv2.fillConvexPoly(mask, cv2.convexHull(pts[[0, 1, 2, 5, 9, 13, 17]]), int(cv2.GC_BGD))
        for ax0, ay0, ax1, ay1 in boxes:
            bx0, by0 = int((ax0 - x0) * k), int((ay0 - y0) * k)
            bx1, by1 = int((ax1 - x0) * k), int((ay1 - y0) * k)
            if bx1 <= 0 or by1 <= 0 or bx0 >= sw or by0 >= sh:
                continue
            mask[max(0, by0):max(0, by1), max(0, bx0):max(0, bx1)] = cv2.GC_PR_BGD
            mx, my = int((bx1 - bx0) * 0.2), int((by1 - by0) * 0.15)
            core = (max(0, by0 + my), max(0, by1 - int((by1 - by0) * 0.3)), max(0, bx0 + mx), max(0, bx1 - mx))
            mask[core[0]:core[1], core[2]:core[3]] = cv2.GC_BGD
        if ((mask == cv2.GC_PR_FGD) | (mask == cv2.GC_FGD)).sum() < 0.03 * sw * sh:
            return None  # all of it is your face or hands: nothing else to outline there
        try:
            cv2.grabCut(small, mask, None, np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64), 3, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None
        fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        found, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not found:
            return None
        mid = (sw / 2, sh / 2)
        best = max(found, key=lambda c: cv2.contourArea(c) * (2.0 if cv2.pointPolygonTest(c, mid, False) >= 0 else 1.0))
        if cv2.contourArea(best) < 0.02 * sw * sh:
            return None
        bx, by, bw_, bh_ = cv2.boundingRect(best)
        mx_, my_ = 0.06 * sw + 3, 0.06 * sh + 3  # (the outer 6% is background for sure, so "touching" means reaching that)
        touches = bx <= mx_ or by <= my_ or bx + bw_ >= sw - mx_ or by + bh_ >= sh - my_  # leaked into the background
        area = float(cv2.contourArea(best)) / (k * k)
        sig = shape_signature(best.reshape(-1, 2))  # from the full edge, before it's simplified for drawing
        best = cv2.approxPolyDP(best, 0.006 * cv2.arcLength(best, True), True).reshape(-1, 2).astype(np.float32)
        pts = best / (scale if scale < 1 else 1.0) + np.array([x0, y0], np.float32)
        bx0, by0 = pts.min(axis=0)
        bx1, by1 = pts.max(axis=0)
        crop = self.crop_sharp(frame.shape, (bx0, by0, bx1, by1)) if getattr(self, "last_frame", None) is not None else None
        if crop is None:
            crop = frame[int(by0):int(by1), int(bx0):int(bx1)]
        return {"poly": [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in pts],
                "center": [round(float(pts[:, 0].mean()) / w, 4), round(float(pts[:, 1].mean()) / h, 4)],
                "sig": sig, "crop": crop, "box": (float(bx0), float(by0), float(bx1), float(by1)), "touches": touches, "area": area}

    def clip_ready(self) -> bool:
        """Start loading CLIP the first time it's needed (in the background); True once it can name things."""
        if self.clip_state == "ready":
            return True
        if self.clip_state != "off":
            return False
        try:
            from silva.vision import clip as clip_mod
        except Exception:
            self.clip_state = "broken"
            return False
        if not clip_mod.installed():
            return False
        self.clip_state = "loading"

        def load() -> None:
            try:
                model = clip_mod.Clip()
                if not model.self_test():
                    log("CLIP didn't pass its colour test; not using it.")
                    self.clip_state = "broken"
                    return
                model.load_names(clip_mod.everyday_names(), slow=True)
                self.clip = model
                self.clip_state = "ready"
                log(f"CLIP ready: {len(model.names)} kinds of things.")
            except Exception as exc:
                log(f"CLIP could not load: {exc}")
                self.clip_state = "broken"
        threading.Thread(target=load, name="silva-clip", daemon=True).start()
        return False

    def clip_names(self, crop, k: int = 3) -> list[tuple[str, int]]:
        """What CLIP thinks this is: [(name, percent)], your taught names included. [] if it isn't ready."""
        if crop is None or not getattr(crop, "size", 0) or not self.clip_ready():
            return []
        try:
            taught = sorted({p.parent.name.replace("_", " ") for p in (TRAINING / "things").glob("*/*.jpg")}) \
                if (TRAINING / "things").exists() else []
            missing = [n for n in taught if n not in self.clip_taught]
            if missing:
                for n, e in zip(missing, self.clip.words([f"a photo of a {n}" for n in missing])):
                    self.clip_taught[n] = e
            extra = {n: self.clip_taught[n] for n in taught}
            return [(n, int(round(p * 100))) for n, p in self.clip.best(self.clip.image(crop), k, extra)]
        except Exception as exc:
            log(f"CLIP look failed: {exc}")
            return []

    def _memory_shapes(self) -> list[tuple[str, list, list]]:
        """(name, shape numbers, unit outline) for every thing you've named while she outlined it."""
        out = []
        things = TRAINING / "things"
        for meta in things.glob("*/*.json") if things.exists() else []:
            data = read_json(meta) or {}
            if data.get("outline"):
                out.append((str(data.get("name") or meta.parent.name), data["outline"], data.get("outline_poly") or []))
        return out

    def memory_snap(self, frame, x: float, y: float) -> dict | None:
        """You pointed where a thing you named sits: find it again by how it looked when you named it (template match
        around that spot, a few sizes), and use the WHOLE outline you confirmed, moved to where it is now."""
        h, w = frame.shape[:2]
        things = TRAINING / "things"
        if not things.exists():
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        best = None
        for meta_path in things.glob("*/*.json"):
            meta = read_json(meta_path) or {}
            poly, at, box = meta.get("poly_abs"), meta.get("at"), meta.get("box_abs")
            if not poly or not at or not box or float(np.hypot(at[0] - x, at[1] - y)) > 0.25:
                continue
            img = cv2.imread(str(meta_path.with_suffix(".jpg")), cv2.IMREAD_GRAYSCALE)
            if img is None:
                continue
            bw, bh = (box[2] - box[0]) * w, (box[3] - box[1]) * h
            if bw < 12 or bh < 12:
                continue
            x0, y0 = int(max(0, (box[0] - 0.12) * w)), int(max(0, (box[1] - 0.12) * h))
            x1, y1 = int(min(w, (box[2] + 0.12) * w)), int(min(h, (box[3] + 0.12) * h))
            region = gray[y0:y1, x0:x1]
            for k in (0.9, 1.0, 1.1):
                tw, th = int(bw * k), int(bh * k)
                if tw < 10 or th < 10 or tw >= region.shape[1] or th >= region.shape[0]:
                    continue
                tpl = cv2.resize(img, (tw, th), interpolation=cv2.INTER_AREA)
                res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
                _mn, score, _ml, loc = cv2.minMaxLoc(res)
                if best is None or score > best[0]:
                    best = (score, meta, k, (x0 + loc[0]) / w, (y0 + loc[1]) / h)
        if best is None or best[0] < 0.55:
            return None
        score, meta, k, nx, ny = best
        box = meta["box_abs"]
        cx0, cy0 = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        ncx, ncy = nx + (box[2] - box[0]) * k / 2, ny + (box[3] - box[1]) * k / 2
        half_w, half_h = (box[2] - box[0]) * k / 2 + 0.06, (box[3] - box[1]) * k / 2 + 0.06
        if abs(x - ncx) > half_w or abs(y - ncy) > half_h:
            return None  # it's there, but you're pointing at something else
        poly = [[round(ncx + (px - cx0) * k, 4), round(ncy + (py - cy0) * k, 4)] for px, py in meta["poly_abs"]]
        pts = (np.asarray(poly) * [w, h]).astype(np.int32)
        bx, by, bw_, bh_ = cv2.boundingRect(pts)
        crop = self.crop_sharp(frame.shape, (bx, by, bx + bw_, by + bh_))
        found = {"poly": poly, "center": [round(ncx, 4), round(ncy, 4)], "sig": meta.get("outline") or [], "crop": crop,
                 "box": (float(bx), float(by), float(bx + bw_), float(by + bh_)), "memory": True}
        return {"found": found, "name": str(meta.get("name") or ""), "pct": int(min(99, 50 + score * 50))}

    def outline_grow(self, frame, now: float, factor: float) -> dict:
        """"That's only part of it": look wider and join it to what she had. "Too much": look tighter."""
        info = getattr(self, "outline_info", None) or {}
        if not info.get("poly"):
            return {"ok": False, "message": "Point at it first, then tell me it's only part of it."}
        h, w = frame.shape[:2]
        old = (np.asarray(info["poly"], np.float32) * [w, h]).astype(np.int32)
        bx, by, bw, bh = cv2.boundingRect(old)
        cx, cy = bx + bw / 2, by + bh / 2
        reach = max(bw, bh) * (0.9 * factor)
        found = self.outline_at(frame, cx, cy, reach, avoid=self._avoid_boxes(frame))
        if found is None:
            return {"ok": False, "message": "I couldn't find more of it. Drag the outline over it, or point closer."}
        if factor > 1:  # join the new outline to the old one
            mask = np.zeros((h, w), np.uint8)
            cv2.fillPoly(mask, [old], 255)
            cv2.fillPoly(mask, [(np.asarray(found["poly"], np.float32) * [w, h]).astype(np.int32)], 255)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            c = max(contours, key=cv2.contourArea)
            c = cv2.approxPolyDP(c, 2.0, True).reshape(-1, 2)
            found["poly"] = [[round(float(px) / w, 4), round(float(py) / h, 4)] for px, py in c]
            x, y, bw2, bh2 = cv2.boundingRect(c)
            found["center"] = [round((x + bw2 / 2) / w, 4), round((y + bh2 / 2) / h, 4)]
            found["crop"] = self.crop_sharp(frame.shape, (x, y, x + bw2, y + bh2))
            found["box"] = (float(x), float(y), float(x + bw2), float(y + bh2))
        return self._outline_result(frame, now, found, str(info.get("name") or ""), int(info.get("pct") or 0), 0, 0,
                                    str(info.get("guess") or ""), None, True)

    def _memory_places(self) -> dict[str, list]:
        """name -> where in the picture you pointed at it when you named it (0-1 centres)."""
        out: dict[str, list] = {}
        things = TRAINING / "things"
        for meta in things.glob("*/*.json") if things.exists() else []:
            data = read_json(meta) or {}
            at = data.get("at")
            if isinstance(at, list) and len(at) == 2:
                out.setdefault(str(data.get("name") or meta.parent.name), []).append((float(at[0]), float(at[1])))
        return out

    def outline_now(self, frame, now: float) -> dict:
        """Outline where you're pointing, compare its shape and its look with everything she knows, and save the
        result for the windows to draw (rings closing in, then the name and how sure she is)."""
        h, w = frame.shape[:2]
        hand = next((hd for hd in self.hand_list if hd.get("pts") is not None), None)
        if hand is None:
            return {"ok": False, "message": "Point at it with one finger so I can see where you mean."}
        pts = hand["pts"]
        tip, base = pts[8], pts[5]
        finger = float(np.linalg.norm(tip - base))
        direction = (tip - base) / (finger + 1e-6)
        far = bool(getattr(self, "outline_push", False))  # "not my hand, what I'm pointing at": start further out
        self.outline_push = False
        avoid = self._avoid_boxes(frame)
        first = None
        for push in ((1.8, 2.6, 3.6, 5.0) if far else (0.9, 1.5, 2.2, 3.2, 4.4)):
            cx, cy = tip + direction * finger * push
            if not (0 <= cx < w and 0 <= cy < h):
                break
            if float(np.min(np.linalg.norm(pts - np.array([cx, cy]), axis=1))) < finger * 0.5:
                continue  # that spot is still on your hand
            first = first or (float(cx), float(cy))
            if self.outline_at(frame, float(cx), float(cy), finger * 2.4, avoid=avoid) is not None:
                return self.outline_spot(frame, now, float(cx), float(cy), finger * 2.4)
        cx, cy = first or (tip + direction * finger * 2.2)
        return self.outline_spot(frame, now, float(cx), float(cy), finger * 2.4)

    def _avoid_boxes(self, frame) -> list:
        """Your face and your hands, in pixels: never the thing you're pointing at."""
        h, w = frame.shape[:2]
        boxes: list = [tuple(t["box"]) for t in self.tracks if now_ok(t)] if self.tracks else []
        for hd in self.hand_list:
            if hd.get("pts") is not None and len(hd["pts"]) == 21:
                boxes.append({"pts": np.asarray(hd["pts"], np.float32)})  # the hand's real shape, fingers and all
            else:
                b = hd["box"]
                boxes.append((float(b[0]), float(b[1]), float(b[2]), float(b[3])))
        return boxes

    def outline_spot(self, frame, now: float, cx: float, cy: float, reach: float, ask: bool = False) -> dict:
        """Outline the thing at (cx, cy) pixels, name it if she knows it, and start following it."""
        h, w = frame.shape[:2]
        snap = self.memory_snap(frame, cx / w, cy / h)
        if snap is not None:  # something you named that sits here: her memory of its whole outline, not a fresh guess at it
            return self._outline_result(frame, now, snap["found"], snap["name"], snap["pct"], 100, snap["pct"], "", None, ask)
        found = self.outline_at(frame, cx, cy, reach, avoid=self._avoid_boxes(frame))
        if found is None:
            return {"ok": False, "message": "I couldn't find the edge of it. Point a little closer, or put it against something plain."}
        best_shape = max(((n, shape_pct(found["sig"], sig), poly) for n, sig, poly in self._memory_shapes()),
                         key=lambda r: r[1], default=("", 0, []))
        look_name, look_pct, guess = "", 0, ""
        if self.classifier is None and CLASSES_FILE.is_file():
            self.classifier = Classifier()
        if self.classifier is not None and found["crop"] is not None and found["crop"].size:
            n, score, _count = self.taught.match(self.classifier, found["crop"])
            if n:
                look_name, look_pct = n, match_pct(score)
            guesses, emb = self.classifier.run(found["crop"])
            guess = guesses[0][0] if guesses and guesses[0][1] >= 0.3 else ""
        else:
            emb = None
        seen = self.clip_names(found["crop"]) if found.get("crop") is not None else []
        if seen:  # the bigger brain: any of ~4,800 everyday things, or something you taught her
            top, top_pct = seen[0]
            guess = top if top_pct >= 25 else guess
            if look_name and top == look_name:
                look_pct = min(100, look_pct + 15)   # both brains agree
        if look_name and look_name == best_shape[0]:
            name, pct = look_name, int((look_pct + best_shape[1]) / 2)
        elif look_pct >= 72 and look_pct >= best_shape[1]:
            name, pct = look_name, look_pct
        elif best_shape[1] >= 88:
            name, pct = best_shape[0], best_shape[1]
        else:
            name, pct = "", 0
        places = self._memory_places().get(name) if name else None
        if places:  # things you named stay where they are (a mic on its arm): somewhere else is probably something else
            far = min(float(np.hypot(found["center"][0] - x, found["center"][1] - y)) for x, y in places)
            if far > 0.18:
                pct = int(pct * 0.6)
        maybe = ""
        if name and pct < 60:  # not sure enough to say it: ask instead (and mention the guess)
            maybe, name, pct = name, "", 0
        return self._outline_result(frame, now, found, name, pct, best_shape[1] if name == best_shape[0] else 0,
                                    look_pct if name == look_name else 0, maybe or guess, emb, ask)

    def _outline_result(self, frame, now, found, name, pct, shape, look, guess, emb, ask) -> dict:
        h, w = frame.shape[:2]
        if emb is None and self.classifier is not None and found.get("crop") is not None and found["crop"].size:
            emb = self.classifier.run(found["crop"])[1]
        file = f"outline_{int(time.time() * 1000)}"
        if found["crop"] is not None and found["crop"].size and emb is not None:
            LOOKS.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(LOOKS / f"{file}.jpg"), found["crop"], [cv2.IMWRITE_JPEG_QUALITY, 90])
            np.save(LOOKS / f"{file}.npy", emb)
        c = np.asarray(found["poly"], np.float32)
        unit = ((c - c.mean(axis=0)) / (np.abs(c - c.mean(axis=0)).max() + 1e-6)).round(3).tolist()
        result = {"t": time.time(), "poly": found["poly"], "center": found["center"], "name": name, "pct": pct,
                  "shape": shape, "look": look, "guess": guess, "file": file, "sig": found["sig"], "unit": unit,
                  "until": time.time() + 10.0, "kind": "live", "ask": bool(ask), "from_memory": bool(found.get("memory")),
                  "box": [round(v, 4) for v in norm_box(found["box"], w, h)] if found.get("box") is not None else []}
        write_json(OUTLINE, result)
        self.outline_last = now
        self.outline_info = result
        self.outline_track = OutlineTrack(frame, np.asarray(found["poly"], np.float32) * [w, h])
        if ask:  # you moved the outline there yourself: she asks what it is (or checks her guess)
            say_to_silva(f"Is that your {name}? I'm {pct}% sure." if name else "What is it? Tell me and I'll remember it.")
        return {"ok": True, "message": "ok", **{k: v for k, v in result.items() if k not in ("poly", "unit", "sig")}}

    def step_outline_follow(self, frame, now: float) -> None:
        """Keep the outline on the thing while it (or the camera) moves, and take outlines you dragged or moved."""
        try:
            mtime = OUTLINE_REQUEST.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime and mtime != getattr(self, "outline_req_mtime", 0.0):
            self.outline_req_mtime = mtime
            req = read_json(OUTLINE_REQUEST) or {}
            h, w = frame.shape[:2]
            if time.time() - float(req.get("time", 0)) < 10:
                self.outline_spot(frame, now, float(req["x"]) * w, float(req["y"]) * h, float(req.get("r", 0.12)) * max(w, h), ask=True)
            return
        track = getattr(self, "outline_track", None)
        info = getattr(self, "outline_info", None)
        if track is None or info is None or time.time() > float(info.get("until", 0)):
            self.outline_track = None
            return
        if now - getattr(self, "outline_follow_at", 0.0) < 0.1:
            return
        self.outline_follow_at = now
        moved = track.step(frame)
        if moved is None:
            return
        h, w = frame.shape[:2]
        info = dict(info)
        on_disk = read_json(OUTLINE) or {}
        if on_disk.get("t") == info.get("t"):  # you may have named it since (Silva writes the name into the file)
            for key in ("name", "pct", "shape", "look", "until", "ask", "kind"):
                if key in on_disk:
                    info[key] = on_disk[key]
        elif on_disk.get("t", 0) > info.get("t", 0):
            self.outline_track = None  # a newer outline (or a memory one) took over
            return
        info["poly"] = [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in moved]
        info["center"] = [round(float(moved[:, 0].mean()) / w, 4), round(float(moved[:, 1].mean()) / h, 4)]
        self.outline_info = info
        write_json(OUTLINE, info)

    def step_outline(self, frame, now: float) -> None:
        """In outline mode: point at something and hold still for a moment, and she outlines it."""
        self.step_outline_follow(frame, now)
        if now - getattr(self, "outline_mode_checked", 0.0) > 0.5:
            self.outline_mode_checked = now
            hands_mode = (read_json(PANELS_FILE) or {}).get("hands") or {}
            self.outline_mode = any(v == "outline" for v in hands_mode.values())
        if not getattr(self, "outline_mode", False):
            return
        hand = next((hd for hd in self.hand_list if hd.get("pts") is not None and hd.get("gesture") == "pointing"), None)
        if hand is None:
            self.point_since = None
            return
        tip = hand["pts"][8]
        h, w = frame.shape[:2]
        if self.point_since is None or np.linalg.norm(tip - self.point_since[1]) > 0.03 * w:
            self.point_since = (now, tip.copy())
            return
        if now - self.point_since[0] > 0.7 and now - getattr(self, "outline_last", 0.0) > 2.5:
            self.outline_now(frame, now)
            self.point_since = (now + 4.0, tip.copy())  # one outline per point; point somewhere else for the next

    def _held_crop(self, frame, where: str = ""):
        """The clearest picture of what you're holding: around your hands (the one you named, if you did),
        or beside your face. -> (where, box, crop, held) or a message saying why not."""
        h, w = frame.shape[:2]
        regions = self.hold_regions(w, h)
        held = self.held(w, h)
        if held and not where:
            b = held[0]["box"]
            regions.insert(0, ("in your hand", (b[0] * w, b[1] * h, b[2] * w, b[3] * h)))
        if where:
            regions = [r for r in regions if where in r[0]] or regions
        if not regions:
            return "I can't see your hands or your face, so I don't know where to look."
        hands = {f"in your {str(hd['side']).lower()} hand": hd for hd in self.hand_list[:2]}
        found = []
        for label, box in regions:  # zoomed in on each hand: just the thing in it
            hand = hands.get(label) or (self.hand_list[0] if label == "in your hand" and self.hand_list else None)
            if hand is not None:
                thing = self.object_in_hand(frame.shape, hand)
                if thing is not None and thing["crop"] is not None:
                    found.append((label, thing))
        if found:
            label, thing = max(found, key=lambda f: (f[1]["box"][2] - f[1]["box"][0]) * (f[1]["box"][3] - f[1]["box"][1]))
            return label, thing["box"], thing["crop"], held
        if hands and not held:
            return "I can see your hand, but nothing in it. Hold the thing so I can see it between your fingers."
        best = None
        for label, box in regions:  # the region that looks most like a thing (the most detail)
            crop = self.crop_sharp(frame.shape, box)
            if crop is None:
                continue
            detail = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
            if best is None or detail > best[0]:
                best = (detail, label, box, crop)
        if best is None:
            return "I couldn't get a clear look. Hold it a little closer."
        return best[1], best[2], best[3], held

    def grab_held(self, frame, where: str = "", zoom_secs: float = 0.0) -> dict:
        """A picture of what you're holding, kept with her latest looks (not saved under a name yet):
        used when she looks a thing up online and shows you what she found before saving."""
        if self.classifier is None:
            if not CLASSES_FILE.is_file():
                return {"ok": False, "message": "My picture classifier isn't installed."}
            self.classifier = Classifier()
        best = self._held_crop(frame, where)
        if isinstance(best, str):
            return {"ok": False, "message": best}
        label, box, crop, _held = best
        LOOKS.mkdir(parents=True, exist_ok=True)
        file = f"held_{int(time.time() * 1000)}"
        guesses, emb = self.classifier.run(crop)
        cv2.imwrite(str(LOOKS / f"{file}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        np.save(LOOKS / f"{file}.npy", emb)
        write_json(LOOKS / f"{file}.json", {"where": label, "time": time.time()})
        h, w = frame.shape[:2]
        if float(zoom_secs) > 0:  # "zoom in on this": the mirror zooms onto it for a while
            self.focus = {"box": norm_box(box, w, h), "until": time.monotonic() + float(zoom_secs), "window": "glass"}
        names = self.clip_names(crop) if self.clip_ready() else []
        return {"ok": True, "message": "ok", "file": file, "where": label, "box": norm_box(box, w, h),
                "clip": [[n, int(p)] for n, p in names[:3]],
                "guesses": [[g, round(float(p), 3)] for g, p in (guesses or [])[:3]]}

    def save_thing(self, frame, name: str, where: str = "") -> dict:
        """You said what you're holding: keep a picture of it (light-evened fingerprints come from it) in her
        trainer, and name the matching item in her library too. Every save makes her surer next time."""
        if self.classifier is None:
            if not CLASSES_FILE.is_file():
                return {"ok": False, "message": "My picture classifier isn't installed."}
            self.classifier = Classifier()
        h, w = frame.shape[:2]
        best = self._held_crop(frame, where)
        if isinstance(best, str):
            return {"ok": False, "message": best}
        label, box, crop, held = best
        folder = TRAINING / "things" / slug(name)[:40]
        folder.mkdir(parents=True, exist_ok=True)
        stamp = str(int(time.time() * 1000))
        cv2.imwrite(str(folder / f"{stamp}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        _guesses, emb = self.classifier.run(crop)
        np.save(folder / f"{stamp}.npy", emb)
        write_json(folder / f"{stamp}.json", {"name": name, "time": time.time(), "where": label})
        self.taught.checked = 0.0
        if held and held[0].get("item_id") and self.library is not None:  # her library item gets your name too
            item = self.library.items.get(held[0]["item_id"])
            if item:
                write_json(LIBRARY / item["label"].replace(" ", "_") / f"{item['id']}.info.json", {"name": name, "by": "you"})
        n, score, count = self.taught.match(self.classifier, crop)
        self.focus = {"box": norm_box(box, w, h), "until": time.monotonic() + 2.0}
        return {"ok": True, "message": "saved", "where": label, "samples": count, "pct": match_pct(score) if n == name else 0,
                "file": f"{slug(name)[:40]}/{stamp}"}

    def update_view(self, w: int, h: int, now: float) -> None:
        """Digital zoom: the part of the picture the HUD shows (tracking still uses all of it)."""
        if now - self.zoom_checked > 0.5:
            self.zoom_checked = now
            self.zoom = read_json(ZOOM) or {}
        targets = {}
        faces = [t for t in self.tracks if now - t.get("seen", 0) < 1.0]
        if faces:
            main = max(faces, key=lambda t: (t["owner"], t["box"][2] - t["box"][0]))
            targets["face"] = ((main["box"][0] + main["box"][2]) / 2 / w, (main["box"][1] + main["box"][3]) / 2 / h)
        if self.hand_list:
            hb = self.hand_list[0]["box"]
            targets["hand"] = ((hb[0] + hb[2]) / 2 / w, (hb[1] + hb[3]) / 2 / h)
        held = self.held(w, h)
        if held:
            b = held[0]["box"]
            targets["held"] = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        goal = view_rect(self.zoom, targets)
        speed = 0.35
        if self.focus and now < self.focus.get("until", 0):  # something small: zoom in on it for a moment
            b = self.focus["box"]
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            half = min(0.5, max(0.14, 1.3 * max(b[2] - b[0], b[3] - b[1])))
            cx, cy = min(max(cx, half), 1 - half), min(max(cy, half), 1 - half)
            goal = [cx - half, cy - half, cx + half, cy + half]
        elif goal == [0.0, 0.0, 1.0, 1.0] and self.view != goal:
            speed = 0.1  # zoom back out slowly, so the picture doesn't jump
        self.view = [round(v + (g - v) * speed, 4) for v, g in zip(self.view, goal)]  # glide, don't jump

    def step_detail(self, frame, now: float, slow: float) -> None:
        """While the HUD is open: the camera picture for it, the face mesh, and body points."""
        if now >= self.next["preview"]:
            self.next["preview"] = now + slow / max(1.0, self.preview_fps)
            h0, w0 = frame.shape[:2]
            self.update_view(w0, h0, now)
            x0, y0, x1, y1 = self.view
            zoomed = self.view != [0.0, 0.0, 1.0, 1.0]
            # the full picture always; the zoomed one only for the window you zoomed (so the mirror and the visual don't both zoom)
            for target, (a0, b0, a1, b1) in ((PREVIEW, (0.0, 0.0, 1.0, 1.0)),) + (((ZOOMED, (x0, y0, x1, y1)),) if zoomed else ()):
                shown = frame[int(b0 * h0):max(int(b0 * h0) + 2, int(b1 * h0)), int(a0 * w0):max(int(a0 * w0) + 2, int(a1 * w0))]
                small = cv2.resize(shown, (640, int(640 * shown.shape[0] / max(1, shown.shape[1]))), interpolation=cv2.INTER_LINEAR)
                ok, data = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if not ok:
                    continue
                tmp = target.with_name(target.stem + ".tmp.jpg")
                tmp.write_bytes(data.tobytes())
                try:
                    os.replace(tmp, target)
                except OSError:
                    pass
        if not self.mesh_failed and now >= self.next["mesh"]:
            self.next["mesh"] = now + slow / 5.0
            try:
                if self.mesh is None:
                    self.mesh = FaceMesh()
                self.mesh_points = self.mesh.detect(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            except Exception as exc:
                self.mesh_failed = True
                log(f"Face mesh unavailable: {exc}")

    def step_body(self, frame, now: float, slow: float) -> None:
        """Body points (and motion capture). Only when someone is in view: slow while you sit still,
        quick (6 a second) while you move, so movements are caught without wasting the processor."""
        someone = bool(self.tracks) or any(o["label"] == "person" for o in self.objects) or bool(self.hand_list)
        if not someone or not POSE_FILE.is_file() or not (self.detail or self.motion_on):
            self.body_points = []
            return
        rate = 6.0 if self.motion["moving"] else (3.0 if self.detail else 1.5)
        if now < self.next["body"]:
            return
        self.next["body"] = now + slow / rate
        try:
            if self.body_model is None:
                self.body_model = self.pose or Yolo(POSE_FILE, pose=True)
            h, w = frame.shape[:2]
            people = []
            box = self.person_box
            persons = [o["box"] for o in self.objects if o["label"] == "person"]
            if persons:
                box = max(persons, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
            if box is not None and (box[2] - box[0]) < 0.8 * w:
                # look closer: run the body model on just the person (with a margin), at the camera's full detail.
                # The 17 points land several pixels more accurately than on the whole, shrunk picture.
                bw, bh = box[2] - box[0], box[3] - box[1]
                x0, y0 = max(0.0, box[0] - 0.2 * bw), max(0.0, box[1] - 0.15 * bh)
                x1, y1 = min(float(w), box[2] + 0.2 * bw), min(float(h), box[3] + 0.15 * bh)
                crop = self.crop_sharp(frame.shape, (x0, y0, x1, y1), min_side=0)
                if crop is not None:
                    kx, ky = (x1 - x0) / crop.shape[1], (y1 - y0) / crop.shape[0]
                    for p in self.body_model.run(crop, conf=0.4):
                        kp = p["kps"].copy()
                        kp[:, 0] = kp[:, 0] * kx + x0
                        kp[:, 1] = kp[:, 1] * ky + y0
                        b = p["box"]
                        people.append({"kps": kp, "box": np.array([b[0] * kx + x0, b[1] * ky + y0, b[2] * kx + x0, b[3] * ky + y0])})
            if not people:
                people = self.body_model.run(frame, conf=0.4)
            people = sorted(people, key=lambda p: -(p["box"][2] - p["box"][0]))[:3]
            self.person_box = tuple(float(v) for v in people[0]["box"]) if people else None
            # only points it's sure of (a hidden elbow guessed at 20% just jumps around)
            self.body_points = [[[round(float(x) / w, 4), round(float(y) / h, 4), round(float(c), 2)] for x, y, c in p["kps"]]
                                for p in people]
            self.body_at = time.monotonic()
        except Exception as exc:
            log(f"Body points unavailable: {exc}")
            self.body_points = []
            return
        if self.motion_on:
            hands = [{"side": hd["side"], "points": [[round(float(p[0]) / w, 4), round(float(p[1]) / h, 4)] for p in hd["pts"]]}
                     for hd in self.hand_list if hd.get("pts") is not None]
            self.motion_cap.add(time.time(), self.body_points, hands, bool(self.motion["moving"]))

    def look(self, frame, where: str) -> dict:
        """Look at one part of the picture and say what's there (for "what's behind me?", "what is this?")."""
        if self.classifier is None:
            if not CLASSES_FILE.is_file():
                return {"ok": False, "message": "My picture classifier isn't installed."}
            self.classifier = Classifier()
        h, w = frame.shape[:2]
        regions: list[tuple[str, tuple]] = []
        person = None
        bodies = [o["box"] for o in self.objects if o["label"] == "person"]
        if bodies:
            person = max(bodies, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        elif self.tracks:
            fb = max(self.tracks, key=lambda t: t["box"][2] - t["box"][0])["box"]
            fw = fb[2] - fb[0]
            person = (fb[0] - 1.2 * fw, fb[1] - 0.5 * fw, fb[2] + 1.2 * fw, h)
        if where in ("held", "this"):
            held = self.held(w, h)
            if held:
                b = held[0]["box"]
                regions.append(("in your hand", (b[0] * w, b[1] * h, b[2] * w, b[3] * h)))
            else:
                regions += self.hold_regions(w, h)  # by your hands, or beside your face
            self.guess_until = time.monotonic() + 30.0
        if where == "pointing" and self.hand_list and self.hand_list[0].get("pts") is not None:
            pts = self.hand_list[0]["pts"]
            tip, base = pts[8], pts[5]
            reach = np.linalg.norm(tip - base) * 3.0
            direction = (tip - base) / (np.linalg.norm(tip - base) + 1e-6)
            cx, cy = tip + direction * reach
            regions.append(("where you're pointing", (cx - reach, cy - reach, cx + reach, cy + reach)))
        if where.startswith("spot:"):  # "on the bottom right", "top left", "in the middle": as you see it on the visual
            v_word, h_word = (where[5:].split("-") + ["", ""])[:2]
            ys = {"top": (0.0, 0.48), "bottom": (0.52, 1.0), "middle": (0.25, 0.75)}.get(v_word, (0.0, 1.0))
            xs = {"left": (0.0, 0.45), "right": (0.55, 1.0), "middle": (0.3, 0.7)}.get(h_word, (0.0, 1.0))
            if read_json(HOME / "vision" / "hud.json") is None or (read_json(HOME / "vision" / "hud.json") or {}).get("mirror", True):
                xs = (1.0 - xs[1], 1.0 - xs[0])  # the visual is a mirror: your screen's right is the camera's left
            label = ("on the " + " ".join(x for x in (v_word, h_word) if x)).strip()
            regions.append((label, (xs[0] * w, ys[0] * h, xs[1] * w, ys[1] * h)))
        if where == "behind" and person is not None:
            px0, py0, px1, py1 = person
            # the mirror view: your left is the picture's right
            regions += [("behind you, on your right", (0, 0, max(px0, w * 0.15), h)),
                        ("behind you, on your left", (min(px1, w * 0.85), 0, w, h)),
                        ("above you", (px0, 0, px1, max(py0, h * 0.15)))]
        if not regions:
            regions.append(("in front of me", (0, 0, w, h)))
        found = []
        look_id = f"L{int(time.time() * 1000) % 100_000_000}"
        LOOKS.mkdir(parents=True, exist_ok=True)
        for i, (name, (x0, y0, x1, y1)) in enumerate(regions):
            x0, y0, x1, y1 = int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1))
            if x1 - x0 < 40 or y1 - y0 < 40:
                continue
            crop = self.crop_sharp(frame.shape, (x0, y0, x1, y1)) if where in ("held", "this") else None
            if crop is None:
                crop = frame[y0:y1, x0:x1]
            guesses, emb = self.classifier.run(crop)
            match, score, samples = self.taught.match(self.classifier, crop, emb)
            entry = {"where": name, "guesses": [[g, round(p, 3)] for g, p in guesses],
                     "taught": match if match_pct(score) >= 60 else "", "taught_score": round(score, 3), "pct": match_pct(score),
                     "maybe": match, "samples": samples, "file": f"{look_id}_{i}"}
            if where in ("held", "this") and (x1 - x0) * (y1 - y0) < 0.12 * w * h:
                self.focus = {"box": norm_box((x0, y0, x1, y1), w, h), "until": time.monotonic() + 2.5}
            cv2.imwrite(str(LOOKS / f"{look_id}_{i}.jpg"), crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
            np.save(LOOKS / f"{look_id}_{i}.npy", emb)
            write_json(LOOKS / f"{look_id}_{i}.json", {**entry, "time": time.time()})
            found.append(entry)
        for old in sorted(LOOKS.glob("*.jpg"), key=lambda p: p.stat().st_mtime)[:-60]:  # keep the latest looks only
            for ext in (".jpg", ".npy", ".json"):
                try:
                    old.with_suffix(ext).unlink()
                except OSError:
                    pass
        return {"ok": True, "look": look_id, "found": found}

    def held(self, w: int, h: int) -> list[dict]:
        held = []
        used = set()
        for hand in self.hand_list:
            hb = hand["box"]
            cx, cy = (hb[0] + hb[2]) / 2, (hb[1] + hb[3]) / 2
            half = 0.8 * max(hb[2] - hb[0], hb[3] - hb[1])
            grab = (cx - half, cy - half, cx + half, cy + half)
            best, best_score = None, 0.0
            for i, obj in enumerate(self.objects):
                if obj["label"] == "person" or obj["label"] not in HOLDABLE or i in used:
                    continue
                ob = obj["box"]
                if (ob[2] - ob[0]) * (ob[3] - ob[1]) > 0.35 * w * h:
                    continue
                score = overlap_of_smaller(grab, ob)
                if obj["score"] < 0.55 and not obj.get("item"):
                    continue  # a weak guess ("remote" for your microphone): not said or shown
                if score > 0.2 and score * obj["score"] > best_score:
                    best, best_score = i, score * obj["score"]
            if best is not None:
                used.add(best)
                obj = self.objects[best]
                scale = self._hand_scale(hand) or self._face_scale()
                held.append({"label": obj["label"], "score": round(obj["score"], 2), "box": norm_box(obj["box"], w, h),
                             "hand": hand["side"], "size_cm": self._size(obj["box"], scale),
                             "measured_with": "hand" if self._hand_scale(hand) else ("face" if scale else ""),
                             "item": obj.get("item", ""), "item_id": obj.get("item_id", "")})
        if not held:  # nothing the object finder knows, but something you taught her is in your hand
            for g in self.hand_guess:
                if g.get("taught"):
                    held.append({"label": g["taught"], "score": round(g["pct"] / 100.0, 2), "box": g["box"],
                                 "hand": g["where"].replace("in your ", "").replace(" hand", "") if "hand" in g["where"] else "",
                                 "size_cm": None, "measured_with": "", "item": g["taught"], "item_id": "", "taught": True,
                                 "pct": g["pct"]})
                    break
        return held

    def state(self, frame, now: float) -> dict:
        h, w = frame.shape[:2]
        gray_mean = float(cv2.cvtColor(cv2.resize(frame, (64, 36)), cv2.COLOR_BGR2GRAY).mean())
        held = self.held(w, h)
        held_labels = {x["label"] for x in held}
        for obj in self.objects:
            if obj["label"] != "person" and obj["label"] not in held_labels:
                self.seen[obj["label"]] = {"at": now, "box": norm_box(obj["box"], w, h), "score": round(obj["score"], 2)}
        self.seen = {k: v for k, v in self.seen.items() if now - v["at"] < 8}
        people = []
        for t in self.tracks:
            if now - t.get("color_at", 0) > 3:  # what they're wearing, looked at every few seconds
                t["color_at"], t["shirt"] = now, shirt_color(frame, t["box"])
            moving = False
            if len(t["history"]) >= 2:
                (x0, y0), (x1, y1) = t["history"][0][1:], t["history"][-1][1:]
                moving = math.hypot(x1 - x0, y1 - y0) > 0.04 * w
            people.append({"id": t["id"], "name": t["name"] or "", "known": bool(t["name"]), "owner": t["owner"],
                           "match": round(t["match"], 2), "face": norm_box(t["box"], w, h), "moving": moving,
                           "shirt": t.get("shirt", ""), "expression": t.get("expression", {})})
        body_count = sum(1 for o in self.objects if o["label"] == "person") or len(self.pose_people)
        return {
            "ok": True, "time": round(time.time(), 2), "seq": self.seq, "paused": False,
            "frame": {"w": w, "h": h},
            "people": people,
            "bodies": max(body_count, len(people)),
            "camera_mirrored": bool(getattr(self, "mirrored", False)),
            "hands": [{"side": hd["side"], "box": norm_box(hd["box"], w, h), "gesture": hd["gesture"],
                       "fingers": hd["fingers"],
                       "tips": [[round(float(p[0]) / w, 4), round(float(p[1]) / h, 4)] for p in hd["pts"][[4, 8, 12, 16, 20]]]
                       if hd.get("pts") is not None else [],
                       "points": [[round(float(p[0]) / w, 4), round(float(p[1]) / h, 4)] for p in hd["pts"]]
                       if hd.get("pts") is not None else []} for hd in self.hand_list],
            "face_mesh": self.mesh_points if self.detail else [],
            "view": self.view if self.detail else [0.0, 0.0, 1.0, 1.0],
            "view_for": (self.focus or {}).get("window") or (self.zoom or {}).get("window") or "glass",
            "motion_capture": self.motion_cap.state(),
            "moving_objects": self.moving_objects,
            "body_points": self.body_points,
            "held": held,
            "hand_guess": self.hand_guess,
            "objects": [{"label": o["label"], "score": round(o["score"], 2), "box": norm_box(o["box"], w, h),
                         "item": o.get("item", ""), "size_cm": self._size(o["box"], self._face_scale())}
                        for o in self.objects if o["label"] != "person"],
            "motion": self.motion,
            "background": {"things": sorted(self.seen), "brightness": round(gray_mean / 255.0, 3),
                           "light": "dark" if gray_mean < 45 else "dim" if gray_mean < 90 else "bright"},
            "missing": self.missing,
            "slow": round(self.slow * self.load.busy, 2),
            "slow_reason": self.load.reason,
            "learning": bool(self.enroll),
        }

    def reply(self, job_id, ok: bool, message: str, **extra) -> None:
        write_json(RESULT, {"id": job_id, "ok": ok, "message": message, "time": time.time(), **extra})

    def check_command(self) -> None:
        job = read_json(COMMAND)
        if not job:
            return
        try:
            COMMAND.unlink()
        except OSError:
            pass
        cmd = str(job.get("cmd") or "")
        if cmd == "remember":
            if self.people is None:
                self.reply(job.get("id"), False, "My face finder isn't working, so I can't learn faces yet.")
                return
            self.enroll = {"id": job.get("id"), "name": str(job.get("name") or "Friend")[:40], "who": job.get("who", ""),
                           "where": job.get("where", ""), "relation": job.get("relation", ""),
                           "embs": [], "until": time.monotonic() + 5.0}
        elif cmd == "forget":
            ok = self.people is not None and self.people.forget(str(job.get("name") or ""))
            self.reply(job.get("id"), ok, "Forgotten." if ok else "I don't know anyone by that name.")
        elif cmd == "look":
            if self.last_frame is None:
                self.reply(job.get("id"), False, "I can't see anything yet.")
            else:
                result = self.look(self.last_frame, str(job.get("where") or ""))
                self.reply(job.get("id"), result.pop("ok"), result.pop("message", ""), **result)
        elif cmd == "save_thing":
            if self.last_frame is None:
                self.reply(job.get("id"), False, "I can't see anything yet.")
            else:
                result = self.save_thing(self.last_frame, str(job.get("name") or "thing")[:60], str(job.get("where") or ""))
                self.reply(job.get("id"), result.pop("ok"), result.pop("message", ""), **result)
        elif cmd == "grab_held":
            if self.last_frame is None:
                self.reply(job.get("id"), False, "I can't see anything yet.")
            else:
                result = self.grab_held(self.last_frame, str(job.get("where") or ""), float(job.get("zoom", 0) or 0))
                self.reply(job.get("id"), result.pop("ok"), result.pop("message", ""), **result)
        elif cmd == "outline_now":
            self.outline_push = bool(job.get("push"))
            if self.last_frame is None:
                self.reply(job.get("id"), False, "I can't see anything yet.")
            else:
                result = self.outline_now(self.last_frame, time.monotonic())
                self.reply(job.get("id"), result.pop("ok"), result.pop("message", ""), **result)
        elif cmd == "flip_sides":  # you told her she had your left and right hands the wrong way round
            self.hands.swap = not self.hands.swap
            self.mirrored = not self.mirrored
            self.hand_list = []
            self.reply(job.get("id"), True, "ok", swap=self.hands.swap)
        elif cmd == "grab_motion":
            frames = self.motion_cap.snapshot(float(job.get("seconds", 3.0)))
            path = TRAINING / "pending_motion.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {"frames": frames, "label": self.motion_cap.label, "taught": self.motion_cap.match})
            self.reply(job.get("id"), bool(frames), "" if frames else "I couldn't see your body.", path=str(path))
        elif cmd == "motion":
            self.motion_on = bool(job.get("on", True))
            self.reply(job.get("id"), True, "ok")
        elif cmd == "turn":
            self.turn = {"pan": float(job.get("pan", 0)), "tilt": float(job.get("tilt", 0)), "id": job.get("id")}
        elif cmd == "outline_grow":
            if self.last_frame is None:
                self.reply(job.get("id"), False, "I can't see anything yet.")
            else:
                result = self.outline_grow(self.last_frame, time.monotonic(), float(job.get("factor", 1.8)))
                self.reply(job.get("id"), result.pop("ok"), result.pop("message", ""), **result)
        elif cmd == "clip_reload":  # the bigger vision brain was just installed
            self.clip_state, self.clip = "off", None
            self.clip_ready()
            self.reply(job.get("id"), True, "loading")
        elif cmd == "clip_status":
            self.reply(job.get("id"), True, self.clip_state, names=len(self.clip.names) if self.clip else 0)
        elif cmd == "reload":
            if self.people is not None:
                self.people.load()
            self.taught.checked = 0.0  # you renamed or took back a thing she'd saved
            self.reply(job.get("id"), True, "Reloaded.")

    def run(self) -> int:
        lower_priority()
        VDIR.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        try:
            STOP.unlink()
        except OSError:
            pass
        cap, frames_done, silva_gone_at, last_checks = None, 0, None, 0.0
        try:
            while True:
                now = time.monotonic()
                if now - last_checks >= 0.5:
                    last_checks = now
                    if STOP.exists():
                        log("Asked to stop.")
                        break
                    if not self.args.standalone:
                        if silva_alive():
                            silva_gone_at = None
                        elif silva_gone_at is None:
                            silva_gone_at = now
                        elif now - silva_gone_at > 30:
                            log("Silva closed, so I'm closing too.")
                            break
                    pause = read_json(PAUSE)
                    if pause and float(pause.get("until", 0)) > time.time():
                        if cap is not None:
                            cap.release()
                            cap = None
                            log("Gave the camera to another Silva feature.")
                        write_json(STATE, {"ok": True, "paused": True, "time": time.time(), "seq": self.seq,
                                           "paused_by": str(pause.get("by") or "")})
                        time.sleep(0.5)
                        continue
                    self.check_command()
                if cap is None:
                    if self.args.source:
                        cap = FileSource(self.args.source)
                    else:
                        # once a camera has worked, only that one is tried again (no probing every device)
                        cap, index = open_camera(self.camera_hint, only_hint=self.camera_found)
                        if cap is None:
                            write_json(STATE, {"ok": False, "paused": False, "time": time.time(), "seq": self.seq,
                                               "error": "No working camera found, or another app is using it."})
                            for _ in range(30):  # look again in 15 seconds (or sooner if asked to stop)
                                if STOP.exists():
                                    break
                                time.sleep(0.5)
                            last_checks = 0.0
                            continue
                        self.camera_hint, self.camera_found = index, True
                        probe_camera(cap, index)
                ok, frame = cap.read()
                if not ok or frame is None:
                    if not self.args.source:
                        cap.release()
                        cap = None
                        time.sleep(2)
                    continue
                if self.turn is not None:  # "turn the camera left": real pan/tilt if the camera has it
                    job, self.turn = self.turn, None
                    moved = False
                    for name, prop in (("pan", cv2.CAP_PROP_PAN), ("tilt", cv2.CAP_PROP_TILT)):
                        step = job[name]
                        if step and hasattr(cap, "get"):
                            before = cap.get(prop)
                            if cap.set(prop, before + step) and cap.get(prop) != before:
                                moved = True
                    self.reply(job["id"], moved, "Turned." if moved else "My camera can't turn by itself.")
                self.full_frame = frame
                if frame.shape[1] > 960:
                    frame = cv2.resize(frame, (640, int(frame.shape[0] * 640 / frame.shape[1])), interpolation=cv2.INTER_AREA)
                started = time.perf_counter()
                now = time.monotonic()
                slow = self.slow * self.load.factor()
                self.step_motion(frame)
                if self.faces is not None and now >= self.next["faces"]:
                    self.step_faces(frame, now)
                    self.next["faces"] = now + slow / (self.rates["faces"] * (2 if self.enroll else 1))
                if (self.hands.model is not None or self.pose is not None) and now >= self.next["hands"]:
                    self.step_hands(frame)
                    self.next["hands"] = now + slow / self.rates["hands"]
                if self.yolo is not None and now >= self.next["objects"]:
                    self.step_objects(frame)
                    self.next["objects"] = now + slow / self.rates["objects"]
                try:  # outline mode: point and hold still
                    self.step_outline(frame, now)
                except Exception as exc:
                    log(f"Outline failed: {exc}")
                if now >= self.next["guess"] and (self.detail or now < self.guess_until):
                    self.next["guess"] = now + slow / 1.0
                    try:
                        self.step_hold_guess(frame, now)
                    except Exception as exc:
                        log(f"Hand look failed: {exc}")
                        self.hand_guess = []
                if now - self.detail_checked > 2.0:
                    self.detail_checked = now
                    hud = 0
                    for pid_file in (HUD_PID, GLASS_PID):  # the visual or the glass window
                        try:
                            pid = int(pid_file.read_text(encoding="utf-8").strip())
                            if process_alive(pid):
                                hud = pid
                        except Exception:
                            pass
                    self.detail = bool(load_config().get("vision_detail", False)) or (hud > 0 and process_alive(hud))
                    # a hologram is up: follow hands faster so grabbing and turning it feels smooth
                    self.holo = self.detail and _holo_active()
                    cfg = load_config()
                    panels = (read_json(PANELS_FILE) or {}) if self.detail else {}
                    busy_hands = self.detail and (any((panels.get("hands") or {}).values()) or (panels.get("periodic") or {}).get("on")
                                                  or getattr(self, "outline_track", None) is not None)
                    # a hologram, a hand mode, or something you can swipe away is up: follow hands fast (only then)
                    self.rates["hands"] = float(cfg.get("vision_holo_hand_fps", 15) if (self.holo or busy_hands)
                                                else cfg.get("vision_hand_fps", 6))
                if self.detail:
                    self.step_detail(frame, now, slow)
                self.step_body(frame, now, slow)
                self.last_frame = frame
                self.work_ms += (time.perf_counter() - started) * 1000
                if now - self.last_write >= (0.06 if getattr(self, "holo", False) else 0.12):
                    self.last_write = now
                    self.seq += 1
                    write_json(STATE, self.state(frame, time.time()))
                if now - self.work_started >= 3.0:  # keep the work under budget
                    per_second = self.work_ms / (now - self.work_started)
                    if per_second > self.budget_ms * (1.6 if getattr(self, "holo", False) else 1.0):
                        self.slow = min(4.0, self.slow * 1.25)
                    elif per_second < 0.6 * self.budget_ms:
                        self.slow = max(1.0, self.slow / 1.15)
                    self.work_ms, self.work_started = 0.0, now
                frames_done += 1
                if self.args.frames and frames_done >= self.args.frames:
                    break
                if self.args.source:
                    time.sleep(1 / 15)
        finally:
            if cap is not None:
                cap.release()
            if self.mesh is not None:
                self.mesh.close()
            try:
                if self.hands.model is not None and hasattr(self.hands.model, "close"):
                    self.hands.model.close()
            except Exception:
                pass
            if not self.args.frames:  # (a test run leaves its last picture of the world behind)
                write_json(STATE, {"ok": False, "paused": False, "time": time.time(), "seq": self.seq, "error": "Eyes are off."})
            try:
                if PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    PID_FILE.unlink()
            except OSError:
                pass
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Silva's eyes")
    parser.add_argument("--camera", type=int, default=None)
    parser.add_argument("--source", default="", help="picture or video file instead of the webcam (testing)")
    parser.add_argument("--frames", type=int, default=0, help="stop after this many frames (testing)")
    parser.add_argument("--standalone", action="store_true", help="keep running even when Silva isn't")
    args = parser.parse_args(argv)
    try:
        return Eyes(args).run()
    except Exception as exc:
        log(f"Stopped by an error: {exc!r}")
        raise


if __name__ == "__main__":
    sys.exit(main())
