"""Motion capture for Silva's eyes: body points (head, shoulders, elbows, wrists, hips, knees, ankles/feet)
and both hands (21 points each), followed over time.

  - It records by itself when you start moving and stops when you're still again: each recording is a
    "clip" saved in ~/.silva/vision/motion/clips (the points and their times, a few KB each).
  - It names what you're doing: built-in moves (waving, raising a hand, hands up, clapping, jumping,
    squatting, walking, moving around), plus any move you've taught her ("I'm doing jumping jacks").
  - Taught moves live in ~/.silva/vision/training/motions/<name>/ and are matched by comparing the shape of
    the movement, so it works wherever you stand and however big you are on camera.
Feet: the body model sees the ankles (where your feet are). Toes need a fuller model; ankles are enough
to tell walking, jumping and squatting.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections import deque
from pathlib import Path

import numpy as np

NOSE, L_SH, R_SH, L_EL, R_EL, L_WR, R_WR, L_HIP, R_HIP, L_KN, R_KN, L_AN, R_AN = 0, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16
JOINTS = (0, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)  # the points used to compare moves
BODY_NAMES = {0: "head", 5: "left shoulder", 6: "right shoulder", 7: "left elbow", 8: "right elbow", 9: "left wrist",
              10: "right wrist", 11: "left hip", 12: "right hip", 13: "left knee", 14: "right knee", 15: "left foot",
              16: "right foot"}


def _norm_pose(kps: np.ndarray, anchor: tuple | None = None) -> np.ndarray | None:
    """Body points moved so the middle of the hips (or shoulders) is 0,0 and the shoulders are 1 wide.
    An extra last point is where the body itself is (so jumping and walking show up too), measured from
    `anchor` (the body's place in the first look) in shoulder widths."""
    ok = kps[:, 2] > 0.3
    if not (ok[L_SH] and ok[R_SH]):
        return None
    shoulders = float(np.linalg.norm(kps[L_SH, :2] - kps[R_SH, :2]))
    if shoulders < 1e-3:
        return None
    center = (kps[L_HIP, :2] + kps[R_HIP, :2]) / 2 if ok[L_HIP] and ok[R_HIP] else (kps[L_SH, :2] + kps[R_SH, :2]) / 2
    pts = (kps[:, :2] - center) / shoulders
    pts[~ok] = np.nan
    where = (center - np.asarray(anchor if anchor is not None else center)) / shoulders
    return np.vstack([pts, where[None, :]])


def _poses(frames: list[dict]) -> tuple[list[float], list[np.ndarray]]:
    times, poses, anchor = [], [], None
    for f in frames:
        if not f.get("body"):
            continue
        kps = np.asarray(f["body"][0], dtype=np.float32)
        if anchor is None and kps[L_SH, 2] > 0.3 and kps[R_SH, 2] > 0.3:
            ok = kps[:, 2] > 0.3
            anchor = tuple(((kps[L_HIP, :2] + kps[R_HIP, :2]) / 2) if ok[L_HIP] and ok[R_HIP] else ((kps[L_SH, :2] + kps[R_SH, :2]) / 2))
        pose = _norm_pose(kps, anchor)
        if pose is not None:
            times.append(float(f["t"]))
            poses.append(pose)
    return times, poses


def _resample(times: list[float], poses: list[np.ndarray], n: int = 16) -> np.ndarray:
    arr = np.stack(poses)  # frames x 17 x 2
    # fill gaps with the last seen value (then the next), joint by joint
    for j in range(arr.shape[1]):
        for k in range(2):
            col = arr[:, j, k]
            good = ~np.isnan(col)
            if not good.any():
                arr[:, j, k] = 0.0
                continue
            idx = np.where(good, np.arange(len(col)), 0)
            np.maximum.accumulate(idx, out=idx)
            col = col[idx]
            first = np.argmax(good)
            col[:first] = col[first]
            arr[:, j, k] = col
    t = np.asarray(times) - times[0]
    span = t[-1] if t[-1] > 0 else 1.0
    grid = np.linspace(0, span, n)
    out = np.empty((n, arr.shape[1], 2), dtype=np.float32)
    for j in range(arr.shape[1]):
        for k in range(2):
            out[:, j, k] = np.interp(grid, t, arr[:, j, k])
    return out


WHERE = 17  # index of the extra "where the body is" point


def features(frames: list[dict]) -> np.ndarray | None:
    """One vector for a move: how each joint (and the whole body) travels over time. None when there's
    hardly any movement (a still body isn't a move)."""
    times, poses = _poses(frames)
    if len(poses) < 4:
        return None
    seq = _resample(times, poses)[:, list(JOINTS) + [WHERE], :]
    dyn = (seq - seq.mean(axis=0)).reshape(seq.shape[0], -1)
    energy = float(np.linalg.norm(dyn))
    if energy < 0.4:
        return None
    shape = (dyn / energy).astype(np.float32)  # 16 moments x joints
    profile = dyn.std(axis=0)  # which parts move, and how much (doesn't care about timing or speed)
    profile = (profile / (np.linalg.norm(profile) + 1e-9)).astype(np.float32)
    return np.vstack([shape, profile[None, :]])


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """How alike two moves are: which body parts move and how much (most of the score), and the shape of
    the movement whatever point in the move each one started (best of every time shift)."""
    shape = max(float(np.sum(a[:-1] * np.roll(b[:-1], k, axis=0))) for k in range(a.shape[0] - 1))
    profile = float(a[-1] @ b[-1])
    return 0.35 * shape + 0.65 * profile


def builtin_label(frames: list[dict]) -> str:
    """Moves she knows without being taught."""
    _times, poses = _poses(frames)
    if len(poses) < 3:
        return ""
    arr = np.stack(poses)

    def series(j: int, k: int) -> np.ndarray:
        col = arr[:, j, k]
        return col[~np.isnan(col)]

    def turns(values: np.ndarray) -> int:
        d = np.diff(values)
        d = d[np.abs(d) > 0.05]
        return int(np.sum(np.diff(np.sign(d)) != 0)) if len(d) > 1 else 0

    up = {}
    for side, wr, sh in (("left", L_WR, L_SH), ("right", R_WR, R_SH)):
        wy, sy = series(wr, 1), series(sh, 1)
        up[side] = len(wy) and len(sy) and float(np.median(wy)) < float(np.median(sy)) - 0.3
    for side, wr in (("left", L_WR), ("right", R_WR)):
        wx = series(wr, 0)
        if up[side] and len(wx) >= 4 and float(np.ptp(wx)) > 0.35 and turns(wx) >= 2:
            return f"waving your {side} hand"
    lw, rw = arr[:, L_WR, :], arr[:, R_WR, :]
    gap = np.linalg.norm(lw - rw, axis=1)
    gap = gap[~np.isnan(gap)]
    if len(gap) >= 4 and float(gap.min()) < 0.3 and float(gap.max()) > 0.8 and turns(gap) >= 2:
        return "clapping"
    if up["left"] and up["right"]:
        return "holding both hands up"
    if up["left"] or up["right"]:
        return f"raising your {'left' if up['left'] else 'right'} hand"
    body_y, body_x = series(WHERE, 1), series(WHERE, 0)
    if len(body_y) >= 4 and float(np.ptp(body_y)) > 0.35 and turns(body_y) >= 2:
        return "jumping"
    hips, knees = series(L_HIP, 1), series(L_KN, 1)
    if len(hips) and len(knees) and float(np.median(knees)) - float(np.median(hips)) < 0.25:
        return "squatting"
    la, ra = series(L_AN, 1), series(R_AN, 1)
    n = min(len(la), len(ra))
    if n >= 4 and turns(la[:n] - ra[:n]) >= 2 and float(np.ptp(la[:n] - ra[:n])) > 0.15:
        return "walking"
    if len(body_x) >= 3 and float(np.ptp(body_x)) > 1.0:
        return "moving " + ("left" if body_x[-1] > body_x[0] else "right")  # as you see it in the mirror
    return ""


class MotionCapture:
    def __init__(self, home: Path) -> None:
        self.clips_dir = home / "vision" / "motion" / "clips"
        self.taught_dir = home / "vision" / "training" / "motions"
        self.window: deque = deque()
        self.recording: list[dict] | None = None
        self.moving_since = 0.0
        self.still_since = 0.0
        self.label = ""
        self.match = ""
        self.match_score = 0.0
        self.last_label_at = 0.0
        self.taught: list[tuple[str, np.ndarray]] = []
        self.taught_count = -1

    def _reload_taught(self) -> None:
        files = list(self.taught_dir.glob("*/*.json")) if self.taught_dir.exists() else []
        if len(files) == self.taught_count:
            return
        self.taught_count = len(files)
        taught = []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                vec = features(data.get("frames") or [])
                if vec is not None:
                    taught.append((str(data.get("name") or path.parent.name), vec))
            except Exception:
                continue
        self.taught = taught

    def add(self, now: float, bodies: list, hands: list, moving: bool) -> None:
        """One look: body points (normalised 0..1, with confidence) and hand points."""
        frame = {"t": round(now, 3), "body": bodies[:1], "hands": hands}
        self.window.append(frame)
        while self.window and now - self.window[0]["t"] > 8.0:
            self.window.popleft()
        if moving and bodies:
            self.still_since = 0.0
            self.moving_since = self.moving_since or now
            if self.recording is None and now - self.moving_since > 0.8:
                self.recording = [f for f in self.window if now - f["t"] <= 1.2]  # keep the start of the move
            elif self.recording is not None:
                self.recording.append(frame)
        else:
            self.moving_since = 0.0
            if self.recording is not None:
                self.recording.append(frame)
                self.still_since = self.still_since or now
                if now - self.still_since > 1.5:
                    self._save(self.recording)
                    self.recording = None
        if now - self.last_label_at > 0.8:
            self.last_label_at = now
            self._name(now)

    def _save(self, frames: list[dict]) -> None:
        if len(frames) < 6:
            return
        try:
            self.clips_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            data = {"time": time.time(), "label": self.match or self.label, "frames": frames}
            path = self.clips_dir / f"{stamp}.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def _name(self, now: float) -> None:
        recent = [f for f in self.window if now - f["t"] <= 2.5]
        self.label = builtin_label(recent)
        self._reload_taught()
        self.match, self.match_score = "", 0.0
        vec = features(recent) if self.taught else None
        if vec is not None:
            best = max(((name, similarity(vec, ref)) for name, ref in self.taught), key=lambda x: x[1])
            if best[1] >= 0.7:
                self.match, self.match_score = best

    def snapshot(self, seconds: float = 3.0) -> list[dict]:
        if not self.window:
            return []
        end = self.window[-1]["t"]
        return [f for f in self.window if end - f["t"] <= seconds]

    def state(self) -> dict:
        return {"label": self.label, "taught": self.match, "score": round(self.match_score, 2),
                "recording": self.recording is not None}


def teach(home: Path, name: str, frames: list[dict]) -> bool:
    """Save a move you named (needs a few seconds with your body in view)."""
    if features(frames) is None:
        return False
    folder = home / "vision" / "training" / "motions" / "".join(c if c.isalnum() else "_" for c in name.lower())[:40]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{int(time.time())}.json").write_text(json.dumps({"name": name, "frames": frames, "time": time.time()}),
                                                     encoding="utf-8")
    return True


def describe_joint_speeds(frames: list[dict]) -> str:
    """Which body parts moved most (for "what part of me moved?")."""
    _times, poses = _poses(frames)
    if len(poses) < 3:
        return ""
    arr = np.stack(poses)
    travel = {}
    for j, name in BODY_NAMES.items():
        steps = np.linalg.norm(np.diff(arr[:, j, :], axis=0), axis=1)
        steps = steps[~np.isnan(steps)]
        if len(steps):
            travel[name] = float(steps.sum())
    top = sorted(travel.items(), key=lambda kv: -kv[1])[:3]
    return ", ".join(name for name, amount in top if amount > 0.3 and not math.isnan(amount))
