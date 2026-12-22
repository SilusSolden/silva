"""Silva's part designer (sketch -> plate -> 3D), the robot body planner, program power, and coding-mode pass-through."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from silva.projects import cad, designer


class PlateTests(unittest.TestCase):
    def test_triangles_cover_the_sketch_exactly(self):
        outline = cad.round_corners([[0, 0], [100, 0], [100, 60], [0, 60]], 6)
        holes = [cad.circle_points(15, 30, 5), [[40, 15], [80, 15], [60, 45]][::-1]]
        tris = cad.triangulate(outline, holes)
        area = sum(abs(cad._cross(*t)) / 2 for t in tris)
        self.assertAlmostEqual(area, abs(cad._area(outline)) - sum(abs(cad._area(h)) for h in holes), places=3)

    def test_plate_shape_bounds_volume_and_stl(self):
        s = cad.clean_shape({"type": "plate", "outline": [[0, 0], [50, 0], [50, 20], [0, 20]], "holes": [[10, 10, 3]], "t": 4,
                             "plane": "xz", "pos": [0, 0, 0]})
        self.assertEqual(cad.shape_bounds(s), ((0, 0, 0), (50, 4, 20)))
        part = cad.clean_part({"name": "p", "shapes": [s]})
        self.assertAlmostEqual(cad.volume_cm3(part), (1000 - 3.14159 * 9) * 4 / 1000, places=2)
        out = cad.write_stl(part, Path(tempfile.mkdtemp()) / "p.stl")
        self.assertGreater(out.stat().st_size, 1000)

    def test_part_keeps_its_recipe_and_price(self):
        part = cad.clean_part({"name": "x", "design": {"template": "plate"}, "price": 3.5, "search": "M3 standoff"})
        self.assertEqual(part["design"]["template"], "plate")
        self.assertEqual(part["price"], 3.5)


class DesignerTests(unittest.TestCase):
    def test_reference_bracket_is_twin_plates_with_spacers_and_pockets(self):
        parts = designer.build_part("truss bracket", name="Leg")
        self.assertEqual([p["name"] for p in parts], ["Leg (front plate)", "Leg (back plate)", "Leg spacers"])
        plate = parts[0]["shapes"][0]
        self.assertGreaterEqual(len(plate["cuts"]), 6)
        for cut in plate["cuts"]:  # every pocket inside the outline
            self.assertTrue(all(designer._inside(p, plate["outline"]) for p in cut))

    def test_spoken_changes(self):
        recipe = designer.build_part("plate")[0]["design"]
        r, said = designer.change_recipe(recipe, "make it 6 mm thick")
        self.assertEqual(r["params"]["thickness"], 6.0)
        r, said = designer.change_recipe(recipe, "no pockets")
        self.assertEqual(designer.build_part(r["template"], r["params"], r["style"])[0]["shapes"][0]["cuts"], [])
        r, said = designer.change_recipe(recipe, "make it 40 mm longer")
        self.assertEqual(r["params"]["length"], 160.0)
        self.assertEqual(designer.template_for("a servo mount"), "servo mount")
        self.assertEqual(designer.template_for("a bracket like the reference"), "truss bracket")

    def test_dxf(self):
        part = designer.build_part("motor mount")[0]
        text = designer.write_dxf(part, Path(tempfile.mkdtemp()) / "m.dxf").read_text()
        self.assertIn("CIRCLE", text)
        self.assertIn("LWPOLYLINE", text)


class TalkTests(unittest.TestCase):
    def setUp(self):
        from silva.projects import design_talk, store

        self.T, self.store = design_talk, store
        d = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(store, "ROOT", d), mock.patch.object(store, "CURRENT_FILE", d / "current.txt"),
                  mock.patch.object(design_talk, "threading")]
        for p in self.p:
            p.start()
        design_talk._LAST.clear()
        self.said = []
        said = self.said

        class A:
            def say(self, line, **_k):
                said.append(line)

        self.a = A()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def test_design_then_change(self):
        self.assertTrue(self.T.handle(self.a, "design a bracket like the reference"))
        self.assertIn("two plates with spacers", self.said[-1])
        self.assertTrue(self.T.handle(self.a, "make it 6 mm thick"))
        parts = self.store.current()["parts"]
        self.assertTrue(all(s["t"] == 6.0 for p in parts if p["kind"] == "print" for s in p["shapes"]))
        self.assertTrue(self.T.handle(self.a, "more pockets"))
        self.assertFalse(self.T.handle(self.a, "make the weather nice"))
        self.assertFalse(self.T.handle(self.a, "design a program that counts"))

    def test_robot_body_fits_the_budget(self):
        with mock.patch("silva.projects.robot_body.check_prices"):
            self.assertTrue(self.T.handle(self.a, "design a robot body for 500 dollars"))
        project = self.store.current()
        self.assertEqual(project["budget"], 500.0)
        from silva.projects import robot_body

        kind = next(k for k in robot_body.KINDS if k["key"] == project["robot_kind"])
        self.assertLessEqual(robot_body.estimate(kind), 500)
        self.assertTrue(any(p["kind"] == "buy" for p in project["parts"]))
        self.assertTrue(any(p["kind"] == "print" for p in project["parts"]))
        self.assertIn("best fit", self.said[-1])
        self.assertTrue(self.T.is_design_command("design something you can move around on"))


class HoloTests(unittest.TestCase):
    def test_plates_show_their_drawing_lines(self):
        from silva.vision import holo

        model = holo.from_project({"name": "x", "parts": designer.build_part("plate")})
        self.assertEqual(len(model.parts), 1)
        self.assertGreater(len(model.parts[0]["edges"]), 50)


class PowerTests(unittest.TestCase):
    def test_power_commands(self):
        from silva.memory import tasks

        d = Path(tempfile.mkdtemp())
        (d / "mirror_clock").mkdir()
        (d / "mirror_clock" / "program.json").write_text(json.dumps({"goal": "a clock", "version": 1}))
        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        with mock.patch.object(tasks, "KEEP_DIR", d), mock.patch.object(tasks, "load_config", return_value={}):
            # off for now: only a suggestion, nothing changes
            self.assertTrue(tasks.handle_programs(A(), "give my mirror clock 50 percent power"))
            self.assertIn("suggestion", said[-1])
            self.assertEqual(json.loads((d / "mirror_clock" / "program.json").read_text())["power_suggested"], 50)
            self.assertFalse((d / "mirror_clock" / "Open Mirror Clock.bat").exists())
        with mock.patch.object(tasks, "KEEP_DIR", d), mock.patch.object(tasks, "load_config", return_value={"program_power_enabled": True}):
            self.assertEqual(tasks.power_of("mirror_clock"), 10)
            self.assertTrue(tasks.handle_programs(A(), "give my mirror clock 50 percent power"))
            self.assertEqual(tasks.power_of("mirror_clock"), 25)  # capped by the limit for now
            self.assertIn("limit", said[-1])
            bat = (d / "mirror_clock" / "Open Mirror Clock.bat").read_text()
            self.assertIn("SILVA_POWER=25", bat)
            self.assertIn("/affinity", bat)


class CodingModeTests(unittest.TestCase):
    def test_eyes_and_designer_skip_the_tutor(self):
        from silva.commands.coding_tutor import _silva_command_in_coding_mode as passes

        self.assertTrue(passes("show me the periodic table"))
        self.assertTrue(passes("close the mirror"))
        self.assertTrue(passes("design a robot body for 500 dollars"))
        self.assertFalse(passes("how do i add a button"))


class Round24Tests(unittest.TestCase):
    def test_clip_tokenizer_matches_clip(self):
        from silva.vision.clip import Tokenizer

        self.assertEqual(Tokenizer().encode("a photo of a golf ball"), [49406, 320, 1125, 539, 320, 3096, 1069, 49407])

    def test_mirror_size_phrases(self):
        from silva.vision import eyes

        self.assertEqual(eyes._SIZE.match("make the mirror full screen").group("how"), "full screen")
        self.assertTrue(eyes._SIZE.match("shrink the mirror"))
        self.assertTrue(eyes.is_vision_command("make the mirror bigger"))
        self.assertTrue(eyes._CLIP_INSTALL.match("install your bigger vision brain"))

    def test_pieces_colours_and_build_steps(self):
        from silva.projects import components
        from silva.vision import holo

        self.assertEqual(components.colour("hot pink"), "#ff69b4")
        self.assertEqual(components.colour("navy blue"), "#000080")
        self.assertEqual(components.colour("#12ab34"), "#12ab34")
        self.assertEqual(components.piece_for("a tiny camera"), "mini camera")
        self.assertEqual(components.piece_for("tank tracks"), "tracks")
        gear = components.make("gear", teeth=30)
        self.assertEqual(len(gear["shapes"][0]["outline"]), 150)
        parts = [cad.clean_part(designer.build_part("plate", name="Base")[0])]
        cam = components.make("camera")
        components.move(cam, 20, 4, 20)
        parts.append(cam)
        steps = holo.assembly_steps({"parts": parts})
        self.assertEqual(steps[0]["name"], "Base")
        self.assertIn("on top of the Base", steps[1]["text"])


class DesignTalkPiecesTests(TalkTests):
    def test_add_swap_paint_wire_remove(self):
        with mock.patch("silva.projects.robot_body.check_prices"):
            self.T.handle(self.a, "design a robot body for 500 dollars")
        self.assertTrue(self.T.handle(self.a, "add a mini camera on the chassis plate"))
        self.assertTrue(self.T.handle(self.a, "add a gear with 30 teeth"))
        self.assertTrue(self.T.handle(self.a, "use tracks instead of tires"))
        names = [p["name"] for p in self.store.current()["parts"]]
        self.assertIn("Track", names)
        self.assertFalse(any(n.startswith("85 mm rubber wheel") for n in names))
        self.assertTrue(self.T.handle(self.a, "color the chassis hot pink"))
        chassis = next(p for p in self.store.current()["parts"] if p["name"] == "Chassis plate")
        self.assertEqual(chassis["color"], "#ff69b4")
        self.assertTrue(self.T.handle(self.a, "wire it up"))
        self.assertTrue(any(p["name"].startswith("Cable power") for p in self.store.current()["parts"]))
        self.assertTrue(self.T.handle(self.a, "remove the mini camera"))
        self.assertFalse(any("Mini camera" in p["name"] for p in self.store.current()["parts"]))
        self.assertFalse(self.T.handle(self.a, "turn the lights red"))


class IdeasTests(unittest.TestCase):
    def test_ideas_flow(self):
        from silva.memory import tasks

        d = Path(tempfile.mkdtemp())
        said = []

        class A:
            _asleep = False

            def say(self, line, **_k):
                said.append(line)

        prog = d / "my_programs" / "mirror_clock"
        prog.mkdir(parents=True)
        (prog / "main.py").write_text("print('tick')\n")
        (prog / "program.json").write_text(json.dumps({"goal": "a clock", "version": 1, "t": 1}))
        reply = '[{"title": "Alarm", "what": "Beeps at a set time.", "how": "Checks the time each second."}, ' \
                '{"title": "Date", "what": "Shows the date.", "how": "Reads the date once a minute."}]'
        with mock.patch.object(tasks, "TASK_DIR", d / "tasks"), mock.patch.object(tasks, "TASKS_FILE", d / "tasks" / "t.json"), \
                mock.patch.object(tasks, "IDEAS_FILE", d / "tasks" / "ideas.json"), mock.patch.object(tasks, "KEEP_DIR", d / "my_programs"), \
                mock.patch("silva.memory.self_heal._ask_model", return_value=reply), mock.patch.object(tasks, "open_workshop"), \
                mock.patch.object(tasks, "start") as start:
            tasks._STATE.update(busy=False)
            tasks.suggest_ideas(A())
            self.assertIn("Alarm", said[-1])
            self.assertIn("Checks the time", said[-1])
            self.assertTrue(tasks.handle_ideas(A(), "no to number 2"))
            self.assertTrue(tasks.handle_ideas(A(), "add number 1"))
            self.assertEqual(start.call_args.kwargs["base"], "mirror_clock")  # a new version, tested before it replaces anything
            self.assertIn("test mode", said[-1])


class Round25Tests(TalkTests):
    def _robot(self):
        with mock.patch("silva.projects.robot_body.check_prices"):
            self.T.handle(self.a, "design a robot body for 500 dollars")
        return self.store.current()

    def test_wiring_is_plug_to_plug_and_goes_around_parts(self):
        from silva.projects import design_review as R

        parts = self._robot()["parts"]
        wiring = R.auto_wiring(parts)
        self.assertTrue(any(w["to_port"] == "USB-C power" for w in wiring))  # the Pi gets 5 V from the converter
        self.assertTrue(any(w["kind"] == "motor" for w in wiring))
        cables = R.route(parts, wiring)
        self.assertTrue(cables)
        base = R.deck(parts)
        top = R._box(base)[1][1]
        sitting = [R._box(p) for p in parts if p is not base and R.on_robot(p) and abs(R._box(p)[0][1] - top) < 3]
        for cable in cables:  # runs along the deck never go through a part sitting on it
            for seg in cable["shapes"]:
                a, b = seg["from"], seg["to"]
                if abs(a[1] - b[1]) < 0.01 and a[1] < top + 12:
                    mid = [(a[k] + b[k]) / 2 for k in range(3)]
                    for lo, hi in sitting:
                        self.assertFalse(lo[0] + 4 < mid[0] < hi[0] - 4 and lo[2] + 4 < mid[2] < hi[2] - 4, (cable["name"], mid))

    def test_scan_review_and_show_me(self):
        self._robot()
        self.assertTrue(self.T.handle(self.a, "scan it for cooling"))
        self.assertIn("fan", self.said[-1])
        self.assertTrue(self.T.handle(self.a, "what would be good to improve on it"))
        self.assertIn("Would you like me to build number 1", self.said[-1])
        before = len(self.store.current()["parts"])
        self.assertTrue(self.T.handle(self.a, "show me what you mean"))
        self.assertIn("undo", self.said[-1])
        self.assertTrue(self.T.handle(self.a, "undo"))
        self.assertEqual(len(self.store.current()["parts"]), before)

    def test_arm_legs_traction_abilities(self):
        self._robot()
        self.assertTrue(self.T.handle(self.a, "add a robotic arm"))
        self.assertTrue(any("Gripper finger" in p["name"] for p in self.store.current()["parts"]))
        self.assertTrue(self.T.handle(self.a, "use tracks instead of tires"))
        self.assertTrue(self.T.handle(self.a, "add traction to the tracks"))
        self.assertTrue(any(p.get("design", {}).get("traction") for p in self.store.current()["parts"]))
        self.assertTrue(self.T.handle(self.a, "change the tracks into legs so it can walk"))
        names = [p["name"] for p in self.store.current()["parts"]]
        self.assertFalse(any(n.startswith("Track") for n in names))
        self.assertEqual(sum(1 for n in names if n.endswith("knee servo")), 4)
        self.assertTrue(self.T.handle(self.a, "what can it do"))
        self.assertIn("walk on legs", self.said[-1])
        self.assertIn("pick things up", self.said[-1])

    def test_parts_sheet_groups_pieces(self):
        project = self._robot()
        out = designer.parts_sheet(project["parts"], Path(tempfile.mkdtemp()) / "s.png")
        import cv2

        if isinstance(out, Path) and type(cv2).__name__ == "module":  # (needs the real OpenCV)
            self.assertTrue(out.exists())


class OpenWaysTests(unittest.TestCase):
    def test_many_ways_to_open_and_it_opens_after_yes(self):
        from silva.memory import tasks

        self.assertGreater(tasks.open_ways(), 500)
        for line in ("fire up my mirror clock please", "let me see the mirror clock on the mirror", "i wanna try out mirror clock",
                     "can you boot up the mirror clock for me"):
            self.assertEqual(tasks._OPEN.match(line).group("name"), "mirror clock", line)
        self.assertTrue(tasks._OPEN_LAST.search("show me the program you just made"))
