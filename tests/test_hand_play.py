"""Hand modes: draw in the air, strings, outlines."""

import json
import math
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from silva.vision import hand_play as hp

OPEN = [(0, 0), (-.35, -.15), (-.55, -.35), (-.7, -.55), (-.8, -.72), (-.22, -.9), (-.25, -1.25), (-.27, -1.48), (-.28, -1.68),
        (0, -.95), (0, -1.33), (0, -1.58), (0, -1.8), (.2, -.9), (.22, -1.24), (.23, -1.46), (.24, -1.64),
        (.38, -.78), (.45, -1.02), (.5, -1.18), (.54, -1.32)]
PINCH = list(OPEN)
PINCH[6], PINCH[7], PINCH[8], PINCH[3], PINCH[4] = (-.3, -1.2), (-.42, -1.12), (-.48, -1.0), (-.62, -.72), (-.5, -.97)


def hand(pose, at, key=8):
    kx, ky = ((pose[4][0] + pose[8][0]) / 2, (pose[4][1] + pose[8][1]) / 2) if key == "pinch" else pose[key]
    return {"side": "Right", "points": [(at[0] + (x - kx) * 0.07, at[1] + (y - ky) * 0.12) for x, y in pose]}


class HandPlayTests(unittest.TestCase):
    def test_pinch_draws_a_line_and_opening_stops_it(self):
        sk = hp.Sketch()
        sk.update([hand(OPEN, (0.3, 0.3), "pinch")])
        self.assertEqual(sk.strokes, [])
        for k in range(10):
            sk.update([hand(PINCH, (0.3 + 0.02 * k, 0.3), "pinch")])
        sk.update([hand(OPEN, (0.5, 0.3), "pinch")])
        self.assertEqual(len(sk.strokes), 1)
        self.assertGreater(len(sk.strokes[0]["pts"]), 5)
        sk.update([hand(PINCH, (0.6, 0.6), "pinch")])
        sk.update([hand(OPEN, (0.6, 0.6), "pinch")])
        self.assertEqual(len(sk.strokes), 1)  # a tap isn't a line
        sk.undo()
        self.assertEqual(sk.strokes, [])

    def test_swipe_plucks_and_stretch_plays_higher(self):
        st = hp.Strings()
        played = []
        with mock.patch.object(hp, "play", lambda hz, loud=0.7, kind="guitar": played.append((hz, loud))):
            for y in (0.25, 0.35, 0.45):
                st.update([hand(OPEN, (0.5, y))], 0.05)
            self.assertEqual([round(p[0]) for p in played], [330, 247])
            played.clear()
            st.update([hand(OPEN, (0.3, 0.48), "pinch")], 0.05)
            st.update([hand(PINCH, (0.3, 0.48), "pinch")], 0.05)
            for _ in range(6):  # pulling it down
                st.update([hand(PINCH, (0.3, 0.62), "pinch")], 0.05)
            self.assertNotEqual(st.bend[2], 0.0)
            st.update([hand(OPEN, (0.3, 0.62), "pinch")], 0.05)
        self.assertEqual(len(played), 1)
        self.assertGreater(played[0][0], hp.NOTES[2])
        self.assertGreater(played[0][1], 0.8)

    def test_pluck_sound_rings_and_fades(self):
        w = hp.pluck_wave(110)
        self.assertGreater(float(np.abs(w[:2000]).mean()), 20 * float(np.abs(w[-2000:]).mean()))

    def test_rings_close_in_on_the_outline(self):
        poly = [(0.4, 0.4), (0.6, 0.4), (0.6, 0.6), (0.4, 0.6)]
        early = hp.rings(poly, (0.5, 0.5), 0.0)
        late = hp.rings(poly, (0.5, 0.5), 2.0)
        self.assertEqual(len(late), 4)
        self.assertEqual(late[-1][0], poly)
        self.assertLess(early[0][0][0][0], 0.4)   # outer ring starts bigger
        self.assertGreater(early[2][0][0][0], 0.4)  # inner ring starts smaller


