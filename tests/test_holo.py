"""Holograms: loading 3D files and designs, drawing them, hand gestures and voice."""

import json
import math
import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

try:
    import cv2  # noqa: F401
    HAVE_CV2 = hasattr(cv2, "polylines") and not isinstance(cv2.polylines, mock.Mock)
except Exception:
    HAVE_CV2 = False

from silva.vision import holo

CUBE_OBJ = """o Box
v -1 -1 -1
v 1 -1 -1
v 1 1 -1
v -1 1 -1
v -1 -1 1
v 1 -1 1
v 1 1 1
v -1 1 1
f 1 2 3 4
f 5 8 7 6
f 1 5 6 2
f 2 6 7 3
f 3 7 8 4
f 5 1 4 8
o Gem
v 0 0.5 0
v 0.3 0 0
v -0.3 0 0
v 0 0 0.3
f 9 10 11
f 9 11 12
"""


def _cube_tris(size=10.0):
    v = [(x, y, z) for x in (0, size) for y in (0, size) for z in (0, size)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, c, d in quads:
        tris += [(v[a], v[b], v[c]), (v[a], v[c], v[d])]
    return tris


def _hand(cx, cy, gesture="open hand", pinch=False, s=0.08):
    pts = [[cx, cy + s]]
    for f in range(5):
        ang = -0.9 + f * 0.45
        for j in range(1, 5):
            pts.append([cx + math.sin(ang) * s * j * 0.45, cy + s - math.cos(ang) * s * j * 0.45 - s * 0.3])
    if pinch:
        pts[4] = list(pts[8])
    return {"side": "Right", "points": pts, "gesture": gesture}


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_obj_pieces_outlines_and_metres(self):
        path = self.dir / "box.obj"
        path.write_text(CUBE_OBJ)
        model = holo.from_obj(path)
        self.assertEqual([p["name"] for p in model.parts], ["Box", "Gem"])
        box = model.parts[0]
        self.assertEqual(len(box["edges"]), 12)  # the 12 edges of a box, no triangle diagonals
        self.assertTrue(box["shell"])            # the box wraps the gem: "open it" splits the box
        self.assertFalse(model.parts[1]["shell"])
        self.assertAlmostEqual(model.size_mm[0], 2000.0, delta=1)  # 2 Blender units = 2 metres
        self.assertAlmostEqual(box["volume"], 8_000_000.0, delta=1)  # a 2 m cube is 8,000,000 cm3

    def test_binary_and_text_stl(self):
        tris = _cube_tris(10.0)
        binary = self.dir / "cube.stl"
        with open(binary, "wb") as f:
            f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
            for t in tris:
                f.write(struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v) for v in t) + b"\0\0")
        text = self.dir / "cube_text.stl"
        text.write_text("solid c\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {x} {y} {z}\n" for x, y, z in t)
                                              + "endloop\nendfacet\n" for t in tris) + "endsolid c\n")
        for path in (binary, text):
            model = holo.from_stl(path)
            part = model.parts[0]
            self.assertEqual(len(part["verts"]), 8)
            self.assertEqual(len(part["edges"]), 12)  # flat faces: their diagonals are dropped
            self.assertAlmostEqual(part["volume"], 1.0, delta=0.01)  # 10 mm cube = 1 cm3

    def test_project_design(self):
        project = {"slug": "cat", "name": "Catapult", "parts": [
            {"name": "Base", "material": "PLA", "desc": "the frame", "shapes": [{"type": "box", "size": [100, 20, 60], "pos": [0, 0, 0]}]},
            {"name": "Arm", "material": "PLA", "shapes": [{"type": "cylinder", "r": 5, "h": 80, "pos": [0, 40, 0]}]}]}
        model = holo.from_project(project)
        self.assertGreaterEqual(len(model.parts), 1)
        self.assertEqual(model.name, "Catapult")
        self.assertIn("PLA", model.material)


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class DrawTests(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        (d / "m.obj").write_text(CUBE_OBJ)
        self.model = holo.from_obj(d / "m.obj")

    def test_render_states_and_speed(self):
        bg = np.full((360, 640, 3), 40, np.uint8)
        v = holo.View()
        plain = holo.render(self.model, v, (640, 360), bg)
        self.assertEqual(plain.shape, (360, 640, 3))
        self.assertGreater(int(plain.max()), 200)  # bright lines
        v.explode, v.open = 1.0, 1.0
        moved = holo.render(self.model, v, (640, 360), bg)
        self.assertFalse(np.array_equal(plain, moved))
        start = time.perf_counter()
        for _ in range(10):
            holo.render(self.model, v, (960, 540), None)
        self.assertLess((time.perf_counter() - start) / 10, 0.08)

    def test_schematic(self):
        sheet = holo.schematic(self.model, shown="opened")
        self.assertEqual(sheet.shape, (680, 720, 3))


class GestureTests(unittest.TestCase):
    def run_frames(self, frames, view=None):
        g, v = holo.Gestures(), view or holo.View()
        events, t = [], 100.0
        for hands in frames:
            events.append(g.update(hands, v, t))
            t += 0.07
        return v, events

    def test_two_pinches_pull_apart_zooms(self):
        v, _ = self.run_frames([[_hand(0.45 - i * 0.02, 0.5, "open hand", True), _hand(0.55 + i * 0.02, 0.5, "open hand", True)]
                                for i in range(8)])
        self.assertGreater(v.zoom_goal, 1.5)

    def test_two_fists_pull_apart_explodes_and_push_back_assembles(self):
        apart = [[_hand(0.45 - i * 0.02, 0.5, "fist"), _hand(0.55 + i * 0.02, 0.5, "fist")] for i in range(12)]
        v, _ = self.run_frames(apart)
        self.assertGreater(v.explode_goal, 0.9)
        v, _ = self.run_frames(list(reversed(apart)), v)
        self.assertLess(v.explode_goal, 0.1)

    def test_pinch_drag_turns(self):
        start = holo.View().yaw
        v, _ = self.run_frames([[_hand(0.3 + i * 0.03, 0.5, "open hand", True)] for i in range(8)])
        self.assertGreater(v.yaw - start, 0.5)

    def test_fist_then_open_opens_and_closes(self):
        frames = [[_hand(0.5, 0.5, "fist")]] * 7 + [[_hand(0.5, 0.5, "open hand")]]
        v, events = self.run_frames(frames)
        self.assertEqual(events[-1], "open")
        self.assertEqual(v.open_goal, 1.0)
        v, _ = self.run_frames(frames, v)
        self.assertEqual(v.open_goal, 0.0)

    def test_swipe_puts_it_away_but_slow_moves_do_not(self):
        _, events = self.run_frames([[_hand(0.2 + i * 0.12, 0.5)] for i in range(6)])
        self.assertIn("dismiss", events)
        _, events = self.run_frames([[_hand(0.4 + i * 0.01, 0.5)] for i in range(6)])
        self.assertNotIn("dismiss", events)


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "v8_engine.obj").write_text(CUBE_OBJ)
        (self.dir / "lattice_cube.obj").write_text(CUBE_OBJ)
        self.file = self.dir / "holo.json"
        self.said = []
        patches = [mock.patch.object(holo, "_holo_file", lambda: self.file),
                   mock.patch.object(holo, "find_models", lambda: [self.dir / "v8_engine.obj", self.dir / "lattice_cube.obj"]),
                   mock.patch("silva.vision.eyes.running", lambda: True),
                   mock.patch("silva.vision.eyes.show_hud", lambda: True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def say(self, _a, line):
        self.said.append(line)

    def h(self, text):
        return holo.handle(None, text, self.say)

    def test_show_actions_next_and_away(self):
        self.assertFalse(self.h("explode it"))  # nothing up yet: not for the hologram
        self.assertTrue(self.h("show my v8 engine in 3d"))
        req = json.loads(self.file.read_text())
        self.assertTrue(req["active"])
        self.assertTrue(req["source"]["file"].endswith("v8_engine.obj"))
        for words, action in (("take it apart", "explode"), ("put it back together", "assemble"), ("open it up", "open"),
                              ("make it bigger", "bigger"), ("hide the schematic", "schematic_off")):
            seq = json.loads(self.file.read_text()).get("do_seq", 0)
            self.assertTrue(self.h(words), words)
            req = json.loads(self.file.read_text())
            self.assertEqual(req["do"], action)
            self.assertEqual(req["do_seq"], seq + 1)
        self.assertFalse(req["schematic"])
        self.assertTrue(self.h("next model"))
        self.assertTrue(json.loads(self.file.read_text())["source"]["file"].endswith("lattice_cube.obj"))
        self.assertTrue(self.h("put it away"))
        self.assertFalse(json.loads(self.file.read_text())["active"])

    def test_show_a_hologram_with_no_name_and_unknown_name(self):
        self.assertTrue(self.h("show me a hologram"))
        self.assertTrue(json.loads(self.file.read_text())["active"])
        self.said.clear()
        with mock.patch("silva.projects.store.find", lambda s: None):
            self.assertTrue(self.h("show my spaceship in 3d"))
        self.assertIn("couldn't find", self.said[0])


if __name__ == "__main__":
    unittest.main()
