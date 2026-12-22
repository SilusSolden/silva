"""Her brain (this PC), project questions and render/model choice, and her speaking style."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock


class BrainTests(unittest.TestCase):
    def setUp(self):
        from silva.memory import my_brain

        self.b = my_brain
        p = mock.patch.object(my_brain, "STORE", Path(tempfile.mkdtemp()) / "brain.json")
        p.start()
        self.addCleanup(p.stop)

    def test_many_ways_and_meanings(self):
        self.assertGreater(self.b.count_ways(), 5000)
        cases = {"this is your brain": "yours", "what you see behind me is your brain": "yours", "these are your parts": "yours",
                 "treat it well": "care", "don't overload your brain": "care", "keep your code simple": "care",
                 "i'm planning on getting you a new faster brain soon": "upgrade", "what are you running on": "ask",
                 "your new processor will be a ryzen 9 9950x": "part", "i'm getting you an rtx 5090": "part",
                 "how does the human brain work": "", "my brain hurts": "", "brain freeze": "", "i'm getting you a present": ""}
        for text, want in cases.items():
            self.assertEqual(self.b.intent(text)[0], want, text)

    def test_part_titles(self):
        self.assertEqual(self.b.part_kind("Ryzen 9 9950X")[0], "processor")
        self.assertEqual(self.b.part_kind("RTX 5090")[0], "graphics card")
        self.assertEqual(self.b.part_kind("64GB DDR5 6000")[0], "memory")

    def test_code_that_would_overload_her_is_caught(self):
        self.assertTrue(self.b.code_risks("while True:\n    x += 1"))
        self.assertTrue(self.b.code_risks("import torch\nx = torch.ones(3).cuda()"))
        self.assertFalse(self.b.code_risks("while True:\n    time.sleep(1)\n    break"))
        self.assertFalse(self.b.code_risks("print('hello')"))

    def test_part_goes_on_the_brain_cost_board(self):
        with mock.patch("silva.projects.kinds.fill_cost_board", return_value=("Silva's new brain", 549.0, 1)) as fill:
            got = self.b.add_upgrade_part("Ryzen 9 9950X")
        self.assertEqual(got["board"], "Silva's new brain")
        self.assertEqual(fill.call_args.args[1][0]["role"], "Brain core (processor)")


class ProjectTests(unittest.TestCase):
    def test_phrases(self):
        from silva.projects import ask_phrases as a

        ways = a.count_ways()
        self.assertGreater(sum(ways.values()), 5000)
        self.assertEqual(a.intent("what's wrong with it"), "review")
        self.assertEqual(a.intent("any weak points"), "review")
        self.assertEqual(a.intent("tell me about the project"), "info")
        self.assertEqual(a.intent("how do i make it stronger"), "improve")
        self.assertEqual(a.intent("i'd rather it be a 3d render"), "render")
        self.assertEqual(a.intent("make it a 3d model"), "model")
        self.assertEqual(a.intent("the hologram", choosing=True), "model")
        self.assertEqual(a.intent("the hologram"), "")
        self.assertEqual(a.intent("make it bigger"), "")

    def test_review_finds_loose_parts_weak_joints_buckling_and_missing_wheels(self):
        from silva.knowledge import review

        car = {"name": "RC car", "brief": "a small rc car", "parts": [
            {"name": "Chassis", "kind": "print", "material": "PLA", "shapes": [{"type": "box", "size": [150, 10, 80], "pos": [0, 0, 0]}]},
            {"name": "Post", "kind": "print", "material": "PLA", "shapes": [{"type": "box", "size": [4, 120, 4], "pos": [0, 10, 0]}]},
            {"name": "Spoiler", "kind": "print", "material": "PLA", "shapes": [{"type": "box", "size": [60, 3, 20], "pos": [0, 200, 60]}]}]}
        titles = [f["title"] for f in review.review(car)["findings"]]
        self.assertIn("Spoiler isn't attached to anything", titles)
        self.assertIn("No wheels", titles)
        self.assertTrue(any(t.startswith("Weak joint") for t in titles))
        self.assertIn("Post could buckle", titles)
        self.assertEqual(sum(1 for t in titles if t.startswith("Weak joint: Chassis") or t.startswith("Weak joint: Post")), 1)
        self.assertIn("weakest point", review.summary(car))
        self.assertTrue(review.improvements(car))


class StyleTests(unittest.TestCase):
    def setUp(self):
        from silva.conversation import speech_style

        self.s = speech_style
        p = mock.patch.object(speech_style, "STORE", Path(tempfile.mkdtemp()) / "style.json")
        p.start()
        self.addCleanup(p.stop)

    def test_casual_by_default_and_robotic_stays_old(self):
        line = "I understand. Would you like me to purchase it? I will check."
        out = self.s.apply(line, "kevin")
        self.assertNotIn("I understand", out)
        self.assertIn("Want me to buy it", out)
        self.s.set_tone("kevin", "robotic")
        self.assertEqual(self.s.apply(line, "kevin"), line)

    def test_learns_your_words(self):
        for _ in range(3):
            self.s.observe("kevin", "bet, thanks")
        self.assertTrue(self.s.apply("Got it. Done.", "kevin").startswith("Bet"))
        self.assertTrue(self.s.apply("Got it. Done.", "mike").startswith("Got it"))

    def test_tone_switch_and_bad_reaction(self):
        said = []

        class A:
            def _user_id(self):
                return "kevin"

        a = A()
        self.assertTrue(self.s.handle(a, "you sound like a robot", lambda _a, l: said.append(l)))
        self.assertEqual(self.s.tone("kevin"), "casual")
        self.assertTrue(self.s.handle(a, "get more hyped", lambda _a, l: said.append(l)))
        self.assertEqual(self.s.tone("kevin"), "hype")
        self.s.apply("Understood. Done.", "kevin")
        self.assertFalse(self.s.handle(a, "ugh that was too much", lambda _a, l: said.append(l)))
        self.assertEqual(self.s.tone("kevin"), "calm")

    def test_web_learning_only_when_allowed_and_limited(self):
        from silva.memory import learning

        d = Path(tempfile.mkdtemp())
        cfg = {"style_web_learning": False}
        with mock.patch.object(self.s, "load_config", lambda: cfg), mock.patch.object(learning, "PROPOSALS_FILE", d / "p.json"), \
                mock.patch("silva.conversation.live_facts._from_ddgs", return_value=['Instead of "I understand", try "gotcha" or "makes sense".']), \
                mock.patch("silva.gpu_policy.game_in_front", return_value=False), mock.patch("silva.low_power.on", return_value=False), \
                mock.patch("silva.memory.skill_forge.only_when_asked", return_value=False):
            self.assertIsNone(self.s.web_once())
            cfg.update(style_web_learning=True, style_web_per_hour=1)
            self.s._WEB.update(times=[], searched={})
            item = self.s.web_once()
            self.assertIsNotNone(item)
            self.assertEqual(item["kind"], "speech")
            self.assertEqual(item["status"], "pending")  # waits for your yes
            self.assertIsNone(self.s.web_once())  # the hourly limit


if __name__ == "__main__":
    unittest.main()


class RoundTenTests(unittest.TestCase):
    def test_questions_become_separate_tasks(self):
        from silva.conversation import multi_task as m

        self.assertEqual(m.split("what's the weather and what time is it"), ["what's the weather", "what time is it"])
        self.assertEqual(m.split("how are you? what are you doing?"), ["how are you", "what are you doing"])
        self.assertEqual(m.split("what's the weather, what time is it, and go to sleep"),
                         ["what's the weather", "what time is it", "go to sleep"])
        for text in ("what's the difference between cats and dogs", "is it cold and rainy", "me and my brother went out"):
            self.assertEqual(m.split(text), [], text)

    def test_her_ai_system_and_what_she_can_run(self):
        from silva.memory import my_brain as b

        hw = {"cpu": "AMD Ryzen 5 7600X", "threads": 12, "ram_gb": 32.0, "gpu": "NVIDIA GeForce RTX 5070", "vram_gb": 12.0,
              "disk_free_gb": 500, "disk_total_gb": 1000, "checked": 9e12}
        with mock.patch.object(b, "hardware", lambda refresh=False: hw):
            self.assertEqual(b.intent("what ai do you use")[0], "software")
            self.assertEqual(b.intent("explain your brain in detail"), ("software", "detail"))
            self.assertEqual(b.intent("can you run llama 3 70b"), ("canrun", "llama 3 70b"))
            self.assertEqual(b.intent("can you run the dishwasher")[0], "")
            self.assertTrue(b.can_run("llama 3 70b").split(": ", 1)[1].startswith("No"))
            self.assertTrue(b.can_run("a 7b model").split(": ", 1)[1].startswith("Yes"))
            self.assertIn("Whisper", b.explain_ai())
            self.assertIn("Ollama", b.explain_ai(detail=True))

    def test_factorio_is_gone(self):
        import importlib.util

        from silva import stt_offline

        for name in ("silva.games.factorio_coop", "silva.commands.coop_handler", "silva.commands.game_lessons",
                     "silva.commands.factorio_unfreeze", "silva.commands.factorio_video_frames"):
            self.assertIsNone(importlib.util.find_spec(name), name)
        self.assertNotIn("factorio", stt_offline._FEATURE_WORDS.lower())
        from silva.memory import skill_forge

        self.assertFalse([f for f in skill_forge._own_code_facts() if "factorio" in f["text"].lower()])
