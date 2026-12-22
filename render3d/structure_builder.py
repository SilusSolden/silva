"""Low-poly meshes. Each wall and furnishing is its own mesh of float32 boxes."""

from __future__ import annotations

import numpy as np

from render3d.geology_engine import DEFAULT_DEPTHS, LAYERS


def box_mesh(center, size, color, kind: str) -> dict:
    """One beam, wall, or footing as 12 triangles."""
    cx, cy, cz = (np.float32(value) for value in center)
    sx, sy, sz = (np.float32(value) * np.float32(0.5) for value in size)
    corners = np.array(
        [
            [cx - sx, cy - sy, cz - sz],
            [cx + sx, cy - sy, cz - sz],
            [cx + sx, cy + sy, cz - sz],
            [cx - sx, cy + sy, cz - sz],
            [cx - sx, cy - sy, cz + sz],
            [cx + sx, cy - sy, cz + sz],
            [cx + sx, cy + sy, cz + sz],
            [cx - sx, cy + sy, cz + sz],
        ],
        dtype=np.float32,
    )
    faces = np.array(
        [
            [0, 1, 2], [0, 2, 3],
            [4, 6, 5], [4, 7, 6],
            [0, 4, 5], [0, 5, 1],
            [3, 2, 6], [3, 6, 7],
            [1, 5, 6], [1, 6, 2],
            [0, 3, 7], [0, 7, 4],
        ],
        dtype=np.int32,
    )
    return {
        "kind": kind,
        "center": [float(cx), float(cy), float(cz)],
        "size": [float(value) for value in size],
        "color": [float(channel) for channel in color],
        "positions": corners.reshape(-1).tolist(),
        "indices": faces.reshape(-1).tolist(),
    }


def _shade(color, amount: float) -> tuple:
    return tuple(max(0.0, min(1.0, channel + amount)) for channel in color)


def _part(center, size, color, role: str) -> dict:
    mesh = box_mesh(center, size, color, role)
    mesh["role"] = role
    return mesh


def _group(kind: str, name: str, parts: list) -> dict:
    mesh = {
        "kind": kind,
        "name": name,
        "center": list(parts[0]["center"]),
        "size": list(parts[0]["size"]),
        "color": list(parts[0]["color"]),
        "positions": list(parts[0]["positions"]),
        "indices": list(parts[0]["indices"]),
        "parts": parts,
    }
    return mesh


def detail_pad(center, size, color, name: str) -> dict:
    cx, cy, cz = center
    sx, sy, sz = size
    curb = _shade(color, -0.08)
    parts = [
        _part(center, size, color, "slab"),
        _part((cx, cy + sy * 0.2, cz - sz * 0.5), (sx, sy * 0.45, 0.05), curb, "curb"),
        _part((cx, cy + sy * 0.2, cz + sz * 0.5), (sx, sy * 0.45, 0.05), curb, "curb"),
        _part((cx - sx * 0.5, cy + sy * 0.2, cz), (0.05, sy * 0.45, sz), curb, "curb"),
        _part((cx + sx * 0.5, cy + sy * 0.2, cz), (0.05, sy * 0.45, sz), curb, "curb"),
    ]
    return _group("footing", name, parts)


def detail_floor(center, size, color, name: str) -> dict:
    cx, cy, cz = center
    sx, _sy, sz = size
    count_x = 3 if sx > 1.5 else 2
    count_z = 3 if sz > 2.0 else 2
    gap = 0.012
    cell_x = sx / count_x
    cell_z = sz / count_z
    parts = []
    for iz in range(count_z):
        for ix in range(count_x):
            jitter = ((ix * 3 + iz * 7) % 5) * 0.02 - 0.04
            parts.append(
                _part(
                    (cx - sx / 2 + cell_x * (ix + 0.5), cy, cz - sz / 2 + cell_z * (iz + 0.5)),
                    (cell_x - gap, size[1], cell_z - gap),
                    _shade(color, jitter),
                    "plywood sheet",
                )
            )
    group = _group("floor", name, parts)
    group["material"] = "plywood"
    return group


