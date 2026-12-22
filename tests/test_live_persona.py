"""Tests for live persona, profile gating, and conversation fixes."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class LivePersonaTests(unittest.TestCase):
    def setUp(self):
        from silva.media.live_persona import live_persona

        self.persona = live_persona

    def test_presence_unavailable_when_camera_missing(self):
        from silva.media import live_persona as lp

        with patch.object(lp, "peek_user_presence", return_value="unavailable"):
            class A:
                pass

            self.assertEqual(self.persona.presence(A()), "unavailable")

    def test_recognize_present_absent(self):
        from silva.media import live_persona as lp

        with patch.object(self.persona, "presence", return_value="absent"):
            class A:
                pass

            self.assertIsNone(self.persona.recognize_present(A()))

    def test_owner_features_locked_when_guest_in_frame(self):
        from silva.media import live_persona as lp

        with patch.object(self.persona, "recognize_present", return_value={"id": "guest", "name": "Guest"}), patch.object(
            self.persona, "active_user", return_value={"id": "owner", "name": "Kevin"}
        ), patch.object(self.persona, "owner", return_value={"id": "owner", "name": "Kevin"}), patch.object(
            lp, "is_owner", return_value=True
        ):
            class A:
                pass

            self.assertFalse(self.persona.owner_features_allowed(A()))

    def test_owner_features_allowed_when_owner_in_frame(self):
        from silva.media import live_persona as lp

        with patch.object(self.persona, "recognize_present", return_value={"id": "owner", "name": "Kevin"}), patch.object(
            self.persona, "active_user", return_value={"id": "owner", "name": "Kevin"}
        ), patch.object(self.persona, "owner", return_value={"id": "owner", "name": "Kevin"}), patch.object(
            lp, "is_owner", return_value=True
        ):
            class A:
                pass

            self.assertTrue(self.persona.owner_features_allowed(A()))

    def test_voice_command_camera_issues(self):
        from silva.media import live_persona as lp

        class A:
            def say(self, text, interruptible=False):
                self.last = text

        a = A()
        self.assertTrue(self.persona.handle_voice_command(a, "the camera is having issues"))
        self.assertTrue(self.persona.voice_only(a))
        self.assertIn("voice only", a.last)

    def test_comment_on_view_absent(self):
        from silva.media import live_persona as lp

        with patch.object(self.persona, "presence", return_value="absent"):
            class A:
                def say(self, text, interruptible=False):
                    self.last = text

            a = A()
            self.assertTrue(self.persona.comment_on_view(a))
            self.assertIn("clear", a.last)


class ConversationFixTests(unittest.TestCase):
    def test_strip_think_prefix(self):
        from silva.assistant import _strip_think_prefix

        self.assertEqual(_strip_think_prefix("Status: I think it's fine."), "I think it's fine.")
        self.assertEqual(_strip_think_prefix("Thinking: hold on"), "hold on")
        self.assertEqual(_strip_think_prefix("Just a normal reply."), "Just a normal reply.")

    def test_keep_topic_on_correction(self):
        from silva.conversation.engine import try_conversation_with_context, ConversationContext

        ctx = ConversationContext()
        ctx.follow_up = "talk_more"
        ctx.last_prompt = "I really like the new bus layout for iron."
        ctx.category = "opinion"
        reply, ctx2, conf = try_conversation_with_context(
            "that was weird of the way you said that", ctx, user_id="kevin"
        )
        self.assertIsNotNone(reply)
        self.assertIn("staying on that", reply)
        self.assertEqual(ctx2.follow_up, "talk_more")

    def test_learning_ema_weight_increased(self):
        from silva.conversation.memory_knowledge import observe_user_line, style_guidance
        import tempfile
        from pathlib import Path
        from silva.config import CONFIG_DIR
        import silva.conversation.memory_knowledge as mk

        tmp = Path(tempfile.mkdtemp())
        store = tmp / "memory_knowledge.json"
        with patch.object(mk, "STORE_FILE", store):
            observe_user_line("kevin", "yeah sure that's totally valid", every_nth=1)
            observe_user_line("kevin", "yeah sure that's totally valid", every_nth=1)
            style = style_guidance("kevin")
            self.assertGreaterEqual(style.get("informal", 0.0), 0.18)


if __name__ == "__main__":
    unittest.main()
