"""The hearing fixes list: everything she corrects in what she hears, and deleting them one by one."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from silva.conversation import hearing_coach, hearing_fixes, speech_correction
from silva import wake_context


class HearingFixesTests(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(hearing_fixes, "OFF_FILE", d / "off.json"),
                        mock.patch.object(hearing_coach, "STORE", d / "learned.json"),
                        mock.patch.object(speech_correction, "STORE_FILE", d / "mishears.json"),
                        mock.patch.object(speech_correction, "CONFIG_DIR", d)]
        for p in self.patches:
            p.start()
        hearing_fixes._cache = (-1.0, frozenset())
        (d / "mishears.json").write_text(json.dumps({"users": {"kevin": {"blocked": ["what's my local weather"], "pairs": [
            {"wrong": "SCT fillers", "intended": "s t t fillers", "at": "1"}, {"wrong": "SCT fillers", "intended": "s t t fillers", "at": "2"}]}}}))
        hearing_coach.save({"user": "kevin", "heard": "now go to sleep", "meant": "go to sleep"})

    def tearDown(self):
        for p in self.patches:
            p.stop()
        hearing_fixes._cache = (-1.0, frozenset())

    def test_phrase(self):
        self.assertTrue(hearing_fixes.wants_list("list all the ways i told you how to issue commands if you mis hear me"))
        self.assertFalse(hearing_fixes.wants_list("list all commands"))

    def test_lists_everything_once(self):
        rows = hearing_fixes.entries("kevin")
        heard = [r["heard"] for r in rows]
        self.assertIn("now go to sleep", heard)
        self.assertEqual(heard.count("SCT fillers"), 1)  # repeats shown once
        self.assertIn("what's my local weather", heard)
        self.assertTrue(any("wake up" in r["heard"] for r in rows if r["group"] == "built in"))

    def test_delete_yours(self):
        rows = {r["heard"]: r for r in hearing_fixes.entries("kevin")}
        self.assertTrue(hearing_fixes.delete("kevin", rows["now go to sleep"]["id"]))
        self.assertTrue(hearing_fixes.delete("kevin", rows["SCT fillers"]["id"]))
        heard = [r["heard"] for r in hearing_fixes.entries("kevin")]
        self.assertNotIn("now go to sleep", heard)
        self.assertNotIn("SCT fillers", heard)

    def test_turning_off_break_up_wake(self):
        self.assertTrue(wake_context.sounds_like_wake("break up"))
        self.assertTrue(hearing_fixes.delete("kevin", "builtin:" + hearing_fixes.FUZZY_WAKE))
        self.assertFalse(wake_context.sounds_like_wake("break up"))
        self.assertFalse(any(r["id"] == "builtin:" + hearing_fixes.FUZZY_WAKE for r in hearing_fixes.entries("kevin")))  # gone from the list
        hearing_fixes.restore_builtins()
        self.assertTrue(wake_context.sounds_like_wake("break up"))

    def test_turning_off_a_sound_alike(self):
        self.assertIn("silva", wake_context._normalize_stt_mishearings("silver wake up"))
        hearing_fixes.delete("kevin", r"builtin:\bsilver\b")
        self.assertNotIn("silva", wake_context._normalize_stt_mishearings("silver wake up"))
