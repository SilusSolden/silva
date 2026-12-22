"""Silva's eyes: answers read from state.json, and which phrases belong to the eyes."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from silva.vision import eyes


def _state(**over) -> dict:
    data = {
        "ok": True, "paused": False, "time": time.time(), "seq": 9, "frame": {"w": 640, "h": 360},
        "people": [{"id": 1, "name": "Kevin", "known": True, "owner": True, "match": 0.7, "face": [0.4, 0.2, 0.55, 0.5], "moving": False}],
        "bodies": 1,
        "hands": [{"side": "Right", "box": [0.2, 0.5, 0.3, 0.7], "gesture": "open hand", "fingers": 5, "tips": []}],
        "held": [{"label": "cup", "score": 0.8, "box": [0.22, 0.45, 0.3, 0.6], "hand": "Right"}],
        "objects": [], "motion": {"level": 0.0, "moving": False, "where": ""},
        "background": {"things": ["chair", "tv"], "brightness": 0.3, "light": "dim"}, "missing": {},
    }
    data.update(over)
    return data


class _Assistant:
    def __init__(self) -> None:
        self.lines = []

    def say(self, line, interruptible=True):
        self.lines.append(line)


class VisionAnswerTests(unittest.TestCase):
    def test_holding(self):
        self.assertEqual(eyes.answer_holding(_state()), "You're holding a cup in your right hand.")
        self.assertIn("can't see your hands", eyes.answer_holding(_state(hands=[], held=[])))

    def test_who(self):
        with mock.patch.object(eyes, "_owner_name", return_value="Kevin"):
            self.assertEqual(eyes.answer_who(_state()), "Just you, Kevin.")
            two = _state(people=_state()["people"] + [{"id": 2, "name": "", "known": False, "owner": False, "match": 0.1,
                                                         "face": [0.1, 0.1, 0.2, 0.3], "moving": False}])
            self.assertIn("someone I don't recognise", eyes.answer_who(two))
            self.assertEqual(eyes.answer_who(_state(people=[], bodies=0), "can you see me"), "No, I can't see you right now.")

    def test_background_and_fingers(self):
        self.assertIn("a chair and a tv", eyes.answer_background(_state()))
        self.assertEqual(eyes.answer_fingers(_state()), "5 fingers.")


class VisionRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self.tmp.name) / "state.json"
        self.state_file.write_text(json.dumps(_state()), encoding="utf-8")
        self.patches = [mock.patch.object(eyes, "STATE", self.state_file),
                        mock.patch.object(eyes, "running", return_value=True),
                        mock.patch.object(eyes, "_owner_name", return_value="Kevin")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_questions_are_answered_from_the_state_file(self):
        a = _Assistant()
        self.assertTrue(eyes.handle(a, "what am I holding"))
        self.assertTrue(eyes.handle(a, "who is here"))
        self.assertEqual(a.lines, ["You're holding a cup in your right hand.", "Just you, Kevin."])

    def test_other_features_keep_their_phrases(self):
        a = _Assistant()
        for text in ("measure what's on my screen", "what do you see on my screen", "who am i", "open my projects"):
            self.assertFalse(eyes.handle(a, text), text)


if __name__ == "__main__":
    unittest.main()