class ShapeTests(unittest.TestCase):
    def test_same_shapes_match_and_different_ones_dont(self):
        from silva.vision import vision as V

        circle = [(100 + 50 * math.cos(a), 100 + 50 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 80, endpoint=False)]
        circle2 = [(300 + 80 * math.cos(a + 0.3), 50 + 80 * math.sin(a + 0.3)) for a in np.linspace(0, 2 * math.pi, 90, endpoint=False)]
        rect = [(0, 0), (60, 0), (60, 150), (0, 150)]
        self.assertGreater(V.shape_pct(V.shape_signature(circle), V.shape_signature(circle2)), 85)
        self.assertLess(V.shape_pct(V.shape_signature(circle), V.shape_signature(rect)), 40)


class HandModeCommandTests(unittest.TestCase):
    def test_voice_turns_modes_on_and_off(self):
        from silva.vision import eyes

        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        d = Path(tempfile.mkdtemp())
        with mock.patch.object(eyes, "PANELS", d / "p.json"), mock.patch.object(eyes, "VDIR", d), \
                mock.patch.object(eyes, "hud_running", lambda m="visual": True), mock.patch.object(eyes, "running", lambda: True):
            self.assertTrue(eyes._panel_commands(A(), "make a program where i can draw lines with my hand"))
            self.assertEqual(eyes._panels()["hands"], {"glass": "draw"})
            self.assertTrue(eyes._panel_commands(A(), "let me play the guitar on the visual"))
            self.assertEqual(eyes._panels()["hands"], {"glass": "draw", "visual": "strings"})
            self.assertTrue(eyes._panel_commands(A(), "outline mode"))
            self.assertTrue(eyes._panel_commands(A(), "clear the drawing"))
            self.assertEqual(eyes._panels()["hand_flags"]["clear"], 1)
            self.assertTrue(eyes._panel_commands(A(), "stop drawing"))
            self.assertEqual(eyes._panels()["hands"], {"glass": "", "visual": ""})
            self.assertFalse(eyes._panel_commands(A(), "what is love"))

    def test_naming_an_outline_saves_its_shape(self):
        from silva.vision import eyes, teach

        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        d = Path(tempfile.mkdtemp())
        (d / "training" / "pending").mkdir(parents=True)
        for ext in (".jpg", ".npy"):
            (d / "training" / "pending" / f"outline_1{ext}").write_bytes(b"x")
        (d / "outline.json").write_text(json.dumps({"t": time.time(), "file": "outline_1", "kind": "live", "name": "", "sig": [1.0] * 66,
                                                    "unit": [[0, 1], [1, 0]], "poly": [[0.1, 0.1]], "center": [0.1, 0.1],
                                                    "until": time.time() + 5}))
        with mock.patch.object(eyes, "VDIR", d), mock.patch.object(eyes, "TRAINING", d / "training"), \
                mock.patch.object(eyes, "running", lambda: True), mock.patch.object(teach, "_reload", lambda: None):
            self.assertTrue(teach.handle(A(), "that's my golf ball"))
        meta = [json.loads(p.read_text()) for p in (d / "training" / "things" / "my_golf_ball").glob("*.json")]
        self.assertEqual(meta[0]["outline"], [1.0] * 66)
        self.assertIn("outline", said[-1])


def _real_cv2() -> bool:
    try:
        import cv2

        return isinstance(cv2.GC_BGD, int)
    except Exception:
        return False


