"""Tests for logging-based opinion replies."""

import unittest


class OpinionLogsTests(unittest.TestCase):
    def test_think_about_query_matches(self):
        from silva.conversation.opinion_replies import (
            is_think_about_query,
            think_about,
        )

        self.assertTrue(
            is_think_about_query(
                "what have you seen in the logs of me asking what does she think "
                "about the newest added features or updates to silva"
            )
        )
        self.assertTrue(is_think_about_query("what does she think about the bus"))
        self.assertTrue(is_think_about_query("what did you find in the logs"))
        self.assertFalse(is_think_about_query("hello there"))
        self.assertFalse(is_think_about_query("build me a furnace"))

    def test_think_about_returns_a_reply(self):
        from silva.conversation.opinion_replies import think_about

        reply = think_about(
            "what does she think about the newest added features or updates to silva"
        )
        self.assertIsNotNone(reply)
        self.assertTrue(len(reply) > 10)


if __name__ == "__main__":
    unittest.main()
