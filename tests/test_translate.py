"""Language stays English until the user sets one, and a video translates only then."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from silva.commands.translate import (
    explicit_language,
    listen_languages,
    set_hear_all,
    set_language_path,
    set_user_language,
    translate_saved_record,
    use_english,
)


class TranslateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        set_language_path(Path(self._tmp.name) / "language.json")

    def tearDown(self):
        set_language_path(None)
        self._tmp.cleanup()

    def test_english_stays_until_the_user_sets_a_language(self):
        self.assertIsNone(explicit_language())
        self.assertEqual(listen_languages(), ["en-US"])
        spoken = set_user_language("spanish")
        self.assertIn("Spanish", spoken)
        self.assertEqual(explicit_language(), "es")
        self.assertEqual(listen_languages()[:2], ["es-ES", "en-US"])
        self.assertEqual(use_english(), "English is the language again. I left the other setting off.")
        self.assertIsNone(explicit_language())
        self.assertEqual(listen_languages(), ["en-US"])

    def test_hearing_other_languages_does_not_replace_english(self):
        set_hear_all(True)
        languages = listen_languages()
        self.assertEqual(languages[0], "en-US")
        self.assertIn("es-ES", languages)
        self.assertIsNone(explicit_language())
        set_hear_all(False)
        self.assertEqual(listen_languages(), ["en-US"])

    def test_saved_video_is_left_alone_until_a_language_is_set(self):
        record = {"about": "Hola amigo", "speech_language": "es", "kind": "video"}
        self.assertEqual(translate_saved_record(record, translate=lambda text, source, target: "hi"), "")
        self.assertNotIn("translation", record)
        set_user_language("english")
        note = translate_saved_record(record, translate=lambda text, source, target: f"{source}-{target}-{text}")
        self.assertIn("English", note)
        self.assertEqual(record["translation"], "es-en-Hola amigo")

    def test_unknown_language_does_not_change_the_setting(self):
        spoken = set_user_language("klingon")
        self.assertIn("English stays", spoken)
        self.assertIsNone(explicit_language())


if __name__ == "__main__":
    unittest.main()