class PointingFixTests(unittest.TestCase):
    def _scene(self, dx=0):
        img = np.full((360, 640, 3), (60, 55, 50), np.uint8)
        img[60:300, 200:380] = (120, 150, 200)                 # a face-coloured block
        img[110 + 0:200, 400 + dx:440 + dx] = (30, 30, 34)     # a dark microphone right beside it
        return img

    @unittest.skipUnless(_real_cv2(), "needs the real OpenCV")
    def test_outline_keeps_off_the_face_and_follows_the_thing(self):
        from silva.vision import vision as V

        class E(V.Eyes):
            def __init__(self):
                self.full_frame = None
                self.last_frame = None

        img = self._scene()
        res = E().outline_at(img, 418, 150, 90, avoid=[(200, 60, 380, 300)])
        xs = [p[0] * 640 for p in res["poly"]]
        self.assertGreater(min(xs), 370)          # not over the face
        self.assertLess(max(xs), 470)
        track = V.OutlineTrack(img, np.asarray(res["poly"]) * [640, 360])
        moved = track.step(self._scene(dx=30))
        self.assertIsNotNone(moved)
        self.assertAlmostEqual(float(moved[:, 0].mean() - np.asarray(res["poly"])[:, 0].mean() * 640), 30, delta=6)

    def test_correcting_a_wrong_name_saves_the_right_one(self):
        from silva.vision import eyes, teach

        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        d = Path(tempfile.mkdtemp())
        (d / "training" / "pending").mkdir(parents=True)
        for ext in (".jpg", ".npy"):
            (d / "training" / "pending" / f"outline_2{ext}").write_bytes(b"x")
        (d / "outline.json").write_text(json.dumps({"t": time.time(), "file": "outline_2", "kind": "live", "name": "remote", "pct": 64,
                                                    "sig": [1.0] * 66, "unit": [], "poly": [[0.1, 0.1]], "center": [0.1, 0.1],
                                                    "until": time.time() + 5}))
        with mock.patch.object(eyes, "VDIR", d), mock.patch.object(eyes, "TRAINING", d / "training"), \
                mock.patch.object(eyes, "running", lambda: True), mock.patch.object(teach, "_reload", lambda: None):
            self.assertTrue(teach.handle(A(), "no, that's my microphone"))
        self.assertTrue((d / "training" / "things" / "my_microphone").exists())
        self.assertIn("not a remote", said[-1])
        self.assertEqual(json.loads((d / "outline.json").read_text())["name"], "my microphone")

    def test_move_it_here_phrases(self):
        from silva.vision import teach

        for line in ("move it to what i'm pointing at", "move the outline here", "put it there", "outline this instead",
                     "no, look at that one"):
            self.assertTrue(teach._MOVE_HERE.match(line), line)
        self.assertFalse(teach._MOVE_HERE.match("move the couch"))


class Round20PhraseTests(unittest.TestCase):
    def test_pointing_and_naming_phrases(self):
        from silva.vision import teach

        self.assertTrue(teach._WHATS_THAT.match("what is this that i'm pointing at"))
        self.assertEqual(teach._POINT_NAME.match("what i'm pointing at right now is the microphone, not a remote").group("what"), "microphone")
        self.assertTrue(teach._NOT_HAND.match("not my hand, what i'm pointing at"))

    def test_plain_mirror_and_closing(self):
        from silva.vision import eyes

        for t in ("make the mirror basic", "get rid of the objects", "get rid of everything on the mirror"):
            self.assertTrue(eyes._PLAIN_ON.match(t), t)
        self.assertTrue(eyes._PLAIN_OFF.match("show everything again"))
        self.assertFalse(eyes._PLAIN_ON.match("clear the drawing"))
        self.assertTrue(eyes._HANDS_OFF.match("close the guitar on the visual"))

    def test_pointing_question_is_not_a_screen_capture(self):
        from silva.commands.visual_guide_phrases import match_visual_guide_speech

        self.assertIsNone(match_visual_guide_speech("what is this that I'm pointing at?"))


