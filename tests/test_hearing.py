"""Hearing coach, noise cleaner, open phrases, sleep suggestions and learning from chat."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np


class FakeAssistant:
    def __init__(self):
        self.said, self.ran, self._asleep = [], [], False

    def say(self, line, **_k):
        self.said.append(line)

    def _user_id(self):
        return "kevin"

    def _handle_input(self, line, _phrase_retry=False):
        self.ran.append(line)
        return True


class CoachTests(unittest.TestCase):
    def setUp(self):
        from silva.conversation import hearing_coach as hc
        from silva.memory import learning

        self.hc, self.learning = hc, learning
        d = Path(tempfile.mkdtemp())
        for p in (mock.patch.object(hc, "STORE", d / "learned.json"), mock.patch.object(learning, "PROPOSALS_FILE", d / "p.json"),
                  mock.patch.object(learning, "write_code", lambda rows=None: None),
                  mock.patch.object(hc, "just_typed", lambda: False)):
            p.start()
            self.addCleanup(p.stop)
        hc._RECENT.clear(), hc._WAIT.clear(), hc._DIDYOU.clear()
        self.a = FakeAssistant()

    def line(self, text, conf=0.9):
        done, used = self.hc.gate(self.a, text)
        if not done:
            self.a._hearing_gate_seen = None
        return done, used

    def test_i_said_runs_it_asks_and_saves_only_after_yes(self):
        self.line("sweet mode")
        done, _ = self.line("I said, sleep mode.")
        self.assertTrue(done)
        self.assertEqual(self.a.ran, ["sleep mode"])
        self.assertIn('when I hear "sweet mode" you mean "sleep mode"', self.a.said[-1])
        self.assertEqual(self.hc.learned("kevin"), [])  # nothing saved yet
        item = self.learning.answer_yes()
        self.assertEqual(item["kind"], "hearing")
        self.assertEqual(self.hc.learned("kevin")[0]["meant"], "sleep mode")
        # next time it's heard right straight away (and only for kevin)
        self.assertEqual(self.hc.repair("sweet mode", "kevin"), "sleep mode")
        self.assertEqual(self.hc.repair("sweet mode", "mike"), "sweet mode")
        self.assertEqual(self.hc.repair("turn on sweet mode now", "kevin"), "turn on sleep mode now")

    def test_no_means_not_saved(self):
        self.line("sweet mode")
        self.line("no I said sleep mode")
        self.learning.answer_no()
        self.assertEqual(self.hc.learned("kevin"), [])

    def test_not_what_i_said_asks_then_uses_the_answer(self):
        self.line("open the craft")
        done, _ = self.line("that's not what I said")
        self.assertTrue(done)
        self.assertIn("What did you say?", self.a.said[-1])
        done, _ = self.line("open the graph")
        self.assertTrue(done)
        self.assertEqual(self.a.ran, ["open the graph"])

    def test_said_not_form(self):
        self.line("call mic")
        self.line("I said Mike, not mic")
        self.assertEqual(self.a.ran, ["mike"])

    def test_normal_talk_is_not_a_correction(self):
        for text in ("I said hello to my mom today", "I said I like pizza", "how are you today", "what did you learn"):
            self.hc._RECENT.clear()
            self.line("tell me a story")
            done, _ = self.line(text)
            self.assertFalse(done, text)
        self.assertEqual(self.a.ran, [])

    def test_did_you_mean_when_unsure(self):
        with mock.patch("silva.stt.last_listen_confidence", lambda: 0.4):
            done, _ = self.line("sleep mood")
        self.assertTrue(done)
        self.assertEqual(self.a.said[-1], "Did you mean sleep mode?")
        done, _ = self.line("yes")
        self.assertEqual(self.a.ran, ["sleep mode"])
        self.assertEqual(self.hc.learned("kevin")[0]["heard"], "sleep mood")  # your yes confirmed it

    def test_sure_lines_are_not_questioned(self):
        with mock.patch("silva.stt.last_listen_confidence", lambda: 0.9):
            done, _ = self.line("sleep mood")
        self.assertFalse(done)

    def test_hint_words(self):
        self.hc.save({"user": "kevin", "heard": "open the craft", "meant": "open the graph"})
        self.assertIn("graph", self.hc.hint_words("kevin"))


class DenoiseTests(unittest.TestCase):
    def test_fan_noise_goes_down_and_clean_mic_is_untouched(self):
        from silva import stt_denoise as d

        sr = 16000
        t = np.arange(sr * 3) / sr
        speech = np.zeros_like(t)
        for a, b, f0 in [(0.3, 0.9, 140), (1.2, 1.8, 180), (2.1, 2.7, 160)]:
            m = (t > a) & (t < b)
            speech[m] = sum(np.sin(2 * np.pi * f0 * k * t[m]) / k for k in range(1, 8)) * 0.12 * np.hanning(m.sum())
        rng = np.random.default_rng(1)
        fan = np.convolve(rng.normal(0, 0.02, len(t)), np.ones(6) / 6, "same")
        x = (speech + fan).astype(np.float32)
        y = d.denoise(x)
        snr = lambda c, n: 10 * np.log10(np.sum(c ** 2) / np.sum((n - c) ** 2))
        self.assertEqual(len(y), len(x))
        self.assertGreater(snr(speech, y), snr(speech, x) + 2)
        quiet = (speech + rng.normal(0, 0.0003, len(t))).astype(np.float32)
        self.assertIs(d.denoise(quiet), quiet)


class OpenPhraseTests(unittest.TestCase):
    def test_many_ways(self):
        from silva.vision import open_phrases as op

        ways = op.count_ways()
        self.assertGreater(ways["vision"], 1000)
        self.assertGreater(ways["hologram"], 1000)
        for text in ("show me what you see", "open the visual", "show me what you're looking at", "spin up the cv feed",
                     "what are you looking at, show me", "can you please bring up the heads up display for me"):
            self.assertEqual(op.which(text), "vision", text)
        for text in ("show me the hologram", "open the 3d model", "launch the 3d viewer please"):
            self.assertEqual(op.which(text), "hologram", text)
        self.assertEqual(op.which("bring up the render"), "render")
        for text in ("turn on your eyes", "show me the weather", "open the planner", "what do you see"):
            self.assertEqual(op.which(text), "", text)


class SleepAndChatTests(unittest.TestCase):
    def test_suggestions_sleep_but_stories_dont(self):
        from silva import wake

        for text in ("I'm good, for now, how about you go to sleep?", "why don't you go to sleep", "okay i want you to go to sleep"):
            self.assertTrue(wake.is_sleep_command(text), text)
        for text in ("my dog likes to go to sleep", "I think I'll go to sleep", "I'm going to sleep now", "she said go to sleep"):
            self.assertFalse(wake.is_sleep_command(text), text)

    def test_small_talk_never_becomes_a_meaning(self):
        from silva.memory import learning

        d = Path(tempfile.mkdtemp())
        with mock.patch.object(learning, "PROPOSALS_FILE", d / "p.json"):
            learning._LAST.update(text="", t=0, chat=None)
            learning.observe("how are you today", chat=True)
            self.assertIsNone(learning.observe("i'm good for now how about you go to sleep", chat=False))

    def test_learn_topics(self):
        from silva.memory import skill_phrases as sp

        self.assertEqual(sp.match("learn how circuit boards are made"), "how circuit boards are made")
        self.assertEqual(sp.match("learn how the circuit diagram works so that you can put things together"), "how the circuit diagram works")
        self.assertEqual(sp.match("learn about solar panels"), "solar panels")


if __name__ == "__main__":
    unittest.main()


class MultiTaskAndVisionTests(unittest.TestCase):
    def test_splits_only_real_command_lists(self):
        from silva.conversation import multi_task as m

        self.assertEqual(m.split("turn off your eyes and go to sleep"), ["turn off your eyes", "go to sleep"])
        self.assertEqual(m.split("go to sleep and turn off your eyes"), ["turn off your eyes", "go to sleep"])
        self.assertEqual(m.split("I want you to open the hologram, take it apart, and then show me the schematic"),
                         ["open the hologram", "take it apart", "show me the schematic"])
        for text in ("me and my brother went to the store", "I like pizza and pasta", "turn off the lights and the tv",
                     "I'm tired and I want to sleep", "rock and roll", "open the planner"):
            self.assertEqual(m.split(text), [], text)

    def test_runs_each_part_in_order(self):
        from silva.conversation import multi_task as m

        ran = []

        class A:
            _asleep = False

            def _handle_input(self, line, _phrase_retry=False):
                ran.append(line)
                return True

        self.assertTrue(m.run(A(), "turn off your eyes and go to sleep"))
        self.assertEqual(ran, ["turn off your eyes", "go to sleep"])

    def test_vision_words_are_not_a_stop(self):
        from silva.interrupt import is_interrupt_command

        self.assertFalse(is_interrupt_command("stop watching me on the visuals"))
        self.assertTrue(is_interrupt_command("stop"))

    def test_what_do_you_see_uses_the_vision_program(self):
        from silva.commands import measurement_handler
        from silva.vision import eyes

        with mock.patch.object(eyes, "describe_now", return_value=("I see Kevin. Around you: a chair.", True)) as live, \
                mock.patch("silva.commands.measurement.capture_for_scene") as old:
            msg, _ = measurement_handler.handle_measurement_speech("kevin", "what are you looking at")
        self.assertTrue(live.called)
        self.assertFalse(old.called)
        self.assertIn("Kevin", msg)
