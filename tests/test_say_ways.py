"""The ways Kevin asks apply in front of every command."""

from __future__ import annotations

import unittest

from silva.commands.say_ways import all_ways, command_wording, core_command, way_count
from silva.commands.wiki_guide import handle_guide_control, is_guide_tell


class SayWayTests(unittest.TestCase):
    def test_there_are_at_least_2000_ways(self):
        self.assertGreaterEqual(way_count(), 2000)
        self.assertEqual(len(all_ways()), way_count())
        self.assertEqual(len(set(all_ways())), way_count())

    def test_logged_wording_keeps_the_command(self):
        self.assertEqual(
            core_command("so now can you tell me how do I make a bearing"),
            "how do i make a bearing",
        )
        self.assertEqual(core_command("all right go to sleep for now"), "go to sleep")
        self.assertEqual(
            core_command("can you tell me what do I need to get"),
            "what do i need to get",
        )
        self.assertEqual(core_command("tell me"), "tell me")
        self.assertEqual(core_command("show me the items"), "show me the items")

    def test_each_way_reduces_to_its_command(self):
        from silva.commands.say_ways import _CORES, _LEADS

        for lead in _LEADS[:8]:
            for core in _CORES[:6]:
                self.assertEqual(core_command(f"{lead} {core}"), core)

    def test_tell_me_waits_for_a_guide(self):
        self.assertTrue(is_guide_tell("tell me"))
        self.assertIsNone(handle_guide_control("say-ways-test", "tell me"))

    def test_logged_open_phrases(self):
        from silva.commands.link_box import is_link_box_phrase
        from silva.media.blur_phrases import is_blur_speech
        from silva.media.voice_library_phrases import is_voice_library_speech

        self.assertTrue(is_blur_speech("open the blur"))
        self.assertTrue(is_voice_library_speech("voice library"))
        self.assertTrue(is_link_box_phrase("open the safe link"))
        self.assertTrue(is_link_box_phrase("open the safelink"))

    def test_command_wording_leaves_chat_alone(self):
        line = "so how do you like this now"
        self.assertEqual(command_wording(line), line)


if __name__ == "__main__":
    unittest.main()
