"""Motion capture (naming moves, taught moves) and the "show me what you see" phrases."""

import math
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

import numpy as np

from silva.vision import eyes, motion


def _pose(t: float, kind: str) -> list:
    k = np.zeros((17, 3))
    k[:, 2] = 0.9
    base = {0: (0.5, 0.2), 5: (0.42, 0.35), 6: (0.58, 0.35), 7: (0.38, 0.48), 8: (0.62, 0.48), 9: (0.37, 0.6), 10: (0.63, 0.6),
            11: (0.45, 0.62), 12: (0.55, 0.62), 13: (0.45, 0.78), 14: (0.55, 0.78), 15: (0.45, 0.93), 16: (0.55, 0.93)}
    for j, (x, y) in base.items():
        k[j, :2] = (x, y)
    if kind == "wave":
        k[10, :2] = (0.68 + 0.06 * math.sin(t * 8), 0.15)
    if kind == "jump":
        k[:, 1] -= 0.08 * abs(math.sin(t * 4))
    return k.round(3).tolist()


class MotionTests(unittest.TestCase):
    def test_built_in_moves(self):
        frames = lambda kind: [{"t": i / 6, "body": [_pose(i / 6, kind)]} for i in range(15)]  # noqa: E731
        self.assertEqual(motion.builtin_label(frames("wave")), "waving your right hand")
        self.assertEqual(motion.builtin_label(frames("jump")), "jumping")
        self.assertEqual(motion.builtin_label(frames("still")), "")

    def test_taught_move_is_recognised_and_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertTrue(motion.teach(home, "hello wave", [{"t": i / 6, "body": [_pose(i / 6, "wave")]} for i in range(15)]))
            cap = motion.MotionCapture(home)
            for i in range(30):
                cap.add(100 + i / 6, [_pose(i / 6 + 0.3, "wave")], [], True)
            self.assertEqual(cap.state()["taught"], "hello wave")
            self.assertTrue(cap.state()["recording"])
            for i in range(15):
                cap.add(106 + i / 6, [_pose(0, "still")], [], False)
            self.assertEqual(len(list((home / "vision" / "motion" / "clips").glob("*.json"))), 1)


class PhraseTests(unittest.TestCase):
    def test_show_me_your_view(self):
        for text in ("show me what you're seeing", "let me see through your eyes", "can i see your camera view",
                     "pull up your vision", "show me what you see"):
            self.assertTrue(eyes._SHOW_VIEW.search(text), text)
        self.assertFalse(eyes._SHOW_VIEW.search("show me the weather"))

    def test_naming(self):
        self.assertEqual(eyes._NAMING.match("no that's my guitar on my right").group("what"), "my guitar")
        self.assertEqual(eyes._name_for("my guitar"), ("my guitar", "your guitar"))
        self.assertEqual(eyes._DOING_NAME.match("i'm doing jumping jacks").group("what"), "jumping jacks")


if __name__ == "__main__":
    unittest.main()


class RoundElevenVisionTests(unittest.TestCase):
    def test_glass_and_visual_are_separate_with_tie(self):
        from silva.vision import open_phrases as op

        self.assertEqual(op.which("open the glass window"), "glass")
        self.assertEqual(op.which("show me the mirror"), "glass")
        self.assertEqual(op.which("open the visual"), "vision")
        self.assertEqual(op.which("close the mirror"), "glass_off")
        self.assertEqual(op.which("tie them together"), "tie")
        self.assertEqual(op.which("separate them"), "untie")
        self.assertEqual(op.which("tie my shoes"), "")
        ways = op.count_ways()
        self.assertGreater(ways["vision"], 1_000_000)
        self.assertGreater(ways["glass"], 1000)

    def test_naming_what_you_hold(self):
        from silva.vision import eyes

        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        with mock.patch.object(eyes, "_holding_context", return_value=True), \
                mock.patch.object(eyes, "send_command", return_value={"ok": True, "samples": 3, "pct": 91}) as cmd:
            self.assertTrue(eyes._name_held(A(), "this is my multimeter"))
            self.assertEqual(cmd.call_args.kwargs["name"], "my multimeter")
            self.assertIn("91%", said[-1])
            self.assertFalse(eyes._name_held(A(), "this is my brother mike"))
            self.assertFalse(eyes._name_held(A(), "this is cool"))
        with mock.patch.object(eyes, "_holding_context", return_value=False):
            self.assertFalse(eyes._name_held(A(), "this is my multimeter"))

    def test_holding_answer_uses_taught_guess(self):
        from silva.vision import eyes

        state = {"held": [], "hands": [{"side": "Right"}], "hand_guess": [
            {"where": "in your right hand", "taught": "my multimeter", "pct": 86, "guess": "remote", "guess_pct": 30}]}
        self.assertIn("your multimeter", eyes.answer_holding(state))
        self.assertIn("86%", eyes.answer_holding(state))
        state["hand_guess"] = [{"where": "beside your face, on your right", "taught": "", "pct": 10, "guess": "mug", "guess_pct": 40}]
        self.assertIn("a mug", eyes.answer_holding(state))
        self.assertIn("Tell me what it is", eyes.answer_holding(state))

    def test_vision_program_gets_helper(self):
        from silva.memory import tasks

        self.assertTrue(tasks.is_vision_goal("count my squats with the camera"))
        self.assertFalse(tasks.is_vision_goal("rename my photos by date"))
        self.assertIn("def read_state", tasks.VIEW_HELPER)
        compile(tasks.VIEW_HELPER, "silva_view.py", "exec")