def detail_wall(center, size, color, name: str) -> dict:
    """Two plywood skins, an open stud cavity, and an 8 mm gap between sheets."""
    cx, cy, cz = center
    sx, sy, sz = size
    along_x = sx >= sz
    span = sx if along_x else sz
    thick = sz if along_x else sx
    skin_t = min(0.012, thick * 0.22)
    board_h = min(0.10, sy * 0.12)
    cap_h = min(0.05, sy * 0.08)
    skin_h = sy - board_h - cap_h
    skin_y = cy - sy / 2 + board_h + skin_h / 2
    count = max(1, int(span / 1.22 + 0.999999))
    cell = span / count
    gap = 0.008 if count > 1 else 0.0
    parts = []
    for face in (-1.0, 1.0):
        face_off = face * (thick * 0.5 - skin_t * 0.5)
        for index in range(count):
            along = -span / 2 + cell * (index + 0.5)
            length = cell - gap
            if along_x:
                parts.append(_part((cx + along, skin_y, cz + face_off), (length, skin_h, skin_t), color, "plywood skin"))
                parts.append(
                    _part(
                        (cx + along, cy - sy / 2 + board_h / 2, cz + face_off),
                        (length, board_h, skin_t),
                        _shade(color, -0.18),
                        "baseboard",
                    )
                )
                parts.append(
                    _part(
                        (cx + along, cy + sy / 2 - cap_h / 2, cz + face_off),
                        (length, cap_h, skin_t),
                        _shade(color, 0.08),
                        "cap",
                    )
                )
            else:
                parts.append(_part((cx + face_off, skin_y, cz + along), (skin_t, skin_h, length), color, "plywood skin"))
                parts.append(
                    _part(
                        (cx + face_off, cy - sy / 2 + board_h / 2, cz + along),
                        (skin_t, board_h, length),
                        _shade(color, -0.18),
                        "baseboard",
                    )
                )
                parts.append(
                    _part(
                        (cx + face_off, cy + sy / 2 - cap_h / 2, cz + along),
                        (skin_t, cap_h, length),
                        _shade(color, 0.08),
                        "cap",
                    )
                )
    stud_w = 0.038
    stud_d = 0.018
    stud_n = max(2, int(span / 0.406) + 1)
    for index in range(stud_n):
        along = -span / 2 + stud_w / 2 + (span - stud_w) * (index / (stud_n - 1))
        if along_x:
            parts.append(_part((cx + along, cy, cz - 0.014), (stud_w, sy * 0.9, stud_d), _shade(color, -0.22), "stud"))
        else:
            parts.append(_part((cx - 0.014, cy, cz + along), (stud_d, sy * 0.9, stud_w), _shade(color, -0.22), "stud"))
    group = _group("wall", name, parts)
    group["material"] = "plywood"
    return group


def detail_kitchen(center, size) -> dict:
    cx, cy, cz = center
    sx, sy, sz = size
    bottom = cy - sy / 2
    parts = [_part((cx, bottom + 0.08, cz + 0.02), (sx * 0.96, 0.1, sz * 0.7), (0.25, 0.25, 0.27), "toe kick")]
    cab_w = sx / 3
    cab_h = sy * 0.62
    cab_y = bottom + 0.1 + cab_h / 2
    for index in range(3):
        x = cx - sx / 2 + cab_w * (index + 0.5)
        body = (0.38, 0.32, 0.26) if index == 1 else (0.42, 0.36, 0.30)
        parts.append(_part((x, cab_y, cz), (cab_w * 0.92, cab_h, sz * 0.82), body, "cabinet"))
        parts.append(_part((x, cab_y, cz - sz * 0.42), (cab_w * 0.72, cab_h * 0.72, 0.02), (0.50, 0.42, 0.32), "door"))
    top_h = 0.04
    top_y = bottom + sy - top_h / 2
    parts.append(_part((cx, top_y, cz - 0.02), (sx * 1.02, top_h, sz * 1.08), (0.72, 0.73, 0.74), "countertop"))
    parts.append(_part((cx + sx * 0.18, top_y - 0.03, cz), (sx * 0.28, 0.06, sz * 0.45), (0.55, 0.62, 0.66), "sink"))
    parts.append(_part((cx + sx * 0.18, top_y + 0.06, cz + sz * 0.12), (0.03, 0.12, 0.03), (0.70, 0.72, 0.74), "faucet"))
    parts.append(_part((cx, top_y + 0.1, cz + sz * 0.48), (sx * 0.96, 0.16, 0.03), (0.78, 0.80, 0.82), "backsplash"))
    return _group("fixture", "kitchen counter", parts)