class Round21NamingTests(unittest.TestCase):
    """Naming what you point at / hold, said any way; "that is correct"; refining "golf ball" to "orange golf ball"."""

    def setUp(self):
        from silva.vision import eyes, teach

        self.eyes, self.teach = eyes, teach
        self.said = []
        said = self.said

        class A:
            def say(self, line, **_k):
                said.append(line)

        self.a = A()
        self.d = Path(tempfile.mkdtemp())
        (self.d / "training" / "pending").mkdir(parents=True)
        self.patches = [mock.patch.object(eyes, "VDIR", self.d), mock.patch.object(eyes, "TRAINING", self.d / "training"),
                        mock.patch.object(eyes, "running", lambda: True), mock.patch.object(teach, "_reload", lambda: None)]
        for p in self.patches:
            p.start()
        teach._LAST.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.teach._LAST.clear()

    def _outline(self, file, name=""):
        for ext in (".jpg", ".npy"):
            (self.d / "training" / "pending" / f"{file}{ext}").write_bytes(b"x")
        (self.d / "outline.json").write_text(json.dumps({"t": time.time(), "file": file, "kind": "live", "name": name, "pct": 50,
                                                         "sig": [1.0] * 66, "unit": [], "poly": [[0.1, 0.1]], "center": [0.3, 0.4],
                                                         "until": time.time() + 5}))

    def test_said_any_way_while_pointing(self):
        self._outline("outline_7")
        self.assertTrue(self.teach.handle(self.a, "this, when i'm pointing it, is a microphone"))
        metas = [json.loads(p.read_text()) for p in (self.d / "training" / "things" / "microphone").glob("*.json")]
        self.assertEqual(metas[0]["at"], [0.3, 0.4])  # where it is, so something somewhere else isn't called a microphone
        # a correction after it's saved moves that look to the right name
        self.assertTrue(self.teach.handle(self.a, "this is the microphone boom arm that is on"))
        self.assertTrue(list((self.d / "training" / "things" / "microphone_boom_arm").glob("*.jpg")))
        self.assertFalse(list((self.d / "training" / "things" / "microphone").glob("*.jpg")))
        self.assertIn("not a microphone", self.said[-1])

    def test_that_is_correct_is_not_a_name(self):
        self._outline("outline_8", name="microphone")
        self.assertTrue(self.teach.handle(self.a, "that is correct"))
        self.assertTrue((self.d / "training" / "things" / "microphone").exists())
        self.assertFalse((self.d / "training" / "things" / "correct").exists())
        self.assertTrue(self.teach.handle(self.a, "this is still the same microphone"))
        self.assertFalse((self.d / "training" / "things" / "still_the_same_microphone").exists())

    def test_golf_ball_becomes_orange_golf_ball(self):
        folder = self.d / "training" / "things" / "golf_ball"
        folder.mkdir(parents=True)
        for ext in (".jpg", ".npy"):
            (folder / f"5{ext}").write_bytes(b"x")
        (folder / "5.json").write_text(json.dumps({"name": "golf ball"}))
        self.teach.remember_save("golf ball", "golf_ball/5")
        self.assertTrue(self.teach.handle(self.a, "that's an orange goat ball"))
        self.assertTrue((self.d / "training" / "things" / "orange_golf_ball" / "5.jpg").exists())
        self.assertEqual(self.teach._LAST["name"], "orange golf ball")


class HandZoomTests(unittest.TestCase):
    def test_finds_the_ball_not_the_hand(self):
        import cv2
        import numpy as np

        if not hasattr(cv2, "grabCut") or isinstance(cv2.grabCut, mock.Mock) or type(np).__name__ != "module":
            self.skipTest("needs the real OpenCV")
        from silva.vision import vision as V

        P = [(0, 0), (-.35, -.15), (-.6, -.4), (-.75, -.65), (-.8, -.85), (-.3, -.95), (-.35, -1.3), (-.38, -1.5), (-.4, -1.65),
             (0, -1.0), (0, -1.38), (0, -1.6), (0, -1.75), (.25, -.95), (.28, -1.3), (.3, -1.5), (.3, -1.62), (.45, -.8), (.5, -1.08),
             (.52, -1.25), (.53, -1.38)]
        img = np.full((360, 640, 3), (70, 80, 90), np.uint8)
        pts = np.array([(330 + x * 80, 300 + y * 80) for x, y in P], np.float32)
        for a, b in V._BONES:
            cv2.line(img, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), (120, 150, 205), 17)
        cv2.fillConvexPoly(img, cv2.convexHull(pts[[0, 1, 5, 9, 13, 17]].astype(np.int32)), (118, 148, 200))
        empty = img.copy()
        cv2.circle(img, (305, 215), 34, (20, 120, 245), -1)

        class E(V.Eyes):
            def __init__(self, im):
                self.full_frame = self.last_frame = im

        found = E(img).object_in_hand(img.shape, {"pts": pts})
        self.assertIsNotNone(found)
        x0, y0, x1, y1 = found["box"]
        self.assertTrue(255 < x0 < 285 and 160 < y0 < 195 and 330 < x1 < 360 and 240 < y1 < 270, found["box"])
        self.assertIsNone(E(empty).object_in_hand(empty.shape, {"pts": pts}))  # an empty hand isn't a golf ball


