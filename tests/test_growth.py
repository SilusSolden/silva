"""Self-healing, skills (500 solves, practice, forged skills), speaking style and speaking gestures."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from silva.memory import learning, self_heal, skill_forge
from silva.speech_gestures import mood

CRASH = '''Unhandled error: boom

Traceback (most recent call last):
  File "C:\\\\Users\\\\klevo\\\\OneDrive\\\\Desktop\\\\silva\\\\silva\\\\commands\\\\coding_tutor.py", line 801, in _answer_in_background
    answer = ask_model(question)
requests.exceptions.ConnectionError: HTTPConnectionPool(host='localhost', port=11434): Max retries exceeded
'''


class _Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        mem = Path(self.tmp.name)
        self.patches = [mock.patch.object(learning, "SKILLS_FILE", mem / "skills.json"),
                        mock.patch.object(learning, "PROPOSALS_FILE", mem / "proposals.json"),
                        mock.patch.object(learning, "write_code", lambda rows=None: None),
                        mock.patch.object(skill_forge, "CUSTOM_FILE", mem / "custom.json"),
                        mock.patch.object(skill_forge, "PRACTICE_FILE", mem / "practice.json"),
                        mock.patch.object(skill_forge, "CURIOUS_FILE", mem / "curious.json")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class SelfHealTests(unittest.TestCase):
    def test_crash_report_is_read_and_explained(self):
        report = self_heal.report_from_text(CRASH)
        self.assertEqual(report.kind, "ConnectionError")
        found = self_heal.investigate(report)
        self.assertIn("Ollama", found["root_cause"])
        self.assertIsNone(found["change"])

    def test_speaking_the_fix_is_plain(self):
        fix = {"status": "ready", "where": "silva/commands/weather_alerts.py line 3 (x)", "root_cause": "It was empty.",
               "checks": ["the changed file is valid Python", "3 tests that cover this part pass as well as before"]}
        line = self_heal.say_fix(fix)
        self.assertIn("weather alerts", line)
        self.assertIn("Yes or no", line)


class SkillTests(_Files):
    def test_solves_count_toward_500(self):
        learning.record("math", ok=True)
        learning.record("math", ok=True, alone=True)
        learning.record("math", ok=False)
        row = next(r for r in learning.skills() if r["key"] == "math")
        self.assertEqual((row["solves"], row["with_you"], row["alone"], row["missed"], row["goal"]), (2, 1, 1, 1, 500))

    def test_practice_math_checks_itself(self):
        with mock.patch.object(skill_forge.random, "choice", side_effect=lambda seq: seq[2] if len(seq) == 6 else seq[0]):
            result = skill_forge._practice_math()
        self.assertTrue(result["ok"], result)

    def test_forged_skill_needs_your_yes(self):
        facts = [{"text": "MIG welding feeds wire through the gun.", "source": "test"}]
        with mock.patch.object(skill_forge, "research", return_value=facts):
            item = skill_forge.forge("welding")
        self.assertEqual(skill_forge.answer("how does mig welding feed wire"), "")  # not added yet
        learning.approve(item["id"])
        self.assertIn("MIG", skill_forge.answer("how does mig welding feed wire"))


class SelfTaughtTests(_Files):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(skill_forge, "STUDY_FILE", Path(self.tmp.name) / "study.json")
        p.start()
        self.patches.append(p)

    def test_she_studies_what_she_could_not_answer(self):
        facts = {"solar panels": [{"text": "Most solar panels are made of silicon cells.", "source": "t"},
                                  {"text": "Visit www.example.com to buy panels today.", "source": "t"}]}
        with mock.patch.object(skill_forge, "research", side_effect=lambda topic, limit=8: facts.get(topic, [])), \
                mock.patch.object(skill_forge, "study_own_code", return_value=None), \
                mock.patch.object(skill_forge, "only_when_asked", return_value=False):  # (her learn-on-her-own mode)
            skill_forge.notice_unanswered("what are solar panels made of")
            skill_forge.notice_unanswered("how efficient are solar panels")
            got = skill_forge.self_study()
        self.assertEqual(got["data"]["name"], "solar panels")
        self.assertEqual(len(got["data"]["facts"]), 1)  # the advert was left out
        self.assertIn("Makes me better?", got["how"])
        self.assertEqual(skill_forge.answer("what are solar panels made of"), "")  # waits in line for your OK
        learning.approve(got["id"])
        self.assertIn("silicon", skill_forge.answer("what are solar panels made of"))
        self.assertEqual(skill_forge.drop_last_answer(), "solar panels")
        self.assertEqual(skill_forge.answer("what are solar panels made of"), "")


class QueueTests(_Files):
    def test_finished_skills_wait_in_line_and_merge(self):
        a = skill_forge.queue_skill("rust", [{"text": "Rust is a programming language focused on safety.", "source": "t"}], by="me")
        b = skill_forge.queue_skill("rust", [{"text": "Rust programs are built with the cargo tool.", "source": "t"}], by="me")
        self.assertEqual(a["id"], b["id"])  # the same topic joins the one already waiting
        self.assertEqual(len(learning.pending()[0]["data"]["facts"]), 2)
        self.assertIn("code", learning.pending()[0]["how"])  # a coding skill says it helps her code
        for i in range(30):  # no limit on how many can wait
            skill_forge.queue_skill(f"topic number {i}", [{"text": f"Topic number {i} is a thing worth knowing about.", "source": "t"}], by="me")
        self.assertEqual(len(learning.pending()), 31)


class RoundThreeTests(unittest.TestCase):
    def test_sleep_only_when_told(self):
        from silva.wake import is_sleep_command

        self.assertTrue(is_sleep_command("sleep mode"))
        self.assertTrue(is_sleep_command("turn on sleep mode"))
        self.assertTrue(is_sleep_command("that is not what I said so go to sleep"))
        self.assertFalse(is_sleep_command("I was telling my friend about your sleep mode"))
        self.assertFalse(is_sleep_command("im going to sleep now"))

    def test_over_a_million_ways_to_ask(self):
        from silva.memory import skill_phrases

        self.assertGreaterEqual(skill_phrases.count_ways(), 1_000_000)
        self.assertEqual(skill_phrases.match("hey silva could you get good at the basics of rust while i sleep"), "rust")
        self.assertEqual(skill_phrases.match("look up the weather"), "")

    def test_goals_go_500_then_1000_then_every_500(self):
        self.assertEqual([learning.goal_for(n) for n in (0, 500, 1000, 1700)], [500, 1000, 1500, 2000])

    def test_task_requests(self):
        from silva.memory import tasks

        self.assertEqual(tasks.match("make me a program that renames my photos"), "a program that renames my photos")
        self.assertEqual(tasks.match("make a skill for welding"), "")


class SpeakingTests(_Files):
    def test_swap_and_short_answers_only_after_yes(self):
        item = learning.propose_speech_swap("certainly", "")
        self.assertEqual(learning.style_line("Certainly, I can."), "Certainly, I can.")
        learning.approve(item["id"])
        self.assertEqual(learning.style_line("Certainly, I can."), "I can.")
        learning.approve(learning.propose_speech_swap("yes", "yep")["id"])
        self.assertEqual(learning.style_line("Yes, done."), "Yep, done.")

    def test_moods(self):
        self.assertEqual(mood("Sorry, I couldn't find it."), "sorry")
        self.assertEqual(mood("Let me check that."), "think")
        self.assertEqual(mood("Do you want the cost board?"), "question")
        self.assertEqual(mood("Got it."), "agree")
        self.assertEqual(mood("Done! It worked."), "excited")
        self.assertEqual(mood("The weather is clear."), "neutral")


if __name__ == "__main__":
    unittest.main()