def detail_rug(center, size) -> dict:
    cx, cy, cz = center
    sx, sy, sz = size
    parts = [
        _part(center, size, (0.38, 0.18, 0.16), "border"),
        _part((cx, cy + sy * 0.4, cz), (sx * 0.82, sy, sz * 0.82), (0.55, 0.32, 0.30), "field"),
    ]
    return _group("fixture", "living rug", parts)


def detail_metal_door(hinge_x: float, opening_z: float) -> dict:
    metal = (0.68, 0.70, 0.73)
    dark = (0.42, 0.44, 0.47)
    door_h = 2.0
    door_y = 1.05
    parts = [
        _part((hinge_x, 1.08, opening_z), (0.05, 2.16, 0.09), dark, "jamb"),
        _part((hinge_x + 0.90, 1.08, opening_z), (0.05, 2.16, 0.09), dark, "jamb"),
        _part((hinge_x + 0.45, 2.22, opening_z), (0.96, 0.12, 0.09), dark, "header"),
        _part((hinge_x + 0.41, door_y, opening_z + 0.03), (0.80, door_h, 0.04), metal, "leaf"),
        _part((hinge_x + 0.41, 1.40, opening_z + 0.055), (0.52, 0.55, 0.012), dark, "panel"),
        _part((hinge_x + 0.41, 0.70, opening_z + 0.055), (0.52, 0.55, 0.012), dark, "panel"),
        _part((hinge_x + 0.72, door_y, opening_z + 0.07), (0.04, 0.16, 0.04), (0.30, 0.31, 0.33), "handle"),
    ]
    return _group("fixture", "front metal door", parts)


def detail_slider(x: float, face_x: float, pull_x: float, closed_z: float, track_z: float, pull_z: float, name: str) -> dict:
    plywood = (0.74, 0.58, 0.36)
    metal = (0.62, 0.64, 0.67)
    parts = [
        _part((x, 1.05, closed_z), (0.035, 2.0, 0.70), plywood, "panel"),
        _part((face_x, 1.05, closed_z), (0.012, 1.7, 0.52), _shade(plywood, 0.08), "face"),
        _part((x, 2.02, closed_z), (0.045, 0.04, 0.74), metal, "rail"),
        _part((x, 0.12, closed_z), (0.045, 0.04, 0.74), metal, "rail"),
        _part((x, 2.16, track_z), (0.03, 0.03, 1.55), metal, "track"),
        _part((pull_x, 1.05, closed_z + pull_z), (0.03, 0.14, 0.03), metal, "pull"),
    ]
    return _group("fixture", name, parts)


def detail_desk(center, size) -> dict:
    cx, cy, cz = center
    sx, sy, sz = size
    bottom = cy - sy / 2
    wood = (0.40, 0.28, 0.18)
    top_h = 0.04
    top_y = bottom + sy * 0.78
    leg = 0.05
    leg_h = top_y - top_h / 2 - bottom
    parts = [_part((cx, top_y, cz), (sx, top_h, sz), _shade(wood, 0.06), "top")]
    for dx in (-1.0, 1.0):
        for dz in (-1.0, 1.0):
            parts.append(
                _part(
                    (cx + dx * (sx / 2 - leg), bottom + leg_h / 2, cz + dz * (sz / 2 - leg)),
                    (leg, leg_h, leg),
                    _shade(wood, -0.08),
                    "leg",
                )
            )
    parts.append(_part((cx, bottom + leg_h * 0.45, cz - sz * 0.28), (sx * 0.85, leg_h * 0.7, sz * 0.28), _shade(wood, -0.04), "drawer"))
    parts.append(_part((cx, top_y + 0.14, cz + sz * 0.05), (0.03, 0.22, 0.32), (0.15, 0.17, 0.20), "monitor"))
    parts.append(_part((cx, top_y + 0.02, cz + sz * 0.05), (0.08, 0.02, 0.10), (0.20, 0.20, 0.22), "stand"))
    return _group("fixture", "office desk", parts)