class Round22InstrumentTests(unittest.TestCase):
    """Your own strings (pull a line out with a pinch), playing them, naming the instrument, and real sound."""

    def test_pull_out_a_string_then_swipe_it(self):
        st = hp.Strings()
        st.custom("guitar")
        played = []
        with mock.patch.object(hp, "play", lambda hz, loud=0.7, kind="guitar": played.append((hz, kind))):
            st.update([hand(OPEN, (0.2, 0.2), "pinch")], 0.05)
            st.update([hand(PINCH, (0.2, 0.2), "pinch")], 0.05)
            for k in range(1, 8):  # a slanted line
                st.update([hand(PINCH, (0.2 + 0.07 * k, 0.2 + 0.05 * k), "pinch")], 0.05)
            st.update([hand(OPEN, (0.69, 0.55), "pinch")], 0.05)
            self.assertEqual(len(st.strings), 1)
            self.assertEqual(len(played), 1)  # it rings when you make it
            played.clear()
            for x, y in ((0.55, 0.25), (0.5, 0.35), (0.45, 0.45)):  # swipe across the slanted string
                st.update([hand(OPEN, (x, y))], 0.05)
        self.assertEqual(len(played), 1)
        st.undo()
        self.assertEqual(st.strings, [])

    def test_longer_strings_are_lower(self):
        self.assertLess(hp.length_note(0.8), hp.length_note(0.2))

    def test_instrument_names_change_the_sound(self):
        self.assertEqual(hp.kind_of("my sky harp"), "harp")
        self.assertEqual(hp.kind_of("thing"), "guitar")
        self.assertFalse(np.array_equal(hp.pluck_wave(110, kind="harp")[:500], hp.pluck_wave(110, kind="banjo")[:500]))

    def test_sound_is_really_played_on_windows(self):
        added = []
        with mock.patch.object(hp.sys, "platform", "win32"), mock.patch.object(hp.MIXER, "add", added.append):
            hp.play(220, 0.7, "guitar")
        self.assertEqual(len(added), 1)
        self.assertGreater(float(np.abs(added[0]).max()), 0.1)

    def test_mixer_mixes_notes_into_the_stream(self):
        m = hp.Mixer()
        m.channels = 2
        m.voices = [[np.ones(300, np.float32) * 0.5, 0], [np.ones(100, np.float32) * 0.5, 0]]
        out = np.zeros((256, 2), np.float32)
        m._fill(out, 256, None, None)
        self.assertGreater(out[0, 0], out[200, 0])  # two notes, then one
        self.assertEqual(len(m.voices), 1)

    def test_windows_fallback_plays_a_file_not_memory(self):
        import types

        calls = []
        fake = types.SimpleNamespace(SND_FILENAME=1, SND_ASYNC=2, SND_NODEFAULT=4, SND_MEMORY=8,
                                     PlaySound=lambda what, flags: calls.append((what, flags)))
        m = hp.Mixer()
        with mock.patch.object(hp.sys, "platform", "win32"), mock.patch.dict("sys.modules", {"winsound": fake}):
            m._winsound(np.zeros(100, np.float32))
        self.assertTrue(calls and isinstance(calls[0][0], str) and not calls[0][1] & 8)

    def test_voice_commands(self):
        from silva.vision import eyes

        self.assertTrue(eyes._INSTR_NEW.match("make my own guitar"))
        self.assertTrue(eyes._INSTR_NEW.match("i want to draw guitar strings"))
        self.assertTrue(eyes._INSTR_LOAD.match("bring up my sky harp"))
        self.assertTrue(eyes._STRING_UNDO.match("remove the last string"))


