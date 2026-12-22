"""Things Kevin really said (from his log) that used to go to plain chat or got a wrong answer."""
import re
import unittest
from unittest import mock


class LogPhraseTests(unittest.TestCase):
    def test_eyes_rewrites(self):
        from silva.vision import eyes as E, teach as T
        cases = {
            "pose the vision": "close the vision", "bose the mirror": "close the mirror", "pose a mirror": "close the mirror",
            "close the guitar on the visual": "close the guitar", "clear the mirror": "clear the drawing",
            "go back to the basics of the mirror": "make the mirror basic", "lower the guitar volume": "turn the guitar down",
            "what about now, how many fingers am i holding up": "how many fingers am i holding up",
            "what finger am i holding up": "how many fingers am i holding up",
            "what is the object behind me on the corner that you see": "what's behind me",
        }
        for said, plain in cases.items():
            self.assertEqual(E.say_it_plainly(said), plain, said)
        for said in ("this, when i'm pointing it, is a microphone", "from what i'm pointing at, this is a microphone boom arm",
                     "well, i'm pointing at is a computer"):
            self.assertTrue(T._POINT_NAME.match(E.say_it_plainly(said)), said)
        self.assertTrue(E._HOLD_NAME.match(E.say_it_plainly("when i'm holding in my hand, that's an orange golf ball")))
        self.assertTrue(T._RENAME.match(E.say_it_plainly("that is not a bottle that is a microfilm")))
        self.assertEqual(E.say_it_plainly("what's the weather"), "what's the weather")

    def test_open_phrases(self):
        from silva.vision import open_phrases as O
        self.assertEqual(O.which("i told you to open the visuals so that i can look to see what you're actually looking at"), "vision")
        self.assertEqual(O.which("for now, can you open the mirror?"), "glass")

    def test_tone(self):
        from silva.conversation import speech_style as S
        for said, tone in (("start talking casual", "casual"), ("go to sassy mode", "sassy")):
            self.assertIn(tone, [v for p, v in S._TONE_SWITCH if re.search(p, said)][:1])

    def test_questions_about_her(self):
        from silva import ultron
        from silva.memory import activity, self_ideas, self_knowledge, skill_report, task_journal, wishlist
        checks = [
            (skill_report._LEARNED, "what have you recently learned in the speaking process from your skills"),
            (skill_report._LEARNED, "i asked, what did you learn of your recent skill"),
            (skill_report._LEARNED, "all right, now tell me what did you recently learn"),
            (skill_report._LEARNED, "or have you learned on your own"),
            (skill_report._LEARNED, "what have you learned from any of the skills that you made"),
            (skill_report._TYPES, "tell me what type of skills have you learned so far"),
            (skill_report._WANT, "i was asking you, what would you like to learn to add to your database"),
            (self_ideas._ASK, "what can i do to improve you"),
            (self_knowledge._UPDATE, "what do you like that was recently added to you from the update"),
            (self_knowledge._UPDATE, "now in detail, tell me what you like of your newest update"),
            (self_knowledge._STUFF, "can you tell me all the 3d stuff that i added to you"),
            (task_journal._NOW, "how close are you until you're done with it"),
            (task_journal._NOW, "is that all you're working on"),
            (task_journal._NOTIFY, "let me know when it's done"),
            (ultron._ERRORS, "can you tell me any errors that was shown before"),
            (ultron._ERRORS, "where did you say the error was"),
            (activity._SAID_Q, "what did you say recently before this"),
            (wishlist._ABILITY, "learn a new skill so that you dont accidently run a wrong command from what the user says"),
            (wishlist._OWN_ON, "for now just keep learning new skills to make you smarter"),
        ]
        for pattern, said in checks:
            self.assertTrue(pattern.match(said), said)

    def test_program_requests(self):
        from silva.memory import tasks
        self.assertIn("periodic table", tasks.match("make a task to where the periodic table is interactive so that i can mouse over it"))
        self.assertIn("transparent interactive program", tasks.match("make a transparent interactive program to where i can interact with it"))
        self.assertEqual(tasks.match("make a task list"), "")

    def test_skill_facts_dont_answer_questions_about_her(self):
        from silva.memory import skill_forge
        skills = {"c": {"name": "c--", "words": ["learn", "database", "programming"], "status": "approved",
                        "facts": [{"text": "C-- is a C-like programming language.", "source": "t"}]}}
        with mock.patch.object(skill_forge, "custom_skills", return_value=skills):
            self.assertEqual(skill_forge.answer("what would you like to learn to add to your database"), "")

    def test_psu_that_is_a_motherboard(self):
        from silva.memory import brain_check as B
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with mock.patch.object(B, "_store") as st:
            st.return_value._load.return_value = {}
            self.assertTrue(B.handle(a, "my psu is a msi mag b850gl"))
        self.assertIn("motherboard", said[-1])


