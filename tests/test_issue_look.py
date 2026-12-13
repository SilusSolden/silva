"""Why-it-failed questions get a read-only look, not a clear-up line."""

import unittest


class IssueLookTests(unittest.TestCase):
    def test_why_it_wont_work_is_not_a_clear_up(self):
        from silva.conversation.context import ConversationContext
        from silva.conversation.engine import try_conversation_with_context
        from silva.conversation.issue_look import explain_issue, is_issue_ask
        from silva.conversation.talking_head import match_follow_up

        self.assertTrue(is_issue_ask("can you tell me why it won't work"))
        self.assertTrue(is_issue_ask("why did that not work"))
        self.assertFalse(is_issue_ask("why did you say that"))
        self.assertIsNone(
            match_follow_up(
                "can you tell me why it won't work",
                "Press Refresh to look for the strips.",
            )
        )
        meaning = match_follow_up("why did you say that", "I left the coal line alone.")
        self.assertIsNotNone(meaning)
        self.assertIn("clear up", meaning.lower())

        reply = explain_issue(
            "can you tell me why it won't work",
            earlier="the lights will not connect",
        )
        self.assertIn("Monster", reply)
        self.assertNotIn("clear up", reply.lower())
        self.assertNotIn("will not edit", reply.lower())
        self.assertNotIn("will not change", reply.lower())
        self.assertNotIn("did not edit", reply.lower())

        context = ConversationContext(last_prompt="The light window is open.", turn_count=1)
        spoken, _context, confidence = try_conversation_with_context(
            "can you tell me why it won't work",
            context,
            user_id="kevin",
        )
        self.assertEqual(confidence, 1.0)
        self.assertIn("Monster", spoken or "")
        self.assertNotIn("clear up", (spoken or "").lower())
