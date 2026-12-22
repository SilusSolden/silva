"""Her new way of talking, the tone switch fix, and deleting things she learned."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from silva.conversation import fresh_talk as f

_OLD_ROBOTIC = ("What should we talk about next", "Still with this", "I understand.", "Makes sense. What", "I saw:",
                "Does that line up with what you were wondering", "That's nice to hear")
_LINES = ("my code keeps crashing", "I built a catapult today", "I am bored", "that was a dumb answer", "I had pizza for lunch",
          "my mom is visiting tomorrow", "what do you think about electric cars", "I hate mondays", "very good", "ok",
          "I just got back from the gym and I am exhausted", "I want to build a robot arm")


class FreshTalkTests(unittest.TestCase):
    def test_every_voice_answers_what_was_said_without_the_old_lines(self):
        for v in f.VOICES:
            with mock.patch.object(f, "voice", lambda u="guest", v=v: v):
                for line in _LINES:
                    reply = f.reply(line, "t_" + v)
                    self.assertTrue(reply, (v, line))
                    for old in _OLD_ROBOTIC:
                        self.assertNotIn(old, reply, (v, line))
                    self.assertNotIn("{", reply)

    def test_it_reads_what_kind_of_line_it_was(self):
        self.assertEqual(f.read("my code keeps crashing")["kind"], "state")
        self.assertEqual(f.read("I built a catapult today")["topic"], "the catapult")
        self.assertEqual(f.read("I just got back from the gym and I am exhausted")["kind"], "feeling")
        self.assertEqual(f.read("that is not what I said")["kind"], "feedback")
        self.assertEqual(f.read("thank you")["kind"], "old")
        self.assertEqual(f.flip("I am working on it for you"), "you are working on it for me")
        with mock.patch.object(f, "voice", lambda u="guest": "casual"):
            offer = f.reply("my code keeps crashing", "offer").lower()
        self.assertTrue(any(w in offer for w in ("help", "look", "logs")), offer)

    def test_it_does_not_repeat_itself(self):
        with mock.patch.object(f, "voice", lambda u="guest": "casual"):
            replies = [f.reply("I built a catapult today", "rep") for _ in range(5)]
        self.assertGreaterEqual(len(set(replies)), 4)

    def test_voice_follows_her_mood_then_her_tone(self):
        with mock.patch("silva.conversation.attitude.get_attitude", return_value="sassy"):
            self.assertEqual(f.voice("k"), "sassy")
        with mock.patch("silva.conversation.attitude.get_attitude", return_value="calm"), \
                mock.patch("silva.conversation.speech_style.tone", return_value="robotic"):
            self.assertEqual(f.voice("k"), "professional")

    def test_asking_her_not_to_sound_robotic_never_turns_robotic_on(self):
        import re

        from silva.conversation import speech_style as ss

        def pick(text):
            return next((v for p, v in ss._TONE_SWITCH if re.search(p, text)), None)

        self.assertEqual(pick("try to understand how people talk so you dont sound robotic all the time"), "casual")
        self.assertEqual(pick("learn how to speak different ways instead of just speaking robotic"), "casual")
        self.assertEqual(pick("be sassy"), "sassy")
        self.assertEqual(pick("robot mode"), "robotic")


class LearnedListTests(unittest.TestCase):
    def test_everything_she_learned_can_be_deleted(self):
        from silva.conversation import hearing_coach, speech_style
        from silva.memory import learned_list
        from silva.vision import eyes

        d = Path(tempfile.mkdtemp())
        with mock.patch.object(hearing_coach, "STORE", d / "h.json"), mock.patch.object(speech_style, "STORE", d / "s.json"), \
                mock.patch.object(eyes, "TRAINING", d / "training"), mock.patch.object(eyes, "running", lambda: False), \
                mock.patch.object(learned_list, "_code_rows", lambda: []), mock.patch.object(learned_list, "_phrase_rows", lambda u: []):
            hearing_coach.save({"user": "kevin", "heard": "close the visual", "meant": "turn it off"})
            thing = d / "training" / "things" / "orange"
            thing.mkdir(parents=True)
            (thing / "1.jpg").write_bytes(b"x")
            (thing / "1.json").write_text(json.dumps({"name": "orange"}))
            data = speech_style._load()
            speech_style._user(data, "kevin")["avoid"] = ["got it"]
            speech_style._save(data)
            rows = learned_list.everything("kevin")
            self.assertEqual({r["kind"] for r in rows}, {"hearing", "thing", "wording"})
            for row in rows:
                self.assertTrue(learned_list.forget(row["id"], "kevin"), row)
            self.assertEqual(learned_list.everything("kevin"), [])
            self.assertFalse(thing.exists())


class WhatSheLearnedTests(unittest.TestCase):
    def test_she_lists_and_explains_how_she_learned(self):
        from silva.memory import learned_list

        rows = [{"id": "hearing:sweet mode", "kind": "hearing", "title": 'Hear "sweet mode" as "sleep mode"', "detail": "", "t": 1.7e9},
                {"id": "thing:golf_ball", "kind": "thing", "title": "I can see: golf ball", "detail": "3 pictures", "t": 1.7e9}]
        said = []
        with mock.patch.object(learned_list, "everything", lambda u="guest": rows), mock.patch.object(learned_list, "current_user", lambda: "k"):
            self.assertTrue(learned_list.handle(None, "what have you learned?", lambda a, line: said.append(line)))
            self.assertIn("2 things", said[-1])
            self.assertTrue(learned_list.handle(None, "explain number 2", lambda a, line: said.append(line)))
            self.assertIn("How I learned it", said[-1])
            self.assertIn("golf ball", said[-1])
            self.assertFalse(learned_list.handle(None, "explain how a transistor works", lambda a, line: said.append(line)))


class WiringTeacherTests(unittest.TestCase):
    def setUp(self):
        from silva.knowledge import circuits

        self.c = circuits
        self.p = mock.patch.object(circuits, "HOME", Path(tempfile.mkdtemp()))
        self.p.start()
        circuits._ACTIVE.update(slug="", t=0.0)
        self.said = []
        self.say = lambda a, line: self.said.append(line)
        self.show = mock.patch.object(circuits, "show_diagram", return_value=True)
        self.show.start()

    def tearDown(self):
        self.p.stop()
        self.show.stop()

    def test_step_by_step_with_why_and_memory(self):
        c = self.c
        self.assertTrue(c.handle(None, "help me wire an LED and a button", self.say))
        self.assertIn("Step 1 of 8", self.said[-1])
        self.assertTrue(c.handle(None, "why", self.say))
        self.assertIn("No power", self.said[-1])
        c.handle(None, "next", self.say)
        self.assertIn("Step 2 of 8", self.said[-1])
        self.assertTrue(c.handle(None, "stop the wiring guide", self.say))
        self.assertTrue(c.handle(None, "where was I", self.say))
        self.assertIn("Step 2 of 8", self.said[-1])
        self.assertTrue((c.HOME / "led_and_button.png").exists())
        self.assertEqual(c.saved()[0]["at"], 1)

    def test_house_power_is_never_walked_through(self):
        for line in ("help me wire a light switch in the wall", "help me wire my ceiling fan", "how do i wire a 120v outlet",
                     "help me build a tesla coil"):
            self.assertTrue(self.c.handle(None, line, self.say), line)
            self.assertIn("licensed electrician", self.said[-1])

    def test_not_every_help_me_is_wiring(self):
        for line in ("help me make dinner", "help me build a skill for chess", "how do i make pancakes"):
            self.assertFalse(self.c.handle(None, line, self.say), line)

    def test_robot_body_stages(self):
        c = self.c
        self.assertTrue(c.handle(None, "help me build your robot body", self.say))
        self.assertTrue(any("remote body" in s for s in self.said))
        self.assertTrue(any("Robot power system" in s for s in self.said))
        self.assertTrue(c.handle(None, "start the voice stage", self.say))
        self.assertIn("speaker", self.said[-1].lower())
        g = c.active()
        self.assertTrue(any("NEVER connect either speaker wire to GND" in s["do"] for s in g["steps"]))
        for key, make in c.TEMPLATES.items():
            guide = make()
            names = {b[0]: set(b[3]) for b in guide["blocks"]}
            for a, ap, b, bp, _color in guide["wires"]:  # every wire joins pins that exist
                self.assertIn(ap, names[a], (key, a, ap))
                self.assertIn(bp, names[b], (key, b, bp))