def detail_bed(center, size) -> dict:
    cx, cy, cz = center
    sx, sy, sz = size
    bottom = cy - sy / 2
    frame = (0.36, 0.26, 0.20)
    sheet = (0.58, 0.66, 0.76)
    parts = []
    for dx in (-1.0, 1.0):
        for dz in (-1.0, 1.0):
            parts.append(
                _part(
                    (cx + dx * (sx / 2 - 0.04), bottom + 0.05, cz + dz * (sz / 2 - 0.05)),
                    (0.05, 0.10, 0.05),
                    frame,
                    "leg",
                )
            )
    parts.extend(
        [
            _part((cx, bottom + 0.12, cz), (sx * 0.96, 0.08, sz * 0.96), frame, "frame"),
            _part((cx, bottom + 0.22, cz), (sx * 0.9, 0.12, sz * 0.88), _shade(sheet, 0.05), "mattress"),
            _part((cx, bottom + 0.29, cz - sz * 0.12), (sx * 0.88, 0.06, sz * 0.5), _shade(sheet, -0.08), "blanket"),
            _part((cx - sx * 0.18, bottom + 0.32, cz + sz * 0.32), (sx * 0.32, 0.08, sz * 0.16), (0.85, 0.86, 0.88), "pillow"),
            _part((cx + sx * 0.18, bottom + 0.32, cz + sz * 0.32), (sx * 0.32, 0.08, sz * 0.16), (0.78, 0.80, 0.84), "pillow"),
            _part((cx, bottom + 0.32, cz + sz * 0.46), (sx * 0.96, 0.36, 0.05), _shade(frame, -0.05), "headboard"),
        ]
    )
    return _group("fixture", "bedroom bed", parts)


def detail_shower(center, size) -> dict:
    cx, _cy, cz = center
    sx, sy, sz = size
    pan = (0.45, 0.47, 0.50)
    metal = (0.70, 0.72, 0.75)
    glass = (0.75, 0.84, 0.88)
    parts = [
        _part((cx, 0.10, cz), (sx, 0.06, sz), pan, "pan"),
        _part((cx, 0.14, cz), (0.08, 0.02, 0.08), (0.25, 0.27, 0.30), "drain"),
        _part((cx, 0.16, cz - sz * 0.5), (sx, 0.08, 0.04), pan, "curb"),
        _part((cx, 0.16, cz + sz * 0.5), (sx, 0.08, 0.04), pan, "curb"),
        _part((cx - sx * 0.5, 0.16, cz), (0.04, 0.08, sz), pan, "curb"),
        _part((cx + sx * 0.5, 0.16, cz), (0.04, 0.08, sz), pan, "curb"),
        _part((cx - sx * 0.5, 1.15, cz - sz * 0.42), (0.04, 1.9, 0.04), metal, "post"),
        _part((cx - sx * 0.5, 1.15, cz + sz * 0.42), (0.04, 1.9, 0.04), metal, "post"),
        _part((cx - sx * 0.42, 1.15, cz + sz * 0.5), (0.04, 1.9, 0.04), metal, "post"),
        _part((cx + sx * 0.42, 1.15, cz + sz * 0.5), (0.04, 1.9, 0.04), metal, "post"),
        _part((cx - sx * 0.5, 1.15, cz), (0.015, 1.75, sz * 0.72), glass, "glass"),
        _part((cx, 1.15, cz + sz * 0.5), (sx * 0.72, 1.75, 0.015), glass, "glass"),
        _part((cx + sx * 0.28, 1.85, cz), (0.08, 0.05, 0.08), metal, "head"),
        _part((cx + sx * 0.38, 1.55, cz), (0.04, 0.28, 0.04), metal, "arm"),
    ]
    return _group("fixture", "bathroom shower", parts)


def _run(parts, points, thick, color, role):
    for start, end in zip(points, points[1:]):
        center = tuple((a + b) * 0.5 for a, b in zip(start, end))
        size = tuple(max(thick, abs(a - b)) for a, b in zip(start, end))
        parts.append(_part(center, size, color, role))