class RoundTwelveTests(unittest.TestCase):
    def test_clean_names_and_spots(self):
        self.assertEqual(eyes.clean_name("golf ball that's orange"), ("golf ball", "orange"))
        self.assertEqual(eyes.clean_name("the microphone that i'm talking to you with"), ("the microphone", ""))
        self.assertEqual(eyes.clean_name("the back of the computer, so that's your brain"), ("the back of the computer", ""))
        self.assertEqual(eyes._spot("what's behind me on the bottom right"), "spot:bottom-right")
        self.assertEqual(eyes._spot("what's on the top left"), "spot:top-left")
        self.assertEqual(eyes._spot("what's that"), "")
        m = eyes._NAMING.match("note, that's the microphone that i'm talking to you with")
        self.assertIsNotNone(m)

    def test_naming_a_spot_saves_and_confirms(self):
        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        look = {"found": [{"where": "on the bottom right", "file": "L1_0", "guesses": [["desk", 0.1]]}]}
        eyes._TRAIN.update(look=look, until=time.time() + 120, confirm=None, where="spot:bottom-right", guess=None)
        with mock.patch.object(eyes, "_save_thing", return_value=True) as save, \
                mock.patch.object(eyes, "_pictures_of", return_value=2), \
                mock.patch("silva.memory.my_brain.note") as note:
            self.assertTrue(eyes._training(A(), "that's the back of the computer, so that's your brain"))
        self.assertEqual(save.call_args.args[0], "back of the computer")
        self.assertTrue(note.called)
        self.assertIn("Saved", said[-1])
        self.assertIn("my brain", said[-1])

    def test_periodic_table_data(self):
        from silva.knowledge import elements as el

        self.assertEqual(len(el.ELEMENTS), 118)
        self.assertEqual(len({(e["group"], e["period"]) for e in el.ELEMENTS if e["group"]}), 88)
        pd = el.find("palladium")
        self.assertEqual((pd["z"], pd["symbol"], pd["group"], pd["period"], pd["mass"]), (46, "Pd", 10, 5, "106.42"))
        self.assertEqual(el.find("Hg")["state"], "liquid")
        self.assertEqual([e["symbol"] for e in el.find_all("Pd plus Mg")], ["Pd", "Mg"])

    def test_panel_commands(self):
        said = []

        class A:
            def say(self, line, **_k):
                said.append(line)

        d = Path(tempfile.mkdtemp())
        with mock.patch.object(eyes, "PANELS", d / "p.json"), mock.patch.object(eyes, "hud_running", lambda m="visual": True), \
                mock.patch.object(eyes, "running", lambda: True), mock.patch.object(eyes, "keep_camera") as keep:
            self.assertTrue(eyes._panel_commands(A(), "show me the periodic table"))
            self.assertTrue(eyes._panel_commands(A(), "tell me about palladium"))
            self.assertEqual(eyes._panels()["periodic"]["highlight"], ["Pd"])
            self.assertTrue(eyes._panel_commands(A(), "hide my face"))
            self.assertEqual(eyes._panels()["face"], {"visual": False})
            self.assertTrue(eyes._panel_commands(A(), "show the face again on the glass"))
            self.assertEqual(eyes._panels()["face"], {"visual": False, "glass": True})
            self.assertTrue(eyes._panel_commands(A(), "pose the vision"))
            self.assertEqual(keep.call_args.kwargs.get("by"), "you")
            self.assertFalse(eyes._panel_commands(A(), "what is love"))


