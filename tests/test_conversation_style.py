"""Tests for style learning and matching fixes."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class MatchingTests(unittest.TestCase):
    def test_contains_phrase_normalizes_apostrophes(self):
        from silva.conversation.matching import contains_any

        self.assertTrue(contains_any("i dont know", ("don't",)))
        self.assertTrue(contains_any("i don't know", ("dont",)))
        self.assertTrue(contains_any("that is good to know", ("good to know",)))
        self.assertFalse(contains_any("you are here", ("yo",)))
        self.assertFalse(contains_any("yes no", ("yes no no",)))
        self.assertTrue(contains_any("say yes no", ("yes no",)))


class StyleReplyTests(unittest.TestCase):
    def test_pick_reply_respects_contraction_style(self):
        from silva.conversation.reply_selector import pick_reply

        class Ctx:
            def __init__(self, style):
                self.style = style
                self.response_indices = {}

        from silva.conversation.response_bank import RESPONSE_POOLS

        style = {"contractions": 1.0, "informal": 0.0, "questions": 0.0}
        from silva.conversation.reply_selector import _matches_style

        for name, pool in RESPONSE_POOLS.items():
            if not any(any(w in i for w in ["I'm", "you're", "don't", "can't", "it's", "that's"]) for i in pool):
                continue
            reply = pick_reply(name, Ctx(style))
            self.assertTrue(_matches_style(reply, style), reply)
            return

        self.fail("no pool with a contraction reply")

    def test_pick_reply_respects_question_style(self):
        from silva.conversation.reply_selector import pick_reply
        from silva.conversation.response_bank import RESPONSE_POOLS

        class Ctx:
            def __init__(self, style):
                self.style = style
                self.response_indices = {}

        style = {"contractions": 0.0, "informal": 0.0, "questions": 1.0}
        for name, pool in RESPONSE_POOLS.items():
            if not any(i.rstrip().endswith("?") for i in pool):
                continue
            reply = pick_reply(name, Ctx(style))
            self.assertTrue(reply.rstrip().endswith("?"), reply)
            return

        self.fail("no pool with a question reply")

    def test_style_none_keeps_the_pool(self):
        from silva.conversation.reply_selector import pick_reply
        from silva.conversation.response_bank import RESPONSE_POOLS

        class Ctx:
            style = None
            response_indices = {}

        for name, pool in RESPONSE_POOLS.items():
            if not pool:
                continue
            reply = pick_reply(name, Ctx())
            self.assertIn(reply, pool)
            return

        self.fail("no pool")


if __name__ == "__main__":
    unittest.main()