def detail_services(half: float) -> list:
    """Electrical, water, and gas for this 100 sq ft plan. Runs sit in the stud cavity."""
    cable_x = -half + 0.006
    pipe_x = -half + 0.018
    north_z = half + 0.018
    yellow = (0.86, 0.72, 0.28)
    cold = (0.22, 0.46, 0.82)
    hot = (0.78, 0.24, 0.18)
    drain = (0.42, 0.44, 0.46)
    gas = (0.93, 0.78, 0.18)
    electrical = []
    _run(electrical, [(-1.478, 1.24, -1.05), (-1.478, 1.66, -1.05)], 0.28, (0.8, 0.8, 0.76), "panel")
    _run(electrical, [(cable_x, 1.45, -1.05), (cable_x, 2.3, -1.05), (cable_x, 2.3, half), (half, 2.3, half)], 0.008, yellow, "cable")
    cold_parts = []
    hot_parts = []
    drain_parts = []
    _run(
        cold_parts,
        [(-1.7, 0.32, -1.28), (pipe_x, 0.32, -1.28), (pipe_x, 0.24, -1.28), (pipe_x, 0.24, north_z), (-0.63, 0.24, north_z), (-0.63, 1.0, north_z), (-0.63, 1.0, 1.2)],
        0.012,
        cold,
        "cold",
    )
    _run(
        hot_parts,
        [(-1.3, 0.72, -1.28), (pipe_x, 0.72, -1.28), (pipe_x, 0.4, -1.28), (pipe_x, 0.4, north_z), (-0.63, 0.4, north_z), (-0.63, 1.0, north_z), (-0.63, 1.0, 1.2)],
        0.012,
        hot,
        "hot",
    )
    _run(drain_parts, [(-0.63, 0.9, 1.18), (-0.63, 0.1, 1.18), (pipe_x, 0.1, -1.28)], 0.016, drain, "drain")
    gas_parts = []
    _run(gas_parts, [(-1.75, 0.45, -1.15), (pipe_x, 0.45, -1.15), (pipe_x, 0.56, -1.15), (pipe_x, 0.56, -1.28), (-1.3, 0.56, -1.28)], 0.014, gas, "gas")
    _run(gas_parts, [(pipe_x, 0.56, -1.15), (pipe_x, 0.56, 1.2), (0.0, 0.7, 1.2)], 0.014, gas, "gas")
    return [
        _group("fixture", "electrical panel", electrical),
        _group("fixture", "cold water", cold_parts),
        _group("fixture", "hot water", hot_parts),
        _group("fixture", "drain line", drain_parts),
        _group("fixture", "gas line", gas_parts),
        detail_heater(),
        detail_toilet(),
        detail_bath_sink(),
        detail_range(),
    ]


def detail_heater() -> dict:
    metal = (0.72, 0.74, 0.76)
    parts = [
        _part((-1.3, 0.4, -1.28), (0.26, 0.62, 0.26), metal, "tank"),
        _part((-1.3, 0.74, -1.28), (0.08, 0.22, 0.08), (0.5, 0.52, 0.54), "flue"),
        _part((-1.42, 0.28, -1.28), (0.04, 0.08, 0.08), (0.62, 0.16, 0.14), "shutoff"),
    ]
    return _group("fixture", "water heater", parts)


def detail_toilet() -> dict:
    china = (0.9, 0.91, 0.9)
    parts = [
        _part((0.62, 0.2, -0.32), (0.34, 0.28, 0.42), china, "bowl"),
        _part((0.62, 0.36, -0.14), (0.28, 0.28, 0.12), china, "tank"),
        _part((0.62, 0.35, -0.32), (0.32, 0.04, 0.36), (0.82, 0.84, 0.84), "seat"),
    ]
    return _group("fixture", "bathroom toilet", parts)


def detail_bath_sink() -> dict:
    parts = [
        _part((1.2, 0.36, -0.32), (0.36, 0.48, 0.3), (0.45, 0.38, 0.3), "cabinet"),
        _part((1.2, 0.62, -0.32), (0.34, 0.06, 0.26), (0.86, 0.87, 0.86), "basin"),
        _part((1.2, 0.72, -0.28), (0.03, 0.12, 0.03), (0.7, 0.72, 0.74), "faucet"),
    ]
    return _group("fixture", "bathroom sink", parts)


def detail_range() -> dict:
    body = (0.25, 0.26, 0.28)
    parts = [
        _part((0.0, 0.4, 1.18), (0.4, 0.7, 0.42), body, "body"),
        _part((0.0, 0.32, 1.0), (0.32, 0.4, 0.02), (0.16, 0.16, 0.17), "door"),
        _part((0.0, 0.76, 1.18), (0.34, 0.02, 0.3), (0.18, 0.18, 0.2), "grate"),
        _part((-0.08, 0.78, 1.18), (0.08, 0.02, 0.08), (0.4, 0.1, 0.08), "burner"),
    ]
    return _group("fixture", "gas range", parts)


