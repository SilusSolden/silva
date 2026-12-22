"""Orbit camera and floor picking for the 3D planner canvas."""

from __future__ import annotations

import math
from dataclasses import dataclass

FOV = math.radians(50.0)
NEAR = 0.2


EYE_HEIGHT = 1.65
WALK_RADIUS = 0.2


@dataclass
class Camera:
    yaw: float = 0.7
    pitch: float = 0.58
    distance: float = 16.0
    tx: float = 0.0
    tz: float = 0.0
    walking: bool = False
    eye_y: float = EYE_HEIGHT
    look_pitch: float = 0.0
    floor_y: float = 0.0


def clamp_camera(cam: Camera) -> None:
    if cam.walking:
        cam.look_pitch = max(-1.15, min(1.15, float(cam.look_pitch)))
        cam.eye_y = max(0.4, min(3.2, float(cam.eye_y)))
        return
    cam.pitch = max(0.14, min(1.32, float(cam.pitch)))
    cam.distance = max(4.0, min(90.0, float(cam.distance)))


def _sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: tuple[float, float, float], s: float) -> tuple[float, float, float]:
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(_dot(a, a)) or 1.0
    return _scale(a, 1.0 / length)


def eye_point(cam: Camera) -> tuple[float, float, float]:
    if cam.walking:
        # The lens sits in the eyes, at the front of the head, not in a picture of the body.
        return (
            cam.tx + math.sin(cam.yaw) * 0.08,
            cam.eye_y,
            cam.tz + math.cos(cam.yaw) * 0.08,
        )
    cp = math.cos(cam.pitch)
    return (
        cam.tx + math.sin(cam.yaw) * cp * cam.distance,
        math.sin(cam.pitch) * cam.distance,
        cam.tz + math.cos(cam.yaw) * cp * cam.distance,
    )


def camera_basis(cam: Camera) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    eye = eye_point(cam)
    if cam.walking:
        forward = _norm(
            (
                math.sin(cam.yaw) * math.cos(cam.look_pitch),
                math.sin(cam.look_pitch),
                math.cos(cam.yaw) * math.cos(cam.look_pitch),
            )
        )
    else:
        target = (cam.tx, 0.0, cam.tz)
        forward = _norm(_sub(target, eye))
    world_up = (0.0, 1.0, 0.0)
    right = _norm(_cross(forward, world_up))
    if abs(right[0]) + abs(right[1]) + abs(right[2]) < 1e-6:
        right = (1.0, 0.0, 0.0)
    up = _norm(_cross(right, forward))
    return eye, forward, right, up


def project(
    point: tuple[float, float, float],
    cam: Camera,
    width: int,
    height: int,
) -> tuple[float, float, float] | None:
    eye, forward, right, up = camera_basis(cam)
    rel = _sub(point, eye)
    x = _dot(rel, right)
    y = _dot(rel, up)
    z = _dot(rel, forward)
    if z < NEAR:
        return None
    aspect = max(width, 1) / max(height, 1)
    tan_fov = math.tan(FOV / 2.0)
    px = (x / (z * tan_fov * aspect) + 1.0) * 0.5 * width
    py = (1.0 - y / (z * tan_fov)) * 0.5 * height
    return (px, py, z)