class GithubTests(unittest.TestCase):
    def test_phrases_and_secret_check(self):
        import tempfile
        from pathlib import Path
        from silva.dev import github_publish as G
        self.assertTrue(G._START.match("update your github"))
        self.assertTrue(G._START.match("push your update to github"))
        self.assertFalse(G._START.match("update the weather"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(G, "ROOT", Path(d)):
            (Path(d) / "ok.py").write_text('"""fine"""\n')
            fake_key = "sk" + "-" + "abcdefghijklmnopqrstuvwxyz123456"  # built here so this test file itself never looks like it holds a key
            (Path(d) / "leak.py").write_text(f'api_key = "{fake_key}"\n')  # not-a-secret
            (Path(d) / "example.json").write_text('{"smtp_password": "your_smtp_password"}\n')
            found = G.secrets_in(["ok.py", "leak.py", "example.json", "config.json"])
        self.assertEqual(len(found), 2)
        self.assertTrue(any("leak.py" in f for f in found))
        self.assertTrue(any("config.json" in f for f in found))

    def test_only_owner_or_admin(self):
        from silva.dev import github_publish as G
        a = mock.Mock()
        with mock.patch.object(G, "_allowed", return_value=False):
            self.assertTrue(G.handle(a, "update your github"))
        self.assertIn("Only the owner", a.say.call_args[0][0])


class Round39Tests(unittest.TestCase):
    def test_github_secret_show_look_safe(self):
        import tempfile
        from pathlib import Path
        from silva.dev import github_publish as G
        with tempfile.TemporaryDirectory() as d, mock.patch.object(G, "ROOT", Path(d)), mock.patch.object(G, "ALLOW_FILE", Path(d) / "allow.json"):
            (Path(d) / "tests").mkdir()
            (Path(d) / "tests" / "test_x.py").write_text('api_key = "' + "sk" + "-abcdefghijklmnopqrstuvwxyz123456" + '"\n')
            bad = G.flagged(["tests/test_x.py"])
            self.assertEqual(bad[0]["line"], 1)
            self.assertNotIn("klmnop", bad[0]["text"])  # the secret itself is hidden
            self.assertIn("made-up", G.investigate(bad[0]))
            said = []
            a = mock.Mock()
            a.say.side_effect = lambda line, **k: said.append(line)
            G._PENDING.update(flagged=bad, files=["tests/test_x.py"], until=9e18)
            with mock.patch.object(G, "_allowed", return_value=True), mock.patch.object(G, "_show_flagged"), \
                    mock.patch("silva.users.manager.is_owner", return_value=True), mock.patch("silva.dev.github_publish.threading.Thread"):
                self.assertTrue(G.handle(a, "what file was it"))
                self.assertIn("tests/test_x.py, line 1", said[-1])
                self.assertTrue(G.handle(a, "look into it"))
                self.assertTrue(G.handle(a, "it's fine, send it anyway"))
            self.assertEqual(G.flagged(["tests/test_x.py"]), [])
            G._PENDING.update(flagged=[], files=[], until=0.0, skip=[])

    def test_important_and_coming_back(self):
        import tempfile
        from pathlib import Path
        from silva import presence as P
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        a._asleep = True
        with tempfile.TemporaryDirectory() as d, mock.patch.object(P, "STORE", Path(d) / "i.json"), \
                mock.patch.object(P, "enabled", return_value=True), mock.patch.object(P, "load_config", return_value={}), \
                mock.patch("silva.keep_alive.clear_sleep_active"):
            P._STATE["assistant"] = a
            self.assertTrue(P.handle(a, "mark this as important and tell me when i get back to feed the dog"))
            self.assertFalse(P.handle(a, "that's important to me"))
            here, away = {"people": [{"owner": True, "known": True}]}, {"people": []}
            with mock.patch("silva.vision.eyes.running", return_value=True), mock.patch.object(P, "_away_seconds", return_value=180):
                P._STATE.update(seen=0.0, here=False)
                with mock.patch("silva.vision.eyes.read_state", return_value=here):
                    P.step(1000.0)
                with mock.patch("silva.vision.eyes.read_state", return_value=away):
                    P.step(1010.0)
                with mock.patch("silva.vision.eyes.read_state", return_value=here):
                    self.assertEqual(P.step(1400.0), "welcomed")
            self.assertFalse(a._asleep)
            self.assertIn("feed the dog", said[-1])

    def test_house_rules(self):
        import tempfile
        from pathlib import Path
        from silva.memory import house_rules as H
        said = []
        a = mock.Mock()
        a.say.side_effect = lambda line, **k: said.append(line)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(H, "STORE", Path(d) / "r.json"), \
                mock.patch("silva.memory.learning.propose_speech_swap", return_value=None):
            self.assertTrue(H.handle(a, "from now on, always ask before deleting anything"))
            self.assertTrue(H.handle(a, "when i ask for the weather, just give the temperature"))
            self.assertTrue(H.handle(a, "here's how to make my coffee order: large iced, oat milk"))
            self.assertTrue(H.handle(a, "no, that's wrong, do it like this: medium iced, oat milk"))
            self.assertEqual(H.how_to("can you make my coffee order")["rule"], "medium iced, oat milk")
            self.assertTrue(any("deleting" in r for r in H.for_prompt("delete my notes")))
            self.assertFalse(H.handle(a, "turn on the lights"))
            self.assertFalse(H.handle(a, "never mind"))


if __name__ == "__main__":
    unittest.main()