class HandSideTests(unittest.TestCase):
    def test_body_decides_the_side_and_a_mirrored_camera_is_respected(self):
        from silva.vision import vision as V

        class E(V.Eyes):
            def __init__(self):
                self.last_frame = np.zeros((100, 200, 3), np.uint8)
                self.mirrored = False
                self.body_at = time.monotonic()
                kp = [[0, 0, 0]] * 17
                kp[9] = [0.75, 0.5, 0.9]   # left wrist (normal camera: on the picture's right)
                kp[10] = [0.25, 0.5, 0.9]
                self.body_points = [kp]

        pts = np.array([[150 + i * 0.5, 50 - i] for i in range(21)], np.float32)
        e = E()
        hands = [{"side": "Right", "pts": pts}]
        e._sides_from_body(hands)
        self.assertEqual(hands[0]["side"], "Left")
        e.mirrored = True
        hands = [{"side": "Left", "pts": pts}]
        e._sides_from_body(hands)
        self.assertEqual(hands[0]["side"], "Right")


FIST = [(0, 0), (-.3, -.15), (-.45, -.35), (-.4, -.55), (-.3, -.6), (-.22, -.9), (-.3, -.75), (-.25, -.6), (-.2, -.55),
        (0, -.95), (-.05, -.8), (-.05, -.65), (0, -.6), (.2, -.9), (.15, -.75), (.12, -.62), (.1, -.58), (.4, -.8), (.33, -.68),
        (.28, -.58), (.25, -.55)]


class Round26Tests(unittest.TestCase):
    def _line(self, sk, y):
        sk.update([hand(OPEN, (0.3, y), "pinch")])
        for k in range(8):
            sk.update([hand(PINCH, (0.3 + 0.03 * k, y), "pinch")])
        sk.update([hand(OPEN, (0.6, y), "pinch")])

    def test_fist_rubs_out_only_the_line_it_touches(self):
        sk = hp.Sketch()
        self._line(sk, 0.3)
        self._line(sk, 0.7)
        self.assertEqual(len(sk.strokes), 2)
        sk.update([{"side": "Right", "points": [(0.45 + x * 0.07, 0.33 + y * 0.12) for x, y in FIST]}])
        self.assertEqual(len(sk.strokes), 1)

    def test_waving_an_open_hand_wipes_it_all(self):
        sk = hp.Sketch()
        self._line(sk, 0.3)
        with mock.patch.object(hp.time, "monotonic", side_effect=[i * 0.1 for i in range(200)]):
            for k, x in enumerate((0.3, 0.5, 0.3, 0.5, 0.3, 0.5)):
                sk.update([{"side": "Left", "points": [(x + px * 0.07, 0.8 + py * 0.12) for px, py in OPEN]}])
        self.assertEqual(sk.strokes, [])

    def test_volume_and_wiping_by_voice(self):
        from silva.vision import eyes

        self.assertTrue(eyes._VOLUME.match("turn the guitar down"))
        self.assertTrue(eyes._VOLUME.match("set the guitar volume to 30 percent"))
        self.assertFalse(eyes._VOLUME.match("turn the volume down"))  # Silva's own volume
        self.assertTrue(eyes._CLEAR.match("get rid of what i drew"))
        played = []
        with mock.patch.object(hp.sys, "platform", "win32"), mock.patch.object(hp.MIXER, "add", played.append):
            hp.VOLUME[0] = 0.0
            hp.play(220)
            self.assertEqual(played, [])  # muted
            hp.VOLUME[0] = 0.5
            hp.play(220, 1.0)
            self.assertAlmostEqual(float(abs(played[0]).max()), 0.5, places=2)
        hp.VOLUME[0] = 0.4