def aim_ray(
    mx: float,
    my: float,
    cam: Camera,
    width: int,
    height: int,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Ray from the eyes through one screen point. Walk mode uses the crosshair."""
    eye, forward, right, up = camera_basis(cam)
    aspect = max(width, 1) / max(height, 1)
    tan_fov = math.tan(FOV / 2.0)
    ndc_x = (mx / max(width, 1)) * 2.0 - 1.0
    ndc_y = 1.0 - (my / max(height, 1)) * 2.0
    direction = _norm(
        _add(
            _add(forward, _scale(right, ndc_x * tan_fov * aspect)),
            _scale(up, ndc_y * tan_fov),
        )
    )
    return eye, direction


def ray_box_distance(
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    bounds: tuple[float, float, float, float, float, float],
) -> float | None:
    """Distance along the ray to an axis-aligned box, or None when it misses."""
    tmin = 0.0
    tmax = 1e6
    for axis in range(3):
        start = origin[axis]
        step = direction[axis]
        low = bounds[axis]
        high = bounds[axis + 3]
        if abs(step) < 1e-8:
            if start < low or start > high:
                return None
            continue
        inv = 1.0 / step
        near = (low - start) * inv
        far = (high - start) * inv
        if near > far:
            near, far = far, near
        tmin = max(tmin, near)
        tmax = min(tmax, far)
        if tmin > tmax:
            return None
    if tmax < 0:
        return None
    return tmin if tmin >= 0 else tmax


def unproject_floor(
    mx: float,
    my: float,
    cam: Camera,
    width: int,
    height: int,
) -> tuple[float, float] | None:
    eye, forward, right, up = camera_basis(cam)
    aspect = max(width, 1) / max(height, 1)
    tan_fov = math.tan(FOV / 2.0)
    ndc_x = (mx / max(width, 1)) * 2.0 - 1.0
    ndc_y = 1.0 - (my / max(height, 1)) * 2.0
    direction = _norm(
        _add(
            _add(forward, _scale(right, ndc_x * tan_fov * aspect)),
            _scale(up, ndc_y * tan_fov),
        )
    )
    if abs(direction[1]) < 1e-6:
        return None
    t = -eye[1] / direction[1]
    if t < 0:
        return None
    hit = _add(eye, _scale(direction, t))
    return (hit[0], hit[2])


def _point_segment_distance(x: float, z: float, wall: dict) -> float:
    x1 = float(wall.get("x1", 0.0))
    z1 = float(wall.get("z1", 0.0))
    x2 = float(wall.get("x2", 0.0))
    z2 = float(wall.get("z2", 0.0))
    dx = x2 - x1
    dz = z2 - z1
    length_sq = dx * dx + dz * dz
    if length_sq <= 1e-8:
        return math.hypot(x - x1, z - z1)
    t = max(0.0, min(1.0, ((x - x1) * dx + (z - z1) * dz) / length_sq))
    return math.hypot(x - (x1 + dx * t), z - (z1 + dz * t))


def walk_blocked(
    x: float,
    z: float,
    walls: list | None,
    radius: float = WALK_RADIUS,
    openings: list | None = None,
) -> bool:
    for wall in walls or []:
        pad = radius + float(wall.get("thickness") or 0.12) * 0.5
        if _point_segment_distance(x, z, wall) >= pad:
            continue
        if _inside_opening(x, z, openings):
            continue
        return True
    return False


def _inside_opening(x: float, z: float, openings: list | None) -> bool:
    for door in openings or []:
        if float(door.get("open") or 0) < 0.5:
            continue
        if math.hypot(x - float(door.get("x") or 0), z - float(door.get("z") or 0)) <= float(door.get("gap") or 0.55):
            return True
    return False


WALK_SPEED = 1.7
WALK_FAST = 3.2


def walk_hold(
    cam: Camera,
    forward: float,
    strafe: float,
    dt: float,
    walls: list | None = None,
    openings: list | None = None,
    *,
    fast: bool = False,
) -> bool:
    """Move a short distance for this slice of time so holding a key glides."""
    step = max(0.0, min(float(dt), 0.05)) * (WALK_FAST if fast else WALK_SPEED)
    length = math.hypot(forward, strafe)
    if step <= 0 or length <= 0:
        return False
    before = (cam.tx, cam.tz)
    walk_step(cam, forward / length * step, strafe / length * step, walls, openings=openings)
    return (cam.tx, cam.tz) != before


def walk_step(
    cam: Camera,
    forward: float,
    strafe: float,
    walls: list | None = None,
    openings: list | None = None,
) -> None:
    """Move on the floor. Yaw 0 faces +Z. Walls stop the step."""
    dx = math.sin(cam.yaw) * forward - math.cos(cam.yaw) * strafe
    dz = math.cos(cam.yaw) * forward + math.sin(cam.yaw) * strafe
    nx = cam.tx + dx
    nz = cam.tz + dz
    mid_x = cam.tx + dx * 0.5
    mid_z = cam.tz + dz * 0.5
    if not walk_blocked(nx, nz, walls, openings=openings) and not walk_blocked(mid_x, mid_z, walls, openings=openings):
        cam.tx, cam.tz = nx, nz
        return
    if not walk_blocked(nx, cam.tz, walls, openings=openings) and not walk_blocked(
        (cam.tx + nx) * 0.5, cam.tz, walls, openings=openings
    ):
        cam.tx = nx
        return
    if not walk_blocked(cam.tx, nz, walls, openings=openings) and not walk_blocked(
        cam.tx, (cam.tz + nz) * 0.5, walls, openings=openings
    ):
        cam.tz = nz


def walk_to(cam: Camera, x: float, z: float, walls: list | None = None) -> bool:
    """Stand on a picked floor spot. A spot inside a wall is refused."""
    if walk_blocked(x, z, walls):
        return False
    cam.tx = float(x)
    cam.tz = float(z)
    cam.walking = True
    return True


def snap(value: float, step: float = 0.25) -> float:
    if step <= 0:
        return value
    return round(value / step) * step