def default_scene() -> dict:
    """A 10 by 10 ft plan, 100 sq ft, over the geology layers.

    The main room is the kitchen, living room, and office.
    The bedroom and bathroom sit beside it.
    """
    foot = 0.3048
    half = 5.0 * foot
    wall_t = 0.08
    wall_h = 2.4
    wall_y = wall_h * 0.5
    part_x = 1.0 * foot
    wall_color = (0.78, 0.63, 0.40)
    floor_color = (0.73, 0.58, 0.38)
    structures = [
        detail_pad((0.0, 0.025, 0.0), (half * 2.0 + 0.16, 0.05, half * 2.0 + 0.16), (0.35, 0.36, 0.38), "pad"),
        detail_floor(((-half + part_x) * 0.5, 0.06, 0.0), (part_x + half - wall_t, 0.06, half * 2.0 - wall_t * 2.0), floor_color, "kitchen living office floor"),
        detail_floor(((part_x + half) * 0.5, 0.06, half * 0.5), (half - part_x - wall_t, 0.06, half - wall_t), floor_color, "bedroom floor"),
        detail_floor(((part_x + half) * 0.5, 0.06, -half * 0.5), (half - part_x - wall_t, 0.06, half - wall_t), floor_color, "bathroom floor"),
        detail_wall((0.0, wall_y, half), (half * 2.0, wall_h, wall_t), wall_color, "north wall"),
        detail_wall((-1.282, wall_y, -half), (0.484, wall_h, wall_t), wall_color, "front wall"),
        detail_wall((0.692, wall_y, -half), (1.664, wall_h, wall_t), wall_color, "front wall"),
        detail_wall((-half, wall_y, 0.0), (wall_t, wall_h, half * 2.0), wall_color, "west wall"),
        detail_wall((half, wall_y, 0.0), (wall_t, wall_h, half * 2.0), wall_color, "east wall"),
        detail_wall((part_x, wall_y, 0.0), (wall_t, wall_h, 0.75), wall_color, "room divider"),
        detail_wall((part_x, wall_y, 1.3245), (wall_t, wall_h, 0.399), wall_color, "bedroom jamb"),
        detail_wall((part_x, wall_y, -1.3245), (wall_t, wall_h, 0.399), wall_color, "bathroom jamb"),
        detail_wall((0.914, wall_y, 0.0), (1.14, wall_h, wall_t), wall_color, "bedroom bathroom wall"),
        detail_metal_door(-1.04, -half),
        detail_slider(part_x - 0.07, part_x - 0.1, part_x - 0.11, 0.75, 0.38, 0.22, "bedroom slide door"),
        detail_slider(part_x + 0.07, part_x + 0.1, part_x + 0.11, -0.75, -0.38, -0.22, "bathroom slide door"),
        detail_kitchen((-0.85, 0.52, 1.12), (1.20, 0.86, 0.50)),
        detail_rug((-0.40, 0.11, -0.15), (0.75, 0.02, 0.70)),
        detail_desk((-1.02, 0.46, 0.50), (0.48, 0.74, 0.80)),
        detail_bed((1.02, 0.32, 0.72), (0.66, 0.42, 1.00)),
        detail_shower((1.15, 1.0, -0.95), (0.62, 1.9, 0.62)),
        *detail_services(half),
    ]
    layers = []
    cursor = np.float32(0.0)
    colors = {
        "topsoil": (0.36, 0.46, 0.24),
        "clay": (0.45, 0.32, 0.22),
        "water": (0.25, 0.45, 0.62),
        "bedrock": (0.32, 0.33, 0.36),
    }
    for name in LAYERS:
        thickness = float(DEFAULT_DEPTHS[name])
        cursor -= np.float32(thickness)
        layers.append(
            {
                "name": name,
                "depth": thickness,
                "y": float(cursor + np.float32(thickness) * np.float32(0.5)),
                "color": list(colors[name]),
            }
        )
    return {
        "structures": structures,
        "layers": layers,
        "sqft": 100,
        "width_ft": 10,
        "depth_ft": 10,
        "rooms": ["kitchen living office", "bedroom", "bathroom"],
    }