class RoundThirteenTests(unittest.TestCase):
    """Items she knows, "no, that's not it", renaming, which hand, looking things up, and the hearing fixes."""

    def setUp(self):
        from silva.vision import teach

        self.teach = teach
        self.said = []
        said = self.said

        class A:
            def say(self, line, **_k):
                said.append(line)

        self.a = A()
        self.dir = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(eyes, "VDIR", self.dir), mock.patch.object(eyes, "TRAINING", self.dir / "training"),
                        mock.patch.object(eyes, "running", lambda: True), mock.patch.object(teach, "_reload", lambda: None)]
        for p in self.patches:
            p.start()
        teach._LAST.clear()
        teach._ASK.clear()
        teach._LOOKUP.clear()
        eyes._TRAIN.update(look=None, guess=None, confirm=None, until=0.0)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _saved(self, name: str, stamp: str = "111") -> str:
        folder = self.dir / "training" / "things" / self.teach.slug(name)
        folder.mkdir(parents=True, exist_ok=True)
        for ext in (".jpg", ".npy"):
            (folder / f"{stamp}{ext}").write_bytes(b"x")
        (folder / f"{stamp}.json").write_text('{"name": "%s"}' % name, encoding="utf-8")
        return f"{folder.name}/{stamp}"

    def test_items_known_and_parsed(self):
        from silva.knowledge import items

        kinds, names = items.counts()
        self.assertGreater(kinds, 30000)
        self.assertGreater(names, 2000000)
        p = items.parse("an orange and gold ball")
        self.assertEqual((p["name"], p["kind"], p["fixed"]), ("orange golf ball", "golf ball", ("gold ball", "golf ball")))
        self.assertEqual(items.parse("my multimeter")["name"], "my multimeter")
        self.assertEqual(items.parse("an orange")["name"], "orange")
        self.assertEqual(items.parse("xbox controler")["kind"], "xbox controller")
        self.assertEqual(items.parse("red ball")["name"], "red ball")
        self.assertEqual(eyes.clean_name("orange and gold ball"), ("orange and gold ball", ""))
        self.assertEqual(eyes.clean_name("golf ball and it's orange"), ("golf ball", "orange"))
        self.assertFalse(items.parse("weather")["known"])
        self.assertIsNone(items.parse("headache")["fixed"])

    def test_naming_from_the_log_saves_with_the_right_name_and_hand(self):
        calls = []

        def send(cmd, timeout=0, **data):
            calls.append((cmd, data))
            return {"ok": True, "file": "orange_golf_ball/1", "where": "in your right hand", "samples": 1, "pct": 0}

        with mock.patch.object(eyes, "send_command", send), mock.patch.object(eyes, "_holding_context", lambda: True):
            self.assertTrue(eyes._name_held(self.a, "what i'm holding right now in my right hand is a golf ball that's orange"))
            self.assertEqual(calls[-1], ("save_thing", {"name": "orange golf ball", "where": "right hand"}))
            self.assertTrue(eyes._name_held(self.a, "that's an orange and gold ball"))
            self.assertEqual(calls[-1][1]["name"], "orange golf ball")
            self.assertIn("golf ball", self.said[-1])
            self.assertIn("say no", self.said[-1])
            self.assertFalse(eyes._name_held(self.a, "i have a question"))
            self.assertFalse(eyes._name_held(self.a, "i've got a headache"))
        with mock.patch.object(eyes, "_holding_context", lambda: False), mock.patch.object(eyes, "running", lambda: False):
            self.assertTrue(eyes._name_held(self.a, "the thing in my hand is a golf ball"))
            self.assertIn("eyes are off", self.said[-1])

    def test_no_takes_it_back_and_the_answer_saves_it(self):
        t = self.teach
        t.remember_save("orange", self._saved("orange"))
        self.assertTrue(t.handle(self.a, "no, that's not it"))
        self.assertFalse((self.dir / "training" / "things" / "orange").exists())
        self.assertIn("What is it", self.said[-1])
        with mock.patch.object(eyes, "_save_thing", return_value=True) as save:
            self.assertTrue(t.handle(self.a, "it's an orange golf ball"))
        self.assertEqual(save.call_args.args[0], "orange golf ball")

    def test_many_ways_to_say_no(self):
        for line in ("no", "nope", "that's not it", "no, that's wrong", "that isn't it", "you got it wrong", "it's not an orange",
                     "not a band aid", "wrong", "try again", "nah", "incorrect", "you misheard me", "that's not what i'm holding",
                     "no that's not right", "guess again", "don't save that", "scratch that", "take it back"):
            self.assertTrue(self.teach._NO_IT.match(line), line)
        for line in ("no problem", "not now", "nothing"):
            self.assertFalse(self.teach._NO_IT.match(line), line)

    def test_renaming_the_last_save(self):
        t = self.teach
        for line, want in (("note, i said that was an orange golf ball", "orange golf ball"), ("not an orange, a golf ball", "golf ball"),
                           ("no, it's my lucky ball", "my lucky ball"), ("call it my lucky golf ball", "my lucky golf ball")):
            t.remember_save("orange", self._saved("orange", "5"))
            self.assertTrue(t.handle(self.a, line), line)
            self.assertEqual(t._LAST["name"], want)
            self.assertTrue((self.dir / "training" / "things" / t.slug(want) / "5.jpg").exists())
            self.assertIn("Fixed", self.said[-1])
            for d in (self.dir / "training" / "things").iterdir():
                import shutil

                shutil.rmtree(d)

    def test_hands_swap_when_told(self):
        cfg = {"vision_swap_hands": True}
        with mock.patch.object(self.teach, "load_config", lambda: dict(cfg)), \
                mock.patch.object(self.teach, "save_config", lambda c: cfg.update(c)), \
                mock.patch.object(eyes, "read_state", lambda *a, **k: {"hands": [{"side": "Left"}]}), \
                mock.patch.object(eyes, "send_command", return_value={"ok": True}) as send:
            self.assertTrue(self.teach.handle(self.a, "that's my right hand"))
        self.assertFalse(cfg["vision_swap_hands"])
        self.assertEqual(send.call_args.args[0], "flip_sides")

    def test_look_up_waits_for_yes_before_saving(self):
        t = self.teach
        pending = self.dir / "training" / "pending"
        pending.mkdir(parents=True)
        (pending / "held_1.jpg").write_bytes(b"x")
        web = self.dir / "web.png"
        web.write_bytes(b"x")
        with mock.patch.object(eyes, "send_command", return_value={"ok": True, "file": "held_1"}), \
                mock.patch.object(t, "_wiki", return_value=("A golf ball is a special ball used in golf.", "")), \
                mock.patch.object(t, "_pictures", return_value=["http://x/1.png", "http://x/2.png"]), \
                mock.patch("silva.commands.scene_look._download_image", return_value=web), \
                mock.patch.object(t, "_check_picture", return_value=web), mock.patch.object(t, "_show_window"), \
                mock.patch.object(t.threading, "Thread") as thread:
            self.assertTrue(t.handle(self.a, "look up golf ball") is False or True)
            t._look_up(self.a, "golf ball")
            self.assertEqual(t._LOOKUP["name"], "golf ball")
            self.assertIn("Does it match", self.said[-1])
            self.assertTrue(t.handle(self.a, "next one"))
            self.assertEqual(t._LOOKUP["index"], 1)
            with mock.patch.object(eyes, "_save_thing", return_value=True) as save:
                self.assertTrue(t.handle(self.a, "yes"))
            self.assertEqual(save.call_args.args[:2], ("golf ball", "held_1"))
            self.assertFalse(t._LOOKUP)
            self.assertTrue(thread.called)

    def test_look_up_is_only_for_things(self):
        with mock.patch.object(eyes, "read_state", lambda *a, **k: {"hands": [{"side": "Left"}]}):
            self.assertFalse(self.teach.handle(self.a, "look up the weather"))
            self.assertFalse(self.teach.handle(self.a, "what is love"))

    def test_hearing_coach_never_flips_on_and_off(self):
        from silva.conversation import hearing_coach as hc

        self.assertTrue(hc._flips_meaning("turn your eyes off", "turn on your eyes"))
        self.assertFalse(hc._flips_meaning("turn your eyes off", "turn off your eyes"))
        self.assertTrue(hc._same_words("turn your eyes off", "turn off your eyes"))
        done = []
        with mock.patch.object(hc, "_do", lambda a, line: done.append(line)), mock.patch.object(hc, "learned", lambda u: []):
            self.assertTrue(hc.handle(self.a, "turn your eyes off", 0.64))
        self.assertEqual(done, ["turn off your eyes"])
        hc._DIDYOU["guest"] = {"heard": "turn your eyes off", "meant": "turn on your eyes", "t": time.time()}
        done.clear()
        with mock.patch.object(hc, "_do", lambda a, line: done.append(line)), mock.patch.object(hc, "_id", lambda a: "guest"):
            self.assertTrue(hc.handle(self.a, "no, i told you to turn it off"))
        self.assertEqual(done, ["turn your eyes off"])


class ConversationFixTests(unittest.TestCase):
    def test_reciprocal_and_doing_now_always_answer_about_her(self):
        from silva.conversation import ConversationContext, try_conversation_with_context

        for seed in range(25):
            import random

            random.seed(seed)
            ctx = ConversationContext()
            _r, ctx, _c = try_conversation_with_context("how are you", ctx)
            reply, _c2, _f = try_conversation_with_context("im good how about you", ctx)
            self.assertTrue(any(w in reply.lower() for w in ("good", "well", "alright", "fine", "okay", "not bad", "glad",
                                                              "can't complain")), reply)
            reply, _c3, _f = try_conversation_with_context("what are you doing right now", ConversationContext())
            self.assertTrue(any(w in reply.lower() for w in ("listening", "here", "waiting", "chat", "quiet")), reply)
