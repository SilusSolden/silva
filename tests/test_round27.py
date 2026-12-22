import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class Round27Phrases(unittest.TestCase):
    def test_describe_and_outline_phrases(self):
        from silva.vision import teach as T
        self.assertTrue(T._DESCRIBE.match("zoom in on this object and describe to me what you think it is"))
        self.assertTrue(T._DESCRIBE.match("describe this to me"))
        self.assertTrue(T._ZOOM_DESCRIBE.match("zoom in on this"))
        self.assertFalse(T._DESCRIBE.match("zoom in on the mirror"))
        self.assertTrue(T._GROW.match("that's only part of it"))
        self.assertTrue(T._GROW.match("get the whole thing"))
        self.assertTrue(T._SHRINK.match("that's too much"))

    def test_any_name_only_after_she_asks(self):
        from silva.vision import teach as T
        T._ASK.clear()
        self.assertFalse(T._any_name("my fifine mic"))
        T._ASK.update(any=True)
        self.assertTrue(T._any_name("my fifine mic"))
        self.assertFalse(T._any_name("what's the weather"))
        self.assertFalse(T._any_name("turn off the lights"))
        T._ASK.clear()

    def test_open_mirror_with_extra_words(self):
        from silva.vision import open_phrases as O
        self.assertEqual(O.which("for now, can you open the mirror?"), "glass")
        self.assertEqual(O.which("open the mirror for now"), "glass")
        self.assertEqual(O.which("close the vision"), "vision_off")

    def test_ideas_question(self):
        from silva.memory import self_ideas as S
        for t in ("what ideas would you like me to try",
                  "any ideas you would like me to try and give you so you can do or help improve",
                  "how can i help you improve"):
            self.assertTrue(S._ASK.match(t), t)
        self.assertFalse(S._ASK.match("add more to it"))
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        self.assertTrue(S.handle(a, "What ideas would you like me to try?"))
        self.assertIn("1:", said[0])


class Round27Zoom(unittest.TestCase):
    def test_zoom_mirror_only_opens_mirror(self):
        from silva.vision import eyes
        with tempfile.TemporaryDirectory() as d, mock.patch.object(eyes, "ZOOM", Path(d) / "zoom.json"), \
                mock.patch.object(eyes, "VDIR", Path(d)), mock.patch.object(eyes, "hud_running", return_value=False), \
                mock.patch.object(eyes, "running", return_value=True), mock.patch.object(eyes, "_show_one") as one, \
                mock.patch.object(eyes, "show_hud") as hud, mock.patch.object(eyes, "_say"):
            m = eyes._ZOOM.search("zoom in on the mirror")
            self.assertTrue(m)
            eyes._zoom(mock.Mock(), "zoom in on the mirror", m)
            one.assert_called_with("glass")
            hud.assert_not_called()
            self.assertEqual(json.loads((Path(d) / "zoom.json").read_text())["window"], "glass")

    def test_zoom_visual_when_said(self):
        from silva.vision import eyes
        with tempfile.TemporaryDirectory() as d, mock.patch.object(eyes, "ZOOM", Path(d) / "zoom.json"), \
                mock.patch.object(eyes, "VDIR", Path(d)), mock.patch.object(eyes, "hud_running", return_value=True), \
                mock.patch.object(eyes, "_say"):
            m = eyes._ZOOM.search("zoom in on the vision")
            if m:
                eyes._zoom(mock.Mock(), "zoom in on the vision", m)
                self.assertEqual(json.loads((Path(d) / "zoom.json").read_text())["window"], "visual")


if __name__ == "__main__":
    unittest.main()
