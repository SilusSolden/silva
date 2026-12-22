"""Asking for her commands lists those commands and does not open a lookup."""

from __future__ import annotations

import unittest

from silva.commands.help_phrases import command_list_reply, is_command_list_ask
from silva.commands.knowledge_phrases import match_knowledge_speech


class CommandListTests(unittest.TestCase):
    def test_all_your_commands_is_her_list(self):
        phrase = "what are all your commands"
        self.assertTrue(is_command_list_ask(phrase))
        self.assertIsNone(match_knowledge_speech(phrase))
        reply = command_list_reply({"id": "kevin", "tier": 5, "role": "owner"})
        self.assertTrue(reply.startswith("Here are my commands, Weather,"))
        self.assertNotIn("1.", reply)
        self.assertIn("Language,", reply)
        self.assertNotIn("command-line", reply.lower())
        from silva.commands.help_phrases import command_list_display

        shown = command_list_display()
        self.assertIn("1. Weather\n", shown)
        self.assertIn("\n\n2. News\n", shown)
        from silva.commands.link_box import is_link_box_phrase
        from silva.media.blur_phrases import match_blur_speech

        self.assertTrue(is_link_box_phrase("open the save this link"))
        self.assertTrue(is_link_box_phrase("save this link"))
        self.assertIsNone(match_blur_speech("open the save this link"))
        from silva.commands.link_study import is_open_saved_phrase

        self.assertFalse(is_open_saved_phrase("open the save this link"))
        self.assertTrue(is_open_saved_phrase("open that video"))

    def test_game_commands_stay_with_the_game(self):
        self.assertFalse(is_command_list_ask("what are the commands for the game i can give you"))

    def test_wake_line_uses_the_name_and_skips_listening(self):
        from silva.users.greetings import already_awake_line, wake_greeting_for_user

        self.assertIn("Kevin", wake_greeting_for_user({"name": "Kevin"}))  # said in her current voice, with your name
        self.assertEqual(already_awake_line({"name": "Kevin"}), "I'm already up, Kevin.")
        self.assertNotIn("Listening", wake_greeting_for_user({"name": "Kevin"}))

    def test_wake_wrapper_says_the_name_and_stays_awake(self):
        from silva.dev.runtime_hooks import _wrap_wake_speech

        said: list[str] = []

        class Assistant:
            _asleep = True
            _voice_mode = False

            def _wake_up(self, *, source: str, silent: bool = False) -> None:
                self._asleep = False
                self.silent = silent

        _wrap_wake_speech(Assistant)
        assistant = Assistant()
        from silva.sleep_prompts import speak_wake_line

        original = speak_wake_line

        def capture(owner, text: str) -> None:
            said.append(text)
            owner._asleep = False

        import silva.sleep_prompts as sleep_prompts
        import silva.users.greetings as greetings

        sleep_prompts.speak_wake_line = capture
        greetings.wake_greeting_for_user = lambda user=None: "I'm awake, Kevin."
        try:
            assistant._wake_up(source="heard", silent=True)
        finally:
            sleep_prompts.speak_wake_line = original
        self.assertEqual(said, ["I'm awake, Kevin."])
        self.assertFalse(assistant._asleep)
        self.assertTrue(assistant.silent)

    def test_what_can_you_do_stays_the_short_help(self):
        from silva.commands.help_phrases import HELP_CAPABILITIES_TEXT, is_help_request

        self.assertFalse(is_command_list_ask("what can you do"))
        self.assertTrue(is_help_request("what can you do"))
        self.assertLess(len(HELP_CAPABILITIES_TEXT), 400)


if __name__ == "__main__":
    unittest.main()
